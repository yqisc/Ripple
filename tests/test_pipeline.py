"""G recognition results feed our velocity controller; no devices are opened."""
import unittest
from gantry_camera import HandMapping, Observation
from gantry_control import Controller
from test_control import Clock


class MediaPipeVelocityTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.commands = []
        self.control = Controller(self.clock, self.commands.append)
        self.control.connect()
        for line in ('READY 4 80 25000 1500 1500', 'OK BOUNDS', 'OK MAP'):
            self.control.handle_line(line)
        self.control.initialize(100, 100)
        self.control.handle_line('OK INIT')
        self.control.handle_line('STATE 1 0 100 100 0 0')
        self.control.set_mode('Hand tracking')
        self.control.update_hand((100, 200), True)
        self.control.set_servo(True)
        self.control.arm()
        self.clock.advance(.7)
        self.control.handle_line('STATE 1 1 100 100 0 0')

    def test_open_hand_feeds_velocity_without_g_target_commands(self):
        self.control.speed = 50
        self.control.update_hand((100, 200), True)
        self.control.tick()
        self.assertEqual(self.commands[-1], 'V 0.000 50.000')
        self.assertFalse(any(c.startswith(('T ', 'Q', 'B ', 'O ')) for c in self.commands))

    def test_brief_neutral_detection_preserves_continuous_motion(self):
        self.control.update_hand((100, 200), True)
        self.control.tick()
        before = len(self.commands)
        self.control.update_hand((100, 200), False)
        self.control.tick()
        self.assertNotIn('V 0.000 0.000', self.commands[before:])
        self.assertTrue(self.control.state.armed)
        self.clock.advance(.05)
        self.control.update_hand((100, 200), False)
        self.control.tick()
        self.assertNotIn('V 0.000 0.000', self.commands[before:])
        self.assertTrue(self.control.state.armed)
        self.control.update_hand((100, 200), True)
        self.control.tick()
        self.assertEqual(self.commands[-1], 'V 0.000 3.000')

    def test_sustained_unclear_hand_stops_like_the_pre_g_controller(self):
        self.control.update_hand((100, 200), True)
        self.control.tick()
        self.control.update_hand((100, 200), False)
        self.clock.advance(.16)
        self.control.update_hand((100, 200), False)
        self.assertFalse(self.control.state.armed)
        self.assertEqual(self.commands[-2:], ['S', 'L'])

    def test_stable_g_stop_gesture_closes_and_disables(self):
        self.control.update_hand((100, 200), False)
        self.clock.advance(.16)
        self.control.update_hand((100, 200), False)
        self.assertFalse(self.control.state.armed)
        self.assertEqual(self.commands[-2:], ['S', 'L'])

    def test_late_mediapipe_result_does_not_refresh_capture_age(self):
        self.control.update_hand((100, 200), True, self.clock() - .3)
        self.control.tick()
        self.assertFalse(self.control.state.armed)
        self.assertEqual(self.commands[-2:], ['S', 'L'])

    def test_calibration_preserves_neutral_and_camera_y_maps_to_positive_y(self):
        mapping = HandMapping()
        neutral = Observation(self.clock(), (80, 100), 100, True)
        mapping.calibrate(neutral, (750, 750), bounds=(0, 1500, 0, 1500))
        self.assertEqual(mapping.update(neutral, (1500, 1500)), (750, 750))
        target = mapping.update(Observation(self.clock(), (80, 80), 100, True), (1500, 1500))
        self.assertEqual(target[0], 750)
        self.assertGreater(target[1], 750)

    def test_g_firmware_cannot_be_mistaken_for_velocity_firmware(self):
        control = Controller(self.clock, self.commands.append)
        control.connect()
        control.handle_line('CFG 1500 1500 6.7546')
        control.handle_line('POS 750 750 1 0 0')
        self.assertFalse(control.state.compatible)
        with self.assertRaises(ValueError):
            control.arm()
        self.clock.advance(7)
        control.tick()
        self.assertIn('Ripple_Velocity', control.state.message)


if __name__ == '__main__':
    unittest.main()
