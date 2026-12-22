"""CLI entry point (`python3 -m src.esp32_setup`) sharing the exact same core as the GTK4 wizard."""

import argparse
from pathlib import Path
import sys
from typing import Optional

from .flasher import ESP32FlashError, ESP32Flasher, detect_chip
from .nvs_builder import build_nvs_partition, derive_ssid_from_mac, generate_wpa2_password
from .release_client import FirmwareDownloadError, download_and_verify
from .udev_helper import (
    check_port_access,
    install_udev_rule_via_pkexec,
    list_serial_ports,
)
from .wifi_provisioner import (
    NmcliNotFoundError,
    configure_nmcli_softap,
    connect_existing_softap,
    probe_relay_udp,
    wait_for_ssid,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m src.esp32_setup",
        description="Assistant CLI de configuration et mise à jour du relais ESP32-S3/C3 WT9011DCL.",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "setup", "update", "nvs-only"),
        default="auto",
        help="Mode d'opération (par défaut : auto).",
    )
    parser.add_argument("--port", help="Port série ESP32 (ex: /dev/ttyACM0).")
    parser.add_argument("--bin", dest="bin_path", type=Path, help="Fichier firmware .bin local (mode hors-ligne).")
    parser.add_argument("--no-wifi", action="store_true", help="Ne pas configurer ni activer le profil Wi-Fi nmcli.")
    parser.add_argument("--probe-only", action="store_true", help="Tester uniquement la sonde UDP WTHB->WTOK.")
    parser.add_argument("--install-udev", action="store_true", help="Installer la règle udev via pkexec et quitter.")
    parser.add_argument("--force", action="store_true", help="Autoriser le mode update sur une carte vierge.")
    return parser


def _select_port(explicit_port: Optional[str]) -> str:
    if explicit_port:
        return explicit_port
    ports = list_serial_ports()
    esp_ports = [p for p in ports if p.is_known_esp_vid]
    candidates = esp_ports or ports
    if not candidates:
        raise RuntimeError("Aucun port série ESP32 détecté (/dev/ttyACM* ou /dev/ttyUSB*).")
    if len(candidates) > 1:
        names = ", ".join(p.device for p in candidates)
        raise RuntimeError(f"Plusieurs ports détectés ({names}). Précisez --port.")
    return candidates[0].device


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.install_udev:
        ok = install_udev_rule_via_pkexec()
        print("Règle udev installée." if ok else "Installation de la règle udev annulée ou échouée.")
        return 0 if ok else 1

    if args.probe_only:
        ok = probe_relay_udp()
        print("Relais prêt ! (WTOK reçu)" if ok else "Aucune réponse WTOK sur 192.168.4.1:5555.")
        return 0 if ok else 1

    try:
        port = _select_port(args.port)
        if not check_port_access(port):
            print(
                f"Erreur : accès refusé sur {port}. Exécutez avec --install-udev pour autoriser le port.",
                file=sys.stderr,
            )
            return 1

        print(f"[1/4] Détection de la puce sur {port}...")
        chip_info = detect_chip(port)
        state_str = "déjà configurée" if chip_info.is_provisioned else "vierge"
        print(f"      Puce : {chip_info.chip} | MAC : {chip_info.mac} | État : {state_str}")

        effective_mode = args.mode
        if effective_mode == "auto":
            effective_mode = "update" if chip_info.is_provisioned else "setup"
        print(f"      Mode sélectionné : {effective_mode}")

        ssid = derive_ssid_from_mac(chip_info.mac)
        password: Optional[str] = None
        nvs_bytes: Optional[bytes] = None
        bin_path: Optional[Path] = args.bin_path

        if effective_mode in ("setup", "nvs-only"):
            password = generate_wpa2_password()
            nvs_bytes = build_nvs_partition(ssid, password)

        if effective_mode in ("setup", "update") and bin_path is None:
            print(f"[2/4] Téléchargement du firmware ({chip_info.chip}, {effective_mode})...")
            bin_path = download_and_verify(chip_info.chip, effective_mode)
            print(f"      Firmware vérifié : {bin_path}")
        else:
            print("[2/4] Utilisation du binaire local / partition NVS.")

        print(f"[3/4] Flash en cours ({effective_mode})...")
        flasher = ESP32Flasher()
        flasher.flash(
            port=port,
            chip=chip_info.chip,
            bin_path=bin_path,
            mode=effective_mode,
            nvs_bytes=nvs_bytes,
            on_progress=lambda pct, _line: print(f"\r      Progression : {pct:3d}%", end="", flush=True),
            force=args.force,
            is_provisioned=chip_info.is_provisioned,
        )
        print("\n      Flash terminé.")

        if not args.no_wifi:
            print(f"[4/4] Recherche du réseau Wi-Fi {ssid}...")
            found = wait_for_ssid(ssid)
            if not found:
                print(
                    f"Avertissement : réseau '{ssid}' introuvable après 15 s. "
                    "Appuyez sur RST ou rebranchez l'ESP32.",
                    file=sys.stderr,
                )
            elif effective_mode == "update":
                connected = connect_existing_softap(ssid)
                if connected:
                    print(f"      Connecté au profil existant '{ssid}' (mot de passe conservé).")
                else:
                    print(
                        f"      Profil '{ssid}' absent sur ce PC (mot de passe existant conservé sur l'ESP32). "
                        "Connectez-vous manuellement."
                    )
            else:
                assert password is not None
                configure_nmcli_softap(ssid, password, connect=True)
                print(f"      Connecté à '{ssid}' (mot de passe : {password})")

            if probe_relay_udp():
                print("Relais prêt ! (WTOK reçu)")
            else:
                print("Avertissement : pas de réponse WTOK pour le moment.", file=sys.stderr)
        elif password is not None:
            print(f"Identifiants provisionnés — SSID : {ssid} | Mot de passe : {password}")

        return 0
    except (ESP32FlashError, FirmwareDownloadError, NmcliNotFoundError, RuntimeError, ValueError) as err:
        print(f"Erreur : {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
