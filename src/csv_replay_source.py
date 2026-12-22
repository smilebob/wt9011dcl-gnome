"""
Offline CSV Replay TelemetrySource reading DataRecorder-compatible CSV files
at 1x real-time speed or maximum offline speed.
"""

import csv
import os
import threading
from typing import Callable, List, Optional

from .logger import get_logger
from .protocol import SensorData
from .telemetry_source import TelemetrySource

try:
    from gi.repository import GLib
    HAS_GLIB = True
except ImportError:
    HAS_GLIB = False

logger = get_logger("csv_replay")


def _row_to_sensor_data(row: dict) -> SensorData:
    return SensorData(
        timestamp=float(row.get("Timestamp_Epoch", 0.0)),
        ax=float(row.get("Accel_X_g", 0.0)),
        ay=float(row.get("Accel_Y_g", 0.0)),
        az=float(row.get("Accel_Z_g", 1.0)),
        gx=float(row.get("Gyro_X_deg_s", 0.0)),
        gy=float(row.get("Gyro_Y_deg_s", 0.0)),
        gz=float(row.get("Gyro_Z_deg_s", 0.0)),
        roll=float(row.get("Roll_deg", 0.0)),
        pitch=float(row.get("Pitch_deg", 0.0)),
        yaw=float(row.get("Yaw_deg", 0.0)),
        hx=float(row.get("Mag_X_uT", 0.0)),
        hy=float(row.get("Mag_Y_uT", 0.0)),
        hz=float(row.get("Mag_Z_uT", 0.0)),
        q0=float(row.get("Quat_Q0", 1.0)),
        q1=float(row.get("Quat_Q1", 0.0)),
        q2=float(row.get("Quat_Q2", 0.0)),
        q3=float(row.get("Quat_Q3", 0.0)),
        temperature=float(row.get("Temp_C", 25.0)),
        battery_v=float(row.get("Battery_V", 3.8)),
        battery_pct=int(float(row.get("Battery_Pct", 80))),
        is_imu_frame=True,
    )


class CSVReplaySource(TelemetrySource):
    """Replays recorded WT9011DCL CSV telemetry through the standard TelemetrySource contract."""

    def __init__(
        self,
        csv_path: str = "",
        realtime: bool = True,
        on_ui_data_cb: Optional[Callable[[SensorData], None]] = None,
    ):
        self.csv_path = csv_path
        self.realtime = realtime
        self.on_ui_data_cb = on_ui_data_cb

        self._lock = threading.Lock()
        self._lossless_callbacks: List[Callable[[SensorData], None]] = []
        self._status_callbacks: List[Callable[[str, str], None]] = []

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._latest_ui_data: Optional[SensorData] = None
        self._pending_ui_idle = False

    def set_csv_path(self, csv_path: str) -> None:
        self.csv_path = csv_path

    def set_realtime(self, realtime: bool) -> None:
        self.realtime = realtime

    def set_on_ui_data(self, cb: Optional[Callable[[SensorData], None]]) -> None:
        self.on_ui_data_cb = cb

    def register_lossless_callback(self, cb: Callable[[SensorData], None]) -> None:
        with self._lock:
            if cb not in self._lossless_callbacks:
                self._lossless_callbacks.append(cb)

    def unregister_lossless_callback(self, cb: Callable[[SensorData], None]) -> None:
        with self._lock:
            if cb in self._lossless_callbacks:
                self._lossless_callbacks.remove(cb)

    def register_status_callback(self, cb: Callable[[str, str], None]) -> None:
        with self._lock:
            if cb not in self._status_callbacks:
                self._status_callbacks.append(cb)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        if not self.csv_path or not os.path.isfile(self.csv_path):
            self._notify_status("error", f"Fichier CSV introuvable : {self.csv_path}")
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._replay_loop, name="csv-replay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def replay_sync(self) -> int:
        """Synchronously replays all rows at maximum speed; returns number of emitted frames."""
        if not self.csv_path or not os.path.isfile(self.csv_path):
            raise FileNotFoundError(f"Fichier CSV introuvable : {self.csv_path}")
        self._stop_event.clear()
        return self._run_replay(realtime=False)

    def _replay_loop(self) -> None:
        self._notify_status("streaming", f"Relecture CSV : {os.path.basename(self.csv_path)}")
        count = self._run_replay(realtime=self.realtime)
        self._notify_status("completed", f"Relecture terminée ({count} échantillons).")

    def _run_replay(self, realtime: bool) -> int:
        count = 0
        prev_ts: Optional[float] = None
        with open(self.csv_path, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                if self._stop_event.is_set():
                    break
                try:
                    sample = _row_to_sensor_data(row)
                except (ValueError, TypeError) as err:
                    logger.warning(f"Ligne CSV ignorée: {err}")
                    continue

                if realtime and prev_ts is not None:
                    dt = sample.timestamp - prev_ts
                    if 0.0 < dt <= 0.25:
                        self._stop_event.wait(dt)
                        if self._stop_event.is_set():
                            break
                prev_ts = sample.timestamp

                with self._lock:
                    callbacks = list(self._lossless_callbacks)
                for cb in callbacks:
                    try:
                        cb(sample)
                    except Exception as err:
                        logger.error(f"Erreur callback relecture CSV: {err}")

                self._schedule_ui_dispatch(sample)
                count += 1
        return count

    def _schedule_ui_dispatch(self, data: SensorData) -> None:
        if not self.on_ui_data_cb:
            return
        self._latest_ui_data = data
        if HAS_GLIB:
            if not self._pending_ui_idle:
                self._pending_ui_idle = True
                GLib.idle_add(self._dispatch_ui_data)
        else:
            self.on_ui_data_cb(data)

    def _dispatch_ui_data(self) -> bool:
        self._pending_ui_idle = False
        if self._latest_ui_data and self.on_ui_data_cb:
            self.on_ui_data_cb(self._latest_ui_data)
        return False

    def _notify_status(self, status: str, msg: str) -> None:
        logger.info(f"Statut CSV Replay -> [{status}]: {msg}")
        with self._lock:
            callbacks = list(self._status_callbacks)
        for cb in callbacks:
            if HAS_GLIB:
                GLib.idle_add(cb, status, msg)
            else:
                cb(status, msg)
