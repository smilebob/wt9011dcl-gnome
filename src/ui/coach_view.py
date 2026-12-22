"""
High-contrast GTK4/Libadwaita Coach View for real-time equine locomotion monitoring.
Designed for 2m outdoor readability (28-36pt typography, WCAG AAA >= 7:1 contrast).
"""

import os
from typing import Callable, List, Optional

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from ..equine.models import (
    BaselineState,
    CanterLead,
    Gait,
    LocomotionSnapshot,
    SignalState,
    TrackContext,
)
from ..storage.horse_store import HorseProfile, HorseStore

SOURCE_KEYS = ["ble", "esp32_udp", "simulator", "csv_replay"]
SOURCE_LABELS = [
    "BLE direct PC",
    "Relais ESP32 (UDP 5555)",
    "Simulateur hors-ligne",
    "Relecture CSV",
]


class CoachView(Gtk.Box):
    """Glanceable real-time equestrian coaching dashboard."""

    def __init__(
        self,
        horse_store: HorseStore,
        on_source_changed: Callable[[str, Optional[str]], None],
        on_session_toggle: Callable[[bool, Optional[HorseProfile], str, Optional[str]], bool],
        on_calibrate: Callable[[], None],
        on_horse_selected: Callable[[Optional[HorseProfile]], None],
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.set_margin_top(16)
        self.set_margin_bottom(16)
        self.set_margin_start(16)
        self.set_margin_end(16)

        self.horse_store = horse_store
        self._on_source_changed = on_source_changed
        self._on_session_toggle = on_session_toggle
        self._on_calibrate = on_calibrate
        self._on_horse_selected = on_horse_selected

        self._horses: List[HorseProfile] = []
        self._session_active = False
        self._selected_csv_path: Optional[str] = None

        self._build_toolbar()
        self._build_counter_canter_banner()
        self._build_main_cards()
        self._build_signal_bar()

        self.refresh_horses()

    def _build_toolbar(self) -> None:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        bar.set_hexpand(True)

        horse_lbl = Gtk.Label(label="Cheval :")
        horse_lbl.add_css_class("heading")
        bar.append(horse_lbl)

        self.horse_dropdown = Gtk.DropDown.new_from_strings([])
        self.horse_dropdown.set_size_request(170, -1)
        self.horse_dropdown.connect("notify::selected", self._on_horse_dropdown_changed)
        bar.append(self.horse_dropdown)

        add_horse_btn = Gtk.Button(label="+ Profil")
        add_horse_btn.connect("clicked", self._on_add_horse_clicked)
        bar.append(add_horse_btn)

        src_lbl = Gtk.Label(label="Source :")
        src_lbl.add_css_class("heading")
        src_lbl.set_margin_start(10)
        bar.append(src_lbl)

        self.source_dropdown = Gtk.DropDown.new_from_strings(SOURCE_LABELS)
        self.source_dropdown.connect("notify::selected", self._on_source_dropdown_changed)
        bar.append(self.source_dropdown)

        self.csv_btn = Gtk.Button(label="Choisir CSV...")
        self.csv_btn.set_visible(False)
        self.csv_btn.connect("clicked", self._on_choose_csv_clicked)
        bar.append(self.csv_btn)

        self.esp32_wizard_btn = Gtk.Button(label="Configurer ESP32...")
        self.esp32_wizard_btn.set_visible(False)
        self.esp32_wizard_btn.set_action_name("app.open_esp32_wizard")
        bar.append(self.esp32_wizard_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        bar.append(spacer)

        self.calib_btn = Gtk.Button(label="Calibrer (3 s)")
        self.calib_btn.connect("clicked", lambda _b: self._on_calibrate())
        bar.append(self.calib_btn)

        self.session_btn = Gtk.Button(label="Démarrer séance")
        self.session_btn.add_css_class("suggested-action")
        self.session_btn.connect("clicked", self._on_session_btn_clicked)
        bar.append(self.session_btn)

        self.append(bar)

    def _build_counter_canter_banner(self) -> None:
        self.counter_canter_banner = Gtk.Label(label="CONTRE-GALOP DÉTECTÉ")
        self.counter_canter_banner.add_css_class("coach-counter-canter-banner")
        self.counter_canter_banner.set_visible(False)
        self.append(self.counter_canter_banner)

    def _build_main_cards(self) -> None:
        grid = Gtk.Grid(column_spacing=16, row_spacing=16)
        grid.set_column_homogeneous(True)
        grid.set_row_homogeneous(True)
        grid.set_vexpand(True)
        grid.set_hexpand(True)

        gait_card = self._make_card("ALLURE")
        self.gait_label = Gtk.Label(label="INCONNU")
        self.gait_label.add_css_class("coach-gait-label")
        gait_card.append(self.gait_label)
        self.calib_status_label = Gtk.Label(label="Non calibré — maintenir 3 s à l'arrêt")
        self.calib_status_label.add_css_class("coach-sub-label")
        gait_card.append(self.calib_status_label)
        grid.attach(gait_card, 0, 0, 1, 1)

        track_card = self._make_card("PISTE & PIED DE GALOP")
        self.track_label = Gtk.Label(label="DROITE")
        self.track_label.add_css_class("coach-metric-label")
        track_card.append(self.track_label)
        self.lead_label = Gtk.Label(label="Pied : —")
        self.lead_label.add_css_class("coach-sub-label")
        track_card.append(self.lead_label)
        grid.attach(track_card, 1, 0, 1, 1)

        sym_card = self._make_card("SYMÉTRIE VS HISTORIQUE")
        self.baseline_badge = Gtk.Label(label="APPRENTISSAGE RÉFÉRENCE (0/5)")
        self.baseline_badge.add_css_class("coach-badge-warn")
        sym_card.append(self.baseline_badge)
        self.symmetry_detail_label = Gtk.Label(label="Indice SI : —   |   Z-score : —")
        self.symmetry_detail_label.add_css_class("coach-sub-label")
        sym_card.append(self.symmetry_detail_label)
        grid.attach(sym_card, 0, 1, 2, 1)

        self.append(grid)

    def _build_signal_bar(self) -> None:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        bar.add_css_class("card-frame")

        self.hz_label = Gtk.Label(label="Fréquence : 0.0 Hz")
        bar.append(self.hz_label)

        self.loss_label = Gtk.Label(label="Perte : 0.0 %")
        bar.append(self.loss_label)

        self.signal_badge = Gtk.Label(label="SIGNAL OK")
        self.signal_badge.add_css_class("coach-badge-ok")
        bar.append(self.signal_badge)

        self.diagonal_badge = Gtk.Label(label="Biais diagonal non isolé")
        self.diagonal_badge.add_css_class("coach-badge-warn")
        self.diagonal_badge.set_visible(False)
        bar.append(self.diagonal_badge)

        self.append(bar)

    def _make_card(self, title: str) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.add_css_class("coach-card")
        card.set_valign(Gtk.Align.FILL)
        card.set_halign(Gtk.Align.FILL)
        lbl = Gtk.Label(label=title)
        lbl.add_css_class("coach-card-title")
        lbl.set_halign(Gtk.Align.START)
        card.append(lbl)
        return card

    def refresh_horses(self, select_id: Optional[int] = None) -> None:
        self._horses = self.horse_store.list_horses()
        names = [h.name for h in self._horses] if self._horses else ["(Aucun cheval)"]
        self.horse_dropdown.set_model(Gtk.StringList.new(names))
        if select_id is not None:
            for idx, horse in enumerate(self._horses):
                if horse.id == select_id:
                    self.horse_dropdown.set_selected(idx)
                    break
        elif self._horses:
            self.horse_dropdown.set_selected(0)
        self._on_horse_selected(self.get_selected_horse())

    def get_selected_horse(self) -> Optional[HorseProfile]:
        if not self._horses:
            return None
        idx = self.horse_dropdown.get_selected()
        if 0 <= idx < len(self._horses):
            return self._horses[idx]
        return None

    def get_selected_source_key(self) -> str:
        idx = self.source_dropdown.get_selected()
        if 0 <= idx < len(SOURCE_KEYS):
            return SOURCE_KEYS[idx]
        return "ble"

    def schedule_snapshot_update(self, snapshot: LocomotionSnapshot) -> None:
        """Thread-safe entrypoint for EquineLocomotionEngine callbacks."""
        GLib.idle_add(self._apply_snapshot, snapshot)

    def _apply_snapshot(self, snap: LocomotionSnapshot) -> bool:
        self.gait_label.set_text(snap.gait.value)
        self.calib_status_label.set_text(
            "Calibré (+X avant)" if snap.is_calibrated else "Non calibré — maintenir 3 s à l'arrêt"
        )

        track_text = {
            TrackContext.STRAIGHT: "LIGNE DROITE",
            TrackContext.LEFT_TURN: "PISTE À GAUCHE",
            TrackContext.RIGHT_TURN: "PISTE À DROITE",
        }[snap.track_context]
        self.track_label.set_text(track_text)

        if snap.gait == Gait.CANTER and snap.canter_lead != CanterLead.UNKNOWN:
            conf_pct = int(round(snap.canter_lead_confidence * 100))
            self.lead_label.set_text(f"Galop : {snap.canter_lead.value} ({conf_pct} %)")
        else:
            self.lead_label.set_text("Galop : —")

        self.counter_canter_banner.set_visible(snap.is_counter_canter)

        for cls in ("coach-badge-ok", "coach-badge-warn", "coach-badge-alert"):
            self.baseline_badge.remove_css_class(cls)

        if snap.baseline_state == BaselineState.LEARNING:
            self.baseline_badge.set_text(
                f"APPRENTISSAGE RÉFÉRENCE ({snap.baseline_sessions_count}/{snap.baseline_required_sessions})"
            )
            self.baseline_badge.add_css_class("coach-badge-warn")
        elif snap.baseline_state == BaselineState.NORMAL:
            self.baseline_badge.set_text("SYMÉTRIE NORMALE")
            self.baseline_badge.add_css_class("coach-badge-ok")
        elif snap.baseline_state == BaselineState.WARNING:
            self.baseline_badge.set_text("SURVEILLANCE ASYMÉTRIE")
            self.baseline_badge.add_css_class("coach-badge-warn")
        else:
            self.baseline_badge.set_text("ALERTE DÉRIVE D'ASYMÉTRIE")
            self.baseline_badge.add_css_class("coach-badge-alert")

        si_txt = f"{snap.symmetry_index:+.3f}" if snap.symmetry_index is not None else "—"
        z_txt = f"{snap.z_score:.2f}σ" if snap.z_score is not None else "—"
        self.symmetry_detail_label.set_text(f"Indice SI : {si_txt}   |   Z-score : {z_txt}")

        self.hz_label.set_text(f"Fréquence : {snap.sample_rate_hz:.1f} Hz")
        self.loss_label.set_text(f"Perte : {snap.packet_loss_pct:.1f} %")

        for cls in ("coach-badge-ok", "coach-badge-warn", "coach-badge-alert"):
            self.signal_badge.remove_css_class(cls)
        if snap.signal_state == SignalState.OK:
            self.signal_badge.set_text("SIGNAL OK")
            self.signal_badge.add_css_class("coach-badge-ok")
        elif snap.signal_state == SignalState.GIRTH_SLIP:
            self.signal_badge.set_text("GLISSEMENT SANGLE")
            self.signal_badge.add_css_class("coach-badge-warn")
        else:
            self.signal_badge.set_text("SIGNAL DÉGRADÉ")
            self.signal_badge.add_css_class("coach-badge-alert")

        self.diagonal_badge.set_visible(snap.diagonal_bias_unisolated)
        return False

    def _on_horse_dropdown_changed(self, _dd, _pspec) -> None:
        self._on_horse_selected(self.get_selected_horse())

    def _on_source_dropdown_changed(self, _dd, _pspec) -> None:
        key = self.get_selected_source_key()
        self.csv_btn.set_visible(key == "csv_replay")
        self.esp32_wizard_btn.set_visible(key == "esp32_udp")
        self._on_source_changed(key, self._selected_csv_path)

    def _on_choose_csv_clicked(self, _btn) -> None:
        dialog = Gtk.FileDialog(title="Sélectionner un fichier CSV de séance")
        parent = self.get_root()
        dialog.open(parent if isinstance(parent, Gtk.Window) else None, None, self._on_csv_chosen)

    def _on_csv_chosen(self, dialog: Gtk.FileDialog, result) -> None:
        try:
            gfile = dialog.open_finish(result)
            if gfile:
                self._selected_csv_path = gfile.get_path()
                self.csv_btn.set_label(os.path.basename(self._selected_csv_path))
                self._on_source_changed("csv_replay", self._selected_csv_path)
        except Exception:
            pass

    def _on_session_btn_clicked(self, _btn) -> None:
        target_active = not self._session_active
        ok = self._on_session_toggle(
            target_active,
            self.get_selected_horse(),
            self.get_selected_source_key(),
            self._selected_csv_path,
        )
        if ok:
            self._session_active = target_active
            if self._session_active:
                self.session_btn.set_label("Arrêter séance")
                self.session_btn.remove_css_class("suggested-action")
                self.session_btn.add_css_class("destructive-action")
            else:
                self.session_btn.set_label("Démarrer séance")
                self.session_btn.remove_css_class("destructive-action")
                self.session_btn.add_css_class("suggested-action")

    def _on_add_horse_clicked(self, _btn) -> None:
        parent = self.get_root()
        win = Adw.Window(
            transient_for=parent if isinstance(parent, Gtk.Window) else None,
            modal=True,
            title="Nouveau profil cheval",
            default_width=360,
            default_height=220,
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)

        name_entry = Gtk.Entry(placeholder_text="Nom du cheval (ex. Eclipse)")
        notes_entry = Gtk.Entry(placeholder_text="Notes (discipline, race...)")
        box.append(name_entry)
        box.append(notes_entry)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_halign(Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Annuler")
        cancel_btn.connect("clicked", lambda _b: win.close())
        save_btn = Gtk.Button(label="Créer")
        save_btn.add_css_class("suggested-action")

        def on_save(_b):
            name = name_entry.get_text().strip()
            if not name:
                return
            try:
                created = self.horse_store.create_horse(name, notes_entry.get_text())
                self.refresh_horses(select_id=created.id)
                win.close()
            except Exception:
                pass

        save_btn.connect("clicked", on_save)
        btn_row.append(cancel_btn)
        btn_row.append(save_btn)
        box.append(btn_row)

        win.set_content(box)
        win.present()
