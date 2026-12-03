"""Actual velocity sketch with synthetic serial/GPIO/time; no devices."""
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile
import unittest
from gantry_camera import HandMapping, Observation
from gantry_control import Controller
from test_control import Clock


class NativeTransport:
    def __init__(self,executable,clock):
        self.clock=clock
        self.process=subprocess.Popen([str(executable)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        self.pending=bytearray();self._response=bytearray()
    def exchange(self,line):
        self.process.stdin.write((line+'\n').encode());self.process.stdin.flush()
        marker=b'@END\n'
        while marker not in self._response:
            if not select.select([self.process.stdout],[],[],5)[0]:raise RuntimeError('Synthetic firmware bridge did not respond')
            chunk=os.read(self.process.stdout.fileno(),65536)
            if not chunk:raise RuntimeError('Synthetic firmware bridge exited')
            self._response.extend(chunk)
        body,rest=self._response.split(marker,1);self._response=bytearray(rest)
        return body
    def write(self,data):
        for command in data.decode().splitlines():self.pending.extend(self.exchange('C '+command))
        return len(data)
    def advance(self,dt):
        self.clock.advance(dt);self.pending.extend(self.exchange(f'A {round(dt*1_000_000)}'))
    def diag(self):
        lines=self.exchange('D').decode().splitlines()
        fields=next(line.split()[1:] for line in lines if line.startswith('DIAG '))
        return list(map(float,fields))
    def drain(self,controller):
        while self.pending:
            payload=bytes(self.pending);self.pending.clear()
            for line in payload.decode().splitlines():controller.handle_line(line)
    def close(self):
        self.process.stdin.close()
        try:self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=1)
        self.process.stdout.close();self.process.stderr.close()


class NativeVelocityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which('clang++') or shutil.which('g++')
        if not compiler:
            raise unittest.SkipTest('C++ compiler required for actual sketch checks')
        cls.temp = tempfile.TemporaryDirectory()
        cls.binaries = {}
        root = Path(__file__).resolve().parents[1]
        for name in ('bridge', 'test_firmware'):
            output = Path(cls.temp.name) / name
            subprocess.run([compiler, '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-I', str(root/'tests/firmware'), str(root/f'tests/firmware/{name}.cpp'),
                            '-o', str(output)], check=True, capture_output=True, timeout=30)
            cls.binaries[name] = output

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def open(self):
        clock = Clock()
        board = NativeTransport(self.binaries['bridge'], clock)
        self.addCleanup(board.close)
        controller = Controller(clock, lambda command: board.write((command+'\n').encode()))
        controller.connect()
        board.advance(.01)
        board.drain(controller)
        self.assertTrue(controller.state.compatible)
        self.assertFalse(controller.state.initialized)
        controller.initialize(100, 100)
        board.drain(controller)
        self.assertTrue(controller.state.initialized)
        controller.arm()
        board.advance(.7)
        board.drain(controller)
        self.assertEqual(board.diag()[4], 180)
        self.assertEqual(board.diag()[11], 9600)
        return clock, board, controller

    def cycle(self, board, controller, hand=None, close=False, dt=.02):
        board.advance(dt)
        board.drain(controller)
        if hand is not None:
            controller.update_hand(hand, not close)
        controller.tick()

    def test_continuous_pulse_spacing_and_original_velocity_regressions(self):
        result = subprocess.run([str(self.binaries['test_firmware'])], capture_output=True,
                                text=True, check=True, timeout=30)
        self.assertIn('Firmware checks passed', result.stdout)

    def test_mediapipe_mapping_to_velocity_to_actual_motor_steps_and_feedback(self):
        clock, board, controller = self.open()
        controller.set_mode('Hand tracking')
        mapping = HandMapping()
        neutral = Observation(clock(), (320, 240), 60, True)
        mapping.calibrate(neutral, (100, 100), bounds=(0, 1500, 0, 1500))
        hand = Observation(clock(), (320, 200), 60, True)
        target = mapping.update(hand, (1500, 1500))
        controller.update_hand(target, True)
        controller.arm()
        board.advance(.7)
        board.drain(controller)
        controller.speed = 10
        for _ in range(100):
            target = mapping.update(hand, (1500, 1500))
            self.cycle(board, controller, hand=target)
        diag = board.diag()
        self.assertAlmostEqual(diag[0], 100, delta=.02)
        self.assertGreater(diag[1], 115)
        self.assertGreater(diag[2], 0)
        self.assertLess(diag[3], 0)
        self.assertGreater(controller.state.y, 115)
        for _ in range(10):
            self.cycle(board, controller, hand=target, close=True)
        self.assertFalse(controller.state.armed)
        self.assertEqual(board.diag()[4], 180)
        self.assertEqual(board.diag()[13], 0)

    def test_keyboard_axis_changes_do_not_leave_old_targets_or_limit_speed_to_five(self):
        clock, board, controller = self.open()
        controller.speed = 40
        controller.keys = {'w'}
        for _ in range(50):
            self.cycle(board, controller)
        before = board.diag()
        self.assertGreater(before[1], 135)
        controller.keys = {'d'}
        self.cycle(board, controller)
        stopped_y = board.diag()[1]
        for _ in range(50):
            self.cycle(board, controller)
        after = board.diag()
        self.assertGreater(after[0], 135)
        self.assertAlmostEqual(after[1], stopped_y, delta=.02)
        controller.keys.clear()
        self.cycle(board, controller)
        stopped = board.diag()[:2]
        board.advance(.5)
        self.assertEqual(board.diag()[:2], stopped)

    def test_velocity_watchdog_halts_without_host_heartbeat(self):
        clock, board, controller = self.open()
        board.write(b'V 40 0\n')
        board.advance(.2)
        self.assertTrue(board.diag()[13])
        board.advance(.3)
        self.assertFalse(board.diag()[13])
        self.assertEqual(board.diag()[5:7], [0, 0])

    def test_closed_servo_travel_and_mid_move_servo_changes_are_independent(self):
        clock, board, controller = self.open()
        self.assertFalse(controller.state.servo_open)
        controller.speed = 15
        controller.keys = {'d'}
        for _ in range(20): self.cycle(board, controller)
        x_closed = board.diag()[0]
        self.assertGreater(x_closed, 105)
        controller.set_servo(True)
        for _ in range(10): self.cycle(board, controller)
        x_open = board.diag()[0]
        self.assertGreater(x_open, x_closed+2)
        self.assertEqual(board.diag()[4], 20)
        controller.set_servo(False)
        self.assertIn('d', controller.keys)
        for _ in range(10): self.cycle(board, controller)
        self.assertGreater(board.diag()[0], x_open+2)
        self.assertEqual(board.diag()[4], 180)
        self.assertTrue(controller.state.armed)

    def test_reference_can_be_set_with_servo_open_but_not_with_axes_running(self):
        clock, board, controller = self.open()
        controller.stop()
        controller.set_servo(True)
        board.drain(controller)
        controller.initialize(20, 30)
        board.drain(controller)
        self.assertEqual((controller.state.x, controller.state.y), (20, 30))
        self.assertEqual(board.diag()[4], 20)

    def test_brief_unclear_frames_do_not_chop_the_motor_stream(self):
        clock, board, controller = self.open()
        controller.set_mode('Hand tracking')
        controller.update_hand((200, 100), True)
        controller.arm()
        board.advance(.7)
        board.drain(controller)
        controller.speed = 5
        for i in range(100):
            board.advance(.02)
            board.drain(controller)
            # One 20-ms neutral detection in each 100-ms observation window.
            controller.update_hand((200, 100), i % 5 != 4)
            controller.tick()
            board.drain(controller)
            self.assertTrue(controller.state.armed)
            self.assertEqual(board.diag()[5:7], [400, 400])
        self.assertGreater(board.diag()[0], 109.8)

    def test_home_limits_override_expiry_and_recovery(self):
        clock, board, controller = self.open()
        controller.stop(close=True)
        board.drain(controller)
        controller.initialize(0, 0)
        board.drain(controller)
        self.assertEqual((controller.state.x, controller.state.y), (0, 0))
        controller.arm()
        board.advance(.7)
        board.drain(controller)
        controller.keys = {'a'}
        for _ in range(20):
            self.cycle(board, controller)
        self.assertEqual(board.diag()[:2], [0, 0])
        controller.override_limits(1)
        board.drain(controller)
        controller.arm()
        board.advance(.7)
        board.drain(controller)
        controller.keys = {'a'}
        for _ in range(10):
            self.cycle(board, controller)
        self.assertLess(board.diag()[0], 0)
        board.advance(.4)
        board.drain(controller)
        controller.tick()
        self.assertTrue(controller.state.limits_enabled)
        self.assertFalse(controller.state.armed)
        controller.arm()
        board.advance(.7)
        board.drain(controller)
        controller.keys = {'d'}
        start = board.diag()[0]
        for _ in range(30):
            self.cycle(board, controller)
        self.assertGreater(board.diag()[0], start)
