import shutil
import tempfile
import unittest
from pathlib import Path

import synthetic_eval


class SyntheticExperimentTests(unittest.TestCase):
    def test_small_run_is_deterministic_and_has_no_unknown_ids(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            first = synthetic_eval.run(tmp / 'a', rows=160, seed=5)['evaluate']
            second = synthetic_eval.run(tmp / 'b', rows=160, seed=5)['evaluate']
            self.assertEqual(first, second)
            self.assertEqual(first['ground_truth_rows'], 200)
            self.assertEqual(first['false_positives_within_ground_truth_range'], 0)
            self.assertGreater(first['recall'], 0.5)
            with self.assertRaises(FileExistsError):
                synthetic_eval.run(tmp / 'a', rows=160, seed=5)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
