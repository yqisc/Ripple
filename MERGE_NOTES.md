# Current integration

Flower-grid targeting is now optional alongside Free motion. The firmware retains protocol 4 and advertises `CAPS GRID_TARGET` for bounded P point moves using the same scheduler. See [FLOWER_GRID.md](FLOWER_GRID.md) for both keyboard styles, hand snapping, shared limits and negative reference behavior. The previously recorded exact source hashes apply to the baseline, not this extension; active firmware needs re-uploading for grid support.

This release combines our continuous velocity motor controller/UI with G's working MediaPipe integration. See [setup and operation](SETUP_AND_OPERATION.md) and [debugging](DEBUGGING.md).

## Motor and servo control

The active sketch is `firmware/Ripple_Velocity/Ripple_Velocity.ino`, protocol **4**. The folder copy `NEMA_Motors/NEMA_Motors.ino` is byte-identical. The loose root sketch and G firmware folders use other protocols and are reference-only.

Control uses refreshed `V vx vy` commands and the optimized integer pulse loop. G's absolute `T x y` target/acceleration planner is not active. Constants remain 9600 baud, 80 steps/mm, STEP pins 2/3, DIR pins 5/6, servo pin 9, servo open/close 20°/180°, and 20 µs pulse width. Measured startup reference, mapping, bounds, timed overrides, watchdog and estimated payload display remain.

The servo is independent. Enable motion does not actuate it. H/L only open/close it, and travel works in either servo state. E supports Hold/Toggle independently of WASD. Focus loss stops/disarms axes; Toggle retains the servo request while Hold releases/closes. Explicit STOP still stops axes and closes the servo. Protocol 3 is rejected because it enforces the previous servo travel interlock.

## MediaPipe integration

G's isolated GestureRecognizer loading, preview-resolution inference, palm extraction, four-finger open-hand/fist geometry, classifier stop handling, calibration progress, ruler/neutral-position alignment and overlays are retained. Camera selection and the Qt startup repair remain. G's motor calibration, baud, servo angle and target planner are not substituted into our backend.

## Working version and settings

The user confirmed that the direction fault was wiring and requested restoration of this independent-servo version after a temporary pre-G rollback. The restored Python control/UI sources and sketch match the saved pre-rollback version. Local recovery ZIPs are ignored by Git and are not installation dependencies.

At the user's request, `gantry_settings.json` is included: X 0–225 mm, Y 0–175 mm, CoreXY, no swap, normal X, reversed Y, requested speed 40 mm/s, E Toggle. Reference, camera selection, hand calibration and overrides are session-only. Earlier diagnostic settings and generic fallback bounds are not the committed machine configuration.

Verification uses synthetic devices, offscreen keys, generated-image inference, the actual sketch in native tests, Uno compilation and optional AVR CPU/peripheral simulation. These establish software behavior, not physical step following. The debugging guide records what was confirmed in software versus reported by the hardware operator.
