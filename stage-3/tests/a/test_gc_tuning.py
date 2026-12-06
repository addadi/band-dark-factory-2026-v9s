import gc
import unittest

from app import main


class GcTuning(unittest.TestCase):
    def test_gen2_threshold_raised(self):
        old = gc.get_threshold()
        try:
            main.tune_gc()
            self.assertEqual(gc.get_threshold(), (700, 10, 1000000))
        finally:
            gc.set_threshold(*old)


if __name__ == "__main__":
    unittest.main()
