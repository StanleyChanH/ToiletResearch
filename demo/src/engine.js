/* Toilet Research · model engine.
 *
 * A line-for-line port of src/toilet_research/{rng,analytic,simulate,optimize}.py.
 * No DOM access here: the page script drives it, and tests/test_parity_js.py runs
 * this very block in node to prove that the browser and the CLI agree.
 * Keep the two sides in sync — same random numbers, same event order, same ties.
 */
(function (root) {
  'use strict';

  const INF = Infinity;
  const URINAL = 0, STALL = 1;          // fixture kind
  const MALE = 0, FEMALE = 1, SHARED = 2; // who may use a fixture
  const END = 0, UNBLOCK = 1;           // event types
  const BISECT_STEPS = 12;
  const SQRT_PI = Math.sqrt(Math.PI);
  const CURVE_STEP = 0.25;
  const TINY = 1e-12;
  const TWO_PI = 6.283185307179586;

  /* ------------------------------------------------------------------ rng.py */

  function mulberry32(seed) {
    let a = seed | 0;
    return function () {
      a = (a + 0x6D2B79F5) | 0;
      const t0 = Math.imul(a ^ (a >>> 15), 1 | a);
      const t = ((t0 + Math.imul(t0 ^ (t0 >>> 7), 61 | t0)) | 0) ^ t0;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function streamSeed(base, stream) {
    return (base + Math.imul(stream + 1, 0x9E3779B9)) >>> 0;
  }

  /** Draw every visitor of one period up front: inter-arrival, sex, need, service time. */
  function makeStream(rng, duration, ratePerS, femaleShare, qM, qF, means, cv, dist) {
    const t = [], female = [], poop = [], svc = [];
    if (ratePerS > 0) {
      const params = means.map((m) => {
        if (dist === 'exponential') return { m: m };
        const s2 = Math.log(1 + cv * cv);
        return { mu: Math.log(m) - 0.5 * s2, sigma: Math.sqrt(s2) };
      });
      const draw = (k) => {
        const p = params[k];
        if (dist === 'exponential') return -Math.log(1 - rng()) * p.m;
        let u1 = rng();
        if (u1 < TINY) u1 = TINY;
        const z = Math.sqrt(-2 * Math.log(1 - u1)) * Math.cos(TWO_PI * rng());
        return Math.exp(p.mu + p.sigma * z);
      };
      let now = 0;
      for (;;) {
        let u = rng();
        if (u < TINY) u = TINY;
        now -= Math.log(1 - u) / ratePerS;
        if (now > duration) break;
        const isFemale = rng() < femaleShare ? 1 : 0;
        const isPoop = rng() < (isFemale ? qF : qM) ? 1 : 0;
        t.push(now);
        female.push(isFemale);
        poop.push(isPoop);
        svc.push(draw(isFemale + 2 * isPoop)); // m-pee, f-pee, m-poop, f-poop
      }
    }
    return { t, female, poop, svc, duration };
  }

  function streamCache(S, seed) {
    const cache = new Map();
    const periods = S.demand.periods, P = periods.length, d = S.demand, sv = S.service;
    const means = [sv.male_urination, sv.female_urination, sv.male_defecation, sv.female_defecation];
    return function (p, r) {
      const key = r * P + p;
      let s = cache.get(key);
      if (!s) {
        const per = periods[p];
        s = makeStream(mulberry32(streamSeed(seed, key)), per.hours * 3600, per.rate_per_min / 60,
          per.female_share, d.male_defecation_share, d.female_defecation_share, means, sv.cv,
          sv.distribution);
        cache.set(key, s);
      }
      return s;
    };
  }

  /* -------------------------------------------------------------- analytic.py */

  function erfc(x) { // A&S 7.1.26, 1.2e-7 — the same polynomial as in Python
    const t = 1 / (1 + 0.5 * x);
    const poly = 1.00002368 + t * (0.37409196 + t * (0.09678418 + t * (-0.18628806 + t * (
      0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 + t * 0.17087277)))))));
    return t * Math.exp(-x * x - 1.26551223 + t * poly);
  }

  /** Mean of a reflected Brownian motion started empty over ``u`` relaxation times, relative to
   *  its stationary mean (averaged over the horizon). Exact for Brownian motion. */
  function relaxation(u) {
    if (u < 1e-6) return 8 / (3 * SQRT_PI) * Math.sqrt(u) - u;
    const r = Math.sqrt(u);
    return (u - 0.25 - (u * u + u - 0.25) * erfc(r) + (u * r + 0.5 * r) / SQRT_PI * Math.exp(-u)) / u;
  }

  function erlangC(c, a) {
    if (a <= 0) return 0;
    if (c <= 0 || a >= c) return 1;
    let term = 1, total = 1;
    for (let k = 1; k < c; k++) { term *= a / k; total += term; }
    const last = term * a / c;
    return last / (last + (1 - a / c) * total);
  }

  function mixtureScv(share, s1, s2, cv, dist) {
    const cv1 = dist === 'exponential' ? 1 : cv * cv;
    const mean = (1 - share) * s1 + share * s2;
    const second = (1 - share) * s1 * s1 * (1 + cv1) + share * s2 * s2 * (1 + cv1);
    return second / (mean * mean) - 1;
  }

  function poolWaitInt(rate, c, mean, scv, duration) {
    if (rate <= 0 || mean <= 0) return 0;
    if (c <= 0) return INF;
    const a = rate * mean;
    if (a < c) {
      const steady = erlangC(c, a) * mean / (c - a) * (1 + scv) / 2;
      const u = (c - a) * (c - a) * duration / (2 * (a + c * scv) * mean);
      return steady * relaxation(u);
    }
    const drift = (a - c) / mean;
    const v = (a + c * scv) / mean;
    const backlog = (t) => Math.sqrt((drift * t) * (drift * t) + 2 * v * t / Math.PI);
    const quarter = 0.25 * duration;
    const average = (4 * backlog(quarter) + 2 * backlog(2 * quarter) + 4 * backlog(3 * quarter)
      + backlog(duration)) / 12;
    return mean / c * average;
  }

  function poolWait(rate, c, mean, scv, duration) {
    const lo = Math.floor(c);
    if (lo === c) return poolWaitInt(rate, lo, mean, scv, duration);
    if (lo === 0) return poolWaitInt(rate, 1, mean / c, scv, duration * c);
    const wLo = poolWaitInt(rate, lo, mean, scv, duration);
    const wHi = poolWaitInt(rate, lo + 1, mean, scv, duration);
    return (lo + 1 - c) * wLo + (c - lo) * wHi;
  }

  function flowOf(period, S) {
    const sv = S.service, d = S.demand;
    const rate = period.rate_per_min / 60, qM = d.male_defecation_share, qF = d.female_defecation_share;
    return {
      lam_m: rate * (1 - period.female_share), lam_f: rate * period.female_share,
      duration: period.hours * 3600, q_m: qM, q_f: qF,
      mean_f: (1 - qF) * sv.female_urination + qF * sv.female_defecation,
      scv_u: mixtureScv(0, sv.male_urination, sv.male_urination, sv.cv, sv.distribution),
      scv_f: mixtureScv(qF, sv.female_urination, sv.female_defecation, sv.cv, sv.distribution),
      spread: 1 + (sv.distribution === 'exponential' ? 1 : sv.cv * sv.cv)
    };
  }

  function gap(pair) {
    const lo = pair[0], hi = pair[1];
    if (lo === INF && hi === INF) return 0;
    return hi - lo;
  }

  function bisect(increasing) {
    const gLo = increasing(0);
    if (Number.isNaN(gLo) || gLo >= 0) return 0;
    const gHi = increasing(1);
    if (Number.isNaN(gHi) || gHi <= 0) return 1;
    let lo = 0, hi = 1;
    for (let k = 0; k < BISECT_STEPS; k++) {
      const mid = 0.5 * (lo + hi);
      if (increasing(mid) >= 0) hi = mid; else lo = mid;
    }
    return 0.5 * (lo + hi);
  }

  function menWaits(f, cU, cMs) {
    if (f.lam_m <= 0) return [0, 0, 0];
    const S = f.service;
    const lam1 = f.lam_m * (1 - f.q_m), lam2 = f.lam_m * f.q_m;
    const sMu = S.male_urination, sMd = S.male_defecation;
    const waits = (p) => {
      const wU = poolWait(lam1 * (1 - p), cU, sMu, f.scv_u, f.duration);
      const load = lam2 + lam1 * p;
      const share2 = load > 0 ? lam2 / load : 0;
      const mean = share2 * sMd + (1 - share2) * sMu;
      const second = f.spread * (share2 * sMd * sMd + (1 - share2) * sMu * sMu);
      return [wU, poolWait(load, cMs, mean, second / (mean * mean) - 1, f.duration)];
    };
    let phi;
    if (cU <= 0) phi = 1;
    else if (cMs <= 0) phi = 0;
    else phi = bisect((p) => gap(waits(p)));
    const w = waits(phi), wU = w[0], wS = w[1];
    if ((wS === INF && (f.q_m > 0 || phi > 0)) || (wU === INF && phi < 1)) return [INF, wS, phi];
    return [(1 - f.q_m) * ((1 - phi) * wU + phi * wS) + f.q_m * wS, wS, phi];
  }

  function maxStalls(S) {
    const sp = S.space, k = sp.stall_per_urinal;
    let cheapest = 1;
    if (S.policies.allow_shared) cheapest = Math.min(cheapest, sp.shared_cost);
    if (S.policies.allow_tidal) cheapest = Math.min(cheapest, sp.tidal_cost);
    return Math.floor(sp.budget / (k * cheapest) + 1e-9);
  }

  /** Closed-form estimates with the expensive parts cached (mirrors analytic.Estimator). */
  class Estimator {
    constructor(S) {
      this.S = S;
      this.flows = S.demand.periods.map((p) => { const f = flowOf(p, S); f.service = S.service; return f; });
      this.weights = weights(S);
      this.top = maxStalls(S);
      this.curves = new Map();
    }
    men(p, cU, cMs) {
      const key = p + ':' + cU;
      let curve = this.curves.get(key);
      if (!curve) { curve = [menWaits(this.flows[p], cU, 0)]; this.curves.set(key, curve); }
      const j = Math.floor(cMs / CURVE_STEP);
      while (j >= curve.length) {
        curve.push(menWaits(this.flows[p], cU, curve.length * CURVE_STEP));
      }
      if (j === curve.length - 1) return curve[j];
      const f = cMs / CURVE_STEP - j;
      const a = curve[j], b = curve[j + 1];
      return [0, 1, 2].map((i) => (a[i] === INF || b[i] === INF ? INF : a[i] + (b[i] - a[i]) * f));
    }
    period(layout, x, p) {
      const f = this.flows[p];
      const shared = layout.shared_stalls, cU = layout.urinals;
      const cM = layout.male_stalls + shared + layout.tidal_stalls - x;
      const cF = layout.female_stalls + shared + x;
      const women = (s) => poolWait(f.lam_f, cF - (1 - s) * shared, f.mean_f, f.scv_f, f.duration);
      let sigma;
      if (shared <= 0 || f.lam_f <= 0) sigma = 0;
      else if (f.lam_m <= 0) sigma = 1;
      else sigma = bisect((s) => gap([this.men(p, cU, cM - s * shared)[1], women(s)]));
      const m = this.men(p, cU, cM - sigma * shared);
      const waitM = m[0], phi = m[2];
      const waitF = f.lam_f > 0 ? women(sigma) : 0;
      const overall = (waitM < INF && waitF < INF)
        ? (f.lam_m * waitM + f.lam_f * waitF) / (f.lam_m + f.lam_f) : INF;
      return { wait_male: waitM, wait_female: waitF, men_to_stalls: phi, shared_to_women: sigma, score: overall };
    }
    layout(layout) {
      let score = 0;
      const tide = [], periods = [];
      for (let p = 0; p < this.flows.length; p++) {
        let best = null, bestX = 0;
        for (let x = 0; x <= layout.tidal_stalls; x++) {
          const est = this.period(layout, x, p);
          if (best === null || est.score < best.score) { best = est; bestX = x; }
        }
        tide.push(bestX);
        periods.push(best);
        score += this.weights[p] * best.score;
      }
      return [score, tide, periods];
    }
  }

  /* -------------------------------------------------------------- simulate.py */

  function engineParams(layout, S) {
    const sv = S.service, qm = S.demand.male_defecation_share;
    return {
      s_mu: sv.male_urination,
      s_mix: (1 - qm) * sv.male_urination + qm * sv.male_defecation,
      men_pee_in_stalls: S.policies.men_pee_in_stalls,
      n_urinals: layout.urinals
    };
  }

  /** Fixture list: urinals first, then men's, women's, shared and tidal stalls. */
  function buildServers(layout, tidalToFemale) {
    const x = Math.min(Math.max(tidalToFemale, 0), layout.tidal_stalls);
    const kind = [], acc = [];
    const add = (count, k, a) => { for (let i = 0; i < count; i++) { kind.push(k); acc.push(a); } };
    add(layout.urinals, URINAL, MALE);
    add(layout.male_stalls, STALL, MALE);
    add(layout.female_stalls, STALL, FEMALE);
    add(layout.shared_stalls, STALL, SHARED);
    add(x, STALL, FEMALE);
    add(layout.tidal_stalls - x, STALL, MALE);
    return { kind, acc };
  }

  function newStats(servers) {
    return {
      arrivals: 0, male: 0, female: 0,
      wait_sum_male: 0, wait_sum_female: 0, wait_max_male: 0, wait_max_female: 0,
      waits: [], window: 0,
      busy: [0, 0, 0, 0], queue_mean: [0, 0, 0], queue_max: [0, 0, 0],
      servers: servers || [0, 0, 0, 0], stranded: [0, 0]
    };
  }

  function meanMale(s) { return s.stranded[0] ? INF : (s.male ? s.wait_sum_male / s.male : 0); }
  function meanFemale(s) { return s.stranded[1] ? INF : (s.female ? s.wait_sum_female / s.female : 0); }
  function meanAll(s) { return (s.stranded[0] || s.stranded[1]) ? INF : ((s.male + s.female) ? (s.wait_sum_male + s.wait_sum_female) / (s.male + s.female) : 0); }
  function utilisation(s) {
    const out = [0, 0, 0, 0];
    for (let k = 0; k < 4; k++) if (s.servers[k] && s.window > 0) out[k] = s.busy[k] / (s.servers[k] * s.window);
    return out;
  }

  function newRecord(n) {
    return { start: new Float64Array(n), end: new Float64Array(n), server: new Int32Array(n),
      queue: new Int8Array(n).fill(-2), switches: [], queue_log: [] };
  }

  /** One episode.  Mirrors simulate.simulate_run; see there for the event rules. */
  function simulateRun(stream, kind, accIn, par, opts) {
    opts = opts || {};
    const detail = !!opts.detail, record = opts.record || null;
    const changes = opts.changes || [], downtime = opts.downtime || 0;
    const t0 = opts.t0 || 0, censored = opts.unfinished === 'censored';
    const acc = accIn.slice();
    const t = stream.t, female = stream.female, poop = stream.poop, svc = stream.svc;
    const n = t.length, ns = kind.length;
    const sMu = par.s_mu, sMix = par.s_mix, peeStall = par.men_pee_in_stalls, nU = par.n_urinals;
    const servers = [0, 0, 0, 0];
    const slot = new Int32Array(ns);
    for (let j = 0; j < ns; j++) { slot[j] = kind[j] === URINAL ? 0 : acc[j] + 1; servers[slot[j]]++; }
    const stats = newStats(servers);
    if (n === 0) return stats;

    const busy = new Uint8Array(ns), pend = new Int8Array(ns).fill(-1), cur = new Int32Array(ns).fill(-1);
    const idle = [[], [], [], []];
    for (let j = 0; j < ns; j++) idle[slot[j]].push(j);
    const qu = [], qm = [], qw = [];
    const cnt = [0, 0], wsum = [0, 0], wmax = [0, 0];
    const waits = stats.waits, busyT = stats.busy, qmax = stats.queue_max;
    const qlen = [0, 0, 0], qarea = [0, 0, 0];
    let last = 0;
    let live = 0;
    for (let j = 0; j < ns; j++) if (slot[j] === 1 || slot[j] === 3) live++;
    const track = detail || record !== null;

    // binary heap of (time, seq) in parallel arrays; seq keeps ties in insertion order
    const hT = [], hSeq = [], hTyp = [], hJ = [];
    let hn = 0, seq = 0, popT = 0, popTyp = 0, popJ = 0;
    function push(time, typ, j) {
      let i = hn++;
      hT[i] = time; hSeq[i] = ++seq; hTyp[i] = typ; hJ[i] = j;
      while (i > 0) {
        const p = (i - 1) >> 1;
        if (hT[p] < hT[i] || (hT[p] === hT[i] && hSeq[p] < hSeq[i])) break;
        const a = hT[p]; hT[p] = hT[i]; hT[i] = a;
        const b = hSeq[p]; hSeq[p] = hSeq[i]; hSeq[i] = b;
        const c = hTyp[p]; hTyp[p] = hTyp[i]; hTyp[i] = c;
        const d = hJ[p]; hJ[p] = hJ[i]; hJ[i] = d;
        i = p;
      }
    }
    function pop() {
      popT = hT[0]; popTyp = hTyp[0]; popJ = hJ[0];
      hn--;
      hT[0] = hT[hn]; hSeq[0] = hSeq[hn]; hTyp[0] = hTyp[hn]; hJ[0] = hJ[hn];
      let i = 0;
      for (;;) {
        const l = 2 * i + 1, r = l + 1;
        let m = i;
        if (l < hn && (hT[l] < hT[m] || (hT[l] === hT[m] && hSeq[l] < hSeq[m]))) m = l;
        if (r < hn && (hT[r] < hT[m] || (hT[r] === hT[m] && hSeq[r] < hSeq[m]))) m = r;
        if (m === i) break;
        const a = hT[m]; hT[m] = hT[i]; hT[i] = a;
        const b = hSeq[m]; hSeq[m] = hSeq[i]; hSeq[i] = b;
        const c = hTyp[m]; hTyp[m] = hTyp[i]; hTyp[i] = c;
        const d = hJ[m]; hJ[m] = hJ[i]; hJ[i] = d;
        i = m;
      }
    }

    function start(i, j, now) {
      busy[j] = 1;
      cur[j] = i;
      const w = now - t[i] - t0;
      const s = female[i];
      cnt[s]++; wsum[s] += w;
      if (w > wmax[s]) wmax[s] = w;
      if (detail) { waits.push(w); busyT[slot[j]] += svc[i]; }
      if (record) {
        record.start[i] = now; record.server[i] = j;
        if (record.queue[i] === -2) record.queue[i] = -1;
      }
      push(now + svc[i], END, j);
    }
    function qTouch(now) {
      const dt = now - last;
      if (dt > 0) { qarea[0] += qlen[0] * dt; qarea[1] += qlen[1] * dt; qarea[2] += qlen[2] * dt; last = now; }
    }
    function leave(q, now) {
      if (track) {
        qTouch(now);
        qlen[q]--;
        if (record) record.queue_log.push([now, qlen[0], qlen[1], qlen[2]]);
      }
    }
    function join(q, i, now) {
      if (q === 0) qu.push(i); else if (q === 1) qm.push(i); else qw.push(i);
      if (track) {
        qTouch(now);
        qlen[q]++;
        if (qlen[q] > qmax[q]) qmax[q] = qlen[q];
        if (record) { record.queue[i] = q; record.queue_log.push([now, qlen[0], qlen[1], qlen[2]]); }
      }
    }
    function pull(j, now) {
      let i = -1;
      const s = slot[j];
      if (s === 0) {
        if (qu.length) { i = qu.shift(); leave(0, now); }
      } else if (s === 1) {
        if (qm.length) { i = qm.shift(); leave(1, now); }
      } else if (s === 2) {
        if (qw.length) { i = qw.shift(); leave(2, now); }
      } else if (qm.length && qw.length) {
        if (t[qm[0]] <= t[qw[0]]) { i = qm.shift(); leave(1, now); }
        else { i = qw.shift(); leave(2, now); }
      } else if (qm.length) { i = qm.shift(); leave(1, now); }
      else if (qw.length) { i = qw.shift(); leave(2, now); }
      if (i < 0) { busy[j] = 0; idle[s].push(j); }
      else start(i, j, now);
    }
    function switchStall(j, now, a) {
      if ((slot[j] === 1 || slot[j] === 3) !== (a === MALE || a === SHARED)) {
        live += (a === MALE || a === SHARED) ? 1 : -1;
      }
      acc[j] = a;
      slot[j] = a + 1;
      if (record) record.switches.push([now, j, a]);
      if (downtime > 0) { busy[j] = 1; push(now + downtime, UNBLOCK, j); }
      else { busy[j] = 0; pull(j, now); }
    }
    function applyChange(tc, j, a) {
      if (busy[j]) { pend[j] = a; return; }
      idle[slot[j]].splice(idle[slot[j]].indexOf(j), 1);
      switchStall(j, tc, a);
    }

    let ci = 0;
    const nch = changes.length;
    let i = 0, now;
    for (;;) {
      now = i < n ? t[i] + t0 : INF;
      for (;;) {
        if (ci < nch && (hn === 0 || changes[ci][0] <= hT[0])) {
          if (changes[ci][0] > now) break;
          const ch = changes[ci++];
          applyChange(ch[0], ch[1], ch[2]);
          continue;
        }
        if (hn > 0 && hT[0] <= now) {
          pop();
          if (popTyp === UNBLOCK) { pull(popJ, popT); continue; }
          const j = popJ;
          if (record) { record.end[cur[j]] = popT; cur[j] = -1; }
          if (pend[j] >= 0) { const a = pend[j]; pend[j] = -1; switchStall(j, popT, a); }
          else pull(j, popT);
          continue;
        }
        break;
      }
      if (i >= n) break;
      if (female[i]) {
        if (idle[2].length) start(i, idle[2].pop(), now);
        else if (idle[3].length) start(i, idle[3].pop(), now);
        else join(2, i, now);
      } else if (poop[i]) {
        if (idle[1].length) start(i, idle[1].pop(), now);
        else if (idle[3].length) start(i, idle[3].pop(), now);
        else join(1, i, now);
      } else if (idle[0].length) {
        start(i, idle[0].pop(), now);
      } else if (peeStall && (idle[1].length || idle[3].length)) {
        start(i, idle[1].length ? idle[1].pop() : idle[3].pop(), now);
      } else if (!peeStall) {
        join(0, i, now);
      } else {
        // both queues: predict the wait from the people already waiting
        const predU = nU ? (qu.length + 1) * sMu / nU : INF;
        const predM = live ? (qm.length + 1) * sMix / live : INF;
        join(predM < predU ? 1 : 0, i, now);
      }
      i++;
    }

    const end = stream.duration + t0;
    if (track) {
      qTouch(end);
      stats.queue_mean = [qarea[0] / stream.duration, qarea[1] / stream.duration, qarea[2] / stream.duration];
    }
    stats.arrivals = n;
    stats.male = cnt[0];
    stats.female = cnt[1];
    stats.wait_sum_male = wsum[0];
    stats.wait_sum_female = wsum[1];
    stats.wait_max_male = wmax[0];
    stats.wait_max_female = wmax[1];
    stats.window = stream.duration;
    for (const queue of [qu, qm, qw]) {
      for (const k of queue) {
        const s = female[k];
        if (censored) {
          const w = end - t[k] - t0;
          if (s === 0) { stats.male++; stats.wait_sum_male += w; if (w > stats.wait_max_male) stats.wait_max_male = w; }
          else { stats.female++; stats.wait_sum_female += w; if (w > stats.wait_max_female) stats.wait_max_female = w; }
        } else stats.stranded[s]++;
      }
    }
    return stats;
  }

  function simulatePeriod(layout, x, stream, S, detail) {
    const built = buildServers(layout, x);
    return simulateRun(stream, built.kind, built.acc, engineParams(layout, S), { detail: !!detail });
  }

  function tidalSchedule(layout, tide, starts) {
    const first = layout.urinals + layout.male_stalls + layout.female_stalls + layout.shared_stalls;
    let current = tide.length ? tide[0] : 0;
    const changes = [];
    for (let p = 1; p < tide.length; p++) {
      for (let idx = 0; idx < layout.tidal_stalls; idx++) {
        const want = idx < tide[p] ? FEMALE : MALE;
        const has = idx < current ? FEMALE : MALE;
        if (want !== has) changes.push([starts[p], first + idx, want]);
      }
      current = tide[p];
    }
    changes.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    return changes;
  }

  /** Replay a whole day with the periods back to back and the queues carried over. */
  function simulateDay(layout, tide, S, seed) {
    const periods = S.demand.periods, get = streamCache(S, seed);
    const t = [], female = [], poop = [], svc = [], starts = [];
    let clock = 0;
    for (let p = 0; p < periods.length; p++) {
      const s = get(p, 0);
      starts.push(clock);
      for (let i = 0; i < s.t.length; i++) {
        t.push(s.t[i] + clock); female.push(s.female[i]); poop.push(s.poop[i]); svc.push(s.svc[i]);
      }
      clock += periods[p].hours * 3600;
    }
    const day = { t, female, poop, svc, duration: clock };
    const built = buildServers(layout, tide.length ? tide[0] : 0);
    const record = newRecord(t.length);
    const stats = simulateRun(day, built.kind, built.acc, engineParams(layout, S), {
      detail: true, record: record, changes: tidalSchedule(layout, tide, starts), unfinished: 'censored'
    });
    return { record, stats, starts, stream: day, layout, tide: tide.slice() };
  }

  /* -------------------------------------------------------------- optimize.py */

  function floorEps(x) { return Math.floor(x + 1e-9); }

  function code(L) {
    let s = 'U' + L.urinals + ' M' + L.male_stalls + ' W' + L.female_stalls;
    if (L.shared_stalls) s += ' S' + L.shared_stalls;
    if (L.tidal_stalls) s += ' T' + L.tidal_stalls;
    return s;
  }
  function stalls(L) { return L.male_stalls + L.female_stalls + L.shared_stalls + L.tidal_stalls; }
  function cost(L, S) {
    const sp = S.space;
    return L.urinals + sp.stall_per_urinal * (L.male_stalls + L.female_stalls + sp.shared_cost * L.shared_stalls + sp.tidal_cost * L.tidal_stalls);
  }
  function weights(S) {
    const raw = S.demand.periods.map((p) => p.hours * p.rate_per_min);
    const total = raw.reduce((a, b) => a + b, 0);
    return raw.map((r) => r / total);
  }
  function visitors(S) { return S.demand.periods.map((p) => p.hours * p.rate_per_min * 60); }

  /** All maximal layouts, in the same deterministic order as Python. */
  function enumerateLayouts(S) {
    const sp = S.space, P = S.policies, k = sp.stall_per_urinal;
    const allowed = [1];
    if (P.allow_shared) allowed.push(sp.shared_cost);
    if (P.allow_tidal) allowed.push(sp.tidal_cost);
    const cheapest = k * Math.min.apply(null, allowed);
    const sMax = floorEps(sp.budget / cheapest);
    const room = Math.min(1, cheapest);
    const out = [];
    for (let sTotal = 0; sTotal <= sMax; sTotal++) {
      for (let nT = 0; nT <= (P.allow_tidal ? sTotal : 0); nT++) {
        for (let nS = 0; nS <= (P.allow_shared ? sTotal - nT : 0); nS++) {
          const rest = sTotal - nT - nS;
          for (let nM = 0; nM <= rest; nM++) {
            const nW = rest - nM;
            const base = k * (nM + nW + sp.shared_cost * nS + sp.tidal_cost * nT);
            if (base > sp.budget + 1e-9) continue;
            const leftover = sp.budget - base;
            const nU = floorEps(leftover);
            if (leftover - nU + 1e-9 >= room) continue;
            out.push({ urinals: nU, male_stalls: nM, female_stalls: nW, shared_stalls: nS, tidal_stalls: nT });
          }
        }
      }
    }
    return out;
  }

  function screenSet(n, maleStalls, tidalStalls, frac, atLeast, atMost) {
    if (n <= 0) return [];
    const want = Math.min(Math.max(Math.ceil(frac * n), Math.min(n, atLeast)), Math.min(n, atMost));
    const chosen = [];
    const taken = new Set();
    for (let i = 0; i < want; i++) { chosen.push(i); taken.add(i); }
    for (const keys of [maleStalls, tidalStalls]) {
      const seen = new Set();
      for (let i = 0; i < n; i++) {
        if (!seen.has(keys[i])) {
          seen.add(keys[i]);
          if (!taken.has(i)) { taken.add(i); chosen.push(i); }
        }
      }
    }
    return chosen;
  }

  function cmp(a, b) { return a < b ? -1 : (a > b ? 1 : 0); }

  function quantile(sortedWaits, q) {
    if (!sortedWaits.length) return 0;
    const pos = q * (sortedWaits.length - 1);
    const lo = Math.floor(pos), hi = Math.min(lo + 1, sortedWaits.length - 1);
    const frac = pos - lo;
    return sortedWaits[lo] * (1 - frac) + sortedWaits[hi] * frac;
  }

  /** Simulate every period; per period pick the tide with the smallest total wait. */
  function simulateLayout(layout, S, get, B, final) {
    const tail = S.objective.tail_minutes * 60;
    const w = weights(S), periods = S.demand.periods;
    let score = 0, variance = 0;
    const tide = [], stats = [];
    for (let p = 0; p < periods.length; p++) {
      const reps = repsFor(B, get(p, 0).t.length, final);
      const options = layout.tidal_stalls ? null : [0];
      const nOpt = layout.tidal_stalls + 1;
      let bestX = 0, bestTotal = INF, bestRuns = [];
      for (let x = 0; x < nOpt; x++) {
        if (options && !options.includes(x)) continue;
        let total = 0;
        const runs = [];
        for (let r = 0; r < reps; r++) {
          const run = simulatePeriod(layout, x, get(p, r), S, final);
          total += meanAll(run);
          runs.push(run);
        }
        if (total < bestTotal) { bestX = x; bestTotal = total; bestRuns = runs; }
      }
      const meanJ = bestTotal / reps;
      let seJ = 0;
      if (reps > 1) {
        let ss = 0;
        for (const run of bestRuns) { const d = meanAll(run) - meanJ; ss += d * d; }
        seJ = Math.sqrt(ss / (reps - 1) / reps);
      }
      score += w[p] * meanJ;
      variance += (w[p] * seJ) * (w[p] * seJ);
      tide.push(bestX);
      stats.push(periodStats(periods[p], bestX, bestRuns, meanJ, seJ, tail));
    }
    return aggregate(layout, stats, tide, score, Math.sqrt(variance), w, visitors(S), cost(layout, S));
  }

  function repsFor(B, arrivals, final) {
    const cap = final ? B.final_arrivals_per_period : B.arrivals_per_period;
    const reps = final ? B.final_reps : B.reps;
    return Math.max(1, Math.min(reps, Math.floor(cap / Math.max(arrivals, 1))));
  }

  function periodStats(period, x, runs, score, se, tail) {
    if (!runs.length) {
      return { name: period.name, name_en: period.name_en, tidal_to_female: x, arrivals: 0,
        wait_mean_male: 0, wait_mean_female: 0, wait_mean: 0, wait_p95: 0, wait_max: 0, tail_prob: 0,
        queue_mean: [0, 0, 0], queue_max: [0, 0, 0], util: [0, 0, 0, 0], score_se: se };
    }
    const add = (f) => runs.reduce((a, r) => a + f(r), 0);
    const nM = add((r) => r.male), nF = add((r) => r.female), n = nM + nF;
    const sumM = add((r) => r.wait_sum_male), sumF = add((r) => r.wait_sum_female);
    const waits = [];
    for (const r of runs) for (const w of r.waits) waits.push(w);
    waits.sort((a, b) => a - b);
    let nTail = 0, hi = 0;
    for (const w of waits) { if (w > tail) nTail++; if (w > hi) hi = w; }
    const k = runs.length;
    return {
      name: period.name, name_en: period.name_en, tidal_to_female: x,
      arrivals: add((r) => r.arrivals),
      wait_mean_male: nM ? sumM / nM : 0,
      wait_mean_female: nF ? sumF / nF : 0,
      wait_mean: score,
      wait_p95: quantile(waits, 0.95),
      wait_max: hi,
      tail_prob: waits.length ? nTail / waits.length : 0,
      queue_mean: [0, 1, 2].map((q) => add((r) => r.queue_mean[q]) / k),
      queue_max: [0, 1, 2].map((q) => Math.max.apply(null, runs.map((r) => r.queue_max[q]))),
      util: [0, 1, 2, 3].map((c) => add((r) => utilisation(r)[c]) / k),
      score_se: se
    };
  }

  function aggregate(layout, periods, tide, score, se, w, vis, c) {
    const mix = (f) => w.reduce((a, wi, p) => a + wi * f(periods[p]), 0);
    const util = [0, 0, 0, 0];
    w.forEach((wi, p) => { for (let c = 0; c < 4; c++) util[c] += wi * periods[p].util[c]; });
    let waitTotal = 0;
    vis.forEach((n, p) => { waitTotal += n * periods[p].wait_mean; });
    return {
      layout, cost: c, score, se, visitors_per_day: vis.reduce((a, b) => a + b, 0),
      wait_total_seconds: waitTotal, analytic_score: INF, tide: tide.slice(), periods,
      wait_mean_male: mix((p) => p.wait_mean_male), wait_mean_female: mix((p) => p.wait_mean_female),
      wait_mean: mix((p) => p.wait_mean), tail_prob: mix((p) => p.tail_prob), util
    };
  }

  function resultDict(r) {
    return {
      layout: { urinals: r.layout.urinals, male_stalls: r.layout.male_stalls,
        female_stalls: r.layout.female_stalls, shared_stalls: r.layout.shared_stalls,
        tidal_stalls: r.layout.tidal_stalls },
      code: code(r.layout), cost: r.cost, score: r.score, se: r.se,
      visitors_per_day: r.visitors_per_day, wait_total_seconds: r.wait_total_seconds,
      analytic_score: r.analytic_score, tide: r.tide.slice(),
      periods: r.periods.map((p) => Object.assign({}, p, { queue_mean: p.queue_mean.slice(),
        queue_max: p.queue_max.slice(), util: p.util.slice() })),
      wait_mean_male: r.wait_mean_male, wait_mean_female: r.wait_mean_female, wait_mean: r.wait_mean,
      tail_prob: r.tail_prob, util: r.util.slice()
    };
  }

  /** Generator: yields ``{stage, done, total}`` and returns the solution.
   *  Mirrors optimize.solve_steps. */
  function* solveSteps(S, B) {
    validate(S);
    const get = streamCache(S, B.seed);
    const started = Date.now();

    // 1 + 2: enumerate and estimate
    const layouts = enumerateLayouts(S);
    const estimator = new Estimator(S);
    const screened = [];
    for (let i = 0; i < layouts.length; i++) {
      const est = estimator.layout(layouts[i]);
      screened.push([layouts[i], est[0], est[1]]);
      if ((i + 1) % 64 === 0 && i + 1 < layouts.length) {
        yield { stage: 'screen', done: i + 1, total: layouts.length };
      }
    }
    screened.sort((a, b) => cmp(a[1], b[1]));
    const stable = screened.filter((it) => it[1] < INF);
    const nOverloaded = screened.length - stable.length;
    const tradeoff = tradeoffPoints(screened);

    // 3: rough simulation of the estimated survivors
    const picks = screenSet(stable.length, stable.map((it) => it[0].male_stalls),
      stable.map((it) => it[0].tidal_stalls), B.screen_frac, B.screen_min, B.screen_max);
    const pool = picks.map((i) => stable[i]);
    const rough = [];
    const w = weights(S);
    for (let i = 0; i < pool.length; i++) {
      let s = 0;
      for (let p = 0; p < w.length; p++) s += w[p] * meanAll(simulatePeriod(pool[i][0], pool[i][2][p], get(p, 0), S, false));
      rough.push(s);
      if ((i + 1) % 16 === 0 || i + 1 === pool.length) {
        yield { stage: 'rough', done: i + 1, total: pool.length };
      }
    }
    const order = pool.map((_, i) => i).sort((a, b) => cmp(rough[a], rough[b]));

    // 4a: a few replications for the best of them
    const total = Math.min(B.candidates, order.length) + Math.min(B.finalists, order.length);
    const candidates = [];
    for (let i = 0; i < Math.min(B.candidates, order.length); i++) {
      const picked = pool[order[i]];
      const result = simulateLayout(picked[0], S, get, B, false);
      result.analytic_score = picked[1];
      candidates.push(result);
      yield { stage: 'simulate', done: i + 1, total: total };
    }
    candidates.sort((a, b) => cmp(a.score, b.score));

    // 4b: many replications for the finalists
    const ranking = [];
    for (let i = 0; i < Math.min(B.finalists, candidates.length); i++) {
      const result = simulateLayout(candidates[i].layout, S, get, B, true);
      result.analytic_score = candidates[i].analytic_score;
      ranking.push(result);
      yield { stage: 'simulate', done: Math.min(B.candidates, order.length) + i + 1, total: total };
    }
    ranking.sort((a, b) => cmp(a.score, b.score));

    yield { stage: 'done', done: total, total: total };
    return {
      scenario: S, budget: B, best: ranking[0], ranking, candidates, tradeoff,
      n_layouts: layouts.length, n_overloaded: nOverloaded, n_rough: pool.length,
      elapsed: (Date.now() - started) / 1000,
      toDict() {
        return {
          objective: 'total-waiting-time', preset: S.id, best: resultDict(this.best),
          ranking: this.ranking.map(resultDict),
          tradeoff: this.tradeoff.map((p) => ({ stalls: p.stalls, urinals: p.urinals,
            layout: { urinals: p.layout.urinals, male_stalls: p.layout.male_stalls,
              female_stalls: p.layout.female_stalls, shared_stalls: p.layout.shared_stalls,
              tidal_stalls: p.layout.tidal_stalls }, analytic_score: p.analytic_score })),
          counts: { layouts: this.n_layouts, overloaded: this.n_overloaded, rough: this.n_rough,
            candidates: this.candidates.length },
          seed: B.seed
        };
      }
    };
  }

  function tradeoffPoints(screened) {
    const best = new Map();
    for (const it of screened) {
      const s = stalls(it[0]);
      if (!best.has(s)) best.set(s, [it[0], it[1]]);
    }
    return Array.from(best.keys()).sort((a, b) => a - b).map((s) => {
      const pair = best.get(s);
      return { stalls: s, urinals: pair[0].urinals, layout: pair[0], analytic_score: pair[1] };
    });
  }

  function validate(S) {
    const sv = S.service, d = S.demand, sp = S.space;
    ['male_urination', 'female_urination', 'male_defecation', 'female_defecation'].forEach((k) => {
      if (!(sv[k] > 0)) throw new Error('service time ' + k + ' must be > 0');
    });
    if (!(sv.cv > 0)) throw new Error('service time cv must be > 0');
    if (sv.distribution !== 'exponential' && sv.distribution !== 'lognormal') {
      throw new Error("service time distribution must be 'exponential' or 'lognormal'");
    }
    if (!d.periods.length) throw new Error('demand needs at least one period');
    d.periods.forEach((p) => {
      if (!(p.hours > 0)) throw new Error('period ' + p.name + ': hours must be > 0');
      if (!(p.rate_per_min >= 0)) throw new Error('period ' + p.name + ': rate must be >= 0');
      if (!(p.female_share >= 0 && p.female_share <= 1)) {
        throw new Error('period ' + p.name + ': female share must be within [0, 1]');
      }
    });
    if (!d.periods.some((p) => p.rate_per_min > 0)) {
      throw new Error('at least one period must have a positive arrival rate');
    }
    if (!(d.male_defecation_share >= 0 && d.male_defecation_share <= 1) ||
        !(d.female_defecation_share >= 0 && d.female_defecation_share <= 1)) {
      throw new Error('defecation share must be in [0, 1]');
    }
    if (!(sp.stall_per_urinal > 0)) throw new Error('stall/urinal area ratio must be > 0');
    if (!(sp.budget > 0)) throw new Error('area budget must be > 0');
    if (!(sp.shared_cost > 0) || !(sp.tidal_cost > 0)) throw new Error('cost multipliers must be > 0');
    if (!(S.objective.tail_minutes > 0)) throw new Error('tail threshold must be > 0 minutes');
  }

  /** Run the generator to completion (the page uses the generator to stay responsive). */
  function solve(S, B) {
    const steps = solveSteps(S, B);
    for (;;) {
      const next = steps.next();
      if (next.done) return next.value;
    }
  }

  root.LooEngine = {
    INF, MALE, FEMALE, SHARED,
    mulberry32, streamSeed, makeStream, streamCache,
    erlangC, poolWait, relaxation, Estimator, maxStalls,
    engineParams, buildServers, simulateRun, simulatePeriod, tidalSchedule, simulateDay,
    enumerateLayouts, screenSet, simulateLayout, solveSteps, solve, validate,
    code, cost, weights, visitors, meanAll
  };
})(typeof window !== 'undefined' ? window : globalThis);
