"""
Data Recording Subsystem for Exporting WT9011DCL Telemetry to CSV Files.

Decouples real-time sample ingestion (O(1) non-blocking queue) from disk I/O
(dedicated background writer thread) so BLE/UDP acquisition threads never stall
on filesystem flushes.

Author: Antigravity AI Team
License: GPLv3
"""

import csv
import os
import queue
import threading
import time
from typing import Optional

from .logger import get_logger
from .protocol import SensorData

logger = get_logger("recorder")

CSV_HEADERS = [
    "Timestamp_Epoch",
    "Elapsed_Sec",
    "Accel_X_g",
    "Accel_Y_g",
    "Accel_Z_g",
    "Norm_Accel_g",
    "Gyro_X_deg_s",
    "Gyro_Y_deg_s",
    "Gyro_Z_deg_s",
    "Norm_Gyro_deg_s",
    "Roll_deg",
    "Pitch_deg",
    "Yaw_deg",
    "Mag_X_uT",
    "Mag_Y_uT",
    "Mag_Z_uT",
    "Norm_Mag_uT",
    "Quat_Q0",
    "Quat_Q1",
    "Quat_Q2",
    "Quat_Q3",
    "Temp_C",
    "Battery_V",
    "Battery_Pct",
]


class DataRecorder:
    """Handles asynchronous, thread-safe logging of telemetry streams to CSV files."""

    def __init__(self, max_queue_size: int = 4096):
        self.is_recording = False
        self.file_path: Optional[str] = None
        self.start_time: float = 0.0
        self.sample_count = 0
        self.dropped_count = 0

        self._max_queue_size = max_queue_size
        self._lock = threading.Lock()
        self._queue: queue.Queue[Optional[SensorData]] = queue.Queue(maxsize=max_queue_size)
        self._writer_thread: Optional[threading.Thread] = None
        self._file_handle = None
        self._csv_writer = None

    def start_recording(self, target_path: str) -> bool:
        """Starts asynchronous CSV recording to a specified target file path."""
        with self._lock:
            if self.is_recording:
                return False
            try:
                folder = os.path.dirname(target_path)
                if folder:
                    os.makedirs(folder, exist_ok=True)

                self.file_path = target_path
                self._file_handle = open(target_path, "w", newline="", encoding="utf-8")
                self._csv_writer = csv.writer(self._file_handle)
                self._csv_writer.writerow(CSV_HEADERS)
                self._file_handle.flush()

                self.start_time = time.time()
                self.sample_count = 0
                self.dropped_count = 0
                self._queue = queue.Queue(maxsize=self._max_queue_size)
                self.is_recording = True

                self._writer_thread = threading.Thread(
                    target=self._writer_loop,
                    name="csv-recorder-writer",
                    daemon=True,
                )
                self._writer_thread.start()
                logger.info(f"Enregistrement CSV asynchrone démarré dans {target_path}")
                return True

            except Exception as err:
                logger.error(f"Échec d'ouverture du fichier CSV: {err}")
                self.is_recording = False
                self._close_file_locked()
                return False

    def add_sample(self, data: SensorData) -> None:
        """Enqueues a primary IMU SensorData sample without blocking the caller thread."""
        if not self.is_recording or not data.is_imu_frame:
            return
        try:
            self._queue.put_nowait(data)
        except queue.Full:
            self.dropped_count += 1
            if self.dropped_count % 100 == 1:
                logger.warning(f"File CSV pleine : {self.dropped_count} échantillon(s) perdu(s).")

    def stop_recording(self) -> int:
        """Stops CSV recording, flushes all queued samples, and closes the file."""
        with self._lock:
            if not self.is_recording:
                return 0
            self.is_recording = False
            writer_thread = self._writer_thread
            self._writer_thread = None

        # Signal writer thread to drain remaining items and exit
        self._queue.put(None)
        if writer_thread and writer_thread.is_alive():
            writer_thread.join(timeout=5.0)

        with self._lock:
            total = self.sample_count
            self._close_file_locked()

        logger.info(f"Enregistrement CSV terminé. Total: {total} échantillon(s) enregistrés.")
        return total

    def _writer_loop(self) -> None:
        """Background thread draining queued samples and flushing in batches."""
        while True:
            item = self._queue.get()
            if item is None:
                self._queue.task_done()
                break
            self._write_row(item)
            self._queue.task_done()

            # Drain any immediately available items as a batch before next flush check
            while True:
                try:
                    next_item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if next_item is None:
                    self._queue.task_done()
                    return
                self._write_row(next_item)
                self._queue.task_done()

    def _write_row(self, data: SensorData) -> None:
        if not self._csv_writer or not self._file_handle:
            return
        try:
            elapsed = data.timestamp - self.start_time
            row = [
                f"{data.timestamp:.3f}",
                f"{elapsed:.3f}",
                f"{data.ax:.4f}",
                f"{data.ay:.4f}",
                f"{data.az:.4f}",
                f"{data.norm_accel:.4f}",
                f"{data.gx:.2f}",
                f"{data.gy:.2f}",
                f"{data.gz:.2f}",
                f"{data.norm_gyro:.2f}",
                f"{data.roll:.2f}",
                f"{data.pitch:.2f}",
                f"{data.yaw:.2f}",
                f"{data.hx:.2f}",
                f"{data.hy:.2f}",
                f"{data.hz:.2f}",
                f"{data.norm_mag:.2f}",
                f"{data.q0:.4f}",
                f"{data.q1:.4f}",
                f"{data.q2:.4f}",
                f"{data.q3:.4f}",
                f"{data.temperature:.1f}",
                f"{data.battery_v:.2f}",
                data.battery_pct,
            ]
            self._csv_writer.writerow(row)
            self.sample_count += 1
            if self.sample_count % 50 == 0:
                self._file_handle.flush()
        except Exception as err:
            logger.error(f"Erreur d'écriture d'échantillon CSV: {err}")

    def _close_file_locked(self) -> None:
        if self._file_handle:
            try:
                self._file_handle.flush()
                self._file_handle.close()
            except Exception as err:
                logger.error(f"Erreur de fermeture CSV: {err}")
        self._file_handle = None
        self._csv_writer = None
