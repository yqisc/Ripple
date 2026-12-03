// Synthetic test only. Executes actual Uno machine code; opens no devices.
const fs = require('node:fs');
const path = require('node:path');
const avr = require(process.env.RIPPLE_AVR8JS || 'avr8js');
const mhz = 16000000;
function loadHex(file) {
  const bytes = new Uint8Array(32768);
  for (const line of fs.readFileSync(file, 'utf8').trim().split(/\r?\n/)) {
    const record = Buffer.from(line.slice(1), 'hex');
    if ([...record].reduce((a,b) => (a+b)&255, 0) !== 0) throw new Error('Bad HEX checksum');
    const address = (record[1]<<8) | record[2];
    if (record[3] === 0) bytes.set(record.subarray(4,4+record[0]),address);
  }
  return new Uint16Array(bytes.buffer);
}
function simulate(kind, commands, until=2.2) {
  const cpu = new avr.CPU(loadHex(process.argv[2]), 2048);
  const portD = new avr.AVRIOPort(cpu, avr.portDConfig);
  new avr.AVRIOPort(cpu, avr.portBConfig);
  new avr.AVRIOPort(cpu, avr.portCConfig);
  new avr.AVRTimer(cpu, avr.timer0Config);
  new avr.AVRTimer(cpu, avr.timer1Config);
  new avr.AVRTimer(cpu, avr.timer2Config);
  const uart = new avr.AVRUSART(cpu, avr.usart0Config, mhz);
  const pulsesA=[], pulsesB=[], lines=[];
  uart.onLineTransmit = line => lines.push({t:cpu.cycles/mhz,line:line.trim()});
  portD.addListener((value,old) => {
    const t = cpu.cycles/mhz;
    if ((old&4) && !(value&4)) pulsesA.push({t,sign:(value&32)?1:-1});
    if ((old&8) && !(value&8)) pulsesB.push({t,sign:(value&64)?1:-1});
  });
  let nextByte=0;
  for (const [requestedTime,text] of commands.sort((a,b)=>a[0]-b[0])) {
    const time=Math.max(requestedTime,nextByte);nextByte=time+(text.length+1)*10/9600;
    for (const [i,byte] of Buffer.from(text+'\n').entries()) {
      cpu.addClockEvent(() => {
        if (uart.writeByte(byte,true) === false) throw new Error('Virtual UART not ready');
      },Math.round((time+i*10/9600)*mhz));
    }
  }
  while (cpu.cycles < until*mhz) {avr.avrInstruction(cpu);cpu.tick();}
  return {pulsesA,pulsesB,lines};
}
function summarize(result,start=1,end=2) {
  const a=result.pulsesA.filter(p => p.t>=start && p.t<end);
  const b=result.pulsesB.filter(p => p.t>=start && p.t<end);
  const signedA=a.reduce((sum,p) => sum+p.sign,0)/(end-start);
  const signedB=b.reduce((sum,p) => sum+p.sign,0)/(end-start);
  const vx=(signedA+signedB)/160, vy=(signedA-signedB)/160;
  const gaps=a.slice(1).map((p,i) => (p.t-a[i].t)*1e6).sort((a,b) => a-b);
  const quantile=q => gaps.length ? gaps[Math.min(gaps.length-1,Math.floor(q*gaps.length))] : null;
  return {motor_a_steps_s:a.length/(end-start),motor_b_steps_s:b.length/(end-start),
    inferred_vx_mm_s:vx,inferred_vy_mm_s:vy,inferred_path_speed_mm_s:Math.hypot(vx,vy),
    interval_us:{median:quantile(.5),p99:quantile(.99),max:quantile(1)},
    statuses:result.lines.filter(x => x.t>=start && x.t<end && x.line.startsWith('STATE')).slice(-2),
    errors:result.lines.filter(x => /^(ERR|EVENT)/.test(x.line))};
}
function velocityCommands(vx,vy,{stop=false}={}) {
  const commands=[[.1,'RESET'],[.2,'INIT 100 100'],[.3,'H']];
  for (let t=.85;t<2.11;t+=.1) commands.push([t,`V ${vx.toFixed(3)} ${vy.toFixed(3)}`]);
  if(stop) {while(commands.length && commands.at(-1)[0]>=2)commands.pop();commands.push([2,'S']);}
  return commands;
}

const commands=[[.1,'RESET'],[.2,'INIT 100 100']];
for(let t=.5;t<5.11;t+=.1)commands.push([t,'V 15 0']);
commands.push([2.05,'H'],[2.85,'L'],[3.65,'H'],[4.45,'L']);
const r=simulate('independent',commands,5.2);
if(!r.lines.some(x=>x.line.startsWith('READY 4 ')))throw new Error('Wrong firmware protocol');
if(r.lines.some(x=>/^(ERR|EVENT)/.test(x.line)))throw new Error('Unexpected firmware error');
const intervals=[['closed_before_any_H',1,1.7],['open',2.15,2.75],['closed_mid_move',2.95,3.55],['open_again',3.75,4.35],['closed_again',4.55,5.1]];
const rows=intervals.map(([servo,start,end])=>({servo,...summarize(r,start,end)}));
for(const row of rows){
 if(row.inferred_vx_mm_s<14||row.inferred_vx_mm_s>15.1)throw new Error('Servo state changed axis travel');
 const expected=row.servo.startsWith('closed')?'0':'1';
 if(!row.statuses.length||row.statuses.some(s=>s.line.split(' ')[2]!==expected))throw new Error('Servo command was not acknowledged');
}
const unreferenced=simulate('independent',[[.1,'V 15 0']],.7);
if(unreferenced.pulsesA.length||!unreferenced.lines.some(x=>x.line==='ERR NOT_INITIALIZED'))throw new Error('Startup reference guard lost');
const watchdog=simulate('independent',[[.1,'RESET'],[.2,'INIT 100 100'],[.5,'V 15 0']],1.2);
if(watchdog.pulsesA.some(p=>p.t>1)||!watchdog.lines.some(x=>x.line==='EVENT WATCHDOG'))throw new Error('Watchdog guard lost');
const openInit=simulate('independent',[[.1,'RESET'],[.2,'H'],[.3,'INIT 100 100'],[.5,'V 15 0'],[.6,'V 15 0'],[.7,'V 15 0']],.9);
if(!openInit.pulsesA.length||openInit.lines.some(x=>x.line.startsWith('ERR')))throw new Error('Open servo incorrectly blocks reference/motion');
const result={protocol:4,method:'Actual Uno machine-code simulation; no physical devices.',servo_and_travel:rows,guards:{reference_required:true,watchdog_stops_axes:true,reference_allowed_with_servo_open:true}};

console.log(JSON.stringify(result));
