"""Offscreen UI checks: all devices and camera frames are synthetic."""
import os
import json
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from types import SimpleNamespace
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from gantry_camera import Observation


class SyntheticHandTracker:
    state = 'ready'
    message = 'Synthetic model ready'
    started_at = 0.0
    next_result = None

    def take_result(self):
        result, self.next_result = self.next_result, None
        return result

    def is_alive(self):
        return self.state != 'stopped'

    def stop(self):
        self.state = 'stopped'

try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QImage, QKeyEvent
    from PySide6.QtWidgets import QApplication
    from gantry_ui import GantryWindow, STYLE, create_application
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, 'Install requirements.txt for offscreen UI checks')
class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or create_application([])
        cls.app.setStyleSheet(STYLE)

    def setUp(self):
        self.window = GantryWindow(demo=True)
        self.window.timer.stop()

    def tearDown(self):
        self.window.close()
        self.app.processEvents()

    def connect_and_reference(self):
        self.window.toggle_connection()
        for _ in range(8):
            self.window._tick()
        self.assertTrue(self.window.controller.state.compatible)
        self.assertFalse(self.window.enable_button.isEnabled())
        self.window.confirm_reference.setChecked(True)
        self.window.set_reference()
        self.window._tick()
        self.assertTrue(self.window.controller.state.initialized)

    def test_demo_never_enumerates_or_opens_real_devices(self):
        with patch('serial.Serial', side_effect=AssertionError('Real serial access')), \
             patch('PySide6.QtMultimedia.QMediaDevices.videoInputs', side_effect=AssertionError('Real camera enumeration')):
            self.connect_and_reference()
            self.window.refresh_ports()
            self.window.refresh_cameras()
            self.window.toggle_camera()
            self.assertIsNone(self.window.camera)

    def test_reference_checkbox_is_required_and_resets(self):
        self.window.toggle_connection()
        for _ in range(8):
            self.window._tick()
        self.window.set_reference()
        self.assertFalse(self.window.controller.state.initialized)
        self.window.confirm_reference.setChecked(True)
        self.window.set_reference(); self.window._tick()
        self.assertTrue(self.window.controller.state.initialized)
        self.assertFalse(self.window.confirm_reference.isChecked())

    def test_key_press_autorepeat_and_release(self):
        self.connect_and_reference()
        self.window.controller.arm()
        with patch.object(self.window, 'isActiveWindow', return_value=True), \
             patch.object(QApplication, 'focusWidget', return_value=self.window.enable_button):
            for kind, repeat in ((QEvent.Type.KeyPress, False), (QEvent.Type.KeyRelease, True), (QEvent.Type.KeyPress, True)):
                event = QKeyEvent(kind, Qt.Key.Key_D, Qt.KeyboardModifier.NoModifier, 'd', repeat)
                self.assertTrue(self.window.eventFilter(self.window, event))
                self.assertIn('d', self.window.controller.keys)
            release = QKeyEvent(QEvent.Type.KeyRelease, Qt.Key.Key_D, Qt.KeyboardModifier.NoModifier, 'd', False)
            self.window.eventFilter(self.window, release)
            self.assertFalse(self.window.controller.keys)

    def test_space_and_focus_loss_clear_motion(self):
        self.connect_and_reference()
        self.window.controller.arm()
        self.window.controller.keys.add('d')
        with patch.object(self.window, 'isActiveWindow', return_value=True):
            self.window.eventFilter(self.window, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
        self.assertFalse(self.window.controller.state.armed)
        self.assertFalse(self.window.controller.keys)
        self.window.controller.arm()
        self.window.controller.keys.add('w')
        self.window._application_state(Qt.ApplicationState.ApplicationInactive)
        self.assertFalse(self.window.controller.state.armed)
        self.assertFalse(self.window.controller.keys)

    def test_refresh_keeps_explicit_camera_identity_without_opening(self):
        first = SimpleNamespace(id=lambda: b'usb-camera', description=lambda: 'External USB')
        second = SimpleNamespace(id=lambda: b'capture-card', description=lambda: 'HDMI capture')
        self.window.demo = False
        with patch('PySide6.QtMultimedia.QMediaDevices.videoInputs', return_value=[first, second]):
            self.window.refresh_cameras()
        self.assertIsNone(self.window.camera_combo.currentData())
        self.window.camera_combo.setCurrentIndex(2)
        self.assertEqual(self.window.camera_combo.currentData(), b'capture-card')
        with patch('PySide6.QtMultimedia.QMediaDevices.videoInputs', return_value=[second, first]):
            self.window.refresh_cameras()
        self.assertEqual(self.window.camera_combo.currentData(), b'capture-card')
        self.assertIsNone(self.window.camera)

    def test_selected_device_is_used_by_capture_session(self):
        device = SimpleNamespace(id=lambda: b'chosen-device', description=lambda: 'Synthetic input')
        self.window.camera_devices = [device]
        self.window.camera_combo.clear()
        self.window.camera_combo.addItem('Synthetic input', b'chosen-device')
        with patch('PySide6.QtMultimedia.QCamera') as camera, \
             patch('PySide6.QtMultimedia.QMediaCaptureSession'), \
             patch('PySide6.QtMultimedia.QVideoSink'), \
             patch.object(self.window, '_start_tracker'):
            self.window._start_camera()
            camera.assert_called_once_with(device, self.window)
            camera.return_value.start.assert_called_once()
            self.window.stop_camera()

    def test_camera_frame_is_copied_and_mirrored_without_inference_on_ui(self):
        image = QImage(4, 2, QImage.Format.Format_RGB888)
        image.fill(Qt.GlobalColor.red)
        image.setPixelColor(0, 0, Qt.GlobalColor.blue)
        frame = SimpleNamespace(isValid=lambda: True, toImage=lambda: image)
        self.window.camera = Mock()
        self.window.capture = Mock()
        self.window.video_sink = Mock()
        tracker = Mock()
        self.window.tracker = tracker
        self.window._video_frame(frame)
        tracker.submit.assert_called_once()
        data, width, height, stride, captured_at = tracker.submit.call_args.args
        self.assertEqual((width, height), (640, 320))
        mirrored = QImage(data, width, height, stride, QImage.Format.Format_RGB888)
        self.assertEqual(mirrored.pixelColor(width - 1, 0), Qt.GlobalColor.blue)
        self.assertGreater(captured_at, 0)

    def test_motion_diagnostics_copy_uses_existing_feedback_and_mock_clipboard(self):
        self.connect_and_reference()
        # Diagnostic observations do not write any serial commands themselves.
        original_write = self.window.transport.write
        self.window.transport.write = Mock(wraps=original_write)
        diag = self.window.motion_diagnostics
        diag.clock = Mock(return_value=10.0)
        diag.reset()
        self.window.speed.setValue(50)
        diag.sent('V 50 0')
        for i in range(6):
            diag.clock.return_value = 10.0+i*.2
            diag.received(f'STATE 1 1 {100+i*3} 100 1 0')
        self.window._render()
        self.assertIn('Sent 50.0', self.window.speed_feedback.text())
        self.assertIn('controller estimate 15.0', self.window.speed_feedback.text())
        with patch.object(QApplication, 'clipboard') as clipboard:
            self.window.copy_diagnostics_button.click()
            report = json.loads(clipboard.return_value.setText.call_args.args[0])
        self.assertAlmostEqual(report['controller_speed_estimate']['speed'], 15)
        self.assertIn('Copied', self.window.copy_diagnostics_button.text())
        self.window.transport.write.assert_not_called()

    def test_speed_and_editable_signed_limits(self):
        self.window.speed.setValue(50)
        self.assertEqual(self.window.controller.speed, 50)
        self.assertGreater(self.window.speed.maximum(), 5)
        for spin, value in zip(self.window.bound_spins, (-50, 200, -100, 300)):
            spin.setValue(value)
        self.window.apply_machine_settings()
        self.assertEqual(self.window.controller.bounds, (-50, 200, -100, 300))
        self.assertEqual(self.window.controller.state.min_y, -100)

    def test_position_view_follows_reported_outside_coordinates(self):
        self.connect_and_reference()
        self.window.controller.handle_line('STATE 1 0 -20 1800 0 0')
        x0, x1, y0, y1 = self.window.workspace.view_bounds()
        self.assertLess(x0, -20); self.assertGreater(x1, -20)
        self.assertLess(y0, 1800); self.assertGreater(y1, 1800)
        self.assertIn('X -20.00', self.window.workspace.position_text())
        self.window.follow.setChecked(False)
        x0, x1, y0, y1 = self.window.workspace.view_bounds()
        self.assertLess(x0, -20); self.assertGreater(y1, 1800)

    def test_override_status_and_reenable(self):
        self.connect_and_reference()
        self.window.controller.override_limits(30)
        self.window._tick()
        self.assertFalse(self.window.controller.state.limits_enabled)
        self.assertIn('OFF', self.window.limits_status.text())
        self.window.controller.restore_limits(); self.window._tick()
        self.assertTrue(self.window.controller.state.limits_enabled)

    def test_saved_machine_setup_loads_without_connecting_or_remembering_override(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'machine.json'
            first = GantryWindow(demo=True, settings_path=path)
            first.timer.stop()
            try:
                first.bound_spins[0].setValue(-25)
                first.swap_axes.setChecked(True)
                first.speed.setValue(40)
                first.servo_mode_combo.setCurrentText('Hold')
                first.apply_machine_settings(save=True)
                self.assertTrue(path.is_file())
                second = GantryWindow(demo=True, settings_path=path)
                second.timer.stop()
                try:
                    self.assertEqual(second.controller.bounds[0], -25)
                    self.assertTrue(second.controller.drive.swap)
                    self.assertEqual(second.controller.speed, 40)
                    self.assertEqual(second.servo_mode_combo.currentText(), 'Hold')
                    self.assertTrue(second.controller.state.limits_enabled)
                    self.assertIsNone(second.transport)
                    self.assertIsNone(second.camera)
                finally:
                    second.close()
            finally:
                first.close()

    def _synthetic_camera_and_tracker(self):
        self.window.camera = Mock()
        self.window.capture = Mock()
        self.window.video_sink = Mock()
        self.window.tracker = SyntheticHandTracker()
        return self.window.tracker

    def test_calibration_collects_results_and_survives_selecting_hand_mode(self):
        self.connect_and_reference()
        tracker = self._synthetic_camera_and_tracker()
        self.window.calibrate_hand()
        self.assertTrue(self.window.calibration.pending)
        for i in range(4):
            tracker.next_result = Observation(time.monotonic(), (320 + i * .2, 240), 60, False)
            self.window._poll_hand()
        self.assertFalse(self.window.calibration.pending)
        self.assertIsNotNone(self.window.mapping.anchor)
        anchor = self.window.mapping.anchor
        self.window.mode_combo.setCurrentText('Hand tracking')
        self.assertEqual(self.window.mapping.anchor, anchor)
        tracker.next_result = Observation(time.monotonic(), (320, 240), 60, True)
        self.window._poll_hand()
        self.window.controller.arm()
        self.assertTrue(self.window.controller.state.armed)

    def test_hand_failure_keeps_serial_and_camera_preview_available(self):
        self.connect_and_reference()
        tracker = self._synthetic_camera_and_tracker()
        tracker.state = 'error'; tracker.message = 'Synthetic hand model failed'
        tracker.next_result = Observation(time.monotonic(), None, error=tracker.message)
        self.window._tick()
        self.assertTrue(self.window.controller.state.connected)
        self.assertIsNotNone(self.window.camera)
        self.assertIn('failed', self.window.hand_status.text())
        self.assertTrue(self.window.retry_hand.isEnabled())

    def test_calibration_is_invalidated_when_payload_moved_before_mode_switch(self):
        self.connect_and_reference()
        self.window.mapping.calibrate(Observation(time.monotonic(), (320, 240), 60, True), (0, 0))
        self.window.controller.state.x = 10
        self.window.mode_combo.setCurrentText('Hand tracking')
        self.assertIsNone(self.window.mapping.anchor)

    def test_loading_status_is_visible_and_calibration_waits_for_ready_model(self):
        self.connect_and_reference()
        tracker = self._synthetic_camera_and_tracker()
        tracker.state = 'starting'; tracker.message = 'Loading MediaPipe libraries…'; tracker.started_at = time.monotonic()
        self.window._render_hand()
        self.assertIn('Loading MediaPipe', self.window.hand_status.text())
        self.assertFalse(self.window.calibrate_button.isEnabled())


if __name__ == '__main__':
    unittest.main()
