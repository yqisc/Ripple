import math
from types import SimpleNamespace
import unittest

from gantry_camera import HandMapping, Observation
from gantry_control import Controller, DriveMapping, find_arduino_port, keyboard_vector
from gantry_simulator import DemoTransport


class Clock:
    value = 10.0

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.commands = []
        self.control = Controller(self.clock, self.commands.append)
        self.control.connect()

    def ready(self):
        self.control.handle_line('READY 4 80 25000 1500 1500')
        self.control.handle_line('OK BOUNDS')
        self.control.handle_line('OK MAP')
        self.control.handle_line('STATE 0 0 0 0 0 0')

    def reference(self, x=0, y=0):
        self.ready()
        self.control.initialize(x, y)
        self.control.handle_line('OK INIT')
        self.control.handle_line(f'STATE 1 0 {x} {y} 0 0')

    def arm(self):
        self.reference()
        self.control.arm()
        self.control.handle_line('STATE 1 0 0 0 0 0')
        self.clock.advance(0.7)

    def test_startup_never_assumes_a_position(self):
        self.ready()
        self.assertIn('RESET', self.commands)
        self.assertFalse(self.control.state.initialized)
        with self.assertRaises(ValueError):
            self.control.arm()
        # A stale state alone cannot grant a new physical reference.
        self.control.handle_line('STATE 1 0 750 750 0 0')
        self.assertFalse(self.control.state.initialized)

    def test_reference_requires_ack_and_state(self):
        self.ready()
        self.control.initialize(0, 0)
        self.control.handle_line('STATE 1 0 0 0 0 0')
        self.assertFalse(self.control.state.initialized)
        self.control.handle_line('OK INIT')
        self.control.handle_line('STATE 1 0 0 0 0 0')
        self.assertTrue(self.control.state.initialized)

    def test_bad_reference_rejected(self):
        self.ready()
        for xy in ((-1000001, 0), (0, 1000001), (math.nan, 0), (0, math.inf)):
            with self.assertRaises(ValueError):
                self.control.initialize(*xy)

    def test_wasd_directions_opposites_and_diagonal(self):
        self.assertEqual(keyboard_vector({'w'}), (0, 1))
        self.assertEqual(keyboard_vector({'a'}), (-1, 0))
        self.assertEqual(keyboard_vector({'s'}), (0, -1))
        self.assertEqual(keyboard_vector({'d'}), (1, 0))
        self.assertEqual(keyboard_vector({'a', 'd', 'w', 's'}), (0, 0))
        self.assertAlmostEqual(math.hypot(*keyboard_vector({'w', 'd'})), 1)

    def test_held_key_streams_without_camera_or_done_messages(self):
        self.arm()
        self.control.keys.add('d')
        start = len(self.commands)
        for _ in range(100):
            self.control.handle_line('STATE 1 1 0 0 1 0')
            self.control.tick()
            self.clock.advance(0.02)
        velocities = [cmd for cmd in self.commands[start:] if cmd.startswith('V ')]
        self.assertGreaterEqual(len(velocities), 16)
        self.assertTrue(all(cmd == 'V 3.000 0.000' for cmd in velocities))
        self.assertTrue(self.control.state.armed)
        self.control.keys.clear()
        self.control.tick()
        self.assertEqual(self.commands[-1], 'V 0.000 0.000')

    def test_speed_above_five_is_sent_without_old_cap(self):
        self.arm()
        self.control.speed = 50
        self.control.keys.update(('w', 'd'))
        self.control.tick()
        _, x, y = self.commands[-1].split()
        self.assertAlmostEqual(math.hypot(float(x), float(y)), 50, places=2)

    def test_servo_transition_does_not_delay_axis_velocity(self):
        self.reference()
        self.control.set_servo(True)
        self.control.arm()
        self.control.keys.add('d')
        self.control.tick()
        self.assertEqual(self.commands[-1], 'V 3.000 0.000')

    def test_mode_change_and_stop_clear_held_keys(self):
        self.arm()
        self.control.keys.add('d')
        self.control.set_mode('Hand tracking')
        self.assertFalse(self.control.state.armed)
        self.assertFalse(self.control.keys)
        self.assertEqual(self.commands[-1], 'S')

    def test_reset_and_reconnect_require_reference_again(self):
        self.arm()
        self.control.handle_line('READY 4 80 25000 1500 1500')
        self.assertFalse(self.control.state.initialized)
        self.assertFalse(self.control.state.armed)
        self.control.disconnect()
        self.control.connect()
        self.assertFalse(self.control.state.initialized)

    def test_missing_feedback_stops_and_invalidates_reference(self):
        self.arm()
        self.clock.advance(1.3)
        self.control.tick()
        self.assertFalse(self.control.state.armed)
        self.assertFalse(self.control.state.initialized)
        self.assertEqual(self.commands[-2:], ['S', 'L'])

    def test_invalid_telemetry_is_rejected(self):
        for line in ('STATE 1 1 nan 0 1 0', 'STATE 1 1 inf 0 1 0', 'STATE 1 1 1 1 0', 'STATE x 1 0 0 1 0'):
            self.reference()
            self.control.handle_line(line)
            self.assertFalse(self.control.state.initialized)
            self.assertEqual(self.commands[-2:], ['S', 'L'])

    def test_fault_message_survives_periodic_feedback(self):
        self.arm()
        self.control.handle_line('EVENT LIMIT')
        self.control.handle_line('STATE 1 1 0 0 0 0')
        self.assertIn('limit', self.control.state.message)

    def test_old_firmware_never_enables_motion(self):
        self.control.handle_line('Enter relative X Y movement in mm.')
        self.control.handle_line('Done.')
        self.clock.advance(7)
        self.control.tick()
        self.assertFalse(self.control.state.compatible)
        self.assertIn('Upload', self.control.state.message)

    def test_protocol_three_cannot_claim_independent_servo_support(self):
        self.control.handle_line('READY 3 80 25000 1500 1500')
        self.assertFalse(self.control.state.compatible)
        self.assertFalse(self.control.state.initialized)
        self.assertIn('protocol 4', self.control.state.message)

    def test_camera_loss_and_closed_hand_stop(self):
        self.reference()
        self.control.set_mode('Hand tracking')
        self.control.update_hand((10, 10), True)
        self.control.arm()
        self.clock.advance(0.3)
        self.control.tick()
        self.assertFalse(self.control.state.armed)
        self.assertEqual(self.commands[-2:], ['S', 'L'])
        self.control.update_hand((10, 10), True)
        self.control.arm()
        self.control.update_hand((10, 10), False)
        self.clock.advance(0.16)
        self.control.update_hand((10, 10), False)
        self.assertFalse(self.control.state.armed)

    def test_one_unclear_hand_frame_does_not_latch_a_pause(self):
        self.reference()
        self.control.set_mode('Hand tracking')
        self.control.update_hand((10, 10), True)
        self.control.arm()
        self.control.update_hand((10, 10), False)
        self.clock.advance(0.05)
        self.control.update_hand((10, 10), True)
        self.assertTrue(self.control.state.armed)

    def test_old_capture_timestamp_is_not_refreshed_by_inference(self):
        self.reference()
        self.control.set_mode('Hand tracking')
        self.control.update_hand((10, 10), True, self.clock() - 0.5)
        with self.assertRaises(ValueError):
            self.control.arm()

    def test_fixed_hand_ruler_maps_xy_and_clamps_positive_workspace(self):
        mapping = HandMapping()
        mapping.calibrate(Observation(0, (320, 240), 60, True), (0, 0))
        self.assertEqual(mapping.update(Observation(0, (320, 240)), (1500, 1500)), (0, 0))
        x, y = mapping.update(Observation(0, (380, 180)), (1500, 1500))
        self.assertGreater(x, 0)
        self.assertGreater(y, 0)
        for _ in range(100):
            x, y = mapping.update(Observation(0, (-10000, 10000)), (1500, 1500))
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)

    def test_port_detection_does_not_choose_between_multiple_boards(self):
        def port(device):
            return SimpleNamespace(device=device, vid=0x2341, description='Arduino', manufacturer='', product='')
        self.assertIsNone(find_arduino_port([port('/dev/cu.usbmodem1'), port('/dev/cu.usbmodem2')]))

    def test_simulated_end_to_end_movement_and_release(self):
        transport = DemoTransport(self.clock)
        control = Controller(self.clock, lambda command: transport.write((command + '\n').encode()))
        control.connect()

        def cycle():
            transport.advance()
            # Drain replies including responses generated during handshake.
            while transport.in_waiting:
                for line in transport.read(transport.in_waiting).decode().splitlines():
                    control.handle_line(line)
            control.tick()

        cycle(); cycle()
        control.initialize(0, 0); cycle()
        control.set_servo(True)
        control.arm(); cycle()
        for _ in range(40):
            self.clock.advance(0.02); cycle()
        control.keys.add('d')
        for _ in range(100):
            self.clock.advance(0.02); cycle()
        self.assertGreater(control.state.x, 4)
        self.assertEqual(control.state.y, 0)
        control.keys.clear(); cycle()
        before = transport.x
        for _ in range(20):
            self.clock.advance(0.02); cycle()
        self.assertAlmostEqual(transport.x, before)

    def test_negative_outside_telemetry_is_valid_with_override(self):
        self.reference()
        self.control.handle_line('LIMITS 0 30000')
        self.control.handle_line('STATE 1 1 -10 1700 1 0')
        self.assertTrue(self.control.state.initialized)
        self.assertEqual((self.control.state.x, self.control.state.y), (-10, 1700))

    def test_boundary_report_does_not_disarm_keyboard(self):
        self.arm()
        self.control.keys.add('a')
        self.control.handle_line('STATE 1 1 0 0 0 1')
        self.control.tick()
        self.assertTrue(self.control.state.armed)
        self.assertIn('X minimum', self.control.state.message)
        self.control.keys = {'d'}
        self.control.tick()
        self.assertEqual(self.commands[-1], 'V 3.000 0.000')

    def test_edit_bounds_and_mapping_requires_firmware_confirmation(self):
        self.reference()
        self.control.configure((-100, 100, -200, 200), DriveMapping(1, True, True, False))
        self.assertFalse(self.control.state.initialized)
        self.assertTrue(self.commands[-1].startswith('BOUNDS '))
        self.control.handle_line('OK BOUNDS')
        self.assertEqual(self.commands[-1], 'MAP 1 1 1 0')
        self.control.handle_line('OK MAP')
        self.control.handle_line('BOUNDS -100 100 -200 200')
        self.assertEqual(self.control.state.min_x, -100)
        self.assertIsNone(self.control._config_pending)

    def test_same_mapping_bounds_change_preserves_position_reference(self):
        self.reference()
        self.control.configure((-100, 100, -200, 200), DriveMapping())
        self.assertTrue(self.control.state.initialized)

    def test_temporary_override_expires_and_restores_limits(self):
        self.reference()
        self.control.override_limits(30)
        self.assertEqual(self.commands[-1], 'LIMITS OFF 30000')
        self.control.handle_line('LIMITS 0 30000')
        self.control.arm()
        self.clock.advance(30.1)
        self.control.handle_line('STATE 1 1 -1 0 0 0')
        self.control.tick()
        self.assertFalse(self.control.state.armed)
        self.assertEqual(self.commands[-1], 'LIMITS ON')

    def test_motor_mapping_is_fixed_for_each_key_and_all_orientations(self):
        for mode in (0, 1):
            for swap in (False, True):
                for ix in (False, True):
                    for iy in (False, True):
                        drive = DriveMapping(mode, swap, ix, iy)
                        for key in 'wasd':
                            first = drive.motors(*keyboard_vector({key}))
                            for _ in range(10):
                                self.assertEqual(drive.motors(*keyboard_vector({key})), first)
                        ax, ay = drive.motors(*keyboard_vector({'a'}))
                        dx, dy = drive.motors(*keyboard_vector({'d'}))
                        self.assertEqual((ax, ay), (-dx, -dy))

    def test_hand_mapping_override_does_not_hide_negative_targets(self):
        mapping = HandMapping()
        mapping.calibrate(Observation(0, (320, 240), 60, True), (0, 0))
        x, y = mapping.update(Observation(0, (260, 300)), (1500, 1500), clamp=False)
        self.assertLess(x, 0); self.assertLess(y, 0)


if __name__ == '__main__':
    unittest.main()
