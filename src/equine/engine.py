"""
Threaded EquineLocomotionEngine orchestrating lossless ingestion from a bounded
queue, DSP execution, session summary aggregation, and decimated snapshot emission.
"""

from collections import deque
import queue
import threading
from typing import Callable, Deque, List, Optional

import numpy as np

from ..logger import get_logger
from ..protocol import SensorData
from .dsp import (
    CanterLeadDetector,
    GaitClassifier,
    MountingCalibrator,
    SignalQualityMonitor,
    SymmetryAnalyzer,
    TrackSegmenter,
)
from .models import (
    AnatomicalSample,
    BaselineStats,
    DSPConfig,
    Gait,
    LocomotionSnapshot,
    SessionSummary,
    SignalState,
    TrackContext,
)

logger = get_logger("equine_engine")


class EquineLocomotionEngine:
    """Real-time equine locomotion DSP orchestrator running on a dedicated worker thread."""

    def __init__(
        self,
        config: DSPConfig = DSPConfig(),
        baseline: BaselineStats = BaselineStats(),
        on_snapshot: Optional[Callable[[LocomotionSnapshot], None]] = None,
    ):
        self.config = config
        self._on_snapshot = on_snapshot

        self.quality = SignalQualityMonitor(config)
        self.calibrator = MountingCalibrator(config)
        self.segmenter = TrackSegmenter(config)
        self.gait_classifier = GaitClassifier(config)
        self.canter_detector = CanterLeadDetector(config)
        self.symmetry = SymmetryAnalyzer(config, baseline)

        self._queue: queue.Queue[Optional[SensorData]] = queue.Queue(maxsize=config.queue_maxsize)
        self._worker_thread: Optional[threading.Thread] = None
        self._running = False
        self.overflow_drops = 0

        # Sliding buffers for windowed DSP
        self._window_samples: Deque[AnatomicalSample] = deque(maxlen=512)
        self._straight_raw_accels: List[np.ndarray] = []
        self._straight_trot_az: List[float] = []
        self._last_turn_context: TrackContext = TrackContext.STRAIGHT
        self._last_gait_eval_ts: Optional[float] = None
        self._last_ui_emit_ts: Optional[float] = None

        self._total_frames = 0
        self._degraded_frames = 0
        self.latest_snapshot: LocomotionSnapshot = LocomotionSnapshot(
            timestamp=0.0,
            baseline_state=self.symmetry.baseline_state,
            baseline_sessions_count=baseline.session_count,
            baseline_required_sessions=config.baseline_min_sessions,
        )

    def set_on_snapshot(self, cb: Optional[Callable[[LocomotionSnapshot], None]]) -> None:
        self._on_snapshot = cb

    def set_baseline(self, baseline: BaselineStats) -> None:
        self.symmetry.set_baseline(baseline)

    def start_calibration(self) -> None:
        self.calibrator.start_calibration()

    def start(self) -> None:
        if self._running:
            return
        self._reset_session_state()
        self._running = True
        self._worker_thread = threading.Thread(
            target=self._worker_loop, name="equine-dsp-worker", daemon=True
        )
        self._worker_thread.start()

    def stop(self) -> SessionSummary:
        """Flushes queued samples, stops the DSP thread, and returns the SessionSummary."""
        if self._running:
            self._running = False
            self._queue.put(None)
            if self._worker_thread and self._worker_thread.is_alive():
                self._worker_thread.join(timeout=5.0)
            self._worker_thread = None

        # Flush any open straight-trot segment at end of session
        self._flush_straight_segment(self.latest_snapshot.signal_state)
        return self.build_session_summary()

    def enqueue(self, sample: SensorData, block: bool = False) -> None:
        """Ingestion entry point for lossless TelemetrySource callbacks (non-blocking by default)."""
        if not self._running or not sample.is_imu_frame:
            return
        if block:
            self._queue.put(sample)
            return
        try:
            self._queue.put_nowait(sample)
        except queue.Full:
            self.overflow_drops += 1
            if self.overflow_drops % 50 == 1:
                logger.warning(f"File DSP pleine : {self.overflow_drops} trame(s) ignorée(s).")

    def process_sample(self, sample: SensorData) -> LocomotionSnapshot:
        """Processes one IMU SensorData synchronously (used by worker loop and offline tests)."""
        if not sample.is_imu_frame:
            return self.latest_snapshot

        self._total_frames += 1
        q_state = self.quality.update(sample)
        if q_state == SignalState.DEGRADED:
            self._degraded_frames += 1

        if self.calibrator.is_calibrating:
            self.calibrator.feed_calibration_sample(sample)

        anat = self.calibrator.transform(sample)
        fs = self.quality.sample_rate_hz if self.quality.sample_rate_hz >= 10.0 else 50.0
        track = self.segmenter.update(anat.gz, fs)
        if track in (TrackContext.LEFT_TURN, TrackContext.RIGHT_TURN):
            self._last_turn_context = track

        self._window_samples.append(anat)
        ts = anat.timestamp

        # Keep sliding window bounded to gait_window_s + margin
        min_ts = ts - (self.config.gait_window_s + 0.5)
        while len(self._window_samples) > 2 and self._window_samples[0].timestamp < min_ts:
            self._window_samples.popleft()

        # Run windowed gait & canter lead every gait_step_s
        if self._last_gait_eval_ts is None or (ts - self._last_gait_eval_ts) >= self.config.gait_step_s:
            self._last_gait_eval_ts = ts
            az_arr = np.array([s.az for s in self._window_samples], dtype=np.float64)
            ay_arr = np.array([s.ay for s in self._window_samples], dtype=np.float64)
            gy_arr = np.array([s.gy for s in self._window_samples], dtype=np.float64)
            gait = self.gait_classifier.classify_window(az_arr, gy_arr, fs)
            self.canter_detector.update(
                ts, gait, track, az_arr, ay_arr, fs, self.gait_classifier.last_stride_hz
            )
        else:
            gait = self.gait_classifier.current_gait

        signal_state = (
            SignalState.DEGRADED
            if q_state == SignalState.DEGRADED
            else (SignalState.GIRTH_SLIP if self.calibrator.slip_detected else SignalState.OK)
        )

        # Accumulate STRAIGHT segments for girth-slip check & trot symmetry
        if track == TrackContext.STRAIGHT:
            self._straight_raw_accels.append(
                np.array([sample.ax, sample.ay, sample.az], dtype=np.float64)
            )
            if gait == Gait.TROT:
                self._straight_trot_az.append(anat.az)
                # Evaluate periodically on long straight segments (~4s)
                if len(self._straight_trot_az) >= int(4.0 * fs):
                    self._flush_straight_segment(signal_state)
            elif self._straight_trot_az:
                self._flush_straight_segment(signal_state)
        else:
            if self._straight_raw_accels or self._straight_trot_az:
                self._flush_straight_segment(signal_state)

        signal_state = (
            SignalState.DEGRADED
            if q_state == SignalState.DEGRADED
            else (SignalState.GIRTH_SLIP if self.calibrator.slip_detected else SignalState.OK)
        )

        snapshot = LocomotionSnapshot(
            timestamp=ts,
            gait=gait,
            track_context=track,
            canter_lead=self.canter_detector.lead,
            canter_lead_confidence=self.canter_detector.confidence,
            is_counter_canter=self.canter_detector.is_counter_canter,
            symmetry_index=self.symmetry.current_si,
            z_score=self.symmetry.current_z,
            baseline_state=self.symmetry.baseline_state,
            baseline_sessions_count=self.symmetry.baseline.session_count,
            baseline_required_sessions=self.config.baseline_min_sessions,
            signal_state=signal_state,
            diagonal_bias_unisolated=self.symmetry.diagonal_bias_unisolated,
            is_calibrated=self.calibrator.is_calibrated,
            sample_rate_hz=self.quality.sample_rate_hz,
            packet_loss_pct=self.quality.packet_loss_pct,
        )
        self.latest_snapshot = snapshot

        if self._on_snapshot:
            emit_interval = 1.0 / max(self.config.ui_emit_hz, 1.0)
            if self._last_ui_emit_ts is None or (ts - self._last_ui_emit_ts) >= emit_interval:
                self._last_ui_emit_ts = ts
                try:
                    self._on_snapshot(snapshot)
                except Exception as err:
                    logger.error(f"Erreur callback snapshot DSP: {err}")

        return snapshot

    def build_session_summary(self) -> SessionSummary:
        si_mean, si_std = self.symmetry.session_si_stats()
        degraded_pct = (
            (100.0 * self._degraded_frames / self._total_frames) if self._total_frames > 0 else 0.0
        )
        valid_for_baseline = (
            self.symmetry.total_strides >= self.config.baseline_min_strides
            and not self.calibrator.slip_detected
            and self.symmetry.diagonal_balanced
            and degraded_pct < self.config.max_degraded_pct_for_baseline
            and not self.symmetry.alert_triggered
            and si_mean is not None
        )
        return SessionSummary(
            stride_count=self.symmetry.total_strides,
            si_mean=si_mean,
            si_std=si_std,
            slip_detected=self.calibrator.slip_detected,
            diagonal_balanced=self.symmetry.diagonal_balanced,
            alert_triggered=self.symmetry.alert_triggered,
            degraded_pct=degraded_pct,
            valid_for_baseline=valid_for_baseline,
        )

    def _flush_straight_segment(self, signal_state: SignalState) -> None:
        fs = self.quality.sample_rate_hz if self.quality.sample_rate_hz >= 10.0 else 50.0
        if len(self._straight_raw_accels) >= int(1.5 * fs):
            self.calibrator.update_straight_gravity(np.vstack(self._straight_raw_accels))
        if self._straight_trot_az:
            az_seg = np.array(self._straight_trot_az, dtype=np.float64)
            eff_state = SignalState.GIRTH_SLIP if self.calibrator.slip_detected else signal_state
            self.symmetry.evaluate_straight_trot_segment(
                az_seg,
                fs,
                self.gait_classifier.last_stride_hz,
                self._last_turn_context,
                eff_state,
            )
        self._straight_raw_accels.clear()
        self._straight_trot_az.clear()

    def _worker_loop(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                self._queue.task_done()
                break
            try:
                self.process_sample(item)
            except Exception as err:
                logger.error(f"Erreur traitement trame DSP: {err}")
            finally:
                self._queue.task_done()

    def _reset_session_state(self) -> None:
        self.quality.reset()
        self.segmenter.reset()
        self.gait_classifier.reset()
        self.canter_detector.reset()
        self.symmetry.reset()
        self._window_samples.clear()
        self._straight_raw_accels.clear()
        self._straight_trot_az.clear()
        self._last_turn_context = TrackContext.STRAIGHT
        self._last_gait_eval_ts = None
        self._last_ui_emit_ts = None
        self._total_frames = 0
        self._degraded_frames = 0
        self.overflow_drops = 0
        self._queue = queue.Queue(maxsize=self.config.queue_maxsize)
