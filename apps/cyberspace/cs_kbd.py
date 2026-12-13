# M5Stack CardKB2 (and CardKB v1.1) over I2C.
#
# In I2C mode the keyboard answers a 1-byte read at address 0x5F with the
# last key pressed, or 0 when there is none. The CardKB2 must be in I2C mode:
# press Fn + Sym + 1 on it (the white LED blinks once), then its RST button.

I2C_ADDRESS = 0x5F

# Key codes returned by key(): printable characters come back as 1-char
# strings, special keys as these names.
ENTER = "enter"
BACKSPACE = "backspace"
ESC = "esc"
TAB = "tab"
LEFT = "left"
RIGHT = "right"
UP = "up"
DOWN = "down"

_SPECIAL = {
    0x08: BACKSPACE, 0x7F: BACKSPACE,
    0x0D: ENTER, 0x0A: ENTER,
    0x1B: ESC, 0x09: TAB,
    # CardKB v1.1 arrow codes (Fn + arrow on the CardKB2 if it sends them)
    0xB4: LEFT, 0xB5: UP, 0xB6: DOWN, 0xB7: RIGHT,
}

# Retry a missing keyboard this often (ms)
_RETRY_MS = 2000

# Read at most this many bytes per poll, so a stuck bus can't stall a frame
_MAX_READS = 8


class Keyboard:
    def __init__(self, i2c_factory, ticks):
        # i2c_factory() returns a machine.I2C; ticks() returns milliseconds.
        self._make_i2c = i2c_factory
        self._ticks = ticks
        self._i2c = None
        self._next_try = 0
        self.present = False
        self.keys = []

    def _connect(self):
        try:
            self._i2c = self._make_i2c()
            self._i2c.readfrom(I2C_ADDRESS, 1)  # discard any stale key
            self.present = True
        except (OSError, ValueError):
            self._i2c = None
            self.present = False

    def poll(self):
        # Read waiting keys into self.keys. Returns True if any arrived.
        self.keys = []
        if self._i2c is None:
            now = self._ticks()
            if now < self._next_try:
                return False
            self._next_try = now + _RETRY_MS
            self._connect()
            if self._i2c is None:
                return False
        for _ in range(_MAX_READS):
            try:
                b = self._i2c.readfrom(I2C_ADDRESS, 1)[0]
            except OSError:
                # unplugged: try again later
                self._i2c = None
                self.present = False
                break
            if b == 0:
                break
            if b in _SPECIAL:
                self.keys.append(_SPECIAL[b])
            elif 0x20 <= b <= 0x7E:
                self.keys.append(chr(b))
            # other bytes (stray 0x01 etc) are ignored
        return bool(self.keys)
