"""Batch determinism, worker-count equivalence, order preservation, and error isolation tests."""

from __future__ import annotations

import json
import unittest

from benchmarks.run_benchmark import generate_synthetic_requests
from bond_engine.batch import evaluate_raw_batch


class TestBatchConcurrency(unittest.TestCase):
    def test_large_batch_worker_equivalence_and_replay_determinism(self) -> None:
        batch = generate_synthetic_requests(300, seed=424242)

        # Inject malformed items at start, middle, and end to test error isolation & ordering
        poisoned_batch = [
            {"request_id": "POISON_HEAD", "instrument": {"face_value": "-10"}},
            *batch[:150],
            {"request_id": "POISON_MID", "instrument": "not-an-object"},
            *batch[150:],
            {"request_id": "POISON_TAIL", "market_data": {"valuation_date": "2026-01-01"}},
        ]

        out_1w_a = evaluate_raw_batch(poisoned_batch, workers=1)
        out_1w_b = evaluate_raw_batch(poisoned_batch, workers=1)
        out_2w = evaluate_raw_batch(poisoned_batch, workers=2)
        out_4w = evaluate_raw_batch(poisoned_batch, workers=4)

        s_1a = json.dumps(out_1w_a, sort_keys=True)
        s_1b = json.dumps(out_1w_b, sort_keys=True)
        s_2w = json.dumps(out_2w, sort_keys=True)
        s_4w = json.dumps(out_4w, sort_keys=True)

        self.assertEqual(s_1a, s_1b)
        self.assertEqual(s_1a, s_2w)
        self.assertEqual(s_1a, s_4w)

        self.assertEqual(out_1w_a["total"], 303)
        self.assertEqual(out_1w_a["succeeded"], 300)
        self.assertEqual(out_1w_a["failed"], 3)

        expected_ids = [item["request_id"] for item in poisoned_batch]
        actual_ids = [res["request_id"] for res in out_4w["results"]]
        self.assertEqual(actual_ids, expected_ids)

        self.assertEqual(out_4w["results"][0]["status"], "ERROR")
        self.assertEqual(out_4w["results"][151]["status"], "ERROR")
        self.assertEqual(out_4w["results"][-1]["status"], "ERROR")
        self.assertEqual(out_4w["results"][1]["status"], "OK")


if __name__ == "__main__":
    unittest.main()
