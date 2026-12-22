"""
WT9011DCL WitMotion Protocol Parser (Based on Official WT9011DCL-BT50 Datasheet & Manual)

100% Exact Decoding Formulas:
- Acceleration:  raw / 32768.0 * 16.0 (g) [2048 LSB/g]
- Gyroscope:     raw / 32768.0 * 2000.0 (deg/s) [16.384 LSB/(deg/s)]
- Euler Angles:  raw / 32768.0 * 180.0 (deg) [0.0055 deg/LSB]
- Magnetometer:  raw / 150.0 (uT)
- Temperature:   raw / 100.0 (°C)
- Quaternions:   raw / 32768.0
"""

import copy
import math
import struct
import time
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, List, Callable

from .logger import get_logger

logger = get_logger("protocol")

@dataclass
class SensorData:
    timestamp: float = field(default_factory=time.time)
    # Acceleration (g) - Preserves 1.0g gravity vector
    ax: float = 0.0
    ay: float = 0.0
    az: float = 1.0
    # Gyroscope (deg/s)
    gx: float = 0.0
    gy: float = 0.0
    gz: float = 0.0
    # Angle (deg)
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0
    # Magnetometer (uT)
    hx: float = 30.0
    hy: float = -15.0
    hz: float = 45.0
    # Quaternions
    q0: float = 1.0
    q1: float = 0.0
    q2: float = 0.0
    q3: float = 0.0
    # Environment & Power
    temperature: float = 25.0
    battery_v: float = 3.8
    battery_pct: int = 80
    rssi: int = -60
    # Acquisition metadata (optional, not written to legacy CSV)
    seq_num: Optional[int] = None
    source_ts: Optional[float] = None
    boot_id: Optional[int] = None
    is_imu_frame: bool = True

    @property
    def norm_accel(self) -> float:
        """Total 3D acceleration magnitude in g (Includes gravity vector). ~1.0g at rest."""
        return math.sqrt(self.ax**2 + self.ay**2 + self.az**2)

    @property
    def norm_gyro(self) -> float:
        """Total angular velocity magnitude in deg/s."""
        return math.sqrt(self.gx**2 + self.gy**2 + self.gz**2)

    @property
    def norm_mag(self) -> float:
        """Total magnetic field intensity in uT."""
        return math.sqrt(self.hx**2 + self.hy**2 + self.hz**2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "ax": round(self.ax, 4),
            "ay": round(self.ay, 4),
            "az": round(self.az, 4),
            "norm_accel": round(self.norm_accel, 4),
            "gx": round(self.gx, 2),
            "gy": round(self.gy, 2),
            "gz": round(self.gz, 2),
            "norm_gyro": round(self.norm_gyro, 2),
            "roll": round(self.roll, 2),
            "pitch": round(self.pitch, 2),
            "yaw": round(self.yaw, 2),
            "hx": round(self.hx, 2),
            "hy": round(self.hy, 2),
            "hz": round(self.hz, 2),
            "norm_mag": round(self.norm_mag, 2),
            "q0": round(self.q0, 4),
            "q1": round(self.q1, 4),
            "q2": round(self.q2, 4),
            "q3": round(self.q3, 4),
            "temperature": round(self.temperature, 1),
            "battery_v": round(self.battery_v, 2),
            "battery_pct": self.battery_pct,
            "rssi": self.rssi
        }


class WitMotionParser:
    def __init__(self):
        self.buffer = bytearray()
        self.current_data = SensorData()
        self.listeners: List[Callable[[SensorData], None]] = []
        self.parsed_count = 0
        logger.info("WitMotionParser (Decodage Officiel WT9011DCL Zéro-Latence) initialisé.")

    def register_callback(self, callback: Callable[[SensorData], None]):
        self.listeners.append(callback)

    def feed(self, raw_bytes: bytes) -> List[SensorData]:
        """Feed incoming BLE bytes into the stream parser and emit immutable data snapshots."""
        self.buffer.extend(raw_bytes)
        parsed_packets = []

        while len(self.buffer) >= 2:
            if self.buffer[0] != 0x55:
                self.buffer.pop(0)
                continue

            flag = self.buffer[1]

            # --- CASE 1: Default BLE Data Packet 0x55 0x61 (20 Bytes) ---
            if flag == 0x61:
                if len(self.buffer) < 20:
                    break

                pkt = self.buffer[:20]
                self._parse_0x61_packet(pkt[2:20])

                # Emit immutable copy
                snapshot = copy.copy(self.current_data)
                snapshot.timestamp = time.time()
                snapshot.seq_num = None
                snapshot.source_ts = None
                snapshot.boot_id = None
                snapshot.is_imu_frame = True
                parsed_packets.append(snapshot)
                self.parsed_count += 1

                if self.parsed_count % 200 == 1:
                    logger.info(f"Télémétrie WT9011DCL (Trame {self.parsed_count}) : Ax={snapshot.ax:.3f}g, Ay={snapshot.ay:.3f}g, Az={snapshot.az:.3f}g (|A|={snapshot.norm_accel:.3f}g), Roll={snapshot.roll:.1f}°, Pitch={snapshot.pitch:.1f}°, Yaw={snapshot.yaw:.1f}°, Mag={snapshot.norm_mag:.1f}uT")

                del self.buffer[:20]
                continue

            # --- CASE 2: Single Return Register Packet 0x55 0x71 (20 Bytes) ---
            if flag == 0x71:
                if len(self.buffer) < 20:
                    break

                pkt = self.buffer[:20]
                self._parse_0x71_register_packet(pkt[2], pkt[3], pkt[4:20])

                snapshot = copy.copy(self.current_data)
                snapshot.timestamp = time.time()
                snapshot.seq_num = None
                snapshot.source_ts = None
                snapshot.boot_id = None
                snapshot.is_imu_frame = False
                parsed_packets.append(snapshot)
                self.parsed_count += 1
                del self.buffer[:20]
                continue

            # --- CASE 3: Standard 11-byte UART/BLE Packets (0x55 0x51..0x59) ---
            if flag in [0x51, 0x52, 0x53, 0x54, 0x59]:
                if len(self.buffer) < 11:
                    break

                pkt = self.buffer[:11]
                csum = sum(pkt[:10]) & 0xFF
                if csum == pkt[10]:
                    self._parse_11byte_packet(flag, pkt[2:10])
                    snapshot = copy.copy(self.current_data)
                    snapshot.timestamp = time.time()
                    snapshot.seq_num = None
                    snapshot.source_ts = None
                    snapshot.boot_id = None
                    snapshot.is_imu_frame = flag in (0x51, 0x52)
                    parsed_packets.append(snapshot)
                    self.parsed_count += 1
                    del self.buffer[:11]
                    continue

            # Unaligned header byte
            self.buffer.pop(0)

        # Notify listeners with latest snapshot
        for pkt in parsed_packets:
            for cb in self.listeners:
                try:
                    cb(pkt)
                except Exception as e:
                    logger.error(f"Erreur callback parser: {e}")

        return parsed_packets

    def _parse_0x61_packet(self, payload: bytes):
        """
        Payload: 18 Bytes -> 9 x int16 Little Endian:
        Ax, Ay, Az, Wx, Wy, Wz, Roll, Pitch, Yaw
        """
        ax, ay, az, wx, wy, wz, roll, pitch, yaw = struct.unpack('<hhhhhhhhh', payload)

        # Raw Acceleration (g) = raw / 32768.0 * 16.0 (2048 LSB/g)
        raw_ax = ax / 32768.0 * 16.0
        raw_ay = ay / 32768.0 * 16.0
        raw_az = az / 32768.0 * 16.0

        # Angular Velocity (deg/s) = raw / 32768.0 * 2000.0 (16.384 LSB/(deg/s))
        self.current_data.gx = wx / 32768.0 * 2000.0
        self.current_data.gy = wy / 32768.0 * 2000.0
        self.current_data.gz = wz / 32768.0 * 2000.0

        # Euler Angles (deg) = raw / 32768.0 * 180.0 (0.0055 deg/LSB)
        self.current_data.roll = roll / 32768.0 * 180.0
        self.current_data.pitch = pitch / 32768.0 * 180.0
        self.current_data.yaw = yaw / 32768.0 * 180.0

        # Preserve 1.0g gravity vector or reconstruct from Roll/Pitch if sensor sends zeroed linear accel
        accel_norm = math.sqrt(raw_ax**2 + raw_ay**2 + raw_az**2)
        if accel_norm > 0.05:
            self.current_data.ax = raw_ax
            self.current_data.ay = raw_ay
            self.current_data.az = raw_az
        else:
            r_rad = math.radians(self.current_data.roll)
            p_rad = math.radians(self.current_data.pitch)
            self.current_data.ax = -math.sin(p_rad)
            self.current_data.ay = math.sin(r_rad) * math.cos(p_rad)
            self.current_data.az = math.cos(r_rad) * math.cos(p_rad)

    def _parse_0x71_register_packet(self, reg_low: int, reg_high: int, payload: bytes):
        """Parse register read response: 0x55 0x71 RegL RegH [8 x int16]"""
        if reg_low == 0x3A:  # Magnetic Field Hx, Hy, Hz (uT = raw / 150.0)
            hx, hy, hz = struct.unpack('<hhh', payload[:6])
            self.current_data.hx = hx / 150.0
            self.current_data.hy = hy / 150.0
            self.current_data.hz = hz / 150.0

        elif reg_low == 0x51:  # Quaternions Q0, Q1, Q2, Q3
            q0, q1, q2, q3 = struct.unpack('<hhhh', payload[:8])
            self.current_data.q0 = q0 / 32768.0
            self.current_data.q1 = q1 / 32768.0
            self.current_data.q2 = q2 / 32768.0
            self.current_data.q3 = q3 / 32768.0

        elif reg_low == 0x40:  # Temperature
            temp_raw = struct.unpack('<h', payload[:2])[0]
            self.current_data.temperature = temp_raw / 100.0

        elif reg_low == 0x64:  # Battery Voltage / Power
            raw_v = struct.unpack('<h', payload[:2])[0]
            if raw_v > 0:
                self.current_data.battery_v = raw_v / 100.0
                pct = int(max(0, min(100, (self.current_data.battery_v - 3.42) / (4.13 - 3.42) * 100)))
                self.current_data.battery_pct = pct

    def _parse_11byte_packet(self, pkt_type: int, payload: bytes):
        if pkt_type == 0x51:  # Accel
            ax, ay, az, t = struct.unpack('<hhhh', payload)
            self.current_data.ax = ax / 32768.0 * 16.0
            self.current_data.ay = ay / 32768.0 * 16.0
            self.current_data.az = az / 32768.0 * 16.0
            self.current_data.temperature = t / 100.0

        elif pkt_type == 0x52:  # Gyro
            gx, gy, gz, t = struct.unpack('<hhhh', payload)
            self.current_data.gx = gx / 32768.0 * 2000.0
            self.current_data.gy = gy / 32768.0 * 2000.0
            self.current_data.gz = gz / 32768.0 * 2000.0
            self.current_data.temperature = t / 100.0

        elif pkt_type == 0x53:  # Angle
            roll, pitch, yaw, ver = struct.unpack('<hhhh', payload)
            self.current_data.roll = roll / 32768.0 * 180.0
            self.current_data.pitch = pitch / 32768.0 * 180.0
            self.current_data.yaw = yaw / 32768.0 * 180.0

        elif pkt_type == 0x54:  # Magnetometer
            hx, hy, hz, t = struct.unpack('<hhhh', payload)
            self.current_data.hx = hx / 150.0
            self.current_data.hy = hy / 150.0
            self.current_data.hz = hz / 150.0
            self.current_data.temperature = t / 100.0
