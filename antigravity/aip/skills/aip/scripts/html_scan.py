"""Linear scans for HTML tags and raw-text elements.

A pattern such as `<style[^>]*>.*?</style>` rescans the rest of the text from every opener whose `>` or end tag never
comes, which is quadratic on a run of unclosed openers and worse with several `[^>]*` in one tag. Each scan here finds
the spans that pattern would, left to right and without overlap, but matches only the opener with a pattern, finds the
`>` with str.find, and stops looking for what the rest of the text cannot hold.

An opener is a pattern for a tag's `<` and name. It never matches a `>`.
"""

import re
from bisect import bisect_left


class Found:
    """One match, read as a regex match is: group(1) and up are the opener's groups."""

    __slots__ = ("_end", "_opened", "_text", "body_end", "head_end")

    def __init__(self, opened, head_end, body_end, end):
        self._text, self._opened = opened.string, opened
        self.head_end, self.body_end, self._end = head_end, body_end, end

    def start(self):
        return self._opened.start()

    def end(self):
        return self._end

    def group(self, number=0):
        return self._opened.group(number) if number else self._text[self.start() : self._end]

    @property
    def head(self):
        """The start tag, `<` through `>`."""
        return self._text[self.start() : self.head_end]

    @property
    def attrs(self):
        """What the start tag holds between its opener and its `>`."""
        return self._text[self._opened.end() : self.head_end - 1]

    @property
    def body(self):
        return self._text[self.head_end : self.body_end]

    @property
    def tail(self):
        """An element's end tag."""
        return self._text[self.body_end : self._end]


class Scan:
    def finditer(self, text):
        raise NotImplementedError

    def search(self, text):
        return next(self.finditer(text), None)

    def sub(self, replace, text):
        """`text` with each match replaced by a literal string, or by what replace(found) returns."""
        parts, last = [], 0
        for found in self.finditer(text):
            parts += [text[last : found.start()], replace if isinstance(replace, str) else replace(found)]
            last = found.end()
        return "".join([*parts, text[last:]])


class Tag(Scan):
    """`opener[^>]*>`, or with `attribute` `opener[^>]*attribute[^>]*>`, then `after`.

    `attribute` may run past a `>` its quoted value holds; the last one that fits decides where the tag ends. `holds` is
    a pattern its first group must hold. `after` is a pattern for the text right behind the tag, part of the match.
    """

    def __init__(self, opener, flags=0, attribute=None, holds=None, after=""):
        self._opener = re.compile(opener, flags)
        self._attribute = re.compile(attribute, flags) if attribute else None
        self._holds = re.compile(holds or "", flags)
        self._after = re.compile(after, flags)

    def finditer(self, text):
        # An opener that fits nothing up to the next `>` leaves nothing for another opener before that `>` either.
        pos, attribute = 0, self._attribute and self._attribute.search(text)
        while (attribute or not self._attribute) and (opened := self._opener.search(text, pos)):
            head = text.find(">", opened.end())
            if head < 0:
                return
            # The `>` each attribute leads to: `head`, or one behind it for the last, whose value may hold `head`.
            closes = [] if self._attribute else [head]
            while attribute and attribute.start() < head:
                if attribute.start() >= opened.end() and (not self._holds.pattern or self._holds.search(attribute[1])):
                    close = head if attribute.end() <= head else text.find(">", attribute.end())
                    closes += [] if closes[-1:] == [close] else [close]
                attribute = self._attribute.search(text, attribute.start() + 1)
            pos = head + 1
            for close in reversed(closes):
                after = self._after.match(text, close + 1) if close >= 0 else None
                if after:
                    yield Found(opened, close + 1, close + 1, after.end())
                    pos = after.end()
                    break


class TagAttribute(Scan):
    """`opener[^>]*?attribute`, yielding the attribute's match. The tag need not close."""

    def __init__(self, opener, attribute, flags=0):
        self._opener, self._attribute = re.compile(opener, flags), re.compile(attribute, flags)

    def finditer(self, text):
        pos, attribute = 0, self._attribute.search(text)
        while attribute and (opened := self._opener.search(text, pos)):
            while attribute and attribute.start() < opened.end():
                attribute = self._attribute.search(text, attribute.start() + 1)
            if attribute is None:
                return
            head = text.find(">", opened.end(), attribute.start())
            if head < 0:
                yield attribute
            pos = attribute.end() if head < 0 else head + 1


class Element(Scan):
    """`opener[^>]*>`, then everything through the first end tag, whatever case each is written in.

    The end tag is `name`'s, or that of the opener's first group. `space` allows whitespace before its `>`. An opener
    whose start tag holds the word `unless` is passed over.
    """

    def __init__(self, opener, name=None, *, space=False, unless=None):
        self._opener, self._name = re.compile(opener, re.IGNORECASE), name
        self._close = r"\s*>" if space else ">"
        self._unless = re.compile(r"\b" + re.escape(unless), re.IGNORECASE) if unless else None
        self._ends = {}

    def _end_tag(self, name):
        if name not in self._ends:
            # Both cases of each ASCII letter: IGNORECASE would also read a long s or a dotless i as one.
            letters = "".join(f"[{c}{c.upper()}]" if "a" <= c <= "z" else re.escape(c) for c in name)
            self._ends[name] = re.compile(f"</{letters}{self._close}")
        return self._ends[name]

    def finditer(self, text):
        pos, unclosed = 0, set()
        while opened := self._opener.search(text, pos):
            pos, name = opened.end(), (self._name or opened.group(1)).lower()
            if name in unclosed:
                continue
            head = text.find(">", pos)
            if head < 0:
                return
            words = [word.start() for word in self._unless.finditer(text, pos, head)] if self._unless else []
            if words:
                pos = words[-1]
                continue
            closed = self._end_tag(name).search(text, head + 1)
            if closed is None:
                # No end tag after this opener means none after a later one of that name.
                unclosed.add(name)
                continue
            yield Found(opened, head + 1, closed.start(), closed.end())
            pos = closed.end()


class Comment(Scan):
    """`<!--` through the first `-->` after it."""

    _opener = re.compile("<!--")

    def finditer(self, text):
        opened = self._opener.search(text)
        while opened and (close := text.find("-->", opened.end())) >= 0:
            yield Found(opened, opened.end(), close, close + 3)
            opened = self._opener.search(text, close + 3)


class QuotedTags:
    """Where a tag ends when a `>` inside a quoted value does not end it: `(?:[^>"']|"[^"]*"|'[^']*')*>`."""

    def __init__(self, text, attribute=None):
        """With `attribute`, a pattern with a double-quoted value, only a tag holding it outside a value ends."""
        self._marks = [mark.start() for mark in re.finditer("[>\"']", text)]
        wanted = {text.index('"', at.start()) for at in attribute.finditer(text)} if attribute else ()
        count = len(self._marks)
        self._ends, self._held = [-1] * (count + 1), [attribute is None] * (count + 1)
        later = {'"': count, "'": count}
        # From the last mark back, so that what follows a quoted value is already known when its opening quote is read.
        for at in range(count - 1, -1, -1):
            mark = self._marks[at]
            if text[mark] == ">":
                self._ends[at] = mark + 1
                continue
            close, later[text[mark]] = later[text[mark]], at
            if close < count:
                self._ends[at] = self._ends[close + 1]
                self._held[at] = self._held[close + 1] or mark in wanted

    def end(self, pos):
        """The offset behind the `>` that ends the tag whose attributes start at `pos`, or -1."""
        at = bisect_left(self._marks, pos)
        return self._ends[at] if self._held[at] else -1


class QuotedTag(Scan):
    """`opener(?:[^>"']|"[^"]*"|'[^']*')*>`, holding `attribute` outside a quoted value when one is asked for."""

    def __init__(self, opener, flags=0, attribute=None):
        self._opener = re.compile(opener, flags)
        self._attribute = re.compile(attribute, flags) if attribute else None

    def finditer(self, text):
        opened = self._opener.search(text)
        tags = QuotedTags(text, self._attribute) if opened else None
        while opened:
            end = tags.end(opened.end())
            if end >= 0:
                yield Found(opened, end, end, end)
            opened = self._opener.search(text, max(end, opened.end()))
