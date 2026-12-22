"""Subprocess wrapper around esptool for ESP32-S3 / ESP32-C3 detection, NVS patching, and flashing."""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Callable, Literal, Optional

from .nvs_builder import NVS_PARTITION_OFFSET, is_board_provisioned

SUPPORTED_CHIPS = ("esp32-s3", "esp32-c3")
PART_TABLE_OFFSET = 0x8000
PART_TABLE_HEADER_LEN = 32
NVS_PAGE0_LEN = 4096
APP_OFFSET = 0x10000
FLASH_BAUD = "460800"

_CHIP_RE = re.compile(r"Detecting chip type\.\.\.\s*([A-Za-z0-9\-_]+)", re.IGNORECASE)
_MAC_RE = re.compile(r"MAC:\s*([0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5})")
_PROGRESS_RE = re.compile(r"\((\d{1,3})\s*%\)")


class ESP32FlashError(RuntimeError):
    """Base error for ESP32 serial detection and flashing operations."""


class PermissionDeniedError(ESP32FlashError):
    """Raised when the user lacks read/write permissions on the serial device."""


class PortBusyError(ESP32FlashError):
    """Raised when the serial port remains locked (e.g., ModemManager contention)."""


class BootloaderSyncError(ESP32FlashError):
    """Raised when esptool cannot synchronize with the ESP32 ROM bootloader."""


class UnsupportedChipError(ESP32FlashError):
    """Raised when the detected chip is neither ESP32-S3 nor ESP32-C3."""


class UnprovisionedBoardError(ESP32FlashError):
    """Raised when `update` mode is requested on a blank/unprovisioned board without `force=True`."""


class FlashCancelledError(ESP32FlashError):
    """Raised when an active flash operation is cancelled via `ESP32Flasher.cancel()`."""


@dataclass(frozen=True)
class ChipInfo:
    """Detected ESP32 hardware and provisioning state."""

    chip: str
    mac: str
    is_provisioned: bool


def _normalize_chip_name(raw_chip: str) -> str:
    cleaned = raw_chip.strip().lower().replace("_", "-")
    if cleaned in ("esp32-s3", "esp32s3"):
        return "esp32-s3"
    if cleaned in ("esp32-c3", "esp32c3"):
        return "esp32-c3"
    raise UnsupportedChipError(
        f"Puce non supportée : '{raw_chip}' (seuls ESP32-S3 et ESP32-C3 sont pris en charge)."
    )


def _esptool_chip_arg(chip: str) -> str:
    canonical = _normalize_chip_name(chip)
    return canonical.replace("-", "")


def _classify_esptool_error(output: str, port: str) -> ESP32FlashError:
    low = output.lower()
    if "permission denied" in low or "eacces" in low:
        return PermissionDeniedError(f"Accès refusé sur le port série {port}.")
    if any(tok in low for tok in ("resource temporarily unavailable", "device or resource busy", "could not open port")):
        return PortBusyError(f"Port série {port} occupé (contention probable avec ModemManager).")
    if any(tok in low for tok in ("failed to connect", "timed out waiting for packet header", "wrong boot mode")):
        return BootloaderSyncError(
            f"Impossible de synchroniser le bootloader sur {port}. Maintenez BOOT puis appuyez sur RST."
        )
    return ESP32FlashError(output.strip() or f"Erreur esptool sur {port}.")


def _is_transient_busy(output: str) -> bool:
    low = output.lower()
    return any(
        tok in low
        for tok in ("resource temporarily unavailable", "device or resource busy", "could not open port")
    ) and "permission denied" not in low


def _run_esptool_with_backoff(
    args: list[str],
    port: str,
    max_retry_s: float = 15.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> subprocess.CompletedProcess:
    """Execute an esptool command with bounded retry/backoff on `/dev/ttyACM*` busy errors."""
    cmd = [sys.executable, "-m", "esptool", *args]
    is_acm = Path(port).name.startswith("ttyACM")
    deadline = time.monotonic() + (max_retry_s if is_acm else 0.0)
    delay = 0.5

    while True:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        combined = f"{proc.stdout}\n{proc.stderr}"
        if proc.returncode == 0:
            return proc
        if is_acm and _is_transient_busy(combined) and time.monotonic() < deadline:
            remaining = max(0.0, deadline - time.monotonic())
            sleep_fn(min(delay, remaining))
            delay = min(delay * 1.5, 2.0)
            continue
        raise _classify_esptool_error(combined, port)


def _create_private_temp_file(data: bytes, prefix: str = "wt9011_flash_") -> Path:
    """Create a 0600 temporary file in `$XDG_RUNTIME_DIR` (fallback `tempfile.gettempdir()`)."""
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    base_dir = Path(runtime_dir) if (runtime_dir and os.path.isdir(runtime_dir)) else Path(tempfile.gettempdir())
    filename = f"{prefix}{os.getpid()}_{secrets.token_hex(8)}.bin"
    path = base_dir / filename
    fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    except Exception:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return path


def detect_chip(
    port: str,
    max_retry_s: float = 15.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> ChipInfo:
    """Detect ESP32-S3/C3 chip, MAC address, and whether the board already has a `wt9011` NVS partition."""
    proc = _run_esptool_with_backoff(["--port", port, "chip_id"], port=port, max_retry_s=max_retry_s, sleep_fn=sleep_fn)
    out = f"{proc.stdout}\n{proc.stderr}"

    chip_match = _CHIP_RE.search(out)
    if not chip_match:
        raise ESP32FlashError(f"Impossible d'identifier la puce ESP32 sur {port}.")
    canonical_chip = _normalize_chip_name(chip_match.group(1))
    mcu = _esptool_chip_arg(canonical_chip)

    mac_match = _MAC_RE.search(out)
    if not mac_match:
        mac_proc = _run_esptool_with_backoff(
            ["--chip", mcu, "--port", port, "read_mac"],
            port=port,
            max_retry_s=max_retry_s,
            sleep_fn=sleep_fn,
        )
        mac_match = _MAC_RE.search(f"{mac_proc.stdout}\n{mac_proc.stderr}")
    if not mac_match:
        raise ESP32FlashError(f"Impossible de lire l'adresse MAC de la puce sur {port}.")
    mac = mac_match.group(1).upper()

    with tempfile.TemporaryDirectory(prefix="wt9011_probe_") as tmpdir:
        os.chmod(tmpdir, 0o700)
        part_path = Path(tmpdir) / "part32.bin"
        nvs_path = Path(tmpdir) / "nvs4k.bin"

        _run_esptool_with_backoff(
            ["--chip", mcu, "--port", port, "read_flash", hex(PART_TABLE_OFFSET), str(PART_TABLE_HEADER_LEN), str(part_path)],
            port=port,
            max_retry_s=max_retry_s,
            sleep_fn=sleep_fn,
        )
        _run_esptool_with_backoff(
            ["--chip", mcu, "--port", port, "read_flash", hex(NVS_PARTITION_OFFSET), str(NVS_PAGE0_LEN), str(nvs_path)],
            port=port,
            max_retry_s=max_retry_s,
            sleep_fn=sleep_fn,
        )
        part_bytes = part_path.read_bytes() if part_path.is_file() else b""
        nvs_bytes = nvs_path.read_bytes() if nvs_path.is_file() else b""

    provisioned = is_board_provisioned(part_bytes, nvs_bytes)
    return ChipInfo(chip=canonical_chip, mac=mac, is_provisioned=provisioned)


def patch_nvs_into_merged(
    merged_bin: bytes,
    nvs_bin: bytes,
    offset: int = NVS_PARTITION_OFFSET,
) -> bytes:
    """Return a new merged firmware image with `nvs_bin` spliced at `offset` (default 0x9000)."""
    if offset < 0 or offset + len(nvs_bin) > len(merged_bin):
        raise ValueError(
            f"Impossible d'injecter {len(nvs_bin)} octets à l'offset {hex(offset)} "
            f"dans un binaire de {len(merged_bin)} octets."
        )
    return merged_bin[:offset] + nvs_bin + merged_bin[offset + len(nvs_bin) :]


class ESP32Flasher:
    """Manages a cancellable esptool `write_flash` subprocess."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._cancelled = False

    def cancel(self) -> None:
        """Terminate an in-flight esptool process via SIGTERM."""
        with self._lock:
            self._cancelled = True
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.send_signal(signal.SIGTERM)
            except OSError:
                pass

    def flash(
        self,
        port: str,
        chip: str,
        bin_path: Optional[Path],
        mode: Literal["setup", "update", "nvs-only"],
        nvs_bytes: Optional[bytes] = None,
        on_progress: Optional[Callable[[int, str], None]] = None,
        force: bool = False,
        is_provisioned: Optional[bool] = None,
    ) -> None:
        """Flash firmware and/or NVS partition according to `mode`.

        - `setup`: patches `nvs_bytes` at 0x9000 into `bin_path` (merged.bin) and writes at 0x0.
        - `update`: writes `bin_path` (app.bin) at 0x10000; refuses unprovisioned boards unless `force=True`.
        - `nvs-only`: writes `nvs_bytes` at 0x9000 (`bin_path` may be None).
        """
        mcu = _esptool_chip_arg(chip)
        with self._lock:
            self._cancelled = False

        temp_file: Optional[Path] = None
        try:
            if mode == "setup":
                if bin_path is None or nvs_bytes is None:
                    raise ValueError("Le mode 'setup' requiert bin_path (merged.bin) et nvs_bytes.")
                patched = patch_nvs_into_merged(Path(bin_path).read_bytes(), nvs_bytes)
                temp_file = _create_private_temp_file(patched)
                offset_hex = "0x0"
                target_path = temp_file
            elif mode == "update":
                if is_provisioned is False and not force:
                    raise UnprovisionedBoardError(
                        "Carte vierge détectée : utilisez le mode 'setup' (ou --force) plutôt que 'update'."
                    )
                if bin_path is None:
                    raise ValueError("Le mode 'update' requiert bin_path (app.bin).")
                offset_hex = hex(APP_OFFSET)
                target_path = Path(bin_path)
            elif mode == "nvs-only":
                if nvs_bytes is None:
                    raise ValueError("Le mode 'nvs-only' requiert nvs_bytes.")
                temp_file = _create_private_temp_file(nvs_bytes)
                offset_hex = hex(NVS_PARTITION_OFFSET)
                target_path = temp_file
            else:
                raise ValueError(f"Mode de flash invalide : {mode!r}")

            cmd = [
                sys.executable,
                "-m",
                "esptool",
                "--chip",
                mcu,
                "--port",
                port,
                "--baud",
                FLASH_BAUD,
                "write_flash",
                "--flash_mode",
                "dio",
                "--flash_size",
                "4MB",
                offset_hex,
                str(target_path),
            ]
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            with self._lock:
                self._proc = proc

            output_lines: list[str] = []
            if proc.stdout is not None:
                for raw_line in proc.stdout:
                    line = raw_line.rstrip()
                    output_lines.append(line)
                    match = _PROGRESS_RE.search(line)
                    if match and on_progress is not None:
                        pct = min(100, max(0, int(match.group(1))))
                        on_progress(pct, line)

            rc = proc.wait()
            with self._lock:
                cancelled = self._cancelled
                self._proc = None

            if cancelled:
                raise FlashCancelledError("Flash interrompu par l'utilisateur.")
            if rc != 0:
                raise _classify_esptool_error("\n".join(output_lines), port)
        finally:
            with self._lock:
                self._proc = None
            if temp_file is not None:
                try:
                    temp_file.unlink(missing_ok=True)
                except OSError:
                    pass
