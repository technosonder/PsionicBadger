# Cyberspace: a terminal-style client for cyberspace.online, for the
# PsionicBadger (Tufty 2350 + M5Stack CardKB2 keyboard).
#
#   Badge buttons navigate:  UP/DOWN move or scroll, B opens, C writes,
#                            A goes back (or refreshes the feed).
#   The keyboard types:      sign-in, entries and replies, and commands
#                            (start typing anywhere; "help" lists them).
#   A Bluetooth LE keyboard can be used too: at start-up the app connects
#   to the first one it finds in pairing mode, and remembers it.

import os
import sys

APP_DIR = "/system/apps/cyberspace"

# Standalone bootstrap for finding app modules (as the stock apps do)
os.chdir(APP_DIR)
sys.path.insert(0, APP_DIR)

import secrets  # noqa: E402

try:
    import bluetooth  # noqa: E402
except ImportError:
    bluetooth = None
try:
    import psionic_ble  # PsionicBadger firmware: BLE pairing helper
except ImportError:
    psionic_ble = None
import wifi  # noqa: E402
from fetch import AsyncFetch  # noqa: E402
from machine import I2C  # noqa: E402

import cs_text  # noqa: E402
from cs_api import Api  # noqa: E402
from cs_ble import BleKeyboard  # noqa: E402
from cs_kbd import BACKSPACE, DOWN, ENTER, ESC, UP, Keyboard  # noqa: E402
from cs_term import Term  # noqa: E402

VERSION = "0.2"
STATE_KEY = "cyberspace"
BLE_STATE_KEY = "cyberspace_ble"   # the saved Bluetooth keyboard (kept on logout)

# ---- look -------------------------------------------------------------------

ORANGE = color.rgb(255, 136, 0)
AMBER = color.rgb(255, 176, 64)    # brighter, for names
DIM = color.rgb(150, 78, 0)        # metadata
BAND = color.rgb(64, 30, 0)        # selection background
BLACK = color.rgb(0, 0, 0)
RED = color.rgb(255, 64, 32)

badge.mode(HIRES)
screen.font = font.teatime
badge.default_clear = None  # we redraw only when something changes
term = Term(screen, 8, 12)
COLS, ROWS = term.cols, term.rows
BODY_TOP, BODY_ROWS = 1, ROWS - 2   # between the title bar and the footer
FOOT = ROWS - 1

SPINNER = "|/-\\"
REPEAT_DELAY, REPEAT_RATE = 350, 70  # button auto-repeat, ms
FEED_ITEM_ROWS = 3


def _b_tapped():
    # PsionicBadger firmware launches on B *release* (so closing the lid,
    # which holds B, doesn't trigger it); fall back on stock firmware.
    f = getattr(badge, "b_tapped", None)
    return f() if f else badge.pressed(BUTTON_B)


class Repeat:
    # Auto-repeat for held UP/DOWN buttons.
    def __init__(self):
        self._next = {}

    def fired(self, button):
        if badge.pressed(button):
            self._next[button] = badge.ticks + REPEAT_DELAY
            return True
        if badge.held(button):
            due = self._next.get(button)
            if due is not None and badge.ticks >= due:
                self._next[button] = badge.ticks + REPEAT_RATE
                return True
        else:
            self._next.pop(button, None)
        return False


class App:
    def __init__(self):
        self.state = {"email": "", "id_token": "", "refresh_token": "", "username": ""}
        State.load(STATE_KEY, self.state)

        self.kbd = Keyboard(lambda: I2C(), lambda: badge.ticks)
        saved_kbd = {"addr": "", "type": 0, "name": ""}
        State.load(BLE_STATE_KEY, saved_kbd)
        self.ble = (BleKeyboard(bluetooth, lambda: badge.ticks, saved_kbd, self._save_ble, psionic_ble)
                    if bluetooth else None)
        self.api = Api(AsyncFetch, on_tokens=self._save_tokens, on_auth_lost=self._auth_lost)
        self.api.id_token = self.state["id_token"] or None
        self.api.refresh_token = self.state["refresh_token"] or None
        self.repeat = Repeat()

        self.view = "boot"
        self.log = []                 # boot / sign-in console lines
        self.boot_step = "kbd"
        self.dirty = True
        self.flash_msg = None
        self.flash_err = False
        self.flash_until = 0
        self.blink = True
        self.blink_at = 0
        self.spin = 0
        self.spin_at = 0

        # command line (feed, post and help views)
        self.cmd = None               # None = closed, else the text typed

        # sign-in form
        self.login_field = 0          # 0 = email, 1 = password
        self.login_email = self.state["email"] or getattr(secrets, "CYBERSPACE_EMAIL", "") or ""
        self.login_password = ""

        # feed
        self.posts = []
        self.feed_cursor = None
        self.feed_sel = 0
        self.feed_top = 0
        self.feed_loading = False

        # post reader
        self.post = None
        self.replies = []
        self.replies_cursor = None
        self.replies_loading = False
        self.lines = []               # rendered (text, colour, indent) lines
        self.scroll = 0

        # composer
        self.compose_buf = ""
        self.compose_reply_to = None  # post being replied to, or None
        self.confirm = False
        self.sending = False
        self.return_view = "feed"

        self.say("CYBERSPACE.ONLINE client v" + VERSION)
        self.say("PsionicBadger // " + str(COLS) + "x" + str(ROWS) + " term")
        self.say("")

    # ---- helpers --------------------------------------------------------

    def say(self, line):
        self.log.append(cs_text.fit(line, COLS - 2))
        if len(self.log) > BODY_ROWS:
            self.log.pop(0)
        self.dirty = True

    def flash(self, msg, err=False):
        self.flash_msg = cs_text.fit(msg, COLS - 2)
        self.flash_err = err
        self.flash_until = badge.ticks + (4000 if err else 2500)
        self.dirty = True

    def fail(self, prefix):
        def handler(err):
            self.flash(prefix + ": " + err.message, True)
            if self.view in ("boot", "login"):
                self.say("! " + prefix + ": " + err.message)
        return handler

    def have_kbd(self):
        return self.kbd.present or bool(self.ble and self.ble.present)

    def _save_ble(self, saved):
        if saved:
            State.save(BLE_STATE_KEY, saved)
        else:
            State.delete(BLE_STATE_KEY)

    def _ble_notes(self):
        # Show what the Bluetooth keyboard is doing: in the boot / sign-in
        # log while that's on screen, else in the footer.
        notes = self.ble.notes
        if not notes:
            return
        self.ble.notes = []
        for msg, err in notes:
            if self.view in ("boot", "login"):
                self.say(("! " if err else "> ") + msg)
            else:
                self.flash(msg, err)
        self.dirty = True

    def _save_tokens(self, id_token, refresh_token):
        self.state["id_token"] = id_token or ""
        self.state["refresh_token"] = refresh_token or ""
        State.save(STATE_KEY, self.state)

    def _auth_lost(self):
        self.state["id_token"] = ""
        self.state["refresh_token"] = ""
        State.save(STATE_KEY, self.state)
        self.api.id_token = None
        self.api.refresh_token = None
        self.api.cancel_all()
        self.goto_login("session expired")

    # ---- boot -------------------------------------------------------------

    def boot(self):
        step = self.boot_step
        if step == "kbd":
            self.kbd.poll()
            if self.kbd.present:
                self.say("> kbd: cardkb2 @0x5f .......... ok")
            else:
                self.say("> kbd: not found (plug into Qw/ST,")
                self.say("       I2C mode: Fn+Sym+1, then RST)")
            if self.ble:
                self.ble.start()
                if self.ble.saved:
                    self.say("> ble: looking for " + cs_text.fit(self.ble.saved.get("name") or self.ble.saved["addr"], 22))
                else:
                    self.say("> ble: searching 30s for a keyboard")
                    self.say("       in pairing mode ...")
            self.say("> net: joining " + cs_text.fit(str(getattr(secrets, "WIFI_SSID", "")), 20) + " ...")
            self.boot_step = "wifi"
        elif step == "wifi":
            if wifi.connect():
                self.say("> net: " + str(wifi.ip()) + " ........ ok")
                self.boot_step = "ntp"
        elif step == "ntp":
            try:
                import ntptime
                ntptime.settime()
                self.say("> ntp: clock set ............. ok")
            except Exception:  # noqa: BLE001 - only affects "5m ago" labels
                self.say("> ntp: no clock (dates only)")
            self.boot_step = "auth"
        elif step == "auth":
            self.boot_step = "wait"
            if self.api.refresh_token:
                self.say("> auth: resuming session ...")
                self.api.refresh(lambda d: self.signed_in(), self._resume_failed)
            else:
                password = getattr(secrets, "CYBERSPACE_PASSWORD", "") or ""
                if self.login_email and password:
                    self.say("> auth: signing in from secrets.py ...")
                    self.api.login(self.login_email, password,
                                   lambda d: self.signed_in(), self._login_failed)
                else:
                    self.goto_login(None)

    def _resume_failed(self, err):
        self.say("! auth: " + err.message)
        self.goto_login("please sign in")

    def _login_failed(self, err):
        self.say("! auth: " + err.message)
        self.goto_login(None)

    def goto_login(self, why):
        self.view = "login"
        self.login_field = 0 if not self.login_email else 1
        self.login_password = ""
        self.cmd = None
        if why:
            self.say("! " + why)
        self.say("> login required")
        if not self.have_kbd():
            self.say("  connect the keyboard, or set")
            self.say("  CYBERSPACE_EMAIL/_PASSWORD")
            self.say("  in secrets.py")
        self.dirty = True

    def signed_in(self):
        self.state["email"] = self.login_email
        State.save(STATE_KEY, self.state)
        self.say("> auth: ok")
        self.api.me(self._got_me, lambda e: None)
        self.say("> feed: fetching entries ...")
        self.load_feed(reset=True)

    def _got_me(self, user):
        name = user.get("username") or ""
        if name:
            self.state["username"] = name
            State.save(STATE_KEY, self.state)
            self.dirty = True

    # ---- feed ---------------------------------------------------------------

    def load_feed(self, reset=False):
        if self.feed_loading:
            return
        if not reset and not self.feed_cursor:
            return
        self.feed_loading = True
        self.dirty = True

        def ok(items, cursor):
            self.feed_loading = False
            items = [p for p in items if not p.get("deleted")]
            if reset:
                self.posts = items
                self.feed_sel = 0
                self.feed_top = 0
            else:
                seen = set(p.get("postId") for p in self.posts)
                self.posts.extend(p for p in items if p.get("postId") not in seen)
                if len(self.posts) > 120:          # bound memory use
                    drop = len(self.posts) - 120
                    self.posts = self.posts[drop:]
                    self.feed_sel = max(0, self.feed_sel - drop)
                    self.feed_top = max(0, self.feed_top - drop)
            self.feed_cursor = cursor
            if self.view == "boot":
                self.view = "feed"
            self.flash(str(len(items)) + " entries" if reset else "+" + str(len(items)) + " older entries")

        def fail(err):
            self.feed_loading = False
            self.fail("feed")(err)
            if self.view == "boot":
                self.view = "feed"

        self.api.posts(ok, fail, cursor=None if reset else self.feed_cursor)

    def feed_visible(self):
        return max(1, BODY_ROWS // FEED_ITEM_ROWS)

    def feed_move(self, delta):
        if not self.posts:
            return
        self.feed_sel = max(0, min(len(self.posts) - 1, self.feed_sel + delta))
        vis = self.feed_visible()
        if self.feed_sel < self.feed_top:
            self.feed_top = self.feed_sel
        elif self.feed_sel >= self.feed_top + vis:
            self.feed_top = self.feed_sel - vis + 1
        if self.feed_sel >= len(self.posts) - 2 and self.feed_cursor:
            self.load_feed()
        self.dirty = True

    def feed_input(self, keys):
        if self.repeat.fired(BUTTON_UP) or UP in keys:
            self.feed_move(-1)
        if self.repeat.fired(BUTTON_DOWN) or DOWN in keys:
            self.feed_move(1)
        if _b_tapped() or ENTER in keys:
            self.open_selected()
        if badge.pressed(BUTTON_C):
            self.start_compose(None)
        if badge.pressed(BUTTON_A):
            self.load_feed(reset=True)

    def open_selected(self):
        if self.posts:
            self.open_post(self.posts[self.feed_sel])

    def draw_feed(self):
        if not self.posts:
            msg = "loading ..." if self.feed_loading else "no entries. [A] refresh"
            term.text(2, BODY_TOP + 1, msg, DIM)
            return
        width = COLS - 3
        row = BODY_TOP
        for i in range(self.feed_top, min(len(self.posts), self.feed_top + self.feed_visible())):
            p = self.posts[i]
            sel = i == self.feed_sel
            if sel:
                term.fill(0, row, COLS, FEED_ITEM_ROWS, BAND)
                term.text(0, row, ">", AMBER)
            author = "@" + cs_text.ascii_safe(p.get("authorUsername") or "?")
            age = cs_text.ago(p.get("createdAt"))
            count = p.get("repliesCount") or 0
            right = ("(" + str(count) + ")") if count else ""
            topics = p.get("topics") or []
            meta = age + ("  #" + cs_text.ascii_safe(topics[0]) if topics else "")
            term.text(2, row, cs_text.fit(author, 22), AMBER)
            term.text(2 + min(len(author), 22) + 1, row,
                      cs_text.fit(meta, max(0, COLS - 6 - min(len(author), 22) - len(right))), DIM)
            if right:
                term.text(COLS - 1 - len(right), row, right, DIM)
            body = cs_text.wrap(cs_text.clean(p.get("content") or ""), width)
            preview = body[:FEED_ITEM_ROWS - 1]
            if len(body) > FEED_ITEM_ROWS - 1 and preview:
                # more text follows: end the preview with " ...", at a word break
                last = preview[-1]
                if len(last) > width - 4:
                    cut = last.rfind(" ", 0, width - 3)
                    last = last[:cut] if cut > 0 else last[:width - 4]
                preview[-1] = last + " ..."
            for k, line in enumerate(preview):
                term.text(2, row + 1 + k, line, ORANGE)
            row += FEED_ITEM_ROWS
        if self.feed_loading and self.posts:
            term.text(COLS - 12, FOOT - 1, "loading ...", DIM)

    # ---- post reader ---------------------------------------------------

    def open_post(self, post):
        self.post = post
        self.replies = []
        self.replies_cursor = None
        self.scroll = 0
        self.view = "post"
        self.cmd = None
        self.build_lines()
        self.load_replies(reset=True)
        self.dirty = True

    def load_replies(self, reset=False):
        if self.replies_loading or not self.post:
            return
        if not reset and not self.replies_cursor:
            return
        self.replies_loading = True
        post_id = self.post.get("postId")

        def ok(items, cursor):
            self.replies_loading = False
            if not self.post or self.post.get("postId") != post_id:
                return
            items = [r for r in items if not r.get("deleted")]
            self.replies = items if reset else self.replies + items
            self.replies_cursor = cursor
            self.build_lines()
            self.dirty = True

        def fail(err):
            self.replies_loading = False
            self.fail("replies")(err)
            self.build_lines()

        self.api.replies(post_id, ok, fail, cursor=None if reset else self.replies_cursor)
        self.build_lines()

    def build_lines(self):
        p = self.post or {}
        width = COLS - 2
        lines = []
        head = "@" + cs_text.ascii_safe(p.get("authorUsername") or "?")
        lines.append((head + "  " + cs_text.ago(p.get("createdAt")), AMBER, 0))
        topics = p.get("topics") or []
        if topics:
            lines.append((" ".join("#" + cs_text.ascii_safe(t) for t in topics), DIM, 0))
        lines.append(("", ORANGE, 0))
        for line in cs_text.wrap(cs_text.clean(p.get("content") or ""), width):
            lines.append((line, ORANGE, 0))
        lines.append(("", ORANGE, 0))
        count = p.get("repliesCount") or len(self.replies)
        rule = "-- " + str(count) + (" reply " if count == 1 else " replies ")
        lines.append((rule + "-" * max(0, width - len(rule)), DIM, 0))
        for r in self.replies:
            nested = 2 if r.get("parentReplyId") else 0
            meta = "@" + cs_text.ascii_safe(r.get("authorUsername") or "?") + "  " + cs_text.ago(r.get("createdAt"))
            if r.get("parentReplyAuthor"):
                meta += "  re @" + cs_text.ascii_safe(r.get("parentReplyAuthor"))
            lines.append(("", ORANGE, 0))
            lines.append((cs_text.fit(meta, width - nested), AMBER, nested))
            for line in cs_text.wrap(cs_text.clean(r.get("content") or ""), width - nested - 2):
                lines.append((line, ORANGE, nested + 2))
        if self.replies_loading:
            lines.append(("", ORANGE, 0))
            lines.append(("loading replies ...", DIM, 0))
        elif self.replies_cursor:
            lines.append(("", ORANGE, 0))
            lines.append(("-- scroll down for more --", DIM, 0))
        self.lines = lines
        self.scroll = min(self.scroll, max(0, len(lines) - BODY_ROWS))

    def post_scroll(self, delta):
        top = max(0, len(self.lines) - BODY_ROWS)
        new = max(0, min(top, self.scroll + delta))
        if new != self.scroll:
            self.scroll = new
            self.dirty = True
        if self.scroll >= top and self.replies_cursor:
            self.load_replies()

    def post_input(self, keys):
        if self.repeat.fired(BUTTON_UP) or UP in keys:
            self.post_scroll(-1)
        if self.repeat.fired(BUTTON_DOWN) or DOWN in keys:
            self.post_scroll(1)
        if _b_tapped():
            self.post_scroll(BODY_ROWS - 2)   # page down
        if badge.pressed(BUTTON_C):
            self.start_compose(self.post)
        if badge.pressed(BUTTON_A) or ESC in keys:
            self.view = "feed"
            self.post = None
            self.dirty = True

    def draw_post(self):
        for i in range(BODY_ROWS):
            n = self.scroll + i
            if n >= len(self.lines):
                break
            text, colour, indent = self.lines[n]
            term.text(1 + indent, BODY_TOP + i, text, colour)
        # scroll bar
        if len(self.lines) > BODY_ROWS:
            span = BODY_ROWS
            size = max(1, span * BODY_ROWS // len(self.lines))
            top = max(0, len(self.lines) - BODY_ROWS)
            pos = (span - size) * self.scroll // top if top else 0
            term.fill(COLS - 1, BODY_TOP, 1, span, BAND)
            term.fill(COLS - 1, BODY_TOP + pos, 1, size, DIM)

    # ---- composer ---------------------------------------------------------

    def start_compose(self, reply_to):
        self.return_view = self.view if self.view in ("feed", "post") else "feed"
        self.compose_reply_to = reply_to
        self.compose_buf = ""
        self.confirm = False
        self.cmd = None
        self.view = "compose"
        if not self.have_kbd():
            self.flash("no keyboard found", True)
        self.dirty = True

    def compose_input(self, keys):
        if self.sending:
            return
        if self.confirm:
            if badge.pressed(BUTTON_C) or ENTER in keys:
                self.send()
            elif badge.pressed(BUTTON_A) or ESC in keys or keys:
                self.confirm = False
                self.dirty = True
            return
        for k in keys:
            if k == BACKSPACE:
                self.compose_buf = self.compose_buf[:-1]
            elif k == ENTER:
                self.compose_buf += "\n"
            elif k == ESC:
                self.leave_compose()
                return
            elif len(k) == 1:
                self.compose_buf += k
            self.dirty = True
        if badge.pressed(BUTTON_C):
            if self.compose_buf.strip():
                self.confirm = True
            else:
                self.flash("nothing to send", True)
            self.dirty = True
        if badge.pressed(BUTTON_A):
            self.leave_compose()

    def leave_compose(self):
        self.view = self.return_view
        self.confirm = False
        self.dirty = True

    def send(self):
        content = self.compose_buf.strip()
        self.sending = True
        self.confirm = False
        self.dirty = True

        def ok(data):
            self.sending = False
            self.compose_buf = ""
            if self.compose_reply_to:
                self.flash("reply posted")
                self.view = "post"
                if self.post:
                    self.post["repliesCount"] = (self.post.get("repliesCount") or 0) + 1
                self.load_replies(reset=True)
            else:
                self.flash("entry posted")
                self.view = "feed"
                self.load_feed(reset=True)

        def fail(err):
            self.sending = False
            self.flash("send: " + err.message, True)

        if self.compose_reply_to:
            self.api.create_reply(self.compose_reply_to.get("postId"), content, ok, fail)
        else:
            self.api.create_post(content, ok, fail)

    def draw_compose(self):
        to = self.compose_reply_to
        title = ("reply to @" + cs_text.ascii_safe(to.get("authorUsername") or "?")) if to else "new entry"
        term.text(1, BODY_TOP, cs_text.fit(title, COLS - 10), AMBER)
        count = str(len(self.compose_buf)) + " ch"
        term.text(COLS - 1 - len(count), BODY_TOP, count, DIM)
        term.text(1, BODY_TOP + 1, "-" * (COLS - 2), DIM)
        width = COLS - 2
        lines = edit_wrap(self.compose_buf, width)
        rows = BODY_ROWS - 2
        start = max(0, len(lines) - rows)
        for i, line in enumerate(lines[start:]):
            term.text(1, BODY_TOP + 2 + i, line, ORANGE)
        # cursor after the last character
        last = lines[-1] if lines else ""
        crow = BODY_TOP + 2 + len(lines) - 1 - start
        ccol = 1 + len(last)
        if len(last) >= width:
            crow, ccol = crow + 1, 1
        if self.blink and not self.sending:
            term.cursor(ccol, min(crow, FOOT - 1), ORANGE)

    # ---- sign-in -----------------------------------------------------------

    def login_input(self, keys):
        for k in keys:
            self.dirty = True
            if k == ENTER or k == "tab":
                if self.login_field == 0 and self.login_email.strip():
                    self.login_field = 1
                elif self.login_field == 1 and self.login_password:
                    self.login_email = self.login_email.strip()
                    self.say("> auth: signing in as " + cs_text.fit(self.login_email, 18))
                    self.view = "boot"
                    self.api.login(self.login_email, self.login_password,
                                   lambda d: self.signed_in(), self._login_failed)
                    self.login_password = ""
                    return
            elif k == ESC:
                if self.login_field == 1:
                    self.login_field = 0
                    self.login_password = ""
                else:
                    self.login_email = ""
            elif k == BACKSPACE:
                if self.login_field == 0:
                    self.login_email = self.login_email[:-1]
                else:
                    self.login_password = self.login_password[:-1]
            elif len(k) == 1:
                if self.login_field == 0:
                    self.login_email += k
                else:
                    self.login_password += k

    def draw_login(self):
        self.draw_log(BODY_ROWS - 4)
        row = FOOT - 3
        term.text(1, row, "email   > ", DIM if self.login_field else AMBER)
        email = self.login_email[-(COLS - 13):]
        term.text(11, row, email, ORANGE)
        term.text(1, row + 1, "password> ", AMBER if self.login_field else DIM)
        stars = "*" * min(len(self.login_password), COLS - 13)
        term.text(11, row + 1, stars, ORANGE)
        if self.blink:
            if self.login_field == 0:
                term.cursor(11 + len(email), row, ORANGE)
            else:
                term.cursor(11 + len(stars), row + 1, ORANGE)

    def draw_log(self, rows=None):
        rows = BODY_ROWS if rows is None else rows
        lines = self.log[-rows:]
        for i, line in enumerate(lines):
            colour = RED if line.startswith("!") else (DIM if line.startswith(" ") else ORANGE)
            term.text(1, BODY_TOP + i, line, colour)
        if self.view == "boot" and self.blink:
            term.cursor(1, BODY_TOP + len(lines), ORANGE)

    # ---- help -------------------------------------------------------------

    HELP = (
        ("BUTTONS", None),
        ("UP/DOWN", "move / scroll"),
        ("B", "open entry / page down"),
        ("C", "new entry / reply"),
        ("A", "back / refresh feed"),
        ("hold B", "sleep (close the lid)"),
        ("", None),
        ("COMMANDS (just start typing)", None),
        ("new", "write a new entry"),
        ("reply", "reply to the open entry"),
        ("open N", "open entry N in the feed"),
        ("refresh", "reload the feed"),
        ("top", "back to the newest entry"),
        ("whoami", "show who is signed in"),
        ("logout", "sign out and forget tokens"),
        ("bt pair", "pair a bluetooth keyboard"),
        ("bt forget", "forget the saved keyboard"),
    )

    def draw_help(self):
        row = BODY_TOP
        for key, desc in self.HELP:
            if desc is None:
                term.text(1, row, key, AMBER)
            else:
                term.text(2, row, key, ORANGE)
                term.text(11, row, desc, DIM)
            row += 1

    def help_input(self, keys):
        if badge.pressed(BUTTON_A) or _b_tapped() or ESC in keys:
            self.view = self.return_view
            self.dirty = True

    # ---- command line ---------------------------------------------------------

    def cmd_input(self, keys):
        # Returns True if the command line consumed the input this frame.
        if self.cmd is None:
            if "?" in keys:
                self.run_command("help")
                return True
            first = [k for k in keys if len(k) == 1 and k != " "]
            if not first:
                return False
            self.cmd = ""
        for k in keys:
            self.dirty = True
            if k == ESC:
                self.cmd = None
                return True
            if k == BACKSPACE:
                if not self.cmd:
                    self.cmd = None
                    return True
                self.cmd = self.cmd[:-1]
            elif k == ENTER:
                line = self.cmd.strip()
                self.cmd = None
                self.run_command(line)
                return True
            elif len(k) == 1 and len(self.cmd) < COLS - 6:
                self.cmd += k
        return True

    def run_command(self, line):
        words = line.split()
        if not words:
            return
        verb = words[0].lower()
        arg = words[1] if len(words) > 1 else ""
        if verb in ("help", "?", "h"):
            if self.view != "help":
                self.return_view = self.view
            self.view = "help"
        elif verb in ("new", "post", "write", "n"):
            self.start_compose(None)
        elif verb in ("reply", "re", "r"):
            target = self.post if self.view == "post" else (self.posts[self.feed_sel] if self.posts else None)
            if target:
                self.start_compose(target)
            else:
                self.flash("nothing to reply to", True)
        elif verb in ("refresh", "reload", "f"):
            self.view = "feed"
            self.load_feed(reset=True)
        elif verb in ("top", "t"):
            self.view = "feed"
            self.feed_sel = self.feed_top = 0
        elif verb in ("open", "o"):
            try:
                n = int(arg) - 1 if arg else self.feed_sel
            except ValueError:
                n = -1
            if 0 <= n < len(self.posts):
                self.feed_sel = n
                self.feed_move(0)
                self.open_post(self.posts[n])
            else:
                self.flash("no entry " + arg, True)
        elif verb == "whoami":
            name = self.state.get("username")
            self.flash(("@" + name + "  " if name else "") + (self.state.get("email") or "not signed in"))
        elif verb in ("logout", "signout"):
            self.api.cancel_all()
            State.delete(STATE_KEY)
            self.state = {"email": self.login_email, "id_token": "", "refresh_token": "", "username": ""}
            self.api.id_token = self.api.refresh_token = None
            self.posts = []
            self.log = []
            self.say("> auth: signed out")
            self.goto_login(None)
        elif verb in ("bt", "ble", "bluetooth"):
            if not self.ble:
                self.flash("no bluetooth in this firmware", True)
            elif arg in ("pair", "scan", "search"):
                self.ble.pair()
                self.flash("ble: put the keyboard in pairing mode (30s)")
            elif arg == "forget":
                self.ble.forget()
                self.flash("ble: keyboard forgotten")
            else:
                self.flash(self.ble.describe())
        elif verb in ("clear", "cls"):
            self.flash_msg = None
        else:
            self.flash("unknown command: " + verb + " (try help)", True)
        self.dirty = True

    # ---- frame ------------------------------------------------------------

    def tick(self):
        now = badge.ticks
        if now >= self.blink_at:
            self.blink = not self.blink
            self.blink_at = now + 500
            if self.view in ("login", "compose", "boot") or self.cmd is not None:
                self.dirty = True
        busy = self.api.busy or self.sending
        if busy and now >= self.spin_at:
            self.spin = (self.spin + 1) % len(SPINNER)
            self.spin_at = now + 150
            self.dirty = True
        if self.flash_msg and now >= self.flash_until:
            self.flash_msg = None
            self.dirty = True

    def update(self):
        self.tick()
        self.api.update()

        self.kbd.poll()
        keys = self.kbd.keys
        if self.ble:
            prompt = self.ble.prompt
            self.ble.poll()
            if self.ble.prompt != prompt:
                self.dirty = True
            if self.ble.keys:
                keys = keys + self.ble.keys
            self._ble_notes()

        v = self.view
        if v == "boot":
            self.boot()
        elif v == "login":
            self.login_input(keys)
        elif v == "compose":
            self.compose_input(keys)
        elif not self.cmd_input(keys):
            if v == "feed":
                self.feed_input(keys)
            elif v == "post":
                self.post_input(keys)
            elif v == "help":
                self.help_input(keys)

        if self.dirty:
            self.draw()
            self.dirty = False

    def draw(self):
        term.clear(BLACK)
        # title bar
        titles = {"boot": "boot", "login": "login", "feed": "feed", "post": "entry",
                  "compose": "write", "help": "help"}
        left = "CYBERSPACE // " + titles.get(self.view, self.view)
        if self.view == "feed" and self.posts:
            left += " " + str(self.feed_sel + 1) + "/" + str(len(self.posts))
        right = ""
        if self.api.busy or self.sending:
            right = SPINNER[self.spin] + " "
        if self.ble and self.ble.present:
            right += "bt "
        elif self.ble and self.ble.searching:
            right += "bt? "
        if self.state.get("username"):
            right += "@" + cs_text.fit(self.state["username"], 12)
        elif not self.have_kbd():
            right += "no kbd"
        term.bar(0, left, right, BLACK, ORANGE)

        v = self.view
        if v == "boot":
            self.draw_log()
        elif v == "login":
            self.draw_login()
        elif v == "feed":
            self.draw_feed()
        elif v == "post":
            self.draw_post()
        elif v == "compose":
            self.draw_compose()
        elif v == "help":
            self.draw_help()

        self.draw_footer()

    def draw_footer(self):
        if self.ble and self.ble.prompt:
            term.bar(FOOT, self.ble.prompt, "", BLACK, AMBER)
            return
        if self.cmd is not None:
            term.fill(0, FOOT, COLS, 1, BAND)
            term.text(0, FOOT, "> " + self.cmd, AMBER)
            if self.blink:
                term.cursor(2 + len(self.cmd), FOOT, ORANGE)
            return
        if self.flash_msg:
            term.bar(FOOT, self.flash_msg, "", BLACK, RED if self.flash_err else ORANGE)
            return
        v = self.view
        if v == "compose":
            if self.sending:
                hint = "sending ..."
            elif self.confirm:
                hint = "send it?  [C] yes  [A] no"
            else:
                hint = "[C]send [A]cancel  enter=newline"
        else:
            hint = {
                "boot": "starting up ...",
                "login": "type, enter=next  esc=back",
                "feed": "[B]open [C]new [A]refresh  ?=help",
                "post": "[B]page [C]reply [A]back  ?=help",
                "help": "[A] back",
            }.get(v, "")
        term.bar(FOOT, hint, "", BLACK, ORANGE)


def edit_wrap(buf, width):
    # Wrap editor text keeping every space, so the cursor tracks what was typed.
    lines = []
    for para in buf.split("\n"):
        while len(para) > width:
            cut = para.rfind(" ", 0, width + 1)
            if cut <= 0:
                lines.append(para[:width])
                para = para[width:]
            else:
                lines.append(para[:cut])
                para = para[cut + 1:]
        lines.append(para)
    return lines


app = App()
run(app.update)
