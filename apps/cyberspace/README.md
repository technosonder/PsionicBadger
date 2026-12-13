# Cyberspace

A terminal-style client for [cyberspace.online](https://cyberspace.online), the text-first social network, built for the PsionicBadger. Read the feed, open entries and their replies, and write entries and replies on the CardKB2 keyboard. It all appears on a 40 × 20 orange-on-black terminal.

![The feed, an entry with replies, and writing a reply](preview.png)

*Screens rendered from the app's own drawing code on a PC, with made-up sample posts.*

It's made for the **Tufty 2350** in the PsionicBadger housing. The Badger's e-paper and the Blinky's LED matrix can't redraw fast enough for typing.

## Install

1. Connect the badge to your computer and double-tap **RESET** on the back of the board. A drive named **Tufty2350** appears.
2. Copy this `cyberspace` folder into the drive's `apps` folder.
3. Open `secrets.py` on the drive and make sure your WiFi details are filled in.
4. Safely eject the drive. **Cyberspace** appears in the menu.

The keyboard must be in **I2C mode**, which is its factory setting. If it has been switched to another mode, press **Fn + Sym + 1** on the keyboard (the white LED blinks once), then press its **RST** button.

## Bluetooth keyboard

You can also type on a Bluetooth LE keyboard, on its own or alongside the CardKB2. This needs the PsionicBadger Tufty firmware from December 2026 or later, which adds the pairing support keyboards need. On older or stock firmware the app still finds the keyboard, but most keyboards then refuse to connect, with `keyboard refused (error 5)`.

- **First time:** put the keyboard in pairing mode, then open Cyberspace. For the first 30 seconds the app searches, and it connects to the first keyboard it finds in pairing mode. Mice and other Bluetooth devices are ignored. The boot log, or the bar at the bottom, shows `ble: <name> connected`, and `bt` appears in the title bar.
- **If the keyboard asks for a PIN,** the bar at the bottom shows `PIN: type 123456 + Enter on keyboard`, with a different number each time. Type that number on the keyboard and press Enter. You have a minute.
- **After that:** the app saves the keyboard and looks only for it each time it starts, again for up to 30 seconds. The keyboard doesn't need to be in pairing mode, but it must be awake, so press a key on it if it doesn't connect.
- **If nothing is found** within 30 seconds, the app stops searching. Use `bt pair` to search again.
- **If the keyboard disconnects** (most go to sleep after a while), the app looks for it for another 30 seconds. Press a key to wake it.

| Command | What it does |
|---|---|
| `bt` | Show the keyboard's status |
| `bt pair` | Search for 30 seconds for a new keyboard in pairing mode, and save it instead |
| `bt forget` | Disconnect and forget the saved keyboard |

Logging out doesn't forget the keyboard. It is saved separately, in `/state/cyberspace_ble.json`.

Limits:
- **The pairing isn't remembered across restarts.** The firmware keeps pairing keys in memory only, so the keyboard pairs again each time the app starts. Keyboards without a PIN do this automatically. PIN keyboards ask for a new PIN each time. A keyboard that only reconnects to hosts it remembers might need to be put back in pairing mode each time.
- **Older-style pairing only.** The firmware supports "legacy" pairing, which almost all keyboards accept. A keyboard that insists on LE Secure Connections is refused, and the app says why.
- **US layout.** Keys are read as a US keyboard, so some symbols are in different places on other layouts. For example, on a UK keyboard Shift+2 gives `@`, not `"`.
- Media keys and other special keys are ignored.

## Signing in

You sign in with your cyberspace.online email address and password. The site's API only accepts accounts with a **verified email address**.

The first time you open the app, type your email, press **Enter**, then type your password and press **Enter**. The app keeps you signed in after that, so you only need to do this once.

If you'd rather not type them, you can add them to `secrets.py` instead:

```python
CYBERSPACE_EMAIL = "you@example.com"
CYBERSPACE_PASSWORD = "your password"
```

> [!NOTE]
> The app never saves the password you type. It keeps only the sign-in tokens the site issues, in `/state/cyberspace.json` on the badge. Anyone who can open the badge's drive can read that file, and `secrets.py` too if you put your password there. Use the `logout` command to delete the tokens.

## Using it

| Button | In the feed | In an entry | While writing |
|---|---|---|---|
| UP / DOWN | Move up and down the feed (hold to repeat) | Scroll | |
| B | Open the selected entry | Page down | |
| C | Write a new entry | Reply to this entry | Send (asks you to confirm) |
| A | Refresh the feed | Back to the feed | Cancel |

Holding B for 1.5 seconds still puts the badge to sleep, so closing the lid works as usual. Press **HOME** to return to the menu.

Scroll to the bottom of the feed or of an entry's replies and older ones load automatically.

### Commands

Start typing on the keyboard in the feed, an entry or the help screen and a `>` command line opens at the bottom. Press **Enter** to run the command or **Esc** to close it. Press **?** on its own to open help.

| Command | What it does |
|---|---|
| `new` | Write a new entry |
| `reply` | Reply to the open entry, or the selected one in the feed |
| `open N` | Open entry number N in the feed |
| `refresh` | Reload the feed |
| `top` | Jump back to the newest entry |
| `whoami` | Show who is signed in |
| `logout` | Sign out and delete the saved tokens |
| `bt`, `bt pair`, `bt forget` | Bluetooth keyboard: status, pair a new one, forget it ([see above](#bluetooth-keyboard)) |
| `help` | List the buttons and commands |

### Writing

Type your entry or reply. **Enter** starts a new line and **Backspace** deletes. Press **C** to send: the bar at the bottom asks *send it?*, and **C** again (or Enter) sends it. Press **A** or **Esc** to cancel.

Entries are sent as plain text. In other people's entries, curly quotes and dashes are shown as their plain equivalents, and emoji and other characters the badge's font doesn't have are shown as `?`.

## How it works

- **`cs_api.py`** talks to the public API at `https://api.cyberspace.online/v1`, following the open-source [Cyberspace OpenTUI](https://github.com/unremarkablegarden/cyberspace-opentui) client. It sends one request at a time through the firmware's non-blocking `AsyncFetch`, so the screen keeps updating while it waits. When the session token expires it refreshes it and retries the request.
- **`cs_ble.py`** connects to a Bluetooth LE keyboard using the HID over GATT profile: it scans, connects, pairs, finds the keyboard's input reports and subscribes to them. It switches the keyboard to the simple "boot" report format where it can, then turns key reports into characters. Pairing uses the firmware's `psionic_ble` module, which handles the Bluetooth stack's pairing prompts that MicroPython leaves unanswered (see `patches/tufty-clamshell.patch`).
- **`cs_kbd.py`** reads the CardKB2 at I2C address `0x5F` on the Qw/ST port. It reads one byte at a time, where 0 means no key. If the keyboard is unplugged it keeps checking every couple of seconds.
- **`cs_term.py`** draws a fixed character grid. The badge's fonts are proportional, so each character is centred in its own 8 × 12 cell, using the built-in Teatime font.
- **`cs_text.py`** converts Markdown to plain text, wraps words and formats timestamps ("5m", "3h", "Dec 13"). The clock is set over NTP when the app starts.

The app redraws the screen only when something changes, not every frame.

## Status

These parts have been tested on a PC, with the badge's screen, buttons, keyboard and network simulated:
- the screens and controls
- the sign-in, feed, reply, posting and token-refresh flows, against sample data in the API's documented format

The live API's address and error format were checked directly. The app hasn't yet been run on a badge or signed in to a real account.

Bluetooth was tested against a simulated radio, set up the way this firmware's Bluetooth stack works. The tests covered:
- first pairing
- typing, with Shift, Caps Lock and key repeat
- disconnecting and reconnecting
- restarting with a saved keyboard
- `bt pair` and `bt forget`
- a keyboard that refuses to pair
- pairing without a PIN, with a PIN, with a wrong PIN, and a keyboard that never finishes pairing
- the 30-second timeout

It hasn't been tried with a real Bluetooth keyboard yet.
