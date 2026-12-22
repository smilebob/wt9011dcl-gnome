"""
Abstract TelemetrySource interface unifying direct BLE, ESP32 UDP relay,
offline CSV replay, and the simulator around lossless SensorData emission.
"""

from abc import ABC, abstractmethod
from typing import Callable

from .protocol import SensorData


class TelemetrySource(ABC):
    """Common contract for all telemetry acquisition sources."""

    @abstractmethod
    def start(self) -> None:
        """Starts acquiring and emitting telemetry samples."""

    @abstractmethod
    def stop(self) -> None:
        """Stops acquisition and releases transport resources."""

    @abstractmethod
    def register_lossless_callback(self, cb: Callable[[SensorData], None]) -> None:
        """Registers a callback invoked synchronously for every decoded frame before UI decimation."""

    @abstractmethod
    def unregister_lossless_callback(self, cb: Callable[[SensorData], None]) -> None:
        """Removes a previously registered lossless callback."""

    @abstractmethod
    def register_status_callback(self, cb: Callable[[str, str], None]) -> None:
        """Registers a callback for transport status transitions (status_code, message)."""
