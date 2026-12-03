// Executes the compiled Uno P-command implementation; no real device access.
const fs = require('node:fs');
const avr = require(process.env.RIPPLE_AVR8JS || 'avr8js');
const hz = 16000000;
function loadHex(filename) {
  const bytes = new Uint8Array(32768);
  for (const line of fs.readFileSync(filename, 'utf8').trim().split(/\r?\n/)) {
    const record = Buffer.from(line.slice(1), 'hex');
    if ([...record].reduce((a, b) => (a + b) & 255, 0)) throw new Error('Bad HEX checksum');
    if (record[3] === 0) bytes.set(record.subarray(4, 4 + record[0]), (record[1] << 8) | record[2]);
  }
  return new Uint16Array(bytes.buffer);
}
function pointStream(start, end, text) {
  const result = [];
  for (let t = start; t < end - 1e-8; t += .1) result.push([t, text]);
  return result;
}
function simulate(name, commands, until, reference) {
  const cpu = new avr.CPU(loadHex(process.argv[2]), 2048);
  const portD = new avr.AVRIOPort(cpu, avr.portDConfig);
  new avr.AVRIOPort(cpu, avr.portBConfig);
  new avr.AVRIOPort(cpu, avr.portCConfig);
  new avr.AVRTimer(cpu, avr.timer0Config);
  new avr.AVRTimer(cpu, avr.timer1Config);
  new avr.AVRTimer(cpu, avr.timer2Config);
  const uart = new avr.AVRUSART(cpu, avr.usart0Config, hz);
  const lines = [], pulses = [];
  let a = 0, b = 0;
  uart.onLineTransmit = line => lines.push({t: cpu.cycles / hz, line: line.trim()});
  portD.addListener((value, old) => {
    const t = cpu.cycles / hz;
    if ((old & 4) && !(value & 4)) { a += (value & 32) ? 1 : -1; pulses.push(t); }
    if ((old & 8) && !(value & 8)) { b += (value & 64) ? 1 : -1; pulses.push(t); }
  });
  let nextByte = 0;
  for (const [requested, text] of commands.sort((a, b) => a[0] - b[0])) {
    const start = Math.max(requested, nextByte);
    nextByte = start + (text.length + 1) * 10 / 9600;
    for (const [i, byte] of Buffer.from(text + '\n').entries()) {
      cpu.addClockEvent(() => {
        if (uart.writeByte(byte, true) === false) throw new Error('Virtual UART not ready');
      }, Math.round((start + i * 10 / 9600) * hz));
    }
  }
  while (cpu.cycles < until * hz) { avr.avrInstruction(cpu); cpu.tick(); }
  if (!lines.some(x => x.line === 'CAPS GRID_TARGET')) throw new Error('Grid capability missing');
  return {name, motor_steps: [a, b], endpoint_xy_mm: [reference[0] + (a + b) / 160,
    reference[1] + (a - b) / 160], last_pulse_s: pulses.at(-1) ?? null,
    pulse_count: pulses.length, statuses: lines.filter(x => x.line.startsWith('STATE')).slice(-3),
    errors: lines.filter(x => /^(ERR|EVENT)/.test(x.line))};
}
function requireEndpoint(result, x, y, tolerance = 1e-7) {
  if (Math.hypot(result.endpoint_xy_mm[0] - x, result.endpoint_xy_mm[1] - y) > tolerance)
    throw new Error(`${result.name}: endpoint ${result.endpoint_xy_mm} != ${x},${y}`);
  if (result.errors.length) throw new Error(`${result.name}: ${JSON.stringify(result.errors)}`);
  if (!result.statuses.length || result.statuses.at(-1).line.split(' ')[5] !== '0')
    throw new Error(`${result.name}: final state moving`);
}
const rows = [];
// Negative staging -> origin -> boundary flower -> origin, with repeat refresh.
let r = simulate('staging_and_boundary_endpoints', [[.1, 'RESET'], [.2, 'INIT -10 -10'],
  ...pointStream(.5, 1.3, 'P 0 0 40'), [.65, 'H'], [.75, 'L'],
  [1.35, 'BOUNDS 0 10 0 10'], ...pointStream(1.5, 2.2, 'P 10 0 40'),
  ...pointStream(2.3, 3.1, 'P 0 0 40')], 3.3, [-10, -10]);
requireEndpoint(r, 0, 0);
if (r.motor_steps[0] !== 1600 || r.motor_steps[1] !== 0) throw new Error('Staging motor counts wrong');
rows.push(r);
// Boundary pulse synchronization under actual AVR float/lround arithmetic.
r = simulate('corner_after_unequal_motor_ratio', [[.1, 'RESET'], [.15, 'BOUNDS 0 10 0 10'],
  [.2, 'INIT 0.5 0.5'], ...pointStream(.5, 1.0, 'P 4 3 20'),
  ...pointStream(1.1, 1.9, 'P 0 0 20')], 2.1, [.5, .5]);
requireEndpoint(r, 0, 0);
rows.push(r);
// Quantization chooses an in-bounds neighbour instead of rounding outside.
r = simulate('arbitrary_reference_quantization', [[.1, 'RESET'], [.15, 'BOUNDS 0 1 0 1'],
  [.2, 'INIT -0.003 -0.003'], ...pointStream(.5, 1.2, 'P 0 0 1')], 1.4, [-.003, -.003]);
requireEndpoint(r, .00325, .00325);
rows.push(r);
// Replacement goal must win over an unfinished older point.
r = simulate('replacement_discards_old_endpoint', [[.1, 'RESET'], [.15, 'BOUNDS 0 10 0 10'],
  [.2, 'INIT 0 0'], [.5, 'P 10 0 40'], ...pointStream(.6, 1.4, 'P 0 5 40')], 1.6, [0, 0]);
requireEndpoint(r, 0, 5);
rows.push(r);
// Point moves retain the same watchdog and immediate explicit-stop behavior.
r = simulate('point_watchdog', [[.1, 'RESET'], [.2, 'INIT 0 0'], [.5, 'P 100 0 40']], 1.3, [0, 0]);
if (!r.errors.some(x => x.line === 'EVENT WATCHDOG') || r.last_pulse_s > 1.0)
  throw new Error('Point watchdog did not stop');
rows.push(r);
r = simulate('explicit_stop_cancels_point', [[.1, 'RESET'], [.2, 'INIT 0 0'], [.5, 'P 100 0 40'], [.7, 'S']], 1.2, [0, 0]);
if (r.errors.length || r.last_pulse_s > .75) throw new Error('Point STOP did not cancel');
rows.push(r);
console.log(JSON.stringify({protocol: 4, capability: 'GRID_TARGET',
  method: 'Actual compiled Uno CPU/timer/UART/GPIO simulation; no physical devices.', cases: rows}));
