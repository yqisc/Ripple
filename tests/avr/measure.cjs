// Runs the actual Uno machine code on an isolated AVR CPU/peripheral simulator.
// No serial device, camera or physical GPIO is opened.
const fs = require('node:fs');
const avr = require(process.env.RIPPLE_AVR8JS || 'avr8js');
const filename = process.argv[2];
const checkRates = process.argv.includes('--assert');
const values = process.argv.slice(3).filter(x => x !== '--assert');
const speeds = values.length ? values.map(Number) : [5, 15, 50];
const results = [];
function loadHex(path) {
  const memory = new Uint8Array(32768);
  for (const line of fs.readFileSync(path, 'utf8').trim().split(/\r?\n/)) {
    const count = parseInt(line.slice(1, 3), 16);
    const address = parseInt(line.slice(3, 7), 16);
    const type = parseInt(line.slice(7, 9), 16);
    if (type === 0) for (let i = 0; i < count; i++) memory[address+i] = parseInt(line.slice(9+2*i, 11+2*i), 16);
  }
  return new Uint16Array(memory.buffer);
}
for (const speed of speeds) {
  const hz = 16000000;
  const cpu = new avr.CPU(loadHex(filename), 2048);
  const portD = new avr.AVRIOPort(cpu, avr.portDConfig);
  new avr.AVRIOPort(cpu, avr.portBConfig);
  new avr.AVRIOPort(cpu, avr.portCConfig);
  new avr.AVRTimer(cpu, avr.timer0Config);
  new avr.AVRTimer(cpu, avr.timer1Config);
  new avr.AVRTimer(cpu, avr.timer2Config);
  const uart = new avr.AVRUSART(cpu, avr.usart0Config, hz);
  const lines = [], pulses = [];
  uart.onLineTransmit = line => lines.push({time:cpu.cycles/hz, line:line.trim()});
  portD.addListener((value, old) => {
    if ((old & 4) && !(value & 4)) pulses.push(cpu.cycles/hz);
  });
  function command(time, text) {
    for (const [i, byte] of Buffer.from(text+'\n').entries()) {
      cpu.addClockEvent(() => {
        if (uart.writeByte(byte, true) === false) throw new Error('Virtual UART was not ready');
      }, Math.round((time+i*10/9600)*hz));
    }
  }
  command(.1, 'RESET');
  command(.2, 'INIT 100 100');
  command(.3, 'H');
  for (let t=.85; t<2.11; t+=.1) command(t, `V ${speed} 0`);
  while (cpu.cycles < 2.2*hz) { avr.avrInstruction(cpu); cpu.tick(); }
  const measured = pulses.filter(t => t>=1.0 && t<2.0);
  const gaps = measured.slice(1).map((t, i) => t-measured[i]).sort((a,b) => a-b);
  const stepRate = measured.length;
  const result = {firmware:filename, requested_mm_s:speed, expected_steps_s:speed*80,
    emitted_steps_s:stepRate, emitted_mm_s:stepRate/80, median_gap_us:Math.round(gaps[Math.floor(gaps.length/2)]*1e6),
    worst_gap_us:Math.round(gaps.at(-1)*1e6), states:lines.filter(x => x.line.startsWith('STATE')).slice(-2),
    errors:lines.filter(x => x.line.startsWith('ERR') || x.line.startsWith('EVENT'))};
  results.push(result);
  console.log(JSON.stringify(result));
  if (checkRates && (result.errors.length || stepRate < .9*speed*80 || stepRate > 1.01*speed*80)) throw new Error(`Pulse rate did not track the requested ${speed} mm/s`);
}

if (checkRates) {
  const slow = results.find(r => r.requested_mm_s === 15);
  const fast = results.find(r => r.requested_mm_s === 50);
  if (slow && fast && fast.emitted_steps_s/slow.emitted_steps_s < 3) throw new Error('Speed field changed without a corresponding pulse-rate increase');
}
