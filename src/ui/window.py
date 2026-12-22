"""
Main Application Window for WT9011DCL GNOME Application.
Integrates Libadwaita ViewStack navigation, HeaderBar, and Menu actions.
"""

import os
import time
from datetime import datetime
from typing import Optional

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, Gio, GObject

from ..logger import get_logger
from ..protocol import SensorData
from ..ble_manager import BLEManager
from ..esp32_udp_source import ESP32UDPSource
from ..csv_replay_source import CSVReplaySource
from ..simulator import SensorSimulator
from ..recorder import DataRecorder
from ..equine.engine import EquineLocomotionEngine
from ..storage.horse_store import HorseProfile, HorseStore

from .coach_view import CoachView
from .dashboard import DashboardView
from .curves_view import CurvesView
from .orientation_view import OrientationView
from .compass_view import CompassView
from .scanner_view import ScannerView
from .recording_view import RecordingView
from .help_view import HelpView

logger = get_logger("window")


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app)
        self.set_title("Moniteur WT9011DCL - WitMotion 9-Axes Télémétrie")
        self.set_default_size(1050, 720)

        # Core Backend Services
        self.ble_manager = BLEManager()
        self.esp32_source = ESP32UDPSource(on_ui_data_cb=self._on_sensor_data)
        self.csv_replay_source = CSVReplaySource(on_ui_data_cb=self._on_sensor_data)
        self.simulator = SensorSimulator()
        self.recorder = DataRecorder()
        self.horse_store = HorseStore()
        self.equine_engine = EquineLocomotionEngine()

        self._active_source_key = "ble"
        self._coach_session_horse: Optional[HorseProfile] = None
        self._coach_session_started_at: float = 0.0
        self._coach_session_csv_path: str = ""

        # Connect Backend Signals (lossless path -> recorder + equine DSP; decimated path -> UI)
        self.ble_manager.add_callback(self._on_sensor_data)
        self.ble_manager.register_lossless_callback(self._on_lossless_sample)
        self.esp32_source.register_lossless_callback(self._on_lossless_sample)
        self.csv_replay_source.register_lossless_callback(self._on_lossless_sample)
        self.simulator.add_callback(self._on_simulator_data)

        self._build_ui()

        # Connect Window Close Handler for Clean BLE Disconnect
        self.connect("close-request", self._on_close_request)

    def _build_ui(self):
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_content(main_box)

        # 1. HeaderBar with Title ViewSwitcher
        header_bar = Adw.HeaderBar()

        self.view_switcher_title = Adw.ViewSwitcherTitle()
        self.view_switcher_title.set_title("WT9011DCL Moniteur")
        header_bar.set_title_widget(self.view_switcher_title)

        # Primary Menu (Three Dots)
        menu_button = Gtk.MenuButton()
        menu_button.set_icon_name("open-menu-symbolic")

        menu = Gio.Menu()

        nav_section = Gio.Menu()
        nav_section.append("🐎 Mode Coach Équin", "app.goto_coach")
        nav_section.append("📶 Scanner / Connecter BLE", "app.goto_scan")
        nav_section.append("❓ Aide & Documentation", "app.goto_help")
        menu.append_section(None, nav_section)

        calib_section = Gio.Menu()
        calib_section.append("📡 Configurer un relais ESP32...", "app.open_esp32_wizard")
        calib_section.append("⚡ Calibrer Accéléromètre (A plat)", "app.calibrate_accel")
        calib_section.append("🔄 Calibrer Gyroscope (Zéro)", "app.calibrate_gyro")
        calib_section.append("🧲 Calibrer Magnétomètre (Boussole 3D)", "app.calibrate_mag")
        menu.append_section(None, calib_section)

        about_section = Gio.Menu()
        about_section.append("À propos du Moniteur WT9011DCL", "app.about")
        menu.append_section(None, about_section)

        menu_button.set_menu_model(menu)
        header_bar.pack_end(menu_button)

        main_box.append(header_bar)

        # 2. Main ViewStack Pages
        self.view_stack = Adw.ViewStack()
        self.view_stack.set_vexpand(True)
        self.view_stack.set_hexpand(True)
        self.view_switcher_title.set_stack(self.view_stack)

        # Instantiate View Pages
        self.dashboard_view = DashboardView()
        self.coach_view = CoachView(
            horse_store=self.horse_store,
            on_source_changed=self._on_coach_source_changed,
            on_session_toggle=self._on_coach_session_toggle,
            on_calibrate=self._on_coach_calibrate,
            on_horse_selected=self._on_coach_horse_selected,
        )
        self.equine_engine.set_on_snapshot(self.coach_view.schedule_snapshot_update)
        self.curves_view = CurvesView()
        self.orientation_view = OrientationView()
        self.compass_view = CompassView()
        self.scanner_view = ScannerView(self.ble_manager, self.simulator)
        self.recording_view = RecordingView(self.recorder)
        self.help_view = HelpView()

        # Add View Pages to ViewStack (keep "dashboard" as default startup tab)
        page_dash = self.view_stack.add_titled(self.dashboard_view, "dashboard", "Tableau de Bord")
        page_dash.set_icon_name("utilities-system-monitor-symbolic")

        page_coach = self.view_stack.add_titled(self.coach_view, "coach", "Mode Coach")
        page_coach.set_icon_name("starred-symbolic")

        page_curves = self.view_stack.add_titled(self.curves_view, "curves", "Courbes 60FPS")
        page_curves.set_icon_name("media-graph-symbolic")

        page_3d = self.view_stack.add_titled(self.orientation_view, "orientation", "Vue 3D")
        page_3d.set_icon_name("view-cubes-symbolic")

        page_comp = self.view_stack.add_titled(self.compass_view, "compass", "Boussole")
        page_comp.set_icon_name("compass-symbolic")

        page_scan = self.view_stack.add_titled(self.scanner_view, "scanner", "Bluetooth BLE")
        page_scan.set_icon_name("bluetooth-active-symbolic")

        page_rec = self.view_stack.add_titled(self.recording_view, "recording", "Enregistreur CSV")
        page_rec.set_icon_name("document-save-symbolic")

        page_help = self.view_stack.add_titled(self.help_view, "help", "Aide & Guide")
        page_help.set_icon_name("help-faq-symbolic")

        main_box.append(self.view_stack)

        # 3. Responsive ViewSwitcherBar for narrow windows
        self.view_switcher_bar = Adw.ViewSwitcherBar()
        self.view_switcher_bar.set_stack(self.view_stack)
        self.view_switcher_title.bind_property(
            "title-visible",
            self.view_switcher_bar,
            "reveal",
            GObject.BindingFlags.SYNC_CREATE
        )
        main_box.append(self.view_switcher_bar)

    def show_page(self, page_name: str):
        """Switches the ViewStack to display the specified page by name."""
        self.view_stack.set_visible_child_name(page_name)

    def calibrate_accel(self):
        self.ble_manager.calibrate_accel()
        self.show_toast("Commande d'étalonnage accéléromètre transmise (maintenir à plat).")

    def calibrate_gyro(self):
        self.ble_manager.calibrate_gyro()
        self.show_toast("Commande de réinitialisation du gyroscope transmise.")

    def calibrate_mag(self):
        self.ble_manager.calibrate_mag()
        self.show_toast("Étalonnage magnétomètre démarré. Tournez le capteur en 8 dans l'air.")

    def show_toast(self, message: str):
        overlay = Adw.ToastOverlay()
        toast = Adw.Toast.new(message)
        toast.set_timeout(3)

        child = self.get_content()
        if isinstance(child, Gtk.Widget) and not isinstance(child, Adw.ToastOverlay):
            self.set_content(overlay)
            overlay.set_child(child)
            overlay.add_toast(toast)
        elif isinstance(child, Adw.ToastOverlay):
            child.add_toast(toast)

    def _on_lossless_sample(self, data: SensorData):
        """Lossless telemetry tap feeding async CSV recorder and equine DSP thread before UI decimation."""
        self.recorder.add_sample(data)
        self.equine_engine.enqueue(data)

    def _on_simulator_data(self, data: SensorData):
        """Preserves recording and equine analysis when running in offline simulation mode."""
        self._on_lossless_sample(data)
        self._on_sensor_data(data)

    def _on_sensor_data(self, data: SensorData):
        """Decimated GTK UI handler updating the 7 technical views."""
        self.dashboard_view.update_data(data)
        self.curves_view.add_data(data)
        self.orientation_view.set_angles(data.roll, data.pitch, data.yaw)
        self.compass_view.set_data(data)

    def _on_coach_horse_selected(self, horse: Optional[HorseProfile]):
        if horse is not None:
            baseline = self.horse_store.get_horse_baseline(horse.id)
            self.equine_engine.set_baseline(baseline)

    def _on_coach_source_changed(self, source_key: str, csv_path: Optional[str]):
        self._active_source_key = source_key
        if source_key == "csv_replay" and csv_path:
            self.csv_replay_source.set_csv_path(csv_path)

    def _on_coach_calibrate(self):
        self.equine_engine.start_calibration()
        self.show_toast("Calibration 3 s démarrée — maintenir le cheval à l'arrêt.")

    def _on_coach_session_toggle(
        self,
        start: bool,
        horse: Optional[HorseProfile],
        source_key: str,
        csv_path: Optional[str],
    ) -> bool:
        if start:
            if horse is None:
                self.show_toast("Créez ou sélectionnez d'abord un profil cheval.")
                return False
            if source_key == "csv_replay" and (not csv_path or not os.path.isfile(csv_path)):
                self.show_toast("Sélectionnez un fichier CSV valide pour la relecture.")
                return False

            baseline = self.horse_store.get_horse_baseline(horse.id)
            self.equine_engine.set_baseline(baseline)
            self.equine_engine.start()

            self._coach_session_horse = horse
            self._coach_session_started_at = time.time()
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            target_csv = os.path.join(self.horse_store.sessions_dir_for_horse(horse.id), f"{stamp}.csv")
            self._coach_session_csv_path = target_csv
            if source_key != "csv_replay":
                self.recorder.start_recording(target_csv)
            else:
                self._coach_session_csv_path = csv_path or ""

            if source_key == "esp32_udp":
                self.simulator.stop()
                self.csv_replay_source.stop()
                self.esp32_source.start()
            elif source_key == "csv_replay":
                self.simulator.stop()
                self.esp32_source.stop()
                self.csv_replay_source.set_csv_path(csv_path or "")
                self.csv_replay_source.start()
            elif source_key == "simulator":
                self.esp32_source.stop()
                self.csv_replay_source.stop()
                self.simulator.start()
            else:
                self.esp32_source.stop()
                self.csv_replay_source.stop()

            self.show_toast(f"Séance démarrée pour {horse.name} ({source_key}).")
            return True

        # Stop active session and persist summary
        self.esp32_source.stop()
        self.csv_replay_source.stop()
        if self.recorder.is_recording:
            self.recorder.stop_recording()
        summary = self.equine_engine.stop()
        if self._coach_session_horse is not None:
            self.horse_store.save_session(
                horse_id=self._coach_session_horse.id,
                started_at=self._coach_session_started_at,
                ended_at=time.time(),
                source_type=source_key,
                csv_path=self._coach_session_csv_path,
                summary=summary,
            )
            self.show_toast(
                f"Séance enregistrée ({summary.stride_count} foulées, référence={'oui' if summary.valid_for_baseline else 'non'})."
            )
        self._coach_session_horse = None
        return True

    def _on_close_request(self, win):
        logger.info("Fermeture de la fenêtre principale. Arrêt des services backend...")
        self.esp32_source.stop()
        self.csv_replay_source.stop()
        self.simulator.stop()
        self.equine_engine.stop()
        self.recorder.stop_recording()
        self.ble_manager.shutdown()
        return False
