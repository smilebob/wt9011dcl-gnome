"""
Bluetooth LE Scanner & Connection view for WT9011DCL sensor.
Wrapped in Gtk.ScrolledWindow.
"""

from typing import Dict, Any, Callable, Optional

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GLib


class DeviceRow(Adw.ActionRow):
    def __init__(self, device_info: Dict[str, Any], on_connect_cb: Callable[[Any], None]):
        super().__init__()
        self.device_info = device_info
        self.on_connect_cb = on_connect_cb

        name = device_info.get("name", "Inconnu")
        addr = device_info.get("address", "")
        rssi = device_info.get("rssi", -100)
        is_wt = device_info.get("is_wt901", False)

        self.set_title(f"{name} {'⭐ (WT9011)' if is_wt else ''}")
        self.set_subtitle(f"Adresse: {addr}  |  Signal RSSI: {rssi} dBm")

        icon_name = "bluetooth-active-symbolic" if is_wt else "bluetooth-symbolic"
        icon = Gtk.Image.new_from_icon_name(icon_name)
        self.add_prefix(icon)

        connect_btn = Gtk.Button(label="Se Connecter")
        connect_btn.add_css_class("suggested-action")
        connect_btn.connect("clicked", lambda b: self.on_connect_cb(device_info["device"]))
        self.add_suffix(connect_btn)


class ScannerView(Gtk.ScrolledWindow):
    def __init__(self, ble_manager, sim_manager):
        super().__init__()
        self.set_vexpand(True)
        self.set_hexpand(True)
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(900)
        self.set_child(clamp)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        clamp.set_child(box)

        self.ble_manager = ble_manager
        self.sim_manager = sim_manager

        self.discovered_devices = {}
        self.on_connect_target_cb: Optional[Callable[[Any], None]] = None
        self.on_sim_toggle_cb: Optional[Callable[[bool], None]] = None

        self._build_ui(box)
        self._connect_signals()

    def _build_ui(self, main_box):
        # 1. Mode Switcher Group (Bluetooth vs Simulation)
        mode_group = Adw.PreferencesGroup()
        mode_group.set_title("Mode de Fonctionnement")

        self.sim_switch_row = Adw.SwitchRow()
        self.sim_switch_row.set_title(" Mode Simulation (Démonstration Hors-Ligne)")
        self.sim_switch_row.set_subtitle("Génère des données de capteur virtuelles si aucun appareil Bluetooth n'est disponible")
        mode_group.add(self.sim_switch_row)

        main_box.append(mode_group)

        # 2. Bluetooth Connection Status Header
        status_group = Adw.PreferencesGroup()
        status_group.set_title("Gestion Connexion Bluetooth BLE")

        self.status_row = Adw.ActionRow(title="Statut Connexion", subtitle="Non connecté")
        self.spinner = Gtk.Spinner()
        self.status_row.add_suffix(self.spinner)

        self.scan_btn = Gtk.Button(label="🔍 Lancer la Recherche BLE")
        self.scan_btn.add_css_class("suggested-action")
        self.scan_btn.connect("clicked", self._on_scan_clicked)

        self.disconnect_btn = Gtk.Button(label="Déconnecter")
        self.disconnect_btn.add_css_class("destructive-action")
        self.disconnect_btn.set_sensitive(False)
        self.disconnect_btn.connect("clicked", self._on_disconnect_clicked)

        status_group.add(self.status_row)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        btn_box.set_margin_top(8)
        btn_box.append(self.scan_btn)
        btn_box.append(self.disconnect_btn)
        
        main_box.append(status_group)
        main_box.append(btn_box)

        # 3. Discovered Devices List Group
        self.devices_group = Adw.PreferencesGroup()
        self.devices_group.set_title("Périphériques Détectés à Proximité")
        main_box.append(self.devices_group)

    def _connect_signals(self):
        self.sim_switch_row.connect("notify::active", self._on_sim_toggled)
        self.ble_manager.set_on_device_found(self._on_device_found)
        self.ble_manager.set_on_status_change(self.update_status)

    def set_callbacks(self, on_connect, on_sim_toggle):
        self.on_connect_target_cb = on_connect
        self.on_sim_toggle_cb = on_sim_toggle

    def _on_sim_toggled(self, row, param):
        is_active = row.get_active()
        if self.on_sim_toggle_cb:
            self.on_sim_toggle_cb(is_active)
        
        if is_active:
            self.update_status("connected", "Mode Simulation Actif (Génération 50 Hz)")
            self.scan_btn.set_sensitive(False)
        else:
            self.update_status("disconnected", "Mode Bluetooth sélectionné.")
            self.scan_btn.set_sensitive(True)

    def _on_scan_clicked(self, btn):
        self.discovered_devices.clear()

        for child in list(self.devices_group):
            if isinstance(child, DeviceRow):
                self.devices_group.remove(child)

        self.ble_manager.start_scan(duration_sec=8)

    def _on_disconnect_clicked(self, btn):
        if self.sim_switch_row.get_active():
            self.sim_switch_row.set_active(False)
        else:
            self.ble_manager.disconnect()

    def _on_device_found(self, dev_info: Dict[str, Any]):
        addr = dev_info.get("address")
        if addr in self.discovered_devices:
            return

        self.discovered_devices[addr] = dev_info
        row = DeviceRow(dev_info, on_connect_cb=self._connect_to_device)
        self.devices_group.add(row)

    def _connect_to_device(self, device):
        if self.sim_switch_row.get_active():
            self.sim_switch_row.set_active(False)

        if self.on_connect_target_cb:
            self.on_connect_target_cb(device)

    def update_status(self, status: str, msg: str):
        self.status_row.set_subtitle(msg)

        if status == "scanning":
            self.spinner.start()
            self.scan_btn.set_sensitive(False)
        elif status == "scan_done":
            self.spinner.stop()
            self.scan_btn.set_sensitive(True)
        elif status in ["connecting"]:
            self.spinner.start()
            self.scan_btn.set_sensitive(False)
            self.disconnect_btn.set_sensitive(False)
        elif status in ["connected", "streaming"]:
            self.spinner.stop()
            self.scan_btn.set_sensitive(False)
            self.disconnect_btn.set_sensitive(True)
        elif status in ["disconnected", "error"]:
            self.spinner.stop()
            self.scan_btn.set_sensitive(True)
            self.disconnect_btn.set_sensitive(False)
