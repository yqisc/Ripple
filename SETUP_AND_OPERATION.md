# Ripple setup, Arduino flashing, and operation

Handoff for the protocol-4 working version, documented December 3, 2026. Read [DEBUGGING.md](DEBUGGING.md) for findings from the December 2–3 troubleshooting session. Commands run from the repository root unless stated otherwise. Hardware steps below are for an operator deliberately connecting to the gantry.

## 1. What runs where

The computer runs the Python/PySide6 UI. One sketch runs on the Arduino. The UI sends logical X/Y velocity and servo commands over USB serial at **9600 baud**; the Arduino emits motor pulses and reports position estimated from emitted steps.

| Purpose | File |
| --- | --- |
| Authoritative Arduino upload | `firmware/Ripple_Velocity/Ripple_Velocity.ino` |
| Identical alternate folder sketch | `NEMA_Motors/NEMA_Motors.ino` |
| UI launcher | `run_gantry.py` |
| Compatibility launcher for the same UI | `hand_gantry_v4.py` |
| Included machine configuration | `gantry_settings.json` |
| Keyboard/servo/serial policy | `gantry_control.py` |
| UI, Qt camera capture, settings and events | `gantry_ui.py` |
| MediaPipe worker, gestures, hand calibration/mapping | `gantry_camera.py` |
| macOS Qt plugin preparation | `gantry_qt.py` |
| Demo controller | `gantry_simulator.py` |
| Motion measurement and report | `gantry_diagnostics.py` |

Motor control uses our continuous velocity implementation and optimized pulse loop. G's working MediaPipe integration is retained; its absolute-target acceleration/braking planner is not active.

**Do not upload** the loose root `NEMA_Motors.ino`, root `CoreXY_Continuous.ino`, `firmware/Certified_CoreXY_Continuous`, or `firmware/Ripple_UI_Continuous` for this UI. They use different protocols. Normal Arduino uploads replace the application; uploading multiple sketches does not combine them.

## 2. Hardware and the included settings

The verified build target is **classic Arduino Uno / ATmega328P**, FQBN `arduino:avr:uno`. UNO R4, UNO Q and UNO WiFi are different targets. Select the actual hardware, not a similarly named board.

| Signal | Arduino digital pin |
| --- | --- |
| Motor A STEP / PUL | 2 |
| Motor A DIR | 5 |
| Motor B STEP / PUL | 3 |
| Motor B DIR | 6 |
| Servo signal | 9 |

Constants: **80 steps/mm**, servo **open 20° / closed 180°**, **20 µs pulse width**, and base motor inversions `false/false`. Pulse outputs idle HIGH and pulse LOW. The advertised **25,000 steps/s** is a theoretical timing ceiling, not a measured usable motor speed. CPU throughput, driver configuration, supply, load, mechanics and missed steps affect physical travel.

Driver model, driver current/microstep switches, supply ratings and terminal polarity are not specified by this repo. Preserve verified wiring/settings; this signal table is not a driver power-wiring diagram. There are no home/limit switches or encoders defined in the firmware.

### Current settings committed at the user's request

`gantry_settings.json` contains:

```json
{
  "bounds": [0.0, 225.0, 0.0, 175.0],
  "drive": {
    "mode": 0,
    "swap": false,
    "invert_x": false,
    "invert_y": true
  },
  "speed": 40.0,
  "servo_key_mode": "Toggle"
}
```

Bounds are `[xmin, xmax, ymin, ymax]` in mm. Drive mode `0` is CoreXY; `1` is independent X/Y. There is no swap, X is normal and Y is reversed. **40 mm/s is the saved request, not a certified maximum.** Reduce speed for first-direction checks after hardware changes.

Normal startup loads this file. **Apply machine settings** changes current configuration. **Apply and save defaults** also writes bounds, mapping, speed and E mode to the tracked JSON; intentional changes then appear in `git diff`. No automatic rewrite happens just from loading it. Position reference, camera selection, hand calibration and temporary override are not saved. A clone inherits configuration, not another machine's position.

Without this file, fallback defaults are CoreXY, no swap/inversions, 3 mm/s, Toggle, and X/Y 0–1500 mm. Those generic bounds are not measured end stops. Demo ignores the saved file and uses synthetic settings.

## 3. Get the code and install dependencies

For a new computer:

```sh
git clone https://github.com/yqisc/Ripple.git
cd Ripple
```

For an existing checkout, preserve intentional local setting changes before updating. Confirm you are launching the checkout you updated, rather than an older copy.

Use a 64-bit Python. Code syntax requires Python 3.10+; the full runtime verified for this release is **CPython 3.14.0 on macOS arm64**. Other OS/Python combinations need compatible PySide6/MediaPipe wheels and their own verification.

### macOS / Linux shell

Check `python3 --version`, then create the environment with the intended interpreter:

```sh
python3 -m venv .venv-ripple
source .venv-ripple/bin/activate
python -m pip install --upgrade pip
```

Keyboard/servo operation and the camera-selection UI need:

```sh
python -m pip install -r requirements.txt
```

For hand tracking, install the following instead; it includes the base requirements:

```sh
python -m pip install -r requirements-hand.txt
python download_hand_model.py
```

### Windows PowerShell

```powershell
py -3 -m venv .venv-ripple
.\.venv-ripple\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-hand.txt
python download_hand_model.py
```

If activation is unavailable, call `.\.venv-ripple\Scripts\python.exe` directly in place of `python`. Windows/Linux commands describe the intended setup; this release was verified on macOS arm64 and Uno.

### Model and reference versions

The virtual environment and model are **not included in Git**. The downloader retrieves the official versioned model, checks SHA256, and installs `gesture_recognizer.task` beside the launcher. It accepts the matching existing model but refuses to overwrite a different file; keep/select that file through **Choose hand model…**, or move it yourself before downloading.

```text
Model: gesture_recognizer / float16 / version 1
SHA256: 97952348cf6a6a4915c2ea1496b4b37ebabc50cbbf80571435643c455f2b0482
```

Download accesses Google's model host. Inference runs locally; this app does not record or upload camera images.

| Verified component | Version |
| --- | --- |
| Python | 3.14.0 arm64 |
| PySide6 / Addons / Essentials / shiboken6 | 6.12.1 |
| pyserial | 3.5 |
| MediaPipe | 0.10.35 |
| NumPy | 2.5.5 |
| opencv-contrib-python | 5.1.0.95 |
| Arduino AVR Boards | 1.8.8 |
| Servo | 1.3.0 |
| AVR GCC | 7.3.0-atmel3.6.1-arduino7 |

Requirements permit version ranges; they are not a complete lock file. Record installed versions when diagnosing another machine. An earlier local Anaconda environment hung loading MediaPipe; a clean `.venv-ripple` built with the reference Python passed generated-image inference.

## 4. Upload with Arduino IDE

1. Close the Ripple UI and other serial clients, including Serial Monitor/Plotter. Connect the Arduino using a USB **data** cable.
2. In Arduino IDE Boards Manager install **Arduino AVR Boards** for the classic Uno. In Library Manager install **Servo** by Arduino if missing. Reference versions are above.
3. **File → Open**: select `firmware/Ripple_Velocity/Ripple_Velocity.ino` in this checkout. Folder and sketch must both be named `Ripple_Velocity`.
4. Select **Arduino UNO** for the classic Uno and select its actual USB serial port. Board and port are separate selections. Typical macOS names contain `/dev/cu.usbmodem…` or `/dev/cu.usbserial…`; Windows uses COM ports. Do not choose Bluetooth/debug-console/another device just because it appears. Comparing the port list before/after reconnecting USB helps identify the board.
5. Click **Verify** to compile. Verify does not flash the board.
6. Click **Upload** (right arrow), and wait for successful completion. Normal USB upload does not use Upload Using Programmer.
7. On boot axes are stopped, reference is invalid, limits are enabled, and the servo is commanded closed. Opening a serial connection can reset an Uno, so a boot close command is expected even though **Enable motion** never opens it.
8. Close Serial Monitor if used, then launch the UI. **Only this one sketch is needed.** There is no additional NEMA/servo sketch to upload alongside it.

`NEMA_Motors/NEMA_Motors.ino` is a byte-identical alias and may be used if that folder sketch is already open. Keep both folder copies synchronized when editing firmware. The **loose root file** named `NEMA_Motors.ino` is an incompatible legacy sketch.

Official instructions: [IDE upload](https://docs.arduino.cc/software/ide-v2/tutorials/getting-started/ide-v2-uploading-a-sketch/), [board/port selection](https://support.arduino.cc/hc/en-us/articles/4406856349970-Select-board-and-port-in-Arduino-IDE), [library installation](https://support.arduino.cc/hc/en-us/articles/5145457742236-Install-libraries-in-the-Arduino-IDE).

### Optional firmware identification

With the UI closed, open Serial Monitor at **9600 baud**, select **Newline**, and send `?` once. The matching firmware reports a line starting:

```text
READY 4 80.0000 25000.0 1500.000 1500.000
```

It also reports state/configuration. The READY dimensions describe firmware bounds at fresh boot; after connecting, the UI sends the committed 225×175 bounds and reversed-Y mapping. A boot response showing 1500×1500 does not by itself mean saved UI settings were ignored.

`READY 3`, G-style `CFG`/`POS`, or legacy `Done.` responses identify a different protocol. Close the monitor before connecting the UI. **READY 4 identifies protocol compatibility, not an exact source build**; the firmware does not advertise a unique revision ID.

## 5. Optional Arduino CLI route

This replaces the IDE workflow, not a second required upload. With `arduino-cli` installed/on PATH, from repository root:

```sh
arduino-cli core update-index
arduino-cli core install arduino:avr@1.8.8
arduino-cli lib install "Servo@1.3.0"
arduino-cli board list
arduino-cli compile --fqbn arduino:avr:uno firmware/Ripple_Velocity
```

Replace the example port with the one you identified, then upload:

```sh
RIPPLE_PORT='/dev/cu.usbmodemREPLACE_ME'
arduino-cli upload --fqbn arduino:avr:uno --port "$RIPPLE_PORT" firmware/Ripple_Velocity
```

In PowerShell use `$RIPPLE_PORT = 'COM_REPLACE_ME'` and `--port $RIPPLE_PORT`. Keep other serial clients closed. [Official CLI guide](https://docs.arduino.cc/arduino-cli/getting-started/).

## 6. Launch and reference every session

From this checkout:

```sh
source .venv-ripple/bin/activate
python run_gantry.py
```

Later, `python3 run_gantry.py` automatically selects this checkout's `.venv-ripple` when it exists. `.venv-ripple/bin/python run_gantry.py` is also explicit. `python hand_gantry_v4.py` launches the same UI. Lazy GUI imports in the launcher allow the MediaPipe child process to start correctly.

1. Under **Controller**, select the Arduino port and click **Connect controller**. Startup enumerates ports but opens none until Connect. Wait for protocol identification and settings acknowledgements.
2. Check **Machine settings** against the machine: committed bounds X 0–225 / Y 0–175 mm, CoreXY, reversed Y, requested speed 40 mm/s. Configuration is acknowledged sequentially to avoid overflowing the Arduino serial receive buffer.
3. Establish the payload's **measured physical X/Y**. Use `(0, 0)` only when it is physically at your marked origin. Enter another measured position if appropriate. The program cannot discover home by itself.
4. Under **Startup position**, enter those coordinates, check **Payload is at these physical coordinates**, and click **Confirm home / reference**. Wait for confirmation. This sets a coordinate reference without moving anything.
5. Choose Keyboard or complete hand calibration below. Click **Enable motion** when ready. It arms axes without changing the servo.

Reference is required each launch/reconnect/reset. Re-reference after manually moving the carriage, missing steps, changing mapping, or losing controller power. Do not enter arbitrary coordinates just to clear a limit message. There is no automatic return home on exit; quitting stops and closes the servo.

## 7. Keyboard and independent servo

For optional nearest-flower destinations, choose **Flower grid** under Motion and see [FLOWER_GRID.md](FLOWER_GRID.md). It has editable rows/columns/spacing, Continuous cursor and One flower per press styles, shared machine limits, and negative startup support. Free mode retains the controls below; in Grid mode releasing a direction finishes the selected flower, while explicit stops/focus/input faults remain immediate. Grid requires the updated firmware's `CAPS GRID_TARGET` response in addition to protocol 4.

| Input | Behavior |
| --- | --- |
| Hold W / A / S / D | Logical +Y / −X / −Y / +X |
| Release direction | Stop that component |
| Two non-opposite directions | Diagonal travel with normalized path speed |
| Opposite directions | Cancel that component |
| E / on-screen servo button | Independent servo, chosen Hold/Toggle behavior |
| STOP / Space / Escape | Stop axes, disarm, close servo |
| Disable motion / close servo | Explicit stop and close |

Under **Motion → Servo E**:

- **Toggle:** one physical E press changes open/closed. Key repeat is ignored. Focus loss stops/disarms axes but retains the servo request.
- **Hold:** E down opens; release closes. Leaving the window releases/closes. Keyboard and button holds can overlap; closing happens when all holds end.

WASD works with servo open, closed or changing position. E does not clear directional input; servo settling does not delay travel. Servo operation needs a compatible connection but does not require axis enable. Opening additionally requires fresh feedback and completed settings.

Switching windows stops/disarms axes. Return and click **Enable motion** again. Enabling focuses the motion view. Text editing/popups do not actuate E/jog; numeric fields allow gantry keys when axes are enabled. Click the payload view or use buttons if focus is uncertain.

## 8. Bounds, overrides, speed and payload view

Bounds constrain logical coordinates. With limits on at `(0, 0)`, A and S point outside the nonnegative rectangle and are blocked; W and D point inward. Only outward components are blocked, so motion back into the rectangle is permitted, including from an already-outside position.

Edit **Machine settings → Travel bounds**, then Apply or Apply and save. Negative bounds are supported if physically appropriate. Changes stop motion; mapping changes invalidate reference. Confirm the measured position again after changing mapping.

For an intentional temporary bypass, open **Limits / override…**, choose duration and **Temporarily disable travel limits**. Enable motion again. The UI displays **TRAVEL LIMITS OFF** and countdown. UI choices are 30 s, 1/2/5 min; firmware accepts 1–600 s. Restore-now or expiry stops motion and restores bounds; reconnect/reset also restores limits. Overrides are not saved. Check physical clearance throughout any bypass.

The old 5 mm/s cap is removed. Speed is requested logical path speed; CoreXY motor pulse capacity may scale it down. This controller has no G acceleration planner, so use a speed the machine can start/reverse at reliably. Changing calibration is not a speed workaround.

The **Payload position** map shows firmware step-count estimates, crosshairs and trail. Follow payload zooms around the estimate; Whole workspace includes bounds/outside positions. This is not encoder/camera feedback and cannot detect a stopped/slipping motor, broken wire, binding or missed physical step.

## 9. Optional camera and hand tracking

Keyboard mode requires no camera or MediaPipe. Install hand requirements and download the model for hand mode.

1. Connect and reference the payload. Keep axes stopped/disabled for calibration.
2. Open **Camera + hand tracking**, select the named webcam/USB/HDMI capture device, refresh if needed, and **Start selected camera**. The operator grants any OS camera permission. HDMI must appear as an OS capture camera, usually through USB capture hardware; a display output is not an input.
3. Wait for preview **and Hand model ready**. Preview alone does not establish inference is working. No camera starts automatically; images are not recorded/uploaded.
4. Choose **Hand tracking**, click **Calibrate hand**, and hold a visible neutral hand steady. Four recent steady detections establish the palm ruler and neutral position. Every finger need not be perfectly straight. Watch progress and messages.
5. Show a clear open palm, then **Enable motion**. Displacement feeds a target; our controller turns target error into bounded velocity. An open palm does not automatically open the independent servo.

Mirroring defaults on. Recalibrate after changing camera, mirror, model, mapping, reference or payload position relative to calibration. Mode switching can retain calibration only if the payload stayed at its calibrated position while disabled.

G's four-finger geometry detects an open hand. Fist geometry and confident Closed_Fist/Thumb_Up/Thumb_Down classifications supply non-open/stop input. Brief unclear observations preserve the last open-hand target for up to 150 ms; sustained closed/unclear input stops, closes and disarms. Input older than the 250 ms capture-age policy stops motion. Show an open hand and explicitly enable again after a stop.

Inference is isolated in a process using bounded latest-frame queues. Model startup timeout is 90 s; calibration timeout is 10 s without suitable samples. **Retry hand model** restarts inference without discarding preview. See DEBUGGING.md for loading/calibration failures.

## 10. Protocol and architecture details

Protocol 4 is newline-terminated ASCII at 9600 baud. The UI timer services control/serial every 20 ms, refreshes unchanged velocity about every 100 ms, and receives state about every 200 ms. A firmware watchdog stops travel after 400 ms without velocity refresh. These are software guards, not a physical emergency-stop system.

| Command | Effect |
| --- | --- |
| `?` | READY, STATE, bounds, mapping, limits |
| `RESET` | Stop, close servo, invalidate reference, restore limits |
| `INIT x y` | Set measured reference with axes stopped; either servo state allowed |
| `V vx vy` | Request logical mm/s; refresh within watchdog interval |
| `P x y speed` | Updated firmware: bounded absolute point using the existing scheduler; requires `CAPS GRID_TARGET` |
| `S` | Stop axes |
| `H` / `L` | Open / close servo without stopping axes |
| `BOUNDS xmin xmax ymin ymax` | Stop and set rectangle |
| `MAP mode swap invertx inverty` | Stop and set mapping; changes invalidate reference |
| `LIMITS OFF milliseconds` | Stop and bypass bounds for 1000–600000 ms |
| `LIMITS ON` | Stop and restore bounds |

`STATE initialized servo_open x y moving blocked_mask` reports flags and estimated position. Block bits: 1 X-min, 2 X-max, 4 Y-min, 8 Y-max. A 200 ms report can miss a brief jog's moving interval even when its position changes.

On READY the UI sends RESET, applies settings with acknowledgements and requires manual reference. Protocol 3 is rejected because its servo interlock contradicts independent travel. A separate ±1,000,000 mm guard protects coordinate counters; it is not the configured workspace.

The pulse loop caches motor ratios/coordinate thresholds and uses integer phase accumulation, avoiding repeated floating-point coordinate work. Identical velocity refreshes update the watchdog without repeated decimal parsing. Preserve this behavior during changes; see the speed findings and AVR regression.

## 11. Verify without operating the gantry

From repository root, with the environment active:

```sh
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

PowerShell:

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
python -m unittest discover -s tests -v
```

Tests use synthetic serial/GPIO/time, offscreen demo UI and generated pixels. They cover WASD/focus/repeat, E Hold/Toggle, closed-servo travel, H/L during motion, calibration, protocol/reference, bounds/mapping/overrides and watchdog. Native tests compile/run the actual sketch if `clang++` or `g++` is available.

Optional actual MediaPipe inference on generated pixels, with dependencies/model installed and a graphics-capable macOS session if required:

```sh
RIPPLE_TEST_HAND_MODEL=1 QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

The original independent-servo baseline passed all 100 tests, including generated-image inference; flower-grid tests extend that suite. The updated protocol-4 sketch also compiles for Uno. Optional AVR CPU/UART/timer/GPIO simulation is in `tests/avr/README.md`. It measures emitted pulses, not physical travel. The stored older timing records identify their exact source hashes; do not assume they describe every later build.

**Do not use bare root test discovery or execute `test.py`, `camera.py`, or `hand_gantry_continuous.py` as tests.** These legacy scripts may open real ports/cameras. Always use `discover -s tests`. `python run_gantry.py --demo` uses synthetic devices and ignores saved machine settings.

## 12. Handoff for maintainers and agents

- Keep protocol-4 firmware and the Python controller matched. Synchronize both active folder sketches. State clearly when firmware upload is required; disk sources cannot prove what is flashed.
- Preserve G's recognition integration without silently substituting its target/acceleration motor planner. Its sound/speed behavior differed from our velocity controller on this machine.
- Preserve independent servo semantics: arm must not send H; H/L must not stop axes. Explicit STOP still stops plus closes.
- Do not mistake step estimates for physical feedback. The user confirmed the direction faults were wiring. Use pin checks before changing mappings to mask an apparent missing reversal.
- Preserve baud, calibration, pins and servo angles unless intentionally changing verified hardware configuration. Do not use generic 1500 mm fallback bounds as measured travel.
- The settings JSON is intentionally tracked. Preserve it unless changing configuration deliberately. Saving settings and operating real cameras/ports should be intentional operator actions, not automatic software tests.
- Use synthetic tests/generated pixels/demo/native/AVR checks first. Do not run legacy hardware scripts or root test discovery.
- Environments, model weights, OS metadata, build output and local recovery ZIPs are excluded from Git. Historical text under `reference/` and old scripts/sketches are reference-only, not entry points.
- `certified_source.json` records hashes of the supplied original/reference package. It is provenance, not a checksum manifest for the active UI or a report of what is flashed.
