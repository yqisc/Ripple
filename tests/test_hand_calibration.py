from pathlib import Path
import queue
import tempfile
import time
import unittest

from gantry_camera import HandCalibration, HandMapping, HandTracker, Observation, open_hand, servo_gesture


def synthetic_worker(model, frames, output, stopping):
    output.put(('status', 'ready', 'Synthetic model ready'))
    while not stopping.is_set():
        try:
            frame = frames.get(timeout=0.05)
        except queue.Empty:
            continue
        output.put(('observation', Observation(frame[-1], (100, 100), 40, True)))


def stalled_worker(model, frames, output, stopping):
    output.put(('status', 'starting', 'Synthetic library stalled'))
    time.sleep(30)


class HandCalibrationTests(unittest.TestCase):
    def test_calibration_accepts_steady_visible_hand_without_perfect_open_gesture(self):
        calibration = HandCalibration(); calibration.start(10)
        result = None
        for i in range(4):
            result = calibration.add(Observation(10 + i * .05, (300 + i, 200), 60, False), 10 + i * .05)
        self.assertIsNotNone(result)
        self.assertFalse(calibration.pending)
        mapping = HandMapping(); mapping.calibrate(result, (20, 30))
        self.assertEqual(mapping.origin, (20, 30))
        self.assertAlmostEqual(mapping.ruler, 60)

    def test_duplicate_or_old_results_cannot_complete_calibration(self):
        calibration = HandCalibration(); calibration.start(10)
        observation = Observation(10, (300, 200), 60, True)
        for _ in range(10):
            self.assertIsNone(calibration.add(observation, 10.1))
        self.assertEqual(len(calibration.samples), 1)
        self.assertIsNone(calibration.add(Observation(8, (300, 200), 60, True), 10.2))

    def test_absent_hand_times_out_and_can_be_retried(self):
        calibration = HandCalibration(); calibration.start(10)
        calibration.add(Observation(10, None), 10)
        calibration.tick(21)
        self.assertFalse(calibration.pending)
        self.assertIn('retry', calibration.message)
        calibration.start(22)
        self.assertTrue(calibration.pending)

    def test_moving_hand_needs_a_new_steady_window(self):
        calibration = HandCalibration(); calibration.start(10)
        for i in range(4):
            self.assertIsNone(calibration.add(Observation(10 + i * .1, (i * 100, 200), 60), 10 + i * .1))
        for i in range(4):
            result = calibration.add(Observation(11 + i * .1, (300, 200), 60), 11 + i * .1)
            if result is not None:
                break
        self.assertIsNotNone(result)

    def test_classifier_open_palm_fallback_and_closed_fist(self):
        points = [(100, 200)] * 21
        for m, p, d, t in ((5,6,7,8), (9,10,11,12), (13,14,15,16), (17,18,19,20)):
            x = 10 * m
            points[m], points[p], points[d], points[t] = (x,150), (x,120), (x,100), (x,80)
        self.assertTrue(open_hand(points))
        self.assertEqual(servo_gesture(points, 'Closed_Fist', .9), 'H')
        self.assertFalse(open_hand([(0,0)] * 21, 'Open_Palm', .9))

    def test_worker_round_trip_isolated_from_camera_and_motor_apis(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.task'; path.write_bytes(b'fixture')
            tracker = HandTracker(path, worker_target=synthetic_worker)
            tracker.start()
            try:
                captured = time.monotonic()
                tracker.submit(bytes(4 * 4 * 3), 4, 4, 12, captured)
                deadline = time.monotonic() + 5
                result = None
                while time.monotonic() < deadline:
                    result = tracker.take_result()
                    if result is not None:
                        break
                    time.sleep(.01)
                self.assertIsNotNone(result)
                self.assertEqual(result.palm, (100, 100))
                self.assertEqual(result.captured_at, captured)
                self.assertEqual(tracker.state, 'ready')
            finally:
                tracker.stop()
            self.assertFalse(tracker.is_alive())

    def test_stalled_startup_reports_error_instead_of_waiting_forever(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.task'; path.write_bytes(b'fixture')
            tracker = HandTracker(path, worker_target=stalled_worker, startup_timeout=.3)
            tracker.start()
            try:
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    result = tracker.take_result()
                    if result is not None:
                        break
                    time.sleep(.02)
                self.assertEqual(tracker.state, 'error')
                self.assertIn('timed out', result.error)
            finally:
                tracker.stop()
            self.assertFalse(tracker.is_alive())


if __name__ == '__main__':
    unittest.main()
