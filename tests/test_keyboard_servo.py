"""Deliver real Qt key events to offscreen controls; use synthetic hardware."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit
from gantry_ui import GantryWindow, create_application
from gantry_simulator import DemoTransport


class Clock:
    def __init__(self): self.value = time.monotonic()
    def __call__(self): return self.value
    def advance(self, dt): self.value += dt


class KeyboardServoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or create_application([])

    def setUp(self):
        self.clock = Clock()
        self.w = GantryWindow(demo=True)
        self.w.timer.stop()
        self.w.show()
        self.w.activateWindow()
        self.app.processEvents()
        self.w.controller.clock = self.clock
        self.w.motion_diagnostics.clock = self.clock
        self.w.transport = DemoTransport(self.clock)
        self.w.controller.connect()
        for _ in range(8): self.w._tick()
        self.w.reference_x.setValue(10)
        self.w.reference_y.setValue(10)
        self.w.confirm_reference.setChecked(True)
        self.w.set_reference()
        self.w._tick()
        self.w.speed.setValue(15)
        self.commands = []
        original = self.w.transport.write
        def record(data):
            self.commands.extend(data.decode().splitlines())
            return original(data)
        self.w.transport.write = record
        self.w.workspace.setFocus()
        QTest.keyClick(self.w.workspace, Qt.Key.Key_E)
        self.w.enable_motion()
        self.w._tick()
        self.clock.advance(.7)
        self.w._tick()
        self.assertTrue(self.w.controller.state.armed)
        self.assertTrue(self.w.controller.state.servo_open)

    def tearDown(self):
        self.w.close()
        self.app.processEvents()

    def press(self, key, target=None):
        QTest.keyPress(target or QApplication.focusWidget() or self.w, key)
        self.w._tick()

    def release(self, key, target=None):
        QTest.keyRelease(target or QApplication.focusWidget() or self.w, key)
        self.w._tick()

    def test_d_and_all_wasd_work_with_speed_editor_focused(self):
        editor = self.w.speed.lineEdit()
        editor.setFocus()
        self.app.processEvents()
        self.assertIn(QApplication.focusWidget(), (editor, self.w.speed))
        for key, command in ((Qt.Key.Key_D, 'V 15.000 0.000'),
                             (Qt.Key.Key_W, 'V 0.000 15.000'),
                             (Qt.Key.Key_A, 'V -15.000 0.000'),
                             (Qt.Key.Key_S, 'V 0.000 -15.000')):
            self.press(key, editor)
            self.assertEqual(self.commands[-1], command)
            self.release(key, editor)
            self.assertEqual(self.commands[-1], 'V 0.000 0.000')
        self.assertNotIn('L', self.commands)
        self.assertEqual(self.w.speed.value(), 15)

    def test_enable_focuses_the_motion_view(self):
        self.w.speed.setFocus()
        self.w.enable_motion()
        self.assertIs(QApplication.focusWidget(), self.w.workspace)

    def test_enable_and_d_move_with_servo_closed_without_actuating_it(self):
        self.w.halt(close=True)
        self.w._tick()
        self.commands.clear()
        self.w.enable_motion()
        self.press(Qt.Key.Key_D)
        self.assertTrue(self.w.controller.state.armed)
        self.assertFalse(self.w.controller.state.servo_open)
        self.assertIn('V 15.000 0.000', self.commands)
        self.assertNotIn('H', self.commands)
        self.assertNotIn('L', self.commands)
        self.press(Qt.Key.Key_E)
        self.release(Qt.Key.Key_E)
        self.assertEqual(self.commands.count('H'), 1)
        self.assertIn('d', self.w.controller.keys)
        self.assertEqual(self.w.transport.vx, 15)
        # Advance past the heartbeat boundary: adding exactly 0.1 to a large
        # monotonic float can subtract back to slightly less than 0.1.
        self.clock.advance(self.w.controller.HEARTBEAT + .01)
        self.w._tick()
        self.assertEqual(self.commands[-1], 'V 15.000 0.000')
        self.assertEqual(self.w.transport.vx, 15)

    def repeat(self, key):
        for kind in (QEvent.Type.KeyRelease, QEvent.Type.KeyPress):
            event = QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier, 'e', True)
            QApplication.sendEvent(self.w.workspace, event)
        self.w._tick()

    def test_toggle_e_changes_servo_once_per_physical_press(self):
        self.commands.clear()
        self.press(Qt.Key.Key_E)  # fixture starts open, so this closes it
        for _ in range(10): self.repeat(Qt.Key.Key_E)
        self.release(Qt.Key.Key_E)
        self.assertEqual(self.commands.count('L'), 1)
        self.assertNotIn('H', self.commands)
        self.press(Qt.Key.Key_E)
        for _ in range(10): self.repeat(Qt.Key.Key_E)
        self.release(Qt.Key.Key_E)
        self.assertEqual(self.commands.count('H'), 1)
        self.assertEqual(self.commands.count('L'), 1)

    def test_duplicate_keydown_cannot_retoggle_before_release(self):
        self.commands.clear()
        self.press(Qt.Key.Key_E)
        self.press(Qt.Key.Key_E)
        self.assertEqual(self.commands.count('L'), 1)
        self.assertNotIn('H', self.commands)
        self.release(Qt.Key.Key_E)
        self.press(Qt.Key.Key_E)
        self.assertEqual(self.commands.count('H'), 1)

    def test_e_close_preserves_held_d_and_axis_velocity(self):
        self.press(Qt.Key.Key_D)
        self.commands.clear()
        self.press(Qt.Key.Key_E)
        self.release(Qt.Key.Key_E)
        self.assertEqual(self.commands, ['L'])
        self.assertIn('d', self.w.controller.keys)
        self.assertEqual(self.w.transport.vx, 15)
        before = self.w.transport.x
        self.clock.advance(.2)
        self.w._tick()
        self.assertGreater(self.w.transport.x, before+2)
        self.assertTrue(self.w.controller.state.armed)

    def test_hold_e_release_does_not_stop_wasd_motion(self):
        self.w.servo_mode_combo.setCurrentText('Hold')
        self.press(Qt.Key.Key_E)
        self.press(Qt.Key.Key_D)
        self.commands.clear()
        self.release(Qt.Key.Key_E)
        self.assertEqual(self.commands, ['L'])
        self.assertIn('d', self.w.controller.keys)
        self.assertEqual(self.w.transport.vx, 15)

    def test_hold_e_opens_until_release_and_ignores_repeat_releases(self):
        self.w.controller.set_servo(False)
        self.w._tick()
        self.w.servo_mode_combo.setCurrentText('Hold')
        self.commands.clear()
        self.press(Qt.Key.Key_E)
        for _ in range(10): self.repeat(Qt.Key.Key_E)
        self.assertEqual(self.commands.count('H'), 1)
        self.assertNotIn('L', self.commands)
        self.release(Qt.Key.Key_E)
        self.assertEqual(self.commands.count('L'), 1)
        self.assertTrue(self.w.controller.state.armed)

    def test_e_works_after_the_hold_toggle_selector_is_focused(self):
        self.w.controller.set_servo(False)
        self.w._tick()
        self.w.servo_mode_combo.setCurrentText('Hold')
        self.w.servo_mode_combo.setFocus()
        self.commands.clear()
        self.press(Qt.Key.Key_E, self.w.servo_mode_combo)
        self.release(Qt.Key.Key_E, self.w.servo_mode_combo)
        self.assertEqual(self.commands.count('H'), 1)
        self.assertEqual(self.commands.count('L'), 1)

    def test_hold_mode_focus_loss_closes_once_and_stops_axes(self):
        self.w.controller.set_servo(False)
        self.w._tick()
        self.w.servo_mode_combo.setCurrentText('Hold')
        self.press(Qt.Key.Key_E)
        self.commands.clear()
        self.w._application_state(Qt.ApplicationState.ApplicationInactive)
        self.w._application_state(Qt.ApplicationState.ApplicationInactive)
        self.release(Qt.Key.Key_E)
        self.assertEqual(self.commands, ['S', 'L'])
        self.assertFalse(self.w.controller.state.armed)

    def test_keyboard_and_mouse_hold_overlap_does_not_close_early(self):
        self.w.controller.set_servo(False)
        self.w._tick()
        self.w.servo_mode_combo.setCurrentText('Hold')
        self.commands.clear()
        self.press(Qt.Key.Key_E)
        self.w._servo_input('button', True)
        self.release(Qt.Key.Key_E)
        self.assertNotIn('L', self.commands)
        self.w._servo_input('button', False)
        self.assertEqual(self.commands.count('H'), 1)
        self.assertEqual(self.commands.count('L'), 1)

    def test_servo_key_works_without_enabling_axes(self):
        self.w.halt(close=True)
        self.w._tick()
        self.commands.clear()
        self.press(Qt.Key.Key_E)
        self.release(Qt.Key.Key_E)
        self.assertEqual(self.commands, ['H'])
        self.assertFalse(self.w.controller.state.armed)

    def test_application_and_window_focus_loss_stop_once_without_servo_swing(self):
        self.press(Qt.Key.Key_D)
        before = len(self.commands)
        QApplication.sendEvent(self.w, QEvent(QEvent.Type.WindowDeactivate))
        self.w._application_state(Qt.ApplicationState.ApplicationInactive)
        self.assertEqual(self.commands[before:], ['S'])
        self.assertFalse(self.w.controller.state.armed)
        self.assertFalse(self.w.controller.keys)
        self.assertTrue(self.w.controller.state.servo_open)
        self.w._application_state(Qt.ApplicationState.ApplicationActive)
        self.w.enable_motion()
        self.assertEqual(self.commands.count('H'), 1)
        self.assertNotIn('L', self.commands)
        self.press(Qt.Key.Key_D)
        self.assertEqual(self.commands[-1], 'V 15.000 0.000')

    def test_explicit_stop_still_closes_servo(self):
        self.press(Qt.Key.Key_D)
        self.press(Qt.Key.Key_Space)
        self.assertEqual(self.commands[-2:], ['S', 'L'])
        self.assertFalse(self.w.controller.state.armed)

    def test_system_space_shortcut_does_not_actuate_servo(self):
        self.commands.clear()
        event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.MetaModifier)
        self.assertFalse(self.w.eventFilter(self.w, event))
        self.w._application_state(Qt.ApplicationState.ApplicationInactive)
        self.assertEqual(self.commands, ['S'])

    def test_repeated_enable_does_not_clear_a_held_key_or_reopen_servo(self):
        self.press(Qt.Key.Key_D)
        deadline = self.w.controller._servo_settle_until
        for _ in range(10): self.w.enable_motion()
        self.assertIn('d', self.w.controller.keys)
        self.assertEqual(self.commands.count('H'), 1)
        self.assertEqual(self.w.controller._servo_settle_until, deadline)

    def test_true_text_input_still_does_not_move_the_gantry(self):
        editor = QLineEdit(self.w)
        editor.show()
        editor.setFocus()
        before = len(self.commands)
        self.press(Qt.Key.Key_D, editor)
        self.assertEqual(editor.text(), 'd')
        self.assertFalse(self.w.controller.keys)
        self.assertNotIn('V 15.000 0.000', self.commands[before:])
        self.assertTrue(any('ignored' in e[2] for e in self.w.motion_diagnostics.events))

    def test_release_is_not_lost_when_the_window_is_inactive(self):
        self.press(Qt.Key.Key_D)
        with patch.object(self.w, 'isActiveWindow', return_value=False):
            event = QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_D, Qt.KeyboardModifier.NoModifier)
            self.assertTrue(self.w.eventFilter(self.w, event))
        self.w._tick()
        self.assertEqual(self.commands[-1], 'V 0.000 0.000')

    def test_reenable_during_servo_transition_does_not_delay_axes(self):
        self.w.halt(close=True)
        self.w._tick()
        self.w.enable_motion()
        self.w.controller.set_servo(True)
        self.w._tick()  # command acknowledged open, still physically settling
        deadline = self.w.controller._servo_settle_until
        self.clock.advance(.1)
        self.w._application_state(Qt.ApplicationState.ApplicationInactive)
        self.w.enable_motion()
        self.assertEqual(self.w.controller._servo_settle_until, deadline)
        self.commands.clear()
        self.press(Qt.Key.Key_D)
        self.assertIn('V 15.000 0.000', self.commands)


if __name__ == '__main__':
    unittest.main()
