#!/usr/bin/env python3
"""
WT9011DCL GNOME Application Entry Point
"""

import sys
import os

from src.logger import setup_logging, get_logger

# Initialize Logger immediately at start
logger = setup_logging()
logger.info("Initialisation de l'application GNOME...")

try:
    import gi
    gi.require_version('Gtk', '4.0')
    gi.require_version('Adw', '1')
    from gi.repository import Gtk, Adw, Gio, Gdk
    logger.info("Bibliothèques PyGObject / GTK4 / Libadwaita chargées avec succès.")
except Exception as e:
    logger.error(f"Échec de chargement des bibliothèques GTK4/Adw: {e}")
    sys.exit(1)

from src.ui.window import MainWindow
from src.ui.esp32_wizard import ESP32SetupWizard


class WT9011Application(Adw.Application):
    def __init__(self):
        super().__init__(
            application_id=None,
            flags=Gio.ApplicationFlags.NON_UNIQUE
        )
        self._esp32_wizard = None
        logger.info("Instance Adw.Application créée (application_id=None, NON_UNIQUE).")

    def do_activate(self):
        logger.info("Méthode do_activate() déclenchée par GTK.")
        win = self.props.active_window
        if not win:
            logger.info("Création de la fenêtre principale MainWindow...")
            self._load_css()
            win = MainWindow(self)
            win.set_application(self)
            logger.info("MainWindow créée et associée à l'application.")

        self._setup_actions(win)
        win.set_visible(True)
        win.present()
        logger.info("Fenêtre principale affichée à l'écran (win.set_visible(True) & win.present()).")

    def do_shutdown(self):
        logger.info("Signal de fermeture globale reçu (do_shutdown). Nettoyage final...")
        Adw.Application.do_shutdown(self)

    def _load_css(self):
        css_provider = Gtk.CssProvider()
        css_path = os.path.join(os.path.dirname(__file__), "style.css")
        if os.path.exists(css_path):
            logger.info(f"Chargement des styles CSS depuis {css_path}")
            css_provider.load_from_path(css_path)
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(),
                css_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )
        else:
            logger.warning(f"Fichier de style CSS introuvable: {css_path}")

    def _setup_actions(self, win: MainWindow):
        logger.info("Configuration des actions de menu...")

        # Navigation actions
        goto_coach_action = Gio.SimpleAction.new("goto_coach", None)
        goto_coach_action.connect("activate", lambda a, p: win.show_page("coach"))
        self.add_action(goto_coach_action)

        goto_scan_action = Gio.SimpleAction.new("goto_scan", None)
        goto_scan_action.connect("activate", lambda a, p: win.show_page("scanner"))
        self.add_action(goto_scan_action)

        goto_help_action = Gio.SimpleAction.new("goto_help", None)
        goto_help_action.connect("activate", lambda a, p: win.show_page("help"))
        self.add_action(goto_help_action)

        # About action
        about_action = Gio.SimpleAction.new("about", None)
        about_action.connect("activate", lambda a, p: self._show_about_dialog(win))
        self.add_action(about_action)

        # Calibrate Accel action
        calib_accel_action = Gio.SimpleAction.new("calibrate_accel", None)
        calib_accel_action.connect("activate", lambda a, p: win.calibrate_accel())
        self.add_action(calib_accel_action)

        # Calibrate Gyro action
        calib_gyro_action = Gio.SimpleAction.new("calibrate_gyro", None)
        calib_gyro_action.connect("activate", lambda a, p: win.calibrate_gyro())
        self.add_action(calib_gyro_action)

        # Calibrate Mag action
        calib_mag_action = Gio.SimpleAction.new("calibrate_mag", None)
        calib_mag_action.connect("activate", lambda a, p: win.calibrate_mag())
        self.add_action(calib_mag_action)

        # ESP32 Zero-CLI Setup Wizard action
        esp32_wizard_action = Gio.SimpleAction.new("open_esp32_wizard", None)
        esp32_wizard_action.connect("activate", lambda a, p: self._open_esp32_wizard(win))
        self.add_action(esp32_wizard_action)

    def _open_esp32_wizard(self, win: MainWindow):
        if self._esp32_wizard is not None:
            self._esp32_wizard.present()
            return
        wizard = ESP32SetupWizard(transient_for=win)
        wizard.connect("destroy", lambda _w: setattr(self, "_esp32_wizard", None))
        self._esp32_wizard = wizard
        wizard.present()

    def _show_about_dialog(self, win):
        logger.info("Ouverture du dialogue À propos...")
        about = Adw.AboutWindow(
            transient_for=win,
            application_name="Moniteur WT9011DCL",
            application_icon="bluetooth-active-symbolic",
            developer_name="Équipe de Développement GNOME",
            version="1.0.0",
            copyright="© 2026 WT9011DCL Monitor",
            comments="Application GNOME moderne pour la lecture télémétrique et la visualisation de courbes du module Bluetooth 9-axes WitMotion WT9011DCL.",
            website="https://github.com/witmotion/WT9011DCL",
            issue_url="https://github.com/witmotion/WT9011DCL/issues",
            license_type=Gtk.License.GPL_3_0
        )
        about.present()


def main():
    logger.info("Lancement de app.run()...")
    app = WT9011Application()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
