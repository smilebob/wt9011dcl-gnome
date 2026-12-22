"""Phase 2 unit tests for src/esp32_setup/ (NVS, releases, flasher, udev, nmcli, UDP probe, CLI)."""

from io import BytesIO
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock
from urllib.error import HTTPError

from src.esp32_setup import (
    BootloaderSyncError,
    ChecksumMismatchError,
    ChipInfo,
    ESP32Flasher,
    FirmwareDownloadError,
    FlashCancelledError,
    NVS_PARTITION_OFFSET,
    NVS_PARTITION_SIZE,
    NmcliNotFoundError,
    PermissionDeniedError,
    ReleaseInfo,
    SerialPortInfo,
    UnprovisionedBoardError,
    UnsupportedChipError,
    build_nvs_partition,
    configure_nmcli_softap,
    connect_existing_softap,
    derive_ssid_from_mac,
    detect_chip,
    diff_new_ports,
    download_and_verify,
    fetch_latest_firmware_release,
    find_cached_firmware,
    generate_wpa2_password,
    install_udev_rule_via_pkexec,
    is_board_provisioned,
    is_udev_rule_installed,
    list_serial_ports,
    patch_nvs_into_merged,
    probe_relay_udp,
    wait_for_ssid,
)
from src.esp32_setup import __main__ as cli_main
from src.esp32_setup.release_client import _validate_https_url
from src.esp32_udp_source import HEARTBEAT_ACK_PAYLOAD, HEARTBEAT_PAYLOAD


def _make_nvs_page0(
    page_state: int = 0xFFFFFFFE,
    entry_index: int = 0,
    entry_state: int = 0b10,
    ns_index: int = 0,
    entry_type: int = 0x01,
    key: bytes = b"wt9011",
) -> bytes:
    """Build a synthetic 4096-byte ESP-IDF NVS v2 page 0 for unit testing."""
    buf = bytearray(b"\xff" * 4096)
    buf[0:4] = page_state.to_bytes(4, "little")

    # Set entry state in bitmap (bytes 32..64, 2 bits per entry)
    byte_idx = 32 + (entry_index // 4)
    bit_shift = (entry_index % 4) * 2
    buf[byte_idx] &= ~(0b11 << bit_shift)
    buf[byte_idx] |= (entry_state & 0b11) << bit_shift

    # Populate 32-byte entry at offset 64 + entry_index * 32
    off = 64 + entry_index * 32
    buf[off] = ns_index
    buf[off + 1] = entry_type
    buf[off + 8 : off + 24] = key.ljust(16, b"\x00")[:16]
    return bytes(buf)


class TestNvsBuilder(unittest.TestCase):
    def test_derive_ssid_from_mac(self):
        self.assertEqual(derive_ssid_from_mac("aa:bb:cc:dd:ee:f1"), "WT9011-Relay-EEF1")
        self.assertEqual(derive_ssid_from_mac("11-22-33-44-ab-cd"), "WT9011-Relay-ABCD")
        with self.assertRaises(ValueError):
            derive_ssid_from_mac("ZZ")

    def test_generate_wpa2_password_entropy_and_alphabet(self):
        pwd = generate_wpa2_password(16)
        self.assertEqual(len(pwd), 16)
        self.assertTrue(all(ch.isalnum() for ch in pwd))
        entropy_bits = len(pwd) * math.log2(62)
        self.assertGreaterEqual(entropy_bits, 95.0)
        self.assertNotEqual(pwd, generate_wpa2_password(16))

    def test_is_board_provisioned_binary_contract(self):
        valid_part = b"\xaa\x50" + b"\x00" * 30
        active_page = _make_nvs_page0(page_state=0xFFFFFFFE, entry_index=3, entry_state=0b10)
        full_page = _make_nvs_page0(page_state=0xFFFFFFFC, entry_index=0, entry_state=0b10)
        erased_entry = _make_nvs_page0(page_state=0xFFFFFFFE, entry_index=0, entry_state=0b00)
        empty_entry = _make_nvs_page0(page_state=0xFFFFFFFE, entry_index=0, entry_state=0b11)
        wrong_ns = _make_nvs_page0(page_state=0xFFFFFFFE, key=b"other")
        blank_page = b"\xff" * 4096

        self.assertTrue(is_board_provisioned(valid_part, active_page))
        self.assertTrue(is_board_provisioned(valid_part, full_page))
        self.assertFalse(is_board_provisioned(b"\xff\xff" + b"\x00" * 30, active_page))
        self.assertFalse(is_board_provisioned(valid_part, erased_entry))
        self.assertFalse(is_board_provisioned(valid_part, empty_entry))
        self.assertFalse(is_board_provisioned(valid_part, wrong_ns))
        self.assertFalse(is_board_provisioned(valid_part, blank_page))

    def test_build_nvs_partition_invokes_espressif_generator(self):
        captured_csv = {}

        def fake_generate(args):
            captured_csv["text"] = Path(args.input).read_text(encoding="utf-8")
            captured_csv["size"] = args.size
            captured_csv["version"] = args.version
            Path(args.output).write_bytes(b"\xaa" * NVS_PARTITION_SIZE)

        fake_mod = types.ModuleType("esp_idf_nvs_partition_gen")
        fake_sub = types.ModuleType("esp_idf_nvs_partition_gen.nvs_partition_gen")
        fake_sub.generate = fake_generate
        fake_mod.nvs_partition_gen = fake_sub

        with mock.patch.dict(
            sys.modules,
            {
                "esp_idf_nvs_partition_gen": fake_mod,
                "esp_idf_nvs_partition_gen.nvs_partition_gen": fake_sub,
            },
        ):
            blob = build_nvs_partition("WT9011-Relay-1234", "AbCdEfGh12345678")

        self.assertEqual(len(blob), NVS_PARTITION_SIZE)
        self.assertEqual(captured_csv["version"], 2)
        self.assertEqual(captured_csv["size"], hex(NVS_PARTITION_SIZE))
        self.assertIn("wt9011,namespace,,", captured_csv["text"])
        self.assertIn("ssid,data,string,WT9011-Relay-1234", captured_csv["text"])
        self.assertIn("pass,data,string,AbCdEfGh12345678", captured_csv["text"])


class _FakeHTTPResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None):
        self._buf = BytesIO(body)
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class TestReleaseClient(unittest.TestCase):
    def test_https_allowlist(self):
        _validate_https_url("https://api.github.com/repos/smilebob/wt9011dcl-gnome/releases")
        _validate_https_url("https://objects.githubusercontent.com/some/asset.bin")
        with self.assertRaises(FirmwareDownloadError):
            _validate_https_url("http://github.com/smilebob/wt9011dcl-gnome")
        with self.assertRaises(FirmwareDownloadError):
            _validate_https_url("https://evil.example.com/firmware.bin")

    def test_fetch_latest_filters_firmware_tags_and_handles_etag_304(self):
        releases_json = json.dumps(
            [
                {"tag_name": "v2.0.0", "draft": False, "prerelease": False, "assets": []},
                {"tag_name": "firmware-v1.1.0-rc1", "draft": False, "prerelease": True, "assets": []},
                {
                    "tag_name": "firmware-v1.0.0",
                    "draft": False,
                    "prerelease": False,
                    "assets": [
                        {
                            "name": "esp32-s3-merged.bin",
                            "browser_download_url": "https://github.com/smilebob/wt9011dcl-gnome/releases/download/firmware-v1.0.0/esp32-s3-merged.bin",
                        },
                        {
                            "name": "SHA256SUMS.txt",
                            "browser_download_url": "https://github.com/smilebob/wt9011dcl-gnome/releases/download/firmware-v1.0.0/SHA256SUMS.txt",
                        },
                    ],
                },
            ]
        ).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            fake_opener = mock.MagicMock()
            fake_opener.open.return_value = _FakeHTTPResponse(releases_json, headers={"ETag": '"abc123"'})

            with mock.patch("src.esp32_setup.release_client._build_opener", return_value=fake_opener):
                rel1 = fetch_latest_firmware_release(cache_dir=cache_dir)
            self.assertEqual(rel1.tag, "firmware-v1.0.0")
            self.assertIn("esp32-s3-merged.bin", rel1.assets)

            # Second call gets HTTP 304 Not Modified -> returns cached release
            err_304 = HTTPError(
                url="https://api.github.com/repos/smilebob/wt9011dcl-gnome/releases",
                code=304,
                msg="Not Modified",
                hdrs={},
                fp=BytesIO(b""),
            )
            fake_opener.open.side_effect = err_304
            try:
                with mock.patch("src.esp32_setup.release_client._build_opener", return_value=fake_opener):
                    rel2 = fetch_latest_firmware_release(cache_dir=cache_dir)
            finally:
                err_304.close()
            self.assertEqual(rel2.tag, "firmware-v1.0.0")

    def test_download_verify_sha256_and_reject_corrupt_and_fallback_403(self):
        good_bin = b"\xe9" * 1024
        good_sha = hashlib.sha256(good_bin).hexdigest()
        sums_txt = f"{good_sha}  esp32-s3-merged.bin\n".encode("utf-8")
        rel = ReleaseInfo(
            tag="firmware-v1.0.0",
            assets={
                "esp32-s3-merged.bin": "https://github.com/smilebob/wt9011dcl-gnome/releases/download/firmware-v1.0.0/esp32-s3-merged.bin",
                "SHA256SUMS.txt": "https://github.com/smilebob/wt9011dcl-gnome/releases/download/firmware-v1.0.0/SHA256SUMS.txt",
            },
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)

            # Corrupt binary -> ChecksumMismatchError
            with mock.patch(
                "src.esp32_setup.release_client._download_bytes",
                side_effect=[sums_txt, b"corrupted"],
            ):
                with self.assertRaises(ChecksumMismatchError):
                    download_and_verify("esp32-s3", "setup", cache_dir=cache_dir, release=rel)

            # Valid binary -> stored atomically
            with mock.patch(
                "src.esp32_setup.release_client._download_bytes",
                side_effect=[sums_txt, good_bin],
            ):
                path = download_and_verify("esp32-s3", "setup", cache_dir=cache_dir, release=rel)
            self.assertEqual(path.read_bytes(), good_bin)
            self.assertEqual(find_cached_firmware("esp32-s3", "setup", cache_dir=cache_dir), path)

            # HTTP 403 rate-limit fallback -> returns cached file
            with mock.patch(
                "src.esp32_setup.release_client.fetch_latest_firmware_release",
                side_effect=FirmwareDownloadError("HTTP 403"),
            ):
                fallback = download_and_verify("esp32-s3", "setup", cache_dir=cache_dir)
            self.assertEqual(fallback, path)


class TestFlasher(unittest.TestCase):
    def test_patch_nvs_into_merged_is_immutable(self):
        merged = bytes([0xFF]) * (NVS_PARTITION_OFFSET + NVS_PARTITION_SIZE + 128)
        nvs = b"\x12\x34" * (NVS_PARTITION_SIZE // 2)
        patched = patch_nvs_into_merged(merged, nvs)
        self.assertEqual(len(patched), len(merged))
        self.assertEqual(patched[NVS_PARTITION_OFFSET : NVS_PARTITION_OFFSET + NVS_PARTITION_SIZE], nvs)
        self.assertEqual(merged[NVS_PARTITION_OFFSET : NVS_PARTITION_OFFSET + 2], b"\xff\xff")

    def test_detect_chip_with_modemmanager_backoff_and_provisioned_check(self):
        valid_part = b"\xaa\x50" + b"\x00" * 30
        active_nvs = _make_nvs_page0(page_state=0xFFFFFFFE, entry_index=0, entry_state=0b10)

        call_count = {"chip_id": 0}

        def fake_run(cmd, **_kwargs):
            if "chip_id" in cmd:
                call_count["chip_id"] += 1
                if call_count["chip_id"] == 1:
                    return subprocess.CompletedProcess(
                        cmd, 2, stdout="", stderr="Could not open port /dev/ttyACM0: Resource temporarily unavailable"
                    )
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout="Detecting chip type... ESP32-S3\nMAC: aa:bb:cc:dd:ee:ff\n",
                    stderr="",
                )
            if "read_flash" in cmd:
                out_path = Path(cmd[-1])
                if hex(0x8000) in cmd:
                    out_path.write_bytes(valid_part)
                else:
                    out_path.write_bytes(active_nvs)
                return subprocess.CompletedProcess(cmd, 0, stdout="Read OK\n", stderr="")
            raise AssertionError(f"Unexpected cmd: {cmd}")

        with mock.patch("src.esp32_setup.flasher.subprocess.run", side_effect=fake_run):
            info = detect_chip("/dev/ttyACM0", max_retry_s=5.0, sleep_fn=lambda _s: None)

        self.assertEqual(call_count["chip_id"], 2)
        self.assertEqual(info, ChipInfo(chip="esp32-s3", mac="AA:BB:CC:DD:EE:FF", is_provisioned=True))

    def test_detect_chip_errors(self):
        with mock.patch(
            "src.esp32_setup.flasher.subprocess.run",
            return_value=subprocess.CompletedProcess([], 2, stdout="", stderr="Permission denied: '/dev/ttyUSB0'"),
        ):
            with self.assertRaises(PermissionDeniedError):
                detect_chip("/dev/ttyUSB0")

        with mock.patch(
            "src.esp32_setup.flasher.subprocess.run",
            return_value=subprocess.CompletedProcess([], 2, stdout="", stderr="Failed to connect to ESP32: Timed out waiting for packet header"),
        ):
            with self.assertRaises(BootloaderSyncError):
                detect_chip("/dev/ttyUSB0")

        with mock.patch(
            "src.esp32_setup.flasher.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, stdout="Detecting chip type... ESP8266\n", stderr=""),
        ):
            with self.assertRaises(UnsupportedChipError):
                detect_chip("/dev/ttyUSB0")

    def test_flash_setup_creates_0600_temp_and_cleans_up_and_reports_progress(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            merged_path = tmp / "esp32-s3-merged.bin"
            merged_path.write_bytes(b"\xff" * (NVS_PARTITION_OFFSET + NVS_PARTITION_SIZE + 64))
            nvs = b"\x55" * NVS_PARTITION_SIZE

            observed: dict = {}

            class FakePopen:
                def __init__(self, cmd, **_kwargs):
                    observed["cmd"] = cmd
                    target = Path(cmd[-1])
                    observed["target"] = target
                    observed["mode"] = stat.S_IMODE(target.stat().st_mode)
                    self.stdout = iter(
                        [
                            "Writing at 0x00000000... (10 %)\n",
                            "Writing at 0x00010000... (55 %)\n",
                            "Writing at 0x00020000... (100 %)\n",
                        ]
                    )

                def poll(self):
                    return 0

                def wait(self):
                    return 0

            progress_events: list[int] = []
            flasher = ESP32Flasher()
            with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmpdir}):
                with mock.patch("src.esp32_setup.flasher.subprocess.Popen", side_effect=FakePopen):
                    flasher.flash(
                        port="/dev/ttyACM0",
                        chip="esp32-s3",
                        bin_path=merged_path,
                        mode="setup",
                        nvs_bytes=nvs,
                        on_progress=lambda pct, _line: progress_events.append(pct),
                    )

            self.assertEqual(observed["mode"], 0o600)
            self.assertFalse(observed["target"].exists())
            self.assertIn("--chip", observed["cmd"])
            self.assertIn("esp32s3", observed["cmd"])
            self.assertIn("0x0", observed["cmd"])
            self.assertEqual(progress_events, [10, 55, 100])

    def test_flash_update_refuses_blank_board_unless_forced(self):
        flasher = ESP32Flasher()
        with self.assertRaises(UnprovisionedBoardError):
            flasher.flash(
                port="/dev/ttyACM0",
                chip="esp32-c3",
                bin_path=Path("/tmp/fake.bin"),
                mode="update",
                is_provisioned=False,
                force=False,
            )

    def test_flash_cancel_sends_sigterm(self):
        sent_signals: list[int] = []
        flasher = ESP32Flasher()

        class CancellablePopen:
            def __init__(self, cmd, **_kwargs):
                self._terminated = False
                self.stdout = self._gen()

            def _gen(self):
                yield "Writing at 0x00010000... (20 %)\n"
                flasher.cancel()

            def poll(self):
                return None if not self._terminated else -15

            def send_signal(self, sig):
                sent_signals.append(sig)
                self._terminated = True

            def wait(self):
                return -15

        with mock.patch("src.esp32_setup.flasher.subprocess.Popen", side_effect=CancellablePopen):
            with self.assertRaises(FlashCancelledError):
                flasher.flash(
                    port="/dev/ttyACM0",
                    chip="esp32-c3",
                    bin_path=Path("/tmp/app.bin"),
                    mode="update",
                    is_provisioned=True,
                )
        self.assertEqual(sent_signals, [signal.SIGTERM])


class TestUdevHelper(unittest.TestCase):
    def test_diff_new_ports_and_list_serial_ports(self):
        before = [SerialPortInfo(device="/dev/ttyUSB0", vid="10c4")]
        after = [
            SerialPortInfo(device="/dev/ttyUSB0", vid="10c4"),
            SerialPortInfo(device="/dev/ttyACM0", vid="303a", description="Espressif"),
        ]
        added = diff_new_ports(before, after)
        self.assertEqual([p.device for p in added], ["/dev/ttyACM0"])
        self.assertTrue(added[0].is_known_esp_vid)

        with tempfile.TemporaryDirectory() as tmpdir:
            dev_dir = Path(tmpdir) / "dev"
            sys_tty = Path(tmpdir) / "sys_tty"
            usb_dev = Path(tmpdir) / "usb1"
            dev_dir.mkdir()
            (dev_dir / "ttyACM0").touch()
            (dev_dir / "sda").touch()
            usb_dev.mkdir()
            (usb_dev / "idVendor").write_text("303a\n", encoding="utf-8")
            (usb_dev / "idProduct").write_text("1001\n", encoding="utf-8")
            (sys_tty / "ttyACM0").mkdir(parents=True)
            (sys_tty / "ttyACM0" / "device").symlink_to(usb_dev)

            ports = list_serial_ports(dev_dir=dev_dir, sys_tty_root=sys_tty)
            self.assertEqual(len(ports), 1)
            self.assertEqual(ports[0].vid, "303a")
            self.assertTrue(ports[0].is_known_esp_vid)

    def test_install_udev_rule_single_pkexec_call(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_script = Path(tmpdir) / "install_udev_rule.sh"
            fake_script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake_rule = Path(tmpdir) / "99-wt9011-esp32.rules"
            self.assertFalse(is_udev_rule_installed(fake_rule))

            with mock.patch("src.esp32_setup.udev_helper.shutil.which", return_value="/usr/bin/pkexec"):
                with mock.patch(
                    "src.esp32_setup.udev_helper.subprocess.run",
                    return_value=subprocess.CompletedProcess([], 0),
                ) as run_mock:
                    self.assertTrue(install_udev_rule_via_pkexec(fake_script))

            run_mock.assert_called_once()
            cmd = run_mock.call_args.args[0]
            self.assertEqual(cmd, ["pkexec", "/bin/sh", str(fake_script.resolve())])


class TestWifiProvisionerAndCli(unittest.TestCase):
    def test_wait_for_ssid_and_configure_nmcli_idempotent(self):
        calls: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            calls.append(cmd)
            if cmd[:4] == ["nmcli", "-t", "-f", "SSID"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="OtherNet\nWT9011-Relay-BEEF\n", stderr="")
            if cmd[:3] == ["nmcli", "con", "show"]:
                # First time absent, second time present
                show_count = sum(1 for c in calls if c[:3] == ["nmcli", "con", "show"])
                return subprocess.CompletedProcess(cmd, 10 if show_count == 1 else 0, stdout="", stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with mock.patch("src.esp32_setup.wifi_provisioner.shutil.which", return_value="/usr/bin/nmcli"):
            with mock.patch("src.esp32_setup.wifi_provisioner.subprocess.run", side_effect=fake_run):
                self.assertTrue(wait_for_ssid("WT9011-Relay-BEEF", timeout_s=2.0, sleep_fn=lambda _s: None))
                configure_nmcli_softap("WT9011-Relay-BEEF", "PassWord12345678", connect=True)
                configure_nmcli_softap("WT9011-Relay-BEEF", "NewPass123456789", connect=False)
                self.assertTrue(connect_existing_softap("WT9011-Relay-BEEF"))

        self.assertTrue(any(c[:3] == ["nmcli", "con", "add"] and "ipv4.never-default" in c for c in calls))
        self.assertTrue(any(c[:3] == ["nmcli", "con", "modify"] for c in calls))
        self.assertTrue(any(c == ["nmcli", "con", "up", "WT9011-Relay-BEEF"] for c in calls))

    def test_nmcli_missing_raises(self):
        with mock.patch("src.esp32_setup.wifi_provisioner.shutil.which", return_value=None):
            with self.assertRaises(NmcliNotFoundError):
                configure_nmcli_softap("WT9011-Relay-0001", "PassWord12345678")

    def test_probe_relay_udp_loopback_wtok(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        server.bind(("127.0.0.1", 0))
        port = server.getsockname()[1]
        server.settimeout(2.0)

        def responder():
            try:
                data, addr = server.recvfrom(64)
                if data == HEARTBEAT_PAYLOAD:
                    server.sendto(HEARTBEAT_ACK_PAYLOAD, addr)
            except OSError:
                pass
            finally:
                server.close()

        thread = threading.Thread(target=responder, daemon=True)
        thread.start()
        try:
            self.assertTrue(probe_relay_udp(host="127.0.0.1", port=port, attempts=2, timeout_s=0.5))
        finally:
            thread.join(timeout=2.0)

    def test_cli_update_mode_uses_connect_existing_softap(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_app = Path(tmpdir) / "esp32-s3-app.bin"
            fake_app.write_bytes(b"\x00" * 64)

            with (
                mock.patch("src.esp32_setup.__main__.check_port_access", return_value=True),
                mock.patch(
                    "src.esp32_setup.__main__.detect_chip",
                    return_value=ChipInfo(chip="esp32-s3", mac="AA:BB:CC:DD:12:34", is_provisioned=True),
                ),
                mock.patch("src.esp32_setup.__main__.ESP32Flasher.flash") as flash_mock,
                mock.patch("src.esp32_setup.__main__.wait_for_ssid", return_value=True),
                mock.patch("src.esp32_setup.__main__.connect_existing_softap", return_value=True) as conn_mock,
                mock.patch("src.esp32_setup.__main__.configure_nmcli_softap") as cfg_mock,
                mock.patch("src.esp32_setup.__main__.probe_relay_udp", return_value=True),
            ):
                rc = cli_main.main(["--port", "/dev/ttyACM0", "--bin", str(fake_app)])

            self.assertEqual(rc, 0)
            flash_mock.assert_called_once()
            self.assertEqual(flash_mock.call_args.kwargs["mode"], "update")
            conn_mock.assert_called_once_with("WT9011-Relay-1234")
            cfg_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
