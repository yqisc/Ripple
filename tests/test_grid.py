"""Grid intent/selection with fake clocks and synthetic serial, never devices."""
import math
import unittest
from gantry_control import Controller
from gantry_grid import FlowerGrid
from gantry_simulator import DemoTransport
from test_control import Clock


class GridGeometryTests(unittest.TestCase):
    def test_origin_dimensions_spacing_and_nearest(self):
        grid = FlowerGrid(3, 4, 10)
        self.assertEqual(grid.point(1, 1).position, (0, 0))
        self.assertEqual(grid.point(3, 4).position, (30, 20))
        self.assertEqual(grid.nearest((14.9, 15)).position, (10, 20))
        self.assertEqual(grid.nearest((-99, -99)).position, (0, 0))
        self.assertEqual(grid.nearest((999, 999)).position, (30, 20))

    def test_machine_bounds_choose_flower_not_clipped_nonflower(self):
        grid = FlowerGrid(5, 5, 10)
        self.assertEqual(grid.nearest((39, 39), (-5, 26, -5, 26)).position, (20, 20))
        self.assertEqual(grid.nearest((0, 0), (11, 39, 11, 39)).position, (20, 20))
        self.assertIsNone(grid.nearest((15, 15), (11, 19, 11, 19)))
        self.assertEqual(FlowerGrid(1, 1, 10).nearest((20, 20)).position, (0, 0))

    def test_invalid_grid_and_unbounded_drawing_work(self):
        for args in ((0, 1, 10), (1, -1, 10), (True, 2, 10), (1.5, 2, 10),
                     (1, 2, 0), (1, 2, math.nan), (1, 2, math.inf), (10001, 1, 1), (2, 2, 1000001)):
            with self.assertRaises(ValueError): FlowerGrid(*args)
        flowers = list(FlowerGrid(10_000, 10_000, 1).visible_flowers((0, 10000, 0, 10000)))
        self.assertLessEqual(len(flowers), 2000)


class GridControlTests(unittest.TestCase):
    def open(self, position=(10, 10), bounds=(-20, 40, -20, 40), style='Continuous cursor'):
        self.clock = Clock()
        self.sent = []
        self.board = DemoTransport(self.clock)
        def send(line):
            self.sent.append(line)
            self.board.write((line + '\n').encode())
        self.control = Controller(self.clock, send)
        self.control.configure(bounds, self.control.drive)
        self.control.configure_grid(FlowerGrid(5, 5, 10), 'Flower grid')
        self.control.set_grid_keyboard_mode(style)
        self.control.connect()
        self.board.write(b'?\n')
        self.drain()
        self.control.initialize(*position)
        self.drain()
        self.control.speed = 40
        self.control.arm()
        self.sent.clear()

    def drain(self):
        while self.board._out:
            data = bytes(self.board._out); self.board._out.clear()
            for line in data.decode().splitlines(): self.control.handle_line(line)

    def cycles(self, n, hand=None):
        for _ in range(n):
            self.clock.advance(.02)
            self.board.advance(); self.drain()
            if hand is not None: self.control.update_hand(hand, True, self.clock())
            self.control.tick(); self.drain()

    def test_enable_negative_reference_does_not_snap_or_move(self):
        self.open(position=(-10, -10))
        self.cycles(20)
        self.assertEqual((self.board.x, self.board.y), (-10, -10))
        self.assertFalse(any(s.startswith('P ') for s in self.sent))
        self.control.set_jog_key('d', True)
        self.cycles(1)
        self.control.set_jog_key('d', False)
        self.cycles(60)
        self.assertEqual(self.control.grid_target, (0, 0))
        self.assertEqual((self.board.x, self.board.y), (0, 0))

    def test_continuous_cursor_releases_to_finish_nearest_flower(self):
        self.open()
        self.control.set_jog_key('d', True)
        self.cycles(9)  # 7.2 mm of virtual intent selects X=20.
        self.control.set_jog_key('d', False)
        self.assertEqual(self.control.grid_target, (20, 10))
        self.cycles(40)
        self.assertEqual((self.board.x, self.board.y), (20, 10))
        self.assertTrue(self.control.state.armed)
        self.assertFalse(self.control.keys)
        self.assertFalse(self.board.open)

    def test_short_cursor_press_from_parking_still_selects_nearest_flower(self):
        self.open(position=(-10, -10))
        self.control.set_jog_key('d', True)
        self.control.set_jog_key('d', False)
        self.cycles(60)
        self.assertEqual(self.control.grid_target, (0, 0))
        self.assertEqual((self.board.x, self.board.y), (0, 0))

    def test_one_press_including_release_between_ticks_and_holding(self):
        self.open(style='One flower per press')
        self.control.set_jog_key('d', True)
        self.control.set_jog_key('d', False)
        self.cycles(50)
        self.assertEqual((self.board.x, self.board.y), (20, 10))
        self.control.set_jog_key('w', True)
        self.cycles(150)
        self.assertEqual((self.board.x, self.board.y), (20, 20))
        self.control.set_jog_key('w', False)
        self.cycles(1)
        self.control.set_jog_key('w', True)
        self.cycles(50)
        self.assertEqual((self.board.x, self.board.y), (20, 30))

    def test_step_mode_offgrid_enters_nearest_then_steps(self):
        self.open(position=(-10, -10), style='One flower per press')
        self.control.set_jog_key('d', True); self.control.set_jog_key('d', False)
        self.cycles(60)
        self.assertEqual((self.board.x, self.board.y), (0, 0))
        self.control.set_jog_key('d', True); self.control.set_jog_key('d', False)
        self.cycles(60)
        self.assertEqual((self.board.x, self.board.y), (10, 0))

    def test_hand_snaps_to_same_flower_and_input_loss_cancels(self):
        self.open()
        self.control.set_mode('Hand tracking')
        self.control.update_hand((17, 12), True, self.clock())
        self.control.arm()
        self.cycles(70, hand=(17, 12))
        self.assertEqual((self.board.x, self.board.y), (20, 10))
        self.control.update_hand((39, 39), True, self.clock())
        self.cycles(1, hand=(39, 39))
        self.cycles(20)
        self.assertFalse(self.control.state.armed)
        stopped = self.board.x, self.board.y
        self.cycles(20)
        self.assertEqual((self.board.x, self.board.y), stopped)

    def test_stop_cancels_settling_and_switching_modes_does_not_resume(self):
        self.open()
        self.control.set_jog_key('d', True)
        self.cycles(20)
        self.control.stop(close=True)
        stopped = self.board.x, self.board.y
        self.cycles(80)
        self.assertEqual((self.board.x, self.board.y), stopped)
        self.assertIsNone(self.control.grid_target)
        self.control.set_motion_space('Free')
        self.assertFalse(self.control.state.armed)
        self.assertIsNone(self.board.point_target)

    def test_bounds_always_filter_targets_and_unreachable_grid_blocks_arm(self):
        self.open(bounds=(0, 26, 0, 26))
        self.control.set_jog_key('d', True)
        self.cycles(150)
        self.assertEqual(self.control.grid_target, (20, 10))
        self.assertLessEqual(self.board.x, 26)
        self.control.stop()
        self.control.configure((11, 19, 11, 19), self.control.drive)
        self.drain()
        with self.assertRaisesRegex(ValueError, 'No flowers'): self.control.arm()

    def test_old_protocol_four_free_works_but_grid_requires_capability(self):
        self.open()
        self.control.stop()
        self.control.supports_grid_targets = False
        with self.assertRaisesRegex(ValueError, 'CAPS GRID_TARGET'): self.control.arm()
        self.control.set_motion_space('Free')
        self.control.arm()
        self.control.set_jog_key('a', True)
        self.cycles(2)
        self.assertEqual(self.sent[-1], 'V -40.000 0.000')

    def test_point_diagnostics_keep_target_distinct_from_velocity_and_deduplicate(self):
        from gantry_diagnostics import MotionDiagnostics
        self.open()
        diag = MotionDiagnostics(self.clock)
        for _ in range(100): diag.sent('P 20.000 10.000 40.000')
        self.assertEqual(diag.point_command, (20, 10, 40))
        self.assertEqual(diag.point_refreshes, 100)
        self.assertEqual(len(diag.trace), 1)
        self.assertIn('Flower target', diag.display_text())
        self.assertEqual(diag.report(self.control)['motion_space'], 'Flower grid')
        diag.sent('S')
        self.assertIsNone(diag.point_command)

    def test_fast_dense_grid_selection_sends_latest_goal_without_serial_backlog(self):
        self.open()
        self.control.configure_grid(FlowerGrid(500, 500, .1))
        self.control.arm()
        self.sent.clear()
        self.control.set_jog_key('d', True)
        self.cycles(50)
        points = [line for line in self.sent if line.startswith('P ')]
        self.assertLessEqual(len(points), 11)
        self.assertGreater(len(set(points)), 5)
        self.control.set_jog_key('d', False)
        target = self.control.grid_target
        self.cycles(7)
        self.assertEqual(self.sent[-1], f'P {target[0]:.3f} {target[1]:.3f} 40.000')


if __name__ == '__main__':
    unittest.main()
