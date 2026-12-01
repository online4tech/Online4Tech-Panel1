# -*- coding: utf-8 -*-
"""Fit names into fixed boxes using the glyph widths of the bundled Tajawal font.

Enigma2 labels wrap long text wherever they like and let it spill over the widgets below,
so the line breaks are decided here instead."""
from __future__ import absolute_import, division

# advance width of a character, in percent of the font size (other characters: DEFAULT)
DEFAULT = 55
WIDTHS = {}
for _w, _chars in ((22, u",.'!:;|"), (26, u"ijlIJ "), (32, u"-()[]"), (36, u"f1"), (41, u"rtz_7"),
                   (46, u"ksvxyL2"), (51, u"aceFERZ3569"), (62, u"AGKX"), (66, u"DHNOQU"),
                   (71, u"w"), (81, u"MW"), (88, u"m")):
    for _c in _chars:
        WIDTHS[_c] = _w
DOTS = u"..."
BREAKS = u" -_.+"


def width(text):
    if str is bytes and isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    return sum(WIDTHS.get(c, DEFAULT) for c in text)


def _cut(text, limit):
    """Longest prefix of text that fits (at least one character)."""
    n = len(text)
    while n > 1 and width(text[:n]) > limit:
        n -= 1
    return n


def fit_one(text, limit):
    """text on a single line no wider than limit, ending in dots when it had to be shortened."""
    py2_bytes = str is bytes and isinstance(text, bytes)
    if py2_bytes:
        text = text.decode("utf-8", "replace")
    text = u" ".join((text or u"").split())
    if width(text) > limit:
        text = text[:_cut(text, limit - width(DOTS))].rstrip(BREAKS) + DOTS
    return text.encode("utf-8") if py2_bytes else text


def wrap_two(text, limit):
    """text on at most two lines no wider than limit, broken after a separator when possible."""
    py2_bytes = str is bytes and isinstance(text, bytes)
    if py2_bytes:
        text = text.decode("utf-8", "replace")
    text = u" ".join((text or u"").split())
    if width(text) > limit:
        n = _cut(text, limit)
        best = max([i + 1 for i in range(n) if text[i] in BREAKS] or [0])
        if best < n // 2:                      # a very early separator wastes the first line
            best = n
        first, rest = text[:best].rstrip(), text[best:].lstrip()
        if width(rest) > limit:
            rest = rest[:_cut(rest, limit - width(DOTS))].rstrip(BREAKS) + DOTS
        text = first + u"\n" + rest
    return text.encode("utf-8") if py2_bytes else text
