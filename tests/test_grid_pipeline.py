"""UI intent through real sketch step counters; fake time/serial/pins only."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from gantry_control import Controller
from gantry_grid import FlowerGrid
from test_control import Clock
from test_native_pipeline import NativeTransport


class GridFirmwarePipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which('clang++') or shutil.which('g++')
        if not compiler:
            raise unittest.SkipTest('C++ compiler required for real sketch checks')
        cls.temp = tempfile.TemporaryDirectory()
        cls.binaries = {}
        root = Path(__file__).resolve().parents[1]
        for name in ('bridge', 'test_grid_firmware'):
            output = Path(cls.temp.name) / name
            subprocess.run([compiler, '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-I', str(root/'tests/firmware'), str(root/f'tests/firmware/{name}.cpp'),
                            '-o', str(output)], check=True, capture_output=True, timeout=30)
            cls.binaries[name] = output

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def open(self, reference=(10, 10), bounds=(-20, 40, -20, 40), style='Continuous cursor'):
        clock = Clock()
        board = NativeTransport(self.binaries['bridge'], clock)
        self.addCleanup(board.close)
        controller = Controller(clock, lambda line: board.write((line+'\n').encode()))
        controller.configure(bounds, controller.drive)
        controller.configure_grid(FlowerGrid(5, 5, 10), 'Flower grid')
        controller.set_grid_keyboard_mode(style)
        controller.connect()
        board.advance(.01); board.drain(controller)
        self.assertTrue(controller.supports_grid_targets)
        controller.initialize(*reference)
        board.drain(controller)
        controller.speed = 40
        controller.arm()
        return clock, board, controller

    def cycle(self, board, controller, n, hand=None):
        for _ in range(n):
            board.advance(.02); board.drain(controller)
            if hand is not None: controller.update_hand(hand, True, board.clock())
            controller.tick(); board.drain(controller)
            self.assertTrue(controller.state.compatible, controller.state.message)

    def test_target_endpoint_mapping_bounds_and_cancel_harness(self):
        result = subprocess.run([str(self.binaries['test_grid_firmware'])], capture_output=True,
                                text=True, check=True, timeout=30)
        self.assertTrue(result.stdout.strip())

    def test_keyboard_release_finishes_at_flower_on_machine_boundary(self):
        clock, board, controller = self.open(bounds=(0, 40, 0, 40))
        controller.set_jog_key('a', True)
        self.cycle(board, controller, 9)
        controller.set_jog_key('a', False)
        self.cycle(board, controller, 40)
        self.assertEqual(controller.grid_target, (0, 10))
        self.assertAlmostEqual(board.diag()[0], 0, delta=.0001)
        self.assertAlmostEqual(board.diag()[1], 10, delta=.0001)
        self.assertFalse(board.diag()[13])
        self.assertTrue(controller.state.armed)

    def test_negative_reference_outside_grid_and_machine_recovers_to_origin(self):
        clock, board, controller = self.open(reference=(-10, -10), bounds=(0, 40, 0, 40))
        self.cycle(board, controller, 10)
        self.assertEqual(board.diag()[:2], [-10, -10])
        controller.set_jog_key('d', True)
        self.cycle(board, controller, 1)
        controller.set_jog_key('d', False)
        self.cycle(board, controller, 50)
        self.assertEqual(controller.grid_target, (0, 0))
        self.assertEqual(board.diag()[:2], [0, 0])

    def test_hand_nearest_flower_and_independent_servo_during_point_travel(self):
        clock, board, controller = self.open()
        controller.set_mode('Hand tracking')
        controller.update_hand((37, 12), True, clock())
        controller.arm()
        self.cycle(board, controller, 2, hand=(37, 12))
        controller.set_servo(True)
        self.cycle(board, controller, 4, hand=(37, 12))
        controller.set_servo(False)
        self.cycle(board, controller, 70, hand=(37, 12))
        self.assertEqual(controller.grid_target, (40, 10))
        self.assertEqual(board.diag()[:2], [40, 10])
        self.assertEqual(board.diag()[4], 180)
        self.assertTrue(controller.state.armed)

    def test_step_press_and_emergency_stop_cancel_before_arrival(self):
        clock, board, controller = self.open(style='One flower per press')
        controller.set_jog_key('d', True); controller.set_jog_key('d', False)
        self.cycle(board, controller, 2)
        self.assertEqual(controller.grid_target, (20, 10))
        controller.stop(close=True); board.drain(controller)
        before = board.diag()[:2]
        self.cycle(board, controller, 50)
        self.assertEqual(board.diag()[:2], before)
        self.assertNotEqual(before, [20, 10])


if __name__ == '__main__':
    unittest.main()
