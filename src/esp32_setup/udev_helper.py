"""Linux serial port discovery, diffing, access checks, and single-prompt udev installation."""

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import subprocess
from typing import Iterable, List, Optional

KNOWN_ESP_VIDS: dict[str, str] = {
    "303a": "Espressif USB JTAG/Serial",
    "10c4": "Silicon Labs CP210x",
    "1a86": "WCH CH340/CH9102",
    "0403": "FTDI USB-UART",
}

UDEV_RULE_DST = Path("/etc/udev/rules.d/99-wt9011-esp32.rules")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
INSTALL_UDEV_SCRIPT = PROJECT_ROOT / "scripts" / "install_udev_rule.sh"


@dataclass(frozen=True)
class SerialPortInfo:
    """Metadata for a Linux USB-serial TTY device."""

    device: str
    vid: Optional[str] = None
    pid: Optional[str] = None
    description: str = ""

    @property
    def is_known_esp_vid(self) -> bool:
        return bool(self.vid and self.vid.lower() in KNOWN_ESP_VIDS)


def _read_sysfs_usb_ids(tty_name: str, sys_tty_root: Path) -> tuple[Optional[str], Optional[str], str]:
    """Walk sysfs parent chain of a TTY device to read USB idVendor/idProduct/product."""
    dev_link = sys_tty_root / tty_name / "device"
    if not dev_link.exists():
        return None, None, ""
    try:
        cur = dev_link.resolve()
    except OSError:
        return None, None, ""

    for _ in range(6):
        vid_file = cur / "idVendor"
        pid_file = cur / "idProduct"
        if vid_file.is_file():
            try:
                vid = vid_file.read_text(encoding="utf-8").strip().lower()
                pid = pid_file.read_text(encoding="utf-8").strip().lower() if pid_file.is_file() else None
                prod_file = cur / "product"
                product = prod_file.read_text(encoding="utf-8").strip() if prod_file.is_file() else ""
                if not product and vid in KNOWN_ESP_VIDS:
                    product = KNOWN_ESP_VIDS[vid]
                return vid, pid, product
            except OSError:
                return None, None, ""
        if cur.parent == cur:
            break
        cur = cur.parent
    return None, None, ""


def list_serial_ports(
    dev_dir: Path = Path("/dev"),
    sys_tty_root: Path = Path("/sys/class/tty"),
) -> List[SerialPortInfo]:
    """Return sorted list of Linux /dev/ttyACM* and /dev/ttyUSB* devices with USB metadata."""
    if not dev_dir.is_dir():
        return []
    devices = sorted(
        p for p in dev_dir.iterdir()
        if p.name.startswith(("ttyACM", "ttyUSB"))
    )
    results: List[SerialPortInfo] = []
    for dev_path in devices:
        vid, pid, desc = _read_sysfs_usb_ids(dev_path.name, sys_tty_root)
        results.append(SerialPortInfo(device=str(dev_path), vid=vid, pid=pid, description=desc))
    return results


def diff_new_ports(
    before: Iterable[SerialPortInfo],
    after: Iterable[SerialPortInfo],
) -> List[SerialPortInfo]:
    """Return ports present in `after` that were not present in `before`."""
    before_devices = {p.device for p in before}
    return [p for p in after if p.device not in before_devices]


def check_port_access(port: str) -> bool:
    """Return True if the current process has read+write access to `port`."""
    return os.path.exists(port) and os.access(port, os.R_OK | os.W_OK)


def is_udev_rule_installed(rule_path: Path = UDEV_RULE_DST) -> bool:
    """Return True if the WT9011DCL ESP32 udev rule file is already installed."""
    return rule_path.is_file()


def install_udev_rule_via_pkexec(script_path: Path = INSTALL_UDEV_SCRIPT) -> bool:
    """Install udev rules via a single pkexec prompt executing the fixed-path helper script.

    Returns True on success, False if the user cancelled Polkit auth (exit code 126/127)
    or if pkexec/script failed.
    """
    if not shutil.which("pkexec"):
        raise FileNotFoundError("pkexec introuvable sur ce système.")
    resolved = script_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Script d'installation udev introuvable : {resolved}")

    proc = subprocess.run(
        ["pkexec", "/bin/sh", str(resolved)],
        check=False,
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0
