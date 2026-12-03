"""Optional real inference on generated pixels; never opens a camera."""
import importlib.util
import os
from pathlib import Path
import time
import unittest

from gantry_camera import HandTracker

MODEL = Path(__file__).resolve().parents[1] / 'gesture_recognizer.task'
HAS_MODEL = (os.environ.get('RIPPLE_TEST_HAND_MODEL') == '1' and MODEL.is_file()
             and importlib.util.find_spec('mediapipe') is not None)


class HandModelTests(unittest.TestCase):
    def test_missing_model_reports_error_without_devices(self):
        tracker = HandTracker(MODEL.parent / 'does-not-exist.task')
        tracker.start()
        tracker.join(timeout=2)
        self.assertFalse(tracker.is_alive())
        result = tracker.take_result()
        self.assertIsNotNone(result)
        self.assertIn('Choose gesture_recognizer.task', result.error)

    @unittest.skipUnless(HAS_MODEL, 'Set RIPPLE_TEST_HAND_MODEL=1 with hand dependencies/model to opt in; a graphics-capable session is required')
    def test_model_accepts_generated_rgb_and_reports_no_hand(self):
        tracker = HandTracker(MODEL)
        tracker.start()
        try:
            # Two identical captures exercise the strictly increasing MP timestamps.
            captured = time.monotonic()
            for _ in range(2):
                tracker.submit(bytes(128 * 128 * 3), 128, 128, 128 * 3, captured)
                deadline = time.monotonic() + 30
                result = None
                while time.monotonic() < deadline:
                    result = tracker.take_result()
                    if result is not None:
                        break
                    time.sleep(0.01)
                self.assertIsNotNone(result)
                self.assertEqual(result.error, '')
                self.assertIsNone(result.palm)
        finally:
            tracker.stop()
            tracker.join(timeout=5)
        self.assertFalse(tracker.is_alive())


if __name__ == '__main__':
    unittest.main()
