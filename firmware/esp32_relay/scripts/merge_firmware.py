"""PlatformIO post-build script to produce release app + merged ESP32 binaries.

Outputs in firmware/esp32_relay/dist/:
- esp32-<s3|c3>-app.bin    : application image for non-destructive updates (0x10000)
- esp32-<s3|c3>-merged.bin : full flash image at 0x0 (bootloader + partitions + boot_app0 + app)
"""

from pathlib import Path
import shutil
import subprocess
import sys

Import("env")  # noqa: F821  # Provided by PlatformIO SCons runtime

APP0_SLOT_SIZE = 0x1E0000  # 1,966,080 bytes (min_spiffs.csv app0 slot)
MAX_APP0_USAGE_RATIO = 0.90

MCU_TO_ARTIFACT_PREFIX = {
    "esp32s3": "esp32-s3",
    "esp32c3": "esp32-c3",
}


def _find_esptool_cmd(pio_env) -> list[str]:
    """Resolve PlatformIO's bundled esptool.py or fall back to python -m esptool."""
    platform = pio_env.PioPlatform()
    esptool_dir = platform.get_package_dir("tool-esptoolpy")
    if esptool_dir:
        esptool_py = Path(esptool_dir) / "esptool.py"
        if esptool_py.is_file():
            return [pio_env.subst("$PYTHONEXE"), str(esptool_py)]
    return [pio_env.subst("$PYTHONEXE") or sys.executable, "-m", "esptool"]


def build_release_artifacts(source, target, env):  # noqa: ARG001
    mcu = env.BoardConfig().get("build.mcu", "").lower()
    if mcu not in MCU_TO_ARTIFACT_PREFIX:
        raise RuntimeError(
            f"Unsupported BOARD_MCU '{mcu}' for release packaging "
            f"(expected one of {sorted(MCU_TO_ARTIFACT_PREFIX)})"
        )

    prefix = MCU_TO_ARTIFACT_PREFIX[mcu]
    firmware_bin = Path(str(target[0]))
    if not firmware_bin.is_file():
        raise FileNotFoundError(f"Expected built firmware binary at {firmware_bin}")

    size_bytes = firmware_bin.stat().st_size
    max_bytes = int(APP0_SLOT_SIZE * MAX_APP0_USAGE_RATIO)
    usage_pct = (size_bytes / APP0_SLOT_SIZE) * 100.0
    print(f"[merge_firmware] {prefix}: {size_bytes} bytes ({usage_pct:.1f}% of app0 slot)")
    if size_bytes >= max_bytes:
        raise RuntimeError(
            f"Firmware binary {firmware_bin} ({size_bytes} bytes, {usage_pct:.1f}%) "
            f"exceeds 90% of app0 slot ({max_bytes} bytes)."
        )

    project_dir = Path(env.subst("$PROJECT_DIR"))
    dist_dir = project_dir / "dist"
    dist_dir.mkdir(parents=True, exist_ok=True)

    app_out = dist_dir / f"{prefix}-app.bin"
    merged_out = dist_dir / f"{prefix}-merged.bin"
    shutil.copy2(firmware_bin, app_out)

    flash_mode = env.BoardConfig().get("build.flash_mode", "dio")
    flash_size = env.BoardConfig().get("upload.flash_size", "4MB")
    app_offset = env.subst("$ESP32_APP_OFFSET") or "0x10000"

    merge_args: list[str] = []
    for offset, image_path in env.get("FLASH_EXTRA_IMAGES", []):
        merge_args.extend([str(offset), env.subst(str(image_path))])
    merge_args.extend([app_offset, str(firmware_bin)])

    cmd = [
        *_find_esptool_cmd(env),
        "--chip",
        mcu,
        "merge_bin",
        "-o",
        str(merged_out),
        "--flash_mode",
        flash_mode,
        "--flash_size",
        flash_size,
        *merge_args,
    ]
    print(f"[merge_firmware] Running: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)
    print(f"[merge_firmware] Wrote {app_out.name} and {merged_out.name} in {dist_dir}")


env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", build_release_artifacts)  # noqa: F821
