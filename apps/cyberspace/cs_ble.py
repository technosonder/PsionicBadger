# Bluetooth LE (HID over GATT) keyboard support.
#
# When the app starts, this scans for a keyboard and connects to it:
#   - If a keyboard was connected before, it looks only for that keyboard.
#   - Otherwise it connects to the first keyboard it finds in pairing mode
#     (advertising as discoverable, with the HID service or a keyboard
#     appearance). Once that keyboard is set up, its address is saved, so
#     the app looks for it next time.
# If nothing is found within the search window (30 s), it stops scanning.
#
# Pairing: keyboards only send keys over an encrypted (paired) link. The
# PsionicBadger firmware's psionic_ble module lets us start pairing, answers
# BTstack's "Just Works" prompt (which MicroPython's binding leaves waiting)
# and gives a passkey for keyboards that want a PIN typed on them. Without
# that module (stock firmware) we can only hope the keyboard pairs by itself.
# Pairing keys live in RAM only, so the keyboard pairs again each start-up.
#
# Keys come out of poll() in self.keys in the same form as cs_kbd: printable
# characters as 1-char strings, special keys as the cs_kbd names.

from cs_kbd import BACKSPACE, DOWN, ENTER, ESC, LEFT, RIGHT, TAB, UP

# MicroPython bluetooth IRQ event codes
_IRQ_SCAN_RESULT = 5
_IRQ_SCAN_DONE = 6
_IRQ_PERIPHERAL_CONNECT = 7
_IRQ_PERIPHERAL_DISCONNECT = 8
_IRQ_GATTC_SERVICE_RESULT = 9
_IRQ_GATTC_SERVICE_DONE = 10
_IRQ_GATTC_CHARACTERISTIC_RESULT = 11
_IRQ_GATTC_CHARACTERISTIC_DONE = 12
_IRQ_GATTC_DESCRIPTOR_RESULT = 13
_IRQ_GATTC_DESCRIPTOR_DONE = 14
_IRQ_GATTC_WRITE_DONE = 17
_IRQ_GATTC_NOTIFY = 18

_HID_SERVICE = 0x1812
_REPORT = 0x2A4D
_BOOT_KBD_INPUT = 0x2A22
_PROTOCOL_MODE = 0x2A4E
_CCCD = 0x2902
_PROP_NOTIFY = 0x10

_ADV_IND = 0          # connectable, undirected advertising
_ADV_DIRECT_IND = 1   # connectable, directed at us
_SCAN_RSP = 4

_APPEARANCE_HID = 0x03C0
_APPEARANCE_KEYBOARD = 0x03C1

WINDOW_MS = 30000     # how long to search when the app starts
_CONNECT_MS = 8000    # give up on one connection attempt after this
_NAME_WAIT_MS = 400   # wait this long for a scan response with the name
_SETUP_MS = 20000     # give up on discovery + subscribing after this
_PAIR_MS = 12000      # wait this long for encryption before trying anyway
_PIN_MS = 60000       # ... or this long once a PIN is shown
_PAIR_REASONS = {1: "PIN entry failed", 3: "needs a PIN or security we lack",
                 4: "wrong PIN?", 5: "pairing not supported", 8: "keyboard said no"}
_RETRY_MS = 1500      # retry a refused subscribe after this (pairing)
_RETRIES = 4
_MAX_INPUTS = 4
_REPEAT_DELAY = 450
_REPEAT_RATE = 45

# HID keyboard usage -> (plain, shifted). US layout.
_KEYMAP = {
    0x28: (ENTER, ENTER), 0x29: (ESC, ESC), 0x2A: (BACKSPACE, BACKSPACE),
    0x2B: (TAB, TAB), 0x2C: (" ", " "), 0x2D: ("-", "_"), 0x2E: ("=", "+"),
    0x2F: ("[", "{"), 0x30: ("]", "}"), 0x31: ("\\", "|"), 0x32: ("#", "~"),
    0x33: (";", ":"), 0x34: ("'", '"'), 0x35: ("`", "~"), 0x36: (",", "<"),
    0x37: (".", ">"), 0x38: ("/", "?"), 0x4C: (BACKSPACE, BACKSPACE),
    0x4F: (RIGHT, RIGHT), 0x50: (LEFT, LEFT), 0x51: (DOWN, DOWN), 0x52: (UP, UP),
    0x54: ("/", "/"), 0x55: ("*", "*"), 0x56: ("-", "-"), 0x57: ("+", "+"),
    0x58: (ENTER, ENTER), 0x62: ("0", "0"), 0x63: (".", "."),
}
for _i, _c in enumerate("1234567890"):
    _KEYMAP[0x1E + _i] = (_c, "!@#$%^&*()"[_i])
for _i in range(9):
    _KEYMAP[0x59 + _i] = (str(_i + 1), str(_i + 1))
_CAPS_LOCK = 0x39


def addr_str(addr):
    return ":".join("%02x" % b for b in addr)


def addr_bytes(text):
    return bytes(int(p, 16) for p in text.split(":"))


def parse_adv(data):
    # Returns (flags, name, appearance, has_hid_uuid) from advertising data.
    flags = 0
    name = None
    appearance = None
    hid = False
    i = 0
    n = len(data)
    while i + 1 < n:
        length = data[i]
        if length == 0 or i + 1 + length > n:
            break
        kind = data[i + 1]
        body = data[i + 2:i + 1 + length]
        if kind == 0x01 and body:
            flags = body[0]
        elif kind in (0x08, 0x09):
            try:
                name = bytes(body).decode()
            except Exception:  # noqa: BLE001 - name is only cosmetic
                name = None
        elif kind == 0x19 and len(body) >= 2:
            appearance = body[0] | (body[1] << 8)
        elif kind in (0x02, 0x03):
            for j in range(0, len(body) - 1, 2):
                if (body[j] | (body[j + 1] << 8)) == _HID_SERVICE:
                    hid = True
        i += 1 + length
    return flags, name, appearance, hid


def is_pairing_keyboard(adv_type, data):
    # A keyboard in pairing mode advertises connectable and discoverable,
    # with a keyboard appearance or the HID service (and not a mouse etc).
    if adv_type != _ADV_IND:
        return False
    flags, _, appearance, hid = parse_adv(data)
    if not flags & 0x03:          # LE Limited or General Discoverable
        return False
    if appearance == _APPEARANCE_KEYBOARD:
        return True
    if appearance is not None and 0x03C0 <= appearance <= 0x03CF and appearance != _APPEARANCE_HID:
        return False              # mouse, joystick, gamepad, ...
    return hid


# Little-endian Bluetooth base UUID (0000xxxx-0000-1000-8000-00805F9B34FB)
_BASE_LE = bytes((0xFB, 0x34, 0x9B, 0x5F, 0x80, 0x00, 0x00, 0x80, 0x00, 0x10, 0x00, 0x00))


def uuid_key(raw):
    # A UUID's raw little-endian bytes -> an int for 16/32-bit UUIDs (and
    # 128-bit ones in the Bluetooth base range), else the bytes.
    b = bytes(raw)
    if len(b) in (2, 4):
        return int.from_bytes(b, "little")
    if len(b) == 16 and b[:12] == _BASE_LE:
        return int.from_bytes(b[12:], "little")
    return b


def _copy(x):
    # Every argument object only lives while the IRQ handler runs: the
    # memoryviews point into a reused buffer, and a UUID is a temporary on
    # the C stack. Copy them before queueing: memoryviews as bytes, UUIDs
    # as plain numbers (uuid_key).
    if isinstance(x, memoryview):
        return bytes(x)
    if isinstance(x, (int, str, bytes)) or x is None:
        return x
    try:
        return ("uuid", uuid_key(x))   # a bluetooth.UUID (buffer protocol)
    except TypeError:
        return x


class BleKeyboard:
    def __init__(self, bt, ticks, saved=None, on_save=None, pairing=None):
        # bt is the bluetooth module, ticks() returns milliseconds,
        # saved is {"addr": "aa:bb:..", "type": 0|1, "name": str} or None,
        # on_save(saved_or_None) is called when that changes, pairing is the
        # firmware's psionic_ble module (or None).
        self._bt = bt
        self._pl = pairing
        self.prompt = None        # e.g. a PIN to type on the keyboard
        self._ticks = ticks
        self.saved = saved if saved and saved.get("addr") else None
        self._on_save = on_save
        self._ble = None
        self._q = []
        self.keys = []
        self.notes = []           # (message, is_error) for the app to show
        self.state = "off"        # off, scan, connect, setup, ready, closing, idle
        self.name = ""
        self._reset_conn()
        self._search_until = 0
        self._closing_until = 0
        self._want_new = False
        self._names = {}
        self._skip = set()

    # ---- public ---------------------------------------------------------

    @property
    def present(self):
        return self.state == "ready"

    @property
    def searching(self):
        if self.state == "closing":
            return self._ticks() < self._search_until
        return self.state in ("scan", "connect", "setup")

    def start(self, window_ms=WINDOW_MS):
        # Turn Bluetooth on and search for the saved keyboard, or for a new
        # one in pairing mode if none is saved.
        if self._activate():
            self._search(not self.saved, window_ms)

    def pair(self, window_ms=WINDOW_MS):
        # Search for a new keyboard in pairing mode, ignoring the saved one.
        self._drop()
        self._stop_scan()
        if self._activate():
            self._search(True, window_ms)

    def forget(self):
        self._drop()
        self._stop_scan()
        self.state = "idle" if self._ble else "off"
        if self.saved:
            self.saved = None
            if self._on_save:
                self._on_save(None)

    def describe(self):
        if self.state == "ready":
            return "ble: " + (self.name or "keyboard") + " connected"
        if self.searching:
            what = "new keyboard" if self._want_new else (self.saved.get("name") or self.saved["addr"])
            left = max(0, self._search_until - self._ticks()) // 1000
            return "ble: looking for " + what + " (" + str(left) + "s)"
        if self.state == "off":
            return "ble: off"
        return "ble: not connected" + (" (saved: " + (self.saved.get("name") or self.saved["addr"]) + ")" if self.saved else "")

    def poll(self):
        self.keys = []
        q = self._q
        self._q = []
        for ev in q:
            try:
                self._handle(ev[0], ev[1])
            except Exception as e:  # noqa: BLE001 - never take the app down
                self._note("ble: " + (str(e) or type(e).__name__), True)
                self._drop()
                self._resume()
        self._timers()
        return bool(self.keys)

    # ---- internals --------------------------------------------------------

    def _activate(self):
        if self._ble is not None:
            return True
        try:
            ble = self._bt.BLE()
            ble.active(True)
            ble.irq(self._irq)
            if self._pl:
                self._pl.setup()
        except Exception as e:  # noqa: BLE001 - no radio: carry on without
            self._note("ble: unavailable (" + (str(e) or type(e).__name__) + ")", True)
            return False
        self._ble = ble
        return True

    def _note(self, msg, err=False):
        self.notes.append((msg, err))

    def _u(self, n):
        # what _copy() turns a UUID argument into
        return ("uuid", n)

    def _irq(self, event, data):
        self._q.append((event, tuple(_copy(d) for d in data)))

    def _reset_conn(self):
        self._conn = None
        self._target = None       # (addr_type, addr) being connected
        self._cand = None         # (addr_type, addr, deadline)
        self._connect_until = 0
        self._setup_until = 0
        self._svc = None
        self._chars = []          # (value_handle, end_handle, props, uuid)
        self._cccds = []
        self._writes = []
        self._tries = 0
        self._retry_at = 0
        self._hold = False        # writes wait for the link to be encrypted
        self._pair_until = 0
        self._pin = None
        self.prompt = None
        self._inputs = set()
        self._held = ()
        self._caps = False
        self._rep_key = None
        self._rep_at = 0

    def _search(self, want_new, window_ms):
        self._want_new = want_new
        self._search_until = self._ticks() + window_ms
        self._names = {}
        self._skip = set()        # devices found not to be keyboards
        if self.state != "closing":
            self._scan()

    def _scan(self):
        left = self._search_until - self._ticks()
        if left <= 0:
            self._give_up()
            return
        self.state = "scan"
        try:
            # active scan so the scan response (with the name) comes back
            self._ble.gap_scan(left, 30000, 30000, True)
        except OSError as e:
            self._note("ble: scan failed (" + str(e) + ")", True)
            self.state = "idle"

    def _stop_scan(self):
        if self._ble is not None and self.state == "scan":
            try:
                self._ble.gap_scan(None)
            except OSError:
                pass

    def _give_up(self):
        self._stop_scan()
        self.state = "idle"
        if self._want_new:
            self._note("ble: no keyboard in pairing mode found")
        else:
            self._note("ble: " + (self.saved.get("name") or "saved keyboard") + " not found")

    def _resume(self):
        # After a failed attempt, keep searching if the window allows.
        if self.state == "closing":
            return                # resumes once the old link has gone
        if self._ble is not None and self._ticks() < self._search_until:
            self._scan()
        elif self.state != "idle":
            self._give_up()

    def _drop(self):
        # Close the connection (or attempt). If a link was up, wait for its
        # disconnect event before scanning or connecting again: the stack
        # has room for only one connection.
        had_link = self._conn is not None
        if self._ble is not None:
            if self._conn is not None:
                try:
                    self._ble.gap_disconnect(self._conn)
                except OSError:
                    pass
            elif self.state == "connect":
                try:
                    self._ble.gap_connect(None)
                except OSError:
                    pass
        self._reset_conn()
        if had_link and self._ble is not None:
            self.state = "closing"
            self._closing_until = self._ticks() + 3000

    def _connect(self, addr_type, addr):
        self._stop_scan()
        self.state = "connect"
        self._connect_until = self._ticks() + _CONNECT_MS
        self._target = (addr_type, addr)
        try:
            self._ble.gap_connect(addr_type, addr)
        except OSError as e:
            self._note("ble: connect failed (" + str(e) + ")", True)
            self._reset_conn()
            self._resume()

    def _timers(self):
        now = self._ticks()
        st = self.state
        if st == "closing" and now >= self._closing_until:
            self.state = "wait"   # disconnect event never came: carry on
            self._resume()
        elif st == "scan" and self._cand and now >= self._cand[2]:
            addr_type, addr, _ = self._cand
            self._cand = None
            self._connect(addr_type, addr)
        elif st == "scan" and now >= self._search_until + 1000:
            # SCAN_DONE didn't arrive: stop anyway
            self._give_up()
        elif st == "connect" and now >= self._connect_until:
            try:
                self._ble.gap_connect(None)
            except OSError:
                pass
            self._reset_conn()
            self._resume()
        elif st == "setup":
            if now >= self._setup_until:
                self._note("ble: keyboard setup timed out", True)
                self._drop()
                self._resume()
            elif self._pl and self._conn is not None and not self._pairing(now):
                pass
            elif self._retry_at and now >= self._retry_at:
                self._retry_at = 0
                self._next_write()
        elif st == "ready" and self._rep_key is not None and now >= self._rep_at:
            if self._rep_key[0] in self._held:
                self.keys.append(self._rep_key[1])
                self._rep_at = now + _REPEAT_RATE
            else:
                self._rep_key = None

    def _handle(self, ev, d):
        if ev == _IRQ_SCAN_RESULT:
            self._scan_result(*d)
        elif ev == _IRQ_SCAN_DONE:
            if self.state == "scan" and not self._cand:
                if self._ticks() < self._search_until - 200:
                    self._scan()      # ended early: scan for the rest
                else:
                    self._give_up()
        elif ev == _IRQ_PERIPHERAL_CONNECT:
            conn, addr_type, addr = d
            if self.state != "connect":
                self._ble.gap_disconnect(conn)
                return
            self._conn = conn
            self._target = (addr_type, addr)
            self.state = "setup"
            self._setup_until = self._ticks() + _SETUP_MS
            if self._pl:
                # pair while discovery runs (discovery needs no encryption)
                self._pair_until = self._ticks() + _PAIR_MS
                self._pl.pair(conn)
            self._ble.gattc_discover_services(conn, self._bt.UUID(_HID_SERVICE))
        elif ev == _IRQ_PERIPHERAL_DISCONNECT:
            conn = d[0]
            was = self.state
            if self._conn is not None and conn != self._conn:
                return
            self._reset_conn()
            if was == "closing":
                self.state = "wait"
                self._resume()
            elif was == "ready":
                self._note("ble: " + (self.name or "keyboard") + " disconnected", True)
                # look for it again (it may just have gone to sleep)
                self._search(False, WINDOW_MS)
            elif was in ("connect", "setup"):
                self._resume()
        elif ev == _IRQ_GATTC_SERVICE_RESULT:
            conn, start, end, uuid = d
            if uuid == self._u(_HID_SERVICE):
                self._svc = (start, end)
        elif ev == _IRQ_GATTC_SERVICE_DONE:
            if self._svc is None:
                self._note("ble: " + self._who() + " has no keyboard service", True)
                self._skip.add(bytes(self._target[1]))   # don't try it again
                self._drop()
                self._resume()
                return
            self._ble.gattc_discover_characteristics(self._conn, self._svc[0], self._svc[1])
        elif ev == _IRQ_GATTC_CHARACTERISTIC_RESULT:
            # this firmware sends end_handle where older ones sent def_handle
            conn, end_handle, value_handle, props, uuid = d
            self._chars.append((value_handle, end_handle, props, uuid))
        elif ev == _IRQ_GATTC_CHARACTERISTIC_DONE:
            self._ble.gattc_discover_descriptors(self._conn, self._svc[0], self._svc[1])
        elif ev == _IRQ_GATTC_DESCRIPTOR_RESULT:
            conn, handle, uuid = d
            if uuid == self._u(_CCCD):
                self._cccds.append(handle)
        elif ev == _IRQ_GATTC_DESCRIPTOR_DONE:
            self._plan()
        elif ev == _IRQ_GATTC_WRITE_DONE:
            conn, handle, status = d
            if self.state != "setup" or not self._writes or handle != self._writes[0][0]:
                return
            if status == 0:
                self._writes.pop(0)
                self._tries = 0
                self._next_write()
            else:
                # 5 / 15: insufficient authentication / encryption. The
                # keyboard is probably still pairing: try again shortly.
                self._tries += 1
                if self._tries > _RETRIES:
                    self._note("ble: keyboard refused (error " + str(status) + ")", True)
                    self._drop()
                    self._resume()
                else:
                    self._retry_at = self._ticks() + _RETRY_MS
        elif ev == _IRQ_GATTC_NOTIFY:
            conn, handle, data = d
            if self.state == "ready" and handle in self._inputs:
                self._report(data)

    def _scan_result(self, addr_type, addr, adv_type, rssi, data):
        key = bytes(addr)
        if adv_type == _SCAN_RSP or adv_type == _ADV_IND:
            name = parse_adv(data)[1]
            if name:
                if len(self._names) > 24:
                    self._names = {}
                self._names[key] = name
                if self._cand and self._cand[1] == key:
                    # got the name: connect straight away
                    self._cand = (self._cand[0], key, 0)
        if self._cand or self.state != "scan":
            return
        if key in self._skip:
            return
        if self._want_new:
            if not is_pairing_keyboard(adv_type, data):
                return
        else:
            if addr_str(key) != self.saved["addr"] or adv_type not in (_ADV_IND, _ADV_DIRECT_IND):
                return
        wait = 0 if key in self._names else _NAME_WAIT_MS
        self._cand = (addr_type, key, self._ticks() + wait)

    def _plan(self):
        # Pick the input reports to subscribe to and queue the writes.
        chars = sorted(self._chars)
        svc_end = self._svc[1]
        boot = [c for c in chars if c[3] == self._u(_BOOT_KBD_INPUT) and c[2] & _PROP_NOTIFY]
        reports = [c for c in chars if c[3] == self._u(_REPORT) and c[2] & _PROP_NOTIFY]
        mode = [c for c in chars if c[3] == self._u(_PROTOCOL_MODE)]
        inputs = (boot + reports)[:_MAX_INPUTS]
        if not inputs:
            self._note("ble: keyboard has no key reports", True)
            self._drop()
            self._resume()
            return
        writes = []
        if boot and mode:
            # boot protocol: fixed 8-byte reports, no report map needed
            writes.append((mode[0][0], b"\x00", 0))
        for value, end, _, _ in inputs:
            # the characteristic's descriptors lie in (value, end]
            if not value < end <= svc_end:
                end = svc_end
            cccd = None
            for h in sorted(self._cccds):
                if value < h <= end:
                    cccd = h
                    break
            if cccd is None:
                cccd = value + 1  # the usual place
            writes.append((cccd, b"\x01\x00", 1))
            self._inputs.add(value)
        self._writes = writes
        if self._pl and not self._pl.encrypted(self._conn):
            self._hold = True     # _pairing() releases the writes
        else:
            self._next_write()

    def _pairing(self, now):
        # Called each frame during setup when the firmware can pair. Returns
        # False if the connection was dropped.
        pl = self._pl
        pin = pl.passkey()
        if pin != self._pin:
            self._pin = pin
            if pin is not None:
                self.prompt = "PIN: type %06d + Enter on keyboard" % pin
                self._note("ble: type %06d then Enter on the keyboard" % pin)
                self._setup_until = max(self._setup_until, now + _PIN_MS)
                self._pair_until = max(self._pair_until, now + _PIN_MS)
            else:
                self.prompt = None
        res = pl.result()
        if res is not None and res[0] != 0:
            reason = res[1]
            self._note("ble: pairing failed (" + _PAIR_REASONS.get(reason, "reason " + str(reason)) + ")", True)
            self._drop()
            self._resume()
            return False
        if self._hold:
            encrypted = pl.encrypted(self._conn)
            if encrypted or now >= self._pair_until:
                # paired, or not yet but try anyway: a refusal is retried
                self._hold = False
                self.prompt = None
                self._next_write()
        return True

    def _next_write(self):
        while self._writes:
            handle, value, mode = self._writes[0]
            try:
                self._ble.gattc_write(self._conn, handle, value, mode)
            except OSError:
                # stack busy (pairing in progress): try again shortly
                self._retry_at = self._ticks() + _RETRY_MS
                return
            if mode == 1:
                return            # wait for WRITE_DONE
            self._writes.pop(0)   # write without response: no event
        self._ready()

    def _who(self):
        key = bytes(self._target[1]) if self._target else b""
        return self._names.get(key) or (addr_str(key) if key else "device")

    def _ready(self):
        addr_type, addr = self._target
        key = bytes(addr)
        self.name = self._names.get(key) or (self.saved or {}).get("name") or ""
        self.state = "ready"
        self.prompt = None
        self._note("ble: " + (self.name or addr_str(key)) + " connected")
        saved = {"addr": addr_str(key), "type": addr_type, "name": self.name}
        if saved != self.saved:
            self.saved = saved
            if self._on_save:
                self._on_save(saved)

    def _report(self, data):
        if len(data) < 8:
            return                # consumer keys, battery etc: not typing
        mod = data[0]
        pressed = tuple(k for k in data[2:8] if k)
        if 0x01 in pressed:
            return                # rollover error: too many keys held
        shift = bool(mod & 0x22)
        ctrl = bool(mod & 0x11)
        for k in pressed:
            if k in self._held:
                continue
            if k == _CAPS_LOCK:
                self._caps = not self._caps
                continue
            out = None
            if 0x04 <= k <= 0x1D:
                c = chr(ord("a") + k - 0x04)
                out = c.upper() if shift != self._caps else c
            elif k in _KEYMAP:
                out = _KEYMAP[k][1 if shift else 0]
            if out is None or (ctrl and len(out) == 1):
                continue
            self.keys.append(out)
            self._rep_key = (k, out)
            self._rep_at = self._ticks() + _REPEAT_DELAY
        self._held = pressed
