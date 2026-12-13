# Text helpers for the Cyberspace client: Markdown clean-up, word wrap and
# timestamps. Pure Python, so it runs under MicroPython and CPython alike.

import time

# Typographic characters the bitmap font doesn't have, mapped to ASCII.
_PUNCT = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"',
    "–": "-", "—": "--", "―": "--", "−": "-",
    "…": "...", "•": "*", " ": " ", " ": " ",
    "​": "", "️": "", "\t": "  ", "\r": "",
}


def ascii_safe(s):
    # Keep ASCII and Latin-1 (which the badge fonts cover); map common
    # punctuation; anything else (emoji, CJK) becomes "?".
    out = []
    for ch in s:
        o = ord(ch)
        if 32 <= o < 127 or ch == "\n":
            out.append(ch)
        elif ch in _PUNCT:
            out.append(_PUNCT[ch])
        elif 160 <= o < 256:
            out.append(ch)
        elif o < 32:
            continue
        else:
            out.append("?")
    return "".join(out)


def _strip_links(s):
    # [text](url) -> text, ![alt](url) -> [img: alt]
    out = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        img = ch == "!" and i + 1 < n and s[i + 1] == "["
        if ch == "[" or img:
            start = i + 1 if img else i
            close = s.find("]", start + 1)
            if close > 0 and close + 1 < n and s[close + 1] == "(":
                end = s.find(")", close + 2)
                if end > 0:
                    label = s[start + 1:close]
                    if img:
                        out.append("[img: " + label + "]" if label else "[img]")
                    else:
                        out.append(label or s[close + 2:end])
                    i = end + 1
                    continue
        out.append(ch)
        i += 1
    return "".join(out)


def clean(markdown):
    # Turn a post's Markdown into plain text suited to a 40-column terminal.
    if not markdown:
        return ""
    s = _strip_links(markdown)
    for token in ("**", "__", "~~", "`"):
        s = s.replace(token, "")
    lines = []
    for line in s.split("\n"):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            # "## Heading" -> "HEADING"
            stripped = stripped.lstrip("#").strip().upper()
            line = stripped
        elif stripped.startswith("> "):
            line = "| " + stripped[2:]
        elif stripped.startswith("- ") or stripped.startswith("* "):
            line = "* " + stripped[2:]
        lines.append(line.rstrip())
    return ascii_safe("\n".join(lines)).strip("\n")


def wrap(text, width):
    # Word-wrap text to a list of lines no longer than width. Explicit
    # newlines are kept; runs of blank lines collapse to one.
    lines = []
    blank = False
    for para in text.split("\n"):
        if not para.strip():
            if lines and not blank:
                lines.append("")
            blank = True
            continue
        blank = False
        # keep leading indent (quotes, lists)
        indent = len(para) - len(para.lstrip(" "))
        words = para.split(" ")
        line = " " * indent
        for word in words:
            if not word:
                continue
            while len(word) > width:
                # hard-break words longer than a line (URLs, etc)
                room = width - len(line) - (1 if line.strip() else 0)
                if room <= 0:
                    lines.append(line)
                    line = ""
                    room = width
                if line.strip():
                    line += " "
                line += word[:room]
                word = word[room:]
                lines.append(line)
                line = ""
            if not word:
                continue
            if not line.strip():
                line += word
            elif len(line) + 1 + len(word) <= width:
                line += " " + word
            else:
                lines.append(line)
                line = word
        if line.strip():
            lines.append(line)
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def pad(s, width):
    # Left-justify s in width characters (MicroPython has no str.ljust).
    if len(s) >= width:
        return s[:width]
    return s + " " * (width - len(s))


def fit(s, width):
    # Truncate s to width characters, ending in "..." if it was cut.
    if len(s) <= width:
        return s
    if width <= 3:
        return s[:width]
    return s[:width - 3] + "..."


# ---- time ------------------------------------------------------------------

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# Seconds from 1970-01-01 to 2000-01-01, for ports whose epoch is 2000.
_EPOCH_2000 = 946684800
_EPOCH_OFFSET = _EPOCH_2000 if time.gmtime(0)[0] == 2000 else 0


def _days_from_civil(y, m, d):
    # Days since 1970-01-01 (Howard Hinnant's algorithm), no mktime needed.
    if m <= 2:
        y -= 1
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def parse_iso(s):
    # "2026-12-13T10:20:30.123Z" -> (unix seconds, (y, m, d, hh, mm)).
    # Returns (None, None) if the string doesn't parse.
    try:
        y, mo, d = int(s[0:4]), int(s[5:7]), int(s[8:10])
        hh, mi, ss = int(s[11:13]), int(s[14:16]), int(s[17:19])
    except (ValueError, TypeError, IndexError):
        return None, None
    secs = _days_from_civil(y, mo, d) * 86400 + hh * 3600 + mi * 60 + ss
    # Honour an explicit offset such as +01:00 (the API sends Z).
    tail = s[19:]
    for sign in ("+", "-"):
        k = tail.find(sign)
        if k >= 0 and len(tail) >= k + 6:
            try:
                off = int(tail[k + 1:k + 3]) * 3600 + int(tail[k + 4:k + 6]) * 60
                secs = secs - off if sign == "+" else secs + off
            except ValueError:
                pass
            break
    return secs, (y, mo, d, hh, mi)


def now_unix():
    return time.time() + _EPOCH_OFFSET


def clock_is_set():
    # NTP has run if the clock is past 2025-01-01.
    return now_unix() > 1735689600


def ago(iso):
    # Short age of a timestamp: "now", "5m", "3h", "2d", or "Dec 13".
    secs, parts = parse_iso(iso or "")
    if secs is None:
        return ""
    if clock_is_set():
        delta = now_unix() - secs
        if delta < 60:
            return "now"
        if delta < 3600:
            return str(int(delta // 60)) + "m"
        if delta < 86400:
            return str(int(delta // 3600)) + "h"
        if delta < 7 * 86400:
            return str(int(delta // 86400)) + "d"
    return _MONTHS[parts[1] - 1] + " " + str(parts[2])


def url_quote(s):
    # Percent-encode a query parameter value.
    safe = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.~"
    out = []
    for b in s.encode("utf-8"):
        c = chr(b)
        out.append(c if c in safe else "%%%02X" % b)
    return "".join(out)
