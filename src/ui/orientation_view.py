"""
3D Realistic Visualizer for WT9011DCL Sensor Module based on Datasheet Chapter 3.2 & 3.3.
Physical Specifications & Official WitMotion Axis Alignment:
- X-axis (Red): 23.5 mm (Width / Short edge pointing to the right)
- Y-axis (Green): 32.5 mm (Length / Long edge pointing into the screen away from USB port)
- Z-axis (Blue): 11.6 mm (Height / Pointing straight up: Z = X x Y Right-Hand Rule)
- USB Type-C charging port: Located on the bottom short edge (23.5 mm face at y = -ly)
- Power switch slider: Located on the side long edge (32.5 mm face at x = -lx)
- Right-hand axial coordinate system (Chapter 3.3): Z = X x Y
  * Roll (Roulis): Rotation around X-axis (±180°)
  * Pitch (Tangage): Rotation around Y-axis (±90°)
  * Yaw (Lacet): Rotation around Z-axis (±180°)
"""

import math
import numpy as np

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw, GLib
import cairo

from ..protocol import SensorData
from ..logger import get_logger

logger = get_logger("orientation3d")

COLOR_BG = (0.10, 0.11, 0.13)         # Dark slate background #1a1c21
COLOR_GRID = (0.20, 0.22, 0.26, 0.4)   # Ground grid
COLOR_TEXT = (0.90, 0.92, 0.95)

# Official WT9011DCL Datasheet Palette
COLOR_BODY_MAIN = (0.14, 0.15, 0.18)   # Dark matte casing
COLOR_BODY_TOP = (0.20, 0.22, 0.26)    # Top face plate
COLOR_BEZEL = (0.96, 0.76, 0.08)       # Gold WitMotion brand accent
COLOR_PORT = (0.05, 0.05, 0.06)        # Type-C port opening
COLOR_LED_ON = (0.15, 0.85, 1.0, 0.9)   # Glowing cyan status LED

COLOR_X_AXIS = (0.92, 0.20, 0.22)     # Red X
COLOR_Y_AXIS = (0.20, 0.80, 0.40)     # Green Y
COLOR_Z_AXIS = (0.22, 0.55, 0.95)     # Blue Z


class OrientationView(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.set_margin_start(16)
        self.set_margin_end(16)
        self.set_margin_top(16)
        self.set_margin_bottom(16)

        self.roll = 0.0
        self.pitch = 0.0
        self.yaw = 0.0

        self._build_ui()

    def _build_ui(self):
        # Header Info Card
        info_group = Adw.PreferencesGroup()
        info_group.set_title("Visualisation 3D Conforme Chapitre 3.3 (Repère Direct Main Droite Z = X x Y)")

        self.angle_row = Adw.ActionRow(
            title="Orientation Spatiale (Axe X = 23.5 mm Largeur, Axe Y = 32.5 mm Longueur, Axe Z = 11.6 mm)",
            subtitle="Roulis (Roll X): 0.00° | Tangage (Pitch Y): 0.00° | Lacet (Yaw Z): 0.00°"
        )
        info_group.add(self.angle_row)
        self.append(info_group)

        # Drawing Area Frame
        self.canvas_frame = Gtk.Frame()
        self.canvas_frame.set_vexpand(True)
        self.canvas_frame.set_hexpand(True)

        self.drawing_area = Gtk.DrawingArea()
        self.drawing_area.set_draw_func(self._on_draw)
        self.canvas_frame.set_child(self.drawing_area)

        self.append(self.canvas_frame)

    def set_angles(self, roll: float, pitch: float, yaw: float):
        self.roll = roll
        self.pitch = pitch
        self.yaw = yaw

        self.angle_row.set_subtitle(
            f"Roulis (Roll X): {self.roll:+.2f}° | Tangage (Pitch Y): {self.pitch:+.2f}° | Lacet (Yaw Z): {self.yaw:+.2f}°"
        )
        self.drawing_area.queue_draw()

    def _on_draw(self, area, cr: cairo.Context, width: int, height: int):
        # 1. Background
        cr.set_source_rgb(*COLOR_BG)
        cr.paint()

        cx = width / 2.0
        cy = height / 2.0 + 20.0
        scale = min(width, height) / 6.5

        # Euler Rotation Matrices (Right-Hand Rule: Roll R, Pitch P, Yaw Y)
        r = math.radians(self.roll)
        p = math.radians(self.pitch)
        y = math.radians(self.yaw)

        Rx = np.array([[1, 0, 0], [0, math.cos(r), -math.sin(r)], [0, math.sin(r), math.cos(r)]])
        Ry = np.array([[math.cos(p), 0, math.sin(p)], [0, 1, 0], [-math.sin(p), 0, math.cos(p)]])
        Rz = np.array([[math.cos(y), -math.sin(y), 0], [math.sin(y), math.cos(y), 0], [0, 0, 1]])

        # Combined Rotation Matrix R = Rz * Ry * Rx
        R = Rz @ Ry @ Rx

        # Project 3D Point to 2D Screen Space with exact Right-Handed Isometric Perspective (Z = X x Y)
        def project(v3d):
            x, y_val, z = v3d
            # +X points Right
            # +Y points Into Screen / Away (up-right in projection)
            # +Z points Straight Up (-z on screen)
            px = cx + scale * (x + y_val * 0.65)
            py = cy - scale * (z + y_val * 0.35)
            return px, py

        # 2. Draw Ground Reference Grid
        self._draw_ground_grid(cr, project, scale)

        # 3. Exact Official WitMotion Alignment (Section 3.2 & 3.3):
        # X-axis (Width / Short edge) = 23.5 mm
        # Y-axis (Length / Long edge) = 32.5 mm
        # Z-axis (Height / Thickness) = 11.6 mm
        lx = 23.5 / 20.0  # 1.175 (Half-width along X)
        ly = 32.5 / 20.0  # 1.625 (Half-length along Y)
        lz = 11.6 / 20.0  # 0.58  (Half-height along Z)

        vertices = np.array([
            [-lx, -ly, -lz], [ lx, -ly, -lz], [ lx,  ly, -lz], [-lx,  ly, -lz],  # Bottom 0..3
            [-lx, -ly,  lz], [ lx, -ly,  lz], [ lx,  ly,  lz], [-lx,  ly,  lz]   # Top 4..7
        ])

        rot_verts = vertices @ R.T

        # Directional Light Source Vector (Light from top-front-left)
        light_dir = np.array([-0.4, -0.6, 0.8])
        light_dir = light_dir / np.linalg.norm(light_dir)

        # 6 Casing Faces
        faces_def = [
            ([0, 1, 2, 3], np.array([0, 0, -1]), COLOR_BODY_MAIN, "bottom"),
            ([4, 5, 6, 7], np.array([0, 0,  1]), COLOR_BODY_TOP,  "top"),
            ([0, 1, 5, 4], np.array([0, -1, 0]), COLOR_BODY_MAIN, "front_port_short"),
            ([2, 3, 7, 6], np.array([0,  1, 0]), COLOR_BODY_MAIN, "back_short"),
            ([1, 2, 6, 5], np.array([1,  0, 0]), COLOR_BODY_MAIN, "right_long"),
            ([0, 3, 7, 4], np.array([-1, 0, 0]), COLOR_BODY_MAIN, "left_long_switch")
        ]

        # Painter's Algorithm Depth Sort
        sorted_faces = []
        for indices, norm_local, base_col, tag in faces_def:
            norm_world = R @ norm_local
            face_center = np.mean(rot_verts[indices], axis=0)
            diffuse = max(0.2, np.dot(norm_world, light_dir))
            shade_col = (
                min(1.0, base_col[0] * (0.4 + 0.6 * diffuse)),
                min(1.0, base_col[1] * (0.4 + 0.6 * diffuse)),
                min(1.0, base_col[2] * (0.4 + 0.6 * diffuse))
            )
            depth_key = face_center[1] * 0.5 - face_center[2]
            sorted_faces.append((depth_key, indices, shade_col, tag, norm_world))

        sorted_faces.sort(key=lambda item: item[0])

        # 4. Render Faces Back-to-Front
        for depth_key, indices, shade_col, tag, norm_world in sorted_faces:
            pts = [project(rot_verts[i]) for i in indices]

            cr.set_source_rgb(*shade_col)
            cr.move_to(pts[0][0], pts[0][1])
            for p_idx in pts[1:]:
                cr.line_to(p_idx[0], p_idx[1])
            cr.close_path()
            cr.fill_preserve()

            # Chamfer Edge Highlight
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.15)
            cr.set_line_width(1.2)
            cr.stroke()

            # --- TYPE-C PORT ON BOTTOM NARROWEST SHORT EDGE (23.5 mm face at y = -ly) ---
            if tag == "front_port_short":
                self._draw_usb_typec_port_short_edge(cr, R, project, lx, ly, lz)

            # --- POWER SWITCH ON SIDE LONG EDGE (32.5 mm face at x = -lx) ---
            elif tag == "left_long_switch":
                self._draw_power_switch_long_edge(cr, R, project, lx, ly, lz)

            # --- TOP STICKER (WITMOTION Branding, Model, Axis Arrows, LED) ---
            elif tag == "top":
                self._draw_top_sticker_datasheet(cr, R, project, lx, ly, lz)

        # 5. Render 3D Vector Coordinate Arrows (X=Red, Y=Green, Z=Blue)
        self._draw_3d_coordinate_axes(cr, R, project)

    def _draw_usb_typec_port_short_edge(self, cr: cairo.Context, R, project, lx, ly, lz):
        """Renders USB Type-C charging port slot on the bottom short face (23.5 mm face at y = -ly)."""
        port_w = 0.45
        port_h = 0.18
        port_verts = np.array([
            [-port_w, -ly - 0.01, -port_h], [ port_w, -ly - 0.01, -port_h],
            [ port_w, -ly - 0.01,  port_h], [-port_w, -ly - 0.01,  port_h]
        ]) @ R.T

        pts = [project(v) for v in port_verts]

        cr.set_source_rgb(*COLOR_PORT)
        cr.move_to(pts[0][0], pts[0][1])
        for p in pts[1:]:
            cr.line_to(p[0], p[1])
        cr.close_path()
        cr.fill_preserve()

        cr.set_source_rgb(*COLOR_BEZEL)
        cr.set_line_width(1.0)
        cr.stroke()

    def _draw_power_switch_long_edge(self, cr: cairo.Context, R, project, lx, ly, lz):
        """Renders power switch slider on the long side face (32.5 mm face at x = -lx)."""
        sw_w = 0.3
        sw_h = 0.15
        sw_verts = np.array([
            [-lx - 0.01, -0.3 - sw_w, -sw_h], [-lx - 0.01, -0.3 + sw_w, -sw_h],
            [-lx - 0.01, -0.3 + sw_w,  sw_h], [-lx - 0.01, -0.3 - sw_w,  sw_h]
        ]) @ R.T

        pts = [project(v) for v in sw_verts]

        cr.set_source_rgb(0.3, 0.3, 0.35)
        cr.move_to(pts[0][0], pts[0][1])
        for p in pts[1:]:
            cr.line_to(p[0], p[1])
        cr.close_path()
        cr.fill()

    def _draw_top_sticker_datasheet(self, cr: cairo.Context, R, project, lx, ly, lz):
        """Draws top face sticker matching the exact Section 3.3 WitMotion layout."""
        st_z = lz + 0.02
        st_lx = lx * 0.88
        st_ly = ly * 0.88

        sticker_verts = np.array([
            [-st_lx, -st_ly, st_z], [st_lx, -st_ly, st_z],
            [st_lx,  st_ly, st_z], [-st_lx,  st_ly, st_z]
        ]) @ R.T

        pts = [project(v) for v in sticker_verts]

        # Gold Trim Frame
        cr.set_source_rgb(*COLOR_BEZEL)
        cr.move_to(pts[0][0], pts[0][1])
        for p in pts[1:]:
            cr.line_to(p[0], p[1])
        cr.close_path()
        cr.set_line_width(2.2)
        cr.stroke()

        # WITMOTION Logo Text (Near top edge +Y)
        c_3d = (R @ np.array([0, st_ly * 0.5, st_z])).squeeze()
        cx, cy = project(c_3d)

        cr.set_source_rgb(*COLOR_BEZEL)
        cr.set_font_size(11)
        cr.move_to(cx - 28, cy)
        cr.show_text("WITMOTION")

        # WT9011DCL-BT5.0 Model Label
        m_3d = (R @ np.array([0, st_ly * 0.15, st_z])).squeeze()
        mx, my = project(m_3d)

        cr.set_source_rgb(*COLOR_TEXT)
        cr.set_font_size(9)
        cr.move_to(mx - 36, my)
        cr.show_text("WT9011DCL-BT5.0")

        # Printed Axis Arrows on sticker (Section 3.3)
        # X-arrow on sticker (pointing right +X)
        arr_x_1 = (R @ np.array([0.0, -st_ly * 0.4, st_z])).squeeze()
        arr_x_2 = (R @ np.array([st_lx * 0.65, -st_ly * 0.4, st_z])).squeeze()
        p1 = project(arr_x_1)
        p2 = project(arr_x_2)
        cr.set_source_rgb(*COLOR_X_AXIS)
        cr.set_line_width(1.5)
        cr.move_to(p1[0], p1[1])
        cr.line_to(p2[0], p2[1])
        cr.stroke()

        # Y-arrow on sticker (pointing forward/into screen +Y)
        arr_y_1 = (R @ np.array([0.0, -st_ly * 0.4, st_z])).squeeze()
        arr_y_2 = (R @ np.array([0.0, -st_ly * 0.05, st_z])).squeeze()
        p1 = project(arr_y_1)
        p2 = project(arr_y_2)
        cr.set_source_rgb(*COLOR_Y_AXIS)
        cr.set_line_width(1.5)
        cr.move_to(p1[0], p1[1])
        cr.line_to(p2[0], p2[1])
        cr.stroke()

        # Glowing Status LED (Top Left)
        led_3d = (R @ np.array([-st_lx + 0.3, -st_ly + 0.3, st_z])).squeeze()
        lx_pt, ly_pt = project(led_3d)

        cr.set_source_rgba(0.15, 0.85, 1.0, 0.35)
        cr.arc(lx_pt, ly_pt, 5.5, 0, 2 * math.pi)
        cr.fill()

        cr.set_source_rgba(*COLOR_LED_ON)
        cr.arc(lx_pt, ly_pt, 3.0, 0, 2 * math.pi)
        cr.fill()

    def _draw_ground_grid(self, cr: cairo.Context, project, scale):
        """Subsurface 3D ground plane reference grid."""
        grid_z = -1.8
        grid_size = 4.5
        step = 1.0

        cr.set_source_rgba(*COLOR_GRID)
        cr.set_line_width(0.8)

        x = -grid_size
        while x <= grid_size:
            p1 = project([x, -grid_size, grid_z])
            p2 = project([x, grid_size, grid_z])
            cr.move_to(p1[0], p1[1])
            cr.line_to(p2[0], p2[1])
            cr.stroke()
            x += step

        y = -grid_size
        while y <= grid_size:
            p1 = project([-grid_size, y, grid_z])
            p2 = project([grid_size, y, grid_z])
            cr.move_to(p1[0], p1[1])
            cr.line_to(p2[0], p2[1])
            cr.stroke()
            y += step

    def _draw_3d_coordinate_axes(self, cr: cairo.Context, R, project):
        """Draws 3D Coordinate Arrows (X=Red, Y=Green, Z=Blue) extending from sensor center."""
        axis_len = 2.8
        origin = project([0, 0, 0])

        x_axis_3d = (R @ np.array([axis_len, 0, 0])).squeeze()
        y_axis_3d = (R @ np.array([0, axis_len, 0])).squeeze()
        z_axis_3d = (R @ np.array([0, 0, axis_len])).squeeze()

        x_proj = project(x_axis_3d)
        y_proj = project(y_axis_3d)
        z_proj = project(z_axis_3d)

        # X-Axis (Red)
        self._draw_arrow(cr, origin, x_proj, COLOR_X_AXIS, "Axe X (Largeur - Roulis)")
        # Y-Axis (Green)
        self._draw_arrow(cr, origin, y_proj, COLOR_Y_AXIS, "Axe Y (Longueur - Tangage)")
        # Z-Axis (Blue)
        self._draw_arrow(cr, origin, z_proj, COLOR_Z_AXIS, "Axe Z (Hauteur - Lacet)")

    def _draw_arrow(self, cr: cairo.Context, p1, p2, color, label):
        cr.set_source_rgb(*color)
        cr.set_line_width(2.8)
        cr.move_to(p1[0], p1[1])
        cr.line_to(p2[0], p2[1])
        cr.stroke()

        cr.arc(p2[0], p2[1], 4.5, 0, 2 * math.pi)
        cr.fill()

        cr.set_source_rgb(*COLOR_TEXT)
        cr.set_font_size(11)
        cr.move_to(p2[0] + 6, p2[1] + 4)
        cr.show_text(label)
