"""
Unidirectional ESP32-C3/S3 SoftAP UDP TelemetrySource.

Wire format (UDP port 5555, little-endian):
  Header (19 bytes): struct '<2sHIQbBB'
    - magic       (2s)     : b'WT' (0x57 0x54)
    - boot_id     (uint16) : random ID per ESP32 boot (detects mid-session reboot)
    - seq         (uint32) : monotonic sequence number of the newest frame in datagram
    - esp_ts_us   (uint64) : monotonic ESP32 microsecond timestamp
    - rssi        (int8)   : BLE RSSI between WT9011DCL and ESP32
    - frame_count (uint8)  : 1..3 (oldest-first sliding redundancy window)
    - frame_len   (uint8)  : 20 (WitMotion 0x61 packet length)
  Payload: frame_count * frame_len raw WitMotion bytes.
"""

from collections import deque
import socket
import struct
import threading
from typing import Callable, Deque, List, Optional, Set

from .logger import get_logger
from .protocol import SensorData, WitMotionParser
from .telemetry_source import TelemetrySource

try:
    from gi.repository import GLib
    HAS_GLIB = True
except ImportError:
    HAS_GLIB = False

logger = get_logger("esp32_udp")

UDP_HEADER_FMT = "<2sHIQbBB"
UDP_HEADER_SIZE = struct.calcsize(UDP_HEADER_FMT)
UDP_MAGIC = b"WT"
HEARTBEAT_PAYLOAD = b"WTHB"
HEARTBEAT_ACK_PAYLOAD = b"WTOK"
MAX_FRAME_COUNT = 3
EXPECTED_FRAME_LEN = 20
DEDUP_WINDOW_SIZE = 64


class ESP32UDPSource(TelemetrySource):
    """Receives unidirectional WitMotion telemetry over UDP from an ESP32 SoftAP bridge."""

    def __init__(
        self,
        listen_host: str = "0.0.0.0",
        listen_port: int = 5555,
        esp32_host: str = "192.168.4.1",
        esp32_port: int = 5555,
        heartbeat_interval_s: float = 2.0,
        on_ui_data_cb: Optional[Callable[[SensorData], None]] = None,
    ):
        self.listen_host = listen_host
        self.listen_port = listen_port
        self.esp32_host = esp32_host
        self.esp32_port = esp32_port
        self.heartbeat_interval_s = heartbeat_interval_s
        self.on_ui_data_cb = on_ui_data_cb

        self.parser = WitMotionParser()
        self._sock: Optional[socket.socket] = None
        self._stop_event = threading.Event()
        self._rx_thread: Optional[threading.Thread] = None
        self._hb_thread: Optional[threading.Thread] = None

        self._lock = threading.Lock()
        self._lossless_callbacks: List[Callable[[SensorData], None]] = []
        self._status_callbacks: List[Callable[[str, str], None]] = []

        # Deduplication & reboot tracking
        self._current_boot_id: Optional[int] = None
        self._seen_order: Deque[int] = deque()
        self._seen_set: Set[int] = set()
        self.reboot_count = 0
        self.malformed_count = 0

        # Decimated UI dispatcher state
        self._latest_ui_data: Optional[SensorData] = None
        self._pending_ui_idle = False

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

    def set_on_ui_data(self, cb: Optional[Callable[[SensorData], None]]) -> None:
        self.on_ui_data_cb = cb

    def start(self) -> None:
        if self._rx_thread and self._rx_thread.is_alive():
            return

        self._stop_event.clear()
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.listen_host, self.listen_port))
            sock.settimeout(0.2)
            self._sock = sock
        except OSError as err:
            logger.error(f"Impossible d'ouvrir le socket UDP {self.listen_host}:{self.listen_port}: {err}")
            self._notify_status("error", f"Erreur UDP: {err}")
            return

        self._rx_thread = threading.Thread(target=self._rx_loop, name="esp32-udp-rx", daemon=True)
        self._hb_thread = threading.Thread(target=self._hb_loop, name="esp32-udp-hb", daemon=True)
        self._rx_thread.start()
        self._hb_thread.start()
        self._notify_status("listening", f"Écoute ESP32 UDP sur {self.listen_host}:{self.listen_port}")

    def stop(self) -> None:
        self._stop_event.set()
        if self._rx_thread and self._rx_thread.is_alive():
            self._rx_thread.join(timeout=1.5)
        if self._hb_thread and self._hb_thread.is_alive():
            self._hb_thread.join(timeout=1.5)
        self._rx_thread = None
        self._hb_thread = None
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        self._notify_status("disconnected", "Source ESP32 UDP arrêtée.")

    def parse_datagram(self, raw: bytes) -> List[SensorData]:
        """Validates, deduplicates, and decodes a single ESP32 UDP datagram."""
        if raw == HEARTBEAT_ACK_PAYLOAD:
            return []
        if len(raw) < UDP_HEADER_SIZE:
            self.malformed_count += 1
            return []

        magic, boot_id, newest_seq, esp_ts_us, rssi, frame_count, frame_len = struct.unpack(
            UDP_HEADER_FMT, raw[:UDP_HEADER_SIZE]
        )
        if (
            magic != UDP_MAGIC
            or frame_count < 1
            or frame_count > MAX_FRAME_COUNT
            or frame_len != EXPECTED_FRAME_LEN
            or len(raw) != UDP_HEADER_SIZE + frame_count * frame_len
        ):
            self.malformed_count += 1
            return []

        if self._current_boot_id is None:
            self._current_boot_id = boot_id
        elif boot_id != self._current_boot_id:
            self.reboot_count += 1
            logger.warning(
                f"Redémarrage ESP32 détecté (boot_id {self._current_boot_id} -> {boot_id})."
            )
            self._current_boot_id = boot_id
            self._seen_order.clear()
            self._seen_set.clear()
            self._notify_status("reconnected", f"ESP32 redémarré (boot_id={boot_id})")

        emitted: List[SensorData] = []
        payload = raw[UDP_HEADER_SIZE:]
        source_ts = esp_ts_us / 1_000_000.0

        # Frames are ordered oldest-first: newest_seq - (frame_count - 1) .. newest_seq
        for idx in range(frame_count):
            frame_seq = (newest_seq - (frame_count - 1) + idx) & 0xFFFFFFFF
            if frame_seq in self._seen_set:
                continue

            self._mark_seen(frame_seq)
            offset = idx * frame_len
            frame_bytes = payload[offset : offset + frame_len]
            packets = self.parser.feed(frame_bytes)
            for pkt in packets:
                pkt.seq_num = frame_seq
                pkt.boot_id = boot_id
                pkt.source_ts = source_ts
                pkt.rssi = rssi
                emitted.append(pkt)

        return emitted

    def _mark_seen(self, seq: int) -> None:
        self._seen_set.add(seq)
        self._seen_order.append(seq)
        while len(self._seen_order) > DEDUP_WINDOW_SIZE:
            old = self._seen_order.popleft()
            self._seen_set.discard(old)

    def _rx_loop(self) -> None:
        while not self._stop_event.is_set() and self._sock:
            try:
                raw, _addr = self._sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                break

            packets = self.parse_datagram(raw)
            if not packets:
                continue

            with self._lock:
                callbacks = list(self._lossless_callbacks)

            for pkt in packets:
                for cb in callbacks:
                    try:
                        cb(pkt)
                    except Exception as err:
                        logger.error(f"Erreur callback sans perte ESP32 UDP: {err}")

                self._schedule_ui_dispatch(pkt)

    def _hb_loop(self) -> None:
        while not self._stop_event.is_set() and self._sock:
            try:
                self._sock.sendto(HEARTBEAT_PAYLOAD, (self.esp32_host, self.esp32_port))
            except OSError:
                pass
            self._stop_event.wait(self.heartbeat_interval_s)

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
        logger.info(f"Statut ESP32 UDP -> [{status}]: {msg}")
        with self._lock:
            callbacks = list(self._status_callbacks)
        for cb in callbacks:
            if HAS_GLIB:
                GLib.idle_add(cb, status, msg)
            else:
                cb(status, msg)
