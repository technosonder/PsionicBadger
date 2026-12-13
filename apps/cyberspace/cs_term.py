# A character-cell "terminal" on top of the Badgeware screen.
#
# The badge fonts are proportional, so for a terminal look each character is
# drawn on its own, centred in a fixed-size cell. With the Teatime font in
# 8x12 cells the Tufty's 320x240 screen is a 40x20 terminal.


class Term:
    def __init__(self, screen, cell_w=8, cell_h=12):
        self.screen = screen
        self.cw = cell_w
        self.ch = cell_h
        self.cols = screen.width // cell_w
        self.rows = screen.height // cell_h
        # centre the grid if the screen isn't an exact multiple of the cell
        self.x0 = (screen.width - self.cols * cell_w) // 2
        self.y0 = (screen.height - self.rows * cell_h) // 2
        self._offset = {}

    def _glyph(self, c):
        # (string to draw, x offset that centres it in the cell)
        g = self._offset.get(c)
        if g is None:
            s = "[[" if c == "[" else c  # "[" starts text markup; "[[" is a literal "["
            w = self.screen.measure_text(s)[0]
            g = (s, max(0, int((self.cw - w) // 2)))
            self._offset[c] = g
        return g

    def clear(self, bg):
        self.screen.pen = bg
        self.screen.clear()

    def fill(self, col, row, ncols, nrows, bg):
        if ncols <= 0 or nrows <= 0:
            return
        self.screen.pen = bg
        self.screen.rectangle(self.x0 + col * self.cw, self.y0 + row * self.ch,
                              ncols * self.cw, nrows * self.ch)

    def text(self, col, row, s, fg, bg=None):
        # Draw s at (col, row), clipped to the right edge.
        if row < 0 or row >= self.rows or col >= self.cols:
            return
        s = s[:self.cols - col]
        if bg is not None:
            self.fill(col, row, len(s), 1, bg)
        scr = self.screen
        scr.pen = fg
        y = self.y0 + row * self.ch
        x = self.x0 + col * self.cw
        for c in s:
            if c != " ":
                g, off = self._glyph(c)
                # x and y as separate numbers: a plain tuple isn't a position
                # to image.text() (only a vec2 or two numbers are), and the
                # text would be drawn at the caret instead.
                scr.text(g, x + off, y)
            x += self.cw

    def bar(self, row, left, right, fg, bg):
        # A full-width reverse-video bar with text at both ends.
        self.fill(0, row, self.cols, 1, bg)
        room = self.cols - 2 - len(right)
        self.text(1, row, left[:max(0, room - 1)], fg)
        if right:
            self.text(self.cols - 1 - len(right), row, right, fg)

    def cursor(self, col, row, colour):
        # Block cursor in one cell.
        if 0 <= col < self.cols and 0 <= row < self.rows:
            self.fill(col, row, 1, 1, colour)
