# PsionicBadger
A Psion 5MX inspired housing and firmware for the Pimoroni Badgeware series of dev boards.

Currently targets the Tufty 2350.

> Work in progress. Housing STLs and build/assembly instructions to follow.

## Layout

| Path | Contents |
|---|---|
| `firmware/` | Patched copy of [pimoroni/tufty2350](https://github.com/pimoroni/tufty2350) |
| `patches/tufty-clamshell.patch` | The same changes as a diff, for re-applying to newer upstream firmware |

## Firmware changes

Based on upstream commit `ee84772` (2026-09-23). Not yet compiled or tested on hardware.

- **Display rotated 180°**: the board is mounted upside down. Set in the panel controller, so there is no per-frame cost. Switches: `BW_DISPLAY_FLIP_ROWS` / `BW_DISPLAY_FLIP_COLS` in `firmware/board/pimoroni_tufty2350.h`.
- **Buttons remapped to match**: A and C swap, UP and DOWN swap, and B is unchanged. Switch: `BW_BUTTONS_ROTATED` in the same header.
- **Close the lid to sleep**: closing the case holds B down. Holding B for 1.5 s (`badge.lid_sleep_ms`) puts the badge into deep sleep, and releasing B (opening the case) wakes it. The new calls are `powman.sleep_until_lid_open()`, `badge.sleep_until_lid_open()`, `badge.woken_by_lid()` and `powman.WAKE_LID_OPEN`. The stock `badge.sleep()` can't do this because a held B blocks its button wake.
- **Menu launches on a short B tap**: the menu launches when B is released after a short press, not as soon as it is pressed, so closing the lid doesn't launch the highlighted app. Apps can use `badge.b_tapped()` to do the same.

### Known caveats

- In any app, closing the lid sends that app one B press before the badge sleeps. Apps that use a long B hold also trigger sleep; set `badge.lid_sleep_enabled = False` in those apps.
- Sleep current with the lid closed is higher than stock, because B's pull-up is shorted to ground through the button. This is estimated at 50–100 µA and has not been measured.

## Building

See `firmware/README.md` (upstream build instructions).

## Licence

This project is licensed under Apache 2.0 (`LICENSE`). The firmware under `firmware/` is derived from Pimoroni's and stays under its MIT licence (`firmware/LICENSE`).
