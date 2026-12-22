"""
Pure-NumPy Equine Locomotion DSP Pipeline Components:
  1. Biquad Butterworth filters (2nd-order bilinear transform adapted to measured fs)
  2. SignalQualityMonitor (effective Hz & packet loss via seq_num or delta-t)
  3. MountingCalibrator (3s static calibration, +X forward convention, girth-slip + slow adaptation)
  4. TrackSegmenter (0.8 Hz low-pass yaw rate with hysteresis)
  5. GaitClassifier (2.5s sliding window RMS + normalized autocorrelation)
  6. CanterLeadDetector (vertical/mediolateral cross-correlation + counter-canter flag)
  7. SymmetryAnalyzer (straight-line trot SI, posting-trot diagonal balancing, rolling z-score)
"""

from collections import Counter, deque
import math
from typing import Deque, List, Optional, Tuple

import numpy as np

from ..protocol import SensorData
from .models import (
    AnatomicalSample,
    BaselineState,
    BaselineStats,
    CanterLead,
    DSPConfig,
    Gait,
    SignalState,
    TrackContext,
)


# ---------------------------------------------------------------------------
# Pure-NumPy 2nd-order Butterworth Biquad Filters
# ---------------------------------------------------------------------------

def biquad_lowpass_coeffs(fc: float, fs: float) -> Tuple[np.ndarray, np.ndarray]:
    """Computes 2nd-order Butterworth low-pass biquad coefficients (b, a)."""
    fc_safe = max(0.01, min(fc, 0.45 * fs))
    w0 = 2.0 * math.pi * fc_safe / fs
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / math.sqrt(2.0)

    b0 = (1.0 - cos_w0) / 2.0
    b1 = 1.0 - cos_w0
    b2 = (1.0 - cos_w0) / 2.0
    a0 = 1.0 + alpha
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha

    b = np.array([b0 / a0, b1 / a0, b2 / a0], dtype=np.float64)
    a = np.array([1.0, a1 / a0, a2 / a0], dtype=np.float64)
    return b, a


def biquad_highpass_coeffs(fc: float, fs: float) -> Tuple[np.ndarray, np.ndarray]:
    """Computes 2nd-order Butterworth high-pass biquad coefficients (b, a)."""
    fc_safe = max(0.01, min(fc, 0.45 * fs))
    w0 = 2.0 * math.pi * fc_safe / fs
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / math.sqrt(2.0)

    b0 = (1.0 + cos_w0) / 2.0
    b1 = -(1.0 + cos_w0)
    b2 = (1.0 + cos_w0) / 2.0
    a0 = 1.0 + alpha
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha

    b = np.array([b0 / a0, b1 / a0, b2 / a0], dtype=np.float64)
    a = np.array([1.0, a1 / a0, a2 / a0], dtype=np.float64)
    return b, a


def apply_biquad(signal: np.ndarray, b: np.ndarray, a: np.ndarray) -> np.ndarray:
    """Applies a 2nd-order IIR biquad filter to a 1D NumPy array (Direct Form II transposed)."""
    n = len(signal)
    if n == 0:
        return signal.copy()
    out = np.empty(n, dtype=np.float64)
    z1 = 0.0
    z2 = 0.0
    b0, b1, b2 = float(b[0]), float(b[1]), float(b[2])
    a1, a2 = float(a[1]), float(a[2])
    for i in range(n):
        x = float(signal[i])
        y = b0 * x + z1
        z1 = b1 * x - a1 * y + z2
        z2 = b2 * x - a2 * y
        out[i] = y
    return out


def bandpass_filter(signal: np.ndarray, low_hz: float, high_hz: float, fs: float) -> np.ndarray:
    """Cascades 2nd-order Butterworth high-pass and low-pass filters."""
    if len(signal) < 4 or fs <= 2.0 * low_hz:
        return signal - np.mean(signal) if len(signal) > 0 else signal.copy()
    b_hp, a_hp = biquad_highpass_coeffs(low_hz, fs)
    b_lp, a_lp = biquad_lowpass_coeffs(high_hz, fs)
    centered = signal - float(np.mean(signal))
    return apply_biquad(apply_biquad(centered, b_hp, a_hp), b_lp, a_lp)


# ---------------------------------------------------------------------------
# 1. SignalQualityMonitor
# ---------------------------------------------------------------------------

class SignalQualityMonitor:
    """Monitors effective sampling rate (Hz) and packet loss (%) over a sliding window."""

    def __init__(self, config: DSPConfig = DSPConfig()):
        self.config = config
        self._window: Deque[Tuple[float, Optional[int], Optional[int]]] = deque()
        self._first_ts: Optional[float] = None
        self.sample_rate_hz: float = 0.0
        self.packet_loss_pct: float = 0.0
        self.state: SignalState = SignalState.OK

    def reset(self) -> None:
        self._window.clear()
        self._first_ts = None
        self.sample_rate_hz = 0.0
        self.packet_loss_pct = 0.0
        self.state = SignalState.OK

    def update(self, sample: SensorData) -> SignalState:
        ts = sample.source_ts if sample.source_ts is not None else sample.timestamp
        if self._first_ts is None:
            self._first_ts = ts

        self._window.append((ts, sample.seq_num, sample.boot_id))
        cutoff = ts - self.config.quality_window_s
        while len(self._window) > 2 and self._window[0][0] < cutoff:
            self._window.popleft()

        n = len(self._window)
        if n < 2:
            return SignalState.OK

        span = self._window[-1][0] - self._window[0][0]
        if span <= 0.0:
            return SignalState.OK

        self.sample_rate_hz = (n - 1) / span

        # Warm-up grace period before flagging DEGRADED
        if (ts - self._first_ts) < self.config.quality_warmup_s:
            self.packet_loss_pct = 0.0
            self.state = SignalState.OK
            return self.state

        has_seq = any(item[1] is not None for item in self._window)
        lost = 0
        if has_seq:
            prev_seq: Optional[int] = None
            prev_boot: Optional[int] = None
            for _, seq, boot in self._window:
                if seq is None:
                    continue
                if prev_seq is not None and boot == prev_boot:
                    delta = (seq - prev_seq) & 0xFFFFFFFF
                    if 1 < delta < 1000:
                        lost += delta - 1
                prev_seq = seq
                prev_boot = boot
        else:
            dts = [
                self._window[i][0] - self._window[i - 1][0]
                for i in range(1, n)
                if self._window[i][0] > self._window[i - 1][0]
            ]
            if dts:
                dt_nom = float(np.median(dts))
                if dt_nom > 0.0:
                    for dt in dts:
                        if dt > 2.5 * dt_nom:
                            lost += max(1, int(round(dt / dt_nom)) - 1)

        total_expected = n + lost
        self.packet_loss_pct = (100.0 * lost / total_expected) if total_expected > 0 else 0.0

        if (
            self.sample_rate_hz < self.config.min_sample_rate_hz
            or self.packet_loss_pct > self.config.max_packet_loss_pct
        ):
            self.state = SignalState.DEGRADED
        else:
            self.state = SignalState.OK
        return self.state


# ---------------------------------------------------------------------------
# 2. MountingCalibrator
# ---------------------------------------------------------------------------

def _build_rotation_from_gravity(g_vec: np.ndarray) -> np.ndarray:
    """Builds 3x3 rotation matrix aligning gravity vector to +Z and sensor +X forward."""
    norm = float(np.linalg.norm(g_vec))
    if norm < 1e-6:
        return np.eye(3, dtype=np.float64)
    z_axis = g_vec / norm

    x_ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    x_proj = x_ref - float(np.dot(x_ref, z_axis)) * z_axis
    if float(np.linalg.norm(x_proj)) < 1e-3:
        x_ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        x_proj = x_ref - float(np.dot(x_ref, z_axis)) * z_axis
    x_axis = x_proj / float(np.linalg.norm(x_proj))
    y_axis = np.cross(z_axis, x_axis)
    y_axis = y_axis / float(np.linalg.norm(y_axis))
    return np.vstack([x_axis, y_axis, z_axis])


class MountingCalibrator:
    """
    Calibrates sensor-to-horse rotation at standstill (+X forward mounting convention)
    and monitors girth slip on STRAIGHT segments with bounded slow adaptation.
    """

    def __init__(self, config: DSPConfig = DSPConfig()):
        self.config = config
        self.r0: np.ndarray = np.eye(3, dtype=np.float64)
        self.r_work: np.ndarray = np.eye(3, dtype=np.float64)
        self.is_calibrated: bool = False
        self.slip_detected: bool = False
        self.last_tilt_drift_deg: float = 0.0

        self._calibrating: bool = False
        self._calib_samples: List[np.ndarray] = []
        self._calib_start_ts: Optional[float] = None
        self._slip_consecutive: int = 0

    def start_calibration(self) -> None:
        self._calibrating = True
        self._calib_samples.clear()
        self._calib_start_ts = None
        self.slip_detected = False
        self._slip_consecutive = 0

    @property
    def is_calibrating(self) -> bool:
        return self._calibrating

    def feed_calibration_sample(self, sample: SensorData) -> Optional[bool]:
        """Collects standstill samples; returns True on success, False on motion rejection, None while collecting."""
        if not self._calibrating:
            return None
        ts = sample.source_ts if sample.source_ts is not None else sample.timestamp
        if self._calib_start_ts is None:
            self._calib_start_ts = ts
        self._calib_samples.append(np.array([sample.ax, sample.ay, sample.az], dtype=np.float64))
        if (ts - self._calib_start_ts) >= self.config.calibration_duration_s and len(self._calib_samples) >= 10:
            return self.finish_calibration()
        return None

    def finish_calibration(self) -> bool:
        """Computes R0 from collected standstill samples, rejecting windows with excessive motion."""
        self._calibrating = False
        if len(self._calib_samples) < 5:
            return False
        arr = np.vstack(self._calib_samples)
        norms = np.linalg.norm(arr, axis=1)
        if float(np.std(norms)) > self.config.calibration_max_std_g:
            return False

        mean_g = np.mean(arr, axis=0)
        self.r0 = _build_rotation_from_gravity(mean_g)
        self.r_work = self.r0.copy()
        self.is_calibrated = True
        self.slip_detected = False
        self._slip_consecutive = 0
        self.last_tilt_drift_deg = 0.0
        return True

    def transform(self, sample: SensorData) -> AnatomicalSample:
        """Rotates raw sensor accel & gyro into horse anatomical frame and subtracts 1g gravity."""
        acc = self.r_work @ np.array([sample.ax, sample.ay, sample.az], dtype=np.float64)
        gyr = self.r_work @ np.array([sample.gx, sample.gy, sample.gz], dtype=np.float64)
        ts = sample.source_ts if sample.source_ts is not None else sample.timestamp
        return AnatomicalSample(
            timestamp=ts,
            ax=float(acc[0]),
            ay=float(acc[1]),
            az=float(acc[2] - 1.0),
            gx=float(gyr[0]),
            gy=float(gyr[1]),
            gz=float(gyr[2]),
        )

    def update_straight_gravity(self, raw_accels: np.ndarray) -> bool:
        """Checks gravity tilt drift on a STRAIGHT segment; slowly adapts R_work if girth slips."""
        if not self.is_calibrated or len(raw_accels) < 10:
            return self.slip_detected

        mean_g = np.mean(raw_accels, axis=0)
        g_in_r0 = self.r0 @ mean_g
        norm = float(np.linalg.norm(g_in_r0))
        if norm < 0.5:
            return self.slip_detected

        cos_theta = max(-1.0, min(1.0, float(g_in_r0[2]) / norm))
        drift_deg = math.degrees(math.acos(cos_theta))
        self.last_tilt_drift_deg = drift_deg

        if drift_deg > self.config.girth_slip_threshold_deg:
            self._slip_consecutive += 1
            if self._slip_consecutive >= self.config.girth_slip_consecutive_segments:
                self.slip_detected = True
                # Bounded slow adaptation of working rotation matrix R_work
                if drift_deg <= self.config.girth_adapt_max_deg:
                    r_target = _build_rotation_from_gravity(mean_g)
                    alpha = self.config.girth_adapt_alpha
                    r_blend = (1.0 - alpha) * self.r_work + alpha * r_target
                    # Re-orthonormalize via SVD
                    u, _, vt = np.linalg.svd(r_blend)
                    self.r_work = u @ vt
        else:
            self._slip_consecutive = 0

        return self.slip_detected


# ---------------------------------------------------------------------------
# 3. TrackSegmenter
# ---------------------------------------------------------------------------

class TrackSegmenter:
    """Classifies STRAIGHT, LEFT_TURN, and RIGHT_TURN from low-pass filtered yaw rate."""

    def __init__(self, config: DSPConfig = DSPConfig()):
        self.config = config
        self.context: TrackContext = TrackContext.STRAIGHT
        self._fs: float = 50.0
        self._b, self._a = biquad_lowpass_coeffs(config.turn_lowpass_hz, self._fs)
        self._z1: float = 0.0
        self._z2: float = 0.0

    def reset(self) -> None:
        self.context = TrackContext.STRAIGHT
        self._z1 = 0.0
        self._z2 = 0.0

    def update(self, gz_dps: float, fs: float) -> TrackContext:
        if fs > 5.0 and abs(fs - self._fs) > 2.0:
            self._fs = fs
            self._b, self._a = biquad_lowpass_coeffs(self.config.turn_lowpass_hz, self._fs)

        # Single-sample Direct Form II transposed step
        y = float(self._b[0]) * gz_dps + self._z1
        self._z1 = float(self._b[1]) * gz_dps - float(self._a[1]) * y + self._z2
        self._z2 = float(self._b[2]) * gz_dps - float(self._a[2]) * y

        enter = self.config.turn_enter_dps
        exit_thr = self.config.turn_exit_dps

        if self.context == TrackContext.STRAIGHT:
            if y > enter:
                self.context = TrackContext.LEFT_TURN
            elif y < -enter:
                self.context = TrackContext.RIGHT_TURN
        elif self.context == TrackContext.LEFT_TURN:
            if y < -enter:
                self.context = TrackContext.RIGHT_TURN
            elif y < exit_thr:
                self.context = TrackContext.STRAIGHT
        elif self.context == TrackContext.RIGHT_TURN:
            if y > enter:
                self.context = TrackContext.LEFT_TURN
            elif y > -exit_thr:
                self.context = TrackContext.STRAIGHT

        return self.context


# ---------------------------------------------------------------------------
# 4. GaitClassifier
# ---------------------------------------------------------------------------

class GaitClassifier:
    """Classifies HALT, WALK, TROT, CANTER on a 2.5 s sliding window using RMS & autocorrelation."""

    def __init__(self, config: DSPConfig = DSPConfig()):
        self.config = config
        self._votes: Deque[Gait] = deque(maxlen=3)
        self.current_gait: Gait = Gait.UNKNOWN
        self.last_stride_hz: float = 0.0

    def reset(self) -> None:
        self._votes.clear()
        self.current_gait = Gait.UNKNOWN
        self.last_stride_hz = 0.0

    def classify_window(self, az: np.ndarray, gy: np.ndarray, fs: float) -> Gait:
        if len(az) < max(16, int(1.5 * fs)) or fs < 10.0:
            return self.current_gait

        az_bp = bandpass_filter(az, self.config.gait_bp_low_hz, self.config.gait_bp_high_hz, fs)
        rms_az = float(np.sqrt(np.mean(az_bp ** 2)))
        rms_gy = float(np.sqrt(np.mean((gy - float(np.mean(gy))) ** 2)))

        if rms_az < self.config.halt_rms_g:
            raw_gait = Gait.HALT
            self.last_stride_hz = 0.0
        else:
            # Normalized unbiased autocorrelation
            sig = az_bp - float(np.mean(az_bp))
            n = len(sig)
            acf_full = np.correlate(sig, sig, mode="full")[n - 1 :]
            if acf_full[0] <= 1e-9:
                raw_gait = Gait.HALT
            else:
                acf = acf_full / acf_full[0]
                lag_min = max(2, int(round(fs / 2.5)))  # max 2.5 Hz stride
                lag_max = min(n - 2, int(round(fs / 0.65)))  # min 0.65 Hz stride
                if lag_max <= lag_min:
                    raw_gait = Gait.UNKNOWN
                else:
                    search_slice = acf[lag_min : lag_max + 1]
                    best_lag = lag_min + int(np.argmax(search_slice))
                    f0 = fs / best_lag
                    self.last_stride_hz = f0
                    r_t = float(acf[best_lag])
                    half_lag = max(1, best_lag // 2)
                    r_half = float(acf[half_lag])
                    ratio = r_half / max(r_t, 1e-6)

                    if 0.7 <= f0 < 1.2 and rms_az < self.config.walk_max_rms_g:
                        raw_gait = Gait.WALK
                    elif 1.2 <= f0 <= 1.9 and ratio >= self.config.trot_autocorr_ratio_min:
                        raw_gait = Gait.TROT
                    elif 1.6 <= f0 <= 2.4 and (
                        ratio < self.config.canter_autocorr_ratio_max
                        or rms_gy > self.config.canter_pitch_rms_dps
                    ):
                        raw_gait = Gait.CANTER
                    else:
                        raw_gait = Gait.UNKNOWN

        self._votes.append(raw_gait)
        most_common = Counter(self._votes).most_common(1)[0][0]
        self.current_gait = most_common
        return self.current_gait


# ---------------------------------------------------------------------------
# 5. CanterLeadDetector
# ---------------------------------------------------------------------------

class CanterLeadDetector:
    """Detects LEFT vs RIGHT canter lead via vertical/mediolateral cross-correlation."""

    def __init__(self, config: DSPConfig = DSPConfig()):
        self.config = config
        self._canter_start_ts: Optional[float] = None
        self.lead: CanterLead = CanterLead.UNKNOWN
        self.confidence: float = 0.0
        self.is_counter_canter: bool = False

    def reset(self) -> None:
        self._canter_start_ts = None
        self.lead = CanterLead.UNKNOWN
        self.confidence = 0.0
        self.is_counter_canter = False

    def update(
        self,
        timestamp: float,
        gait: Gait,
        track: TrackContext,
        az: np.ndarray,
        ay: np.ndarray,
        fs: float,
        stride_hz: float,
    ) -> Tuple[CanterLead, float, bool]:
        if gait != Gait.CANTER:
            self.reset()
            return self.lead, self.confidence, self.is_counter_canter

        if self._canter_start_ts is None:
            self._canter_start_ts = timestamp

        if (timestamp - self._canter_start_ts) < self.config.canter_lead_min_duration_s:
            return self.lead, self.confidence, self.is_counter_canter

        if len(az) < 20 or len(ay) != len(az) or fs < 10.0:
            return self.lead, self.confidence, self.is_counter_canter

        az_f = bandpass_filter(az, 0.8, 6.0, fs)
        ay_f = bandpass_filter(ay, 0.8, 6.0, fs)
        denom = float(np.linalg.norm(az_f) * np.linalg.norm(ay_f))
        if denom < 1e-9:
            return CanterLead.UNKNOWN, 0.0, False

        t_samples = int(round(fs / max(stride_hz, 1.6)))
        max_lag = max(2, t_samples // 4)
        best_lag = 0
        best_corr = 0.0
        for lag in range(-max_lag, max_lag + 1):
            if lag == 0:
                continue
            if lag > 0:
                # Positive lag: ay shifted later relative to az (az leads ay)
                c = float(np.dot(az_f[:-lag], ay_f[lag:])) / denom
            else:
                k = -lag
                c = float(np.dot(az_f[k:], ay_f[:-k])) / denom
            if c > best_corr:
                best_corr = c
                best_lag = lag

        self.confidence = max(0.0, min(1.0, best_corr))
        if best_lag > 0 and self.confidence > 0.2:
            self.lead = CanterLead.LEFT
        elif best_lag < 0 and self.confidence > 0.2:
            self.lead = CanterLead.RIGHT
        else:
            self.lead = CanterLead.UNKNOWN

        self.is_counter_canter = (
            self.confidence >= self.config.counter_canter_min_confidence
            and (
                (track == TrackContext.LEFT_TURN and self.lead == CanterLead.RIGHT)
                or (track == TrackContext.RIGHT_TURN and self.lead == CanterLead.LEFT)
            )
        )
        return self.lead, self.confidence, self.is_counter_canter


# ---------------------------------------------------------------------------
# 6. SymmetryAnalyzer
# ---------------------------------------------------------------------------

def _find_peaks_simple(signal: np.ndarray, min_distance: int, min_height: float) -> List[int]:
    """Finds local maxima separated by at least min_distance samples above min_height."""
    n = len(signal)
    candidates = [
        i
        for i in range(1, n - 1)
        if signal[i] > signal[i - 1] and signal[i] >= signal[i + 1] and signal[i] >= min_height
    ]
    # Greedy selection by descending peak amplitude
    candidates.sort(key=lambda idx: float(signal[idx]), reverse=True)
    selected: List[int] = []
    for idx in candidates:
        if all(abs(idx - kept) >= min_distance for kept in selected):
            selected.append(idx)
    selected.sort()
    return selected


class SymmetryAnalyzer:
    """
    Computes straight-line trot trunk symmetry index (SI), attenuates posting-trot
    diagonal bias across both reins/diagonals, and evaluates rolling baseline drift.
    """

    def __init__(self, config: DSPConfig = DSPConfig(), baseline: BaselineStats = BaselineStats()):
        self.config = config
        self.baseline = baseline

        self._left_rein_sis: List[float] = []
        self._right_rein_sis: List[float] = []
        self._all_segment_sis: List[float] = []
        self.total_strides: int = 0
        self.consecutive_alert_segments: int = 0
        self.alert_triggered: bool = False

        self.current_si: Optional[float] = None
        self.current_z: Optional[float] = None
        self.diagonal_bias_unisolated: bool = False
        self.baseline_state: BaselineState = (
            BaselineState.LEARNING
            if baseline.session_count < config.baseline_min_sessions
            else BaselineState.NORMAL
        )

    def set_baseline(self, baseline: BaselineStats) -> None:
        self.baseline = baseline
        if baseline.session_count < self.config.baseline_min_sessions:
            self.baseline_state = BaselineState.LEARNING
        elif self.baseline_state == BaselineState.LEARNING:
            self.baseline_state = BaselineState.NORMAL

    def reset(self) -> None:
        self._left_rein_sis.clear()
        self._right_rein_sis.clear()
        self._all_segment_sis.clear()
        self.total_strides = 0
        self.consecutive_alert_segments = 0
        self.alert_triggered = False
        self.current_si = None
        self.current_z = None
        self.diagonal_bias_unisolated = False
        self.baseline_state = (
            BaselineState.LEARNING
            if self.baseline.session_count < self.config.baseline_min_sessions
            else BaselineState.NORMAL
        )

    @property
    def diagonal_balanced(self) -> bool:
        return len(self._left_rein_sis) > 0 and len(self._right_rein_sis) > 0

    def evaluate_straight_trot_segment(
        self,
        az: np.ndarray,
        fs: float,
        stride_hz: float,
        prev_turn: TrackContext,
        signal_state: SignalState,
    ) -> Optional[float]:
        """Evaluates a completed TROT + STRAIGHT segment and updates symmetry/baseline state."""
        if signal_state != SignalState.OK or len(az) < int(2.0 * fs) or fs < 10.0:
            return None

        az_bp = bandpass_filter(az, self.config.gait_bp_low_hz, self.config.gait_bp_high_hz, fs)
        t_est = fs / max(stride_hz, 1.3)
        min_dist = max(3, int(round(0.35 * t_est)))
        min_height = 0.25 * float(np.std(az_bp))
        peaks = _find_peaks_simple(az_bp, min_distance=min_dist, min_height=min_height)

        num_strides = len(peaks) // 2
        if num_strides < self.config.symmetry_min_strides:
            return None

        stride_sis: List[float] = []
        for s in range(num_strides):
            a1 = float(az_bp[peaks[2 * s]])
            a2 = float(az_bp[peaks[2 * s + 1]])
            si = (a1 - a2) / max(abs(a1), abs(a2), 1e-3)
            stride_sis.append(si)

        seg_si = float(np.mean(stride_sis))
        self.total_strides += num_strides
        self._all_segment_sis.append(seg_si)

        # Bucket by preceding rein/turn (or sign fallback if no turn yet)
        if prev_turn == TrackContext.LEFT_TURN:
            self._left_rein_sis.append(seg_si)
        elif prev_turn == TrackContext.RIGHT_TURN:
            self._right_rein_sis.append(seg_si)
        else:
            if seg_si >= 0.0:
                self._left_rein_sis.append(seg_si)
            else:
                self._right_rein_sis.append(seg_si)

        if self.diagonal_balanced:
            self.diagonal_bias_unisolated = False
            effective_si = 0.5 * (
                float(np.mean(self._left_rein_sis)) + float(np.mean(self._right_rein_sis))
            )
        else:
            self.diagonal_bias_unisolated = True
            effective_si = seg_si

        self.current_si = effective_si

        if self.baseline.session_count < self.config.baseline_min_sessions:
            self.baseline_state = BaselineState.LEARNING
            self.current_z = None
            return effective_si

        sigma_eff = max(self.baseline.si_std, self.config.baseline_sigma_floor)
        z = abs(effective_si - self.baseline.si_mean) / sigma_eff
        self.current_z = z

        if self.diagonal_bias_unisolated:
            self.consecutive_alert_segments = 0
            self.baseline_state = BaselineState.WARNING if z >= self.config.baseline_warning_z else BaselineState.NORMAL
            return effective_si

        if z > self.config.baseline_alert_z:
            self.consecutive_alert_segments += 1
            if self.consecutive_alert_segments >= self.config.baseline_alert_consecutive_segments:
                self.baseline_state = BaselineState.ALERT
                self.alert_triggered = True
            else:
                self.baseline_state = BaselineState.WARNING
        elif z >= self.config.baseline_warning_z:
            self.consecutive_alert_segments = 0
            self.baseline_state = BaselineState.WARNING
        else:
            self.consecutive_alert_segments = 0
            self.baseline_state = BaselineState.NORMAL

        return effective_si

    def session_si_stats(self) -> Tuple[Optional[float], Optional[float]]:
        if not self._all_segment_sis:
            return None, None
        if self.diagonal_balanced:
            mean_si = 0.5 * (
                float(np.mean(self._left_rein_sis)) + float(np.mean(self._right_rein_sis))
            )
        else:
            mean_si = float(np.mean(self._all_segment_sis))
        std_si = float(np.std(self._all_segment_sis, ddof=1)) if len(self._all_segment_sis) > 1 else 0.0
        return mean_si, std_si
