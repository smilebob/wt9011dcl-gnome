"""
Phase 2 synthetic unit tests for src/equine/ (SignalQualityMonitor, MountingCalibrator,
TrackSegmenter, GaitClassifier, CanterLeadDetector, SymmetryAnalyzer, EquineLocomotionEngine).
"""

import math
import unittest

import numpy as np

from src.equine.dsp import (
    CanterLeadDetector,
    GaitClassifier,
    MountingCalibrator,
    SignalQualityMonitor,
    SymmetryAnalyzer,
    TrackSegmenter,
)
from src.equine.engine import EquineLocomotionEngine
from src.equine.models import (
    BaselineState,
    BaselineStats,
    CanterLead,
    DSPConfig,
    Gait,
    SignalState,
    TrackContext,
)
from src.protocol import SensorData


def synth_trot_az(duration_s: float, fs: float, stride_hz: float = 1.5, asym: float = 0.0) -> np.ndarray:
    """
    Generates synthetic vertical linear acceleration (g) for trot:
    two vertical peaks per stride (2*stride_hz), with optional half-stride asymmetry.
    """
    t = np.arange(0.0, duration_s, 1.0 / fs)
    return 0.6 * np.sin(2.0 * math.pi * (2.0 * stride_hz) * t) + asym * np.sin(
        2.0 * math.pi * stride_hz * t + math.pi / 4.0
    )


class TestSignalQualityMonitor(unittest.TestCase):
    def test_seq_num_loss_triggers_degraded(self):
        mon = SignalQualityMonitor(DSPConfig(min_sample_rate_hz=35.0, max_packet_loss_pct=3.0))
        state = SignalState.OK
        seq = 0
        for i in range(120):
            seq += 2 if (i % 10 == 5) else 1
            s = SensorData(timestamp=i * 0.02, source_ts=i * 0.02, seq_num=seq, boot_id=1)
            state = mon.update(s)
        self.assertEqual(state, SignalState.DEGRADED)
        self.assertGreater(mon.packet_loss_pct, 3.0)

    def test_delta_t_fallback_without_seq_num(self):
        mon = SignalQualityMonitor(DSPConfig(min_sample_rate_hz=35.0, max_packet_loss_pct=3.0))
        t = 0.0
        state = SignalState.OK
        for i in range(100):
            t += 0.12 if i in (30, 50, 70, 90) else 0.02
            s = SensorData(timestamp=t, seq_num=None)
            state = mon.update(s)
        self.assertEqual(state, SignalState.DEGRADED)
        self.assertGreater(mon.packet_loss_pct, 3.0)


class TestMountingCalibrator(unittest.TestCase):
    def test_static_calibration_tilted_mount_and_motion_rejection(self):
        cal = MountingCalibrator()
        cal.start_calibration()
        for i in range(20):
            az = 1.0 + (0.4 if i % 2 == 0 else -0.4)
            cal.feed_calibration_sample(SensorData(timestamp=i * 0.2, ax=0.0, ay=0.0, az=az))
        self.assertFalse(cal.is_calibrated)

        tilt = math.radians(15.0)
        cal.start_calibration()
        res = None
        for i in range(160):
            res = cal.feed_calibration_sample(
                SensorData(timestamp=i * 0.02, ax=0.0, ay=math.sin(tilt), az=math.cos(tilt))
            )
            if res is not None:
                break
        self.assertTrue(res)
        self.assertTrue(cal.is_calibrated)
        anat = cal.transform(SensorData(timestamp=5.0, ax=0.0, ay=math.sin(tilt), az=math.cos(tilt)))
        self.assertAlmostEqual(anat.ax, 0.0, places=3)
        self.assertAlmostEqual(anat.ay, 0.0, places=3)
        self.assertAlmostEqual(anat.az, 0.0, places=3)

    def test_girth_slip_detection_after_three_segments(self):
        cal = MountingCalibrator()
        cal.start_calibration()
        for i in range(160):
            if cal.feed_calibration_sample(SensorData(timestamp=i * 0.02, ax=0.0, ay=0.0, az=1.0)) is not None:
                break
        self.assertTrue(cal.is_calibrated)

        slip = math.radians(10.0)
        slipped_block = np.tile([0.0, math.sin(slip), math.cos(slip)], (100, 1))
        self.assertFalse(cal.update_straight_gravity(slipped_block))
        self.assertFalse(cal.update_straight_gravity(slipped_block))
        self.assertTrue(cal.update_straight_gravity(slipped_block))
        self.assertTrue(cal.slip_detected)


class TestTrackSegmenter(unittest.TestCase):
    def test_left_right_turns_and_hysteresis(self):
        seg = TrackSegmenter()
        fs = 50.0
        for _ in range(100):
            ctx = seg.update(15.0, fs)
        self.assertEqual(ctx, TrackContext.LEFT_TURN)

        for _ in range(100):
            ctx = seg.update(6.5, fs)
        self.assertEqual(ctx, TrackContext.LEFT_TURN)

        for _ in range(100):
            ctx = seg.update(1.0, fs)
        self.assertEqual(ctx, TrackContext.STRAIGHT)

        for _ in range(100):
            ctx = seg.update(-15.0, fs)
        self.assertEqual(ctx, TrackContext.RIGHT_TURN)


class TestGaitClassifier(unittest.TestCase):
    def test_halt_walk_trot_canter_classification(self):
        fs = 50.0
        t = np.arange(0.0, 2.5, 1.0 / fs)
        gy_zero = np.zeros_like(t)

        clf = GaitClassifier()
        az_halt = 0.01 * np.sin(2.0 * math.pi * 1.0 * t)
        for _ in range(3):
            g = clf.classify_window(az_halt, gy_zero, fs)
        self.assertEqual(g, Gait.HALT)

        clf = GaitClassifier()
        az_walk = 0.18 * np.sin(2.0 * math.pi * 0.9 * t)
        for _ in range(3):
            g = clf.classify_window(az_walk, gy_zero, fs)
        self.assertEqual(g, Gait.WALK)

        clf = GaitClassifier()
        az_trot = synth_trot_az(2.5, fs, stride_hz=1.5, asym=0.0)
        for _ in range(3):
            g = clf.classify_window(az_trot, gy_zero, fs)
        self.assertEqual(g, Gait.TROT)

        clf = GaitClassifier()
        az_canter = 0.7 * np.sin(2.0 * math.pi * 1.8 * t) + 0.25 * np.sin(2.0 * math.pi * 3.6 * t)
        gy_canter = 80.0 * np.sin(2.0 * math.pi * 1.8 * t)
        for _ in range(3):
            g = clf.classify_window(az_canter, gy_canter, fs)
        self.assertEqual(g, Gait.CANTER)


class TestCanterLeadDetector(unittest.TestCase):
    def test_left_right_lead_and_counter_canter(self):
        fs = 50.0
        f0 = 1.8
        t = np.arange(0.0, 2.5, 1.0 / fs)
        az = np.sin(2.0 * math.pi * f0 * t)
        ay_left = np.sin(2.0 * math.pi * f0 * (t - 0.10))
        ay_right = np.sin(2.0 * math.pi * f0 * (t + 0.10))

        det = CanterLeadDetector()
        det.update(0.0, Gait.CANTER, TrackContext.LEFT_TURN, az, ay_left, fs, f0)
        lead, conf, cc = det.update(1.6, Gait.CANTER, TrackContext.LEFT_TURN, az, ay_left, fs, f0)
        self.assertEqual(lead, CanterLead.LEFT)
        self.assertGreaterEqual(conf, 0.75)
        self.assertFalse(cc)

        lead, conf, cc = det.update(2.0, Gait.CANTER, TrackContext.LEFT_TURN, az, ay_right, fs, f0)
        self.assertEqual(lead, CanterLead.RIGHT)
        self.assertGreaterEqual(conf, 0.75)
        self.assertTrue(cc)


class TestSymmetryAnalyzer(unittest.TestCase):
    def test_posting_trot_single_vs_both_diagonals_and_alerts(self):
        fs = 50.0
        baseline = BaselineStats(session_count=5, si_mean=0.0, si_std=0.0)
        sym = SymmetryAnalyzer(DSPConfig(), baseline)

        short_az = synth_trot_az(1.5, fs, stride_hz=1.5, asym=0.25)
        self.assertIsNone(
            sym.evaluate_straight_trot_segment(short_az, fs, 1.5, TrackContext.LEFT_TURN, SignalState.OK)
        )

        az_pos = synth_trot_az(4.0, fs, stride_hz=1.5, asym=0.20)
        for _ in range(3):
            sym.evaluate_straight_trot_segment(az_pos, fs, 1.5, TrackContext.LEFT_TURN, SignalState.OK)
        self.assertTrue(sym.diagonal_bias_unisolated)
        self.assertNotEqual(sym.baseline_state, BaselineState.ALERT)

        az_neg = synth_trot_az(4.0, fs, stride_hz=1.5, asym=-0.20)
        sym.evaluate_straight_trot_segment(az_neg, fs, 1.5, TrackContext.RIGHT_TURN, SignalState.OK)
        self.assertFalse(sym.diagonal_bias_unisolated)
        self.assertEqual(sym.baseline_state, BaselineState.NORMAL)

        sym_lame = SymmetryAnalyzer(DSPConfig(), baseline)
        az_lame = synth_trot_az(4.0, fs, stride_hz=1.5, asym=0.22)
        sym_lame.evaluate_straight_trot_segment(az_lame, fs, 1.5, TrackContext.LEFT_TURN, SignalState.OK)
        sym_lame.evaluate_straight_trot_segment(az_lame, fs, 1.5, TrackContext.RIGHT_TURN, SignalState.OK)
        self.assertEqual(sym_lame.baseline_state, BaselineState.WARNING)
        sym_lame.evaluate_straight_trot_segment(az_lame, fs, 1.5, TrackContext.LEFT_TURN, SignalState.OK)
        self.assertEqual(sym_lame.baseline_state, BaselineState.WARNING)
        sym_lame.evaluate_straight_trot_segment(az_lame, fs, 1.5, TrackContext.RIGHT_TURN, SignalState.OK)
        self.assertEqual(sym_lame.baseline_state, BaselineState.ALERT)
        self.assertTrue(sym_lame.alert_triggered)


class TestEquineLocomotionEngine(unittest.TestCase):
    def test_threaded_engine_end_to_end_summary(self):
        snapshots = []
        engine = EquineLocomotionEngine(
            config=DSPConfig(),
            baseline=BaselineStats(session_count=2, si_mean=0.0, si_std=0.02),
            on_snapshot=snapshots.append,
        )
        engine.start()
        fs = 50.0
        t = 0.0

        engine.start_calibration()
        for _ in range(165):
            engine.enqueue(SensorData(timestamp=t, ax=0.0, ay=0.0, az=1.0, gz=0.0), block=True)
            t += 1.0 / fs

        for _ in range(100):
            engine.enqueue(SensorData(timestamp=t, ax=0.0, ay=0.0, az=1.0, gz=15.0), block=True)
            t += 1.0 / fs
        for az_val in synth_trot_az(6.5, fs, stride_hz=1.5, asym=0.0):
            engine.enqueue(SensorData(timestamp=t, ax=0.0, ay=0.0, az=1.0 + float(az_val), gz=0.0), block=True)
            t += 1.0 / fs
        for _ in range(100):
            engine.enqueue(SensorData(timestamp=t, ax=0.0, ay=0.0, az=1.0, gz=-15.0), block=True)
            t += 1.0 / fs
        for az_val in synth_trot_az(6.5, fs, stride_hz=1.5, asym=0.0):
            engine.enqueue(SensorData(timestamp=t, ax=0.0, ay=0.0, az=1.0 + float(az_val), gz=0.0), block=True)
            t += 1.0 / fs

        summary = engine.stop()
        self.assertGreater(len(snapshots), 0)
        self.assertTrue(engine.calibrator.is_calibrated)
        self.assertEqual(engine.latest_snapshot.baseline_state, BaselineState.LEARNING)
        self.assertGreaterEqual(summary.stride_count, 10)
        self.assertTrue(summary.diagonal_balanced)
        self.assertFalse(summary.slip_detected)
        self.assertFalse(summary.alert_triggered)


if __name__ == "__main__":
    unittest.main()
