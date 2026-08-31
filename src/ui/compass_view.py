"""
Native GTK4 Cairo Compass View for WT9011DCL.
Renders a modern digital compass rose showing the module's orientation relative to Magnetic North.
Features:
- Adjustable Heading Offset (Tare / Zero North calibration)
- Rotation direction inversion toggle (Clockwise vs Counter-clockwise right-hand rule)
- Rotating compass ring marked with cardinal points (N, NE, E, SE, S, SW, W, NW) and 360° ticks
- Realistic 2D WT9011DCL sensor module graphic in center matching official WitMotion alignment
"""

import math
from typing import Tuple

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GLib
import cairo

from ..protocol import SensorData
from ..logger import get_logger

logger = get_logger("compass")

COLOR_BG = (0.10, 0.11, 0.13)          # Dark background #1a1c21
COLOR_DIAL_BG = (0.15, 0.16, 0.20)     # Inner dial #262933
COLOR_TEXT = (0.90, 0.92, 0.95)        # Light text
COLOR_SUBTEXT = (0.65, 0.68, 0.72)

COLOR_NORTH = (0.92, 0.22, 0.22)       # Red North needle
COLOR_CARDINAL = (0.96, 0.96, 0.98)    # White N, E, S, W
COLOR_TICKS = (0.40, 0.44, 0.50)       # Tick marks

# Official WT9011DCL Datasheet Palette
COLOR_BODY_MAIN = (0.14, 0.15, 0.18)   # Dark matte casing
COLOR_BODY_TOP = (0.20, 0.22, 0.26)    # Top face plate
COLOR_BEZEL = (0.96, 0.76, 0.08)       # Gold WitMotion brand accent
COLOR_PORT = (0.05, 0.05, 0.06)        # Type-C port
COLOR_LED_ON = (0.15, 0.85, 1.0, 0.9)   # Glowing cyan status LED

COLOR_X_AXIS = (0.92, 0.20, 0.22)     # Red X
COLOR_Y_AXIS = (0.20, 0.80, 0.40)     # Green Y


class CompassView(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.set_margin_start(16)
        self.set_margin_end(16)
        self.set_margin_top(16)
        self.set_margin_bottom(16)

        self.raw_yaw = 0.0
        self.roll = 0.0
        self.pitch = 0.0

        self.hx = 0.0
        self.hy = 0.0
        self.hz = 0.0
        self.norm_h = 0.0

        # Compass Adjustment Parameters
        self.heading_offset = 0.0     # Manual zero/tare offset in degrees
        self.invert_rotation = False   # Toggle rotation sign inversion

        self._build_ui()

    def _build_ui(self):
        # Action Bar Controls
        ctrl_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        ctrl_box.set_halign(Gtk.Align.CENTER)

        tare_btn = Gtk.Button(label="🎯 Tare Nord (Mettre à 0°)")
        tare_btn.connect("clicked", self._on_tare_clicked)

        invert_btn = Gtk.Button(label="🔄 Inverser Sens Rotation")
        invert_btn.connect("clicked", self._on_invert_clicked)

        reset_btn = Gtk.Button(label="↺ Réinitialiser Offsets")
        reset_btn.connect("clicked", self._on_reset_clicked)

        ctrl_box.append(tare_btn)
        ctrl_box.append(invert_btn)
        ctrl_box.append(reset_btn)
        self.append(ctrl_box)

        # Header Info Group
        info_group = Adw.PreferencesGroup()
        info_group.set_title("Boussole Digitale Magnétique (Axe Y = Longueur 32.5 mm, Axe X = Largeur 23.5 mm)")

        self.heading_row = Adw.ActionRow(
            title="Cap Magnétique (Orientation du Capteur)",
            subtitle="Cap: 000.0° (Nord - N) | Champ Magnétique Total ||H||: 0.00 µT"
        )
        info_group.add(self.heading_row)
        self.append(info_group)

        # Drawing Area Frame
        self.canvas_frame = Gtk.Frame()
        self.canvas_frame.set_vexpand(True)
        self.canvas_frame.set_hexpand(True)

        self.drawing_area = Gtk.DrawingArea()
        self.drawing_area.set_draw_func(self._on_draw)
        self.canvas_frame.set_child(self.drawing_area)

        self.append(self.canvas_frame)

    def _on_tare_clicked(self, button):
        """Sets the current orientation as the 0° North reference point."""
        val = -self.raw_yaw if self.invert_rotation else self.raw_yaw
        self.heading_offset = val
        logger.info(f"Tare Boussole appliquée: Offset = {self.heading_offset:.1f}°")
        self.drawing_area.queue_draw()

    def _on_invert_clicked(self, button):
        """Toggles rotation direction between clockwise and counter-clockwise."""
        self.invert_rotation = not self.invert_rotation
        logger.info(f"Inversion sens rotation Boussole: {self.invert_rotation}")
        self.drawing_area.queue_draw()

    def _on_reset_clicked(self, button):
        """Resets heading offset and inversion to default values."""
        self.heading_offset = 0.0
        self.invert_rotation = False
        logger.info("Offsets Boussole réinitialisés.")
        self.drawing_area.queue_draw()

    def set_data(self, data: SensorData):
        self.raw_yaw = data.yaw
        self.roll = data.roll
        self.pitch = data.pitch

        self.hx = data.hx
        self.hy = data.hy
        self.hz = data.hz
        self.norm_h = data.norm_mag

        heading_deg = self._calculate_heading()
        cardinal_str = self._get_cardinal_direction(heading_deg)

        self.heading_row.set_subtitle(
            f"Cap: {heading_deg:05.1f}° ({cardinal_str}) | Hx: {self.hx:+.1f} µT, Hy: {self.hy:+.1f} µT, Hz: {self.hz:+.1f} µT (Total: {self.norm_h:.1f} µT)"
        )
        self.drawing_area.queue_draw()

    def _calculate_heading(self) -> float:
        """Calculates final compass heading angle considering offset and sign inversion."""
        val = -self.raw_yaw if self.invert_rotation else self.raw_yaw
        val -= self.heading_offset
        return (val + 360.0) % 360.0

    def _get_cardinal_direction(self, deg: float) -> str:
        dirs = [
            (22.5, "Nord - N"), (67.5, "Nord-Est - NE"), (112.5, "Est - E"),
            (157.5, "Sud-Est - SE"), (202.5, "Sud - S"), (247.5, "Sud-Ouest - SW"),
            (292.5, "Ouest - W"), (337.5, "Nord-Ouest - NW")
        ]
        for boundary, name in dirs:
            if deg < boundary:
                return name
        return "Nord - N"

    def _on_draw(self, area, cr: cairo.Context, width: int, height: int):
        # 1. Fill Background
        cr.set_source_rgb(*COLOR_BG)
        cr.paint()

        cx = width / 2.0
        cy = height / 2.0
        radius = min(width, height) / 2.0 - 55.0

        if radius <= 30:
            return

        # Calculate Heading
        heading_deg = self._calculate_heading()
        heading_rad = math.radians(heading_deg)

        # 2. Draw Compass Background Circle & Bezel
        cr.set_source_rgb(*COLOR_DIAL_BG)
        cr.arc(cx, cy, radius, 0, 2 * math.pi)
        cr.fill_preserve()

        # Bezel Outer Ring
        cr.set_source_rgb(*COLOR_BEZEL)
        cr.set_line_width(4.0)
        cr.stroke()

        # 3. Draw Fixed Top Pointer (Lubber Line / Vehicle Heading Reference)
        cr.set_source_rgb(*COLOR_NORTH)
        cr.move_to(cx, cy - radius - 18)
        cr.line_to(cx - 10, cy - radius - 30)
        cr.line_to(cx + 10, cy - radius - 30)
        cr.close_path()
        cr.fill()

        # 4. Draw Rotating Compass Rose Ring (Ticks & Cardinal Labels)
        cr.save()
        cr.translate(cx, cy)
        cr.rotate(-heading_rad)

        self._draw_compass_ticks_and_labels(cr, radius)

        cr.restore()

        # 5. Draw Centered Realistic WT9011DCL Module Graphic (Rotates with Sensor Heading)
        cr.save()
        cr.translate(cx, cy)
        cr.rotate(-heading_rad)

        self._draw_wt9011dcl_module_graphic(cr, radius * 0.45)

        cr.restore()

        # 6. Draw Center Heading Numeric Display Badge
        cr.set_source_rgba(0.08, 0.09, 0.11, 0.85)
        cr.rectangle(cx - 55, cy + radius * 0.62, 110, 32)
        cr.fill_preserve()
        cr.set_source_rgb(*COLOR_BEZEL)
        cr.set_line_width(1.2)
        cr.stroke()

        cr.set_source_rgb(*COLOR_TEXT)
        cr.set_font_size(16)
        heading_txt = f"{heading_deg:05.1f}°"
        cr.move_to(cx - 26, cy + radius * 0.62 + 22)
        cr.show_text(heading_txt)

    def _draw_compass_ticks_and_labels(self, cr: cairo.Context, radius: float):
        """Draws 360° ticks and N, E, S, W labels on the rotating compass rose."""
        cr.set_font_size(15)

        for deg in range(0, 360, 5):
            rad = math.radians(deg)
            cos_r = math.cos(rad - math.pi / 2)
            sin_r = math.sin(rad - math.pi / 2)

            is_major = (deg % 30 == 0)
            is_cardinal = (deg % 90 == 0)

            tick_len = 14 if is_cardinal else (10 if is_major else 5)
            r_out = radius - 6
            r_in = r_out - tick_len

            p1 = (r_out * cos_r, r_out * sin_r)
            p2 = (r_in * cos_r, r_in * sin_r)

            if is_cardinal:
                if deg == 0:
                    cr.set_source_rgb(*COLOR_NORTH)
                else:
                    cr.set_source_rgb(*COLOR_CARDINAL)
                cr.set_line_width(2.5)
            else:
                cr.set_source_rgb(*COLOR_TICKS)
                cr.set_line_width(1.2)

            cr.move_to(p1[0], p1[1])
            cr.line_to(p2[0], p2[1])
            cr.stroke()

            # Cardinal Labels (N, E, S, W)
            if is_cardinal:
                label_r = radius - 30
                lx = label_r * cos_r
                ly = label_r * sin_r

                labels = {0: "N", 90: "E", 180: "S", 270: "W"}
                txt = labels[deg]

                if deg == 0:
                    cr.set_source_rgb(*COLOR_NORTH)
                else:
                    cr.set_source_rgb(*COLOR_CARDINAL)

                cr.move_to(lx - 6, ly + 6)
                cr.show_text(txt)

            elif is_major:
                label_r = radius - 26
                lx = label_r * cos_r
                ly = label_r * sin_r
                cr.set_source_rgb(*COLOR_SUBTEXT)
                cr.set_font_size(10)
                cr.move_to(lx - 8, ly + 4)
                cr.show_text(str(deg))

    def _draw_wt9011dcl_module_graphic(self, cr: cairo.Context, scale_size: float):
        """Draws realistic WT9011DCL Module Graphic matching official WitMotion layout."""
        lx = scale_size * 1.0   # Width 23.5 mm along X
        ly = scale_size * 1.38  # Length 32.5 mm along Y

        # Outer Casing Shadow
        cr.set_source_rgba(0.0, 0.0, 0.0, 0.5)
        cr.rectangle(-lx + 4, -ly + 4, 2 * lx, 2 * ly)
        cr.fill()

        # Outer Casing Box
        cr.set_source_rgb(*COLOR_BODY_MAIN)
        cr.rectangle(-lx, -ly, 2 * lx, 2 * ly)
        cr.fill_preserve()

        cr.set_source_rgba(1.0, 1.0, 1.0, 0.2)
        cr.set_line_width(1.5)
        cr.stroke()

        # Top Face Sticker
        st_w = lx * 0.85
        st_h = ly * 0.85
        cr.set_source_rgb(*COLOR_BODY_TOP)
        cr.rectangle(-st_w, -st_h, 2 * st_w, 2 * st_h)
        cr.fill_preserve()

        # Gold Trim Frame
        cr.set_source_rgb(*COLOR_BEZEL)
        cr.set_line_width(2.0)
        cr.stroke()

        # USB Type-C Port Slot on bottom short edge (y = -ly)
        cr.set_source_rgb(*COLOR_PORT)
        cr.rectangle(-lx * 0.35, -ly - 3, lx * 0.7, 6)
        cr.fill_preserve()
        cr.set_source_rgb(*COLOR_BEZEL)
        cr.set_line_width(1.0)
        cr.stroke()

        # WITMOTION Text (Top part near +Y)
        cr.set_source_rgb(*COLOR_BEZEL)
        cr.set_font_size(10)
        cr.move_to(-st_w + 6, -st_h + 16)
        cr.show_text("WITMOTION")

        # WT9011DCL-BT5.0 Model
        cr.set_source_rgb(*COLOR_TEXT)
        cr.set_font_size(8)
        cr.move_to(-st_w + 6, -st_h + 30)
        cr.show_text("WT9011DCL")

        # Printed Axis Arrows on Module Body
        # X-Axis Arrow (Red -> Widthwise to the right)
        cr.set_source_rgb(*COLOR_X_AXIS)
        cr.set_line_width(2.0)
        cr.move_to(0, 0)
        cr.line_to(st_w - 6, 0)
        cr.stroke()
        # Arrowhead X
        cr.move_to(st_w - 6, 0)
        cr.line_to(st_w - 12, -4)
        cr.line_to(st_w - 12, 4)
        cr.close_path()
        cr.fill()

        # Y-Axis Arrow (Green -> Lengthwise forward/up)
        cr.set_source_rgb(*COLOR_Y_AXIS)
        cr.set_line_width(2.0)
        cr.move_to(0, 0)
        cr.line_to(0, -st_h + 8)
        cr.stroke()
        # Arrowhead Y
        cr.move_to(0, -st_h + 8)
        cr.line_to(-4, -st_h + 14)
        cr.line_to(4, -st_h + 14)
        cr.close_path()
        cr.fill()

        # Glowing Status LED (Top Left)
        led_x = -st_w + 12
        led_y = -st_h + 12
        cr.set_source_rgba(0.15, 0.85, 1.0, 0.35)
        cr.arc(led_x, led_y, 6.0, 0, 2 * math.pi)
        cr.fill()

        cr.set_source_rgba(*COLOR_LED_ON)
        cr.arc(led_x, led_y, 3.0, 0, 2 * math.pi)
        cr.fill()
