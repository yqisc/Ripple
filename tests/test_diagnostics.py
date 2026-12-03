"""Motion diagnostics use synthetic messages only, never real devices."""
import json
import unittest
from gantry_control import Controller
from gantry_diagnostics import MotionDiagnostics


class Clock:
    def __init__(self): self.value = 10.0
    def __call__(self): return self.value
    def advance(self, dt): self.value += dt


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.diag = MotionDiagnostics(self.clock)

    def move(self, command=50, emitted_speed=15):
        self.diag.sent(f'V {command} 0')
        for i in range(6):
            self.diag.received(f'STATE 1 1 {100+i*.2*emitted_speed:.3f} 100 1 0')
            if i < 5: self.clock.advance(.2)

    def test_command_is_distinct_from_reported_position_rate(self):
        self.move()
        self.assertAlmostEqual(self.diag.estimate()['speed'], 15)
        self.assertEqual(self.diag.command, (50, 0))
        self.assertIn('Sent 50.0', self.diag.display_text())
        self.assertIn('controller estimate 15.0', self.diag.display_text())

    def test_stop_retains_last_jog_for_a_copy_after_releasing_key(self):
        self.move()
        self.diag.sent('V 0 0')
        self.clock.advance(.2)
        self.diag.received('STATE 1 1 115 100 0 0')
        self.assertEqual(self.diag.estimate()['speed'], 0)
        self.assertAlmostEqual(self.diag.last_motion['speed'], 15)
        self.assertEqual(self.diag.last_motion['commanded_speed'], 50)
        self.assertIn('Last jog', self.diag.display_text())

    def test_reference_change_does_not_look_like_motor_motion(self):
        self.move()
        self.diag.received('OK INIT')
        self.clock.advance(.2)
        self.diag.received('STATE 1 0 900 800 0 0')
        self.assertIsNone(self.diag.last_motion)
        self.assertEqual(self.diag.estimate()['speed'], 0)
        self.diag.received('STATE 0 0 0 0 0 0')
        self.assertIsNone(self.diag.estimate())

    def test_stale_and_batched_feedback_never_fabricate_current_speed(self):
        self.diag.received('STATE 1 1 1 2 1 0')
        self.diag.received('STATE 1 1 2 2 1 0')
        self.assertIsNone(self.diag.estimate())
        self.clock.advance(.2)
        self.diag.received('STATE 1 1 3 2 1 0')
        self.assertAlmostEqual(self.diag.estimate()['speed'], 5)
        self.clock.advance(1)
        self.assertIsNone(self.diag.estimate())

    def test_invalid_frames_are_ignored_and_history_is_bounded(self):
        for frame in ('STATE 1 1 nan 0 1 0','STATE 1 1 inf 0 1 0','STATE 1 1 0 0',
                      'STATE 1 1 1e300 0 1 0','STATE 1 1 0 0 bad 0'):
            self.diag.received(frame)
        self.assertIsNone(self.diag.estimate())
        for i in range(1000): self.diag.received('STATE 1 1 0 0 0 0')
        self.assertEqual(len(self.diag.trace), 40)

    def test_idle_and_previous_axes_do_not_dilute_a_new_jog(self):
        for i in range(10):
            self.diag.received('STATE 1 1 100 100 0 0')
            self.clock.advance(.2)
        self.move()
        self.assertAlmostEqual(self.diag.estimate()['speed'], 15)
        self.assertAlmostEqual(self.diag.last_motion['speed'], 15)

    def test_short_jog_is_unknown_until_enough_moving_feedback_arrives(self):
        self.diag.received('STATE 1 1 100 100 0 0')
        self.diag.sent('V 15 0')
        self.clock.advance(.1)
        self.diag.received('STATE 1 1 101 100 1 0')
        self.assertIsNone(self.diag.estimate())
        self.assertIsNone(self.diag.last_motion)

    def test_servo_and_key_events_survive_idle_heartbeats(self):
        self.diag.sent('H')
        self.diag.event('Key D pressed')
        self.diag.sent('V 15 0')
        self.diag.sent('V 0 0')
        for i in range(1000):
            self.diag.sent('V 0 0')
            self.diag.received('STATE 1 1 0 0 0 0')
        control = Controller(self.clock, lambda line: None)
        report = self.diag.report(control)
        self.assertEqual(report['velocity_refreshes'], 1002)
        self.assertTrue(any(e['detail']=='H' for e in report['control_events']))
        self.assertTrue(any(e['detail']=='Key D pressed' for e in report['control_events']))
        self.assertLessEqual(len(self.diag.trace), 40)

    def test_report_contains_motion_only_and_no_claim_of_flash_identification(self):
        self.diag.received('READY 4 80 25000 1500 1500')
        self.move()
        control = Controller(self.clock, lambda line: None)
        report = self.diag.report(control)
        self.assertIn('Not reported', report['firmware_build'])
        self.assertEqual(report['last_moving_sample']['commanded_speed'], 50)
        self.assertAlmostEqual(report['last_moving_sample']['speed'], 15)
        self.assertNotIn('camera', report)
        self.assertNotIn('port', report)
        self.assertNotIn('model', report)
        self.assertEqual(json.loads(json.dumps(report, allow_nan=False))['diagnostics_version'], 2)


if __name__ == '__main__':
    unittest.main()
