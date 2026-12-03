"""Hand inference in an isolated process; importing this opens no devices."""
from collections import deque
from dataclasses import dataclass
import math
import multiprocessing as multiprocessing
from pathlib import Path
import queue
import statistics
import time


@dataclass
class Observation:
    captured_at: float
    palm: tuple | None
    size: float = 0.0
    open_palm: bool = False
    landmarks: tuple = ()
    error: str = ''
    gesture: str = ''
    confidence: float = 0.0
    completed_at: float = 0.0
    stop_gesture: bool = False
    frame_width: int = 640
    frame_height: int = 480


def angle(a, b, c):
    ba, bc = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
    denominator = math.hypot(*ba) * math.hypot(*bc)
    if denominator < 1e-8:
        return 0.0
    return math.degrees(math.acos(max(-1, min(1, (ba[0] * bc[0] + ba[1] * bc[1]) / denominator))))


def open_hand(points, gesture='', confidence=0.0):
    """The working package's four-finger geometry, in image-pixel proportions."""
    return all(angle(points[m], points[p], points[d]) >= 155 and
               angle(points[p], points[d], points[t]) >= 150
               for m,p,d,t in ((5,6,7,8),(9,10,11,12),(13,14,15,16),(17,18,19,20)))


def closed_fist(points):
    return all(angle(points[m],points[p],points[d]) <= 120 and
               math.dist(points[t],points[m]) < math.dist(points[d],points[m])
               for m,p,d,t in ((5,6,7,8),(9,10,11,12),(13,14,15,16),(17,18,19,20)))


def servo_gesture(points, gesture='', confidence=0.0):
    # Same precedence as hand_gantry_continuous.py: geometric open, fist, classifier stop.
    if open_hand(points): return 'H'
    if closed_fist(points): return 'L'
    if confidence >= .6 and gesture in ('Closed_Fist','Thumb_Up','Thumb_Down'): return 'L'
    return None


class HandMapping:
    def __init__(self):
        self.anchor = self.origin = self.target = None
        self.ruler = 0.0

    def calibrate(self, observation, position, bounds=None):
        # Calibration measures palm location/size, independently of the motion gesture.
        if observation.palm is None or not all(math.isfinite(v) for v in (*observation.palm, observation.size)) or observation.size < 8:
            raise ValueError('Keep a clearly visible hand steady in the camera view.')
        self.anchor, self.origin = observation.palm, position
        self.ruler = min(observation.size, (observation.frame_width-60)/8, (observation.frame_height-60)/6)
        # Fit the fixed ruler around the actual neutral hand instead of silently
        # moving the anchor and causing a target jump on the first enabled frame.
        if bounds is not None:
            x0,x1,y0,y1=bounds;px,py=observation.palm
            sx=(x1-x0)/8;sy=(y1-y0)/6
            for pixels,extent,unit in ((px-30,position[0]-x0,sx),(observation.frame_width-30-px,x1-position[0],sx),(py-30,y1-position[1],sy),(observation.frame_height-30-py,position[1]-y0,sy)):
                if extent>0:self.ruler=min(self.ruler,max(1,pixels)*unit/extent)
        if self.ruler <= 0: raise ValueError('Camera image is too small for hand calibration.')
        self.target = position

    def update(self, observation, bed, bounds=None, clamp=True):
        if self.anchor is None or observation.palm is None:
            return None
        px, py = observation.palm
        raw_x = self.origin[0] + (px - self.anchor[0]) / self.ruler * bed[0] / 8.0
        raw_y = self.origin[1] + (self.anchor[1] - py) / self.ruler * bed[1] / 6.0
        if clamp:
            x0, x1, y0, y1 = bounds or (0, bed[0], 0, bed[1])
            raw_x, raw_y = max(x0, min(x1, raw_x)), max(y0, min(y1, raw_y))
        self.target = (self.target[0] + 0.3 * (raw_x - self.target[0]), self.target[1] + 0.3 * (raw_y - self.target[1]))
        return self.target


class HandCalibration:
    """Collect distinct recent, steady observations without blocking the UI."""
    MAX_AGE = 1.0
    SAMPLE_COUNT = 4

    def __init__(self):
        self.pending = False
        self.deadline = 0.0
        self.samples = deque(maxlen=self.SAMPLE_COUNT)
        self.message = 'Not calibrated. Start the hand model and confirm the payload reference.'
        self.result = None

    def start(self, now):
        self.pending = True
        self.deadline = now + 10.0
        self.samples.clear()
        self.result = None
        self.message = 'Hold your hand steady in a comfortable neutral position.'

    def cancel(self, message='Calibration cancelled.'):
        self.pending = False
        self.samples.clear()
        self.message = message

    def tick(self, now):
        if self.pending and now >= self.deadline:
            self.cancel('No steady hand captured. Check the hand overlay, then retry calibration.')

    def add(self, observation, now):
        self.tick(now)
        if not self.pending:
            return None
        if observation.error or now - observation.captured_at > self.MAX_AGE:
            self.message = 'Waiting for a recent hand result…'
            return None
        if observation.palm is None or not all(math.isfinite(v) for v in (*observation.palm, observation.size)) or observation.size < 8:
            self.samples.clear()
            self.message = 'No clear hand detected. Move your hand into the preview.'
            return None
        if self.samples and observation.captured_at <= self.samples[-1].captured_at:
            return None
        if self.samples and observation.captured_at - self.samples[-1].captured_at > self.MAX_AGE:
            self.samples.clear()
        self.samples.append(observation)
        if len(self.samples) < self.SAMPLE_COUNT:
            self.message = f'Hand detected — hold steady ({len(self.samples)}/{self.SAMPLE_COUNT}).'
            return None
        px = statistics.median(item.palm[0] for item in self.samples)
        py = statistics.median(item.palm[1] for item in self.samples)
        size = statistics.median(item.size for item in self.samples)
        if max(math.dist(item.palm, (px, py)) for item in self.samples) > max(12, size * 0.3) or max(item.size for item in self.samples) - min(item.size for item in self.samples) > size * 0.3:
            self.message = 'Hand is moving. Hold it still briefly.'
            return None
        self.result = Observation(observation.captured_at, (px, py), size, observation.open_palm, frame_width=observation.frame_width, frame_height=observation.frame_height)
        self.pending = False
        self.message = 'Calibrated. Show an open palm, select Hand tracking, then enable motion.'
        return self.result


def _publish(channel, message):
    try:
        channel.put_nowait(message)
    except queue.Full:
        try:
            channel.get_nowait()
        except queue.Empty:
            return
        try:
            channel.put_nowait(message)
        except queue.Full:
            pass


def _inference_process(model_path, frames, output, stopping):
    """No Qt application, camera capture, serial import, or device connection here."""
    try:
        _publish(output, ('status', 'starting', 'Loading numerical library…'))
        import numpy as np
        _publish(output, ('status', 'starting', 'Loading MediaPipe libraries…'))
        import mediapipe as mp
        _publish(output, ('status', 'starting', 'Loading gesture model…'))
        options = mp.tasks.vision.GestureRecognizerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path), delegate=mp.tasks.BaseOptions.Delegate.CPU),
            running_mode=mp.tasks.vision.RunningMode.VIDEO, num_hands=1)
        with mp.tasks.vision.GestureRecognizer.create_from_options(options) as recognizer:
            _publish(output, ('status', 'ready', 'Hand model ready. Waiting for camera frames.'))
            previous_timestamp = -1
            while not stopping.is_set():
                try:
                    frame = frames.get(timeout=0.1)
                except queue.Empty:
                    continue
                data, width, height, stride, captured_at = frame
                pixels = np.frombuffer(data, dtype=np.uint8).reshape(height, stride)
                rgb = np.ascontiguousarray(pixels[:, :width * 3].reshape(height, width, 3))
                # Match the working pipeline's RGB/video input at preview resolution.
                timestamp = max(previous_timestamp + 1, int(captured_at * 1000))
                previous_timestamp = timestamp
                result = recognizer.recognize_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), timestamp)
                observation = Observation(captured_at, None, completed_at=time.monotonic(), frame_width=width, frame_height=height)
                if result.hand_landmarks:
                    points = tuple((p.x * width, p.y * height) for p in result.hand_landmarks[0])
                    gesture, score = '', 0.0
                    if result.gestures and result.gestures[0]:
                        category = result.gestures[0][0]
                        gesture, score = category.category_name, category.score
                    command = servo_gesture(points, gesture, score)
                    observation = Observation(captured_at, points[9], math.dist(points[0], points[9]), command == 'H', points,
                                              gesture=gesture, confidence=score, completed_at=time.monotonic(), stop_gesture=command == 'L', frame_width=width, frame_height=height)
                _publish(output, ('observation', observation))
    except Exception as exc:
        _publish(output, ('error', f'Hand tracking: {type(exc).__name__}: {exc}'))
    finally:
        # Results are small; let the final error/observation flush before exit.
        output.close()
        output.join_thread()


class HandTracker:
    """Bounded latest-frame process with visible startup, failure and timeout states."""
    def __init__(self, model_path, clock=time.monotonic, startup_timeout=90.0, worker_target=None):
        self.model_path = Path(model_path)
        self.clock = clock
        self.startup_timeout = startup_timeout
        self._worker_target = worker_target or _inference_process
        self.state = 'stopped'
        self.message = 'Hand model stopped.'
        self.started_at = 0.0
        self._process = None
        self._frames = self._output = self._stopping = None
        self._result = None
        self._ready_at = self._last_result_at = self._last_submit_at = 0.0

    def start(self):
        if self._process is not None:
            return
        self.started_at = self.clock()
        if not self.model_path.is_file():
            self._fail('Choose gesture_recognizer.task to enable hand tracking. Camera preview still works.')
            return
        context = multiprocessing.get_context('spawn')
        self._frames, self._output = context.Queue(maxsize=1), context.Queue(maxsize=8)
        self._stopping = context.Event()
        self._process = context.Process(target=self._worker_target, args=(str(self.model_path), self._frames, self._output, self._stopping), name='Ripple hand inference', daemon=True)
        self.state, self.message = 'starting', 'Starting hand model…'
        try:
            self._process.start()
        except Exception as exc:
            self._fail(f'Could not start the hand model: {exc}')

    def _fail(self, message):
        self.state, self.message = 'error', message
        self._result = Observation(self.clock(), None, error=message)
        self._shutdown()

    def _shutdown(self):
        if self._stopping is not None:
            self._stopping.set()
        if self._process is not None and self._process.pid is not None:
            self._process.join(timeout=0.1)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(timeout=0.1)
        for channel in (self._frames, self._output):
            if channel is not None:
                channel.cancel_join_thread()
                channel.close()
        self._frames = self._output = None

    def stop(self):
        self.state, self.message = 'stopped', 'Hand model stopped.'
        self._shutdown()

    def join(self, timeout=None):
        if self._process is not None:
            self._process.join(timeout)

    def is_alive(self):
        return self._process is not None and self._process.is_alive()

    def poll(self):
        now = self.clock()
        if self._output is not None:
            for _ in range(16):
                try:
                    message = self._output.get_nowait()
                except (queue.Empty, OSError, ValueError, EOFError):
                    break
                if message[0] == 'status':
                    self.state, self.message = message[1:]
                    if self.state == 'ready':
                        self._ready_at = now
                elif message[0] == 'observation':
                    self._result = message[1]
                    self._last_result_at = now
                    self.state, self.message = 'ready', 'Hand model running.'
                elif message[0] == 'error':
                    self._fail(message[1]); break
        if self.state not in ('starting', 'ready'):
            return
        if self._process is not None and not self._process.is_alive():
            self._fail(f'Hand model exited (code {self._process.exitcode}). Click Retry hand model.')
        elif self.state == 'starting' and now - self.started_at > self.startup_timeout:
            self._fail('Hand model startup timed out while loading its libraries. Click Retry hand model; camera preview remains available.')
        elif self.state == 'ready' and self._last_submit_at and now - self._last_submit_at < 1 and now - max(self._ready_at, self._last_result_at) > 8:
            self._fail('Hand inference stopped responding. Click Retry hand model.')

    def submit(self, rgb_bytes, width, height, stride, captured_at):
        if self._frames is None or self.state not in ('starting', 'ready'):
            return
        self._last_submit_at = self.clock()
        try:
            self._frames.put_nowait((rgb_bytes, width, height, stride, captured_at))
        except queue.Full:
            try:
                self._frames.get_nowait()
            except queue.Empty:
                return
            try:
                self._frames.put_nowait((rgb_bytes, width, height, stride, captured_at))
            except queue.Full:
                pass

    def take_result(self):
        self.poll()
        result, self._result = self._result, None
        return result
