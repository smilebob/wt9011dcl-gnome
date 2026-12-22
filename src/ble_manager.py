"""
Async Bleak Bluetooth LE Manager integrated with GLib main loop.
Features Zero-Latency UI dispatching to eliminate GLib main loop queue congestion and latency accumulation.
"""

import asyncio
import threading
import time
from typing import Any, List, Dict, Optional, Callable
from gi.repository import GLib

from .logger import get_logger
from .telemetry_source import TelemetrySource

logger = get_logger("ble")

try:
    from bleak import BleakScanner, BleakClient
    from bleak.backends.device import BLEDevice
    HAS_BLEAK = True
except ImportError:
    HAS_BLEAK = False

from .protocol import WitMotionParser, SensorData

NOTIFY_UUIDS = [
    "0000ffe1-0000-1000-8000-00805f9b34fb",
    "0000ffe4-0000-1000-8000-00805f9b34fb",
    "0000fff1-0000-1000-8000-00805f9b34fb",
    "0000ffe9-0000-1000-8000-00805f9b34fb",
]

WRITE_UUIDS = [
    "0000ffe2-0000-1000-8000-00805f9b34fb",
    "0000fff2-0000-1000-8000-00805f9b34fb",
]


class BLEManager(TelemetrySource):
    def __init__(self):
        self.parser = WitMotionParser()
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.thread: Optional[threading.Thread] = None
        self.client: Optional['BleakClient'] = None

        self.connected_device: Optional['BLEDevice'] = None
        self.is_connecting = False
        self.is_connected = False

        self.poll_timer_id: Optional[int] = None
        self.can_write_gatt = True

        # Lossless subscribers (invoked synchronously on asyncio thread before UI decimation)
        self._lossless_lock = threading.Lock()
        self._lossless_callbacks: List[Callable[[SensorData], None]] = []
        self._status_callbacks: List[Callable[[str, str], None]] = []

        # Zero-latency UI dispatcher state
        self.latest_sensor_data: Optional[SensorData] = None
        self.pending_ui_idle = False

        self.on_device_found_cb: Optional[Callable[[Dict[str, Any]], None]] = None
        self.on_status_change_cb: Optional[Callable[[str, str], None]] = None
        self.on_data_cb: Optional[Callable[[SensorData], None]] = None

        self.parser.register_callback(self._on_parsed_data)

    def start(self) -> None:
        """Starts the BLE asyncio loop if not already running."""
        if not self.thread or not self.thread.is_alive():
            self._start_event_loop()

    def stop(self) -> None:
        """Disconnects any active BLE device."""
        self.disconnect()

    def register_lossless_callback(self, cb: Callable[[SensorData], None]) -> None:
        """Registers a callback invoked for every decoded frame before UI coalescing."""
        with self._lossless_lock:
            if cb not in self._lossless_callbacks:
                self._lossless_callbacks.append(cb)

    def unregister_lossless_callback(self, cb: Callable[[SensorData], None]) -> None:
        """Removes a previously registered lossless callback."""
        with self._lossless_lock:
            if cb in self._lossless_callbacks:
                self._lossless_callbacks.remove(cb)

    def register_status_callback(self, cb: Callable[[str, str], None]) -> None:
        """Registers an additional status callback."""
        with self._lossless_lock:
            if cb not in self._status_callbacks:
                self._status_callbacks.append(cb)

    def add_callback(self, cb: Callable[[SensorData], None]):
        """Registers callback for real-time sensor data updates."""
        self.on_data_cb = cb
        self._start_event_loop()

    def _start_event_loop(self):
        """Starts a background thread with an asyncio event loop."""
        logger.info("Démarrage du thread d'événement asyncio pour le Bluetooth...")
        def run_loop():
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            logger.info("Boucle asyncio BLE prête et en cours d'exécution.")
            self.loop.run_forever()

        self.thread = threading.Thread(target=run_loop, daemon=True)
        self.thread.start()

    def set_on_device_found(self, cb: Callable[[Dict[str, Any]], None]):
        self.on_device_found_cb = cb

    def set_on_status_change(self, cb: Callable[[str, str], None]):
        self.on_status_change_cb = cb

    def set_on_data(self, cb: Callable[[SensorData], None]):
        self.on_data_cb = cb

    def _notify_status(self, status: str, msg: str):
        logger.info(f"Statut BLE -> [{status}]: {msg}")
        if self.on_status_change_cb:
            GLib.idle_add(self.on_status_change_cb, status, msg)
        with self._lossless_lock:
            extra_cbs = list(self._status_callbacks)
        for cb in extra_cbs:
            GLib.idle_add(cb, status, msg)

    def _on_parsed_data(self, data: SensorData):
        """Called instantaneously in real-time when a frame is parsed."""
        with self._lossless_lock:
            lossless_cbs = list(self._lossless_callbacks)
        for cb in lossless_cbs:
            try:
                cb(data)
            except Exception as err:
                logger.error(f"Erreur callback sans perte BLE: {err}")

        self.latest_sensor_data = data
        if not self.pending_ui_idle and self.on_data_cb:
            self.pending_ui_idle = True
            GLib.idle_add(self._dispatch_latest_ui_data)

    def _dispatch_latest_ui_data(self) -> bool:
        """Dispatches the absolute latest available sensor data to GTK UI without queue buildup."""
        self.pending_ui_idle = False
        if self.latest_sensor_data and self.on_data_cb:
            self.on_data_cb(self.latest_sensor_data)
        return False  # Run once per GLib main loop tick

    def start_scan(self, duration_sec: int = 8):
        """Triggers asynchronous BLE scan."""
        if not HAS_BLEAK or not self.loop:
            logger.error("Impossible de lancer la recherche BLE: Bleak non disponible.")
            self._notify_status("error", "Bibliothèque Bleak non disponible sur ce système.")
            return

        logger.info(f"Lancement de la recherche BLE (Durée: {duration_sec}s)...")
        asyncio.run_coroutine_threadsafe(self._async_scan(duration_sec), self.loop)

    async def _async_scan(self, duration: int):
        self._notify_status("scanning", "Recherche de périphériques Bluetooth BLE...")
        found_devices: Dict[str, Dict[str, Any]] = {}

        def detection_callback(device: 'BLEDevice', advertisement_data):
            name = device.name or advertisement_data.local_name or "Périphérique Inconnu"
            rssi = advertisement_data.rssi or device.rssi or -100

            is_wt901 = "WT901" in name.upper() or "WIT" in name.upper() or "HC-08" in name.upper() or "BLE" in name.upper()

            info = {
                "address": device.address,
                "name": name,
                "rssi": rssi,
                "device": device,
                "is_wt901": is_wt901
            }
            if device.address not in found_devices:
                found_devices[device.address] = info
                logger.info(f"Périphérique BLE trouvé: {name} [{device.address}] RSSI={rssi} dBm (WT901={is_wt901})")
                if self.on_device_found_cb:
                    GLib.idle_add(self.on_device_found_cb, info)

        scanner = BleakScanner(detection_callback)
        try:
            await scanner.start()
            await asyncio.sleep(duration)
            await scanner.stop()
            logger.info(f"Scan BLE terminé. Total: {len(found_devices)} appareils détectés.")
            self._notify_status("scan_done", f"Recherche terminée. {len(found_devices)} appareil(s) détecté(s).")
        except Exception as e:
            logger.error(f"Erreur durant le scan BLE: {e}")
            self._notify_status("error", f"Erreur lors de la recherche BLE: {e}")

    def connect(self, address_or_device):
        """Connects to a specific BLE device."""
        if not self.loop:
            return
        logger.info(f"Demande de connexion BLE vers {address_or_device}")
        asyncio.run_coroutine_threadsafe(self._async_connect(address_or_device), self.loop)

    async def _async_connect(self, target):
        if self.is_connecting or self.is_connected:
            await self._async_disconnect()

        self.is_connecting = True
        self.is_connected = False
        self.can_write_gatt = True
        addr = target.address if hasattr(target, 'address') else target
        self._notify_status("connecting", f"Connexion à {addr}...")

        try:
            self.client = BleakClient(target, disconnected_callback=self._on_disconnected)
            await self.client.connect()
            self.is_connected = self.client.is_connected

            if self.is_connected:
                self.is_connecting = False
                logger.info(f"Connexion GATT établie avec succès avec {addr}")
                self._notify_status("connected", f"Connecté à {addr}")

                notify_char = None
                for service in self.client.services:
                    for char in service.characteristics:
                        if "notify" in char.properties:
                            notify_char = char
                            if char.uuid.lower() in NOTIFY_UUIDS:
                                break

                if notify_char:
                    logger.info(f"Abonnement aux notifications sur la caractéristique {notify_char.uuid}")
                    await self.client.start_notify(notify_char.uuid, self._ble_notification_handler)
                    self._notify_status("streaming", f"Flux de données actif sur {notify_char.uuid[:8]}...")

                    # Start periodic Magnetometer & Battery Polling (every 2.0s)
                    GLib.idle_add(self._start_polling_timer)

                else:
                    logger.warning("Aucune caractéristique Notification trouvée sur le périphérique BLE.")
                    self._notify_status("warning", "Connecté, mais aucune caractéristique Notify trouvée.")
            else:
                self.is_connecting = False
                logger.error("Échec de connexion BleakClient.is_connected est False")
                self._notify_status("error", "Échec de la connexion BLE.")

        except Exception as e:
            self.is_connecting = False
            self.is_connected = False
            logger.error(f"Exception de connexion BLE: {e}")
            self._notify_status("error", f"Erreur de connexion: {e}")

    def _start_polling_timer(self):
        self._stop_polling_timer()
        logger.info("Démarrage des requêtes du Champ Magnétique (0x3A) et de la Batterie (0x64)...")
        self.poll_timer_id = GLib.timeout_add(2000, self._poll_extra_registers)

    def _stop_polling_timer(self):
        if self.poll_timer_id:
            GLib.source_remove(self.poll_timer_id)
            self.poll_timer_id = None

    def _poll_extra_registers(self) -> bool:
        if not self.is_connected or not self.can_write_gatt:
            return False

        # Command FF AA 27 3A 00 -> Read Magnetometer (0x3A)
        cmd_mag = bytes([0xFF, 0xAA, 0x27, 0x3A, 0x00])
        # Command FF AA 27 64 00 -> Read Battery Power (0x64)
        cmd_power = bytes([0xFF, 0xAA, 0x27, 0x64, 0x00])

        self.send_command(cmd_mag)
        self.send_command(cmd_power)
        return True

    def send_command(self, cmd_bytes: bytes):
        if self.loop and self.is_connected and self.client and self.can_write_gatt:
            asyncio.run_coroutine_threadsafe(self._async_send(cmd_bytes), self.loop)

    def calibrate_accel(self):
        """Sends Accelerometer Flat Surface Calibration sequence to WT9011DCL."""
        logger.info("Envoi de la commande d'étalonnage de l'accéléromètre (à plat)...")
        # 1. Unlock EEPROM: FF AA 68 B5 88
        self.send_command(bytes([0xFF, 0xAA, 0x68, 0xB5, 0x88]))
        # 2. Calibration Command: FF AA 01 01 00 (0x01 = Accel Calibration)
        self.send_command(bytes([0xFF, 0xAA, 0x01, 0x01, 0x00]))
        # 3. Save EEPROM: FF AA 00 00 00
        self.send_command(bytes([0xFF, 0xAA, 0x00, 0x00, 0x00]))

    def calibrate_gyro(self):
        """Sends Gyroscope Zero Calibration sequence to WT9011DCL."""
        logger.info("Envoi de la commande de réinitialisation du Gyroscope...")
        self.send_command(bytes([0xFF, 0xAA, 0x68, 0xB5, 0x88]))
        self.send_command(bytes([0xFF, 0xAA, 0x01, 0x00, 0x00]))
        self.send_command(bytes([0xFF, 0xAA, 0x00, 0x00, 0x00]))

    def calibrate_mag(self):
        """Sends Magnetometer 3D Rotation Calibration sequence to WT9011DCL."""
        logger.info("Envoi de la commande d'étalonnage du magnétomètre (boussole)...")
        self.send_command(bytes([0xFF, 0xAA, 0x68, 0xB5, 0x88]))
        self.send_command(bytes([0xFF, 0xAA, 0x01, 0x02, 0x00]))
        self.send_command(bytes([0xFF, 0xAA, 0x00, 0x00, 0x00]))

    def disconnect(self):
        """Disconnects BLE device asynchronously."""
        self._stop_polling_timer()
        if self.loop and self.loop.is_running():
            logger.info("Demande de déconnexion BLE envoyée à la boucle d'événements...")
            asyncio.run_coroutine_threadsafe(self._async_disconnect(), self.loop)

    async def _async_disconnect(self):
        if self.client and self.client.is_connected:
            try:
                logger.info("Déconnexion active du client Bleak Bluetooth...")
                await self.client.disconnect()
                logger.info("Client Bleak déconnecté avec succès.")
            except Exception as e:
                logger.warning(f"Exception lors de la déconnexion Bleak: {e}")
        self.is_connected = False
        self.is_connecting = False
        self.client = None
        self._notify_status("disconnected", "Déconnecté du périphérique Bluetooth.")

    def _on_disconnected(self, client):
        logger.info("Signal de déconnexion inattendu ou officiel reçu du périphérique Bluetooth.")
        self.is_connected = False
        self.is_connecting = False
        self._stop_polling_timer()
        self._notify_status("disconnected", "Le périphérique Bluetooth a été déconnecté.")

    def _ble_notification_handler(self, sender, data: bytes):
        self.parser.feed(data)

    def send_calibration_command(self, cmd_bytes: bytes):
        self.send_command(cmd_bytes)

    async def _async_send(self, data: bytes):
        if not self.client or not self.is_connected:
            return
        try:
            write_char = None
            for service in self.client.services:
                for char in service.characteristics:
                    if "write" in char.properties or "write-without-response" in char.properties:
                        write_char = char
                        if char.uuid.lower() in WRITE_UUIDS:
                            break

            if write_char:
                use_response = "write" in write_char.properties and "write-without-response" not in write_char.properties
                await self.client.write_gatt_char(write_char, data, response=use_response)
        except Exception as e:
            if "INSUFFICIENT_AUTHORIZATION" in str(e) or "Authorization" in str(e):
                logger.warning("Écriture GATT refusée par l'appareil (Autorisation requise). Désactivation du requêtage actif.")
                self.can_write_gatt = False
                self._stop_polling_timer()
            else:
                logger.debug(f"Remarque d'écriture GATT: {e}")

    def shutdown(self):
        """Cleanly stops BLE client, terminates loop and joins background thread on app exit."""
        logger.info("Arrêt complet du gestionnaire BLE (App Exit)...")
        self._stop_polling_timer()
        if self.loop and self.loop.is_running():
            try:
                future = asyncio.run_coroutine_threadsafe(self._async_disconnect(), self.loop)
                future.result(timeout=1.5)
            except Exception as e:
                logger.warning(f"Délai d'attente de déconnexion BLE expiré durant l'arrêt: {e}")

            logger.info("Arrêt de la boucle d'événements asyncio BLE...")
            self.loop.call_soon_threadsafe(self.loop.stop)

        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.0)
            logger.info("Thread BLE terminé proprement.")
