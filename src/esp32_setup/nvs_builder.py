"""ESP32 NVS v2 partition generator (via esp-idf-nvs-partition-gen) & board state detector."""

from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import string
import tempfile

NVS_NAMESPACE = "wt9011"
NVS_PARTITION_OFFSET = 0x9000
NVS_PARTITION_SIZE = 0x5000  # 20 KB (min_spiffs.csv)

_PART_TABLE_MAGIC = b"\xaa\x50"
_NVS_PAGE_SIZE = 4096
_NVS_PAGE_STATE_ACTIVE = 0xFFFFFFFE
_NVS_PAGE_STATE_FULL = 0xFFFFFFFC
_NVS_ENTRY_SIZE = 32
_NVS_ENTRIES_PER_PAGE = 126
_NVS_ENTRY_STATE_WRITTEN = 0b10
_NVS_TYPE_U8 = 0x01
_PASSWORD_ALPHABET = string.ascii_letters + string.digits


def derive_ssid_from_mac(mac: str) -> str:
    """Derive deterministic SoftAP SSID `WT9011-Relay-XXXX` from the last 4 uppercase hex digits."""
    cleaned = "".join(ch for ch in mac if ch in string.hexdigits).upper()
    if len(cleaned) < 4:
        raise ValueError(f"Adresse MAC invalide : {mac!r}")
    return f"WT9011-Relay-{cleaned[-4:]}"


def generate_wpa2_password(length: int = 16) -> str:
    """Generate a high-entropy WPA2 passphrase (>= 95 bits for length=16, 62-char alphabet)."""
    if length < 8 or length > 63:
        raise ValueError("La longueur d'un mot de passe WPA2 doit être comprise entre 8 et 63 caractères.")
    return "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(length))


def _escape_csv_value(value: str) -> str:
    if any(ch in value for ch in (",", '"', "\n", "\r")):
        raise ValueError("Les identifiants Wi-Fi ne doivent pas contenir de virgules, guillemets ou retours à la ligne.")
    return value


@dataclass
class _NvsGenArgs:
    """Minimal argument namespace expected by esp_idf_nvs_partition_gen.nvs_partition_gen.generate."""

    input: str
    output: str
    size: str
    version: int = 2
    outdir: str = ""


def build_nvs_partition(ssid: str, password: str, size: int = NVS_PARTITION_SIZE) -> bytes:
    """Build a valid ESP-IDF NVS v2 partition binary containing namespace `wt9011` (ssid, pass)."""
    if not ssid or len(ssid) > 32:
        raise ValueError("Le SSID Wi-Fi doit contenir entre 1 et 32 caractères.")
    if len(password) < 8 or len(password) > 63:
        raise ValueError("Le mot de passe WPA2 doit contenir entre 8 et 63 caractères.")
    if size < 0x3000 or (size % _NVS_PAGE_SIZE) != 0:
        raise ValueError("La taille de partition NVS doit être un multiple de 4096 octets (>= 0x3000).")

    safe_ssid = _escape_csv_value(ssid)
    safe_pass = _escape_csv_value(password)

    try:
        from esp_idf_nvs_partition_gen import nvs_partition_gen
    except ImportError as err:
        raise RuntimeError(
            "Le paquet 'esp-idf-nvs-partition-gen' est requis pour générer la partition NVS. "
            "Installez-le avec : pip install esp-idf-nvs-partition-gen"
        ) from err

    csv_content = (
        "key,type,encoding,value\n"
        f"{NVS_NAMESPACE},namespace,,\n"
        f"ssid,data,string,{safe_ssid}\n"
        f"pass,data,string,{safe_pass}\n"
    )

    with tempfile.TemporaryDirectory(prefix="wt9011_nvs_") as tmpdir:
        tmp_path = Path(tmpdir)
        os.chmod(tmp_path, 0o700)
        csv_path = tmp_path / "nvs.csv"
        bin_path = tmp_path / "nvs.bin"
        csv_path.write_text(csv_content, encoding="utf-8")

        args = _NvsGenArgs(
            input=str(csv_path),
            output=str(bin_path),
            size=hex(size),
            version=2,
            outdir=str(tmp_path),
        )
        nvs_partition_gen.generate(args)
        data = bin_path.read_bytes()

    if len(data) != size:
        raise RuntimeError(f"Taille NVS générée inattendue : {len(data)} octets (attendu {size}).")
    return data


def is_board_provisioned(part_header_32b: bytes, nvs_page0_4k: bytes) -> bool:
    """Detect whether an ESP32 already has a valid partition table and an active `wt9011` NVS namespace.

    Binary contract (ESP-IDF NVS v2):
    - `part_header_32b[:2] == b"\\xaa\\x50"` (valid ESP-IDF partition table entry magic at 0x8000)
    - `len(nvs_page0_4k) == 4096`
    - Page 0 state (uint32 LE at offset 0..4) is ACTIVE (0xFFFFFFFE) or FULL (0xFFFFFFFC)
    - Entry state bitmap at bytes 32..64 (2 bits per entry, LSB-first): entry is WRITTEN (0b10)
    - Entry at byte `64 + i * 32`: ns_index == 0, type == 0x01 (U8), key == b"wt9011" + 10*b"\\x00"
    """
    if len(part_header_32b) < 2 or part_header_32b[:2] != _PART_TABLE_MAGIC:
        return False
    if len(nvs_page0_4k) != _NVS_PAGE_SIZE:
        return False

    page_state = int.from_bytes(nvs_page0_4k[0:4], "little")
    if page_state not in (_NVS_PAGE_STATE_ACTIVE, _NVS_PAGE_STATE_FULL):
        return False

    bitmap = nvs_page0_4k[32:64]
    expected_key = NVS_NAMESPACE.encode("ascii").ljust(16, b"\x00")

    for idx in range(_NVS_ENTRIES_PER_PAGE):
        byte_idx = idx // 4
        bit_shift = (idx % 4) * 2
        entry_state = (bitmap[byte_idx] >> bit_shift) & 0b11
        if entry_state != _NVS_ENTRY_STATE_WRITTEN:
            continue

        entry_off = 64 + idx * _NVS_ENTRY_SIZE
        entry = nvs_page0_4k[entry_off : entry_off + _NVS_ENTRY_SIZE]
        if entry[0] == 0 and entry[1] == _NVS_TYPE_U8 and entry[8:24] == expected_key:
            return True

    return False
