"""
Data Recording Subsystem for Exporting WT9011DCL Telemetry to CSV Files.

Supports real-time writing of all 9-axis sensor channels (Acceleration, Gyroscope, Euler Angles,
Magnetometer, Quaternions, Temperature, Battery) to timestamped CSV files.

Author: Antigravity AI Team
License: GPLv3
"""

import csv
import os
import time
from typing import Optional, List

from .logger import get_logger
from .protocol import SensorData

logger = get_logger("recorder")


class DataRecorder:
    """Handles logging and exporting telemetry data streams to CSV files."""

    def __init__(self):
        self.is_recording = False
        self.file_path: Optional[str] = None
        self.file_handle = None
        self.csv_writer = None
        self.start_time: float = 0.0
        self.sample_count = 0

    def start_recording(self, target_path: str) -> bool:
        """Starts CSV recording to a specified target file path.

        Args:
            target_path: Absolute destination filepath for the .csv file.

        Returns:
            True if recording started successfully, False otherwise.
        """
        try:
            folder = os.path.dirname(target_path)
            if folder:
                os.makedirs(folder, exist_ok=True)

            self.file_path = target_path
            self.file_handle = open(target_path, "w", newline="", encoding="utf-8")
            self.csv_writer = csv.writer(self.file_handle)

            # CSV Column Header
            headers = [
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
                "Battery_Pct"
            ]
            self.csv_writer.writerow(headers)
            self.file_handle.flush()

            self.start_time = time.time()
            self.sample_count = 0
            self.is_recording = True
            logger.info(f"Enregistrement CSV démarré dans {target_path}")
            return True

        except Exception as err:
            logger.error(f"Échec d'ouverture du fichier CSV: {err}")
            self.is_recording = False
            return False

    def add_sample(self, data: SensorData):
        """Writes a single SensorData sample row to the open CSV file.

        Args:
            data: SensorData telemetry sample.
        """
        if not self.is_recording or not self.csv_writer or not self.file_handle:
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
                data.battery_pct
            ]
            self.csv_writer.writerow(row)
            self.sample_count += 1

            if self.sample_count % 50 == 0:
                self.file_handle.flush()

        except Exception as err:
            logger.error(f"Erreur d'écriture d'échantillon CSV: {err}")

    def stop_recording(self) -> int:
        """Stops CSV recording and closes the file.

        Returns:
            Total number of samples written to disk.
        """
        if not self.is_recording:
            return 0

        self.is_recording = False
        total = self.sample_count

        if self.file_handle:
            try:
                self.file_handle.flush()
                self.file_handle.close()
            except Exception as err:
                logger.error(f"Erreur de fermeture CSV: {err}")

        self.file_handle = None
        self.csv_writer = None
        logger.info(f"Enregistrement CSV terminé. Total: {total} échantillon(s) enregistrés.")
        return total
