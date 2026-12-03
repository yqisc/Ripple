# Ripple gantry control

Desktop gantry control with held-key WASD jogging, optional MediaPipe hand tracking, selectable cameras, an estimated payload map, editable bounds, and independent servo control with E in Hold or Toggle mode.

**New: [Flower grid](FLOWER_GRID.md)** alongside Free motion, with editable rows/columns/equal spacing, nearest-flower hand targets, and Continuous cursor or One flower per press keyboard control. Machine bounds remain independent and support negative parking coordinates. Re-upload the updated sketch for `CAPS GRID_TARGET` support.

## Start here

- **[Setup and operation](SETUP_AND_OPERATION.md)**: install, upload the correct Arduino sketch, launch the UI, use the included settings, establish position, and operate keyboard/servo/hand modes. Includes architecture, protocol and agent handoff notes.
- **[Debugging](DEBUGGING.md)**: symptom-to-check guide, motor direction pin measurements, diagnostic interpretation, speed findings, MediaPipe/calibration, and the macOS Qt issue.
- **[Flower grid](FLOWER_GRID.md)**: grid setup, both keyboard styles, hand targets, negative initialization, shared bounds and firmware capability.
- [Integration notes](MERGE_NOTES.md): G's recognition integration versus this project's motor controller.
- [AVR timing checks](tests/avr/README.md): optional CPU/GPIO simulation.

## Firmware and launcher

Upload **[`firmware/Ripple_Velocity/Ripple_Velocity.ino`](firmware/Ripple_Velocity/Ripple_Velocity.ino)**. This UI requires **protocol 4**. Upload one sketch only. [`NEMA_Motors/NEMA_Motors.ino`](NEMA_Motors/NEMA_Motors.ino) is an identical folder copy. The loose root `NEMA_Motors.ino`, root `CoreXY_Continuous.ino`, and other firmware folders are incompatible historical/reference versions.

Fresh checkout, with hand tracking:

```sh
python3 -m venv .venv-ripple
source .venv-ripple/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-hand.txt
python download_hand_model.py
python run_gantry.py
```

Keyboard-only installations can use `requirements.txt` and skip the model download. The environment and model are installed locally; neither ships in Git. Windows activation and the full upload procedure are in the setup guide.

`python run_gantry.py --demo` uses synthetic motion without enumerating/opening real cameras or serial ports. Normal operation requires connecting the controller and confirming measured payload coordinates each launch/reconnect. This code does not implement automatic switch-based homing.

## Included configuration

The user-authorized current [`gantry_settings.json`](gantry_settings.json) is tracked: X **0–225 mm**, Y **0–175 mm**, **CoreXY**, no swap, X normal, **Y reversed**, requested speed **40 mm/s**, servo **Toggle**. These are this machine's configuration, not universal hardware limits or a guaranteed speed rating. Actual position, camera selection, calibration and overrides are session-only.

W/A/S/D move +Y/−X/−Y/+X while held. **Enable motion leaves the servo unchanged.** E controls it independently. Space, Escape or STOP stops axes and closes the servo.

## Verification

From the repository root with the environment activated:

```sh
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

Use `-s tests`: root `test.py` is a legacy hardware script, not a unit test. Tests use synthetic devices, offscreen UI and the actual sketch in a native harness. Optional MediaPipe inference uses generated pixels. The matching sketch compiles for classic Uno. These checks do not verify physical wiring or motor following.
