# Copyright (C) 2026 SiliconBrane Inc.
#
# This file is part of KiCad AI Router.
#
# KiCad AI Router is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# KiCad AI Router is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with KiCad AI Router. If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""The placement window: place the parts, look at the result, keep what
is good and place the rest again, then save it as a new board.  What it
knows is in place.review.Review; this is only the window."""
import os, tempfile, threading, webbrowser
import wx

try:
    from . import backend_client, intent as I, kicad_tools, pipeline, ui_model
    from .place import child, review as R, solver
except ImportError:   # loaded as a loose file
    import importlib, sys
    _here = os.path.dirname(os.path.abspath(__file__)); sys.path.append(os.path.dirname(_here)); _p = os.path.basename(_here)
    backend_client, I, kicad_tools, pipeline, ui_model, child, R, solver = (importlib.import_module('%s.%s' % (_p, m)) for m in ('backend_client', 'intent', 'kicad_tools', 'pipeline', 'ui_model', 'place.child', 'place.review', 'place.solver'))

LEVEL = {'fault': ('Fault', wx.Colour(200, 0, 0)), 'broken': ('Rule', wx.Colour(170, 100, 0)), 'wish': ('Suggestion', wx.Colour(90, 90, 90)), 'note': ('Note', wx.Colour(20, 90, 190)), 'board': ('Board', wx.Colour(200, 0, 0)), 'part': ('Part', wx.Colour(200, 0, 0))}


class Stopped(Exception):
    pass


class Picture(wx.Panel):
    """The board with its parts; a click keeps a part or lets it go."""

    def __init__(self, parent, on_part):
        super().__init__(parent, style=wx.FULL_REPAINT_ON_RESIZE | wx.BORDER_SIMPLE); self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.pic = self.crowd = None; self.keep = set(); self.moved = set(); self.found = []; self.at = None; self.show_crowd = True; self.on_part = on_part
        self.Bind(wx.EVT_PAINT, self._paint); self.Bind(wx.EVT_LEFT_DOWN, self._click); self.SetMinSize((420, 320))

    def _view(self):
        w, h = self.GetClientSize(); x0, y0, x1, y1 = self.pic['box']; k = min((w - 24) / max(x1 - x0, 1e-6), (h - 24) / max(y1 - y0, 1e-6))
        return max(k, 1e-6), (w - k * (x1 - x0)) / 2 - k * x0, (h - k * (y1 - y0)) / 2 - k * y0

    def _click(self, evt):
        if not self.pic: return
        k, ox, oy = self._view(); p = evt.GetPosition(); self.on_part((p.x - ox) / k, (p.y - oy) / k)

    def _paint(self, _evt):
        dc = wx.AutoBufferedPaintDC(self); self.draw(dc)

    def draw(self, dc):
        dc.SetBackground(wx.Brush(wx.Colour(250, 250, 248))); dc.Clear()
        if not self.pic: return
        k, ox, oy = self._view(); X = lambda v: int(round(v * k + ox)); Y = lambda v: int(round(v * k + oy))
        c = self.crowd
        if c and self.show_crowd:
            dc.SetPen(wx.TRANSPARENT_PEN)
            for i, u in enumerate(c['use']):
                if u < 0.25: continue
                x, y = c['x'] + i % c['nx'] * c['cell'], c['y'] + i // c['nx'] * c['cell']; t = min(1.0, (u - 0.25) / 0.75)
                dc.SetBrush(wx.Brush(wx.Colour(255, int(235 - 130 * t), int(200 - 160 * t)))); dc.DrawRectangle(X(x), Y(y), X(x + c['cell']) - X(x) + 1, Y(y + c['cell']) - Y(y) + 1)
        dc.SetPen(wx.Pen(wx.Colour(40, 40, 40), 2))
        for a, b, e, f in self.pic['outline']: dc.DrawLine(X(a), Y(b), X(e), Y(f))
        dc.SetFont(wx.Font(wx.FontInfo(7)))
        for r, p in sorted(self.pic['parts'].items(), key=lambda q: -(q[1]['box'][2] - q[1]['box'][0]) * (q[1]['box'][3] - q[1]['box'][1])):
            a, b, e, f = p['box']; kept = r in self.keep
            dc.SetBrush(wx.TRANSPARENT_BRUSH if not kept else wx.Brush(wx.Colour(190, 225, 190)))
            dc.SetPen(wx.Pen(wx.Colour(0, 120, 0) if kept else wx.Colour(20, 90, 190) if r in self.moved else wx.Colour(130, 130, 130), 2 if kept else 1, wx.PENSTYLE_SOLID if p['side'] == 'top' else wx.PENSTYLE_SHORT_DASH))
            dc.DrawRectangle(X(a), Y(b), max(3, X(e) - X(a)), max(3, Y(f) - Y(b)))
            tw, th = dc.GetTextExtent(r)
            if tw < X(e) - X(a) and th < Y(f) - Y(b): dc.DrawText(r, X(a) + 2, Y(b) + 1)
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        for i, f in enumerate(self.found):
            if f['x'] is None: continue
            on = i == self.at; dc.SetPen(wx.Pen(LEVEL[f['level']][1], 3 if on else 1)); dc.DrawCircle(X(f['x']), Y(f['y']), 14 if on else 6)


NOTICE = ('Experimental: on our 22 test boards 12 were fully connected after placing and routing, against 16 with the original hand placement. '
          'Look at the result closely before you use it.')


def number(t):
    """What somebody typed as a length in mm, or None."""
    try: v = float(t.strip().replace(',', '.'))
    except ValueError: return None
    return v if abs(v) <= 1000 else None


class Outline(wx.Panel):
    """One footprint: its pads, its origin and the body as entered."""

    def __init__(self, parent, pads):
        super().__init__(parent, size=(170, 130), style=wx.FULL_REPAINT_ON_RESIZE | wx.BORDER_SIMPLE); self.SetBackgroundStyle(wx.BG_STYLE_PAINT); self.pads, self.body = pads, None
        self.Bind(wx.EVT_PAINT, lambda e: self.draw(wx.AutoBufferedPaintDC(self)))

    def show(self, size): self.body = size and (size[2] - size[0] / 2, size[3] - size[1] / 2, size[2] + size[0] / 2, size[3] + size[1] / 2); self.Refresh()

    def draw(self, dc):
        dc.SetBackground(wx.Brush(wx.Colour(250, 250, 248))); dc.Clear(); q = self.pads + ([self.body] if self.body else []) + [(0, 0, 0, 0)]; w, h = self.GetClientSize()
        x0, y0, x1, y1 = min(b[0] for b in q), min(b[1] for b in q), max(b[2] for b in q), max(b[3] for b in q); k = min((w - 16) / max(x1 - x0, .1), (h - 16) / max(y1 - y0, .1)); ox, oy = (w - k * (x0 + x1)) / 2, (h - k * (y0 + y1)) / 2
        box = lambda b: dc.DrawRectangle(int(round(b[0] * k + ox)), int(round(b[1] * k + oy)), max(2, int(round((b[2] - b[0]) * k))), max(2, int(round((b[3] - b[1]) * k))))
        if self.body: dc.SetPen(wx.Pen(wx.Colour(20, 90, 190), 2)); dc.SetBrush(wx.Brush(wx.Colour(225, 235, 250))); box(self.body)
        dc.SetPen(wx.TRANSPARENT_PEN); dc.SetBrush(wx.Brush(wx.Colour(190, 120, 60))); [box(b) for b in self.pads]
        dc.SetPen(wx.Pen(wx.Colour(0, 0, 0))); x, y = int(ox), int(oy); dc.DrawLine(x - 5, y, x + 6, y); dc.DrawLine(x, y - 5, x, y + 6)


class SizeDialog(wx.Dialog):
    """Asks for the size of parts whose footprint does not show it.  A row
    is one footprint; what is left empty stays unknown."""

    def __init__(self, parent, groups):
        super().__init__(parent, title='How big are these parts?', style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER); self.rows = []; box = wx.BoxSizer(wx.VERTICAL)
        t = wx.StaticText(self, label='The footprints of these parts do not show how big the body is. Enter its size from the datasheet, in mm, as the footprint lies in the footprint editor. The drawing shows the pads (brown), the origin (cross) and the body you enter (blue): check that it lies right. A row you leave empty: those parts are not placed, and under parts that stay where they are others may come to lie.'); t.Wrap(620); box.Add(t, 0, wx.ALL, 10)
        area = wx.ScrolledWindow(self, style=wx.VSCROLL); area.SetScrollRate(0, 10); inner = wx.BoxSizer(wx.VERTICAL)
        for g in groups:
            row = wx.BoxSizer(wx.HORIZONTAL); pic = Outline(area, g['pads']); row.Add(pic, 0, wx.RIGHT, 10); col = wx.BoxSizer(wx.VERTICAL)
            name = wx.StaticText(area, label=(g['lib'].split(':')[-1] or 'Footprint without a name') + (' \u2014 ' + g['part'] if g['part'] else '')); name.SetFont(name.GetFont().Bold()); col.Add(name); col.Add(wx.StaticText(area, label=R.precheck.some(g['refs'], 6) + (' (on the bottom, drawn as seen from the top)' if g['side'] == 'bottom' else '')), 0, wx.TOP, 2)
            line = wx.FlexGridSizer(0, 4, 4, 6); f = {}
            for k, label, v in (('w', 'Width', ''), ('h', 'Height', ''), ('x', 'Middle x', '%g' % g['centre'][0]), ('y', 'Middle y', '%g' % g['centre'][1])):
                f[k] = wx.TextCtrl(area, value=v, size=(70, -1)); line.Add(wx.StaticText(area, label=label), 0, wx.ALIGN_CENTER_VERTICAL); line.Add(f[k]); f[k].Bind(wx.EVT_TEXT, lambda e: self.changed())
            f['x'].SetToolTip('The middle of the body, seen from the origin of the footprint'); f['y'].SetToolTip('The middle of the body, seen from the origin of the footprint; down is positive, as in KiCad'); col.Add(line, 0, wx.TOP, 6)
            if g['link'].startswith(('http://', 'https://')): b = wx.Button(area, label='Open the datasheet'); b.Bind(wx.EVT_BUTTON, lambda e, u=g['link']: webbrowser.open(u)); col.Add(b, 0, wx.TOP, 6)
            row.Add(col, 1, wx.EXPAND); inner.Add(row, 0, wx.EXPAND | wx.ALL, 8); self.rows.append((g, f, pic))
        area.SetSizer(inner); need = inner.CalcMin(); area.SetMinSize((max(620, need.x + 30), min(need.y, 420))); box.Add(area, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 6)
        self.wrong = wx.StaticText(self, label=''); self.wrong.SetForegroundColour(wx.Colour(200, 0, 0)); box.Add(self.wrong, 0, wx.EXPAND | wx.ALL, 8)
        self.ok = wx.Button(self, wx.ID_OK, 'Continue'); end = wx.BoxSizer(wx.HORIZONTAL); end.AddStretchSpacer(); end.Add(self.ok); end.Add(wx.Button(self, wx.ID_CANCEL, 'Stop'), 0, wx.LEFT, 6); box.Add(end, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizerAndFit(box); self.changed(); self.CentreOnParent()

    def size(self, f):
        """(size or None, what is wrong or '')"""
        t = [f[k].GetValue().strip() for k in 'whxy']; v = [number(x) for x in t]
        if not t[0] and not t[1]: return None, ''
        if None in v or min(v[:2]) < .1: return None, 'Enter width and height in mm, from 0.1 to 1000, and the middle.'
        return v, ''

    def changed(self):
        bad = ''
        for _g, f, pic in self.rows: v, why = self.size(f); pic.show(v); bad = bad or why
        self.wrong.SetLabel(bad); self.ok.Enable(not bad)

    def sizes(self): return {r: v for g, f, _p in self.rows for v in (self.size(f)[0],) if v for r in g['refs']}


LOST = 20                      # status requests in a row that may fail, 3 s apart


class PlaceDialog(wx.Dialog):
    def __init__(self, parent, board_path, cfg, engine=None):
        super().__init__(parent, title='Place parts (experimental) \u2014 %s' % os.path.basename(board_path), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.cfg, self.engine, self.tmp, self.saved = cfg, engine, tempfile.TemporaryDirectory(), None
        it = I.load(board_path) if cfg.get('engineered_nets', True) else None
        self.rev = R.Review(board_path, it.data if it else None, self.tmp.name); self.stop = threading.Event(); self.running = False; self.kept_result = None
        box = wx.BoxSizer(wx.VERTICAL); top = wx.BoxSizer(wx.HORIZONTAL); note = wx.StaticText(self, label=NOTICE, style=wx.ST_NO_AUTORESIZE); note.SetForegroundColour(wx.Colour(170, 100, 0)); box.Add(note, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.how = wx.Choice(self, choices=['New placement of all parts', 'Improve the placement there is']); self.how.SetSelection(0)
        self.tries = wx.SpinCtrl(self, min=1, max=24, initial=R.flow.TRIES, size=(60, -1)); self.tries.SetToolTip('Every try is placed and routed for a short time; the best few are routed longer, and the best one is shown. More tries take longer.')
        self.sides = wx.CheckBox(self, label='Use both sides'); self.sides.SetToolTip('Small parts may move to the other side of the board, for boards that are too full. Connectors, switches and lights stay on their side. Assembly on two sides costs more.')
        self.full = wx.SpinCtrl(self, min=0, max=1440, initial=0, size=(64, -1)); self.full.SetToolTip('0: off. Where the test routes leave connections open, the best few tries are routed fully, until one is complete or this many minutes have passed; small parts beside the last open connections may move a little. The new board then has its tracks. Boards that complete take a few minutes each, others more than an hour.')
        self.go = wx.Button(self, label='Place parts'); self.halt = wx.Button(self, label='Cancel'); self.halt.Disable()
        for w, g in ((self.how, 0), (wx.StaticText(self, label='Tries'), 12), (self.tries, 4), (self.sides, 12), (wx.StaticText(self, label='Full routing, minutes'), 12), (self.full, 4), (self.go, 12), (self.halt, 6)): top.Add(w, 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, g)
        box.Add(top, 0, wx.ALL, 8); self.head = wx.StaticText(self, label='Parts you locked in KiCad, and those named as fixed in the design intent, stay where they are. Your board is not changed.', style=wx.ST_NO_AUTORESIZE); box.Add(self.head, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        mid = wx.BoxSizer(wx.HORIZONTAL); left = wx.BoxSizer(wx.VERTICAL); self.pic = Picture(self, self.click_part); left.Add(self.pic, 1, wx.EXPAND)
        self.crowd = wx.CheckBox(self, label='Show where tracks will be crowded'); self.crowd.SetValue(True); left.Add(self.crowd, 0, wx.TOP, 4); mid.Add(left, 3, wx.EXPAND)
        right = wx.BoxSizer(wx.VERTICAL); self.list = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL); [self.list.InsertColumn(i, t, width=w) for i, (t, w) in enumerate((('', 85), ('What', 330)))]
        right.Add(self.list, 1, wx.EXPAND); self.kept = wx.StaticText(self, label=''); right.Add(self.kept, 0, wx.EXPAND | wx.TOP, 4)
        row = wx.BoxSizer(wx.HORIZONTAL); self.all_b, self.none_b = wx.Button(self, label='Keep all but the marked parts'), wx.Button(self, label='Keep none'); row.Add(self.all_b); row.Add(self.none_b, 0, wx.LEFT, 6); right.Add(row, 0, wx.TOP, 4); mid.Add(right, 2, wx.EXPAND | wx.LEFT, 8)
        box.Add(mid, 1, wx.EXPAND | wx.ALL, 8); self.log = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 80)); box.Add(self.log, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        end = wx.BoxSizer(wx.HORIZONTAL); self.back_b, self.see_b, self.save_b, self.close_b = (wx.Button(self, label=t) for t in ('Back to the last result', 'Look at it in KiCad', 'Save as a new board\u2026', 'Close')); end.Add(self.back_b); end.AddStretchSpacer()
        for b in (self.see_b, self.save_b, self.close_b): end.Add(b, 0, wx.LEFT, 6)
        box.Add(end, 0, wx.EXPAND | wx.ALL, 8); self.SetSizer(box)
        ca = wx.GetClientDisplayRect(); w, h, mw, mh = ui_model.capped_open_size(1060, 720, ca.width, ca.height); self.SetMinSize((mw, mh)); self.SetSize(wx.Size(w, h))
        for b, f in ((self.go, self.start), (self.halt, self.cancel), (self.back_b, self.back), (self.see_b, self.look), (self.save_b, self.save), (self.close_b, self.close), (self.all_b, self.keep_good), (self.none_b, self.keep_none)): b.Bind(wx.EVT_BUTTON, lambda e, f=f: f())
        self.crowd.Bind(wx.EVT_CHECKBOX, lambda e: self._crowd()); self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda e: self.locate(e.GetIndex())); self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self.datasheet(e.GetIndex())); self.Bind(wx.EVT_CLOSE, lambda e: self.close()); self.refresh()

    # ------------------------------------------------------------ show
    def refresh(self):
        r = self.rev.last; text = r['text'] if r else self.rev.before; p = self.pic
        p.pic = R.picture(text); track, gap = solver.track_and_gap(self.rev.path); p.crowd = R.crowding(text, track + gap); p.moved = {m['ref'] for m in r['moved']} if r else set(); p.found = R.rows(r) if r else []; p.at = None
        self._list()
        if r: self.head.SetLabel(R.headline(r) + '. Click a part to keep it where it is (green).')
        self._kept(); self._buttons()

    def _list(self):
        self.list.DeleteAllItems()
        for i, f in enumerate(self.pic.found): self.list.InsertItem(i, LEVEL[f['level']][0]); self.list.SetItem(i, 1, f['text']); self.list.SetItemTextColour(i, LEVEL[f['level']][1])

    def _kept(self):
        self.pic.keep = self.rev.keep; n = len(self.rev.keep); self.kept.SetLabel('%d part%s kept' % (n, '' if n == 1 else 's') if n else 'No parts kept'); self.pic.Refresh()

    def _buttons(self):
        r = bool(self.rev.last); on = not self.running
        self.go.SetLabel('Place the rest again' if r and self.rev.keep else 'Place again' if r else 'Place parts'); self.go.Enable(on); self.halt.Enable(self.running)
        for b, k in ((self.how, True), (self.tries, True), (self.sides, True), (self.full, True), (self.all_b, r), (self.none_b, bool(self.rev.keep)), (self.back_b, len(self.rev.results) > 1), (self.see_b, r), (self.save_b, r)): b.Enable(on and k)
        self.Layout()

    def _crowd(self): self.pic.show_crowd = self.crowd.GetValue(); self.pic.Refresh()

    def locate(self, i): self.pic.at = i; self.pic.Refresh()

    def datasheet(self, i):
        """A double click on a part that is not ready opens its datasheet."""
        u = self.pic.found[i].get('link') or ''
        if u.startswith(('http://', 'https://')): webbrowser.open(u)

    def click_part(self, x, y):
        if self.running: return
        r = self.rev.nearest(x, y)
        if r: self.rev.toggle(r); self._kept(); self._buttons()

    def keep_good(self):
        bad = {r for f in self.pic.found if f['level'] in ('fault', 'broken') for r in f['refs']}; self.rev.keep = set(self.pic.pic['parts']) & set(self.rev.start) - bad; self._kept(); self._buttons()

    def keep_none(self): self.rev.keep = set(); self._kept(); self._buttons()

    # ------------------------------------------------------------ run
    def _say(self, m):
        if self.stop.is_set(): raise Stopped()
        wx.CallAfter(self._add, str(m))

    def _add(self, m):
        if self: self.log.AppendText(m + '\n')

    def start(self):
        if self.running: return
        self.running = True; self.stop.clear(); self._buttons(); tries, scratch, both, full = self.tries.GetValue(), self.how.GetSelection() == 0, self.sides.GetValue(), self.full.GetValue()
        run = self._remote if self.cfg.get('use_backend') and not self.engine else self._local
        def work():
            try:
                self._say('Checking the parts\u2026'); 
                with child.stopping(self.stop.is_set): bad = self.rev.check(self.cfg)
                if (bad or self.rev.unsized()) and not self._decide(bad): raise Stopped()
                r, err = run(tries, scratch, both, full), None
            except (Stopped, child.Cancelled): r, err = None, 'Stopped.'
            except Exception as e: r, err = None, str(e) or type(e).__name__
            wx.CallAfter(self._done, r, err)
        threading.Thread(target=work, daemon=True).start()

    def _decide(self, bad):
        """From the worker thread: show what is wrong with the parts and wait
        for the user's answer."""
        got = []; ready = threading.Event()
        def ask():
            try:
                if not self: return
                self.show_check(); groups = self.rev.unsized(); left = bad
                if groups:
                    sizes = self.ask_sizes(groups)
                    if sizes is None: got.append(False); return
                    self.rev.sizes.update(sizes); left = self.rev.bad()
                on = not left or self.ask_parts(left) and self.rev.settle()
                if on: self.rev.asked |= {q for g in groups for q in g['refs']}
                got.append(on)
            finally: ready.set()
        wx.CallAfter(ask)
        while not ready.wait(.2):
            if self.stop.is_set(): raise Stopped()
        return bool(got and got[0])

    def show_check(self):
        self.pic.found = [dict(f) for f in self.rev.checked]; self.pic.at = None; self._list(); self.pic.Refresh()

    def ask_sizes(self, groups):
        """{part: size} as far as the user knows them; None: stop."""
        d = SizeDialog(self, groups); s = d.sizes() if d.ShowModal() == wx.ID_OK else None; d.Destroy(); return s

    def ask_parts(self, bad):
        """True: repair what can be repaired and go on without the rest."""
        stop = [r for r in bad if r['level'] == 'board']; fix = [r for r in bad if r['fix']]; out = [r for r in bad if r not in stop and r not in fix]; n = lambda rows: len({q for r in rows for q in r['refs']}); text = []
        for head, rows in (('This has to be put right in KiCad first:', stop), ('%d part%s cannot be placed as they are:' % (n(out), '' if n(out) == 1 else 's'), out), ('%d part%s can be repaired on the new board:' % (n(fix), '' if n(fix) == 1 else 's'), fix)):
            if rows: text.append(head + '\n' + '\n'.join('\u2022 ' + r['text'] for r in rows[:5]) + ('\n\u2026 and more, see the list' if len(rows) > 5 else ''))
        if stop: wx.MessageBox('\n\n'.join(text), 'The parts are not ready', wx.OK | wx.ICON_WARNING, self); return False
        d = wx.MessageDialog(self, '\n\n'.join(text) + '\n\nYour own board is not changed.', 'The parts are not ready', wx.YES_NO | wx.ICON_WARNING)
        d.SetYesNoLabels('Repair and place' if not out else 'Repair, and place without the others' if fix else 'Place without them', 'Stop, I will correct them'); yes = d.ShowModal() == wx.ID_YES; d.Destroy(); return yes

    def _local(self, tries, scratch, both=False, full=0):
        try: r = self.rev.run_here(pipeline.with_deadline(self.cfg), tries, scratch, threads=max(1, min(16, os.cpu_count() or 1)), log=self._say, cancelled=self.stop.is_set, engine=self.engine, both_sides=both, full_min=full)
        except (Exception, child.Cancelled):
            if self.stop.is_set(): raise Stopped()
            raise
        if self.stop.is_set(): raise Stopped()
        return r

    def _remote(self, tries, scratch, both=False, full=0):
        url, tok = (self.cfg.get('backend_url') or 'http://127.0.0.1:8731').rstrip('/'), self.cfg.get('backend_token', ''); src, keep = self.rev.source()
        jid = backend_client.submit_place(url, tok, src, dict({'keep': keep, 'scratch': scratch, 'tries': tries, 'seed': self.rev.seeds(tries)[0]}, **({'both_sides': True} if both else {}), **({'full_min': full} if full else {}), **({'fix_parts': True} if self.rev.fix else {}), **({'leave_out': self.rev.leave} if self.rev.leave else {}), **({'sizes': self.rev.sizes} if self.rev.sizes else {})), intent=self.rev.intent)
        try: self._say('Placing on the backend: job %s' % jid); self._follow(url, tok, jid)
        except Stopped: backend_client.cancel(url, tok, jid); raise
        r = backend_client.get_place(url, tok, jid); d = self.rev.round_dir(); os.makedirs(d, exist_ok=True); r['placed'] = backend_client.download_result(url, tok, jid, os.path.join(d, 'placed.kicad_pcb')); start = os.path.join(d, 'unrouted.kicad_pcb')
        r['unrouted'] = start if backend_client.download_sidecar(url, tok, jid, 'unrouted', start) else None        # an older backend has none
        for s, ext in zip(R.naming.sidecar_paths(self.rev.path), ('.kicad_pro', '.kicad_dru')):
            if s: R.shutil.copyfile(s, os.path.join(d, 'unrouted' + ext))
            if not backend_client.download_sidecar(url, tok, jid, 'result' + ext.replace('.kicad_', '.'), os.path.join(d, 'placed' + ext)) and s: R.shutil.copyfile(s, os.path.join(d, 'placed' + ext))       # a full route adds the design intent to them
        return r

    def _follow(self, url, tok, jid):
        """Shows the job's messages until it has ended."""
        seen = []; lost = 0
        while True:
            if self.stop.wait(3): raise Stopped()
            try: j = backend_client.get_job(url, tok, jid); lost = 0
            except Exception as e:                    # one missed answer is no reason to give up hours of work
                lost += 1
                if lost >= LOST: raise RuntimeError('the backend does not answer any more (%s). Job %s may still be running there; its page shows the result' % (e, jid))
                continue
            now = [l[6:] for l in (j.get('log_tail') or '').splitlines() if l.startswith('[job] ')]; k = next((k for k in range(min(len(seen), len(now)), 0, -1) if seen[-k:] == now[:k]), 0)      # the tail moves on
            seen = now
            for l in now[k:]: self._say(l)
            if j.get('status') == 'done': return
            if j.get('status') in ('error', 'cancelled', 'interrupted'): raise RuntimeError('the backend job ended: %s' % (j.get('error') or j['status']))

    def _done(self, r, err):
        if not self: return
        self.running = False
        if err: self._add(err); self.head.SetLabel(err.splitlines()[0][:300]); self._buttons(); return
        self.rev.add(r); self.refresh()

    def cancel(self): self.stop.set(); self.halt.Disable(); self._add('Stopping\u2026')

    def back(self): self.rev.back(); self.refresh()

    # ------------------------------------------------------------ out
    def look(self):
        p, lay = self.rev.save_marked(); self._add('A copy with the findings%s is open in KiCad, for looking only: %s' % (' drawn on layer %s' % lay if lay else '', p)); self._open(p)

    def _open(self, p):
        try: kicad_tools.open_board(p)
        except OSError as e: wx.MessageBox('Could not open the board (%s).\n\nOpen it from KiCad: %s' % (e, p), 'Place parts', wx.OK | wx.ICON_ERROR, self)

    def ask_save(self):
        r = self.rev.last; n = len(r['faults']); warn = '\n\nIt still has %d placement fault%s.' % (n, '' if n == 1 else 's') if n else ''
        gone = '\n\nThe tracks and vias that were on the board are not on the new one: the parts they joined have moved.' if self.rev.results[0]['removed_copper'] else ''
        return wx.MessageBox('Save this placement as %s?\n\nYour own board stays as it is.%s%s' % (os.path.basename(R.placed_path(self.rev.path)), gone, warn), 'Place parts', wx.YES_NO | wx.ICON_QUESTION, self) == wx.YES

    def save(self):
        if not self.rev.last or not self.ask_save(): return None
        try: self.saved = self.rev.save()
        except OSError as e: wx.MessageBox('The board was not saved: %s' % e, 'Place parts', wx.OK | wx.ICON_ERROR, self); return None
        self._add('Saved: %s' % self.saved); self.head.SetLabel('Saved as %s. %s' % (os.path.basename(self.saved), 'It has its tracks; check it in KiCad.' if self.rev.last.get('full_open') == 0 else 'It has its tracks, but some connections are open.' if self.rev.last.get('routed') else 'Route that board next.')); self.kept_result = self.rev.last; return self.saved

    def ask_leave(self):
        return wx.MessageBox('The placement is still running. Stop it and close?' if self.running else 'The result has not been saved. Close and lose it?', 'Place parts', wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) == wx.YES

    def close(self):
        if (self.running or self.rev.last and self.rev.last is not self.kept_result) and not self.ask_leave(): return
        if self.running: self.stop.set()
        self.EndModal(wx.ID_OK if self.saved else wx.ID_CANCEL) if self.IsModal() else self.Hide()
