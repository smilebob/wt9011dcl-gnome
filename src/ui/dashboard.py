"""
Dashboard view showing live numeric gauges, battery status, temperature, magnetometer, and orientation summary.
Wrapped in Gtk.ScrolledWindow for responsive screen layout.
"""

import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Gtk, Adw

from ..protocol import SensorData


class DashboardView(Gtk.ScrolledWindow):
    def __init__(self):
        super().__init__()
        self.set_vexpand(True)
        self.set_hexpand(True)
        self.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(950)
        self.set_child(clamp)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        clamp.set_child(box)

        self._build_ui(box)

    def _build_ui(self, main_box):
        # Top Header Banner Card (Device Status & Power)
        top_card = Adw.PreferencesGroup()
        top_card.set_title("État du Capteur WT9011DCL")

        self.status_row = Adw.ActionRow()
        self.status_row.set_title("Statut du Périphérique")
        self.status_row.set_subtitle("Prêt / Non connecté")
        self.status_icon = Gtk.Image.new_from_icon_name("bluetooth-disabled-symbolic")
        self.status_row.add_prefix(self.status_icon)

        # Battery Row
        self.battery_row = Adw.ActionRow()
        self.battery_row.set_title("Niveau de Batterie")
        self.battery_row.set_subtitle("-- % (-- V)")
        self.battery_icon = Gtk.Image.new_from_icon_name("battery-symbolic")
        self.battery_row.add_prefix(self.battery_icon)

        # Temperature Row
        self.temp_row = Adw.ActionRow()
        self.temp_row.set_title("Température interne")
        self.temp_row.set_subtitle("-- °C")
        self.temp_icon = Gtk.Image.new_from_icon_name("temperature-symbolic")
        self.temp_row.add_prefix(self.temp_icon)

        top_card.add(self.status_row)
        top_card.add(self.battery_row)
        top_card.add(self.temp_row)
        main_box.append(top_card)

        # 3 Main Measurement Cards Grid (Euler Angles, Acceleration, Gyroscope)
        grid = Gtk.Grid()
        grid.set_column_spacing(16)
        grid.set_row_spacing(16)
        grid.set_column_homogeneous(True)

        # 1. Orientation Card (Roll, Pitch, Yaw)
        orient_group = Adw.PreferencesGroup()
        orient_group.set_title("📐 Orientation (Angles d'Euler)")
        
        self.row_roll = Adw.ActionRow(title="Roulis (Roll X)", subtitle="0.00 °")
        self.row_pitch = Adw.ActionRow(title="Tangage (Pitch Y)", subtitle="0.00 °")
        self.row_yaw = Adw.ActionRow(title="Lacet (Yaw Z)", subtitle="0.00 °")
        
        orient_group.add(self.row_roll)
        orient_group.add(self.row_pitch)
        orient_group.add(self.row_yaw)
        grid.attach(orient_group, 0, 0, 1, 1)

        # 2. Acceleration Card (Ax, Ay, Az + Norm ||A|| including 1.0g gravity)
        accel_group = Adw.PreferencesGroup()
        accel_group.set_title("🚀 Accéléromètre (16g - Gravité Inclus)")
        
        self.row_ax = Adw.ActionRow(title="Axe X (Ax)", subtitle="0.0000 g")
        self.row_ay = Adw.ActionRow(title="Axe Y (Ay)", subtitle="0.0000 g")
        self.row_az = Adw.ActionRow(title="Axe Z (Az)", subtitle="1.0000 g")
        self.row_norm_a = Adw.ActionRow(title="Norme ||A|| (Gravité)", subtitle="1.0000 g")
        
        accel_group.add(self.row_ax)
        accel_group.add(self.row_ay)
        accel_group.add(self.row_az)
        accel_group.add(self.row_norm_a)
        grid.attach(accel_group, 1, 0, 1, 1)

        # 3. Gyroscope Card (Gx, Gy, Gz)
        gyro_group = Adw.PreferencesGroup()
        gyro_group.set_title("🔄 Gyromètre (2000°/s)")
        
        self.row_gx = Adw.ActionRow(title="Vitesse X (Gx)", subtitle="0.00 °/s")
        self.row_gy = Adw.ActionRow(title="Vitesse Y (Gy)", subtitle="0.00 °/s")
        self.row_gz = Adw.ActionRow(title="Vitesse Z (Gz)", subtitle="0.00 °/s")
        
        gyro_group.add(self.row_gx)
        gyro_group.add(self.row_gy)
        gyro_group.add(self.row_gz)
        grid.attach(gyro_group, 2, 0, 1, 1)

        main_box.append(grid)

        # 4. Magnetometer & Quaternion Card
        mag_group = Adw.PreferencesGroup()
        mag_group.set_title("🧲 Champ Magnétique (Magnétomètre µT) et Quaternions")

        self.row_hx = Adw.ActionRow(title="Composante Hx", subtitle="0.00 µT")
        self.row_hy = Adw.ActionRow(title="Composante Hy", subtitle="0.00 µT")
        self.row_hz = Adw.ActionRow(title="Composante Hz", subtitle="0.00 µT")
        self.row_norm_h = Adw.ActionRow(title="Intensité Magnétique Totale ||H||", subtitle="0.00 µT")
        self.row_quat = Adw.ActionRow(title="Quaternions (Q0, Q1, Q2, Q3)", subtitle="Q0: 1.000 | Q1: 0.000 | Q2: 0.000 | Q3: 0.000")

        mag_group.add(self.row_hx)
        mag_group.add(self.row_hy)
        mag_group.add(self.row_hz)
        mag_group.add(self.row_norm_h)
        mag_group.add(self.row_quat)
        main_box.append(mag_group)

    def set_connection_status(self, is_connected: bool, device_name: str = ""):
        if is_connected:
            self.status_row.set_subtitle(f"Connecté ({device_name})")
            self.status_icon.set_from_icon_name("bluetooth-active-symbolic")
        else:
            self.status_row.set_subtitle("Déconnecté / Mode Simulation")
            self.status_icon.set_from_icon_name("bluetooth-disabled-symbolic")

    def update_data(self, data: SensorData):
        self.battery_row.set_subtitle(f"{data.battery_pct}% ({data.battery_v:.2f} V)")
        if data.battery_pct > 60:
            self.battery_icon.set_from_icon_name("battery-full-symbolic")
        elif data.battery_pct > 20:
            self.battery_icon.set_from_icon_name("battery-good-symbolic")
        else:
            self.battery_icon.set_from_icon_name("battery-caution-symbolic")

        self.temp_row.set_subtitle(f"{data.temperature:.1f} °C")

        self.row_roll.set_subtitle(f"{data.roll:+.2f} °")
        self.row_pitch.set_subtitle(f"{data.pitch:+.2f} °")
        self.row_yaw.set_subtitle(f"{data.yaw:+.2f} °")

        self.row_ax.set_subtitle(f"{data.ax:+.4f} g")
        self.row_ay.set_subtitle(f"{data.ay:+.4f} g")
        self.row_az.set_subtitle(f"{data.az:+.4f} g")
        self.row_norm_a.set_subtitle(f"{data.norm_accel:.4f} g")

        self.row_gx.set_subtitle(f"{data.gx:+.2f} °/s")
        self.row_gy.set_subtitle(f"{data.gy:+.2f} °/s")
        self.row_gz.set_subtitle(f"{data.gz:+.2f} °/s")

        self.row_hx.set_subtitle(f"{data.hx:+.2f} µT")
        self.row_hy.set_subtitle(f"{data.hy:+.2f} µT")
        self.row_hz.set_subtitle(f"{data.hz:+.2f} µT")
        self.row_norm_h.set_subtitle(f"{data.norm_mag:.2f} µT")
        self.row_quat.set_subtitle(f"q0: {data.q0:+.3f} | q1: {data.q1:+.3f} | q2: {data.q2:+.3f} | q3: {data.q3:+.3f}")
