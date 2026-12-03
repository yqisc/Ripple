"""Hardware-independent motion/session logic. Importing this opens no devices."""
from dataclasses import dataclass
import math
from gantry_grid import FlowerGrid


def find_arduino_port(ports):
    ports = list(ports)
    candidates = [p for p in ports if p.device.startswith('/dev/cu.')] or ports
    arduino = [p for p in candidates if p.vid in (0x2341, 0x2A03) or 'arduino' in
               ' '.join(getattr(p, name, '') or '' for name in ('description', 'manufacturer', 'product')).lower()]
    if arduino:
        return arduino[0] if len(arduino) == 1 else None
    markers = ('usbmodem', 'usbserial', 'wchusbserial', 'slab_usbtouart', 'usbtouart')
    usb = [p for p in candidates if any(m in p.device.lower() for m in markers)]
    return usb[0] if len(usb) == 1 else None


def keyboard_vector(keys):
    x = int('d' in keys) - int('a' in keys)
    y = int('w' in keys) - int('s' in keys)
    length = math.hypot(x, y)
    return (x / length, y / length) if length else (0.0, 0.0)


@dataclass(frozen=True)
class DriveMapping:
    mode: int = 0  # CoreXY=0; independent X/Y=1
    swap: bool = False
    invert_x: bool = False
    invert_y: bool = False

    def motors(self, x, y):
        x *= -1 if self.invert_x else 1
        y *= -1 if self.invert_y else 1
        if self.swap:
            x, y = y, x
        return (x + y, x - y) if self.mode == 0 else (x, y)

    def command(self):
        return f'MAP {self.mode} {int(self.swap)} {int(self.invert_x)} {int(self.invert_y)}'


def validate_bounds(bounds):
    if len(bounds) != 4 or not all(math.isfinite(v) and abs(v) <= 1_000_000 for v in bounds):
        raise ValueError('Enter finite travel coordinates within ±1,000,000 mm.')
    if bounds[0] >= bounds[1] or bounds[2] >= bounds[3]:
        raise ValueError('Each minimum must be smaller than its maximum.')
    return tuple(float(v) for v in bounds)


@dataclass
class State:
    connected: bool = False
    compatible: bool = False
    initialized: bool = False
    servo_open: bool = False
    moving: bool = False
    armed: bool = False
    x: float = 0.0
    y: float = 0.0
    bed_x: float = 1500.0
    bed_y: float = 1500.0
    min_x: float = 0.0
    max_x: float = 1500.0
    min_y: float = 0.0
    max_y: float = 1500.0
    steps_per_mm: float = 80.0
    motor_rate: float = 25000.0
    blocked: int = 0
    limits_enabled: bool = True
    override_until: float = 0.0
    command_x: float = 0.0
    command_y: float = 0.0
    message: str = 'Connect the controller to begin.'


class Controller:
    HEARTBEAT = 0.10
    INPUT_TIMEOUT = 0.25
    FEEDBACK_TIMEOUT = 1.25

    def __init__(self, clock, send):
        self.clock, self.send = clock, send
        self.bounds = (0.0, 1500.0, 0.0, 1500.0)
        self.drive = DriveMapping()
        self.state = State()
        self.keys = set()
        self.mode = 'Keyboard'
        self.speed = 3.0
        self.hand_target = None
        self.hand_seen = -math.inf
        self.hand_open = False
        self._unclear_since = None
        self._reference_pending = None
        self._reference_confirmed = False
        self._config_queue = []
        self._config_pending = None
        self._config_at = 0.0
        self._connected_at = self._last_feedback = 0.0
        self._last_query = self._last_velocity = -math.inf
        self._last_vector = (0.0, 0.0)
        self._servo_settle_until = 0.0
        self._servo_target = None
        self.motion_space = 'Free'
        self.grid = FlowerGrid()
        self.grid_keyboard_mode = 'Continuous cursor'
        self.supports_grid_targets = False
        self.grid_cursor = self.grid_target = self.grid_selection = None
        self.grid_status = ''
        self._grid_tick_at = self.clock()
        self._grid_previous_keys = set()
        self._grid_presses = []
        self._grid_cursor_press_pending = False
        self._last_point = None

    def _show_bounds(self, bounds):
        s = self.state
        s.min_x, s.max_x, s.min_y, s.max_y = bounds
        s.bed_x, s.bed_y = s.max_x - s.min_x, s.max_y - s.min_y

    def connect(self):
        self.supports_grid_targets = False
        self.state = State(connected=True, message='Waiting for controller…')
        self._show_bounds(self.bounds)
        self._reference_pending = None
        self._reference_confirmed = False
        self._config_queue = []
        self._config_pending = None
        self.clear_input()
        self._connected_at = self._last_feedback = self.clock()
        self._last_query = self._last_velocity = -math.inf
        self._last_vector = (0.0, 0.0)
        self._servo_target = None
        self._servo_settle_until = 0.0

    def clear_input(self):
        self.keys.clear()
        self.hand_target = None
        self.hand_seen = -math.inf
        self.hand_open = False
        self._unclear_since = None
        self.state.command_x = self.state.command_y = 0.0
        self.grid_cursor = self.grid_target = self.grid_selection = None
        self.grid_status = ''
        self._grid_tick_at = self.clock()
        self._grid_previous_keys = set()
        self._grid_presses = []
        self._grid_cursor_press_pending = False
        self._last_point = None

    def stop(self, message='Stopped. Enable motion to resume.', close=False):
        self.state.armed = False
        self.clear_input()
        self._last_vector = (0.0, 0.0)
        if self.state.connected:
            self.send('S')
            if close:
                self._servo_target = False
                self._servo_settle_until = 0.0
                self.send('L')
        self.state.message = message

    def disconnect(self):
        self.supports_grid_targets = False
        self.state = State(message='Disconnected. Reconnect and set a new startup reference.')
        self._show_bounds(self.bounds)
        self.clear_input()
        self._reference_pending = None
        self._reference_confirmed = False
        self._config_pending = None
        self._config_queue = []
        self._servo_target = None
        self._servo_settle_until = 0.0

    def _next_config(self):
        self._config_pending = None
        if self._config_queue:
            command = self._config_queue.pop(0)
            self._config_pending = command.split()[0]
            self._config_at = self.clock()
            self.send(command)

    def configure(self, bounds, drive):
        bounds = validate_bounds(bounds)
        if not isinstance(drive, DriveMapping) or drive.mode not in (0, 1):
            raise ValueError('Choose CoreXY or independent X/Y motor layout.')
        if self._config_pending:
            raise ValueError('Waiting for the controller to confirm the previous settings.')
        changed = self.drive != drive
        self.stop('Applying machine settings. Enable motion again when ready.', close=True)
        self.bounds, self.drive = bounds, drive
        if changed:
            self.state.initialized = False
            self._reference_confirmed = False
            self.state.message = 'Axis mapping changed. Confirm the physical position again.'
        if self.state.compatible:
            self._config_queue = ['BOUNDS ' + ' '.join(f'{v:.3f}' for v in bounds), drive.command()]
            self._next_config()
        else:
            self._show_bounds(bounds)

    def set_mode(self, mode):
        if mode not in ('Keyboard', 'Hand tracking'):
            raise ValueError('Unknown control mode')
        self.stop('Mode changed. Enable motion when ready.')
        self.mode = mode

    def configure_grid(self, grid, motion_space=None):
        if not isinstance(grid, FlowerGrid):
            raise ValueError('Enter valid flower grid dimensions and spacing.')
        space = self.motion_space if motion_space is None else motion_space
        if space not in ('Free', 'Flower grid'):
            raise ValueError('Choose Free or Flower grid motion.')
        if grid != self.grid or space != self.motion_space:
            self.stop('Flower grid changed. Enable motion again when ready.')
            self.grid, self.motion_space = grid, space

    def set_motion_space(self, space):
        self.configure_grid(self.grid, space)

    def set_grid_keyboard_mode(self, mode):
        if mode not in ('Continuous cursor', 'One flower per press'):
            raise ValueError('Choose Continuous cursor or One flower per press.')
        if mode != self.grid_keyboard_mode:
            self.stop('Grid keyboard style changed. Enable motion again when ready.')
            self.grid_keyboard_mode = mode

    def set_jog_key(self, key, down):
        """Retain short physical press edges even between control timer ticks."""
        if key not in ('w', 'a', 's', 'd'):
            return
        if not down:
            self.keys.discard(key)
            return
        if self.mode != 'Keyboard' or not self.state.armed:
            return
        if key not in self.keys:
            if self.motion_space == 'Flower grid':
                self._grid_cursor_press_pending = True
            if self.motion_space == 'Flower grid' and self.grid_keyboard_mode == 'One flower per press':
                self._grid_presses.append(key)
            self.keys.add(key)

    def _grid_bounds(self):
        s = self.state
        return (s.min_x, s.max_x, s.min_y, s.max_y) if s.limits_enabled else None

    def initialize(self, x, y):
        s = self.state
        if not (s.connected and s.compatible) or s.armed or s.moving or self._config_pending:
            raise ValueError('Connect, wait for settings, and disable axis motion before setting a reference.')
        if self._reference_pending is not None:
            raise ValueError('Waiting for the controller to confirm the reference.')
        if not all(math.isfinite(v) and abs(v) <= 1_000_000 for v in (x, y)):
            raise ValueError('Enter finite measured coordinates within ±1,000,000 mm.')
        self.clear_input()
        self._reference_confirmed = False
        s.initialized = False
        self._reference_pending = self.clock()
        self.send(f'INIT {x:.3f} {y:.3f}')
        s.message = 'Confirming measured startup position…'

    def arm(self):
        s = self.state
        if not (s.connected and s.compatible and s.initialized) or self._config_pending:
            raise ValueError('Connect, apply settings, and confirm the physical startup position first.')
        if s.armed:
            return
        if self.clock() - self._last_feedback > self.FEEDBACK_TIMEOUT:
            raise ValueError('Wait for fresh controller status before enabling motion.')
        if self.mode == 'Hand tracking' and not (self.hand_target is not None and self.hand_open and self.clock() - self.hand_seen < self.INPUT_TIMEOUT):
            raise ValueError('Start the camera, calibrate, and show an open palm first.')
        if self.motion_space == 'Flower grid':
            if not self.supports_grid_targets:
                raise ValueError('Flower grid requires updated firmware: upload firmware/Ripple_Velocity/Ripple_Velocity.ino (CAPS GRID_TARGET). Free motion still works with protocol 4.')
            if self.grid.nearest((s.x, s.y), self._grid_bounds()) is None:
                raise ValueError('No flowers are inside the machine travel bounds. Edit the grid or machine bounds.')
        self.keys.clear()
        self._grid_previous_keys = set()
        self._grid_presses = []
        self._grid_cursor_press_pending = False
        self.grid_cursor = (s.x, s.y) if self.motion_space == 'Flower grid' else None
        self.grid_target = self.grid_selection = None
        self._last_point = None
        self._grid_tick_at = self.clock()
        self._last_velocity = -math.inf
        s.armed = True
        s.message = 'Motion enabled. Hold WASD to move; E controls the servo independently.'

    @property
    def servo_requested_open(self):
        return self.state.servo_open if self._servo_target is None else self._servo_target

    def set_servo(self, opened):
        """Explicit manual servo action; enabling motion never calls this."""
        s = self.state
        if not (s.connected and s.compatible):
            raise ValueError('Connect the controller before controlling the servo.')
        if opened:
            if self._config_pending or self.clock() - self._last_feedback > self.FEEDBACK_TIMEOUT:
                raise ValueError('Wait for fresh controller status and completed settings before opening the servo.')
            if self.servo_requested_open:
                return
            self._servo_target = True
            self._servo_settle_until = self.clock() + 0.65
            self.send('H')
            s.message = 'Opening servo. Axis control is unchanged.'
        else:
            self._servo_target = False
            self._servo_settle_until = self.clock() + 0.65
            self.send('L')
            s.message = 'Closing servo. Axis control is unchanged.'

    def toggle_servo(self):
        self.set_servo(not self.servo_requested_open)

    def override_limits(self, seconds):
        if not self.state.compatible or self._config_pending:
            raise ValueError('Connect to protocol-4 firmware and wait for settings first.')
        if not math.isfinite(seconds) or not 1 <= seconds <= 600:
            raise ValueError('Choose an override duration between 1 and 600 seconds.')
        self.stop('Requesting temporary travel-limit override…', close=True)
        self.send(f'LIMITS OFF {int(seconds * 1000)}')

    def restore_limits(self):
        if not self.state.compatible:
            raise ValueError('Connect the controller first.')
        self.stop('Restoring travel limits. Enable motion to resume.', close=True)
        self.send('LIMITS ON')

    def update_hand(self, target, open_palm, captured_at=None):
        self.hand_seen = self.clock() if captured_at is None else captured_at
        if open_palm:
            self._unclear_since = None
            self.hand_open = True
            self.hand_target = target
        else:
            if self._unclear_since is None:
                self._unclear_since = self.hand_seen
            if self.hand_seen - self._unclear_since >= 0.15:
                self.hand_open = False
                if self.state.armed:
                    self.stop('Hand closed or unclear. Show an open palm, then enable motion.', close=True)

    def handle_line(self, line):
        fields = line.split()
        if not fields:
            return
        s = self.state
        try:
            if fields[0] == 'READY':
                if len(fields) != 6 or fields[1] != '4':
                    s.compatible = False
                    raise ValueError('Firmware update required: upload firmware/Ripple_Velocity/Ripple_Velocity.ino (protocol 4: independent servo).')
                calibration = tuple(map(float, fields[2:]))
                if not all(math.isfinite(v) and v > 0 for v in calibration):
                    raise ValueError('Invalid controller calibration.')
                s.steps_per_mm, s.motor_rate = calibration[:2]
                s.compatible = True
                self.supports_grid_targets = False
                s.armed = s.initialized = False
                s.limits_enabled = True
                s.override_until = 0
                self._reference_confirmed = False
                self._reference_pending = None
                self._config_pending = None
                self.clear_input()
                self.send('RESET')
                self.configure(self.bounds, self.drive)
                s.message = 'Confirm the payload’s measured startup position; (0, 0) only if it is at home.'
                self._last_feedback = self.clock()
            elif fields[0] == 'CAPS' and s.compatible:
                self.supports_grid_targets = 'GRID_TARGET' in fields[1:]
            elif fields[0] == 'STATE' and s.compatible:
                if len(fields) != 7 or any(fields[i] not in ('0', '1') for i in (1, 2, 5)):
                    raise ValueError('Invalid controller state.')
                x, y = map(float, fields[3:5])
                blocked = int(fields[6])
                if not (math.isfinite(x) and math.isfinite(y) and 0 <= blocked <= 15):
                    raise ValueError('Invalid controller position or limit status.')
                was_initialized = s.initialized
                s.x, s.y, s.blocked = x, y, blocked
                s.servo_open, s.moving = fields[2] == '1', fields[5] == '1'
                s.initialized = fields[1] == '1' and self._reference_confirmed
                self._last_feedback = self.clock()
                if fields[1] == '0':
                    self._reference_confirmed = False
                    if s.armed:
                        self.stop('Controller reference cleared. Confirm the physical startup position again.', close=True)
                if s.initialized and not was_initialized and not s.armed:
                    s.message = 'Position referenced. Choose a mode and enable motion.'
            elif fields[0] == 'BOUNDS' and s.compatible:
                self._show_bounds(validate_bounds(tuple(map(float, fields[1:]))))
            elif fields[0] == 'MAP' and s.compatible:
                if len(fields) != 5 or any(v not in ('0', '1') for v in fields[1:]):
                    raise ValueError('Invalid axis mapping response.')
            elif fields[0] == 'LIMITS' and s.compatible:
                if len(fields) != 3 or fields[1] not in ('0', '1'):
                    raise ValueError('Invalid limit status.')
                remaining = int(fields[2])
                if not 0 <= remaining <= 600000:
                    raise ValueError('Invalid override duration.')
                s.limits_enabled = fields[1] == '1'
                s.override_until = self.clock() + remaining / 1000 if not s.limits_enabled else 0
            elif fields[0] == 'OK':
                if fields[1:] == ['INIT'] and self._reference_pending is not None:
                    self._reference_confirmed = True
                    self._reference_pending = None
                elif len(fields) == 2 and fields[1] == self._config_pending:
                    self._next_config()
            elif fields[0] in ('ERR', 'EVENT'):
                self._reference_pending = None
                self._config_pending = None
                self._config_queue = []
                self.stop('Controller: ' + ' '.join(fields[1:]).replace('_', ' ').lower(), close=True)
        except (ValueError, OverflowError) as exc:
            self.stop(str(exc), close=True)
            s.initialized = False
            self._reference_confirmed = False

    def limit_description(self):
        s = self.state
        if not s.limits_enabled:
            return f'TRAVEL LIMITS OFF · {max(0, math.ceil(s.override_until - self.clock()))} s remaining'
        return f'Travel limits ON · X {s.min_x:g} to {s.max_x:g} · Y {s.min_y:g} to {s.max_y:g} mm'

    def blocked_description(self):
        names = [name for bit, name in ((1, 'X minimum (A)'), (2, 'X maximum (D)'), (4, 'Y minimum (S)'), (8, 'Y maximum (W)')) if self.state.blocked & bit]
        return 'Blocked outward: ' + ', '.join(names) + '. Move inward, edit bounds, or temporarily override limits.'

    def tick(self):
        s, now = self.state, self.clock()
        if not s.connected:
            return
        if not s.compatible:
            if now - self._connected_at > 6:
                s.message = 'No protocol-4 firmware response. Upload firmware/Ripple_Velocity/Ripple_Velocity.ino.'
                return
            if now - self._last_query >= 0.6:
                self.send('?')
                self._last_query = now
            return
        if now - self._last_feedback > self.FEEDBACK_TIMEOUT:
            self.stop('Controller feedback lost. Reconnect and initialize again.', close=True)
            s.compatible = s.initialized = False
            self._connected_at = now - 7
            return
        if self._config_pending and now - self._config_at > 2:
            self._config_pending = None
            self._config_queue = []
            self.stop('Machine settings confirmation timed out. Reconnect.', close=True)
            s.compatible = s.initialized = False
            self._connected_at = now - 7
            return
        if self._reference_pending is not None and now - self._reference_pending > 2:
            self._reference_pending = None
            self.stop('Reference confirmation timed out. Reconnect and try again.', close=True)
            s.initialized = False
        if not s.armed:
            return
        if not s.limits_enabled and now >= s.override_until:
            self.stop('Travel override expired. Limits restored; enable motion to resume.', close=True)
            self.send('LIMITS ON')
            return
        if self.mode == 'Hand tracking' and now - self.hand_seen > self.INPUT_TIMEOUT:
            self.stop('Camera/hand input lost. Enable motion to resume.', close=True)
            return
        if not math.isfinite(self.speed) or self.speed <= 0:
            self.stop('Enter a positive travel speed.', close=True)
            return
        if self.motion_space == 'Flower grid':
            self._tick_grid(now)
            return
        if self.mode == 'Keyboard':
            x, y = keyboard_vector(self.keys)
            vx, vy = x * self.speed, y * self.speed
        elif self.hand_target is not None and self.hand_open:
            dx, dy = self.hand_target[0] - s.x, self.hand_target[1] - s.y
            distance = math.hypot(dx, dy)
            speed = min(self.speed, distance * 2)
            vx, vy = (dx / distance * speed, dy / distance * speed) if distance > 0.25 else (0.0, 0.0)
        else:
            vx = vy = 0.0
        a, b = self.drive.motors(vx, vy)
        scale = max(1.0, max(abs(a), abs(b)) * s.steps_per_mm / s.motor_rate)
        vector = (round(vx / scale, 3), round(vy / scale, 3))
        s.command_x, s.command_y = vector
        if vector != self._last_vector or now - self._last_velocity >= self.HEARTBEAT:
            self.send(f'V {vector[0]:.3f} {vector[1]:.3f}')
            self._last_velocity, self._last_vector = now, vector
        s.message = self.blocked_description() if s.blocked else ('Motion enabled · hold WASD to move' if self.mode == 'Keyboard' else 'Following calibrated hand target')

    def _tick_grid(self, now):
        s = self.state
        bounds = self._grid_bounds()
        if not self.supports_grid_targets:
            self.stop('Flower grid capability lost. Upload the updated firmware and reconnect.', close=True)
            return
        if self.grid.index_ranges(bounds) is None:
            self.stop('No flowers inside active machine bounds. Edit grid or bounds.', close=True)
            return
        dt = min(0.1, max(0.0, now - self._grid_tick_at))
        self._grid_tick_at = now
        selected = None
        if self.mode == 'Hand tracking':
            if self.hand_target is not None and self.hand_open:
                self.grid_cursor = self.hand_target
                selected = self.grid.nearest(self.grid_cursor, bounds)
        elif self.grid_keyboard_mode == 'Continuous cursor':
            dx, dy = keyboard_vector(self.keys)
            if dx or dy or self._grid_cursor_press_pending:
                cursor = self.grid.clamp_cursor(self.grid_cursor or (s.x, s.y), bounds)
                self.grid_cursor = self.grid.clamp_cursor((cursor[0] + dx * self.speed * dt,
                                                          cursor[1] + dy * self.speed * dt), bounds)
                selected = self.grid.nearest(self.grid_cursor, bounds)
            self._grid_cursor_press_pending = False
            # Key release leaves the last selected flower active until arrival.
        else:
            pressed = list(self._grid_presses)
            pressed.extend(sorted(self.keys - self._grid_previous_keys - set(pressed)))
            self._grid_presses.clear()
            for key in pressed:
                origin = self.grid_selection or self.grid.nearest((s.x, s.y), bounds)
                # A non-grid reference is valid. First press enters the nearest
                # flower; subsequent presses move one flower in that direction.
                if self.grid_selection is None and math.dist((s.x, s.y), origin.position) > max(0.02, 1 / s.steps_per_mm):
                    selected = origin
                else:
                    r0, r1, c0, c1 = self.grid.index_ranges(bounds)
                    row = max(r0 + 1, min(r1 + 1, origin.row + int(key == 'w') - int(key == 's')))
                    col = max(c0 + 1, min(c1 + 1, origin.column + int(key == 'd') - int(key == 'a')))
                    selected = self.grid.point(row, col)
                self.grid_selection = selected
                self.grid_cursor = selected.position
        self._grid_previous_keys = set(self.keys)
        if selected is not None:
            self.grid_selection = selected
            self.grid_target = selected.position
        if self.grid_target is None:
            self.grid_status = 'Grid ready. Press WASD to select a flower; startup position is unchanged.'
            if now - self._last_velocity >= self.HEARTBEAT:
                self.send('V 0.000 0.000')
                self._last_velocity = now
            s.message = self.grid_status
            return
        target = (*self.grid_target, self.speed)
        # Dense grids or hand jitter can change selection at 50 Hz. Send only
        # the latest goal at the 10 Hz heartbeat, keeping 9600-baud queues short
        # so STOP cannot sit behind a history of obsolete destinations.
        if self._last_point is None or now - self._last_velocity >= self.HEARTBEAT:
            self.send('P ' + ' '.join(f'{value:.3f}' for value in target))
            self._last_point = target
            self._last_velocity = now
        dx, dy = self.grid_target[0] - s.x, self.grid_target[1] - s.y
        distance = math.hypot(dx, dy)
        if distance > max(0.02, 1 / s.steps_per_mm):
            s.command_x, s.command_y = dx / distance * self.speed, dy / distance * self.speed
            action = 'Moving to'
        else:
            s.command_x = s.command_y = 0.0
            action = 'At'
        flower = self.grid_selection
        self.grid_status = f'{action} flower row {flower.row}, column {flower.column} · X {flower.x:g}, Y {flower.y:g} mm'
        s.message = self.blocked_description() if s.blocked else self.grid_status
