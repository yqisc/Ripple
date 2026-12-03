# Flower grid and free motion

The Motion panel now has two independent choices:

- **Free / Flower grid** determines whether normal destinations are arbitrary coordinates or flowers.
- **Keyboard / Hand tracking** selects the input source. Both can drive the same flower grid.

Free motion retains the existing velocity-control behavior. The independent E servo Hold/Toggle behavior is unchanged in either space.

## 1. Define the grid

Open **Grid settings…** under Motion (or the Flower grid group in Machine settings). Set:

- **Rows (a)**: number of rows, starting at 1.
- **Columns (b)**: number of columns, starting at 1.
- **Spacing (d)**: the same separation in millimetres on X and Y.

Click **Apply flower grid**. This stops/disarms motion without moving the payload, changing its reference or changing machine bounds. Select **Flower grid** under Motion and enable when ready. Changing motion space or keyboard style also stops/disarms.

Flower coordinates are:

```text
X = (column − 1) × d
Y = (row − 1) × d
```

Thus row 1, column 1 is exactly the logical origin `(0, 0)`; columns increase +X and rows increase +Y. A 3-row × 4-column grid at 20 mm spacing has X positions 0/20/40/60 and Y positions 0/20/40. The default editable grid is 5×5 at 25 mm spacing; it does not replace the machine bounds.

The payload view draws flowers, grays those outside the active bounds, rings the selected flower, and distinguishes the input cursor from estimated payload position. Selected row/column and target X/Y appear below the map. For very large grids, drawing samples visible flowers to keep the UI responsive; selection still uses the full grid.

## 2. Two keyboard styles

### Continuous cursor

Held WASD moves a virtual continuous input cursor at the requested speed, with the same axes and normalized diagonals as free jogging. The nearest eligible flower to that cursor becomes the destination. The cursor is independent of the measured position, so it can cross a midpoint and select another flower rather than becoming stuck rounding the current payload back to itself.

Releasing WASD freezes the selected flower, and the gantry completes travel to it. It can pass freely through intermediate non-flower coordinates. Holding at a grid edge does not accumulate unlimited hidden cursor travel; the cursor stays at the eligible grid extent. Exactly halfway between flowers consistently selects the higher row/column.

Enabling Keyboard grid mode without pressing a direction does not move or snap the payload. **STOP/Escape/Space, disabling, lost focus, faults, watchdog, or lost hand input stop immediately even between flowers**. A stop never keeps moving just to complete a snap. After a stop, reference/motion state rules still apply and a new input is needed.

### One flower per press

Each physical WASD press selects one adjacent row/column. Holding a key or OS repeat does not repeat steps. Release and press again for another flower. Quick taps are captured even if press/release occur between UI timer ticks. Successive presses can update the destination before the previous move finishes.

From a referenced position already at a flower, W/A/S/D select its +row/−column/−row/+column neighbour. At an edge, the selection stays within the eligible flowers. From a non-grid startup position, **the first press enters the nearest eligible flower**, and later presses step to neighbours. This is useful when the parking/reference point is outside the grid.

The initial physical point is compared with a small step-resolution tolerance; the software cannot measure whether a real motor followed those counted steps.

## 3. Hand tracking

Camera selection, model startup and hand calibration follow [SETUP_AND_OPERATION.md](SETUP_AND_OPERATION.md). The existing continuous/smoothed hand target feeds the same nearest-flower selection. The gantry can move between flowers while the hand selects a new destination, and finishes at the selected flower when the open hand becomes stationary.

Closing/losing the hand, stale capture, STOP or focus loss still stops immediately and may leave the payload between flowers. These stop policies take priority over reaching a flower. A valid open-hand target is still required to enable Hand tracking. When enabling Hand tracking from an off-grid reference, the neutral hand target can select the nearest flower and start that intentional move.

## 4. Machine bounds always remain separate

The machine rectangle in **Machine settings → Travel bounds** governs both Free and Flower grid. The grid never enables an automatic limit override. A nearest selection is taken from flowers **inside the active machine bounds**; it is never clipped to an arbitrary non-flower boundary. For example, at 20 mm spacing with X-max 55, the final allowed grid column is X=40, not X=55 or X=60.

If no flower lies inside the rectangle, grid enable is blocked with an explanation. Edit the grid or the machine bounds. Existing explicit timed overrides still apply to either motion space; outside flowers become eligible only while the operator's override is active. Expiry cancels motion and restores limits as before.

The updated Arduino point command independently validates destination bounds and checks emitted steps. Flower points on exact machine boundaries, including `(0,0)`, are reachable; point mode does not reuse the free-velocity planner's conservative one-step boundary margin as an endpoint.

## 5. Negative startup / parking position

Startup position remains an actual measured coordinate, not a flower index. Enter negative X/Y if that is the real parking position. Confirming reference does not move or snap the payload, even in grid mode.

For normal travel through that parking area, expand X/Y minimums in **Machine settings**, for example to `−30 mm` if appropriate for the physical machine. These signed fields already support negative limits. Choose actual safe bounds rather than using the example blindly. Flower row 1/column 1 remains `(0,0)`; expanding bounds does not shift the grid.

An existing reference outside the machine rectangle is accepted by firmware, but bounded target travel may only recover inward to an in-bounds destination; it does not grant unrestricted movement from an invalid reference. Keeping parking inside correctly measured machine limits is the preferred setup. No bounds are changed automatically by this feature.

## 6. Save settings

**Apply flower grid** applies for the current session. **Apply and save defaults** also persists the optional grid configuration with the usual machine settings:

```json
{
  "motion_space": "Flower grid",
  "grid_keyboard_mode": "Continuous cursor",
  "flower_grid": {"rows": 5, "columns": 5, "spacing": 25.0}
}
```

These keys are added alongside bounds, drive, speed and servo key mode, not used as a replacement settings file. Existing files without grid keys continue in **Free** with the default editable grid. The delivered machine settings file is preserved; choose and save grid values deliberately in the UI. No reference, input cursor, pending destination or calibration is saved.

## 7. Firmware update and landing precision

Upload the updated **`firmware/Ripple_Velocity/Ripple_Velocity.ino`**, or the identical `NEMA_Motors/NEMA_Motors.ino` folder copy, then restart the UI. See the existing [flash instructions](SETUP_AND_OPERATION.md#4-upload-with-arduino-ide). No other sketch is uploaded alongside it.

The protocol stays **4** for compatibility with existing free-motion clients. The new firmware additionally reports **`CAPS GRID_TARGET`** after READY. Old protocol-4 firmware can still serve Free mode in the new UI, but Flower grid requires that capability and shows an upload message if missing. `READY 4` alone does not establish grid support or an exact flashed source revision.

The new command is `P x y speed`, an absolute logical point and requested mm/s. It runs the **same optimized pulse scheduler**, without introducing G's acceleration/braking planner. Targets are converted through the current reference/mapping to motor step counters. Each motor stops at its target count; cached repeated P commands refresh the 400 ms watchdog without restarting the move. Target updates are paced at about 10 Hz and use the latest selection, so dense grids or hand jitter cannot fill the 9600-baud link with a history of old goals. H/L remain independent of travel. V, STOP, reset, reference/configuration changes, override expiry and watchdog cancel a pending point move.

Arbitrary decimal spacing and references cannot always land at a mathematically exact coordinate on physical step hardware. The firmware chooses the nearest representable step position inside active bounds. With the current 80 steps/mm and ordinary gantry-scale coordinates, rounding at a boundary can require up to roughly **0.0125 mm per logical coordinate**; free-space rounding is often smaller. This is software step quantization, not measured physical accuracy. Large floating-point coordinates and mechanical following introduce further limits; there are no encoders.

If no nearby representable in-bounds target exists, firmware rejects it instead of moving outside limits. Path/target errors cancel the move and are shown by the UI.

## 8. Diagnostics and tests

Reports now include motion space, grid dimensions/spacing, keyboard style, input cursor, chosen flower target, capability and last P command. P heartbeats are summarized so they do not erase the useful trace. An estimated zero speed at a completed flower is normal; target and actual estimated position are distinct.

Run only synthetic tests as documented in the setup guide. Additional coverage checks nearest-flower bounds, invalid/large grids, negative reference, no movement just from enabling, both keyboard styles, short taps, hand selection, release-to-finish, immediate stop, independent servo travel, exact-boundary landings, mapping transforms and actual sketch step endpoints. CPU timing simulations distinguish software pulse rate from real motor travel.
