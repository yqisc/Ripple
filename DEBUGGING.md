# Ripple debugging guide

Findings and procedures from the December 2–3, 2026 work. Start with [setup and operation](SETUP_AND_OPERATION.md) to identify the active firmware and included settings. This guide distinguishes software evidence, simulated pins, physical observations and hypotheses; they are not interchangeable.

## 1. Establish what is actually happening

Record the physical behavior before editing code or mappings:

1. Does the UI connect, accept a measured reference and enable axes? What exact status appears?
2. For **one key at a time**, does the payload stay still, move the intended way, move another way, or buzz/stall? Which individual motor pulleys turn/reverse? Observe from clear of moving parts.
3. Does the same behavior happen with the on-screen jog buttons? Does the camera matter, or is this Keyboard mode?
4. Is this a new Arduino upload, new Python process, changed setting, changed wiring, or only a changed UI value?
5. After the attempt, release controls and click **Copy motion diagnostics**. Keep the report with the physical observation.

Use short low-speed tests with known physical clearance and correct position/bounds. A real end stop or binding is not removed by disabling software limits. Turn off the motor supply and Arduino before inspecting/reseating wiring. Do not unplug motor leads while powered; driver damage can result. Do not change unknown driver power/terminal wiring from the signal table alone.

## 2. Symptom → first checks

| Behavior | Check first |
| --- | --- |
| Nothing moves in any direction | Connected/compatible/referenced/armed, fresh feedback, exact flashed protocol, UI focus, limits, then power/enable/STEP wiring |
| A/S blocked at the zero origin | They request negative coordinates outside nonnegative bounds; check blocked edge and actual reference |
| UI recognizes keys but nothing physical follows | TX velocities and changing counters prove software activity, not wiring or motor movement |
| Opposite keys move the same way | Inspect actual motor reversals and DIR signals; changing global axis inversion cannot repair a stuck direction signal |
| A behaves like W and S behaves like D | With committed mapping, motor B may stay in one direction; inspect pin 6 path after confirming pulley behavior |
| Only D/S work while W/A do not | With committed mapping, failures share motor A's negative direction / pin 5 LOW; also check mechanical binding and STEP/enable behavior |
| All keys consistently point to the wrong axes, with proper reversals | Check CoreXY versus independent motors, swap and X/Y inversions |
| Travel stops at apparently random moments | Key releases/focus loss, hand capture age, watchdog, feedback gaps, override expiry, actual physical stall |
| Speed value rises but motion barely speeds up | Correct flashed sketch, 80 steps/mm/driver microsteps, pulse-loop CPU bottleneck, electrical ceiling versus physical following |
| Servo moves when enabling axes | Correct protocol-4 pair; boot/reset/explicit stop can still close it; inspect H/L/RESET and READY history |
| Servo chatters or moves unexpectedly | Toggle/Hold input history, focus/STOP events, repeated board reset, then servo signal/power/return wiring |
| Camera preview works but tracking/calibration does not | Model readiness, dependencies/interpreter, detected landmarks, reference and calibration state |
| macOS says Qt cannot find `cocoa` | Correct project environment, bundled plugin existence/hidden flags, launcher startup helper |

## 3. Direction faults: trace the actual pins

### Map each motor before assuming a physical label

Motor **A** is the firmware channel with STEP **pin 2**, DIR **pin 5**. Motor **B** uses STEP **pin 3**, DIR **pin 6**. Identify the physical drivers by tracing these existing signal connections; a motor's position on the frame does not establish its software name.

Before optional transforms, CoreXY uses `A = X + Y`, `B = X - Y`. The committed settings reverse Y, do not reverse X and do not swap axes. Therefore the expected **Arduino output pin levels during nonzero cardinal jogging** are:

| Key | Logical request | Motor A sign | Pin 5 DIR | Motor B sign | Pin 6 DIR |
| --- | --- | --- | --- | --- | --- |
| W | +Y | negative | LOW | positive | HIGH |
| A | −X | negative | LOW | negative | LOW |
| S | −Y | positive | HIGH | negative | LOW |
| D | +X | positive | HIGH | positive | HIGH |

These HIGH/LOW values are at the Arduino with the committed mapping and firmware's base inversions false/false. They do not specify the polarity across unknown driver `DIR+`/`DIR−` optocoupler terminals. A different layout/inversion changes this table. Physical clockwise/counterclockwise depends on actual motor/driver/belt orientation; the key fact is whether reversal happens.

### Case A: A moves like W, and S moves like D

This was reported after restoring the independent-servo version. Algebraically it matches motor B continuing its positive direction when negative is requested:

- W expects A− / B+; A expects A− / B−. If B stays positive, both produce W-like movement.
- D expects A+ / B+; S expects A+ / B−. If B stays positive, both produce D-like movement.

The first suspect is **motor B's DIR signal path, Arduino pin 6**, its existing return/common, the Arduino output or the driver's direction input. This is an inference, not a measured identification of the exact faulty wire. If B is actually stationary and diagonal movement is described loosely, the apparent pairing can also be misleading.

Confirmation: briefly jog **W then A** separately at low speed and observe motor B's pulley. It should reverse, while motor A keeps the same rotation direction. If B turns the same way, investigate its DIR path. If B does not turn at all, also investigate its STEP/enable/power/motor path rather than assuming only DIR is wrong.

### Case B: only D and S work; W and A stay still

This was an earlier symptom. W/A share motor A negative / pin 5 LOW; D/S share motor A positive / pin 5 HIGH. That made motor A's reverse path and pin 5 worth inspecting, but a loose DIR wire alone was never proven by that symptom. A stuck DIR often causes wrong movement, rather than complete stillness; binding, a physical stop or a motor that does not follow can also matter.

Confirmation: compare **W then D**. Motor A should reverse, while motor B keeps the same rotation direction. Inspect actual pulley behavior before attributing a payload-only symptom to one wire.

### Check the direction signal in stages

1. With motor supply and Arduino off, inspect/reseat the existing DIR connection at the Arduino and relevant driver, and its existing signal return/common. Check screw terminals, connector seating, damaged strands, and whether the signal accidentally reaches another terminal. Preserve known terminal polarity.
2. If you are comfortable probing low-voltage logic, use a DC voltmeter or logic analyzer referenced to **Arduino GND** at Arduino pin 5/6, keeping probes clear of adjacent pins and motion. On a classic 5 V Uno, a LOW is near 0 V and a HIGH near its logic supply, roughly 5 V. Use the table above and deliberate low-speed single-key holds; a fast STEP pulse is not meaningfully diagnosed from an ordinary averaged meter reading.
3. For pin 6, W/D should select HIGH and A/S LOW. For pin 5, D/S should select HIGH and W/A LOW. Measure during the intended command; do not expect a fixed idle direction state, and check that limits are not suppressing that component.
4. If the expected transition is absent **at the Arduino**, inspect the flashed firmware/mapping, board pin, connector and possible shorts. A correct simulation does not prove a physical output is intact.
5. If it is present at Arduino but fails to reach the driver input, investigate the intervening wire/connector/return. How to measure across the driver's input depends on its actual manual and common-anode/common-cathode wiring; do not equate an unknown driver's terminal voltage directly with the Arduino-to-GND measurement.
6. If the driver receives correct input transitions but the motor does not reverse, investigate driver configuration/faults, motor leads and mechanical following. Identify the driver model and obtain its wiring specification before swapping connections.

Do not swap motor leads while powered or randomly change pulse/DIR polarity to make one key appear correct. First identify which signal is failing. Power off before each wiring change, then re-establish the physical reference.

### What was actually established

The user ultimately confirmed a **wiring issue**. We do not have a recorded electrical measurement proving the exact failed terminal/component. Prior compiled-Uno CPU/GPIO simulations produced the expected pulse and direction signals for all four keys and matched the legacy sketch's output polarity under the same transform. These checks supported checking hardware, but did not measure the real Arduino output, driver or motor.

## 4. Read the motion report correctly

The report is copied only on request. It includes no camera images, hand landmarks, serial port selection or model contents. It is not automatically transmitted/saved by the app.

| Field | Interpretation |
| --- | --- |
| `controller_identification` | Expected `READY 4 …`; protocol/calibration, not an exact firmware build ID |
| `connected`, `compatible`, `referenced`, `armed` | Required axis state; inspect status message if false |
| `held_jog_keys` | Current recognized directions; empty after release is normal |
| `last_sent_velocity_xy_mm_s` | Latest requested velocity; normally zero after release |
| `recent_messages` TX `V …` | What UI sent; compare key, sign and magnitude |
| RX `STATE … x y …` / `position_xy_mm` | Step-count estimate; cannot detect wrong physical direction or missed steps |
| `blocked_mask` | 1 X-min, 2 X-max, 4 Y-min, 8 Y-max; zero means no reported directional block |
| `limits_enabled`, `bounds` | Whether rectangle enforcement is active; negative positions are allowed during override |
| `feedback_age_s`, refresh age | Freshness of feedback/control service; compare with status/timeouts |
| `controller_speed_estimate` | Estimate during its current measurement window, not encoder-measured speed |
| `last_moving_sample` | Last sufficiently sampled jog; may be null for short movements |
| `control_events` | Key press/release, focus and servo actions; compare with physical behavior |
| `servo_open_requested` / `reported` | Software request versus board state flag; neither measures shaft angle |

Typical commands at speed 15 mm/s are W `V 0.000 15.000`, A `V -15.000 0.000`, S `V 0.000 -15.000`, D `V 15.000 0.000`. Current saved speed is 40, so cardinal magnitudes normally use 40 instead. Diagonals are normalized and may also be scaled for motor pulse capacity.

In a supplied report, correct A/W TX commands were followed by changed X/Y counters even when the observed physical path was wrong. That establishes the intended command and software accounting, not correct motor following. `moving: false` and speed zero after release are normal. A 200 ms state report can miss a 50–150 ms jog, so `last_moving_sample: null` does not by itself indicate a failed command. For speed measurement use a sustained jog long enough to collect feedback **only where physical travel permits**, then release before copying.

Repeated short key events may be intentional taps. If you were holding continuously, report that explicitly so event-repeat/focus handling can be investigated. The code ignores Qt auto-repeat for E and guards duplicate presses; synthetic tests cover it. Do not infer a keyboard bug solely from a history of short presses.

## 5. No movement, bounds, reference and focus

Work from UI state before changing hardware:

1. Is the correct port connected and firmware compatible? Protocol-3 firmware intentionally fails the protocol-4 check. Reopen/upload the current folder sketch and restart the UI.
2. Wait for settings acknowledgements and fresh feedback. Confirm measured startup coordinates, then Enable motion.
3. At `(0, 0)` with the included nonnegative bounds, A/S point out of bounds. Inspect the named blocked edge. Move inward, correct a mistaken reference from a real measurement, or intentionally edit bounds; do not manufacture coordinates.
4. UI focus loss stops/disarms axes. Click Enable again after returning. It places focus on the payload view. Check on-screen jog buttons against keys to isolate focus/event problems.
5. Ordinary text editing/popups suppress gantry shortcuts. Numeric controls allow jogging when axes are enabled. Old issues included buttons consuming keys/focus and servo commands being coupled to travel; the current event handling and protocol 4 address those separately.
6. Servo closed is **not** a reason for protocol-4 axes to refuse movement. Never require opening it as a travel workaround. Protocol 3 did have that interlock, which is why a matched upload is required.

Limits disabled, `blocked_mask: 0`, recognized key TX and changing counters make a software rectangle block unlikely for that attempt. They do not rule out a physical end stop or electrical problem. After fixing wiring or moving manually, reference the actual payload again; accumulated estimates may be wrong.

## 6. Slow or discontinuous motion: findings and checks

### Different historical controllers used different speed meanings

The original loose `NEMA_Motors.ino` used fixed ~2500 µs stepping: about 400 steps/s, or **5 mm/s at 80 steps/mm** for a cardinal Cartesian request. That cap was software, not a motor rating. The active velocity sketch does not use that fixed interval. Other historical/G sketches also used different baud, calibration or servo behavior; uploading one changes more than a UI speed field.

G's motor backend used absolute targets and acceleration/braking. The user reported different noise and speed and requested our smoother velocity strategy back. Only the working G MediaPipe integration should be carried forward. Do not restore G's motor planner to fix a camera problem.

### Confirmed Uno CPU bottleneck and correction

An earlier velocity sketch recalculated floating-point ratios and payload coordinates in the pulse loop. Its advertised 25,000 steps/s electrical timing ceiling did not describe achieved Uno throughput. The correction cached ratios/coordinate thresholds, used integer phase accumulation and recognized identical velocity heartbeats. Identical heartbeats now refresh the watchdog without repeating decimal parsing or motion planning; the earlier code already preserved phase for unchanged directions.

Actual compiled Uno machine code was run under a 16 MHz AVR CPU/timer/UART/GPIO simulator, producing these earlier before/after estimates:

| Requested cardinal speed | Before pulse optimization | After optimization |
| --- | --- | --- |
| 5 mm/s | 4.9625 mm/s | 4.975 mm/s |
| 15 mm/s | 14.625 mm/s | 14.6875 mm/s |
| 50 mm/s | 20.725 mm/s | 46.2625 mm/s |

These are emitted-step simulation results, not carriage measurements. The timing comparison used the two protocol-3 revisions identified by source hashes in `tests/avr/timing_results.json`. The current protocol-4 sketch retains the optimized loop; its separate exact-source servo/travel simulation is in `tests/avr/independent_servo_results.json`. Do not claim the historical timing table directly measures every later build.

The current protocol-4 simulation also showed about 14.66–14.69 mm/s emitted-step travel for a 15 mm/s request with the servo closed, open, and closing during motion. H/L did not gate travel. All these tests are synthetic, with no real motors.

### If speed still does not follow the setting

Check TX velocity changes when adjusting speed. If TX changes but counter rate does not, verify the exact uploaded source and use the AVR regression. If counters scale but physical motion does not, inspect driver microstep/calibration agreement, missed steps, supply, wiring, driver limits and mechanics. Keep 80 steps/mm and driver switches consistent; do not change calibration just to make a speed display larger.

A requested speed below the theoretical ceiling can still exceed practical motor start/reversal capability. A stepper can stall rather than move faster. The current controller is velocity-based and does not add acceleration ramps. Start with controlled low-speed checks after hardware changes.

### If motion intermittently stops

Check `control_events` for real key releases or focus loss; servo Hold release must not cancel held WASD. Look for stale feedback, watchdog `EVENT`, override expiry or stop gestures. Velocity refresh is about 100 ms; watchdog is 400 ms. Camera capture age, not delayed inference completion time, controls freshness. Hand input older than 250 ms stops motion. Brief unclear hand frames retain the last target up to 150 ms; sustained ambiguity stops/closes/disarms. These policies can explain stops without a motor pulse-generation fault.

## 7. Servo behavior, unexpected motion and resets

Protocol 4 deliberately separates axes from the tool:

- Enable motion does not send H. H/L do not stop axes or require axis arming. Closed/open/changing servo state permits travel.
- Toggle changes once per physical E press; holding E does not repeatedly switch. Hold opens while held, closes on release/focus loss, and supports overlapping button/key holds.
- Focus loss stops/disarms axes. Toggle retains servo request; Hold closes it. STOP, Space/Escape, Disable motion / close servo and fault handling explicitly close it.
- Boot and RESET close it. Opening a USB serial connection may reset the Uno. This is separate from axis enable.

For a servo that goes back and forth, compare actual movement with H/L/RESET TX, E/button events, focus/STOP events and READY reports. If software sent the commands, identify the trigger. Unexpected READY during the session suggests controller restart/reidentification; check power/USB rather than assuming a repeated E event. READY alone does not diagnose the reason for a reset.

If there are no matching commands/resets in the available log, inspect servo signal, supply and return connections. Servo flags report commanded state, not measured shaft position. Identify the actual servo/driver power setup before rewiring; this repo specifies the signal pin/angles but not the supply design. Short logs may omit an earlier event, so absence is not proof of an electrical fault.

## 8. Camera, MediaPipe loading and calibration

### No camera / wrong camera

Select the device by its displayed system name, refresh the list and click Start selected camera. Device identity is retained across list reordering. Check OS camera permission and whether another app owns the device. A USB/HDMI capture device must appear as an OS camera; a display-only HDMI connection is not a capture source. Changing input stops capture and invalidates calibration.

### Preview works but model does not load

Preview is Qt capture; inference is a separate MediaPipe process. Confirm **Hand model ready**, not just an updating image. Use `.venv-ripple`, install `requirements-hand.txt`, and run `download_hand_model.py`. Check the model path through Choose hand model. An earlier environment's native MediaPipe import hung; a fresh reference Python environment passed real inference on generated pixels.

Watch startup status/elapsed time. Startup times out at 90 s, and native crashes/stalls should be reported while the UI stays responsive. Click Retry hand model to restart just the worker; preview remains. A runnable preview does not prove a compatible model, successful import or fresh detections. Keep launcher GUI imports lazy for multiprocessing; avoid starting through a legacy script or importing the UI into the worker bootstrap.

### Calibration appears stuck

Confirm controller connection/reference, axes disabled and stationary, model ready, and recent detected landmarks. Click Calibrate hand, hold a visible hand steady and watch the four-sample progress/status. Calibration accepts a neutral visible hand and does not demand a perfect open palm. It times out after 10 s without valid steady samples rather than waiting forever.

If preview updates without detections, improve the actual hand view/lighting and verify inference status. If detection age is stale, retry the worker. Calibration has a longer sampling window than motion, but does not relax the 250 ms capture-age stop policy. Switching to hand mode can retain calibration only when the payload remained at its calibrated position while disabled.

Recalibrate after camera/mirror/model changes, reference/mapping changes or moving the payload relative to the calibration. After calibration show a clear open palm before enabling. A sustained fist/unclear hand deliberately stops/closes/disarms; show open palm and enable again. Independent E servo control does not remove gesture stop behavior.

## 9. macOS Qt `cocoa` startup failure

Observed error:

```text
qt.qpa.plugin: Could not find the Qt platform plugin "cocoa" in ""
This application failed to start because no Qt platform plugin could be initialized.
```

The local failure involved hidden filesystem flags on bundled Qt plugins. `gantry_qt.py` finds the current environment's Cocoa plugin and removes only hidden flags within that environment before constructing QApplication. It preserves other flags and rejects repairing a hidden plugin tree outside the current environment.

Launch via `run_gantry.py` and verify the intended interpreter. Reinstall base requirements **inside that environment** if `libqcocoa.dylib` is genuinely absent. Keep the environment writable for the metadata repair. Do not edit system Qt or copy arbitrary plugins from another Python/Qt version. The helper is called immediately before application creation, including offscreen UI tests. Headless generated-image MediaPipe inference may still require a graphics-capable macOS session; this is distinct from a missing Cocoa plugin.

## 10. Reproducible evidence for the next person

For Flower grid, check `CAPS GRID_TARGET` (READY 4 alone is insufficient), whether any flowers lie inside active machine bounds, selected row/column/target and the raw cursor. Releasing WASD normally finishes the selected point in Continuous cursor style; a held key does not repeat in One flower per press. An off-grid reference is accepted without automatic snapping. STOP/focus/input faults can intentionally leave the payload between flowers. See [FLOWER_GRID.md](FLOWER_GRID.md) for behavior, target error messages and step quantization. Free and grid share the same bounds and explicit override; no grid operation automatically bypasses limits.

Capture: Git commit, uploaded sketch path and upload time, board type, dependency versions, current settings diff, one-key physical observations, pulley reversal observations and a fresh diagnostic report. State whether you tapped or held a key and whether limits were intentionally off. Keep camera/USB selection and live operation under the operator's control.

Use `python -m unittest discover -s tests -v` with offscreen Qt for software checks. Never run legacy root `test.py` or bare root test discovery: it can access physical hardware. Use the documented native/Uno/AVR tests before claiming a code change fixes a pin-timing defect. An IDE Verify success is not upload proof; a source hash is not evidence of what is flashed; a counter change is not evidence of physical travel.
