# Uno instruction-timing regression

The native fake-time tests validate protocol and geometry but do not charge CPU time for floating-point math, Arduino serial formatting, or GPIO calls. This separate check compiles the actual Uno firmware and executes its machine code in [AVR8js](https://github.com/wokwi/avr8js), including Timer0, the servo timer, UART interrupts, GPIO, and a 16 MHz CPU clock. No physical port is opened.

The regression sends the same startup/reference/servo/velocity commands as the UI, with 100-ms velocity refreshes. It measures falling edges on the simulated motor pulse pin during a one-second steady window. At 80 steps/mm, requests of 15 and 50 mm/s should produce approximately 1200 and 4000 steps/s.

From the repository root, with Arduino CLI, the Arduino AVR board package, Servo, Node and npm installed:

```sh
arduino-cli compile --fqbn arduino:avr:uno --build-path /tmp/ripple-uno-timing firmware/Ripple_Velocity
npm ci --prefix tests/avr --ignore-scripts --no-audit --no-fund
node tests/avr/measure.cjs /tmp/ripple-uno-timing/Ripple_Velocity.ino.hex --assert
```

These simulator dependencies are optional development tools and are not required to launch the UI. `RIPPLE_AVR8JS` may instead point to an existing simulator module directory. The assertions require at least 90% of the requested pulse rate at 5, 15 and 50 mm/s, and at least a threefold increase from 15 to 50. The earlier firmware fails the 50-mm/s check. Native tests separately cover bounds, mapping, interlocks, malformed commands, stops and the watchdog.

The recorded results in `timing_results.json` include both sketch hashes and the local tool versions. CPU simulation measures emitted pulses; motor torque, missed physical steps, wiring and actual carriage travel require hardware observation.


## Independent servo protocol-4 regression

```sh
node tests/avr/independent_servo.cjs /tmp/ripple-uno-timing/Ripple_Velocity.ino.hex
```

This additional machine-code test starts axis movement without sending H, changes H/L while velocity commands continue, checks the acknowledged servo states and pulse rates in each interval, and verifies startup-reference/watchdog guards. It also sets a stationary reference while the tool is open. `independent_servo_results.json` records the verified source hash and measured output from the matched protocol-4 sketch. No physical serial device is opened.

## Flower-grid firmware extension

The updated sketch advertises `CAPS GRID_TARGET` and adds bounded `P x y speed` moves while retaining protocol 4 and the optimized free-velocity loop. `grid_motion_results.json` records the existing free-speed and independent-servo regressions rerun against that extension's exact source hash. Historical before/after JSONs above retain their original hashes and are not claims about a later build. Native grid endpoint/mapping/boundary checks also run through `python -m unittest discover -s tests -v`.

To execute finite point moves on the compiled Uno CPU, including negative staging, origin/max-boundary landings, unequal motor ratios, arbitrary-reference rounding, replacement targets, watchdog and STOP:

```sh
node tests/avr/grid_targets.cjs /tmp/ripple-uno-timing/Ripple_Velocity.ino.hex
```

`grid_target_results.json` records this separate P-command check and its exact source hash. This exercises AVR floating-point/long arithmetic and GPIO pulses, in addition to the native host harness. No physical board is accessed.
