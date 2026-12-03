"""Synthetic protocol-4 transport. Does not import or enumerate device libraries."""
import math
from gantry_control import DriveMapping


class DemoTransport:
    def __init__(self, clock):
        self.clock = clock
        self.x = self.y = self.vx = self.vy = 0.0
        self.initialized = self.open = False
        self.bounds = (0.0, 1500.0, 0.0, 1500.0)
        self.drive = DriveMapping()
        self.limits_enabled = True
        self.override_until = 0.0
        self.blocked = 0
        self._last = self._last_velocity = clock()
        self._last_report = -math.inf
        self._out = bytearray()
        self.is_open = True
        self.point_target = None
        self.point_speed = 0.0
        self._last_point_command = None

    def cancel_point(self):
        self.point_target = None
        self._last_point_command = None

    def point_velocity(self):
        if self.point_target is None:
            return
        dx, dy = self.point_target[0] - self.x, self.point_target[1] - self.y
        distance = math.hypot(dx, dy)
        if distance < 1e-9:
            self.vx = self.vy = 0.0
        else:
            self.vx, self.vy = dx / distance * self.point_speed, dy / distance * self.point_speed

    def emit(self, text):
        self._out.extend((text + '\n').encode())

    def allowed_velocity(self):
        vx, vy = self.vx, self.vy
        self.blocked = 0
        if self.limits_enabled:
            if self.x <= self.bounds[0] and vx < 0: vx = 0; self.blocked |= 1
            if self.x >= self.bounds[1] and vx > 0: vx = 0; self.blocked |= 2
            if self.y <= self.bounds[2] and vy < 0: vy = 0; self.blocked |= 4
            if self.y >= self.bounds[3] and vy > 0: vy = 0; self.blocked |= 8
        return vx, vy

    def state(self):
        vx, vy = self.allowed_velocity()
        self.emit(f'STATE {int(self.initialized)} {int(self.open)} {self.x:.3f} {self.y:.3f} {int(bool(vx or vy))} {self.blocked}')

    def report_limits(self):
        remaining = max(0, int((self.override_until - self.clock()) * 1000)) if not self.limits_enabled else 0
        self.emit(f'LIMITS {int(self.limits_enabled)} {remaining}')

    def advance(self):
        now = self.clock()
        dt, self._last = now - self._last, now
        if not self.limits_enabled and now >= self.override_until:
            self.limits_enabled = True
            self.vx = self.vy = 0.0
            self.cancel_point()
            self.emit('EVENT OVERRIDE_EXPIRED'); self.report_limits()
        if (self.vx or self.vy) and now - self._last_velocity >= 0.4:
            self.vx = self.vy = 0.0
            self.cancel_point()
            self.emit('EVENT WATCHDOG')
        vx, vy = self.allowed_velocity()
        next_x, next_y = self.x + vx * dt, self.y + vy * dt
        if self.point_target is not None and math.hypot(vx, vy) * dt >= math.dist((self.x, self.y), self.point_target):
            next_x, next_y = self.point_target
        if self.limits_enabled:
            if vx < 0 and self.x >= self.bounds[0]: next_x = max(self.bounds[0], next_x)
            if vx > 0 and self.x <= self.bounds[1]: next_x = min(self.bounds[1], next_x)
            if vy < 0 and self.y >= self.bounds[2]: next_y = max(self.bounds[2], next_y)
            if vy > 0 and self.y <= self.bounds[3]: next_y = min(self.bounds[3], next_y)
        self.x, self.y = next_x, next_y
        if self.point_target is not None:
            self.point_velocity()
        if now - self._last_report >= 0.2:
            self.state(); self.report_limits()
            self._last_report = now

    def write(self, data):
        for command in data.decode().splitlines():
            if command == '?':
                self.emit('READY 4 80.0000 25000.0 1500.000 1500.000'); self.emit('CAPS GRID_TARGET'); self.state()
            elif command == 'L':
                self.open = False; self.state()
            elif command in ('S', 'RESET'):
                self.cancel_point()
                self.vx = self.vy = 0.0
                if command != 'S': self.open = False
                if command == 'RESET':
                    self.initialized = False; self.limits_enabled = True; self.report_limits()
                self.state()
            elif command == 'H':
                self.open = True; self.state()
            elif command.startswith('BOUNDS '):
                self.cancel_point()
                self.vx = self.vy = 0.0
                self.bounds = tuple(map(float, command.split()[1:]))
                self.emit('OK BOUNDS'); self.emit(command)
            elif command.startswith('MAP '):
                self.cancel_point()
                self.vx = self.vy = 0.0
                mode, swap, ix, iy = map(int, command.split()[1:])
                mapping = DriveMapping(mode, bool(swap), bool(ix), bool(iy))
                if mapping != self.drive:
                    self.initialized = False
                self.drive = mapping
                self.emit('OK MAP'); self.emit(command); self.state()
            elif command == 'LIMITS ON':
                self.cancel_point()
                self.vx = self.vy = 0.0; self.limits_enabled = True; self.report_limits(); self.state()
            elif command.startswith('LIMITS OFF '):
                self.cancel_point()
                self.vx = self.vy = 0.0; self.limits_enabled = False
                self.override_until = self.clock() + int(command.split()[2]) / 1000
                self.report_limits(); self.state()
            elif command.startswith('INIT '):
                self.cancel_point()
                self.x, self.y = map(float, command.split()[1:])
                self.initialized = True; self.emit('OK INIT'); self.state()
            elif command.startswith('P '):
                try:
                    x, y, speed = map(float, command.split()[1:])
                    if not all(math.isfinite(v) and abs(v) <= 1_000_000 for v in (x, y, speed)) or speed <= 0:
                        raise ValueError('TARGET')
                    if not self.initialized:
                        raise ValueError('NOT_INITIALIZED')
                    if self.limits_enabled and not (self.bounds[0] <= x <= self.bounds[1] and self.bounds[2] <= y <= self.bounds[3]):
                        raise ValueError('TARGET_BOUNDS')
                    if command != self._last_point_command:
                        self.point_target, self.point_speed = (x, y), speed
                        self.point_velocity()
                        a, b = self.drive.motors(self.vx, self.vy)
                        scale = max(1.0, max(abs(a), abs(b)) * 80 / 25000)
                        self.point_speed /= scale
                        self.point_velocity()
                        self._last_point_command = command
                    self._last_velocity = self.clock()
                except ValueError as exc:
                    self.cancel_point()
                    self.vx = self.vy = 0.0
                    self.emit('ERR ' + str(exc))
            elif command.startswith('V '):
                self.cancel_point()
                if self.initialized:
                    self.vx, self.vy = map(float, command.split()[1:])
                    a, b = self.drive.motors(self.vx, self.vy)
                    scale = max(1.0, max(abs(a), abs(b)) * 80 / 25000)
                    self.vx /= scale; self.vy /= scale
                    self._last_velocity = self.clock()
        return len(data)

    @property
    def in_waiting(self):
        return len(self._out)

    def read(self, count):
        data = bytes(self._out[:count]); del self._out[:count]
        return data

    def close(self):
        self.is_open = False
