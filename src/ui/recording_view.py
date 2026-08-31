"""
Recording & CSV Log View for WT9011DCL application.
Wrapped in Gtk.ScrolledWindow.
"""

import time
import os

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GLib

from ..recorder import DataRecorder


class RecordingView(Gtk.ScrolledWindow):
    def __init__(self, recorder: DataRecorder):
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

        self.recorder = recorder
        self.timer_source_id = None

        self._build_ui(box)

    def _build_ui(self, main_box):
        # 1. Main Recording Controls Header
        rec_group = Adw.PreferencesGroup()
        rec_group.set_title("Enregistreur de Données Télémétriques (CSV)")

        self.status_row = Adw.ActionRow(title="Statut d'Enregistrement", subtitle="Inactif / En attente")
        self.rec_badge = Gtk.Image.new_from_icon_name("media-record-symbolic")
        self.status_row.add_prefix(self.rec_badge)

        self.duration_row = Adw.ActionRow(title="Durée de la Session", subtitle="00:00:00")
        self.samples_row = Adw.ActionRow(title="Échantillons Capturés", subtitle="0 points (0 Hz)")

        rec_group.add(self.status_row)
        rec_group.add(self.duration_row)
        rec_group.add(self.samples_row)

        main_box.append(rec_group)

        # Buttons Row
        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        
        self.start_stop_btn = Gtk.Button(label="🔴 Démarrer Enregistrement")
        self.start_stop_btn.add_css_class("suggested-action")
        self.start_stop_btn.connect("clicked", self._on_toggle_recording)

        self.export_btn = Gtk.Button(label="💾 Exporter le fichier CSV")
        self.export_btn.set_sensitive(False)
        self.export_btn.connect("clicked", self._on_export_clicked)

        btn_box.append(self.start_stop_btn)
        btn_box.append(self.export_btn)
        main_box.append(btn_box)

        # CSV Schema Information Box
        info_group = Adw.PreferencesGroup()
        info_group.set_title("Format d'Exportation CSV")
        
        info_row = Adw.ActionRow(
            title="Colonnes Incluses dans le CSV",
            subtitle="Timestamp, Elapsed_Sec, Accel (X,Y,Z), Gyro (X,Y,Z), Angles (Roll,Pitch,Yaw), Mag (X,Y,Z), Quaternions (Q0..Q3), Temp, Battery_V"
        )
        info_group.add(info_row)
        main_box.append(info_group)

    def _on_toggle_recording(self, btn):
        if not self.recorder.is_recording:
            # Start
            self.recorder.start()
            self.start_stop_btn.set_label("⏹️ Arrêter l'Enregistrement")
            self.start_stop_btn.remove_css_class("suggested-action")
            self.start_stop_btn.add_css_class("destructive-action")
            self.status_row.set_subtitle("Enregistrement en cours...")
            self.export_btn.set_sensitive(False)

            self.timer_source_id = GLib.timeout_add(500, self._update_timer)
        else:
            # Stop
            count = self.recorder.stop()
            if self.timer_source_id:
                GLib.source_remove(self.timer_source_id)
                self.timer_source_id = None

            self.start_stop_btn.set_label("🔴 Démarrer Enregistrement")
            self.start_stop_btn.remove_css_class("destructive-action")
            self.start_stop_btn.add_css_class("suggested-action")
            self.status_row.set_subtitle(f"Enregistrement terminé ({count} points enregistrés).")
            
            if count > 0:
                self.export_btn.set_sensitive(True)

    def _update_timer(self) -> bool:
        if not self.recorder.is_recording:
            return False

        dur = self.recorder.get_duration()
        count = self.recorder.get_count()

        hours = int(dur // 3600)
        minutes = int((dur % 3600) // 60)
        seconds = int(dur % 60)
        self.duration_row.set_subtitle(f"{hours:02d}:{minutes:02d}:{seconds:02d}")

        freq = count / max(0.1, dur)
        self.samples_row.set_subtitle(f"{count} points ({freq:.1f} Hz)")

        return True

    def _on_export_clicked(self, btn):
        dialog = Gtk.FileDialog()
        dialog.set_title("Enregistrer l'exportation CSV WT9011DCL")
        dialog.set_initial_name("wt9011dcl_telemetry.csv")

        def save_finish_cb(dialog, result):
            try:
                gfile = dialog.save_finish(result)
                if gfile:
                    path = gfile.get_path()
                    if path:
                        success = self.recorder.export_csv(path)
                        if success:
                            self.status_row.set_subtitle(f"Exportation réussie: {os.path.basename(path)}")
            except Exception as e:
                print(f"Export dialog cancelled or error: {e}")

        dialog.save(self.get_root(), None, save_finish_cb)
