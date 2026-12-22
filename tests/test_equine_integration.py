"""
Phase 3 E2E integration test:
Replays 5 symmetric sessions + 1 asymmetric session from DataRecorder CSV files
through CSVReplaySource -> EquineLocomotionEngine -> HorseStore, verifying:
  - 0 dropped frames
  - LEARNING (1/5..4/5) -> established baseline at 5 valid sessions
  - ALERT triggered on the 6th asymmetric session
  - Non-contamination of the horse's baseline by the flagged 6th session.
"""

import math
import os
import tempfile
import unittest

import numpy as np

from src.csv_replay_source import CSVReplaySource
from src.equine.engine import EquineLocomotionEngine
from src.equine.models import BaselineState, DSPConfig
from src.protocol import SensorData
from src.recorder import DataRecorder
from src.storage.horse_store import HorseStore


def _write_synthetic_session_csv(path: str, asym: float, fs: float = 50.0) -> int:
    """Writes a full synthetic session (3.2s standstill + 4 alternating straight trots) via DataRecorder."""
    rec = DataRecorder(max_queue_size=8192)
    assert rec.start_recording(path)
    t = 1000.0
    dt = 1.0 / fs

    def emit(az_lin: float, gz: float):
        nonlocal t
        rec.add_sample(SensorData(timestamp=t, ax=0.0, ay=0.0, az=1.0 + az_lin, gz=gz, is_imu_frame=True))
        t += dt

    # 3.2s standstill for calibration
    for _ in range(int(3.2 * fs)):
        emit(0.0, 0.0)

    # 4 alternating turns + 6.5s straight trot segments (left, right, left, right)
    stride_hz = 1.5
    seg_t = np.arange(0.0, 6.5, dt)
    seg_az = 0.6 * np.sin(2.0 * math.pi * (2.0 * stride_hz) * seg_t) + asym * np.sin(
        2.0 * math.pi * stride_hz * seg_t + math.pi / 4.0
    )

    for turn_gz in (15.0, -15.0, 15.0, -15.0):
        for _ in range(int(2.0 * fs)):
            emit(0.0, turn_gz)
        for val in seg_az:
            emit(float(val), 0.0)

    return rec.stop_recording()


class TestEquineFivePlusOneIntegration(unittest.TestCase):
    def test_five_valid_sessions_then_sixth_asymmetric_alert_without_contamination(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = HorseStore(db_path=os.path.join(tmpdir, "equine.db"))
            horse = store.create_horse("Eclipse")

            # Sessions 1..5: symmetric flatwork sessions
            for idx in range(5):
                csv_path = os.path.join(tmpdir, f"session_{idx + 1}.csv")
                written = _write_synthetic_session_csv(csv_path, asym=0.0)

                baseline = store.get_horse_baseline(horse.id)
                self.assertEqual(baseline.session_count, idx)

                engine = EquineLocomotionEngine(config=DSPConfig(), baseline=baseline)
                engine.start_calibration()

                replay = CSVReplaySource(csv_path=csv_path, realtime=False)
                replay.register_lossless_callback(engine.process_sample)
                replayed = replay.replay_sync()
                self.assertEqual(replayed, written)

                summary = engine.stop()
                self.assertEqual(engine.overflow_drops, 0)
                self.assertTrue(engine.calibrator.is_calibrated)
                self.assertEqual(engine.latest_snapshot.baseline_state, BaselineState.LEARNING)
                self.assertTrue(summary.valid_for_baseline)
                self.assertFalse(summary.alert_triggered)

                store.save_session(
                    horse.id,
                    started_at=1000.0 + idx * 1000.0,
                    ended_at=1100.0 + idx * 1000.0,
                    source_type="csv_replay",
                    csv_path=csv_path,
                    summary=summary,
                )

            # Verify 5-session baseline is now established
            baseline_5 = store.get_horse_baseline(horse.id)
            self.assertEqual(baseline_5.session_count, 5)
            self.assertAlmostEqual(baseline_5.si_mean, 0.0, delta=0.02)

            # Session 6: pronounced asymmetry on both reins -> must trigger ALERT
            csv_6 = os.path.join(tmpdir, "session_6_asym.csv")
            written_6 = _write_synthetic_session_csv(csv_6, asym=0.25)

            engine_6 = EquineLocomotionEngine(config=DSPConfig(), baseline=baseline_5)
            engine_6.start_calibration()
            replay_6 = CSVReplaySource(csv_path=csv_6, realtime=False)
            replay_6.register_lossless_callback(engine_6.process_sample)
            replayed_6 = replay_6.replay_sync()
            self.assertEqual(replayed_6, written_6)

            summary_6 = engine_6.stop()
            self.assertTrue(summary_6.alert_triggered)
            self.assertEqual(engine_6.latest_snapshot.baseline_state, BaselineState.ALERT)
            # Flagged session must NOT be marked valid_for_baseline
            self.assertFalse(summary_6.valid_for_baseline)

            store.save_session(
                horse.id,
                started_at=7000.0,
                ended_at=7100.0,
                source_type="csv_replay",
                csv_path=csv_6,
                summary=summary_6,
            )

            # Rolling baseline remains uncontaminated (still 5 valid sessions, mean ~ 0.0)
            baseline_after = store.get_horse_baseline(horse.id)
            self.assertEqual(baseline_after.session_count, 5)
            self.assertAlmostEqual(baseline_after.si_mean, 0.0, delta=0.02)


if __name__ == "__main__":
    unittest.main()
