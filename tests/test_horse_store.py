"""
Phase 3 unit tests for src/storage/horse_store.py:
CRUD, cascade deletion, multi-horse isolation, valid_for_baseline filtering,
and rolling baseline window calculation.
"""

import os
import tempfile
import unittest

from src.equine.models import SessionSummary
from src.storage.horse_store import HorseStore


class TestHorseStore(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmpdir.name, "equine.db")
        self.store = HorseStore(db_path=self.db_path)

    def tearDown(self):
        self._tmpdir.cleanup()

    def test_horse_crud_and_cascade_delete(self):
        h1 = self.store.create_horse("Eclipse", "Selle Français")
        h2 = self.store.create_horse("Tempête", "Poney D")
        self.assertEqual([h.name for h in self.store.list_horses()], ["Eclipse", "Tempête"])

        self.store.update_horse(h1.id, "Eclipse II", "Dressage")
        updated = [h for h in self.store.list_horses() if h.id == h1.id][0]
        self.assertEqual(updated.name, "Eclipse II")
        self.assertEqual(updated.notes, "Dressage")

        summary = SessionSummary(
            stride_count=20,
            si_mean=0.01,
            si_std=0.005,
            slip_detected=False,
            diagonal_balanced=True,
            alert_triggered=False,
            degraded_pct=0.0,
            valid_for_baseline=True,
        )
        self.store.save_session(h1.id, 100.0, 200.0, "ble", "/tmp/a.csv", summary)
        self.assertEqual(len(self.store.list_sessions(h1.id)), 1)

        self.store.delete_horse(h1.id)
        self.assertEqual([h.id for h in self.store.list_horses()], [h2.id])
        self.assertEqual(len(self.store.list_sessions(h1.id)), 0)

    def test_baseline_isolation_filtering_and_rolling_window(self):
        h1 = self.store.create_horse("A")
        h2 = self.store.create_horse("B")

        for i in range(12):
            si = 0.50 if i < 2 else 0.02
            self.store.save_session(
                h1.id,
                started_at=1000.0 + i * 100.0,
                ended_at=1050.0 + i * 100.0,
                source_type="esp32_udp",
                csv_path=f"/tmp/s{i}.csv",
                summary=SessionSummary(
                    stride_count=16,
                    si_mean=si,
                    si_std=0.01,
                    slip_detected=False,
                    diagonal_balanced=True,
                    alert_triggered=False,
                    degraded_pct=0.0,
                    valid_for_baseline=True,
                ),
            )

        self.store.save_session(
            h1.id,
            started_at=3000.0,
            ended_at=3050.0,
            source_type="esp32_udp",
            csv_path="/tmp/bad.csv",
            summary=SessionSummary(
                stride_count=16,
                si_mean=0.90,
                si_std=0.01,
                slip_detected=False,
                diagonal_balanced=True,
                alert_triggered=True,
                degraded_pct=0.0,
                valid_for_baseline=False,
            ),
        )

        b1 = self.store.get_horse_baseline(h1.id, window=10)
        self.assertEqual(b1.session_count, 10)
        self.assertAlmostEqual(b1.si_mean, 0.02, places=5)
        self.assertAlmostEqual(b1.si_std, 0.0, places=5)

        b2 = self.store.get_horse_baseline(h2.id, window=10)
        self.assertEqual(b2.session_count, 0)


if __name__ == "__main__":
    unittest.main()
