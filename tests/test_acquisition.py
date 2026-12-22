"""
Phase 1 unit tests: WitMotionParser IMU gating, BLEManager lossless dispatch,
asynchronous DataRecorder concurrency, and ESP32UDPSource framing/deduplication.
"""

import csv
import os
import socket
import struct
import tempfile
import threading
import unittest

from src.ble_manager import BLEManager
from src.esp32_udp_source import (
    ESP32UDPSource,
    HEARTBEAT_ACK_PAYLOAD,
    UDP_HEADER_FMT,
    UDP_MAGIC,
)
from src.protocol import SensorData, WitMotionParser
from src.recorder import CSV_HEADERS, DataRecorder


def make_0x61_frame(ax_g: float = 0.0, ay_g: float = 0.0, az_g: float = 1.0, gz_dps: float = 0.0) -> bytes:
    """Builds a valid 20-byte WitMotion 0x55 0x61 packet."""
    ax = int(ax_g / 16.0 * 32768.0)
    ay = int(ay_g / 16.0 * 32768.0)
    az = int(az_g / 16.0 * 32768.0)
    gz = int(gz_dps / 2000.0 * 32768.0)
    payload = struct.pack("<hhhhhhhhh", ax, ay, az, 0, 0, gz, 0, 0, 0)
    return bytes([0x55, 0x61]) + payload


def make_0x71_battery_frame(voltage_v: float = 3.95) -> bytes:
    """Builds a valid 20-byte WitMotion 0x55 0x71 register read response (battery 0x64)."""
    raw_v = round(voltage_v * 100)
    payload = struct.pack("<h", raw_v) + bytes(14)
    return bytes([0x55, 0x71, 0x64, 0x00]) + payload


def make_esp32_datagram(
    frames: list[bytes],
    seq: int,
    boot_id: int = 42,
    esp_ts_us: int = 1_500_000,
    rssi: int = -58,
) -> bytes:
    header = struct.pack(
        UDP_HEADER_FMT,
        UDP_MAGIC,
        boot_id,
        seq,
        esp_ts_us,
        rssi,
        len(frames),
        20,
    )
    return header + b"".join(frames)


class TestProtocolImuGating(unittest.TestCase):
    def test_0x61_is_imu_and_0x71_is_not_imu(self):
        parser = WitMotionParser()
        pkts_imu = parser.feed(make_0x61_frame(az_g=1.0))
        self.assertEqual(len(pkts_imu), 1)
        self.assertTrue(pkts_imu[0].is_imu_frame)

        pkts_reg = parser.feed(make_0x71_battery_frame(4.02))
        self.assertEqual(len(pkts_reg), 1)
        self.assertFalse(pkts_reg[0].is_imu_frame)
        self.assertAlmostEqual(pkts_reg[0].battery_v, 4.02, places=2)

    def test_metadata_does_not_leak_across_snapshots(self):
        parser = WitMotionParser()
        p1 = parser.feed(make_0x61_frame(ax_g=0.5))[0]
        p1.seq_num = 99
        p1.source_ts = 123.456
        p1.boot_id = 7

        p2 = parser.feed(make_0x61_frame(ax_g=0.2))[0]
        self.assertIsNone(p2.seq_num)
        self.assertIsNone(p2.source_ts)
        self.assertIsNone(p2.boot_id)
        self.assertTrue(p2.is_imu_frame)


class TestBLEManagerLossless(unittest.TestCase):
    def test_lossless_callback_receives_all_frames_when_ui_busy(self):
        ble = BLEManager()
        received: list[SensorData] = []
        ble.register_lossless_callback(received.append)

        # Simulate saturated GTK main loop (pending_ui_idle stays True)
        ble.pending_ui_idle = True
        ui_received: list[SensorData] = []
        ble.set_on_data(ui_received.append)

        for i in range(25):
            ble.parser.feed(make_0x61_frame(ax_g=0.01 * i, az_g=1.0))

        self.assertEqual(len(received), 25)
        self.assertEqual(len(ui_received), 0)

        ble.unregister_lossless_callback(received.append)
        ble.parser.feed(make_0x61_frame(az_g=1.0))
        self.assertEqual(len(received), 25)


class TestAsyncDataRecorder(unittest.TestCase):
    def test_concurrent_enqueue_and_clean_flush(self):
        recorder = DataRecorder()
        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = os.path.join(tmpdir, "session.csv")
            self.assertTrue(recorder.start_recording(csv_path))

            def producer():
                for i in range(200):
                    recorder.add_sample(SensorData(timestamp=1000.0 + i * 0.02, az=1.0, is_imu_frame=True))
                # Auxiliary register frames must be ignored by CSV recorder
                for _ in range(10):
                    recorder.add_sample(SensorData(timestamp=1005.0, az=1.0, is_imu_frame=False))

            worker = threading.Thread(target=producer)
            worker.start()
            worker.join()

            total = recorder.stop_recording()
            self.assertEqual(total, 200)
            self.assertEqual(recorder.dropped_count, 0)

            with open(csv_path, newline="", encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
            self.assertEqual(rows[0], CSV_HEADERS)
            self.assertEqual(len(rows), 201)


class TestESP32UDPSource(unittest.TestCase):
    def test_sliding_redundancy_dedup_and_loss_recovery(self):
        src = ESP32UDPSource()
        f1 = make_0x61_frame(ax_g=0.1, az_g=1.0)
        f2 = make_0x61_frame(ax_g=0.2, az_g=1.0)
        f3 = make_0x61_frame(ax_g=0.3, az_g=1.0)

        # Datagram 1: seq=10, contains [f1]
        out1 = src.parse_datagram(make_esp32_datagram([f1], seq=10, boot_id=100, esp_ts_us=1_000_000))
        self.assertEqual([p.seq_num for p in out1], [10])
        self.assertEqual(out1[0].boot_id, 100)
        self.assertAlmostEqual(out1[0].source_ts, 1.0, places=6)
        self.assertEqual(out1[0].rssi, -58)

        # Simulate datagram seq=11 dropped on Wi-Fi!
        # Datagram 3 arrives: seq=12, contains [f1(10), f2(11), f3(12)]
        out3 = src.parse_datagram(make_esp32_datagram([f1, f2, f3], seq=12, boot_id=100, esp_ts_us=1_040_000))
        # f1(10) is deduplicated; f2(11) is recovered; f3(12) is emitted in order
        self.assertEqual([p.seq_num for p in out3], [11, 12])
        self.assertAlmostEqual(out3[0].ax, 0.2, places=2)
        self.assertAlmostEqual(out3[1].ax, 0.3, places=2)

    def test_reboot_detection_resets_dedup(self):
        src = ESP32UDPSource()
        f1 = make_0x61_frame(az_g=1.0)
        src.parse_datagram(make_esp32_datagram([f1], seq=5, boot_id=1))
        self.assertEqual(src.reboot_count, 0)

        # ESP32 reboots -> new boot_id=2, seq restarts at 0
        out = src.parse_datagram(make_esp32_datagram([f1], seq=0, boot_id=2))
        self.assertEqual(src.reboot_count, 1)
        self.assertEqual([p.seq_num for p in out], [0])
        self.assertEqual(out[0].boot_id, 2)

    def test_heartbeat_ack_ignored_without_malformed_increment(self):
        src = ESP32UDPSource()
        self.assertEqual(src.parse_datagram(HEARTBEAT_ACK_PAYLOAD), [])
        self.assertEqual(src.malformed_count, 0)

    def test_malformed_datagrams_rejected(self):
        src = ESP32UDPSource()
        self.assertEqual(src.parse_datagram(b"short"), [])
        self.assertEqual(src.parse_datagram(b"XX" + bytes(38)), [])
        # Wrong payload length
        bad = struct.pack(UDP_HEADER_FMT, UDP_MAGIC, 1, 1, 100, -50, 2, 20) + bytes(20)
        self.assertEqual(src.parse_datagram(bad), [])
        self.assertEqual(src.malformed_count, 3)

    def test_live_localhost_udp_loopback(self):
        # Pick an ephemeral port
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()

        src = ESP32UDPSource(
            listen_host="127.0.0.1",
            listen_port=port,
            esp32_host="127.0.0.1",
            esp32_port=port + 1,
            heartbeat_interval_s=5.0,
        )
        received: list[SensorData] = []
        done = threading.Event()

        def on_pkt(pkt: SensorData):
            received.append(pkt)
            if len(received) >= 2:
                done.set()

        src.register_lossless_callback(on_pkt)
        src.start()
        try:
            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                f1 = make_0x61_frame(az_g=1.0)
                f2 = make_0x61_frame(az_g=1.5)
                sender.sendto(make_esp32_datagram([f1], seq=1, boot_id=77), ("127.0.0.1", port))
                sender.sendto(make_esp32_datagram([f1, f2], seq=2, boot_id=77), ("127.0.0.1", port))
            finally:
                sender.close()
            self.assertTrue(done.wait(timeout=2.0))
            self.assertEqual([p.seq_num for p in received], [1, 2])
        finally:
            src.stop()


if __name__ == "__main__":
    unittest.main()
