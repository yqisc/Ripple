"""Observe existing motion messages only. Never send commands or open devices."""
from collections import deque
import math


class MotionDiagnostics:
    WINDOW = 1.0
    FRESH = .75

    def __init__(self, clock):
        self.clock = clock
        self.reset()

    def reset(self):
        self.samples = deque(maxlen=16)
        self.trace = deque(maxlen=40)
        self.events = deque(maxlen=64)
        self.command = (0.0, 0.0)
        self.identification = None
        self.last_motion = None
        self.last_velocity_at = None
        self.velocity_refreshes = 0
        self.point_command = None
        self.point_refreshes = 0

    def event(self, detail, origin='UI'):
        self.events.append((self.clock(), origin, detail[:180]))

    def sent(self, line):
        fields = line.split()
        if not fields:
            return
        if fields[0] == 'P' and len(fields) == 4:
            try:
                point = tuple(map(float, fields[1:]))
                if all(math.isfinite(v) for v in point) and point[2] > 0:
                    if point != self.point_command:
                        self.trace.append((self.clock(), 'TX', line))
                        self.event(line, 'TX')
                        self.samples.clear()
                        self.last_motion = None
                    self.point_command = point
                    self.command = (0.0, 0.0)
                    self.last_velocity_at = self.clock()
                    self.point_refreshes += 1
                    return
            except ValueError:
                pass
        if fields[0] == 'V' and len(fields) == 3:
            try:
                values = tuple(map(float, fields[1:]))
                if all(math.isfinite(v) for v in values):
                    changed = values != self.command
                    if changed or self.last_velocity_at is None:
                        self.trace.append((self.clock(), 'TX', line))
                    self.last_velocity_at = self.clock()
                    self.velocity_refreshes += 1
                    if changed and math.hypot(*values) > 0:
                        # Measure this jog, excluding idle time and earlier axes.
                        self.samples.clear()
                        self.last_motion = None
                    self.command = values
                    self.point_command = None
                    return
            except ValueError:
                pass
        self.trace.append((self.clock(), 'TX', line))
        self.event(line, 'TX')
        if fields[0] in ('S', 'RESET'):
            self.command = (0.0, 0.0)
            self.point_command = None

    def received(self, line):
        fields = line.split()
        if not fields:
            return
        if fields[0] in ('READY', 'STATE', 'ERR', 'EVENT', 'OK', 'MAP', 'BOUNDS', 'LIMITS', 'CAPS'):
            self.trace.append((self.clock(), 'RX', line[:180]))
        if fields[0] in ('READY', 'ERR', 'EVENT'):
            self.event(line, 'RX')
        if fields[0] == 'READY':
            self.identification = line
            self.samples.clear()
            self.last_motion = None
        elif fields[:2] == ['OK', 'INIT']:
            self.samples.clear()
            self.last_motion = None
        elif fields[0] == 'STATE':
            try:
                if len(fields) != 7 or any(fields[i] not in ('0', '1') for i in (1, 2, 5)):
                    return
                x, y = map(float, fields[3:5])
                if not all(math.isfinite(v) and abs(v) <= 1_000_000 for v in (x, y)):
                    return
                if fields[1] == '0':
                    self.samples.clear()
                    self.last_motion = None
                    return
                now = self.clock()
                sample = (now, x, y, fields[5] == '1')
                # Several startup replies can arrive in the same UI iteration.
                if self.samples and now == self.samples[-1][0]:
                    self.samples[-1] = sample
                else:
                    self.samples.append(sample)
                estimate = self.estimate()
                if fields[5] == '1' and (math.hypot(*self.command) > 0 or self.point_command) and estimate is not None:
                    self.last_motion = dict(estimate, t=now, command_xy=list(self.command),
                                            commanded_speed=self.point_command[2] if self.point_command else math.hypot(*self.command))
            except (ValueError, OverflowError):
                return

    def estimate(self):
        if not self.samples or self.clock() - self.samples[-1][0] > self.FRESH:
            return None
        if not self.samples[-1][3]:
            return {'speed': 0.0, 'vx': 0.0, 'vy': 0.0, 'window_s': 0.0}
        newest = self.samples[-1]
        samples = [s for s in self.samples if newest[0] - s[0] <= self.WINDOW + 1e-8]
        if len(samples) < 2 or samples[-1][0] - samples[0][0] < .15:
            return None
        seconds = newest[0] - samples[0][0]
        path = sum(math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(samples, samples[1:]))
        return {'speed': path / seconds, 'vx': (newest[1]-samples[0][1]) / seconds,
                'vy': (newest[2]-samples[0][2]) / seconds, 'window_s': seconds}

    def display_text(self):
        estimate = self.estimate()
        if self.point_command is not None:
            x, y, speed = self.point_command
            feedback = 'waiting for feedback' if estimate is None else f"controller estimate {estimate['speed']:.1f} mm/s"
            return f'Flower target X {x:g}, Y {y:g} mm · requested {speed:g} mm/s · {feedback}'
        if self.last_motion is not None and (estimate is None or estimate['speed'] == 0):
            age = max(0, self.clock() - self.last_motion['t'])
            return (f"Last jog · sent {self.last_motion['commanded_speed']:.1f} mm/s · "
                    f"controller estimate {self.last_motion['speed']:.1f} mm/s · {age:.0f}s ago")
        sent = math.hypot(*self.command)
        feedback = 'waiting for feedback' if estimate is None else f"controller estimate {estimate['speed']:.1f} mm/s"
        return f'Sent {sent:.1f} mm/s · {feedback}'

    def report(self, controller):
        now, state = self.clock(), controller.state
        last = None
        if self.last_motion is not None:
            last = {k: v for k, v in self.last_motion.items() if k != 't'}
            last['age_s'] = max(0, now-self.last_motion['t'])
        drive = controller.drive
        return {'diagnostics_version': 2,
                'measurement': 'Position-report estimate from emitted steps; not encoder or camera feedback.',
                'mode': controller.mode, 'speed_setting_mm_s': controller.speed,
                'status_message': state.message,
                'servo_open_reported': state.servo_open, 'servo_open_requested': controller.servo_requested_open,
                'held_jog_keys': sorted(controller.keys),
                'last_sent_velocity_xy_mm_s': list(self.command), 'controller_identification': self.identification,
                'firmware_build': 'Not reported by this firmware; source files do not prove what is flashed.',
                'controller_speed_estimate': self.estimate(), 'last_moving_sample': last,
                'steps_per_mm': state.steps_per_mm, 'advertised_motor_pulse_ceiling': state.motor_rate,
                'position_xy_mm': [state.x, state.y], 'referenced': state.initialized,
                'connected': state.connected, 'compatible': state.compatible, 'armed': state.armed,
                'moving': state.moving, 'blocked_mask': state.blocked, 'limits_enabled': state.limits_enabled,
                'drive': {'mode': drive.mode, 'swap': drive.swap, 'invert_x': drive.invert_x, 'invert_y': drive.invert_y},
                'bounds': [state.min_x, state.max_x, state.min_y, state.max_y],
                'feedback_age_s': max(0, now-self.samples[-1][0]) if self.samples else None,
                'velocity_refresh_age_s': max(0, now-self.last_velocity_at) if self.last_velocity_at is not None else None,
                'velocity_refreshes': self.velocity_refreshes,
                'motion_space': controller.motion_space,
                'flower_grid': {'rows': controller.grid.rows, 'columns': controller.grid.columns, 'spacing': controller.grid.spacing},
                'grid_keyboard_mode': controller.grid_keyboard_mode,
                'grid_input_cursor_xy_mm': controller.grid_cursor,
                'grid_target_xy_mm': controller.grid_target,
                'grid_target_supported': controller.supports_grid_targets,
                'last_sent_point_command': self.point_command,
                'point_refreshes': self.point_refreshes,
                'control_events': [{'age_s': max(0, now-t), 'origin': origin, 'detail': detail}
                                   for t, origin, detail in self.events],
                'recent_messages': [{'age_s': max(0, now-t), 'direction': direction, 'line': line}
                                    for t, direction, line in self.trace]}
