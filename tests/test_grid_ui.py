"""Flower grid UI behavior with synthetic settings, transport and Qt events."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gantry_grid import FlowerGrid
from gantry_ui import GantryWindow, create_application


class GridUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or create_application([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'synthetic_settings.json'
        self.w = GantryWindow(demo=True, settings_path=self.path)
        self.w.timer.stop()

    def tearDown(self):
        self.w.close()
        self.app.processEvents()
        self.temp.cleanup()

    def connect_and_reference(self, x=0, y=0):
        self.w.toggle_connection()
        for _ in range(8):
            self.w._tick()
        self.w.reference_x.setValue(x)
        self.w.reference_y.setValue(y)
        self.w.confirm_reference.setChecked(True)
        self.w.set_reference()
        self.w._tick()
        self.assertTrue(self.w.controller.state.initialized)

    def choose_grid(self, rows=3, columns=4, spacing=10):
        self.w.grid_rows.setValue(rows)
        self.w.grid_columns.setValue(columns)
        self.w.grid_spacing.setValue(spacing)
        self.w.motion_space_combo.setCurrentText('Flower grid')
        self.w.apply_flower_grid()

    def test_grid_changes_disarm_without_moving_or_changing_machine_bounds(self):
        self.connect_and_reference(-12, -8)
        self.w.controller.arm()
        bounds = self.w.controller.bounds
        before = (self.w.transport.x, self.w.transport.y)
        commands = []
        write = self.w.transport.write
        def record(data):
            commands.extend(data.decode().splitlines())
            return write(data)
        self.w.transport.write = record
        self.choose_grid()
        self.assertFalse(self.w.controller.state.armed)
        self.assertEqual(self.w.controller.bounds, bounds)
        self.assertEqual((self.w.transport.x, self.w.transport.y), before)
        self.assertTrue(self.w.controller.state.initialized)
        self.assertIsNone(self.w.controller.grid_selection)
        self.assertFalse(any(line.startswith(('P ', 'V ', 'INIT ', 'BOUNDS ')) for line in commands))
        self.assertFalse(self.path.exists())

    def test_grid_configuration_and_negative_bounds_save_and_load_explicitly(self):
        for widget, value in zip(self.w.bound_spins, (-20, 100, -30, 80)):
            widget.setValue(value)
        self.choose_grid(rows=4, columns=6, spacing=12.5)
        self.w.grid_keyboard_combo.setCurrentText('One flower per press')
        self.w.servo_mode_combo.setCurrentText('Hold')
        self.w.speed.setValue(7.5)
        self.assertFalse(self.path.exists())
        self.w.apply_machine_settings(save=True)
        payload = json.loads(self.path.read_text())
        self.assertEqual(payload['bounds'], [-20, 100, -30, 80])
        self.assertEqual(payload['motion_space'], 'Flower grid')
        self.assertEqual(payload['grid_keyboard_mode'], 'One flower per press')
        self.assertEqual(payload['flower_grid'], {'rows': 4, 'columns': 6, 'spacing': 12.5})
        self.assertEqual(payload['servo_key_mode'], 'Hold')
        self.assertEqual(payload['speed'], 7.5)
        saved = self.path.read_bytes()
        restored = GantryWindow(demo=True, settings_path=self.path)
        restored.timer.stop()
        try:
            self.assertEqual(restored.controller.grid, FlowerGrid(4, 6, 12.5))
            self.assertEqual(restored.controller.motion_space, 'Flower grid')
            self.assertEqual(restored.grid_keyboard_combo.currentText(), 'One flower per press')
            self.assertEqual(restored.controller.bounds, (-20, 100, -30, 80))
            self.assertEqual(restored.reference_x.minimum(), -1_000_000)
            self.assertFalse(restored.controller.state.initialized)
            self.assertFalse(restored.controller.state.armed)
            self.assertEqual(self.path.read_bytes(), saved)
        finally:
            restored.close()

    def test_legacy_settings_stay_free_and_are_not_rewritten(self):
        payload = {'bounds': [0, 225, 0, 175], 'drive': {'mode': 0, 'swap': False, 'invert_x': False, 'invert_y': True}, 'speed': 40, 'servo_key_mode': 'Toggle'}
        self.path.write_text(json.dumps(payload))
        before = self.path.read_bytes()
        self.w._load_machine_settings()
        self.assertEqual(self.w.motion_space_combo.currentText(), 'Free')
        self.assertEqual(self.w.grid_keyboard_combo.currentText(), 'Continuous cursor')
        self.assertEqual(self.w.controller.grid, FlowerGrid())
        self.assertEqual(self.w.speed.value(), 40)
        self.assertTrue(self.w.invert_y.isChecked())
        self.assertEqual(before, self.path.read_bytes())

    def test_quick_press_release_between_timer_ticks_selects_exactly_one_neighbor(self):
        self.choose_grid()
        self.w.grid_keyboard_combo.setCurrentText('One flower per press')
        self.connect_and_reference()
        self.w.controller.supports_grid_targets = True
        self.w.controller.arm()
        with patch.object(self.w, 'isActiveWindow', return_value=True), \
             patch.object(QApplication, 'focusWidget', return_value=self.w.workspace):
            QTest.keyClick(self.w.workspace, Qt.Key.Key_D)
        self.assertFalse(self.w.controller.keys)
        self.w._tick()
        flower = self.w.controller.grid_selection
        self.assertEqual((flower.row, flower.column, flower.position), (1, 2, (10, 0)))
        self.w._tick()
        self.assertEqual(self.w.controller.grid_selection, flower)

    def test_one_press_ignores_autorepeat_events(self):
        self.choose_grid()
        self.w.grid_keyboard_combo.setCurrentText('One flower per press')
        self.connect_and_reference()
        self.w.controller.supports_grid_targets = True
        self.w.controller.arm()
        with patch.object(self.w, 'isActiveWindow', return_value=True), \
             patch.object(QApplication, 'focusWidget', return_value=self.w.workspace):
            QTest.keyPress(self.w.workspace, Qt.Key.Key_D)
            for _ in range(5):
                for kind in (QEvent.Type.KeyRelease, QEvent.Type.KeyPress):
                    QApplication.sendEvent(self.w.workspace, QKeyEvent(kind, Qt.Key.Key_D, Qt.KeyboardModifier.NoModifier, 'd', True))
            QTest.keyRelease(self.w.workspace, Qt.Key.Key_D)
        self.w._tick()
        self.assertEqual(self.w.controller.grid_selection.column, 2)

    def test_map_shows_grid_extent_and_raw_cursor_with_selected_flower(self):
        self.w.controller.configure((-10, 20, -10, 20), self.w.controller.drive)
        self.choose_grid(rows=5, columns=6, spacing=10)
        self.w.workspace.follow_payload = False
        x0, x1, y0, y1 = self.w.workspace.view_bounds()
        self.assertLess(x0, -10)
        self.assertGreater(x1, 50)
        self.assertGreater(y1, 40)
        self.w.controller.grid_selection = self.w.controller.grid.point(2, 2)
        self.w.controller.grid_cursor = (13.25, 11.5)
        self.w._render()
        self.assertIn('row 2, col 2', self.w.grid_feedback.text())
        self.assertIn('Input X 13.250, Y 11.500', self.w.grid_feedback.text())
        self.assertFalse(self.w.workspace.grab().isNull())

    def test_grid_needs_capability_and_in_bounds_flower_before_enable(self):
        self.choose_grid()
        self.connect_and_reference()
        self.w.controller.supports_grid_targets = False
        self.w._render()
        self.assertFalse(self.w.enable_button.isEnabled())
        self.assertIn('updated Ripple_Velocity', self.w.grid_status_label.text())
        self.assertIn('updated Ripple_Velocity', self.w.status.text())
        self.w.controller.supports_grid_targets = True
        self.w.controller._show_bounds((2, 8, 2, 8))
        self.w._render()
        self.assertFalse(self.w.enable_button.isEnabled())
        self.assertIn('No flower', self.w.grid_status_label.text())
        self.assertIn('No flower', self.w.status.text())


if __name__ == '__main__':
    unittest.main()
