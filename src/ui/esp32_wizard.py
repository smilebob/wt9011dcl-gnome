"""Modal 5-step GTK4/Libadwaita wizard for zero-CLI ESP32-S3 / ESP32-C3 relay onboarding."""

from pathlib import Path
import threading
from typing import Callable, List, Literal, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk

from ..esp32_setup import (
    BootloaderSyncError,
    ChipInfo,
    ESP32FlashError,
    ESP32Flasher,
    FirmwareDownloadError,
    FlashCancelledError,
    NmcliNotFoundError,
    PermissionDeniedError,
    PortBusyError,
    SerialPortInfo,
    UnsupportedChipError,
    build_nvs_partition,
    check_port_access,
    configure_nmcli_softap,
    connect_existing_softap,
    derive_ssid_from_mac,
    detect_chip,
    diff_new_ports,
    download_and_verify,
    generate_wpa2_password,
    install_udev_rule_via_pkexec,
    is_udev_rule_installed,
    list_serial_ports,
    probe_relay_udp,
    wait_for_ssid,
)


class ESP32SetupWizard(Adw.Window):
    """Linear 5-step modal wizard for setting up or updating an ESP32-S3/C3 WT9011DCL relay."""

    _STEPS = ("usb", "detect", "flash", "wifi", "probe")

    def __init__(self, transient_for: Optional[Gtk.Window] = None):
        super().__init__(
            transient_for=transient_for,
            modal=True,
            title="Configurer un relais ESP32",
            default_width=640,
            default_height=520,
        )

        self._closed = False
        self._flasher = ESP32Flasher()
        self._initial_ports: List[SerialPortInfo] = list_serial_ports()
        self._ports: List[SerialPortInfo] = list(self._initial_ports)
        self._selected_port: Optional[str] = None
        self._chip_info: Optional[ChipInfo] = None
        self._effective_mode: Literal["setup", "update", "nvs-only"] = "setup"
        self._local_bin_path: Optional[Path] = None
        self._ssid: str = ""
        self._password: Optional[str] = None

        self.connect("close-request", self._on_close_request)
        self._build_ui()
        self._refresh_ports()

    def _on_close_request(self, _win) -> bool:
        self._closed = True
        self._flasher.cancel()
        return False

    def _idle(self, callback: Callable, *args) -> None:
        def _guarded() -> bool:
            if not self._closed:
                callback(*args)
            return False

        GLib.idle_add(_guarded)

    def _build_ui(self) -> None:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(root)

        header = Adw.HeaderBar()
        self.step_label = Gtk.Label(label="Étape 1 / 5")
        self.step_label.add_css_class("dim-label")
        header.pack_start(self.step_label)
        root.append(header)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.stack.set_vexpand(True)
        self.stack.set_hexpand(True)

        self.stack.add_named(self._build_step_usb(), "usb")
        self.stack.add_named(self._build_step_detect(), "detect")
        self.stack.add_named(self._build_step_flash(), "flash")
        self.stack.add_named(self._build_step_wifi(), "wifi")
        self.stack.add_named(self._build_step_probe(), "probe")

        clamp = Adw.Clamp(maximum_size=600)
        clamp.set_child(self.stack)
        root.append(clamp)

    def _go_to(self, step_name: str) -> None:
        idx = self._STEPS.index(step_name) + 1
        self.step_label.set_text(f"Étape {idx} / {len(self._STEPS)}")
        self.stack.set_visible_child_name(step_name)

    def _make_page_box(self, title: str, subtitle: str) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        title_lbl = Gtk.Label(label=title, xalign=0.0, wrap=True)
        title_lbl.add_css_class("title-2")
        box.append(title_lbl)

        sub_lbl = Gtk.Label(label=subtitle, xalign=0.0, wrap=True)
        sub_lbl.add_css_class("dim-label")
        box.append(sub_lbl)
        return box

    # ------------------------------------------------------------------
    # Step 1: USB connection & udev permissions
    # ------------------------------------------------------------------
    def _build_step_usb(self) -> Gtk.Widget:
        box = self._make_page_box(
            "1. Branchez votre carte ESP32 en USB",
            "Connectez la carte ESP32-S3 ou ESP32-C3 au PC avec un câble USB de données (pas un câble de charge uniquement).",
        )

        port_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.port_dropdown = Gtk.DropDown.new_from_strings([])
        self.port_dropdown.set_hexpand(True)
        self.port_dropdown.connect("notify::selected", self._on_port_selected)
        port_row.append(self.port_dropdown)

        refresh_btn = Gtk.Button(label="Actualiser")
        refresh_btn.connect("clicked", lambda _b: self._refresh_ports())
        port_row.append(refresh_btn)
        box.append(port_row)

        self.usb_hint_label = Gtk.Label(
            label="Astuce ESP32-S3 : si la carte possède deux ports USB-C, utilisez le port marqué « USB » (ou « UART/COM »). Aucun port détecté ? Essayez un autre câble.",
            xalign=0.0,
            wrap=True,
        )
        self.usb_hint_label.add_css_class("dim-label")
        box.append(self.usb_hint_label)

        self.udev_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.udev_status_label = Gtk.Label(
            label="Autorisation système requise pour accéder au port série USB (et éviter le blocage par ModemManager).",
            xalign=0.0,
            wrap=True,
        )
        self.udev_box.append(self.udev_status_label)
        self.udev_btn = Gtk.Button(label="Autoriser le port USB (1 seul mot de passe)")
        self.udev_btn.connect("clicked", self._on_install_udev_clicked)
        self.udev_box.append(self.udev_btn)
        self.udev_box.set_visible(False)
        box.append(self.udev_box)

        spacer = Gtk.Box(vexpand=True)
        box.append(spacer)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self.usb_next_btn = Gtk.Button(label="Détecter la carte →")
        self.usb_next_btn.add_css_class("suggested-action")
        self.usb_next_btn.connect("clicked", self._on_start_detect)
        actions.append(self.usb_next_btn)
        box.append(actions)
        return box

    def _refresh_ports(self) -> None:
        self._ports = list_serial_ports()
        new_ports = {p.device for p in diff_new_ports(self._initial_ports, self._ports)}

        if not self._ports:
            self.port_dropdown.set_model(Gtk.StringList.new(["(Aucun port série détecté)"]))
            self._selected_port = None
            self.usb_next_btn.set_sensitive(False)
            self.udev_box.set_visible(not is_udev_rule_installed())
            return

        labels: List[str] = []
        best_idx = 0
        for idx, p in enumerate(self._ports):
            tag = " [NOUVEAU]" if p.device in new_ports else ""
            desc = f" — {p.description}" if p.description else ""
            labels.append(f"{p.device}{desc}{tag}")
            if p.device in new_ports or (p.is_known_esp_vid and best_idx == 0):
                best_idx = idx

        self.port_dropdown.set_model(Gtk.StringList.new(labels))
        self.port_dropdown.set_selected(best_idx)
        self._update_selected_port()

    def _on_port_selected(self, _dd, _pspec) -> None:
        self._update_selected_port()

    def _update_selected_port(self) -> None:
        idx = self.port_dropdown.get_selected()
        if not self._ports or idx < 0 or idx >= len(self._ports):
            self._selected_port = None
            self.usb_next_btn.set_sensitive(False)
            return
        self._selected_port = self._ports[idx].device
        has_access = check_port_access(self._selected_port)
        self.udev_box.set_visible((not has_access) or (not is_udev_rule_installed()))
        self.usb_next_btn.set_sensitive(True)

    def _on_install_udev_clicked(self, _btn) -> None:
        self.udev_btn.set_sensitive(False)
        self.udev_status_label.set_text("Installation de la règle udev en cours...")

        def worker():
            try:
                ok = install_udev_rule_via_pkexec()
            except Exception as err:
                self._idle(self._on_udev_done, False, str(err))
                return
            msg = "Règle udev installée. Rebranchez la carte si besoin." if ok else "Autorisation annulée ou échouée."
            self._idle(self._on_udev_done, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_udev_done(self, ok: bool, msg: str) -> None:
        self.udev_btn.set_sensitive(True)
        self.udev_status_label.set_text(msg)
        if ok:
            self._refresh_ports()

    # ------------------------------------------------------------------
    # Step 2: Chip & state detection + firmware source
    # ------------------------------------------------------------------
    def _build_step_detect(self) -> Gtk.Widget:
        box = self._make_page_box(
            "2. Détection de la carte et du firmware",
            "L'assistant identifie automatiquement le modèle (ESP32-S3 ou ESP32-C3) et vérifie si la carte est déjà configurée.",
        )

        self.detect_spinner = Gtk.Spinner()
        box.append(self.detect_spinner)

        self.detect_status_label = Gtk.Label(label="", xalign=0.0, wrap=True)
        box.append(self.detect_status_label)

        self.reset_wifi_btn = Gtk.Button(label="Réinitialiser le Wi-Fi (nouveau mot de passe)")
        self.reset_wifi_btn.set_visible(False)
        self.reset_wifi_btn.connect("clicked", self._on_switch_to_reset_wifi)
        box.append(self.reset_wifi_btn)

        local_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.local_bin_btn = Gtk.Button(label="Choisir un fichier .bin local (hors-ligne)...")
        self.local_bin_btn.connect("clicked", self._on_choose_local_bin)
        local_row.append(self.local_bin_btn)
        self.local_bin_label = Gtk.Label(label="Source : GitHub Releases (auto + cache)", xalign=0.0, wrap=True)
        self.local_bin_label.add_css_class("dim-label")
        local_row.append(self.local_bin_label)
        box.append(local_row)

        spacer = Gtk.Box(vexpand=True)
        box.append(spacer)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        back_btn = Gtk.Button(label="← Retour")
        back_btn.connect("clicked", lambda _b: self._go_to("usb"))
        actions.append(back_btn)

        self.detect_retry_btn = Gtk.Button(label="Réessayer")
        self.detect_retry_btn.connect("clicked", self._on_start_detect)
        actions.append(self.detect_retry_btn)

        self.flash_start_btn = Gtk.Button(label="Installer / Mettre à jour →")
        self.flash_start_btn.add_css_class("suggested-action")
        self.flash_start_btn.set_sensitive(False)
        self.flash_start_btn.connect("clicked", self._on_start_flash)
        actions.append(self.flash_start_btn)
        box.append(actions)
        return box

    def _on_start_detect(self, _btn) -> None:
        if not self._selected_port:
            return
        self._go_to("detect")
        self.detect_spinner.start()
        self.detect_status_label.set_text(f"Identification en cours sur {self._selected_port}...")
        self.flash_start_btn.set_sensitive(False)
        self.reset_wifi_btn.set_visible(False)

        port = self._selected_port

        def worker():
            try:
                info = detect_chip(port)
            except Exception as err:
                self._idle(self._on_detect_error, err)
                return
            self._idle(self._on_detect_success, info)

        threading.Thread(target=worker, daemon=True).start()

    def _on_detect_success(self, info: ChipInfo) -> None:
        self.detect_spinner.stop()
        self._chip_info = info
        self._ssid = derive_ssid_from_mac(info.mac)
        self._effective_mode = "update" if info.is_provisioned else "setup"

        if info.is_provisioned:
            mode_desc = "Carte déjà configurée → Mise à jour du firmware (Wi-Fi et mot de passe conservés)."
            self.flash_start_btn.set_label("Mettre à jour →")
            self.reset_wifi_btn.set_visible(True)
        else:
            mode_desc = "Carte vierge détectée → Première installation complète + génération Wi-Fi sécurisé."
            self.flash_start_btn.set_label("Installer →")
            self.reset_wifi_btn.set_visible(False)

        self.detect_status_label.set_text(
            f"Puce détectée : {info.chip.upper()}\n"
            f"Adresse MAC : {info.mac}\n"
            f"Réseau Wi-Fi du relais : {self._ssid}\n\n"
            f"{mode_desc}"
        )
        self.flash_start_btn.set_sensitive(True)

    def _on_detect_error(self, err: Exception) -> None:
        self.detect_spinner.stop()
        if isinstance(err, PermissionDeniedError):
            hint = "Accès refusé. Revenez à l'étape 1 et cliquez sur « Autoriser le port USB »."
        elif isinstance(err, PortBusyError):
            hint = "Port occupé (ModemManager). Revenez à l'étape 1, installez la règle udev et rebranchez la carte."
        elif isinstance(err, BootloaderSyncError):
            hint = "Maintenez le bouton BOOT enfoncé, appuyez brièvement sur RST, relâchez BOOT, puis cliquez sur Réessayer."
        elif isinstance(err, UnsupportedChipError):
            hint = str(err)
        else:
            hint = f"Erreur de détection : {err}"
        self.detect_status_label.set_text(hint)

    def _on_switch_to_reset_wifi(self, _btn) -> None:
        self._effective_mode = "nvs-only"
        self.flash_start_btn.set_label("Réinitialiser le Wi-Fi →")
        self.detect_status_label.set_text(
            f"Mode sélectionné : Réinitialisation Wi-Fi uniquement (partition NVS à 0x9000).\n"
            f"Un nouveau mot de passe aléatoire sera généré pour {self._ssid}."
        )

    def _on_choose_local_bin(self, _btn) -> None:
        dialog = Gtk.FileDialog(title="Sélectionner un firmware ESP32 (.bin)")
        dialog.open(self, None, self._on_local_bin_chosen)

    def _on_local_bin_chosen(self, dialog: Gtk.FileDialog, result) -> None:
        try:
            gfile = dialog.open_finish(result)
            if gfile and gfile.get_path():
                self._local_bin_path = Path(gfile.get_path())
                self.local_bin_label.set_text(f"Fichier local : {self._local_bin_path.name}")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Step 3: Download & Flash progress
    # ------------------------------------------------------------------
    def _build_step_flash(self) -> Gtk.Widget:
        box = self._make_page_box(
            "3. Programmation de la carte ESP32",
            "Ne débranchez pas le câble USB pendant l'écriture.",
        )

        self.flash_progress = Gtk.ProgressBar()
        self.flash_progress.set_show_text(True)
        box.append(self.flash_progress)

        self.flash_status_label = Gtk.Label(label="Préparation...", xalign=0.0, wrap=True)
        box.append(self.flash_status_label)

        boot_hint = Gtk.Label(
            label="Si le flash bloque au démarrage : maintenez BOOT, appuyez brièvement sur RST, puis relâchez BOOT.",
            xalign=0.0,
            wrap=True,
        )
        boot_hint.add_css_class("dim-label")
        box.append(boot_hint)

        spacer = Gtk.Box(vexpand=True)
        box.append(spacer)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self.flash_cancel_btn = Gtk.Button(label="Annuler")
        self.flash_cancel_btn.add_css_class("destructive-action")
        self.flash_cancel_btn.connect("clicked", lambda _b: self._flasher.cancel())
        actions.append(self.flash_cancel_btn)
        box.append(actions)
        return box

    def _on_start_flash(self, _btn) -> None:
        if not self._selected_port or not self._chip_info:
            return
        self._go_to("flash")
        self.flash_progress.set_fraction(0.0)
        self.flash_progress.set_text("0 %")
        self.flash_status_label.set_text("Téléchargement / préparation du firmware...")
        self.flash_cancel_btn.set_sensitive(True)

        port = self._selected_port
        chip_info = self._chip_info
        mode = self._effective_mode
        local_bin = self._local_bin_path

        def worker():
            try:
                password: Optional[str] = None
                nvs_bytes: Optional[bytes] = None
                bin_path: Optional[Path] = local_bin

                if mode in ("setup", "nvs-only"):
                    password = generate_wpa2_password()
                    self._idle(self.flash_status_label.set_text, "Génération de la partition Wi-Fi (NVS)...")
                    nvs_bytes = build_nvs_partition(self._ssid, password)

                if mode in ("setup", "update") and bin_path is None:
                    self._idle(self.flash_status_label.set_text, f"Téléchargement vérifié SHA-256 ({chip_info.chip})...")
                    bin_path = download_and_verify(chip_info.chip, mode)

                self._idle(self.flash_status_label.set_text, "Écriture sur la carte ESP32...")
                self._flasher.flash(
                    port=port,
                    chip=chip_info.chip,
                    bin_path=bin_path,
                    mode=mode,
                    nvs_bytes=nvs_bytes,
                    on_progress=lambda pct, _line: self._idle(self._on_flash_progress, pct),
                    is_provisioned=chip_info.is_provisioned,
                )
            except (ESP32FlashError, FirmwareDownloadError, RuntimeError, ValueError) as err:
                self._idle(self._on_flash_failed, err)
                return
            self._idle(self._on_flash_succeeded, password)

        threading.Thread(target=worker, daemon=True).start()

    def _on_flash_progress(self, pct: int) -> None:
        self.flash_progress.set_fraction(pct / 100.0)
        self.flash_progress.set_text(f"{pct} %")

    def _on_flash_failed(self, err: Exception) -> None:
        self.flash_cancel_btn.set_sensitive(False)
        if isinstance(err, FlashCancelledError):
            self.flash_status_label.set_text("Opération annulée. Vous pouvez revenir en arrière pour réessayer.")
        else:
            self.flash_status_label.set_text(f"Échec : {err}")
        self._go_to("detect")
        self.detect_status_label.set_text(f"Échec du flash : {err}")

    def _on_flash_succeeded(self, password: Optional[str]) -> None:
        self._password = password
        self.flash_progress.set_fraction(1.0)
        self.flash_progress.set_text("100 %")
        self._start_wifi_step()

    # ------------------------------------------------------------------
    # Step 4: Wi-Fi SoftAP connection (setup/nvs-only vs update)
    # ------------------------------------------------------------------
    def _build_step_wifi(self) -> Gtk.Widget:
        box = self._make_page_box(
            "4. Connexion au Wi-Fi du relais",
            "L'ESP32 redémarre et crée son réseau Wi-Fi local (sans couper votre accès Internet si vous avez Ethernet).",
        )

        self.wifi_spinner = Gtk.Spinner()
        box.append(self.wifi_spinner)

        self.wifi_status_label = Gtk.Label(label="", xalign=0.0, wrap=True)
        box.append(self.wifi_status_label)

        # Copyable SSID row
        self.ssid_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.ssid_value_label = Gtk.Label(label="", xalign=0.0, hexpand=True, selectable=True)
        self.ssid_row.append(self.ssid_value_label)
        copy_ssid_btn = Gtk.Button(label="Copier SSID")
        copy_ssid_btn.connect("clicked", lambda _b: self._copy_to_clipboard(self._ssid))
        self.ssid_row.append(copy_ssid_btn)
        box.append(self.ssid_row)

        # Copyable password row (hidden in update mode)
        self.pass_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.pass_value_label = Gtk.Label(label="", xalign=0.0, hexpand=True, selectable=True)
        self.pass_row.append(self.pass_value_label)
        copy_pass_btn = Gtk.Button(label="Copier mot de passe")
        copy_pass_btn.connect("clicked", lambda _b: self._copy_to_clipboard(self._password or ""))
        self.pass_row.append(copy_pass_btn)
        box.append(self.pass_row)

        self.wifi_preserved_label = Gtk.Label(
            label="Mot de passe Wi-Fi existant conservé sur l'ESP32 (non modifié lors d'une mise à jour).",
            xalign=0.0,
            wrap=True,
        )
        self.wifi_preserved_label.add_css_class("dim-label")
        self.wifi_preserved_label.set_visible(False)
        box.append(self.wifi_preserved_label)

        spacer = Gtk.Box(vexpand=True)
        box.append(spacer)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        self.wifi_retry_btn = Gtk.Button(label="Réessayer le Wi-Fi")
        self.wifi_retry_btn.connect("clicked", lambda _b: self._start_wifi_step())
        actions.append(self.wifi_retry_btn)

        self.wifi_next_btn = Gtk.Button(label="Vérifier le relais →")
        self.wifi_next_btn.add_css_class("suggested-action")
        self.wifi_next_btn.connect("clicked", self._on_start_probe)
        actions.append(self.wifi_next_btn)
        box.append(actions)
        return box

    def _copy_to_clipboard(self, text: str) -> None:
        display = Gdk.Display.get_default()
        if display and text:
            display.get_clipboard().set(text)

    def _start_wifi_step(self) -> None:
        self._go_to("wifi")
        self.wifi_spinner.start()
        self.ssid_value_label.set_text(f"Réseau (SSID) : {self._ssid}")

        is_update = self._effective_mode == "update"
        self.pass_row.set_visible(not is_update and bool(self._password))
        self.wifi_preserved_label.set_visible(is_update)
        if self._password and not is_update:
            self.pass_value_label.set_text(f"Mot de passe : {self._password}")

        self.wifi_status_label.set_text(f"Recherche du réseau Wi-Fi {self._ssid} (jusqu'à 15 s)...")
        ssid = self._ssid
        password = self._password

        def worker():
            try:
                found = wait_for_ssid(ssid, timeout_s=15.0)
                if not found:
                    self._idle(
                        self._on_wifi_done,
                        False,
                        f"Réseau '{ssid}' non détecté après 15 s. Appuyez brièvement sur RST ou débranchez/rebranchez l'ESP32, puis réessayez.",
                    )
                    return

                if is_update:
                    connected = connect_existing_softap(ssid)
                    if connected:
                        self._idle(self._on_wifi_done, True, f"Reconnecté au profil Wi-Fi existant '{ssid}'.")
                    else:
                        self._idle(
                            self._on_wifi_done,
                            False,
                            f"Profil '{ssid}' absent sur ce PC. Connectez-vous manuellement au réseau '{ssid}' dans les paramètres Wi-Fi avec votre mot de passe existant, puis cliquez sur « Vérifier le relais ».",
                        )
                else:
                    assert password is not None
                    configure_nmcli_softap(ssid, password, connect=True)
                    self._idle(self._on_wifi_done, True, f"Connecté automatiquement au relais '{ssid}'.")
            except (NmcliNotFoundError, RuntimeError) as err:
                self._idle(
                    self._on_wifi_done,
                    False,
                    f"{err}\nConnectez-vous manuellement au réseau '{ssid}' puis cliquez sur « Vérifier le relais ».",
                )

        threading.Thread(target=worker, daemon=True).start()

    def _on_wifi_done(self, _ok: bool, msg: str) -> None:
        self.wifi_spinner.stop()
        self.wifi_status_label.set_text(msg)

    # ------------------------------------------------------------------
    # Step 5: UDP WTHB -> WTOK verification
    # ------------------------------------------------------------------
    def _build_step_probe(self) -> Gtk.Widget:
        box = self._make_page_box(
            "5. Vérification de la liaison relais",
            "Envoi d'une sonde UDP (WTHB → WTOK) vers 192.168.4.1:5555.",
        )

        self.probe_spinner = Gtk.Spinner()
        box.append(self.probe_spinner)

        self.probe_status_label = Gtk.Label(label="", xalign=0.0, wrap=True)
        box.append(self.probe_status_label)

        spacer = Gtk.Box(vexpand=True)
        box.append(spacer)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        retry_btn = Gtk.Button(label="Relancer le test UDP")
        retry_btn.connect("clicked", self._on_start_probe)
        actions.append(retry_btn)

        close_btn = Gtk.Button(label="Terminer")
        close_btn.add_css_class("suggested-action")
        close_btn.connect("clicked", lambda _b: self.close())
        actions.append(close_btn)
        box.append(actions)
        return box

    def _on_start_probe(self, _btn) -> None:
        self._go_to("probe")
        self.probe_spinner.start()
        self.probe_status_label.set_text("Test de communication avec l'ESP32 (192.168.4.1:5555)...")

        def worker():
            ok = probe_relay_udp()
            self._idle(self._on_probe_done, ok)

        threading.Thread(target=worker, daemon=True).start()

    def _on_probe_done(self, ok: bool) -> None:
        self.probe_spinner.stop()
        if ok:
            self.probe_status_label.set_text(
                f"Relais prêt !\n\n"
                f"Votre ESP32 ({self._ssid}) répond correctement sur UDP 5555.\n"
                f"Sélectionnez « Relais ESP32 (UDP 5555) » dans le Mode Coach et démarrez votre séance."
            )
        else:
            self.probe_status_label.set_text(
                f"Aucune réponse WTOK reçue de 192.168.4.1:5555.\n"
                f"Vérifiez que votre PC est bien connecté au réseau Wi-Fi '{self._ssid}' puis cliquez sur « Relancer le test UDP »."
            )
