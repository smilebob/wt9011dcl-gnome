"""
Mock Telemetry Generator for Offline Development and Testing (50 Hz Synthetic Signals).

Generates realistic 9-axis IMU signals (Acceleration with 1.0g gravity vector, Gyroscope rotation,
Euler Angle orientation, Magnetometer field, Temperature, Battery) for testing GTK views without hardware.

Author: Antigravity AI Team
License: GPLv3
"""

import math
import random
import time
from typing import List, Callable
from gi.repository import GLib

from .logger import get_logger
from .protocol import SensorData

logger = get_logger("simulator")


class SensorSimulator:
    """Generates synthetic 50Hz sensor data streams for demonstration and testing."""

    def __init__(self, update_interval_ms: int = 20):
        """Initializes simulator with specified frame update period in milliseconds.

        Args:
            update_interval_ms: Update period in ms (default: 20ms = 50 Hz).
        """
        self.interval_ms = update_interval_ms
        self.timer_id = None
        self.is_running = False
        self.callbacks: List[Callable[[SensorData], None]] = []

        # Synthetic Motion State Variable
        self.time_offset = 0.0
        self.roll = 0.0
        self.pitch = 0.0
        self.yaw = 0.0

    def add_callback(self, cb: Callable[[SensorData], None]):
        """Registers a callback function to receive simulated SensorData frames."""
        self.callbacks.append(cb)

    def start(self):
        """Starts the GLib main loop periodic timer for mock telemetry generation."""
        if self.is_running:
            return

        logger.info(f"Démarrage du simulateur de capteur WT9011DCL ({1000 // self.interval_ms} Hz)...")
        self.is_running = True
        self.time_offset = time.time()
        self.timer_id = GLib.timeout_add(self.interval_ms, self._on_timer_tick)

    def stop(self):
        """Stops periodic mock data generation."""
        if not self.is_running:
            return

        logger.info("Arrêt du simulateur capteur.")
        self.is_running = False
        if self.timer_id:
            GLib.source_remove(self.timer_id)
            self.timer_id = None

    def _on_timer_tick(self) -> bool:
        """Periodic tick callback fired every 20ms by GLib main loop."""
        if not self.is_running:
            return False

        t = time.time() - self.time_offset

        # Generate smooth sinusoidal motion for Roll, Pitch, Yaw
        self.roll = 15.0 * math.sin(t * 1.2) + random.uniform(-0.15, 0.15)
        self.pitch = 10.0 * math.cos(t * 0.9) + random.uniform(-0.15, 0.15)
        self.yaw = (t * 12.0) % 360.0 - 180.0  # Slow 360° heading rotation

        # Calculate Gyroscope rotational velocities (derivatives of angles)
        gx = 18.0 * math.cos(t * 1.2) + random.uniform(-0.5, 0.5)
        gy = -9.0 * math.sin(t * 0.9) + random.uniform(-0.5, 0.5)
        gz = 12.0 + random.uniform(-0.5, 0.5)

        # Acceleration with 1.0g Gravity Vector rotated by Pitch & Roll
        r_rad = math.radians(self.roll)
        p_rad = math.radians(self.pitch)

        ax = -math.sin(p_rad) + random.uniform(-0.01, 0.01)
        ay = math.sin(r_rad) * math.cos(p_rad) + random.uniform(-0.01, 0.01)
        az = math.cos(r_rad) * math.cos(p_rad) + random.uniform(-0.01, 0.01)

        # Realistic Magnetometer Values (~50 uT geomagnetic field)
        y_rad = math.radians(self.yaw)
        hx = 30.0 * math.cos(y_rad) + random.uniform(-0.2, 0.2)
        hy = 30.0 * math.sin(y_rad) + random.uniform(-0.2, 0.2)
        hz = -40.0 + random.uniform(-0.2, 0.2)

        # Quaternions from Euler angles
        cy = math.cos(y_rad * 0.5)
        sy = math.sin(y_rad * 0.5)
        cp = math.cos(p_rad * 0.5)
        sp = math.sin(p_rad * 0.5)
        cr = math.cos(r_rad * 0.5)
        sr = math.sin(r_rad * 0.5)

        q0 = cr * cp * cy + sr * sp * sy
        q1 = sr * cp * cy - cr * sp * sy
        q2 = cr * sp * cy + sr * cp * sy
        q3 = cr * cp * sy - sr * sp * cy

        data = SensorData(
            timestamp=time.time(),
            ax=ax, ay=ay, az=az,
            gx=gx, gy=gy, gz=gz,
            roll=self.roll, pitch=self.pitch, yaw=self.yaw,
            hx=hx, hy=hy, hz=hz,
            q0=q0, q1=q1, q2=q2, q3=q3,
            temperature=24.5 + 1.2 * math.sin(t * 0.05),
            battery_v=3.85,
            battery_pct=88,
            rssi=-52
        )

        # Notify callbacks
        for cb in self.callbacks:
            try:
                cb(data)
            except Exception as err:
                logger.error(f"Erreur callback simulateur: {err}")

        return True  # Keep GLib timer active
