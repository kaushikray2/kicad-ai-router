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
"""The design-intent wizard's window: fab, stackup, net roles, limits,
checks, write.  All it knows is in intent_model.IntentModel; the page
code only shows that and passes the user's answers on."""
import copy, os, tempfile, threading
import wx

try:
    from . import intent as I, intent_model as W, kicad_writer, markings_dialog as md, markings_model as mm, ui_model
except ImportError:   # loaded as a loose file: the model is only importable as a package
    import importlib, sys
    _here = os.path.dirname(os.path.abspath(__file__))
    sys.path.append(os.path.dirname(_here))
    I, W, kicad_writer, md, mm, ui_model = (importlib.import_module('%s.%s' % (os.path.basename(_here), m)) for m in ('intent', 'intent_model', 'kicad_writer', 'markings_dialog', 'markings_model', 'ui_model'))

_label = md._label


def _columns(lc, *cols):
    for i, (t, w) in enumerate(cols): lc.InsertColumn(i, t, width=w)
    return lc


def _fill(lc, rows):
    lc.DeleteAllItems()
    for r in rows:
        i = lc.InsertItem(lc.GetItemCount(), str(r[0]))
        for k, v in enumerate(r[1:], 1): lc.SetItem(i, k, str(v))


def _mm(v): return '' if v is None else '%g' % round(v, 4)


class _Editor:
    """What the markings forms expect of the window they sit in."""

    def __init__(self, wiz):
        self.model = mm.MarkingsEditorModel(I.markings_view(wiz.model.data, expand=False), wiz.index)
        self.board_path, self.banned_layers = wiz.model.preview_board(wiz.tmp.name), wiz.banned
        self.conditions = dict(mm.evaluate_conditions(wiz.model.path, self.model.data), stackup=bool(wiz.model.copper()))

    def set_form_note(self, text): pass


class _PlainForm(wx.Panel):
    """A form drawn from the model's field list."""

    def __init__(self, parent, model, section, entry):
        super().__init__(parent); self.model, self.section, self.old = model, section, entry; self.ctrl = {}
        g = wx.FlexGridSizer(0, 3, 6, 8); g.AddGrowableCol(1); self.SetSizer(g); form = W.to_form(section, entry) if entry else W.blank(section)
        for key, label, kind, extra in W.SECTIONS[section][3]:
            if kind == 'flag':
                g.AddSpacer(1); c = wx.CheckBox(self, label=label); c.SetValue(form[key] is not False)
            else:
                g.Add(_label(self, label), 0, wx.ALIGN_CENTER_VERTICAL)
                if kind == 'choice': c = md._choice(self, extra, form[key])
                elif kind in ('net', 'ref'):
                    c = wx.ComboBox(self, value=form[key], choices=model.nets if kind == 'net' else model.refs, size=(260, -1))
                else: c = wx.TextCtrl(self, value=form[key], size=(260, -1))
            g.Add(c, 1, wx.EXPAND); self.ctrl[key] = (c, kind)
            opts = {'nets': model.nets, 'refs': model.refs, 'multi': extra}.get(kind)
            if opts:
                b = wx.Button(self, label='Choose\u2026'); b.Bind(wx.EVT_BUTTON, lambda e, c=c, o=opts, l=label: self._pick(c, list(o), l)); g.Add(b)
            else: g.AddSpacer(1)

    def _pick(self, ctrl, options, label):
        now = W._split(ctrl.GetValue())
        dlg = wx.MultiChoiceDialog(self, label, 'Choose', options)
        dlg.SetSelections([options.index(n) for n in now if n in options])
        try:
            # the order the user typed matters for nets in series
            if dlg.ShowModal() == wx.ID_OK:
                got = [options[i] for i in dlg.GetSelections()]; ctrl.SetValue(', '.join([n for n in now if n in got] + [n for n in got if n not in now]))
        finally: dlg.Destroy()

    def get_entry(self):
        return W.from_form(self.section, {k: c.GetStringSelection() if kind == 'choice' else c.GetValue() for k, (c, kind) in self.ctrl.items()}, self.old)


class EntryDialog(wx.Dialog):
    """One limit, new or existing."""

    def __init__(self, wiz, section, entry=None, index=None, start=None):
        super().__init__(wiz, title=W.SECTIONS[section][0], style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.wiz, self.section, self.index, self.entry = wiz, section, index, None
        box = wx.BoxSizer(wx.VERTICAL); host = wx.ScrolledWindow(self, style=wx.VSCROLL); host.SetScrollRate(0, 12); hs = wx.BoxSizer(wx.VERTICAL); host.SetSizer(hs)
        if section in W.V1:
            self.form = md.FORM_CLASSES[section](host, _Editor(wiz))
            blank = {'impedance': {'net': '', 'z0_ohm': 50.0}, 'differential': {'name': '', 'nets': []}, 'power': {'net': ''}, 'length_groups': {'name': '', 'target_mode': 'longest', 'tolerance_mm': 1.0},
                     'hv_domains': {'name': '', 'nets': [], 'peak_v': 0.0}, 'quiet': {'profile': 'crystal', 'isolation_mm': 1.0}}[section]
            self.form.set_entry(entry or dict(blank, **(start or {})))
            # what the older forms have no field for stays with the entry
            self.rest = {}
            if entry:
                try: known = self.form.get_entry()
                except ValueError: known = entry
                self.rest = {k: v for k, v in entry.items() if k not in known}
        else: self.form = _PlainForm(host, wiz.model, section, entry or start)
        hs.Add(self.form, 1, wx.EXPAND | wx.ALL, 8); box.Add(host, 1, wx.EXPAND)
        box.Add(_label(self, 'Checked by: %s' % W.SECTIONS[section][2]), 0, wx.LEFT | wx.RIGHT, 8)
        self.note = _label(self, ' '); self.note.SetForegroundColour(wx.Colour(200, 0, 0)); box.Add(self.note, 0, wx.EXPAND | wx.ALL, 8)
        b = wx.BoxSizer(wx.HORIZONTAL); ok, no = wx.Button(self, wx.ID_OK, 'OK'), wx.Button(self, wx.ID_CANCEL, 'Cancel'); b.Add(ok, 0, wx.RIGHT, 6); b.Add(no); box.Add(b, 0, wx.ALL, 8)
        self.SetSizer(box); need = self.form.GetBestSize(); ca = wx.GetClientDisplayRect()
        w, h, _a, _b = ui_model.capped_open_size(max(620, need.width + 60), need.height + 170, ca.width, ca.height); self.SetSize(wx.Size(w, h))
        ok.Bind(wx.EVT_BUTTON, lambda e: self.accept() and self.EndModal(wx.ID_OK))

    def accept(self):
        try:
            self.entry = dict(getattr(self, 'rest', {}), **self.form.get_entry()); self.wiz.model.set_entry(self.section, self.entry, self.index); return True
        except ValueError as e:
            self.note.SetLabel(str(e)); self.note.Wrap(self.GetClientSize().width - 24); self.Layout(); return False


class IntentWizard(wx.Dialog):
    def __init__(self, parent, board_path, model=None, index=None, banned=(), cfg=None, client=None):
        super().__init__(parent, title='Design intent \u2014 %s' % os.path.basename(board_path), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.model = model or W.IntentModel(board_path); self.index, self.banned, self.cfg, self.client = index, set(banned or ()), cfg or {}, client
        self.tmp = tempfile.TemporaryDirectory(); self.saved = False; self._props = []; self._starts = []
        box = wx.BoxSizer(wx.VERTICAL); self.book = wx.Notebook(self); box.Add(self.book, 1, wx.EXPAND | wx.ALL, 8)
        for i, (name, build) in enumerate(zip(W.PAGES, (self._fab, self._stack, self._roles, self._limits, self._checks, self._write))):
            p = wx.Panel(self.book); s = wx.BoxSizer(wx.VERTICAL); p.SetSizer(s); build(p, s); self.book.AddPage(p, '%d  %s' % (i + 1, name))
        row = wx.BoxSizer(wx.HORIZONTAL); self.status = _label(self, ''); row.Add(self.status, 1, wx.ALIGN_CENTER_VERTICAL)
        self.back_b, self.next_b, self.save_b, self.close_b = (wx.Button(self, label=t) for t in ('Back', 'Next', 'Save', 'Close'))
        for b in (self.back_b, self.next_b, self.save_b, self.close_b): row.Add(b, 0, wx.LEFT, 6)
        box.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8); self.SetSizer(box)
        ca = wx.GetClientDisplayRect(); w, h, mw, mh = ui_model.capped_open_size(940, 640, ca.width, ca.height); self.SetMinSize((mw, mh)); self.SetSize(wx.Size(w, h))
        self.back_b.Bind(wx.EVT_BUTTON, lambda e: self.go(self.book.GetSelection() - 1)); self.next_b.Bind(wx.EVT_BUTTON, lambda e: self.go(self.book.GetSelection() + 1))
        self.save_b.Bind(wx.EVT_BUTTON, lambda e: self.save()); self.close_b.Bind(wx.EVT_BUTTON, lambda e: self._close()); self.Bind(wx.EVT_CLOSE, lambda e: self._close())
        self.book.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self._turned); self.refresh()

    # ------------------------------------------------------------ frame
    def go(self, i):
        if 0 <= i < len(W.PAGES): self.book.ChangeSelection(i); self.refresh()

    def _turned(self, evt): evt.Skip(); self.refresh()

    def refresh(self):
        i = self.book.GetSelection(); self.back_b.Enable(i > 0); self.next_b.Enable(i < len(W.PAGES) - 1)
        (self._show_fab, self._show_stack, self._show_roles, self._show_limits, lambda: None, self._show_write)[max(i, 0)]()
        self.status.SetLabel('Not saved yet' if self.model.dirty else 'Saved' if self.saved else '')

    def error(self, text): wx.MessageBox(text, 'Design intent', wx.OK | wx.ICON_ERROR, self)

    def save(self):
        try: p = self.model.save()
        except (OSError, I.IntentError) as e: self.error('Nothing was saved: %s' % e); return False
        self.saved = True; self.refresh(); self.status.SetLabel('Saved \u2014 %s' % os.path.basename(p)); return True

    def _close(self):
        if self.model.dirty:
            dlg = wx.MessageDialog(self, 'You have changes that are not saved.', 'Design intent', wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION); dlg.SetYesNoCancelLabels('Save', 'Discard', 'Cancel')
            try: r = dlg.ShowModal()
            finally: dlg.Destroy()
            if r == wx.ID_CANCEL or r == wx.ID_YES and not self.save(): return
        self.EndModal(wx.ID_OK if self.saved else wx.ID_CANCEL)

    # ------------------------------------------------------------ 1 fab
    def _fab(self, p, s):
        s.Add(_label(p, 'Who makes this board? Their limits become the project\'s minimum values. Values you already set stricter stay.', wrap=860), 0, wx.ALL, 8)
        self._fabs = self.model.fab_choices(); self.fab_c = wx.Choice(p, choices=[n for _i, n in self._fabs]); s.Add(self.fab_c, 0, wx.LEFT, 8)
        self.fab_l = _columns(wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL), ('Rule', 260), ('Board now (mm)', 130), ('Fab (mm)', 110), ('Will be (mm)', 110)); s.Add(self.fab_l, 1, wx.EXPAND | wx.ALL, 8)
        self.fab_b = wx.Button(p, label='Change the selected value\u2026'); s.Add(self.fab_b, 0, wx.LEFT, 8); self.fab_n = _label(p, ''); s.Add(self.fab_n, 0, wx.EXPAND | wx.ALL, 8)
        self.fab_c.Bind(wx.EVT_CHOICE, lambda e: self.pick_fab(self._fabs[self.fab_c.GetSelection()][0])); self.fab_b.Bind(wx.EVT_BUTTON, lambda e: self._fab_value())

    def pick_fab(self, pid): self.model.set_fab(pid); self.refresh()

    def _fab_value(self):
        i = self.fab_l.GetFirstSelected(); fp = self.model.data.get('fab_profile')
        if i < 0 or not fp: return
        k, _now, lim, _w = self.model.fab_rows()[i]
        dlg = wx.TextEntryDialog(self, '%s in mm (empty: the fab\'s value)' % W.RULE_TEXT[k], 'Fab limit', _mm(lim))
        try:
            if dlg.ShowModal() != wx.ID_OK: return
            o = dict(fp.get('overrides') or {}); o[k] = dlg.GetValue().strip()
            self.model.set_fab(fp['id'], o)
        except ValueError as e: self.error(str(e))
        finally: dlg.Destroy()
        self.refresh()

    def _show_fab(self):
        pid = (self.model.data.get('fab_profile') or {}).get('id') or ''; self.fab_c.SetSelection([i for i, _n in self._fabs].index(pid) if pid in dict(self._fabs) else 0)
        _fill(self.fab_l, [(W.RULE_TEXT[k], _mm(a), _mm(b) or ('not stated' if pid else ''), _mm(c)) for k, a, b, c in self.model.fab_rows()])
        self.fab_n.SetLabel(self.model.fab_note()); self.fab_n.Wrap(860); self.fab_b.Enable(bool(pid)); self.fab_n.GetParent().Layout()

    # ------------------------------------------------------------ 2 stackup
    def _stack(self, p, s):
        self.st_t = _label(p, ''); s.Add(self.st_t, 0, wx.EXPAND | wx.ALL, 8); self.st_c = wx.Choice(p); s.Add(self.st_c, 0, wx.LEFT, 8)
        s.Add(_label(p, 'Track widths this stackup gives'), 0, wx.LEFT | wx.TOP, 8)
        self.st_l = _columns(wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL), ('Target', 100), ('Nets', 200), ('Layer', 70), ('Width (mm)', 90), ('Gap (mm)', 90), ('Note', 330)); s.Add(self.st_l, 1, wx.EXPAND | wx.ALL, 8)
        self.st_c.Bind(wx.EVT_CHOICE, lambda e: self.pick_stackup(self._stacks[self.st_c.GetSelection()][0]))

    def pick_stackup(self, sid): self.model.set_stackup(sid); self.refresh()

    def _show_stack(self):
        self.st_t.SetLabel(self.model.stackup_state()[1]); self.st_t.Wrap(860); self._stacks = self.model.stackup_choices(); self.st_c.Set([n for _i, n in self._stacks])
        sid = (self.model.data.get('stackup_ref') or {}).get('id') or ''; self.st_c.SetSelection([i for i, _n in self._stacks].index(sid) if sid in dict(self._stacks) else 0)
        rows = self.model.width_rows(); _fill(self.st_l, [(t, ', '.join(n), l, _mm(w), _mm(g), x) for t, n, l, w, g, x in rows] or [('', 'no impedance is set yet (step 4)', '', '', '', '')]); self.st_t.GetParent().Layout()

    # ------------------------------------------------------------ 3 roles
    def _roles(self, p, s):
        s.Add(_label(p, 'What are the special nets? These are only suggestions: tick the ones that are right. Nothing counts until you confirm it.', wrap=860), 0, wx.ALL, 8)
        self.ro_p = _columns(wx.ListCtrl(p, style=wx.LC_REPORT), ('Role', 150), ('Nets', 300), ('Why', 270), ('From', 150)); self.ro_p.EnableCheckBoxes(True); s.Add(self.ro_p, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        r = wx.BoxSizer(wx.HORIZONTAL); self.ro_all, self.ro_ok, self.ro_add, self.ro_ai = (wx.Button(p, label=t) for t in ('Tick all', 'Confirm ticked', 'Add your own\u2026', 'Ask the AI model\u2026'))
        for b in (self.ro_all, self.ro_ok, self.ro_add, self.ro_ai): r.Add(b, 0, wx.RIGHT, 6)
        s.Add(r, 0, wx.ALL, 8); s.Add(_label(p, 'Confirmed'), 0, wx.LEFT, 8)
        self.ro_c = _columns(wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL), ('Role', 150), ('Nets', 500), ('From', 200)); s.Add(self.ro_c, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        self.ro_del = wx.Button(p, label='Remove'); s.Add(self.ro_del, 0, wx.ALL, 8); self.ro_ai.Enable(self.client is not None)
        self.ro_all.Bind(wx.EVT_BUTTON, lambda e: [self.ro_p.CheckItem(i) for i in range(self.ro_p.GetItemCount())]); self.ro_ok.Bind(wx.EVT_BUTTON, lambda e: self.confirm_ticked())
        self.ro_add.Bind(wx.EVT_BUTTON, lambda e: self._own_role()); self.ro_ai.Bind(wx.EVT_BUTTON, lambda e: self._ask()); self.ro_del.Bind(wx.EVT_BUTTON, lambda e: self._drop_role())

    def _show_roles(self):
        have = {(r['role'], tuple(sorted(r['nets']))) for r in self.model.role_rows()}
        self._llm = [x for x in getattr(self, '_llm', []) if (x['role'], tuple(sorted(x['nets']))) not in have]; self._props = self.model.proposals() + self._llm
        _fill(self.ro_p, [(W.ROLE_TEXT[x['role']], ', '.join(x['nets']), x['why'], W.SOURCE_TEXT[x['source']]) for x in self._props])
        _fill(self.ro_c, [(W.ROLE_TEXT[r['role']], ', '.join(r['nets']), W.SOURCE_TEXT[r.get('source') or 'user']) for r in self.model.role_rows()])

    def confirm_ticked(self):
        for x in [x for i, x in enumerate(self._props) if self.ro_p.IsItemChecked(i)]: self.model.confirm(x)
        self.refresh()

    def _own_role(self):
        roles = [r for r in I.ROLES]; d = wx.SingleChoiceDialog(self, 'Role', 'Add a role', [W.ROLE_TEXT[r] for r in roles])
        try:
            if d.ShowModal() != wx.ID_OK: return
            role = roles[d.GetSelection()]
        finally: d.Destroy()
        d = wx.MultiChoiceDialog(self, 'Nets', W.ROLE_TEXT[role], self.model.nets)
        try:
            if d.ShowModal() == wx.ID_OK and d.GetSelections(): self.model.confirm({'role': role, 'nets': [self.model.nets[i] for i in d.GetSelections()], 'source': 'user'})
        finally: d.Destroy()
        self.refresh()

    def _ask(self):
        if wx.MessageBox('The names of this board\'s nets and parts will be sent to %s. It can only suggest roles; you confirm each one. Go on?' % (self.cfg.get('endpoint') or 'the AI model'), 'Ask the AI model', wx.YES_NO | wx.ICON_QUESTION, self) != wx.YES: return
        busy = wx.BusyCursor()
        try: self._llm = self.model.ask_model(self.client)
        except Exception as e: self.error('The AI model could not be asked: %s' % e); return
        finally: del busy
        self.refresh()

    def _drop_role(self):
        i = self.ro_c.GetFirstSelected()
        if i >= 0: self.model.drop_role(i); self.refresh()

    # ------------------------------------------------------------ 4 limits
    def _limits(self, p, s):
        s.Add(_label(p, 'Every limit on this board. Double-click one to change it.'), 0, wx.ALL, 8)
        self.li_l = _columns(wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL), ('Limit', 170), ('Name', 120), ('On', 200), ('Value', 190), ('Checked by', 150), ('Problem', 200)); s.Add(self.li_l, 2, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        r = wx.BoxSizer(wx.HORIZONTAL); self.li_add, self.li_edit, self.li_del = (wx.Button(p, label=t) for t in ('Add\u2026', 'Change\u2026', 'Remove'))
        for b in (self.li_add, self.li_edit, self.li_del): r.Add(b, 0, wx.RIGHT, 6)
        r.Add(_label(p, 'Vias in pads:'), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 8); self._vip = ['', *I.VIA_TYPES]
        self.li_v = wx.Choice(p, choices=['no protection asked'] + ['IPC-4761 type %s (%s)' % (k, ' and '.join(v)) for k, v in I.VIA_TYPES.items()]); r.Add(self.li_v); s.Add(r, 0, wx.ALL, 8)
        s.Add(_label(p, 'Still to fill in, from the roles you confirmed (double-click)'), 0, wx.LEFT, 8)
        self.li_s = _columns(wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL), ('Limit', 190), ('On', 400), ('What it needs', 260)); s.Add(self.li_s, 1, wx.EXPAND | wx.ALL, 8)
        self.li_add.Bind(wx.EVT_BUTTON, lambda e: self._add_menu()); self.li_edit.Bind(wx.EVT_BUTTON, lambda e: self._edit()); self.li_del.Bind(wx.EVT_BUTTON, lambda e: self._drop()); self.li_l.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self._edit())
        self.li_s.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda e: self.edit(self._starts[e.GetIndex()][0], start=self._starts[e.GetIndex()][1])); self.li_v.Bind(wx.EVT_CHOICE, lambda e: (self.model.set_via_protection(self._vip[self.li_v.GetSelection()]), self.refresh()))

    def _show_limits(self):
        self._sheet = self.model.sheet(); _fill(self.li_l, [(r['kind'], r['name'], r['on'], r['limit'], r['by'], r['problem']) for r in self._sheet])
        self._starts = self.model.starters(); _fill(self.li_s, [(W.SECTIONS[s][0], ', '.join(e.get('nets') or [e.get('net') or e.get('ref')]), why) for s, e, why in self._starts])
        self.li_v.SetSelection(self._vip.index((self.model.data.get('via_protection') or {}).get('in_pad') or ''))

    def edit(self, section, index=None, start=None):
        dlg = EntryDialog(self, section, self.model.entries(section)[index] if index is not None else None, index, start)
        try: dlg.ShowModal()
        finally: dlg.Destroy()
        self.refresh()

    def _edit(self):
        i = self.li_l.GetFirstSelected()
        if i >= 0: self.edit(self._sheet[i]['section'], self._sheet[i]['index'])

    def _drop(self):
        i = self.li_l.GetFirstSelected()
        if i >= 0: self.model.drop_entry(self._sheet[i]['section'], self._sheet[i]['index']); self.refresh()

    def _add_menu(self):
        m = wx.Menu(); ids = {m.Append(wx.ID_ANY, v[0]).GetId(): k for k, v in W.SECTIONS.items()}; got = []
        m.Bind(wx.EVT_MENU, lambda e: got.append(ids.get(e.GetId()))); self.PopupMenu(m); m.Destroy()
        if got and got[0]: self.edit(got[0])

    # ------------------------------------------------------------ 5 checks
    def _checks(self, p, s):
        self.ch_b = wx.Button(p, label='Run the checks'); s.Add(self.ch_b, 0, wx.ALL, 8)
        self.ch_l = _columns(wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL), ('Check', 210), ('Result', 90), ('Detail', 560)); s.Add(self.ch_l, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        self.ch_n = _label(p, ''); s.Add(self.ch_n, 0, wx.EXPAND | wx.ALL, 8); self.ch_b.Bind(wx.EVT_BUTTON, lambda e: self.start_checks())
        self.ch_l.Bind(wx.EVT_LIST_ITEM_SELECTED, lambda e: (self.ch_n.SetLabel(self.ch_l.GetItemText(e.GetIndex(), 2)), self.ch_n.Wrap(860), p.Layout()))

    def _check_job(self):
        """The checks on a copy of the limits as they are now, for another thread."""
        m = copy.copy(self.model); m.data = copy.deepcopy(self.model.data); eng = self.cfg.get('tracemaker_path'); refs = self.cfg.get('footprint_refs')
        def job():
            rows = m.checks(self.cfg.get('kicad_cli'), eng if eng and os.path.isfile(eng) else None, refs)
            self.model.engine = m.engine; return rows
        return job

    def run_checks(self):
        """Run the checks and wait for them."""
        try: return self._show_checks(self._check_job()())
        except Exception as e: self.error('The checks stopped: %s' % e); return []

    def start_checks(self):
        """Run them beside the window: KiCad and the engine can take minutes."""
        job = self._check_job(); self.ch_b.Disable(); self.ch_n.SetLabel('Running. This can take a few minutes on a large board.')
        def work():
            try: rows, err = job(), None
            except Exception as e: rows, err = [], e
            wx.CallAfter(self._checked, rows, err)
        threading.Thread(target=work, daemon=True).start()

    def _checked(self, rows, err):
        if not self: return      # the window was closed meanwhile
        self.ch_b.Enable(); self.ch_n.SetLabel('')
        if err: self.error('The checks stopped: %s' % err)
        else: self._show_checks(rows)

    def _show_checks(self, rows):
        _fill(self.ch_l, [(r['check'], r['status'], r['detail']) for r in rows])
        for i, r in enumerate(rows):
            if r['status'] in ('FAIL', 'WARN'): self.ch_l.SetItemTextColour(i, wx.Colour(200, 0, 0) if r['status'] == 'FAIL' else wx.Colour(170, 100, 0))
        return rows

    # ------------------------------------------------------------ 6 write
    def _write(self, p, s):
        self.wr_t = _label(p, ''); s.Add(self.wr_t, 0, wx.EXPAND | wx.ALL, 8); self.wr_b = wx.Button(p, label='Save and write the KiCad copy'); s.Add(self.wr_b, 0, wx.LEFT, 8)
        self.wr_l = _columns(wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL), ('', 100), ('What', 300), ('How', 460)); s.Add(self.wr_l, 1, wx.EXPAND | wx.ALL, 8); self.wr_b.Bind(wx.EVT_BUTTON, lambda e: self.write())

    def _ask_keep(self, files):
        dlg = wx.MessageDialog(self, 'The copy in %s was changed after it was written (%s). Writing it again replaces those files.\n\nYour changed files can be put into a folder beside it first.'
                               % (os.path.basename(self.model.copy_dir()), ', '.join(files)), 'Design intent', wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING)
        dlg.SetYesNoLabels('Keep them and write again', 'Do not write')
        try: return dlg.ShowModal() == wx.ID_YES
        finally: dlg.Destroy()

    def _show_write(self):
        self.wr_t.SetLabel('Your limits are saved in %s. This also writes them into a copy of the board, its project and its rules, so KiCad checks them itself. The copy goes to the folder %s; your own board is not changed.\nSave the board in KiCad first: the copy is made from the file.' % (os.path.basename(I.path_for(self.model.path)), os.path.basename(self.model.copy_dir())))
        self.wr_t.Wrap(860); self.wr_t.GetParent().Layout()

    def write(self, keep=False):
        busy = wx.BusyCursor()
        try: r = self.model.write(keep=keep)
        except kicad_writer.CopyChanged as e:
            del busy
            return self.write(True) if self._ask_keep(e.files) else None
        except (OSError, ValueError) as e: self.error('The copy was not written: %s' % e); return None
        finally: busy = None
        self.saved = True
        _fill(self.wr_l, [('kept', 'Your changed copy', r['kept'])] * bool(r['kept']) + [('written', d['what'], d['how']) for d in r['done']] + [('left out', d['what'], d['why']) for d in r['skipped']] + [('note', n, '') for n in r['notes']])
        self.status.SetLabel('Written \u2014 %s' % r['board']); return r
