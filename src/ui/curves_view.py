"""
Real-time Curves Plotting View for GNOME GTK4 application.
Uses native GTK4 Cairo DrawingArea for 100% reliable 60fps rendering.
Supports Angle, Acceleration, Gyroscope, Magnetometer (Hx, Hy, Hz), Temp, and Multi-Dashboard view.
"""

from collections import deque
import math
import time
from typing import Optional, List, Tuple

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GLib, Gdk
import cairo

from ..protocol import SensorData
from ..logger import get_logger

logger = get_logger("curves")

COLOR_BG = (0.12, 0.12, 0.12)       # #1e1e1e
COLOR_GRID = (0.22, 0.22, 0.22)     # #383838
COLOR_TEXT = (0.88, 0.88, 0.88)     # #e0e0e0
COLOR_X = (0.21, 0.52, 0.89)        # Blue #3584e4
COLOR_Y = (0.18, 0.76, 0.49)        # Green #2ec27e
COLOR_Z = (0.88, 0.11, 0.14)        # Red #e01b24
COLOR_MAG = (0.85, 0.45, 0.95)      # Purple
COLOR_TEMP = (1.0, 0.47, 0.0)       # Orange #ff7800


class CurvesView(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.set_margin_start(16)
        self.set_margin_end(16)
        self.set_margin_top(16)
        self.set_margin_bottom(16)

        self.max_points = 1000
        self.window_seconds = 10.0
        self.is_paused = False

        # Telemetry deque buffers
        self.timestamps = deque(maxlen=self.max_points)
        self.ax_data = deque(maxlen=self.max_points)
        self.ay_data = deque(maxlen=self.max_points)
        self.az_data = deque(maxlen=self.max_points)

        self.gx_data = deque(maxlen=self.max_points)
        self.gy_data = deque(maxlen=self.max_points)
        self.gz_data = deque(maxlen=self.max_points)

        self.roll_data = deque(maxlen=self.max_points)
        self.pitch_data = deque(maxlen=self.max_points)
        self.yaw_data = deque(maxlen=self.max_points)

        self.hx_data = deque(maxlen=self.max_points)
        self.hy_data = deque(maxlen=self.max_points)
        self.hz_data = deque(maxlen=self.max_points)

        self.temp_data = deque(maxlen=self.max_points)

        self.active_category = "angle"  # "angle", "accel", "gyro", "mag", "temp", "all"

        self._build_ui()

    def _build_ui(self):
        # Action Bar Controls
        controls_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        controls_box.set_halign(Gtk.Align.CENTER)

        self.type_dropdown = Gtk.DropDown.new_from_strings([
            "📐 Angles (Roll, Pitch, Yaw)",
            "🚀 Accélération (Ax, Ay, Az)",
            "🔄 Gyroscope (Gx, Gy, Gz)",
            "🧲 Champ Magnétique (Hx, Hy, Hz)",
            "🌡️ Température (°C)",
            "📊 Dashboard Multi-courbes"
        ])
        self.type_dropdown.set_selected(0)
        self.type_dropdown.connect("notify::selected", self._on_category_changed)

        window_label = Gtk.Label(label="Fne. temporelle:")
        self.window_dropdown = Gtk.DropDown.new_from_strings([
            "5 secondes",
            "10 secondes",
            "30 secondes",
            "60 secondes"
        ])
        self.window_dropdown.set_selected(1)
        self.window_dropdown.connect("notify::selected", self._on_window_changed)

        self.pause_btn = Gtk.Button(label="⏸️ Pause")
        self.pause_btn.connect("clicked", self._on_pause_clicked)

        clear_btn = Gtk.Button(label="🗑️ Effacer")
        clear_btn.connect("clicked", self._on_clear_clicked)

        controls_box.append(self.type_dropdown)
        controls_box.append(window_label)
        controls_box.append(self.window_dropdown)
        controls_box.append(self.pause_btn)
        controls_box.append(clear_btn)

        self.append(controls_box)

        # Drawing Area Container Frame
        self.canvas_frame = Gtk.Frame()
        self.canvas_frame.set_vexpand(True)
        self.canvas_frame.set_hexpand(True)
        
        self.drawing_area = Gtk.DrawingArea()
        self.drawing_area.set_draw_func(self._on_draw)
        self.canvas_frame.set_child(self.drawing_area)

        self.append(self.canvas_frame)

    def _on_category_changed(self, dropdown, param):
        idx = dropdown.get_selected()
        cats = ["angle", "accel", "gyro", "mag", "temp", "all"]
        if idx < len(cats):
            self.active_category = cats[idx]
            logger.info(f"Catégorie de courbe sélectionnée: {self.active_category}")
            self.drawing_area.queue_draw()

    def _on_window_changed(self, dropdown, param):
        idx = dropdown.get_selected()
        times = [5.0, 10.0, 30.0, 60.0]
        if idx < len(times):
            self.window_seconds = times[idx]
            logger.info(f"Fenêtre temporelle ajustée à {self.window_seconds}s")
            self.drawing_area.queue_draw()

    def _on_pause_clicked(self, button):
        self.is_paused = not self.is_paused
        if self.is_paused:
            self.pause_btn.set_label("▶️ Reprendre")
        else:
            self.pause_btn.set_label("⏸️ Pause")

    def _on_clear_clicked(self, button):
        self.timestamps.clear()
        self.ax_data.clear()
        self.ay_data.clear()
        self.az_data.clear()
        self.gx_data.clear()
        self.gy_data.clear()
        self.gz_data.clear()
        self.roll_data.clear()
        self.pitch_data.clear()
        self.yaw_data.clear()
        self.hx_data.clear()
        self.hy_data.clear()
        self.hz_data.clear()
        self.temp_data.clear()
        self.drawing_area.queue_draw()

    def add_data(self, data: SensorData):
        if self.is_paused:
            return

        self.timestamps.append(data.timestamp)
        self.ax_data.append(data.ax)
        self.ay_data.append(data.ay)
        self.az_data.append(data.az)

        self.gx_data.append(data.gx)
        self.gy_data.append(data.gy)
        self.gz_data.append(data.gz)

        self.roll_data.append(data.roll)
        self.pitch_data.append(data.pitch)
        self.yaw_data.append(data.yaw)

        self.hx_data.append(data.hx)
        self.hy_data.append(data.hy)
        self.hz_data.append(data.hz)

        self.temp_data.append(data.temperature)

        self.drawing_area.queue_draw()

    def _on_draw(self, area, cr: cairo.Context, width: int, height: int):
        # 1. Fill Dark Background
        cr.set_source_rgb(*COLOR_BG)
        cr.paint()

        if not self.timestamps or len(self.timestamps) < 2:
            cr.set_source_rgb(*COLOR_TEXT)
            cr.set_font_size(14)
            cr.move_to(width / 2 - 120, height / 2)
            cr.show_text("En attente de télémétrie du capteur...")
            return

        margin_left = 60
        margin_right = 30
        margin_top = 40
        margin_bottom = 40

        w_chart = width - margin_left - margin_right
        h_chart = height - margin_top - margin_bottom

        if w_chart <= 10 or h_chart <= 10:
            return

        t_now = self.timestamps[-1]
        t_start = t_now - self.window_seconds

        valid_indices = [i for i, t in enumerate(self.timestamps) if t >= t_start]
        if len(valid_indices) < 2:
            return

        if self.active_category == "all":
            # 3 Stacked Subpanels
            sub_h = (h_chart - 30) / 3
            self._draw_sub_panel(cr, margin_left, margin_top, w_chart, sub_h, valid_indices, t_start, t_now,
                                 [("Ax", self.ax_data, COLOR_X), ("Ay", self.ay_data, COLOR_Y), ("Az", self.az_data, COLOR_Z)],
                                 "Accélération (g) [Gravité 1.0g Inclus]")

            self._draw_sub_panel(cr, margin_left, margin_top + sub_h + 15, w_chart, sub_h, valid_indices, t_start, t_now,
                                 [("Gx", self.gx_data, COLOR_X), ("Gy", self.gy_data, COLOR_Y), ("Gz", self.gz_data, COLOR_Z)],
                                 "Gyroscope (°/s)")

            self._draw_sub_panel(cr, margin_left, margin_top + (sub_h + 15) * 2, w_chart, sub_h, valid_indices, t_start, t_now,
                                 [("Roll", self.roll_data, COLOR_X), ("Pitch", self.pitch_data, COLOR_Y), ("Yaw", self.yaw_data, COLOR_Z)],
                                 "Angles (°)")

        else:
            # Single Full-screen Plot
            series = []
            title = ""
            unit = ""
            if self.active_category == "angle":
                series = [("Roulis (Roll X)", self.roll_data, COLOR_X),
                          ("Tangage (Pitch Y)", self.pitch_data, COLOR_Y),
                          ("Lacet (Yaw Z)", self.yaw_data, COLOR_Z)]
                title = "Orientation Angulaire WT9011DCL"
                unit = "Degrés (°)"
            elif self.active_category == "accel":
                series = [("Ax", self.ax_data, COLOR_X),
                          ("Ay", self.ay_data, COLOR_Y),
                          ("Az", self.az_data, COLOR_Z)]
                title = "Accéléromètre Triaxial (Gravité 1.0g Inclus)"
                unit = "Accélération (g)"
            elif self.active_category == "gyro":
                series = [("Gx", self.gx_data, COLOR_X),
                          ("Gy", self.gy_data, COLOR_Y),
                          ("Gz", self.gz_data, COLOR_Z)]
                title = "Gyromètre Triaxial 2000°/s"
                unit = "Vitesse angulaire (°/s)"
            elif self.active_category == "mag":
                series = [("Hx", self.hx_data, COLOR_X),
                          ("Hy", self.hy_data, COLOR_Y),
                          ("Hz", self.hz_data, COLOR_Z)]
                title = "Champ Magnétique Triaxial (Magnétomètre)"
                unit = "Micro-Tesla (µT)"
            elif self.active_category == "temp":
                series = [("Température", self.temp_data, COLOR_TEMP)]
                title = "Température Interne du Capteur"
                unit = "Température (°C)"

            self._draw_single_panel(cr, margin_left, margin_top, w_chart, h_chart, valid_indices, t_start, t_now, series, title, unit)

    def _draw_single_panel(self, cr, x0, y0, w, h, indices, t_start, t_now, series, title, unit):
        cr.set_source_rgb(*COLOR_TEXT)
        cr.set_font_size(13)
        cr.move_to(x0, y0 - 12)
        cr.show_text(f"{title} ({unit})")

        all_vals = []
        for name, data_deque, color in series:
            for idx in indices:
                all_vals.append(data_deque[idx])

        min_val = min(all_vals) if all_vals else -1.0
        max_val = max(all_vals) if all_vals else 1.0

        if abs(max_val - min_val) < 0.001:
            min_val -= 1.0
            max_val += 1.0
        
        span = max_val - min_val
        min_val -= span * 0.1
        max_val += span * 0.1

        cr.set_line_width(0.8)
        grid_ticks = 5
        for i in range(grid_ticks + 1):
            y_ratio = i / grid_ticks
            py = y0 + h * (1.0 - y_ratio)
            val = min_val + y_ratio * (max_val - min_val)

            cr.set_source_rgb(*COLOR_GRID)
            cr.move_to(x0, py)
            cr.line_to(x0 + w, py)
            cr.stroke()

            cr.set_source_rgb(*COLOR_TEXT)
            cr.set_font_size(10)
            cr.move_to(x0 - 48, py + 3)
            cr.show_text(f"{val:+.1f}")

        x_ticks = 5
        for i in range(x_ticks + 1):
            x_ratio = i / x_ticks
            px = x0 + w * x_ratio
            sec_val = -self.window_seconds * (1.0 - x_ratio)

            cr.set_source_rgb(*COLOR_GRID)
            cr.move_to(px, y0)
            cr.line_to(px, y0 + h)
            cr.stroke()

            cr.set_source_rgb(*COLOR_TEXT)
            cr.set_font_size(10)
            cr.move_to(px - 10, y0 + h + 18)
            cr.show_text(f"{sec_val:.0f}s")

        cr.set_source_rgb(*COLOR_GRID)
        cr.rectangle(x0, y0, w, h)
        cr.stroke()

        cr.rectangle(x0, y0, w, h)
        cr.clip()

        for name, data_deque, color in series:
            cr.set_source_rgb(*color)
            cr.set_line_width(2.0)
            started = False

            for idx in indices:
                t = self.timestamps[idx]
                v = data_deque[idx]

                px = x0 + w * ((t - t_start) / self.window_seconds)
                py = y0 + h * (1.0 - (v - min_val) / (max_val - min_val))

                if not started:
                    cr.move_to(px, py)
                    started = True
                else:
                    cr.line_to(px, py)

            cr.stroke()

        cr.reset_clip()

        leg_x = x0 + w - 180
        leg_y = y0 + 15
        for i, (name, _, color) in enumerate(series):
            cr.set_source_rgb(*color)
            cr.rectangle(leg_x, leg_y + i * 18, 12, 12)
            cr.fill()

            cr.set_source_rgb(*COLOR_TEXT)
            cr.set_font_size(11)
            cr.move_to(leg_x + 18, leg_y + i * 18 + 10)
            cr.show_text(name)

    def _draw_sub_panel(self, cr, x0, y0, w, h, indices, t_start, t_now, series, title):
        cr.set_source_rgb(*COLOR_TEXT)
        cr.set_font_size(11)
        cr.move_to(x0, y0 - 4)
        cr.show_text(title)

        all_vals = []
        for name, data_deque, color in series:
            for idx in indices:
                all_vals.append(data_deque[idx])

        min_val = min(all_vals) if all_vals else -1.0
        max_val = max(all_vals) if all_vals else 1.0
        if abs(max_val - min_val) < 0.001:
            min_val -= 1.0
            max_val += 1.0

        cr.set_source_rgb(*COLOR_GRID)
        cr.rectangle(x0, y0, w, h)
        cr.stroke()

        cr.rectangle(x0, y0, w, h)
        cr.clip()

        for name, data_deque, color in series:
            cr.set_source_rgb(*color)
            cr.set_line_width(1.5)
            started = False

            for idx in indices:
                t = self.timestamps[idx]
                v = data_deque[idx]

                px = x0 + w * ((t - t_start) / self.window_seconds)
                py = y0 + h * (1.0 - (v - min_val) / (max_val - min_val))

                if not started:
                    cr.move_to(px, py)
                    started = True
                else:
                    cr.line_to(px, py)

            cr.stroke()

        cr.reset_clip()
