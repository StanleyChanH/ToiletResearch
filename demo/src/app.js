/* Toilet Research demo — interface logic.
   The model and the solver live in engine.js, a line-by-line mirror of the Python package.
   This file wires up the controls, slices the solver so the page stays responsive, and draws. */
(function () {
  'use strict';

  const E = window.LooEngine;
  const I18N = window.LOO_I18N;
  const DATA = JSON.parse(document.getElementById('loo-data').textContent);
  const PRESETS = DATA.presets;
  const BUDGET = DATA.budget;
  const INF = Infinity;
  const MAX_PERIODS = 8;
  const SPEEDS = [2, 5, 10, 30, 60, 120, 240];
  const LETTER = { men: ['男', 'M'], women: ['女', 'W'], shared: ['共', 'S'], tidal: ['潮', 'T'] };
  const PLATE = { men: 'plate-men', women: 'plate-women', shared: 'plate-flex' };

  const $ = (sel, root) => (root || document).querySelector(sel);
  const clone = (x) => JSON.parse(JSON.stringify(x));
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const get = (obj, path) => path.split('.').reduce((o, k) => o[k], obj);
  const set = (obj, path, v) => {
    const ks = path.split('.'), k = ks.pop();
    ks.reduce((o, key) => o[key], obj)[k] = v;
  };
  const stalls = (L) => L.male_stalls + L.female_stalls + L.shared_stalls + L.tidal_stalls;
  const sameLayout = (a, b) => !!a && !!b && ['urinals', 'male_stalls', 'female_stalls', 'shared_stalls', 'tidal_stalls']
    .every((k) => a[k] === b[k]);

  /* ---------- state ---------- */
  const state = {
    lang: initialLang(),
    presetId: PRESETS[0].id,
    S: clone(PRESETS[0]),   // the scenario being edited
    sol: null,              // the last solution
    error: null,            // the last failure
    token: 0,               // bumped to cancel stale solves
    busy: false,
    status: { key: 'st_idle', vars: null, frac: 0 },
    cmp: null, cmpToken: 0, // the four-policy comparison
    replay: null,           // what the replay section shows
    fresh: false,           // first paint after a solve (plays the entrance motion)
    peakT: 0,               // busiest moment of the current replay, seconds
  };

  /* ---------- language ---------- */
  function initialLang() {
    let saved = null;
    try { saved = localStorage.getItem('loo-lang'); } catch (err) { /* storage blocked: the choice lasts for this page */ }
    if (saved === 'zh' || saved === 'en') return saved;
    return (navigator.language || '').toLowerCase().indexOf('zh') === 0 ? 'zh' : 'en';
  }
  function t(key, vars) {
    const dict = I18N[state.lang];
    const s = dict[key] === undefined ? I18N.zh[key] : dict[key];
    if (s === undefined) return key;
    return vars ? s.replace(/\{(\w+)\}/g, (m, k) => (vars[k] === undefined ? m : vars[k])) : s;
  }
  function list(key) {
    const v = I18N[state.lang][key];
    return Array.isArray(v) ? v : [];
  }
  const isZh = () => state.lang === 'zh';
  const periodName = (p) => (isZh() ? p.name || p.name_en : p.name_en || p.name);
  const presetById = (id) => PRESETS.find((p) => p.id === id) || PRESETS[0];

  /* ---------- numbers ---------- */
  function fmtSec(s) {
    if (s === null || s === undefined || !isFinite(s)) return '—';
    if (s < 10) return (Math.round(s * 10) / 10) + ' s';
    if (s < 60) return Math.round(s) + ' s';
    if (s < 3600) return Math.round(s / 60) + ' min';
    return (Math.round(s / 360) / 10) + ' h';
  }
  function fmtHours(h) {
    if (!isFinite(h)) return '—';
    if (h >= 100) return String(Math.round(h));
    return h >= 10 ? h.toFixed(1) : h.toFixed(2);
  }
  function fmtPct(x) {
    return (100 * x).toFixed(x < 0.1 ? 1 : 0) + '%';
  }
  function fmtInt(n) {
    return Math.round(n).toLocaleString(isZh() ? 'zh-CN' : 'en-US');
  }
  function fmtClock(sec) {
    const m = Math.floor(sec / 60), h = Math.floor(m / 60);
    return (h < 10 ? '0' + h : h) + ':' + (m % 60 < 10 ? '0' : '') + (m % 60);
  }
  function countsLabel(L) {
    const out = [];
    const push = (n, key) => { if (n) out.push(t(key) + ' ' + n); };
    push(L.urinals, 'n_urinals');
    push(L.male_stalls, 'n_men');
    push(L.female_stalls, 'n_women');
    push(L.shared_stalls, 'n_shared');
    push(L.tidal_stalls, 'n_tidal');
    return out.join(isZh() ? '，' : ', ');
  }

  /* ---------- the form ---------- */
  const FIELDS = [
    { section: 'space', path: 'space.stall_per_urinal', key: 'f_ratio', min: 1, max: 6, step: 0.1,
      hint: (v) => t('f_ratio_hint', { n: v.toFixed(1) }) },
    { section: 'space', path: 'space.budget', key: 'f_budget', min: 4, max: 60, step: 1,
      hint: (v) => t('f_budget_hint', { n: Math.floor(v / state.S.space.stall_per_urinal + 1e-9) }) },
    { section: 'time', path: 'service.male_urination', key: 'f_mu', min: 10, max: 900, step: 5, seconds: true },
    { section: 'time', path: 'service.female_urination', key: 'f_fu', min: 10, max: 900, step: 5, seconds: true },
    { section: 'time', path: 'service.male_defecation', key: 'f_md', min: 30, max: 1800, step: 10, seconds: true },
    { section: 'time', path: 'service.female_defecation', key: 'f_fd', min: 30, max: 1800, step: 10, seconds: true },
    { section: 'need', path: 'demand.male_defecation_share', key: 'f_qm', min: 0, max: 100, step: 1, percent: true },
    { section: 'need', path: 'demand.female_defecation_share', key: 'f_qw', min: 0, max: 100, step: 1, percent: true },
    { section: 'adv', path: 'service.cv', key: 'f_cv', min: 0.2, max: 2, step: 0.05, help: 'h_cv' },
    { section: 'adv', path: 'space.shared_cost', key: 'f_shared_cost', min: 1, max: 2, step: 0.05, help: 'h_shared_cost' },
    { section: 'adv', path: 'space.tidal_cost', key: 'f_tidal_cost', min: 1, max: 2, step: 0.05, help: 'h_tidal_cost' },
  ];
  /* One control for the whole day: drag it to set every period's women's share. */
  const SHARE = { share: true, section: 'flow', path: 'demand.female_share', key: 'f_female_share', min: 0, max: 100, step: 1,
    help: 'f_female_share_count' };
  const TOGGLES = [
    { toggle: true, section: 'policy', path: 'policies.allow_shared', key: 'f_allow_shared', help: 'h_allow_shared' },
    { toggle: true, section: 'policy', path: 'policies.allow_tidal', key: 'f_allow_tidal', help: 'h_allow_tidal' },
    { toggle: true, section: 'adv', path: 'policies.men_pee_in_stalls', key: 'f_pee_stall', help: 'h_pee_stall' },
  ];

  function buildField(f) {
    const id = 'f-' + f.path.replace('.', '-');
    const wrap = document.createElement('div');
    wrap.className = 'field';
    wrap.innerHTML =
      '<label for="' + id + '-n"><span class="label-text" id="' + id + '-l"></span><span class="hint" id="' + id + '-h" aria-hidden="true"></span></label>' +
      '<div class="field-row"><input type="range" id="' + id + '-r" min="' + f.min + '" max="' + f.max + '" step="' + f.step + '" aria-labelledby="' + id + '-l">' +
      '<input type="number" id="' + id + '-n" step="any" inputmode="decimal" aria-labelledby="' + id + '-l" aria-describedby="' + id + '-e"></div>' +
      '<p class="error" id="' + id + '-e" role="alert" hidden></p>';
    f.rng = wrap.querySelector('input[type="range"]');
    f.num = wrap.querySelector('input[type="number"]');
    f.labelEl = wrap.querySelector('.label-text');
    f.hintEl = wrap.querySelector('.hint');
    f.errEl = wrap.querySelector('.error');
    if (f.help) {
      f.helpEl = document.createElement('p');
      f.helpEl.className = 'meta';
      wrap.appendChild(f.helpEl);
    }
    f.rng.addEventListener('input', () => {
      const v = Number(f.rng.value);
      setFieldError(f, '');
      f.num.value = String(v);
      applyField(f, v);
    });
    f.num.addEventListener('blur', () => {
      const raw = f.num.value.trim(), v = Number(raw);
      if (raw === '' || !isFinite(v) || v < f.min || v > f.max) {
        setFieldError(f, t(f.share ? 'err_female' : 'err_range', { min: f.min, max: f.max }));
        return;
      }
      setFieldError(f, '');
      f.num.value = String(v);
      f.rng.value = String(v);
      applyField(f, v);
    });
    f.num.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); f.num.blur(); }
    });
    return wrap;
  }

  function buildToggle(x) {
    const lab = document.createElement('label');
    lab.className = 'check';
    lab.innerHTML = '<input type="checkbox"><span class="check-title"></span><span class="meta"></span>';
    x.input = lab.querySelector('input');
    x.lab = lab;
    x.input.addEventListener('change', () => {
      set(state.S, x.path, x.input.checked);
      lab.classList.toggle('is-off', !x.input.checked);
      renderDirty();
      onChanged();
    });
    return lab;
  }

  function buildForm() {
    $('fieldset[data-fields="flow"]').appendChild(buildField(SHARE));
    const sections = {};
    FIELDS.forEach((f) => { (sections[f.section] = sections[f.section] || []).push(f); });
    TOGGLES.forEach((x) => { (sections[x.section] = sections[x.section] || []).push(x); });
    Object.keys(sections).forEach((name) => {
      const fs = $('fieldset[data-fields="' + name + '"]');
      sections[name].forEach((item) => fs.appendChild(item.toggle ? buildToggle(item) : buildField(item)));
    });
    const dist = document.createElement('div');
    dist.className = 'field';
    dist.innerHTML = '<label for="f-distribution"><span class="label-text" id="f-distribution-l"></span></label>' +
      '<select id="f-distribution"><option value="lognormal"></option><option value="exponential"></option></select>';
    $('fieldset[data-fields="adv"]').insertBefore(dist, TOGGLES[2].lab);
    $('#f-distribution').addEventListener('change', (e) => {
      state.S.service.distribution = e.target.value;
      renderDirty();
      onChanged();
    });
  }

  function setFieldError(f, msg) {
    f.errEl.textContent = msg;
    f.errEl.hidden = !msg;
    if (msg) f.num.setAttribute('aria-invalid', 'true');
    else f.num.removeAttribute('aria-invalid');
  }
  function applyField(f, shown) {
    if (f.share) { setShare(shown / 100, f); return; }
    const value = f.percent ? shown / 100 : shown;
    const changed = get(state.S, f.path) !== value;
    set(state.S, f.path, value);
    refreshHint(f);
    if (changed) { renderDirty(); onChanged(); }
  }
  /* Totals that the share control reports: men and women per day, and the arrival-weighted share. */
  function crowdSplit() {
    const vs = E.visitors(state.S), ps = state.S.demand.periods;
    let total = 0, women = 0, mixed = false;
    ps.forEach((p, i) => {
      total += vs[i]; women += vs[i] * p.female_share;
      if (i && p.female_share !== ps[0].female_share) mixed = true;
    });
    return { total, women, men: total - women, share: total ? women / total : 0, mixed };
  }
  function setShare(share, field) {
    const ps = state.S.demand.periods, value = Math.round(share * 10000) / 10000;
    const changed = ps.some((p) => p.female_share !== value);
    if (changed) {
      ps.forEach((p) => { p.female_share = value; });
      renderPeriods();
      renderDirty();
      onChanged();
    }
    syncShare();
  }
  /* Paint the share control from the scenario: the slider sits at the arrival-weighted average. */
  function syncShare() {
    const f = SHARE, split = crowdSplit();
    const shown = Math.round(split.share * 1000) / 10;
    f.rng.value = String(shown);
    f.num.value = String(shown);
    setFieldError(f, '');
    refreshHint(f);
  }
  function refreshHint(f) {
    if (f.share) {
      const split = crowdSplit(), fPct = Math.round(split.share * 100), mPct = 100 - fPct;
      f.hintEl.textContent = split.mixed ? t('f_female_share_mixed', { f: fPct }) : t('f_female_share_hint', { m: mPct, f: fPct });
      if (f.helpEl) f.helpEl.textContent = t(f.help, { m: fmtInt(split.men), w: fmtInt(split.women) });
      return;
    }
    const v = get(state.S, f.path);
    f.hintEl.textContent = f.hint ? f.hint(v)
      : f.seconds && v >= 60 ? t('minutes_hint', { n: Math.round(v / 60) }) : '';
  }
  function refreshFieldText(f) {
    f.labelEl.textContent = t(f.key) + (f.seconds ? (isZh() ? '（秒）' : ' (s)') : f.percent || f.share ? (isZh() ? '（%）' : ' (%)') : '');
    if (f.helpEl) f.helpEl.textContent = t(f.help);
    refreshHint(f);
    if (!f.errEl.hidden) f.errEl.textContent = t(f.share ? 'err_female' : 'err_range', { min: f.min, max: f.max });
  }
  function syncForm() {
    syncShare();
    FIELDS.forEach((f) => {
      const shown = f.percent ? Math.round(get(state.S, f.path) * 10000) / 100 : get(state.S, f.path);
      f.rng.value = String(shown);
      f.num.value = String(shown);
      setFieldError(f, '');
      refreshHint(f);
    });
    TOGGLES.forEach((x) => {
      x.input.checked = !!get(state.S, x.path);
      x.lab.classList.toggle('is-off', !x.input.checked);
    });
    $('#f-distribution').value = state.S.service.distribution;
    renderPeriods();
  }

  /* ---------- periods ---------- */
  const PERIOD_INPUTS = [
    { key: 'p_period', err: 'err_name', check: (v) => (String(v).trim() ? '' : t('err_name')), apply: (v) => String(v).trim() },
    { key: 'p_hours', err: 'err_hours', check: (v) => (v > 0 && v <= 16 ? '' : t('err_hours')), apply: (v) => v },
    { key: 'p_rate', err: 'err_rate', check: (v) => (v >= 0 && v <= 60 ? '' : t('err_rate')), apply: (v) => v },
    { key: 'p_women', err: 'err_share', check: (v) => (v >= 0 && v <= 100 ? '' : t('err_share')), apply: (v) => v / 100 },
  ];
  function periodRow(p, i) {
    const tr = document.createElement('tr');
    tr.innerHTML =
      '<td class="c-name"><input type="text"><p class="error" role="alert" hidden></p></td>' +
      '<td class="c-num"><input type="number" step="any" inputmode="decimal"><p class="error" role="alert" hidden></p></td>' +
      '<td class="c-num"><input type="number" step="any" inputmode="decimal"><p class="error" role="alert" hidden></p></td>' +
      '<td class="c-num"><input type="number" step="any" inputmode="decimal"><p class="error" role="alert" hidden></p></td>' +
      '<td class="c-rm"><button type="button" class="btn btn-ghost icon-btn"><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><path d="M3 3l8 8M11 3l-8 8" fill="none" stroke="currentColor" stroke-width="1.6"/></svg></button></td>';
    const inputs = tr.querySelectorAll('input'), errs = tr.querySelectorAll('.error');
    const keys = ['name', 'hours', 'rate_per_min', 'female_share'];
    PERIOD_INPUTS.forEach((spec, k) => {
      const input = inputs[k], err = errs[k];
      input.value = k === 3 ? String(Math.round(p.female_share * 10000) / 100) : String(p[keys[k]]);
      input.addEventListener('blur', () => {
        const raw = input.value.trim(), v = input.type === 'text' ? raw : Number(raw);
        const bad = input.type !== 'text' && (raw === '' || !isFinite(v)) ? t(spec.err) : spec.check(v);
        if (bad) { err.textContent = bad; err.hidden = false; input.setAttribute('aria-invalid', 'true'); return; }
        err.hidden = true;
        input.removeAttribute('aria-invalid');
        const value = spec.apply(v);
        if (get(state.S.demand.periods[i], keys[k]) === value) return;
        set(state.S.demand.periods[i], keys[k], value);
        if (k === 0) state.S.demand.periods[i].name_en = state.S.demand.periods[i].name = value;
        if (k === 3) syncShare();
        renderDirty();
        onChanged();
      });
      input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') { e.preventDefault(); input.blur(); }
      });
    });
    const rm = tr.querySelector('button');
    rm.addEventListener('click', () => removePeriod(i));
    return tr;
  }
  function renderPeriods() {
    const ps = state.S.demand.periods, tbody = $('#periods');
    tbody.innerHTML = '';
    ps.forEach((p, i) => tbody.appendChild(periodRow(p, i)));
    labelPeriods();
    $('#add-period').disabled = ps.length >= MAX_PERIODS;
  }
  function labelPeriods() {
    const ps = state.S.demand.periods, rows = $('#periods').querySelectorAll('tr');
    rows.forEach((tr, i) => {
      const inputs = tr.querySelectorAll('input'), errs = tr.querySelectorAll('.error');
      PERIOD_INPUTS.forEach((spec, k) => {
        inputs[k].setAttribute('aria-label', t('p_period') + ' ' + (i + 1) + ' · ' + t(spec.key));
        if (!errs[k].hidden) errs[k].textContent = t(spec.err);
      });
      const rm = tr.querySelector('button');
      rm.setAttribute('aria-label', t('p_remove') + ' ' + t('p_period') + ' ' + (i + 1));
      rm.disabled = ps.length <= 1;
    });
  }
  function addPeriod() {
    const ps = state.S.demand.periods;
    if (ps.length >= MAX_PERIODS) return;
    const last = ps[ps.length - 1], name = t('new_period');
    ps.push({ name, name_en: name, hours: last.hours, rate_per_min: last.rate_per_min, female_share: last.female_share });
    renderPeriods();
    syncShare();
    renderDirty();
    onChanged(true);
  }
  function removePeriod(i) {
    const ps = state.S.demand.periods;
    if (ps.length <= 1) return;
    ps.splice(i, 1);
    renderPeriods();
    syncShare();
    renderDirty();
    onChanged(true);
  }

  /* ---------- presets, dirty flag, status ---------- */
  function renderChips() {
    $('#preset-chips').innerHTML = PRESETS.map((p) => '<button type="button" class="preset-chip" data-preset="' + esc(p.id) +
      '" aria-pressed="' + String(p.id === state.presetId) + '">' + esc(isZh() ? p.name_zh : p.name) + '</button>').join('');
    $('#preset-chips').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
      if (b.dataset.preset !== state.presetId || $('#reset').disabled === false) {
        $('#preset').value = b.dataset.preset;
        loadPreset(b.dataset.preset);
      }
    }));
  }
  function renderDirty() {
    const p = presetById(state.presetId);
    const dirty = JSON.stringify(state.S) !== JSON.stringify(p);
    $('#reset').disabled = !dirty;
    $('#preset-chips').querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.preset === state.presetId)));
    $('#preset-desc').innerHTML = esc(isZh() ? p.description_zh : p.description) +
      (dirty ? ' <span class="dirty">' + esc(t('dirty')) + '</span>' : '');
  }
  function loadPreset(id) {
    state.presetId = id;
    state.S = clone(presetById(id));
    state.replay = null;
    renderDirty();
    syncForm();
    onChanged(true);
  }
  function setStatus(key, vars, frac) {
    state.status = { key, vars, frac };
    paintStatus();
  }
  function paintStatus() {
    const s = state.status;
    $('#status').textContent = t(s.key, s.vars);
    $('#progress-bar').style.transform = 'scaleX(' + s.frac + ')';
  }

  /* ---------- solve ---------- */
  let timer = 0;
  function onChanged(immediate) {
    stopPlayback();
    invalidateComparison();
    setStatus('st_pending', null, 0);
    clearTimeout(timer);
    timer = setTimeout(runSolve, immediate ? 0 : 300);
  }
  function runSolve() {
    const token = ++state.token;
    stopPlayback();
    invalidateComparison();
    state.busy = true;
    $('#results').setAttribute('aria-busy', 'true');
    if (!state.sol && !state.error) renderSkeleton();
    setStatus('solving', null, 0.02);
    drive(E.solveSteps(state.S, BUDGET), () => token === state.token, (p) => {
      const frac = p.stage === 'screen' ? 0.03 + 0.27 * p.done / p.total
        : p.stage === 'rough' ? 0.3 + 0.2 * p.done / p.total : 0.5 + 0.5 * p.done / p.total;
      const key = { screen: 'st_screen', rough: 'st_rough', simulate: 'st_sim' }[p.stage];
      if (key) setStatus(key, { done: p.done, total: p.total }, frac);
    }, (res) => {
      if (token !== state.token) return;
      state.busy = false;
      $('#results').setAttribute('aria-busy', 'false');
      if (res.error) {
        state.error = res.error;
        state.sol = null;
        state.replay = null;
        renderError();
        setStatus('st_error', { msg: errorText(state.error) }, 0);
        return;
      }
      state.error = null;
      state.sol = res.value;
      state.replay = null;
      state.fresh = true;
      renderResults();
      if (state.sol.ranking.length) {
        setStatus('st_done', { n: state.sol.n_layouts, o: state.sol.n_overloaded, t: state.sol.elapsed.toFixed(1) }, 1);
      } else setStatus('st_idle', null, 0);
    });
  }
  /* Run a generator in short slices so the page keeps painting. */
  function drive(gen, alive, onProgress, onDone) {
    (function step() {
      if (!alive()) return;
      const until = performance.now() + 12;
      for (;;) {
        let next;
        try { next = gen.next(); } catch (err) { onDone({ error: err }); return; }
        if (next.done) { onDone({ value: next.value }); return; }
        onProgress(next.value);
        if (performance.now() >= until) break;
      }
      setTimeout(step, 0);
    })();
  }
  function errorText(err) {
    const m = String((err && err.message) || err);
    return /at least one period/.test(m) ? t('err_no_arrivals') : m;
  }

  /* ---------- section plumbing ---------- */
  function showSections(all) {
    document.querySelectorAll('#results > section').forEach((s, i) => { s.hidden = i > 0 && !all; });
  }
  function renderSkeleton() {
    showSections(true);
    const sk = (tall) => '<div class="skel">' + (tall ? '<div class="tall"></div>' : '') +
      '<div class="w-40"></div><div class="w-80"></div><div class="w-60"></div></div>';
    $('#rec-meta').textContent = '';
    ['#rec-body', '#replay-body', '#tradeoff-body', '#rank-body', '#cmp-body'].forEach((id, i) => { $(id).innerHTML = sk(i === 0); });
  }
  function renderError() {
    showSections(false);
    ['#replay-body', '#tradeoff-body', '#rank-body', '#cmp-body'].forEach((id) => { $(id).innerHTML = ''; });
    $('#rec-meta').textContent = '';
    $('#rec-body').innerHTML = '<div class="state"><h3 class="h2">' + esc(t('err_title')) + '</h3><p>' +
      esc(errorText(state.error)) + '</p><p class="meta">' + esc(t('st_idle')) + '</p></div>';
  }
  function renderResults() {
    const sol = state.sol;
    showSections(!!sol.ranking.length);
    if (!sol.ranking.length) { renderEmpty(); return; }
    renderRecommend(sol.best);
    renderTradeoff(sol);
    renderRanking(sol);
    renderCompare();
    mountReplay(state.replay || { layout: sol.best.layout, tide: sol.best.tide, label: E.code(sol.best.layout), from: 'best' });
    if (state.fresh) {
      state.fresh = false;
      $('#results').classList.add('is-fresh');
      setTimeout(() => { const r = $('#results'); if (r) r.classList.remove('is-fresh'); }, 900);
    }
  }

  /* ---------- drawing helpers ---------- */
  function fixtureList(L, tide0) {
    const out = [];
    let j = 0;
    for (let i = 0; i < L.urinals; i++) out.push({ kind: 'u', j: j++ });
    for (let i = 0; i < L.male_stalls; i++) out.push({ kind: 's', cls: 'men', j: j++ });
    for (let i = 0; i < L.female_stalls; i++) out.push({ kind: 's', cls: 'women', j: j++ });
    for (let i = 0; i < L.shared_stalls; i++) out.push({ kind: 's', cls: 'shared', j: j++ });
    for (let i = 0; i < L.tidal_stalls; i++) out.push({ kind: 's', cls: 'tidal', j: j++, female: i < tide0 });
    return out;
  }
  function plateTile(it) {
    if (it.kind === 'u') return '<rect class="urinal" width="22" height="58" rx="4"/><path class="urinal-bowl" d="M4 30h14v6a7 7 0 0 1-14 0z"/>';
    const letter = LETTER[it.cls][isZh() ? 0 : 1];
    let s = '<rect class="stall stall-' + it.cls + '" width="44" height="58" rx="3"/>';
    if (it.cls === 'tidal') {
      s += '<path class="plate tidal-men" d="M6 4h16v24H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z"/>' +
        '<path class="plate tidal-women" d="M22 4h16a2 2 0 0 1 2 2v20a2 2 0 0 1-2 2H22z"/>';
    } else s += '<rect class="plate ' + PLATE[it.cls] + '" x="4" y="4" width="36" height="24" rx="2"/>';
    return s + '<text class="plate-text' + (it.cls === 'shared' ? ' plate-text-dark' : '') + '" x="22" y="16.5">' + letter + '</text>' +
      '<circle class="handle" cx="37" cy="43" r="1.7"/>';
  }
  /* The sign above the door: the recommendation drawn as a row of plates. */
  function plateSvg(L) {
    const items = fixtureList(L, 0), H = 58, GAP = 4;
    const maxW = Math.max(240, Math.min(720, $('#rec-body').clientWidth || 720));
    const rows = [[]];
    let row = rows[0], x = 0, width = 0;
    items.forEach((it) => {
      const w = it.kind === 'u' ? 22 : 44;
      if (row.length && x + w > maxW) { width = Math.max(width, x - GAP); row = []; rows.push(row); x = 0; }
      it.x = x;
      row.push(it);
      x += w + GAP;
    });
    width = Math.max(width, x - GAP);
    let s = '<svg viewBox="0 0 ' + width + ' ' + (rows.length * (H + GAP) - GAP) + '" role="img" aria-label="' + esc(countsLabel(L)) + '">';
    rows.forEach((rw, i) => rw.forEach((it) => {
      s += '<g transform="translate(' + it.x + ',' + (i * (H + GAP)) + ')">' + plateTile(it) + '</g>';
    }));
    return s + '</svg>';
  }
  /* SVGs take their container's width so one viewBox unit is one pixel (the floor keeps a 640px minimum and scrolls). */
  function svgWidth(el) {
    const w = el && el.clientWidth;
    return Math.max(320, Math.min(1000, Math.floor(w || 1000)));
  }
  function miniBar(L) {
    const total = Math.max(stalls(L), 1);
    return [['men', L.male_stalls], ['women', L.female_stalls], ['shared', L.shared_stalls], ['tidal', L.tidal_stalls]]
      .map(([cls, n]) => (n ? '<span class="seg-' + cls + '" style="width:' + (100 * n / total).toFixed(2) + '%"></span>' : '')).join('');
  }

  /* ---------- recommended layout ---------- */
  function renderRecommend(best) {
    const L = best.layout, S = state.S, k = S.space.stall_per_urinal;
    const cost = E.cost(L, S), budget = S.space.budget;
    const meta = t('rec_meta', { used: cost.toFixed(1), budget: budget });
    $('#rec-meta').textContent = meta;
    const segs = [
      ['seg-urinal', L.urinals, t('n_urinals')],
      ['seg-men', k * L.male_stalls, t('n_men')],
      ['seg-women', k * L.female_stalls, t('n_women')],
      ['seg-shared', k * S.space.shared_cost * L.shared_stalls, t('n_shared')],
      ['seg-tidal', k * S.space.tidal_cost * L.tidal_stalls, t('n_tidal')],
    ];
    const free = Math.max(0, budget - cost);
    const pct = (w) => (100 * w / budget).toFixed(2) + '%';
    let html = '<div class="plate-wrap">' + plateSvg(L) + '</div>';
    html += '<div class="area"><div class="area-bar" role="img" aria-label="' + esc(meta) + '">' +
      segs.map((sg) => '<span class="' + sg[0] + '" style="width:' + pct(sg[1]) + '"></span>').join('') +
      (free > 0.05 ? '<span class="seg-free" style="width:' + pct(free) + '"></span>' : '') +
      '</div><div class="area-legend">' +
      segs.filter((sg) => sg[1] > 0.05).map((sg) => '<span><span class="swatch ' + sg[0] + '"></span>' + esc(sg[2]) + '</span>').join('') +
      (free > 0.05 ? '<span><span class="swatch seg-free"></span>' + esc(t('n_free')) + ' ' + free.toFixed(1) + '</span>' : '') +
      '</div></div>';
    const kpi = (cls, value, unit, label) => '<div class="kpi ' + cls + '"><div class="value">' + value +
      (unit ? '<small>' + esc(unit) + '</small>' : '') + '</div><div class="label">' + label + '</div></div>';
    html += '<div class="kpis">' +
      kpi('', fmtHours(best.wait_total_seconds / 3600), t('kpi_total_unit'), esc(t('kpi_total')) + ' · ' + esc(t('kpi_visitors', { n: fmtInt(best.visitors_per_day) }))) +
      kpi('', fmtSec(best.score), '', esc(t('kpi_mean')) + ' · <span class="nowrap">' + esc(t('kpi_ci', { x: fmtSec(1.96 * best.se) })) + '</span>') +
      kpi('is-men', fmtSec(best.wait_mean_male), '', esc(t('kpi_men'))) +
      kpi('is-women', fmtSec(best.wait_mean_female), '', esc(t('kpi_women'))) +
      kpi('', fmtPct(best.tail_prob), '', esc(t('kpi_tail', { m: S.objective.tail_minutes }))) +
      '</div>';
    if (L.tidal_stalls) {
      html += '<div class="tide"><div class="meta">' + esc(t('tide_title')) + '</div><div class="chips">' +
        best.periods.map((p, i) => '<span class="chip">' + esc(periodName(p)) + '<span class="arrow">→</span>' +
          esc(best.tide[i] ? t('tide_to_women', { n: best.tide[i] }) : t('tide_to_men', { n: L.tidal_stalls - best.tide[i] })) + '</span>').join('') +
        '</div></div>';
    }
    html += whyBlock(best, L, S);
    const per = S.demand.periods, expected = E.visitors(S);
    html += '<details class="per"><summary>' + esc(t('per_title')) + '</summary><div class="table-wrap"><table class="data"><thead><tr><th>' +
      esc(t('p_period')) + '</th><th>' + esc(t('th_arrivals')) + '</th><th>' + esc(t('kpi_men')) + '</th><th>' + esc(t('kpi_women')) + '</th><th>' +
      esc(t('th_p95')) + '</th>' + (L.tidal_stalls ? '<th>' + esc(t('th_tide')) + '</th>' : '') +
      '</tr></thead><tbody>' +
      best.periods.map((p, i) => '<tr><td>' + esc(periodName(per[i])) + '</td><td class="num">' + fmtInt(expected[i]) + '</td><td class="num">' +
        fmtSec(p.wait_mean_male) + '</td><td class="num">' + fmtSec(p.wait_mean_female) + '</td><td class="num">' + fmtSec(p.wait_p95) + '</td>' +
        (L.tidal_stalls ? '<td class="num">' + (best.tide[i] ? t('tide_to_women', { n: best.tide[i] }) : t('tide_to_men', { n: L.tidal_stalls - best.tide[i] })) + '</td>' : '') +
        '</tr>').join('') +
      '</tbody></table></div></details>';
    $('#rec-body').innerHTML = html;
  }

  /* A plain-language reading of the recommendation: what the solver built, and why. */
  function whyBlock(best, L, S) {
    const items = [], split = crowdSplit(), k = S.space.stall_per_urinal;
    const add = (cls, text) => items.push('<li class="' + cls + '">' + esc(text) + '</li>');
    const totalArea = Math.max(E.cost(L, S), 0.001);
    add('w-crowd', t('why_crowd', { v: fmtInt(best.visitors_per_day), m: fmtInt(split.men), w: fmtInt(split.women), f: Math.round(split.share * 100) }));
    if (L.urinals) add('w-urinal', t('why_urinals', { n: L.urinals, p: Math.round(100 * L.urinals / totalArea) }));
    if (L.shared_stalls) add('w-shared', t('why_shared', { n: L.shared_stalls }));
    if (L.tidal_stalls) {
      const tide = best.tide, mn = Math.min.apply(null, tide), mx = Math.max.apply(null, tide);
      const desc = mn === mx ? t(mn === L.tidal_stalls ? 'why_tidal_const_w' : 'why_tidal_const_m')
        : t('why_tidal_flip');
      add('w-tidal', t('why_tidal', { n: L.tidal_stalls, desc }));
    }
    if (!L.male_stalls) add('w-men', t('why_men_none'));
    if (!L.female_stalls) add('w-women', t('why_women_none'));
    if (L.male_stalls && L.female_stalls) add('w-split', t('why_split_ok', { m: L.male_stalls, w: L.female_stalls }));
    return '<div class="why"><div class="why-title">' + esc(t('why_title')) + '</div><ul class="why-list">' + items.join('') + '</ul></div>';
  }

  /* ---------- empty state ---------- */
  function renderEmpty() {
    ['#replay-body', '#tradeoff-body', '#rank-body', '#cmp-body'].forEach((id) => { $(id).innerHTML = ''; });
    $('#rec-meta').textContent = '';
    $('#rec-body').innerHTML = '<div class="state"><h3 class="h2">' + esc(t('empty_title')) + '</h3><p>' + esc(t('empty_body')) +
      '</p><p class="meta" id="empty-suggest">' + esc(t('empty_searching')) + '</p></div>';
    const token = state.token;
    drive(suggestBudgets(state.S), () => token === state.token && !!state.sol && !state.sol.ranking.length, () => {}, (res) => {
      const box = $('#empty-suggest');
      if (!box) return;
      const b = res.error ? null : res.value;
      if (b === null) { box.textContent = t('empty_rate'); return; }
      box.innerHTML = esc(t('empty_more', { n: b })) + ' <button type="button" class="btn btn-ghost btn-small" id="empty-apply">' +
        esc(t('empty_apply', { n: b })) + '</button>';
      $('#empty-apply').addEventListener('click', () => {
        set(state.S, 'space.budget', b);
        syncForm();
        renderDirty();
        onChanged(true);
      });
    });
  }
  /* The smallest budget (within reason) at which some layout has a finite estimated wait. */
  function* suggestBudgets(S) {
    const est = new E.Estimator(S), base = S.space.budget, top = 60;
    const steps = [1, 2, 3, 4, 5, 7, 9, 12, 16, 21, 27, 34];
    for (const d of steps) {
      const b = Math.min(top, base + d);
      const S2 = clone(S);
      S2.space.budget = b;
      const layouts = E.enumerateLayouts(S2);
      for (let i = 0; i < layouts.length; i++) {
        if (est.layout(layouts[i])[0] < INF) return b;
        if ((i & 63) === 63) yield null;
      }
      if (b >= top) return null;
    }
    return null;
  }

  /* ---------- replay ---------- */
  const play = { raf: 0, running: false, t: 0, speed: 30, last: 0, shownT: -1, ev: [], evPtr: 0, busy: null, female: null,
    refs: [], sw: [], swPtr: 0, qlog: [], lanes: [], bannerUntil: 0, bannerTimer: 0, dur: 1, starts: [], head: null, playBtn: null,
    clock: null, scrub: null, line: null, dot: null, banner: null, maxX: 0 };

  function stopPlayback() {
    pause();
    clearTimeout(play.bannerTimer);
  }
  function mountReplay(spec) {
    stopPlayback();
    state.replay = spec;
    const body = $('#replay-body');
    if (!spec) { body.innerHTML = ''; return; }
    const L = spec.layout, day = E.simulateDay(L, spec.tide, state.S, BUDGET.seed);
    const dur = day.stream.duration, minutes = dur / 60;
    play.speed = SPEEDS[SPEEDS.length - 1];
    for (const s of SPEEDS) { if (minutes / s <= 30) { play.speed = s; break; } }
    play.dur = dur; play.t = 0; play.shownT = -1;
    play.starts = day.starts;
    play.qlog = day.record.queue_log;
    play.peakT = 0;
    {
      let peakLen = -1;
      for (const e of day.record.queue_log) {
        const total = e[1] + e[2] + e[3];
        if (total > peakLen) { peakLen = total; play.peakT = e[0]; }
      }
    }
    const rec = day.record, ev = [];
    for (let i = 0; i < rec.start.length; i++) {
      if (rec.server[i] < 0) continue;
      const end = rec.end[i] >= rec.start[i] ? rec.end[i] : dur;
      ev.push([rec.start[i], 1, rec.server[i], i], [end, -1, rec.server[i], i]);
    }
    ev.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    play.ev = ev;
    play.evPtr = 0;
    play.busy = new Int32Array(rec.server.length).fill(-1);
    play.female = day.stream.female;
    play.sw = rec.switches.slice().sort((a, b) => a[0] - b[0]);
    play.swPtr = 0;
    play.bannerUntil = 0;

    const isBest = spec.from === 'best';
    const tag = isBest ? t('best_row') : spec.from === 'tradeoff' ? t('from_tradeoff') : t('rank_title');
    let html = '<div class="replay-head"><span class="code">' + esc(spec.label) + '</span><span class="tag">' + esc(tag) + '</span>' +
      (isBest ? '' : '<button type="button" class="btn btn-ghost btn-small" id="replay-back">' + esc(t('back_to_best')) + '</button>') + '</div>';
    html += '<div class="replay-tools"><button type="button" class="btn" id="play-btn"><svg class="ico" width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path class="ico-play" d="M2 1l8 5-8 5z" fill="currentColor"/><path class="ico-pause" d="M2 1h3v10H2zM7 1h3v10H7z" fill="currentColor"/></svg><span>' + esc(t('play')) + '</span></button>' +
      '<label for="speed">' + esc(t('speed')) + ' <select id="speed">' +
      SPEEDS.map((s) => '<option value="' + s + '"' + (s === play.speed ? ' selected' : '') + '>' + s + '</option>').join('') +
      '</select> ' + esc(t('speed_unit')) + '</label>' +
      '<span class="clock" id="clock">' + fmtClock(0) + '</span>' +
      '<input type="range" class="scrub grow" id="scrub" min="0" max="' + dur + '" step="0.5" value="0" aria-label="' + esc(t('clock_label')) + '">' +
      '<span class="replay-peak-row"><button type="button" class="btn btn-ghost btn-small" id="jump-peak">' + esc(t('jump_peak')) + '</button>' +
      '<button type="button" class="btn btn-ghost btn-small" id="jump-start">' + esc(t('jump_start')) + '</button></span></div>';
    html += '<div class="floor">' + floorSvg(L, spec.tide.length ? spec.tide[0] : 0) + '</div>';
    html += '<div class="chart">' + chartSvg(day) + '</div>';
    html += '<div class="legend"><span><svg class="lock" width="14" height="14" aria-hidden="true"><use href="#lock-open"/></svg>' + esc(t('legend_free')) + '</span>' +
      '<span><svg class="lock is-busy" width="14" height="14" aria-hidden="true"><use href="#lock-closed"/></svg>' + esc(t('legend_busy')) + '</span>' +
      (L.tidal_stalls ? '<span>' + esc(t('legend_tidal')) + '</span>' : '') + '</div>';
    body.innerHTML = html;

    play.refs = [];
    body.querySelectorAll('.fx').forEach((g) => {
      const r = { g, lock: g.querySelector('.lock'), person: g.querySelector('.person'), plate: g.querySelector('.plate'),
        busy: null, female: null, acc: null };
      play.refs[Number(g.dataset.server)] = r;
      if (r.plate && r.person && g.querySelector('.stall-tidal')) { r.tidal = true; r.initAcc = g.querySelector('.plate').classList.contains('tidal-women') ? E.FEMALE : E.MALE; }
    });
    play.lanes = [];
    body.querySelectorAll('.lane-g').forEach((g) => {
      play.lanes[Number(g.dataset.lane)] = { caption: g.querySelector('.q-caption'), more: g.querySelector('.q-more'),
        dots: Array.from(g.querySelectorAll('.qp')), n: -1 };
    });
    play.head = $('#play-btn');
    play.clock = $('#clock');
    play.scrub = $('#scrub');
    const ph = body.querySelector('.playhead'), dot = body.querySelector('.playhead-dot'), chart = body.querySelector('.chart svg');
    play.line = ph; play.dot = dot; play.banner = body.querySelector('.banner-text');
    const hitRect = body.querySelector('.hit-area');
    play.x0 = Number(ph.getAttribute('x1'));
    play.maxX = Number(hitRect.getAttribute('x')) + Number(hitRect.getAttribute('width')) - 12;
    play.head.addEventListener('click', () => { if (play.running) pause(); else resume(); });
    $('#speed').addEventListener('change', (e) => { play.speed = Number(e.target.value); });
    $('#jump-peak').addEventListener('click', () => { pause(); showAt(play.peakT); });
    $('#jump-start').addEventListener('click', () => { pause(); showAt(0); });
    body.querySelectorAll('.fx').forEach((g) => g.addEventListener('click', () => {
      const j = Number(g.dataset.server), L2 = spec.layout;
      const isUrinal = j < L2.urinals;
      const kindLabel = isUrinal ? t('n_urinals') : (j < L2.urinals + L2.male_stalls ? t('n_men') :
        j < L2.urinals + L2.male_stalls + L2.female_stalls ? t('n_women') :
        j < L2.urinals + L2.male_stalls + L2.female_stalls + L2.shared_stalls ? t('n_shared') : t('n_tidal'));
      const r = play.refs[j];
      if (r) {
        r.g.classList.add('is-switching');
        setTimeout(() => r.g.classList.remove('is-switching'), 560);
      }
      play.clock.textContent = fmtClock(play.shownT) + ' \u00b7 ' + kindLabel;
    }));
    play.scrub.addEventListener('input', () => { pause(); showAt(Number(play.scrub.value)); });
    const toTime = (e) => {
      const pt = chart.createSVGPoint();
      pt.x = e.clientX;
      const local = pt.matrixTransform(chart.getScreenCTM().inverse());
      return Math.max(0, Math.min(dur, (local.x - play.x0) / (play.maxX - play.x0) * dur));
    };
    const hit = body.querySelector('.hit-area');
    let scrubbing = false;
    hit.addEventListener('pointerdown', (e) => { scrubbing = true; pause(); hit.setPointerCapture(e.pointerId); showAt(toTime(e)); });
    hit.addEventListener('pointermove', (e) => { if (scrubbing) showAt(toTime(e)); });
    hit.addEventListener('pointerup', () => { scrubbing = false; });
    hit.addEventListener('pointercancel', () => { scrubbing = false; });
    const back = $('#replay-back');
    if (back) back.addEventListener('click', replayBest);
    updateReplayPressed();
    showAt(0);
  }
  function replayBest() {
    if (!state.sol || !state.sol.ranking.length) return;
    mountReplay({ layout: state.sol.best.layout, tide: state.sol.best.tide, label: E.code(state.sol.best.layout), from: 'best' });
  }
  function updateReplayPressed() {
    const code = state.replay ? state.replay.label : null;
    document.querySelectorAll('button[data-layout]').forEach((b) => {
      b.setAttribute('aria-pressed', String(!!code && b.dataset.layout === code));
    });
    document.querySelectorAll('tr[data-layout]').forEach((tr) => {
      tr.classList.toggle('is-current', !!code && tr.dataset.layout === code);
    });
  }
  function paintPlayLabel() {
    if (!play.head) return;
    const label = play.head.querySelector('span');
    if (label) label.textContent = t(play.running ? 'pause' : 'play');
    play.head.classList.toggle('is-playing', play.running);
  }
  function pause() {
    if (!play.running) return;
    play.running = false;
    cancelAnimationFrame(play.raf);
    paintPlayLabel();
  }
  function resume() {
    if (play.running) return;
    if (play.t >= play.dur) { play.shownT = play.dur + 1; play.t = 0; }
    play.running = true;
    play.last = performance.now();
    paintPlayLabel();
    play.raf = requestAnimationFrame(frame);
  }
  function frame(now) {
    if (!play.running) return;
    play.t = Math.min(play.dur, play.t + (now - play.last) / 1000 * play.speed * 60);
    play.last = now;
    showAt(play.t);
    if (play.t >= play.dur) { pause(); return; }
    play.raf = requestAnimationFrame(frame);
  }
  function showAt(time) {
    const forward = time >= play.shownT;
    if (!forward) {
      play.evPtr = 0;
      play.busy.fill(-1);
      play.swPtr = 0;
      play.refs.forEach((r) => {
        if (!r.tidal) return;
        r.acc = null;
        r.plate.setAttribute('class', 'plate ' + (r.initAcc === E.FEMALE ? 'tidal-women' : 'tidal-men'));
      });
    }
    play.shownT = time;
    while (play.evPtr < play.ev.length && play.ev[play.evPtr][0] <= time) {
      const e = play.ev[play.evPtr++];
      play.busy[e[2]] = e[1] > 0 ? e[3] : -1;
    }
    for (let j = 0; j < play.refs.length; j++) {
      const r = play.refs[j], v = play.busy[j], busy = v >= 0;
      if (r.busy !== busy) {
        r.busy = busy;
        r.g.classList.toggle('is-busy', busy);
        r.lock.setAttribute('href', busy ? '#lock-closed' : '#lock-open');
      }
      if (busy && r.female !== play.female[v]) {
        r.female = play.female[v];
        r.person.setAttribute('class', 'person ' + (r.female ? 'person-women' : 'person-men'));
        r.person.setAttribute('href', r.female ? '#pic-f' : '#pic-m');
      }
    }
    let flashed = false;
    while (play.swPtr < play.sw.length && play.sw[play.swPtr][0] <= time) {
      const s = play.sw[play.swPtr++];
      setTidal(s[1], s[2]);
      if (forward && play.running) flashed = true;
    }
    if (flashed) {
      play.bannerUntil = performance.now() + 1600;
      clearTimeout(play.bannerTimer);
      play.bannerTimer = setTimeout(() => { if (play.banner) paintBanner(play.shownT); }, 1700);
    }
    updateLanes(queueAt(time));
    play.clock.textContent = fmtClock(time);
    play.scrub.value = String(time);
    const x = play.x0 + (play.maxX - play.x0) * time / play.dur;
    play.line.setAttribute('x1', x.toFixed(1));
    play.line.setAttribute('x2', x.toFixed(1));
    play.dot.setAttribute('cx', x.toFixed(1));
    paintBanner(time);
  }
  function setTidal(j, acc) {
    const r = play.refs[j];
    if (!r || !r.tidal) return;
    r.acc = acc;
    r.plate.setAttribute('class', 'plate ' + (acc === E.FEMALE ? 'tidal-women' : 'tidal-men'));
  }
  function paintBanner(time) {
    let p = 0;
    for (let i = 1; i < play.starts.length; i++) { if (play.starts[i] <= time) p = i; }
    const periods = state.S.demand.periods;
    play.banner.textContent = performance.now() < play.bannerUntil ? t('switch_banner') : periodName(periods[p]);
  }
  function queueAt(time) {
    const log = play.qlog;
    let lo = 0, hi = log.length - 1, idx = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (log[mid][0] <= time) { idx = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return idx < 0 ? [0, 0, 0] : [log[idx][1], log[idx][2], log[idx][3]];
  }
  function updateLanes(q) {
    for (let k = 0; k < 3; k++) {
      const lane = play.lanes[k], n = q[k];
      if (!lane || lane.n === n) continue;
      lane.n = n;
      const shown = Math.min(n, lane.dots.length);
      lane.dots.forEach((u, i) => u.classList.toggle('is-hidden', i >= shown));
      lane.more.textContent = '+' + (n - shown);
      lane.more.classList.toggle('is-hidden', n <= lane.dots.length);
      lane.caption.textContent = t(['q_urinal', 'q_men', 'q_women'][k], { n });
    }
  }
  function urinalMarkup() {
    return '<rect class="urinal" width="22" height="40" rx="6"/><path class="urinal-bowl" d="M4 22h14v6a7 7 0 0 1-14 0z"/>' +
      '<use class="lock" href="#lock-open" x="4" y="-12" width="14" height="14"/>' +
      '<use class="person person-men" href="#pic-m" x="-1" y="42" width="24" height="32"/>';
  }
  function stallMarkup(cls, female) {
    let s = '<rect class="stall stall-' + cls + '" width="48" height="76" rx="3"/>';
    if (cls === 'tidal') s += '<rect class="plate ' + (female ? 'tidal-women' : 'tidal-men') + '" x="4" y="4" width="40" height="24" rx="2"/>';
    else s += '<rect class="plate ' + PLATE[cls] + '" x="4" y="4" width="40" height="24" rx="2"/>';
    return s + '<text class="plate-text' + (cls === 'shared' ? ' plate-text-dark' : '') + '" x="24" y="16.5">' + LETTER[cls][isZh() ? 0 : 1] + '</text>' +
      '<use class="lock" href="#lock-open" x="17" y="-12" width="14" height="14"/>' +
      '<use class="person person-men" href="#pic-m" x="12" y="36" width="24" height="36"/>';
  }
  /* The floor plan: fixtures along the top walls, three queue lanes below.
     The viewBox is as wide as its container, so one unit is one pixel and text never shrinks. */
  function floorSvg(L, tide0) {
    const items = fixtureList(L, tide0);
    const W = svgWidth($('#replay-body')), PAD = 12, ROW_H = 96, TOP = 30, LANE_H = 44;
    const laneCap = Math.max(4, Math.floor((W - 2 * PAD - 96 - 44) / 20));
    const rows = [[]];
    let row = rows[0], x = PAD;
    items.forEach((it) => {
      const w = it.kind === 'u' ? 22 : 48;
      if (row.length && x + w > W - PAD) { row = []; rows.push(row); x = PAD; }
      it.x = x;
      row.push(it);
      x += w + 6;
    });
    const lanesTop = TOP + rows.length * ROW_H + 8;
    const H = lanesTop + 3 * LANE_H + 8;
    let s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(countsLabel(L)) + '">';
    s += '<g transform="translate(' + (W - PAD - 176) + ',0)"><rect class="banner" width="176" height="18" rx="3"/><text class="banner-text" x="88" y="9.5"></text></g>';
    rows.forEach((rw, i) => {
      const y = TOP + i * ROW_H;
      s += '<rect class="wall" x="' + PAD + '" y="' + (y - 5) + '" width="' + (W - 2 * PAD) + '" height="2"/>';
      rw.forEach((it) => {
        s += '<g class="fx" data-server="' + it.j + '" transform="translate(' + it.x + ',' + (y + 14) + ')">' +
          (it.kind === 'u' ? urinalMarkup() : stallMarkup(it.cls, it.female)) + '</g>';
      });
    });
    const lanes = [[0, 'pic-m'], [1, 'pic-m'], [2, 'pic-f']];
    lanes.forEach((ln, k) => {
      const y = lanesTop + k * LANE_H;
      s += '<g class="lane-g" data-lane="' + k + '" transform="translate(0,' + y + ')"><rect class="lane-bg" x="' + PAD + '" width="' + (W - 2 * PAD) + '" height="36" rx="4"/>' +
        '<text class="q-caption" x="' + (PAD + 8) + '" y="19"></text>';
      for (let i = 0; i < laneCap; i++) {
        s += '<use class="qp ' + (k === 2 ? 'person-women' : 'person-men') + ' is-hidden" href="#' + ln[1] + '" x="' + (PAD + 96 + i * 20) + '" y="4" width="20" height="30"/>';
      }
      s += '<text class="q-more is-hidden" x="' + (PAD + 96 + laneCap * 20 + 6) + '" y="22"></text></g>';
    });
    return s + '</svg>';
  }
  function chartSvg(day) {
    const W = svgWidth($('#replay-body')), H = 160, L = 40, R = 12, T = 26, B = 24;
    const dur = day.stream.duration, log = day.record.queue_log;
    let ymax = 4;
    for (const e of log) { if (e[1] > ymax) ymax = e[1]; if (e[2] > ymax) ymax = e[2]; if (e[3] > ymax) ymax = e[3]; }
    const x = (sec) => L + (W - L - R) * sec / dur, y = (v) => T + (H - T - B) * (1 - v / ymax);
    let s = '<svg viewBox="0 0 ' + W + ' ' + H + '" aria-hidden="true">';
    for (let i = 0; i <= 4; i++) {
      const v = ymax * i / 4, yy = y(v).toFixed(1);
      s += '<line class="gridline" x1="' + L + '" x2="' + (W - R) + '" y1="' + yy + '" y2="' + yy + '"/>' +
        '<text class="axis-text" x="' + (L - 6) + '" y="' + (Number(yy) + 3.5).toFixed(1) + '" text-anchor="end">' + Math.round(v) + '</text>';
    }
    const stepMin = dur <= 3 * 3600 ? 30 : dur <= 8 * 3600 ? 60 : 120;
    for (let m = 0; m * 60 <= dur; m += stepMin) {
      const xx = x(m * 60).toFixed(1);
      s += '<line class="' + (m ? 'period-mark' : 'axis') + '" x1="' + xx + '" x2="' + xx + '" y1="' + T + '" y2="' + (H - B) + '"/>' +
        '<text class="axis-text" x="' + xx + '" y="' + (H - 8) + '" text-anchor="middle">' + fmtClock(m * 60) + '</text>';
    }
    const periods = state.S.demand.periods;
    day.starts.forEach((st, p) => {
      const end = p + 1 < day.starts.length ? day.starts[p + 1] : dur;
      if (p) s += '<line class="period-mark" x1="' + x(st).toFixed(1) + '" x2="' + x(st).toFixed(1) + '" y1="' + T + '" y2="' + (H - B) + '"/>';
      s += '<text class="period-name" x="' + (x(st) + 4).toFixed(1) + '" y="12">' + esc(periodName(periods[p])) + '</text>';
    });
    [[3, 'line-women'], [1, 'line-urinal'], [2, 'line-men']].forEach(([idx, cls]) => {
      s += '<path class="' + cls + '" d="' + stepPath(log, idx, x, y, dur) + '"/>';
    });
    const x0 = L.toFixed(1);
    s += '<g><line class="playhead" x1="' + x0 + '" x2="' + x0 + '" y1="' + T + '" y2="' + (H - B) + '"/>' +
      '<circle class="playhead-dot" cx="' + x0 + '" cy="' + (H - B) + '" r="3.5"/></g>';
    s += '<rect class="hit-area" x="' + L + '" y="0" width="' + (W - L - R) + '" height="' + H + '"/>';
    return s + '</svg>';
  }
  /* Step line of one queue length, thinned to at most ~2000 samples so the path stays small. */
  function stepPath(log, idx, x, y, dur) {
    const xEnd = x(dur), bucket = Math.max(0.5, (xEnd - x(0)) / 2000);
    let d = 'M' + x(0).toFixed(1) + ' ' + y(0).toFixed(1), lastX = x(0), lastV = 0, hiV = 0;
    for (let k = 0; k < log.length; k++) {
      const ex = Math.min(xEnd, x(log[k][0])), v = log[k][idx];
      if (ex >= lastX + bucket) {
        d += 'H' + lastX.toFixed(1) + 'V' + y(hiV).toFixed(1) + 'V' + y(lastV).toFixed(1);
        lastX = ex;
        hiV = v;
      } else if (v > hiV) hiV = v;
      lastV = v;
    }
    return d + 'H' + xEnd.toFixed(1) + 'V' + y(hiV).toFixed(1) + 'V' + y(lastV).toFixed(1);
  }

  /* ---------- trade-off chart ---------- */
  function ttLabel(p) {
    const ok = p.analytic_score < INF;
    return t('tt_urinals', { n: p.urinals }) + ' · ' + E.code(p.layout) + ' · ' + (ok ? fmtSec(p.analytic_score) : t('tt_infeasible'));
  }
  /* Columns when there is room, one tappable row per stall count when there is not. */
  function tradeoffSvg(pts, bestS) {
    const W = svgWidth($('#tradeoff-body')), H = 320, L = 64, R = 20, T = 56, B = 48;
    const cw = (W - L - R) / Math.max(pts.length, 1);
    const finite = pts.filter((p) => p.analytic_score < INF).map((p) => p.analytic_score);
    const lo = Math.log(Math.min.apply(null, finite));
    const span = Math.max(Math.log(Math.max.apply(null, finite)) - lo, 0.6);
    const frac = (v) => (Math.log(v) - lo) / span;
    if (cw < 40) return tradeoffRows(pts, bestS, W, frac);
    const labelled = cw >= 46, x = (i) => L + cw * (i + 0.5);
    const bottom = H - B - 36;   // leaves room for the composition bars under the lowest point
    const y = (v) => T + (bottom - T) * (1 - frac(v));
    let s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(t('tradeoff_meta')) + '">';
    [5, 10, 30, 60, 120, 300, 600, 1800, 3600].forEach((v) => {
      if (v < Math.exp(lo) || v > Math.exp(lo + span)) return;
      const yy = y(v).toFixed(1);
      s += '<line class="gridline" x1="' + L + '" x2="' + (W - R) + '" y1="' + yy + '" y2="' + yy + '"/>' +
        '<text class="axis-text" x="' + (L - 8) + '" y="' + (Number(yy) + 3.5).toFixed(1) + '" text-anchor="end">' + fmtSec(v) + '</text>';
    });
    s += '<line class="axis" x1="' + L + '" x2="' + (W - R) + '" y1="' + (H - B) + '" y2="' + (H - B) + '"/>' +
      '<text class="axis-title" x="' + L + '" y="18">' + esc(t('tradeoff_y')) + '</text>' +
      '<text class="axis-title" x="' + (W - R) + '" y="' + (H - 8) + '" text-anchor="end">' + esc(t('tradeoff_x')) + '</text>';
    pts.forEach((p, i) => {
      const cx = x(i), ok = p.analytic_score < INF, cy = ok ? y(p.analytic_score) : bottom, isBest = p.stalls === bestS;
      const barW = Math.min(cw - 10, 60), by = H - B - 20, total = Math.max(p.stalls, 1);
      let bar = '', ox = -barW / 2;
      [['men', p.layout.male_stalls], ['women', p.layout.female_stalls], ['shared', p.layout.shared_stalls], ['tidal-men', p.layout.tidal_stalls / 2],
        ['tidal-women', p.layout.tidal_stalls / 2]]
        .forEach(([cls, cnt]) => {
          if (!cnt) return;
          const w = barW * cnt / total;
          bar += '<rect class="plate ' + (PLATE[cls] || cls) + '" x="' + ox.toFixed(1) + '" y="' + by + '" width="' + w.toFixed(1) + '" height="8"/>';
          ox += w;
        });
      const label = ttLabel(p);
      s += '<g class="col" tabindex="0" role="button" data-i="' + i + '" aria-disabled="' + (!ok) + '" aria-label="' + esc(label + '. ' + t('tt_open')) + '" transform="translate(' + cx.toFixed(1) + ',0)">' +
        '<title>' + esc(label) + '</title>' +
        '<rect class="track' + (isBest ? ' is-best' : '') + '" x="' + (-cw / 2 + 3).toFixed(1) + '" y="' + T + '" width="' + (cw - 6).toFixed(1) + '" height="' + (H - T - B) + '" rx="4"/>' + bar +
        '<circle class="pt' + (isBest ? ' pt-best' : ok ? '' : ' pt-inf') + '" cy="' + cy.toFixed(1) + '" r="5"/>' +
        (ok && labelled ? '<text class="u-label" y="' + (cy - 12).toFixed(1) + '">' + fmtSec(p.analytic_score) + '</text>' : '') +
        (isBest && labelled ? '<text class="best-tag" y="' + (cy - 30).toFixed(1) + '">' + esc(t('tt_best')) + '</text>' : '') +
        '<text class="axis-text" y="' + (H - B + 16) + '" text-anchor="middle">' + p.stalls + '</text></g>';
    });
    return s + '</svg>';
  }
  function tradeoffRows(pts, bestS, W, frac) {
    const ROW = 30, TOP = 30, x0 = 30, x1 = W - 66, H = TOP + pts.length * ROW + 4;
    let s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(t('tradeoff_meta')) + '">' +
      '<text class="axis-title" x="0" y="16">' + esc(t('tradeoff_x') + ' · ' + t('tradeoff_y')) + '</text>';
    pts.forEach((p, i) => {
      const ok = p.analytic_score < INF, isBest = p.stalls === bestS, y = TOP + i * ROW, label = ttLabel(p);
      s += '<g class="col" tabindex="0" role="button" data-i="' + i + '" aria-disabled="' + (!ok) + '" aria-label="' + esc(label + '. ' + t('tt_open')) + '" transform="translate(0,' + y + ')">' +
        '<title>' + esc(label) + '</title>' +
        '<rect class="track' + (isBest ? ' is-best' : '') + '" x="0" y="0" width="' + W + '" height="' + (ROW - 4) + '" rx="4"/>' +
        '<text class="axis-text" x="6" y="15">' + p.stalls + '</text>' +
        '<rect class="' + (ok ? 'pt-bar' : 'pt-bar-inf') + '" x="' + x0 + '" y="5" width="' + (ok ? Math.max(6, (x1 - x0) * frac(p.analytic_score)).toFixed(1) : 6) + '" height="12" rx="2"/>' +
        '<text class="' + (isBest ? 'best-tag' : 'u-label') + '" x="' + W + '" y="15" text-anchor="end">' + (ok ? fmtSec(p.analytic_score) : '—') + '</text></g>';
    });
    return s + '</svg>';
  }
  function renderTradeoff(sol) {
    const pts = sol.tradeoff;
    const rows = pts.map((p, i) => '<tr><td class="num">' + p.stalls + '</td><td class="num">' + p.urinals + '</td><td><span class="layout-cell"><span class="mini">' +
      miniBar(p.layout) + '</span><span class="code">' + E.code(p.layout) + '</span></span></td><td class="num">' + (p.analytic_score < INF ? fmtSec(p.analytic_score) : '—') + '</td>' +
      '<td class="act">' + (p.analytic_score < INF ? '<button type="button" class="btn btn-ghost btn-small" data-tt="' + i + '">' + esc(t('tt_open')) + '</button>' : '') + '</td></tr>').join('');
    $('#tradeoff-body').innerHTML = tradeoffSvg(pts, stalls(sol.best.layout)) +
      '<details><summary>' + esc(t('tt_table')) + '</summary><div class="table-wrap"><table class="data"><thead><tr><th>' +
      esc(t('th_stalls')) + '</th><th>' + esc(t('th_urinals')) + '</th><th>' + esc(t('th_layout')) + '</th><th>' + esc(t('th_est')) + '</th><th>' + esc(t('th_action')) + '</th></tr></thead><tbody>' +
      rows + '</tbody></table></div></details>';
    const pick = (i) => {
      const p = state.sol.tradeoff[i];
      if (!p || p.analytic_score >= INF) return;
      const tide = new E.Estimator(state.S).layout(p.layout)[1];
      mountReplay({ layout: p.layout, tide, label: E.code(p.layout), from: 'tradeoff' });
    };
    $('#tradeoff-body').querySelectorAll('.col').forEach((g) => {
      g.addEventListener('click', () => pick(Number(g.dataset.i)));
      g.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(Number(g.dataset.i)); }
      });
    });
    $('#tradeoff-body').querySelectorAll('button[data-tt]').forEach((b) => b.addEventListener('click', () => pick(Number(b.dataset.tt))));
  }

  /* ---------- ranking ---------- */
  function replayButton(label) {
    return '<button type="button" class="btn btn-ghost btn-small" data-layout="' + esc(label) + '">' + esc(t('replay_this')) + '</button>';
  }
  function renderRanking(sol) {
    const base = sol.ranking[0].wait_total_seconds || 1;
    const head = '<thead><tr><th>' + esc(t('th_layout')) + '</th><th>' + esc(t('th_men')) + '</th><th>' + esc(t('th_women')) + '</th><th>' +
      esc(t('th_total')) + '</th><th>' + esc(t('rank_diff')) + '</th><th>' + esc(t('th_mean')) + '</th><th>' + esc(t('th_action')) + '</th></tr></thead>';
    const rows = sol.ranking.map((r, i) => {
      const L = r.layout, d = r.wait_total_seconds / base - 1;
      const delta = !i || Math.abs(d) < 0.005 ? '<span class="meta">' + (i ? esc(t('cmp_same')) : '\u2014') + '</span>'
        : '<span class="' + (d < 0 ? 'delta-good' : 'delta-bad') + '">' + (d > 0 ? '+' : '') + (d * 100).toFixed(1) + '%</span>';
      return '<tr class="rowlink' + (i ? '' : ' is-best') + '" data-layout="' + esc(E.code(L)) + '" tabindex="0" role="button" aria-label="' + esc(E.code(L) + ', ' + fmtSec(r.score)) + '">' +
        '<td><span class="layout-cell"><span class="mini">' + miniBar(L) + '</span><span class="code">' + E.code(L) + '</span>' +
        (i ? '' : ' <span class="tag">' + esc(t('best_row')) + '</span>') + '</span></td>' +
        '<td class="num">' + fmtSec(r.wait_mean_male) + '</td><td class="num">' + fmtSec(r.wait_mean_female) + '</td>' +
        '<td class="num">' + fmtHours(r.wait_total_seconds / 3600) + ' ' + esc(t('person_hours')) + '</td>' +
        '<td class="num">' + delta + '</td>' +
        '<td class="num">' + fmtSec(r.score) + ' ± ' + fmtSec(1.96 * r.se) + '</td>' +
        '<td class="act">' + replayButton(E.code(L)) + '</td></tr>';
    }).join('');
    $('#rank-body').innerHTML = '<div class="table-wrap"><table class="data">' + head + '<tbody>' + rows + '</tbody></table></div>' +
      '<p class="meta">' + esc(t('rank_click_hint')) + '</p>';
    const pick = (code) => replayCode(code);
    $('#rank-body').querySelectorAll('button[data-layout]').forEach((b) => b.addEventListener('click', (e) => { e.stopPropagation(); pick(b.dataset.layout); }));
    $('#rank-body').querySelectorAll('tr.rowlink').forEach((tr) => {
      tr.addEventListener('click', () => pick(tr.dataset.layout));
      tr.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(tr.dataset.layout); }
      });
    });
  }
  function replayCode(code) {
    const r = (state.sol ? state.sol.ranking : []).find((x) => E.code(x.layout) === code);
    if (!r) return;
    mountReplay({ layout: r.layout, tide: r.tide, label: code, from: 'rank' });
  }

  /* ---------- policy comparison ---------- */
  function invalidateComparison() {
    state.cmpToken++;
    if (state.cmp) { state.cmp = null; if (state.sol) renderCompare(); }
  }
  function renderCompare() {
    const body = $('#cmp-body');
    if (!state.cmp) {
      body.innerHTML = '<div class="section-tools"><button type="button" class="btn" id="cmp-run">' + esc(t('cmp_run')) + '</button>' +
        '<span class="meta">' + esc(t('cmp_ready')) + '</span></div>';
      $('#cmp-run').addEventListener('click', runCompare);
      return;
    }
    const fixed = state.cmp[0].sol ? state.cmp[0].sol.best.wait_total_seconds : null;
    const running = state.cmp.findIndex((c) => c.pending) + 1;
    const summary = compareSummary(state.cmp, fixed);
    const rows = state.cmp.map((c, i) => {
      let layout = '<span class="meta">' + esc(t('tt_infeasible')) + '</span>', total = '—', delta = '—', action = '';
      if (c.sol) {
        const r = c.sol.best;
        layout = '<span class="layout-cell"><span class="mini">' + miniBar(r.layout) + '</span><span class="code">' + E.code(r.layout) + '</span></span>';
        total = fmtHours(r.wait_total_seconds / 3600) + ' ' + esc(t('person_hours'));
        if (i && fixed) {
          const d = (r.wait_total_seconds - fixed) / fixed;
          if (Math.abs(d) < 0.005) delta = esc(t('cmp_same'));
          else delta = '<span class="' + (d < 0 ? 'delta-good' : 'delta-bad') + '">' + esc(t(d < 0 ? 'cmp_saved' : 'cmp_worse', { p: Math.round(Math.abs(d) * 100) })) + '</span>';
        }
        action = replayButton(E.code(r.layout));
      }
      return '<tr><td>' + esc(t(['pol_fixed', 'pol_shared', 'pol_tidal', 'pol_both'][i])) + '</td><td>' + layout + '</td><td class="num">' + total + '</td><td class="num">' + delta + '</td><td class="act">' + action + '</td></tr>';
    }).join('');
    body.innerHTML = summary + '<div class="table-wrap"><table class="data"><thead><tr><th>' + esc(t('th_policy')) + '</th><th>' + esc(t('th_layout')) + '</th><th>' +
      esc(t('th_total')) + '</th><th>' + esc(t('cmp_delta')) + '</th><th>' + esc(t('th_action')) + '</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
      (running ? '<p class="meta">' + esc(t('cmp_running', { i: running })) + '</p>' : '');
    body.querySelectorAll('button[data-layout]').forEach((b) => b.addEventListener('click', () => {
      const c = state.cmp.find((x) => x.sol && E.code(x.sol.best.layout) === b.dataset.layout);
      if (c) mountReplay({ layout: c.sol.best.layout, tide: c.sol.best.tide, label: b.dataset.layout, from: 'rank' });
    }));
    updateReplayPressed();
  }
  /* One sentence the reader can repeat: who wins, by how much. */
  function compareSummary(cmp, fixed) {
    if (!fixed || cmp.some((c) => c.pending)) return '';
    const done = cmp.map((c) => !!c.sol);
    if (!done[0] || !done[3]) return '';
    const totals = cmp.map((c) => (c.sol ? c.sol.best.wait_total_seconds : null));
    const names = t('pol_fixed') + ' / ' + t('pol_shared') + ' / ' + t('pol_tidal') + ' / ' + t('pol_both');
    const best = Math.min.apply(null, totals.filter((x) => x !== null));
    const pct = Math.round((fixed - best) / fixed * 100);
    const hours = t('person_hours');
    const fmtH = (x) => fmtHours(x / 3600);
    let text;
    if (pct < 2) text = t('cmp_summary_none');
    else if (done[1] && done[2] && Math.abs(totals[1] - totals[3]) / totals[3] < 0.02 && Math.abs(totals[2] - totals[3]) / totals[3] < 0.02)
      text = t('cmp_summary_level', { h: fmtH(totals[3]), p: pct });
    else {
      const win = totals[3] <= Math.min(totals[1] ?? Infinity, totals[2] ?? Infinity) ? t('pol_both') : (totals[1] <= (totals[2] ?? Infinity) ? t('pol_shared') : t('pol_tidal'));
      text = t('cmp_summary_both', { best: win, p: pct, h: fmtH(best) });
    }
    return '<div class="cmp-callout" role="status"><strong>' + esc(text.split('\n')[0]) + '</strong><span class="meta">' + esc(names) + '</span></div>';
  }

  function runCompare() {
    const myToken = ++state.cmpToken, S0 = state.S;
    const variants = [[false, false], [true, false], [false, true], [true, true]];
    state.cmp = variants.map(() => ({ pending: true }));
    const run = (i) => {
      if (i >= variants.length || myToken !== state.cmpToken) return;
      const both = variants[i][0] && variants[i][1];
      const finish = (res) => {
        if (myToken !== state.cmpToken) return;
        state.cmp[i] = res;
        renderCompare();
        run(i + 1);
      };
      if (both && !state.busy && state.sol && state.S.policies.allow_shared && state.S.policies.allow_tidal) {
        finish({ sol: state.sol });
        return;
      }
      const S = clone(S0);
      S.policies.allow_shared = variants[i][0];
      S.policies.allow_tidal = variants[i][1];
      const token = state.token;
      drive(E.solveSteps(S, BUDGET), () => myToken === state.cmpToken && token === state.token, () => {}, (res) => {
        finish(res.error ? { error: res.error } : res.value.ranking.length ? { sol: res.value } : {});
      });
    };
    renderCompare();
    run(0);
  }

  /* ---------- language ---------- */
  function setLang(lang) {
    state.lang = lang;
    try { localStorage.setItem('loo-lang', lang); } catch (err) { /* storage blocked: the choice lasts for this page */ }
    applyLang();
  }
  function applyLang() {
    document.documentElement.lang = isZh() ? 'zh-CN' : 'en';
    document.title = isZh() ? '厕位优化实验室 · Toilet Research' : 'Toilet Research lab';
    document.querySelectorAll('.lang-btn').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lang === state.lang)));
    document.querySelectorAll('[data-i18n]').forEach((n) => { n.textContent = t(n.dataset.i18n); });
    document.querySelectorAll('[data-i18n-aria-label]').forEach((n) => n.setAttribute('aria-label', t(n.dataset.i18nAriaLabel)));
    $('#assumption-list').innerHTML = list('assumption_list').map((s) => '<li>' + esc(s) + '</li>').join('');
    $('#algorithm-list').innerHTML = list('algorithm_list').map((s) => '<li>' + esc(s) + '</li>').join('');
    const sel = $('#preset');
    sel.innerHTML = PRESETS.map((p) => '<option value="' + esc(p.id) + '">' + esc(isZh() ? p.name_zh : p.name) + '</option>').join('');
    sel.value = state.presetId;
    renderDirty();
    refreshFieldText(SHARE);
    FIELDS.forEach(refreshFieldText);
    TOGGLES.forEach((x) => {
      x.lab.querySelector('.check-title').textContent = t(x.key);
      x.lab.querySelector('.meta').textContent = t(x.help);
    });
    const dist = $('#f-distribution');
    dist.options[0].textContent = t('dist_lognormal');
    dist.options[1].textContent = t('dist_exponential');
    $('#f-distribution-l').textContent = t('f_dist');
    renderChips();
    labelPeriods();
    paintStatus();
    if (state.error) renderError();
    else if (state.sol) renderResults();
  }

  /* Keep the jump nav in step with the section in view. */
  function initScrollSpy() {
    const links = Array.from(document.querySelectorAll('.jump-link'));
    if (!('IntersectionObserver' in window) || !links.length) return;
    const map = new Map();
    links.forEach((a) => { const el = document.querySelector(a.getAttribute('href')); if (el) map.set(el, a); });
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => {
        if (!e.isIntersecting) return;
        links.forEach((a) => a.removeAttribute('aria-current'));
        const a = map.get(e.target);
        if (a) a.setAttribute('aria-current', 'true');
      });
    }, { rootMargin: '-70px 0px -65% 0px', threshold: 0 });
    map.forEach((a, el) => io.observe(el));
  }

  /* ---------- shareable link ---------- */
  function encodeScenario() {
    try {
      const json = JSON.stringify({ preset: state.presetId, S: state.S });
      const bytes = new TextEncoder().encode(json);
      let bin = '';
      bytes.forEach((b) => { bin += String.fromCharCode(b); });
      return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    } catch (err) { return ''; }
  }
  function decodeScenario(raw) {
    try {
      const b64 = raw.replace(/-/g, '+').replace(/_/g, '/');
      const bin = atob(b64 + '='.repeat((4 - b64.length % 4) % 4));
      const bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      return JSON.parse(new TextDecoder().decode(bytes));
    } catch (err) { return null; }
  }
  function copyShareLink() {
    const msg = $('#copy-msg'), code = encodeScenario();
    if (!code) { msg.textContent = t('link_copy_fail'); return; }
    const base = location.href.split('#')[0];
    const url = base + '#s=' + code;
    const done = (ok) => { msg.textContent = ok ? t('link_copied') : t('link_copy_fail'); setTimeout(() => { if (msg.textContent === t('link_copied') || msg.textContent === t('link_copy_fail')) msg.textContent = ''; }, 2600); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(() => done(true)).catch(() => done(false));
    } else {
      try {
        const ta = document.createElement('textarea');
        ta.value = url; ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.appendChild(ta);
        ta.select(); const ok = document.execCommand('copy'); document.body.removeChild(ta); done(ok);
      } catch (err) { done(false); }
    }
  }
  function restoreFromHash() {
    const m = /[#&]s=([A-Za-z0-9_-]+)/.exec(location.hash || '');
    if (!m) return false;
    const data = decodeScenario(m[1]);
    if (!data || !data.S || !data.S.service || !data.S.demand || !data.S.space) return false;
    try { E.validate(data.S); } catch (err) { return false; }
    state.S = data.S;
    state.presetId = presetById(data.preset).id;
    state.replay = null;
    return true;
  }

  /* ---------- boot ---------- */
  function init() {
    buildForm();
    $('#preset').addEventListener('change', (e) => loadPreset(e.target.value));
    $('#copy-link').addEventListener('click', copyShareLink);
    initScrollSpy();
    $('#reset').addEventListener('click', () => loadPreset(state.presetId));
    $('#add-period').addEventListener('click', addPeriod);
    $('#controls').addEventListener('submit', (e) => e.preventDefault());
    document.querySelectorAll('.lang-btn').forEach((b) => b.addEventListener('click', () => setLang(b.dataset.lang)));
    const restored = restoreFromHash();
    applyLang();
    renderChips();
    syncForm();
    if (restored) { $('#preset').value = state.presetId; state.replay = null; }
    runSolve();
  }
  init();
})();
