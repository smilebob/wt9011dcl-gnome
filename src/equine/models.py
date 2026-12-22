"""
Domain models, enums, and configurable DSP thresholds for equine locomotion analysis.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class Gait(Enum):
    HALT = "ARRET"
    WALK = "PAS"
    TROT = "TROT"
    CANTER = "GALOP"
    UNKNOWN = "INCONNU"


class TrackContext(Enum):
    STRAIGHT = "DROITE"
    LEFT_TURN = "COURBE_GAUCHE"
    RIGHT_TURN = "COURBE_DROITE"


class CanterLead(Enum):
    LEFT = "PIED_GAUCHE"
    RIGHT = "PIED_DROIT"
    UNKNOWN = "INCONNU"


class SignalState(Enum):
    OK = "OK"
    DEGRADED = "SIGNAL_DEGRADED"
    GIRTH_SLIP = "GIRTH_SLIP"


class BaselineState(Enum):
    LEARNING = "LEARNING"
    NORMAL = "NORMAL"
    WARNING = "WARNING"
    ALERT = "ALERT"


@dataclass(frozen=True)
class AnatomicalSample:
    """IMU sample rotated into the horse anatomical frame (+X forward, +Y left, +Z up)."""

    timestamp: float
    ax: float  # Linear longitudinal acceleration (g)
    ay: float  # Linear mediolateral acceleration (g)
    az: float  # Linear vertical acceleration (g, 1g gravity removed)
    gx: float  # Roll rate (deg/s)
    gy: float  # Pitch rate (deg/s)
    gz: float  # Yaw rate (deg/s)


@dataclass(frozen=True)
class BaselineStats:
    """Rolling historical symmetry statistics for a horse."""

    session_count: int = 0
    si_mean: float = 0.0
    si_std: float = 0.0


@dataclass(frozen=True)
class DSPConfig:
    """Tunable parameters for all equine DSP stages (provisional defaults for field calibration)."""

    min_sample_rate_hz: float = 35.0
    max_packet_loss_pct: float = 3.0
    quality_window_s: float = 4.0
    quality_warmup_s: float = 1.0

    calibration_duration_s: float = 3.0
    calibration_max_std_g: float = 0.05
    girth_slip_threshold_deg: float = 7.0
    girth_slip_consecutive_segments: int = 3
    girth_adapt_max_deg: float = 15.0
    girth_adapt_alpha: float = 0.1

    turn_lowpass_hz: float = 0.8
    turn_enter_dps: float = 8.0
    turn_exit_dps: float = 5.0

    gait_window_s: float = 2.5
    gait_step_s: float = 0.25
    gait_bp_low_hz: float = 0.5
    gait_bp_high_hz: float = 12.0
    halt_rms_g: float = 0.08
    walk_max_rms_g: float = 0.35
    trot_autocorr_ratio_min: float = 0.65
    canter_autocorr_ratio_max: float = 0.55
    canter_pitch_rms_dps: float = 45.0

    canter_lead_min_duration_s: float = 1.5
    counter_canter_min_confidence: float = 0.75

    symmetry_min_strides: int = 4
    baseline_min_sessions: int = 5
    baseline_min_strides: int = 12
    baseline_sigma_floor: float = 0.03
    baseline_warning_z: float = 1.5
    baseline_alert_z: float = 2.0
    baseline_alert_consecutive_segments: int = 3
    max_degraded_pct_for_baseline: float = 5.0

    ui_emit_hz: float = 8.0
    queue_maxsize: int = 512


@dataclass(frozen=True)
class LocomotionSnapshot:
    """Immutable real-time locomotion state emitted to CoachView."""

    timestamp: float
    gait: Gait = Gait.UNKNOWN
    track_context: TrackContext = TrackContext.STRAIGHT
    canter_lead: CanterLead = CanterLead.UNKNOWN
    canter_lead_confidence: float = 0.0
    is_counter_canter: bool = False
    symmetry_index: Optional[float] = None
    z_score: Optional[float] = None
    baseline_state: BaselineState = BaselineState.LEARNING
    baseline_sessions_count: int = 0
    baseline_required_sessions: int = 5
    signal_state: SignalState = SignalState.OK
    diagonal_bias_unisolated: bool = False
    is_calibrated: bool = False
    sample_rate_hz: float = 0.0
    packet_loss_pct: float = 0.0


@dataclass(frozen=True)
class SessionSummary:
    """Aggregated end-of-session metrics persisted to HorseStore."""

    stride_count: int
    si_mean: Optional[float]
    si_std: Optional[float]
    slip_detected: bool
    diagonal_balanced: bool
    alert_triggered: bool
    degraded_pct: float
    valid_for_baseline: bool
