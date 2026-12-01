# -*- coding: utf-8 -*-
"""Card-grid browser for plugins / skins: categories | cards | details."""
from __future__ import absolute_import, print_function
import os

from enigma import ePoint, eSize, eTimer, gFont
from Components.ActionMap import NumberActionMap
from Components.Console import Console
from Components.Label import Label
from Components.MenuList import MenuList
from Components.Pixmap import Pixmap
from Screens.MessageBox import MessageBox
from Screens.Screen import Screen
from Screens.VirtualKeyBoard import VirtualKeyBoard
from Tools.LoadPixmap import LoadPixmap

from .groups import group_of, order as group_order
from . import catalog
from .i18n import T
from .screens import (_start_clock, mark_opening, mark_shown, ConsoleScreen, FEED_FILTER, FEED_PREFIX, OPKG_INSTALLED, _ask_restart,
                      _guard, _run, _watch_close)
from .skin import (CARD_NAME_SIZE, CARD_W, is_flat, metrics, side_geometry, side_layout, side_slots,
                   skin_store, store_geometry, theme, uses_rows)
from .textfit import fit_one, width, wrap_two
from .utils import (compatible, item_key, load_favs, log, parse_opkg_list, pretty_name,
                    save_favs)

FEED, FAV, LATEST = "__feed__", "__fav__", "__new__"
MAX_LATEST = 10

# Sidebar groups live in groups.py (items are sorted by what they do)

ICON_RULES = (
    ("iptv", "tv"), ("xtream", "tv"), ("epg", "calendar"), ("media", "play"), ("video", "play"),
    ("player", "play"), ("audio", "speaker"), ("sound", "speaker"), ("panel", "grid"),
    ("translat", "globe"), ("language", "globe"), ("picon", "image"), ("channel", "antenna"),
    ("ciefp", "antenna"), ("novaler", "antenna"), ("morph", "antenna"), ("vaninbal", "antenna"),
    ("system", "gear"), ("tool", "gear"), ("setting", "gear"), ("backup", "download"),
    ("restore", "download"), ("feed", "cloud"), ("skin", "palette"),
)


def icon_key(kind, category):
    cat = (category or "").lower()
    if cat == FAV:
        return "star"
    for word, key in ICON_RULES:
        if word in cat:
            return key
    return "palette" if kind == "skin" else "plug"


def clip(text, n):
    """Shorten text to n characters (counted as characters, also for UTF-8 Arabic on Python 2)."""
    text = text or ""
    py2_bytes = isinstance(text, bytes) and str is bytes
    if py2_bytes:
        text = text.decode("utf-8", "replace")
    text = u" ".join(text.split())
    if len(text) > n:
        text = text[:n - 1].rstrip() + u"..."
    return text.encode("utf-8") if py2_bytes else text


def guard_all(cls):
    for name, fn in list(cls.__dict__.items()):
        if callable(fn) and name != "__init__" and not name.startswith("__"):
            setattr(cls, name, _guard(fn))
    return cls


@guard_all
class O4TStore(Screen):
    def __init__(self, session, kind):
        self.kind = kind
        mark_opening("store-" + kind)
        self.cols, self.per, self.xy, self.off = store_geometry()
        self.flat = is_flat()
        self.rowsmode = uses_rows()
        self.skin = skin_store("O4TStore")
        Screen.__init__(self, session)
        self.console = Console()
        _watch_close(self)
        self.favs = load_favs()
        self.installed = {}
        self.show_all = False
        self.o4_query = ""
        self.cat_keys = []        # parallel to the sidebar list
        self.cat_idx = 0
        self.rows = []            # items of the selected category
        self.o4_page = 0
        self.o4_pos = 0              # card index on the page
        self.o4_focus = "side"
        self.o4_loading = False
        self["cats"] = MenuList([])
        self._vis = self._groups = self._latest = None     # caches (see reset_cache)
        self._px = {}
        for i in range(side_slots()):
            self["sbg%d" % i] = (Label if self.flat else Pixmap)()
            self["sbt%d" % i] = Label("")
        self["sstxt"] = Label("")
        self.side_names, self.side_size = [], 22
        self["ssel"] = (Label if self.flat else Pixmap)()
        self.side_pitch, self.side_h = 40, 40
        self["title"] = Label("")
        self["search"] = Label(T("search_hint"))
        self["status"] = Label("")
        self["pager"] = Label("")
        box = Label if self.flat else Pixmap     # flat designs draw boxes as coloured labels
        self["sel"] = box()
        for i in range(self.per):
            self["cbg%d" % i] = box()
            self["ci%d" % i] = Pixmap()
            self["cn%d" % i] = Label("")
            self["cd%d" % i] = Label("")
            self["cv%d" % i] = Label("")
            self["cp%d" % i] = box()
            self["cl%d" % i] = Label("")
        self["di"] = Pixmap()
        for nm in ("dn", "dd", "dpt", "dp", "dct", "dc", "drt", "dr", "db0", "db1"):
            self[nm] = Label("")
        self["key_red"] = Label(T("k_back"))
        self["key_green"] = Label(T("k_install"))
        self["key_yellow"] = Label(T("k_remove"))
        self["key_blue"] = Label(T("k_sync"))
        self["contact"] = Label(T("contact"))
        self["clock"] = Label("")
        _start_clock(self)
        from .version import VERSION
        self["ver"] = Label("v" + VERSION)
        actions = {
            "ok": self.do_ok, "cancel": self.do_back, "red": self.do_back,
            "green": self.do_install, "yellow": self.do_remove, "blue": self.do_sync,
            "menu": self.do_search,
            "left": self.go_left, "right": self.go_right, "up": self.go_up, "down": self.go_down,
            "2": self.do_compat, "7": self.page_prev, "9": self.page_next,
        }
        self["actions"] = NumberActionMap(
            ["OkCancelActions", "ColorActions", "DirectionActions", "MenuActions",
             "NumberActions"], actions, -1)
        self["cats"].onSelectionChanged.append(self.side_changed)
        # category switches are applied after a short pause, so holding UP/DOWN doesn't redraw every step
        self.cat_timer = eTimer()
        try:
            self.cat_timer.callback.append(self.load_category)
        except AttributeError:
            self._cat_conn = self.cat_timer.timeout.connect(self.load_category)
        self.onClose.append(self.stop_cat_timer)
        self.onLayoutFinish.append(self.layout_done)

    # ------------------------------------------------------------ setup
    def layout_done(self):
        mark_shown()
        self["cats"].hide()      # keeps the selection only; the captions are the sbt labels
        self.build_cats()
        self.set_focus("side")
        _run(self.console, OPKG_INSTALLED, self.got_installed)

    def got_installed(self, data, retval):
        self.installed = dict((p["pkg"], p["version"]) for p in parse_opkg_list(data))
        self.draw_page()

    def stop_cat_timer(self):
        self.cat_timer.stop()

    def reset_cache(self):
        self._vis = self._groups = self._latest = None

    def visible(self):
        if self._vis is None:
            items = catalog.items(self.kind)
            self._vis = items if self.show_all else [i for i in items if compatible(i)]
        return self._vis

    def group_rows(self):
        """{group: [items]} built once (the keyword rules are slow when run for every key press)."""
        if self._groups is None:
            groups = {}
            for it in self.visible():
                groups.setdefault(group_of(self.kind, it), []).append(it)
            self._groups = groups
        return self._groups

    def layout_side(self, n):
        """Spread n category buttons over the whole list height: no scrolling, no empty strip."""
        pitch, h, size = side_layout(n)
        self.side_pitch, self.side_h = pitch, h
        m = metrics()
        x, y0, w = side_geometry()
        self.side_size = size
        if self.rowsmode:
            img, sel = "srow_%d" % h, "srow_sel_%d" % h
        else:
            img, sel = "sbtn_%d" % h, "sbtn_sel_%s_%d" % (theme(), h)
        for i in range(side_slots()):
            wdg = self["sbg%d" % i]
            try:
                if i >= n:
                    wdg.hide()
                    self["sbt%d" % i].hide()
                    continue
                wdg.instance.move(ePoint(m.S(x), m.S(y0 + i * pitch + (pitch - h) // 2)))
                wdg.instance.resize(eSize(m.S(w), m.S(h)))
                if not self.flat:
                    wdg.instance.setPixmap(self.px(img))
                wdg.show()
                self.place_text("sbt%d" % i, i)
                self["sbt%d" % i].show()
            except Exception as exc:
                log("side button layout failed: %s" % exc)
        try:
            self["ssel"].instance.resize(eSize(m.S(w), m.S(h)))
            if not self.flat:
                self["ssel"].instance.setPixmap(self.px(sel))
        except Exception:
            pass
        self.update_side_sel()

    def place_text(self, name, row):
        """Put a category caption exactly on button number row (vertically centred)."""
        m = metrics()
        x, y0, w = side_geometry()
        y = y0 + row * self.side_pitch + (self.side_pitch - self.side_h) // 2
        wdg = self[name].instance
        wdg.move(ePoint(m.S(x), m.S(y + m.drop(self.side_size))))
        wdg.resize(eSize(m.S(w), m.S(self.side_h)))

    def side_font(self, name, text):
        """The tier's font size, made smaller only when the caption is too wide for the button."""
        m = metrics()
        _x, _y, w = side_geometry()
        size = self.side_size
        while size > 16 and width(text) * size * 1.06 * m.fs / 10000.0 > w - 32:
            size -= 1
        face, px = m.font(size, True).split(";")
        self[name].instance.setFont(gFont(face, int(px)))

    def draw_side_text(self):
        """Captions of all buttons; the selected one is written by 'sstxt' above the highlight."""
        for i in range(side_slots()):
            text = self.side_names[i] if i < len(self.side_names) else ""
            try:
                if i == self.cat_idx:
                    self.side_font("sstxt", text)
                    self["sstxt"].setText(text)
                    self.place_text("sstxt", i)
                    text = ""
                else:
                    self.side_font("sbt%d" % i, text)
            except Exception as exc:
                log("side caption failed: %s" % exc)
            self["sbt%d" % i].setText(text)

    def update_side_sel(self):
        m = metrics()
        x, y0, _w = side_geometry()
        try:
            self["ssel"].instance.move(ePoint(m.S(x), m.S(
                y0 + self.cat_idx * self.side_pitch + (self.side_pitch - self.side_h) // 2)))
            self["ssel"].show()
        except Exception:
            pass
        self.draw_side_text()

    def build_cats(self):
        self.reset_cache()
        entries = self.cat_entries()
        self.cat_keys = [e[0] for e in entries]
        self.cat_idx = 0
        self.side_names = [e[1] for e in entries]
        self.layout_side(len(entries))
        self["cats"].setList(self.side_names)
        start = 1 if len(entries) > 1 else 0
        self.cat_idx = start
        try:
            self["cats"].moveToIndex(start)
        except Exception:
            pass
        self.update_side_sel()
        self.load_category()

    def latest_rows(self):
        if self._latest is None:
            rows = []
            for it in catalog.latest(MAX_LATEST, None if self.show_all else compatible):
                c = dict(it)
                c["where"] = "%s > %s" % (T("nw_skin" if it["type"] == "skin" else "nw_plugin"), it["category"])
                rows.append(c)
            self._latest = rows
        return self._latest

    def gname(self, g):
        return T("g_pcomm" if (g == "community" and self.kind == "plugin") else "g_" + g)

    def cat_entries(self):
        counts = dict((g, len(r)) for g, r in self.group_rows().items())
        order = group_order(self.kind)
        entries = [(FEED, T("cat_feed"))]
        if self.kind == "plugin":                      # "Latest additions": newest plugins, skins and tools
            n = len(self.latest_rows())
            if n:
                entries.append((LATEST, "%s (%d)" % (T("cat_new"), n)))
        entries += [(g, "%s (%d)" % (self.gname(g), counts[g])) for g in order if counts.get(g)]
        return entries

    # ------------------------------------------------------------ data
    def side_changed(self):
        try:
            idx = self["cats"].getSelectionIndex()
        except Exception:
            return
        if idx != self.cat_idx and self.cat_keys:
            self.cat_idx = idx
            self.o4_query = ""
            self.update_side_sel()
            self.cat_timer.start(70, True)

    def current_cat(self):
        if self.o4_query:
            return None
        return self.cat_keys[self.cat_idx] if self.cat_keys else None

    def load_category(self):
        cat = self.current_cat()
        self.o4_page, self.o4_pos = 0, 0
        if self.o4_query:
            q = self.o4_query.lower()
            self.rows = [i for i in self.visible() if q in i["name"].lower()
                         or q in i.get("desc", "").lower() or q in i.get("pkg", "").lower()]
        elif cat == LATEST:
            self.rows = self.latest_rows()
        elif cat == FEED:
            self.rows = []
            self.o4_loading = True
            self["status"].setText(T("loading"))
            cmd = "opkg list 2>/dev/null | grep '^%s' | %s" % (FEED_PREFIX[self.kind], FEED_FILTER)
            _run(self.console, cmd, self.got_feed)
            self.draw_page()
            return
        else:
            self.rows = list(self.group_rows().get(cat, []))
        self.o4_loading = False
        self.draw_page()

    def got_feed(self, data, retval):
        if self.current_cat() != FEED:
            return
        rows = []
        for p in parse_opkg_list(data):
            p.update({"name": pretty_name(p["pkg"]), "method": "feed",
                      "category": T("cat_feed"), "type": self.kind})
            rows.append(p)
        rows.sort(key=lambda i: i["name"].lower())
        self.rows = rows
        self.o4_loading = False
        self.draw_page()

    def is_installed(self, it):
        if it.get("pkg") and it["pkg"] in self.installed:
            return True
        return bool(it.get("path")) and os.path.exists(it["path"])

    # ------------------------------------------------------------ drawing
    def pages(self):
        return max(1, (len(self.rows) + self.per - 1) // self.per)

    def page_items(self):
        return self.rows[self.o4_page * self.per:(self.o4_page + 1) * self.per]

    def px(self, name, size=None):
        key = (name, size)
        if key not in self._px:         # icons are reused all the time: load each file once
            try:
                m = metrics()
                self._px[key] = LoadPixmap(m.icon(name, size) if size else m.pix(name))
            except Exception:
                self._px[key] = None
        return self._px[key]

    def draw_page(self):
        items = self.page_items()
        if self.o4_pos >= len(items):
            self.o4_pos = max(0, len(items) - 1)
        cat = self.current_cat()
        base = T("m_plugins") if self.kind == "plugin" else T("m_skins")
        if self.o4_query:
            self.set_title("%s - %s" % (base, T("search_all")))
            self["search"].setText(self.o4_query)
        else:
            name = T("cat_feed") if cat == FEED else (T("cat_new") if cat == LATEST else (self.gname(cat) if cat else ""))
            self.set_title(base if (not name or name == base) else "%s - %s" % (base, name), name)
            self["search"].setText(T("search_hint"))
        for i in range(self.per):
            has = i < len(items)
            for nm in ("cbg", "ci", "cp"):
                w = self["%s%d" % (nm, i)]
                try:
                    (w.show if has else w.hide)()
                except Exception:
                    pass
            if not has:
                for nm in ("cn", "cd", "cl", "cv"):
                    self["%s%d" % (nm, i)].setText("")
                continue
            it = items[i]
            if self.rowsmode:
                # 310 px box, 27 px font
                self["cn%d" % i].setText(fit_one(it["name"], int(310 * 10000.0 / (27 * 1.06 * metrics().fs))))
            else:
                self["cn%d" % i].setText(wrap_two(it["name"], self.name_width()))
            self["cd%d" % i].setText(clip(it.get("desc") or it.get("category", ""),
                                          30 if self.rowsmode else 26))
            self["cv%d" % i].setText(clip(str(it.get("version") or ""), 9) if self.rowsmode else "")
            self["cl%d" % i].setText(T("k_reinstall") if self.is_installed(it) else T("k_install"))
            if not self.flat:
                try:
                    self["ci%d" % i].instance.setPixmap(
                        self.px("ci_" + icon_key(it.get("type") or self.kind, it.get("category", "")),
                                52 if self.rowsmode else 72))
                except Exception:
                    pass
        self["status"].setText("" if (items or self.o4_loading) else T("empty"))
        self["pager"].setText(T("pager") % (self.o4_page + 1, self.pages(), len(self.rows)))
        self.draw_detail()
        self.draw_sel()

    def set_title(self, text, short=""):
        """Title left of the search box; drops to the section name alone when both don't fit."""
        box, size = (370, 34) if self.rowsmode else (470, 36)
        limit = int(box * 10000.0 / (size * 1.06 * metrics().fs))
        if short and width(text) > limit:
            text = short
        self["title"].setText(fit_one(text, limit))

    def name_width(self):
        """Room for one line of a card name, in textfit units (depends on the font-size setting)."""
        return int((CARD_W - 20) * 10000.0 / (CARD_NAME_SIZE * 1.06 * metrics().fs))

    def draw_sel(self):
        try:
            if self.o4_focus == "grid" and self.page_items():
                x, y = self.xy(self.o4_pos)
                m = metrics()
                self["sel"].instance.move(ePoint(m.S(x + self.off[0]), m.S(y + self.off[1])))
                self["sel"].show()
            else:
                self["sel"].hide()
        except Exception:
            pass

    def current(self):
        items = self.page_items()
        return items[self.o4_pos] if items and self.o4_pos < len(items) else None

    def draw_detail(self):
        it = self.current()
        if not it:
            for nm in ("dn", "dd", "dpt", "dp", "dct", "dc", "drt", "dr", "db0", "db1"):
                self[nm].setText("")
            return
        self["dn"].setText(clip(it["name"], 26))
        self["dd"].setText(clip(it.get("desc", ""), 90 if self.rowsmode else 150))
        self["dpt"].setText(T("s_path"))
        path = it.get("path") or "-"
        self["dp"].setText(path if len(path) <= 44 else "..." + path[-41:])
        self["dct"].setText(T("category"))
        self["dc"].setText(clip(it.get("where") or it.get("category", "") or "-", 30))
        self["drt"].setText(T("version"))
        self["dr"].setText(clip(str(it.get("version") or "-"), 30))
        self["db0"].setText(T("k_reinstall") if self.is_installed(it) else T("k_install_now"))
        self["db1"].setText(T("k_remove"))
        if not self.flat:
            try:
                self["di"].instance.setPixmap(self.px("ci_" + icon_key(it.get("type") or self.kind, it.get("category", ""))))
            except Exception:
                pass

    # ------------------------------------------------------------ focus / keys
    def set_focus(self, where):
        self.o4_focus = where
        self.draw_sel()

    def go_left(self):
        if self.o4_focus == "side":
            return
        if self.o4_pos % self.cols == 0:
            self.set_focus("side")
        else:
            self.o4_pos -= 1
            self.after_move()

    def go_right(self):
        if self.o4_focus == "side":
            if self.page_items():
                self.set_focus("grid")
                self.draw_detail()
            return
        n = len(self.page_items())
        if self.o4_pos % self.cols < self.cols - 1 and self.o4_pos + 1 < n:
            self.o4_pos += 1
            self.after_move()

    def go_up(self):
        if self.o4_focus == "side":
            self["cats"].up()
            return
        if self.o4_pos >= self.cols:
            self.o4_pos -= self.cols
            self.after_move()
        elif self.o4_page > 0:
            self.o4_page -= 1
            self.o4_pos = min(len(self.page_items()) - 1, self.o4_pos + self.per - self.cols)
            self.draw_page()

    def go_down(self):
        if self.o4_focus == "side":
            self["cats"].down()
            return
        n = len(self.page_items())
        if self.o4_pos + self.cols < n:
            self.o4_pos += self.cols
            self.after_move()
        elif (self.o4_page + 1) * self.per < len(self.rows):
            self.o4_page += 1
            self.o4_pos = min(self.o4_pos % self.cols, len(self.page_items()) - 1)
            self.draw_page()

    def after_move(self):
        self.draw_detail()
        self.draw_sel()

    def page_prev(self):
        if self.o4_page > 0:
            self.o4_page -= 1
            self.o4_pos = 0
            self.draw_page()

    def page_next(self):
        if (self.o4_page + 1) * self.per < len(self.rows):
            self.o4_page += 1
            self.o4_pos = 0
            self.draw_page()

    def do_back(self):
        if self.o4_focus == "grid":
            self.set_focus("side")
        elif self.o4_query:
            self.o4_query = ""
            self.load_category()
        else:
            self.close()

    def do_ok(self):
        if self.o4_focus == "side":
            self.go_right()
        else:
            self.do_install()

    # ------------------------------------------------------------ actions
    def do_install(self):
        if self.o4_focus == "side":
            return self.go_right()
        it = self.current()
        cmd = catalog.install_cmd(it) if it else None
        if not cmd:
            return
        log("install: %s | %s" % (it["name"], cmd))
        self.session.openWithCallback(self.after_change, ConsoleScreen, title=it["name"],
                                      cmdlist=[cmd])

    def do_remove(self):
        it = self.current()
        cmd = catalog.remove_cmd(it) if it else None
        if not cmd:
            return

        def go(answer):
            if answer:
                log("remove: %s | %s" % (it["name"], cmd))
                self.session.openWithCallback(self.after_change, ConsoleScreen,
                                              title=it["name"], cmdlist=[cmd])
        self.session.openWithCallback(go, MessageBox, "%s\n\n%s" % (T("confirm_remove"), it["name"]),
                                      MessageBox.TYPE_YESNO)

    def after_change(self, *args):
        _run(self.console, OPKG_INSTALLED, self.got_installed)
        _ask_restart(self)

    def build_labels_only(self):
        keep = self.cat_idx
        entries = self.cat_entries()
        self.side_names = [e[1] for e in entries]
        self["cats"].setList(self.side_names)
        try:
            self["cats"].moveToIndex(keep)
        except Exception:
            pass
        self.cat_idx = keep
        self.update_side_sel()
        self.draw_page()

    def do_compat(self):
        self.show_all = not self.show_all
        self.session.open(MessageBox, T("compat_shown") if self.show_all else T("compat_hidden"),
                          MessageBox.TYPE_INFO, timeout=2)
        self.build_cats()

    def do_sync(self):
        def done(ok):
            self.session.open(MessageBox, T("synced") if ok else T("sync_failed"),
                              MessageBox.TYPE_INFO if ok else MessageBox.TYPE_WARNING, timeout=4)
            self.build_cats()
        catalog.refresh(self.console, done)

    def do_search(self):
        self.session.openWithCallback(self.got_search, VirtualKeyBoard, title=T("search"),
                                      text=self.o4_query)

    def got_search(self, text=None):
        if text is None:
            return
        self.o4_query = text.strip()
        self.load_category()
        if self.rows:
            self.set_focus("grid")
            self.draw_detail()
