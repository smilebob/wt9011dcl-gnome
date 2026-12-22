"""NetworkManager (nmcli) SoftAP provisioning and UDP WTHB->WTOK relay probe."""

import shutil
import socket
import subprocess
import time
from typing import Callable

from src.esp32_udp_source import HEARTBEAT_ACK_PAYLOAD, HEARTBEAT_PAYLOAD


class NmcliNotFoundError(RuntimeError):
    """Raised when NetworkManager's `nmcli` binary is unavailable."""


def _require_nmcli() -> str:
    path = shutil.which("nmcli")
    if not path:
        raise NmcliNotFoundError(
            "L'outil 'nmcli' (NetworkManager) est introuvable. Connectez-vous manuellement au Wi-Fi du relais."
        )
    return path


def wait_for_ssid(
    ssid: str,
    timeout_s: float = 15.0,
    poll_interval_s: float = 1.5,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    """Trigger `nmcli device wifi rescan` and poll until `ssid` appears or `timeout_s` expires."""
    _require_nmcli()
    deadline = time.monotonic() + timeout_s

    while True:
        subprocess.run(
            ["nmcli", "device", "wifi", "rescan"],
            check=False,
            capture_output=True,
            text=True,
        )
        listed = subprocess.run(
            ["nmcli", "-t", "-f", "SSID", "device", "wifi", "list"],
            check=False,
            capture_output=True,
            text=True,
        )
        if listed.returncode == 0:
            ssids = {line.strip() for line in listed.stdout.splitlines() if line.strip()}
            if ssid in ssids:
                return True

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        sleep_fn(min(poll_interval_s, remaining))


def configure_nmcli_softap(ssid: str, password: str, connect: bool = True) -> None:
    """Idempotently create or update a NetworkManager SoftAP profile and optionally connect."""
    _require_nmcli()

    exists = subprocess.run(
        ["nmcli", "con", "show", ssid],
        check=False,
        capture_output=True,
        text=True,
    )
    if exists.returncode == 0:
        cmd = [
            "nmcli",
            "con",
            "modify",
            ssid,
            "wifi-sec.key-mgmt",
            "wpa-psk",
            "wifi-sec.psk",
            password,
            "ipv4.never-default",
            "yes",
            "connection.autoconnect",
            "no",
        ]
    else:
        cmd = [
            "nmcli",
            "con",
            "add",
            "type",
            "wifi",
            "ifname",
            "*",
            "con-name",
            ssid,
            "ssid",
            ssid,
            "wifi-sec.key-mgmt",
            "wpa-psk",
            "wifi-sec.psk",
            password,
            "ipv4.never-default",
            "yes",
            "connection.autoconnect",
            "no",
        ]

    res = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Échec configuration profil NetworkManager '{ssid}' : {res.stderr.strip()}")

    if connect:
        up = subprocess.run(["nmcli", "con", "up", ssid], check=False, capture_output=True, text=True)
        if up.returncode != 0:
            raise RuntimeError(f"Échec connexion Wi-Fi '{ssid}' : {up.stderr.strip()}")


def connect_existing_softap(ssid: str) -> bool:
    """Bring up an existing NetworkManager profile without modifying it (used in `update` mode).

    Returns False if no profile named `ssid` exists on this host.
    """
    _require_nmcli()
    exists = subprocess.run(
        ["nmcli", "con", "show", ssid],
        check=False,
        capture_output=True,
        text=True,
    )
    if exists.returncode != 0:
        return False

    up = subprocess.run(["nmcli", "con", "up", ssid], check=False, capture_output=True, text=True)
    if up.returncode != 0:
        raise RuntimeError(f"Échec connexion au profil Wi-Fi existant '{ssid}' : {up.stderr.strip()}")
    return True


def probe_relay_udp(
    host: str = "192.168.4.1",
    port: int = 5555,
    attempts: int = 5,
    timeout_s: float = 1.0,
) -> bool:
    """Send `WTHB` over an ephemeral local UDP port and wait for a 4-byte `WTOK` ACK."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(timeout_s)
        for _ in range(max(1, attempts)):
            try:
                sock.sendto(HEARTBEAT_PAYLOAD, (host, port))
                data, _addr = sock.recvfrom(64)
                if data == HEARTBEAT_ACK_PAYLOAD:
                    return True
            except socket.timeout:
                continue
            except OSError:
                return False
    finally:
        sock.close()
    return False
