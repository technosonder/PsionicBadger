# PsionicBadger

A Psion 5-inspired clamshell housing for the Pimoroni Badgeware boards, with an M5Stack CardKB2 keyboard, plus modified firmware to suit it.

The print files for the housing will be added to this repo soon.

## What the firmware changes

In the housing the board is mounted upside down, and closing the lid presses the **B** button. The modified firmware handles both:

- **The display is rotated 180°**, so it is the right way up in the housing.
- **The buttons are swapped to match.** A and C swap, and UP and DOWN swap, so each button still does what its position suggests. B is unchanged.
- **Holding B for 1.5 seconds puts the badge to sleep.** Closing the lid holds B down, so the badge sleeps when you close it. It wakes again when you open the lid and B is released.
- **The menu launches an app when you let go of a short B press**, rather than as soon as B goes down. This stops a closing lid from launching whatever app is highlighted.
- **Bluetooth keyboards can pair (Tufty only).** A small `psionic_ble` module answers the Bluetooth stack's pairing prompts, which stock MicroPython leaves waiting, and can show a PIN. Apps such as [Cyberspace](apps/cyberspace/) use it to connect to Bluetooth LE keyboards.

Everything else is unchanged from Pimoroni's standard firmware.

## Which file do I need?

Download the file for your board from the [`firmware`](firmware/) folder. Each board has two versions:

| Board | Firmware only (keeps your apps) | With filesystem (resets apps) |
|---|---|---|
| Tufty 2350 | [`psionicbadger-tufty.uf2`](firmware/psionicbadger-tufty.uf2) | [`psionicbadger-tufty-with-filesystem.uf2`](firmware/psionicbadger-tufty-with-filesystem.uf2) |
| Badger 2350 | [`psionicbadger-badger.uf2`](firmware/psionicbadger-badger.uf2) | [`psionicbadger-badger-with-filesystem.uf2`](firmware/psionicbadger-badger-with-filesystem.uf2) |
| Blinky 2350 | [`psionicbadger-blinky.uf2`](firmware/psionicbadger-blinky.uf2) | [`psionicbadger-blinky-with-filesystem.uf2`](firmware/psionicbadger-blinky-with-filesystem.uf2) |

**Use the "with filesystem" file the first time you install.** The change to the menu's B button lives in the menu app, which is stored with the apps, so only this version includes it.

> [!WARNING]
> The "with filesystem" file **erases everything stored on the badge**, including any apps you added and your WiFi settings in `secrets.py`. Copy anything you want to keep off the badge first (see [Installing apps](#installing-apps-and-configuring-wifi)).

The "firmware only" file updates the firmware and leaves your apps and files alone. Use it if you have already installed the "with filesystem" version once and just want a firmware update. If you only ever install "firmware only", everything else works but the menu keeps the stock behaviour, so closing the lid can launch the highlighted app.

## Installing the firmware

1. Connect the badge to your computer with a USB-C data cable.
2. Turn the badge so the back of the board is facing you.
3. Press and hold the **BOOT** button, at the far left.
4. While holding BOOT, briefly tap the **RESET** button, just to the right of BOOT. Then release BOOT.
5. A drive named **RP2350** appears on your computer.
6. Drag and drop the `.uf2` file onto the RP2350 drive.
7. The drive disappears and the badge restarts into the menu, the right way up for the housing.

If the RP2350 drive doesn't appear, try another USB cable: some cables only carry power.

## Installing apps and configuring WiFi

1. Connect the badge to your computer with a USB-C data cable.
2. Double-tap the **RESET** button on the back of the board.
3. A drive named **Tufty2350**, **Badger2350** or **Blinky2350** (depending on your board) appears.
4. To install an app, copy its folder into `apps`. To set up WiFi, edit `secrets.py` and fill in your WiFi details.
5. Safely eject the drive. The badge restarts into the menu.

For the Badgeware API and app development, see Pimoroni's docs at [badgewa.re/docs](https://badgewa.re/docs).

## Apps

Apps made for the PsionicBadger are in [`apps/`](apps/). Install one by copying its folder into `apps` on the badge, as described above.

- [**Cyberspace**](apps/cyberspace/) (Tufty): a terminal-style client for the [cyberspace.online](https://cyberspace.online) social network. Use the badge buttons to move around and the keyboard to sign in, write entries and reply.

## Going back to standard firmware

Follow [Installing the firmware](#installing-the-firmware) with Pimoroni's standard `.uf2` for your board instead:

- Tufty: [pimoroni/tufty2350 releases](https://github.com/pimoroni/tufty2350/releases/latest)
- Badger: [pimoroni/badger2350 releases](https://github.com/pimoroni/badger2350/releases/latest)
- Blinky: [pimoroni/blinky2350 releases](https://github.com/pimoroni/blinky2350/releases/latest)

## Status and known issues

- **Tufty**: tested on hardware.
- **Badger and Blinky**: built from the same changes, but **not yet tested on hardware**. Please open an issue to report how they work.
- On Badger, the e-paper display keeps showing its last image while the badge sleeps. This uses no power.
- In any app, closing the lid sends that app one B press before the badge sleeps.
- Apps that need B held down for 1.5 seconds or longer will put the badge to sleep. Apps can turn this off with `badge.lid_sleep_enabled = False`.
- Power use while asleep with the lid closed is slightly higher than standard sleep, because the held B button draws a small current. This is estimated at 50–100 µA and has not been measured.

## For developers

The firmware is Pimoroni's Badgeware firmware ([Tufty](https://github.com/pimoroni/tufty2350), [Badger](https://github.com/pimoroni/badger2350), [Blinky](https://github.com/pimoroni/blinky2350)) with a patch applied for each board. The patches are in [`patches/`](patches/), named `<board>-clamshell.patch`. The Pimoroni release each board is built from is pinned in [`patches/upstream.json`](patches/upstream.json).

Each patch has switches in the board header (`board/pimoroni_<board>2350.h`):

- `BW_BUTTONS_ROTATED` turns the button swap on or off on every board.
- On Tufty, `BW_DISPLAY_FLIP_ROWS` and `BW_DISPLAY_FLIP_COLS` control the rotation.
- On Badger and Blinky, `BW_DISPLAY_ROTATE_180` controls it.

Apps can use these additions:

- `badge.b_tapped()` is true on the frame B is released after a short press.
- `badge.sleep_until_lid_open()` puts the badge to sleep straight away.
- `badge.woken_by_lid()` reports whether opening the lid woke the badge.
- `badge.lid_sleep_enabled` and `badge.lid_sleep_ms` turn hold-to-sleep off or change how long B must be held.

Two GitHub Actions workflows keep the `.uf2` files up to date:

- [Build firmware](.github/workflows/build-firmware.yml) builds the `.uf2` files. For each board it checks out Pimoroni's firmware at the pinned release, applies the board's patch and runs Pimoroni's build script. When a patch or `upstream.json` changes on `main`, it rebuilds the files and commits them to `firmware/`. You can also run it by hand from the Actions tab.
- [Check for new Pimoroni releases](.github/workflows/check-upstream.yml) runs daily. When Pimoroni publishes a new stable release for a board (previews are ignored), it tries that board's patch against it:
  - If the patch applies, it opens a pull request that updates `upstream.json`, and the new `.uf2` files are built and added to that pull request. Flash and test them before merging. Merging publishes them to `firmware/`.
  - If the patch doesn't apply, it opens an issue saying which files need updating.

## Licence

This project is licensed under Apache 2.0 ([`LICENSE`](LICENSE)). The firmware and patches are derived from Pimoroni's Badgeware firmware, which is under the MIT licence ([`firmware/LICENSE`](firmware/LICENSE)).
