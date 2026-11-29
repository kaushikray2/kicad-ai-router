/*
Copyright (C) 2026 SiliconBrane Inc.

This file is part of KiCad AI Router.

KiCad AI Router is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

KiCad AI Router is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with KiCad AI Router. If not, see <https://www.gnu.org/licenses/>.

SPDX-License-Identifier: GPL-3.0-or-later
*/
/* AI Router backend web UI (Phase 2, backend-ui). Alpine.js app;
   every dynamic string reaches the DOM through x-text (never an
   HTML binding), and provenance text goes through prov() -- the same
   join-then-escape discipline the legacy page used (#197). */
'use strict';

function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
function prov(s){ return esc(String(s == null ? '' : s).replace(/\s*\r?\n\s*/g, ' | ')); }  // (#197): provenance is multi-line text from an engine archive's PROVENANCE.txt -- join lines like the dialog does, then escape like everything else
function fmtBytes(n){ if (n === undefined || n === null) return '—'; const u = ['B','KB','MB','GB','TB']; let i = 0; let v = Number(n); while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; } return v.toFixed(v >= 100 || i === 0 ? 0 : 1) + ' ' + u[i]; }
function fmtUptime(s){ if (s === undefined || s === null) return '—'; s = Number(s); const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60); return (d ? d + 'd ' : '') + h + 'h ' + m + 'm'; }
function fmtTime(s){ return s ? String(s).replace('T', ' ').slice(0, 19) : '—'; }
function shaPrefix(sha){ return sha ? String(sha).slice(0, 16) + '…' : '—'; }

const ADV_KEYS = [
  {key: 'engine_portfolio', label: 'Engine portfolio', type: 'text', help: 'Engine variants raced per pass, comma list (shipped default: tm_relax).'},
  {key: 'layer_law_policy', label: 'Layer-law policy', type: 'text', help: 'How layer bans and costs escalate across passes.'},
  {key: 'reroute_window_cap', label: 'Reroute window cap', type: 'int', help: 'Maximum nets in one reroute window.'},
  {key: 'reroute_accept', label: 'Reroute accept', type: 'text', help: 'Acceptance policy for reroute results.'},
  {key: 'reroute_margin', label: 'Reroute margin', type: 'int', help: 'Extra margin grown around a reroute window.'},
  {key: 'pass_advice', label: 'Pass advice', type: 'text', help: 'Advice payload forwarded to the router per pass (text or JSON).'},
  {key: 'advice_regions', label: 'Advice regions', type: 'text', help: 'Advice regions payload (text or JSON).'},
  {key: 'first_nets_policy', label: 'First-nets policy', type: 'text', help: 'Ordering policy for the first nets of a pass.'},
  {key: 'finish_signal_cap', label: 'Finish signal cap', type: 'int', help: 'Maximum signal nets per finish attempt.'},
  {key: 'finish_pour_cap', label: 'Finish pour cap', type: 'int', help: 'Maximum pour nets per finish attempt.'},
  {key: 'long_finish_cap', label: 'Long finish cap', type: 'int', help: 'Maximum nets in a long finish attempt.'},
  {key: 'ilp_repair_cap', label: 'ILP repair cap', type: 'int', help: 'Maximum nets per ILP repair round.'},
  {key: 'attempt_select', label: 'Attempt select', type: 'text', help: 'Attempt selection strategy for finish legs.'},
  {key: 'time_limit_s', label: 'Time limit (s)', type: 'int', help: 'Best-so-far deadline for a run, in seconds; 0 = no limit.'}
];
const ROLE_RANK = {viewer: 1, operator: 2, admin: 3};

document.addEventListener('alpine:init', () => {
  Alpine.data('airApp', () => ({
    view: 'boot', section: 'dashboard', busy: false, theme: 'light',
    me: null, csrf: '', health: {}, sysinfo: {}, config: {},
    toasts: [], _toastSeq: 0, _poll: null,
    loginForm: {username: '', password: '', token: ''}, loginError: '', tokenError: '',
    setupForm: {token: '', username: '', password: ''}, setupError: '',
    pwForm: {current: '', next: ''}, pwError: '',
    form: {endpoint: '', model: '', apiKey: '', clearKey: false, keySet: false,
           mode: 'auto', maxPasses: 4, work: 40000000, ban: '', cost: '',
           strip: false, det: false, roo: false},
    advKeys: ADV_KEYS, advForm: {}, advLoaded: {}, saveMsg: '', saveOk: true,
    tm: {installed: [], pinned_sha256: '', url: ''}, tmMsg: '', tmOk: true,
    selftest: [], stMsg: '', stOk: true,
    jobs: [], jobFilter: {q: '', status: '', kind: ''}, jobPage: 1, jobPageSize: 15,
    confirmState: {title: '', body: '', confirmLabel: 'Confirm', danger: false, fn: null},

    async init() {
      try { const t = window.localStorage.getItem('air-theme'); if (t === 'dark' || t === 'light') this.theme = t; } catch (e) {}
      document.documentElement.setAttribute('data-bs-theme', this.theme);
      this._poll = window.setInterval(() => this.tick(), 4000);
      let needs = false;
      try { const r = await fetch('/auth/setup-status', {credentials: 'same-origin'}); if (r.ok) needs = !!(await r.json()).needs_setup; } catch (e) {}
      if (needs) { this.view = 'setup'; return; }
      await this.refreshMe();
      if (this.me) this.enterApp(); else this.view = 'login';
    },
    tick() { if (this.view === 'app' && !document.hidden) { this.jobsLoad(true); this.healthLoad(true); } },
    go(section) { this.section = section; },
    can(role) { return !!this.me && (ROLE_RANK[this.me.role] || 0) >= (ROLE_RANK[role] || 99); },
    toggleTheme() {
      this.theme = this.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-bs-theme', this.theme);
      try { window.localStorage.setItem('air-theme', this.theme); } catch (e) {}
    },
    toast(text, kind) {
      const id = ++this._toastSeq;
      this.toasts.push({id: id, text: text, kind: kind || 'ok'});
      window.setTimeout(() => this.dropToast(id), 5000);
    },
    dropToast(id) { this.toasts = this.toasts.filter(t => t.id !== id); },
    askConfirm(title, body, confirmLabel, danger, fn) {
      this.confirmState = {title: title, body: body, confirmLabel: confirmLabel, danger: !!danger, fn: fn};
      window.bootstrap.Modal.getOrCreateInstance(document.getElementById('confirmModal')).show();
    },
    confirmYes() {
      const fn = this.confirmState.fn;
      window.bootstrap.Modal.getOrCreateInstance(document.getElementById('confirmModal')).hide();
      if (fn) fn();
    },
    async api(path, opts) {
      opts = opts || {};
      const headers = Object.assign({}, opts.headers || {});
      if (opts.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
      if (opts.method && opts.method !== 'GET' && this.csrf) headers['X-AIR-CSRF'] = this.csrf;
      let r;
      try { r = await fetch(path, Object.assign({}, opts, {headers: headers, credentials: 'same-origin'})); }
      catch (e) { if (!opts.quiet) this.toast('Network error: ' + e.message, 'err'); throw e; }
      if (r.status === 401 && this.view === 'app') { this.view = 'login'; this.loginError = 'Session expired — sign in again.'; }
      if (r.status === 403 && !opts.quiet) { const j = await r.clone().json().catch(() => ({})); this.toast(j.error || 'Forbidden: your role cannot do that.', 'err'); }
      return r;
    },
    async refreshMe() {
      try { const r = await fetch('/auth/me', {credentials: 'same-origin'});
        if (r.ok) { this.me = await r.json(); this.csrf = this.me.csrf || ''; }
        else { this.me = null; this.csrf = ''; }
      } catch (e) { this.me = null; this.csrf = ''; }
    },
    enterApp() {
      this.view = 'app';
      this.healthLoad(); this.sysLoad(); this.loadConfig(); this.tmLoad(); this.stLoad(); this.jobsLoad();
    },
    async doLogin() {
      this.loginError = ''; this.busy = true;
      try {
        const r = await fetch('/auth/login', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({username: this.loginForm.username, password: this.loginForm.password})});
        const j = await r.json().catch(() => ({}));
        if (r.status === 429) { this.loginError = 'Too many failed attempts — try again in about ' + Math.max(1, Math.ceil((j.retry_after || 900) / 60)) + ' min.'; return; }
        if (!r.ok) { this.loginError = j.error || 'Sign-in failed.'; return; }
        this.csrf = j.csrf || '';
        this.loginForm.password = '';
        await this.refreshMe();
        this.enterApp();
      } finally { this.busy = false; }
    },
    async doTokenLogin() {
      this.tokenError = ''; this.busy = true;
      try {
        const r = await fetch('/login', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({token: this.loginForm.token})});
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { this.tokenError = j.error || 'Bad token.'; return; }
        this.loginForm.token = '';
        await this.refreshMe();
        if (this.me) this.enterApp(); else this.tokenError = 'Token accepted but no session could be established.';
      } finally { this.busy = false; }
    },
    async doSetup() {
      this.setupError = ''; this.busy = true;
      try {
        const r = await fetch('/auth/setup', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({token: this.setupForm.token, username: this.setupForm.username, password: this.setupForm.password})});
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { this.setupError = j.error || 'Setup failed.'; return; }
        this.csrf = j.csrf || '';
        this.setupForm = {token: '', username: '', password: ''};
        await this.refreshMe();
        this.enterApp();
        this.toast('Administrator account created');
      } finally { this.busy = false; }
    },
    async doLogout() {
      try { await this.api('/auth/logout', {method: 'POST', body: '{}', quiet: true}); } catch (e) {}
      this.me = null; this.csrf = ''; this.view = 'login'; this.loginError = '';
    },
    openPassword() {
      this.pwForm = {current: '', next: ''}; this.pwError = '';
      window.bootstrap.Modal.getOrCreateInstance(document.getElementById('pwModal')).show();
    },
    async doPassword() {
      this.pwError = ''; this.busy = true;
      try {
        const r = await this.api('/auth/password', {method: 'POST', body: JSON.stringify({current: this.pwForm.current, new: this.pwForm.next}), quiet: true});
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { this.pwError = j.error || 'Password change failed.'; return; }
        window.bootstrap.Modal.getOrCreateInstance(document.getElementById('pwModal')).hide();
        if (this.me) this.me.must_change_pw = false;
        this.toast('Password changed');
      } finally { this.busy = false; }
    },
    async healthLoad(quiet) {
      try { const r = await this.api('/health', {quiet: quiet}); if (r.ok) this.health = await r.json(); } catch (e) {}
    },
    async sysLoad() {
      try { const r = await this.api('/api/system', {quiet: true}); if (r.ok) this.sysinfo = await r.json(); } catch (e) {}
    },
    diskPct() { return this.sysinfo.disk_total ? Math.round(100 * this.sysinfo.disk_used / this.sysinfo.disk_total) : 0; },
    pinBadge() {
      const pin = this.tm.pinned_sha256, sel = this.health.tracemaker_selected_sha256;
      if (!pin) return {text: 'no pin', cls: 'text-bg-secondary'};
      if (sel && sel === pin) return {text: 'pinned', cls: 'text-bg-success'};
      return {text: 'unpinned', cls: 'text-bg-warning'};
    },

    async loadConfig() {
      const r = await this.api('/api/config', {quiet: true});
      if (!r.ok) return;
      const c = await r.json();
      this.config = c;
      const rt = c.routing || {}, llm = c.llm || {};
      this.form.endpoint = llm.endpoint || '';
      this.form.model = llm.model || '';
      this.form.keySet = !!llm.api_key_set;
      this.form.apiKey = ''; this.form.clearKey = false;
      this.form.mode = rt.mode || 'auto';
      this.form.maxPasses = (rt.max_passes === undefined ? 4 : rt.max_passes);
      this.form.work = (rt.work === undefined ? 40000000 : rt.work);
      this.form.ban = rt.no_tracks_on || '';
      this.form.cost = c.routing.layer_cost || '';
      this.form.strip = !!rt.strip_existing;
      this.form.det = !!c.routing.deterministic;
      this.form.roo = !!c.routing.route_open_only;
      this.advLoaded = {}; this.advForm = {};
      for (const k of this.advKeys) {
        const v = rt[k.key];
        this.advLoaded[k.key] = v;
        this.advForm[k.key] = v === undefined ? '' : (typeof v === 'object' ? JSON.stringify(v) : String(v));
      }
      this.applyDetState(); this.applyRooState();
    },
    applyDetState() { if (this.form.mode === 'llm') { this.form.det = false; } },  // (#185): llm + deterministic is the poisoned pair -- clear it like the dialog does; the control is also :disabled in that state
    applyRooState() { if (this.form.roo) { this.form.strip = false; } },  // finish-this-board never strips; the strip control is also :disabled while roo is on
    advPlaceholder(k) { return this.advLoaded[k.key] === undefined ? 'default (not set)' : ''; },
    advState(key) {
      const v = this.advLoaded[key];
      if (v === undefined) return 'default';
      const s = typeof v === 'object' ? JSON.stringify(v) : String(v);
      return 'saved: ' + (s.length > 40 ? s.slice(0, 40) + '…' : s);
    },
    async saveSettings() {
      this.saveMsg = ''; this.busy = true;
      try {
        const routing = {
          mode: this.form.mode,
          max_passes: this.form.maxPasses,
          work: this.form.work,
          no_tracks_on: this.form.ban,
          layer_cost: this.form.cost,
          strip_existing: this.form.strip,
          deterministic: this.form.det,
          route_open_only: this.form.roo
        };
        const skipped = [];
        for (const k of this.advKeys) {
          const raw = String(this.advForm[k.key] === undefined ? '' : this.advForm[k.key]).trim();
          const loaded = this.advLoaded[k.key];
          const loadedStr = loaded === undefined ? '' : (typeof loaded === 'object' ? JSON.stringify(loaded) : String(loaded));
          if (raw === loadedStr) continue;  // unchanged -- never write a value the operator did not set
          if (raw === '') { skipped.push(k.key); continue; }  // the API has no key-delete; clearing a saved advanced key stays a config.json edit
          let val;
          if (typeof loaded === 'number' || (loaded === undefined && k.type === 'int')) {
            val = Number(raw);
            if (!Number.isFinite(val)) { this.saveOk = false; this.saveMsg = k.key + ': not a number'; return; }
          } else if (typeof loaded === 'boolean') { val = raw === 'true'; }
          else if (typeof loaded === 'object' && loaded !== null) {
            try { val = JSON.parse(raw); } catch (e) { this.saveOk = false; this.saveMsg = k.key + ': invalid JSON'; return; }
          } else val = raw;
          routing[k.key] = val;
        }
        const body = {llm: {endpoint: this.form.endpoint, model: this.form.model, api_key: this.form.apiKey, clear_api_key: this.form.clearKey}, routing: routing};
        const r = await this.api('/api/config', {method: 'POST', body: JSON.stringify(body), quiet: true});
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { this.saveOk = false; this.saveMsg = (j.field ? j.field + ': ' : '') + (j.error || ('Save failed (' + r.status + ')')); return; }
        await this.loadConfig();
        this.saveOk = true;
        this.saveMsg = 'Saved.' + (skipped.length ? ' (clearing a saved advanced key is not sent — edit config.json: ' + skipped.join(', ') + ')' : '');
        this.toast('Settings saved');
      } finally { this.busy = false; }
    },

    async tmLoad() {
      const r = await this.api('/api/tracemaker', {quiet: true});
      if (r.ok) this.tm = await r.json();
    },
    tmSelectAsk(version) {
      this.askConfirm('Set active TraceMaker', 'Make TraceMaker ' + version + ' the active engine version?', 'Set active', false, () => this.tmSelect(version));
    },
    async tmSelect(version) {
      const r = await this.api('/api/tracemaker/select', {method: 'POST', body: JSON.stringify({version: version}), quiet: true});
      const j = await r.json().catch(() => ({}));
      this.tmOk = r.ok; this.tmMsg = r.ok ? 'Active version: ' + version : (j.error || 'Select failed');
      this.tmLoad(); this.healthLoad(true);
    },
    async tmUpdate() {
      this.tmMsg = 'Downloading and smoke-testing… (can take a minute)'; this.tmOk = true; this.busy = true;
      try {
        const r = await this.api('/api/tracemaker/update', {method: 'POST', body: JSON.stringify({url: this.tm.url}), quiet: true});
        const j = await r.json().catch(() => ({}));
        this.tmOk = r.ok;
        this.tmMsg = r.ok ? 'Installed TraceMaker ' + j.version + ' · sha256 ' + shaPrefix(j.sha256) : 'Update failed: ' + (j.error || r.status);
        this.tmLoad();
      } finally { this.busy = false; }
    },

    async stLoad() {
      const r = await this.api('/api/selftest', {quiet: true});
      if (r.ok) this.selftest = await r.json();
    },
    stCell(x) { return x ? (x.unconnected_total + ' unc / ' + x.split_nets + ' split') : '—'; },
    stSummary() {
      const s = {pass: 0, drift: 0, other: 0};
      for (const r of this.selftest) { if (r.verdict === 'PASS') s.pass++; else if (r.verdict === 'DRIFT') s.drift++; else s.other++; }
      return s;
    },
    async stRun() {
      const r = await this.api('/api/selftest/run', {method: 'POST', body: '{}', quiet: true});
      this.stOk = r.ok; this.stMsg = r.ok ? 'Self-test queued — results appear as jobs finish.' : 'Failed to queue';
      this.jobsLoad(true);
    },
    stRecordAsk() {
      const lines = ['Record the current results as the new baselines?'];
      for (const r of this.selftest) if (r.last) lines.push(r.board + ': ' + this.stCell(r.baseline) + ' → ' + this.stCell(r.last));
      this.askConfirm('Record baselines', lines.join('\n'), 'Record baselines', true, () => this.stRecord());
    },
    async stRecord() {
      const r = await this.api('/api/selftest/record', {method: 'POST', body: '{}', quiet: true});
      this.stOk = r.ok; this.stMsg = r.ok ? 'Baselines recorded from the latest results.' : 'Record failed';
      this.stLoad();
    },

    async jobsLoad(quiet) {
      try { const r = await this.api('/api/runs', {quiet: quiet}); if (r.ok) this.jobs = await r.json(); } catch (e) {}
    },
    filteredJobs() {
      const q = this.jobFilter.q.trim().toLowerCase();
      return this.jobs.filter(r =>
        (!q || String(r.board_name || '').toLowerCase().includes(q)) &&
        (!this.jobFilter.status || r.status === this.jobFilter.status) &&
        (!this.jobFilter.kind || r.kind === this.jobFilter.kind));
    },
    jobPages() { return Math.max(1, Math.ceil(this.filteredJobs().length / this.jobPageSize)); },
    pagedJobs() {
      const all = this.filteredJobs();
      const p = Math.min(this.jobPage, Math.max(1, Math.ceil(all.length / this.jobPageSize)));
      return all.slice((p - 1) * this.jobPageSize, p * this.jobPageSize);
    },
    statusBadge(s) { return {'done': 'text-bg-success', 'running': 'text-bg-primary', 'queued': 'text-bg-secondary', 'failed': 'text-bg-danger', 'cancelled': 'text-bg-warning'}[s] || 'text-bg-secondary'; },
    gateText(r) { const g = r.gate; return g ? ((g.unconnected_total === undefined ? '—' : g.unconnected_total) + ' unc') : '—'; },
    gateNum(r, k) { const g = r.gate; return g && g[k] !== undefined && g[k] !== null ? g[k] : '—'; },
    gateSplits(r) { const g = r.gate; if (!g || g.split_nets === undefined || g.split_nets === null) return '—'; return Array.isArray(g.split_nets) ? g.split_nets.length : g.split_nets; },
    gateBanned(r) { const g = r.gate; if (!g) return '—'; const v = (g.banned_layer_tracks_delta === undefined || g.banned_layer_tracks_delta === null) ? g.banned_layer_tracks : g.banned_layer_tracks_delta; return v === undefined || v === null ? '—' : v; },
    jobCancelAsk(r) {
      this.askConfirm('Cancel job', 'Cancel the ' + r.status + ' job for ' + r.board_name + '?', 'Cancel job', true, () => this.jobCancel(r.id));
    },
    async jobCancel(id) {
      const r = await this.api('/api/runs/' + id + '/cancel', {method: 'POST', body: '{}', quiet: true});
      if (r.ok) this.toast('Job cancelled');
      else if (r.status === 409) this.toast('Job is no longer cancellable (already finished)', 'err');
      else this.toast('Cancel failed (' + r.status + ')', 'err');
      this.jobsLoad(true);
    },
    fmtBytes: fmtBytes, fmtUptime: fmtUptime, fmtTime: fmtTime, shaPrefix: shaPrefix, prov: prov, esc: esc
  }));
});
