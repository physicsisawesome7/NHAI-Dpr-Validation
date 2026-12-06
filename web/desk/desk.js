/* DPR Appraisal Desk — officer workflow over the 8-suite validation engine.
 *
 * Stages: 1 Particulars → 2 Submission & completeness gate → 3 Automated audit
 *         → 4 Officer review (queue · corridor · structures · heatmap) → 5 Decision & observation memo.
 *
 * Live mode talks to src/api/desk.py + the existing /api/validation endpoints.
 * Demo mode replays the verified NH-753B run (web/desk/demo/project-one.json);
 * officer decisions in demo mode live in this browser's localStorage only.
 */
(() => {
  'use strict';

  const BASE = new URL('.', document.currentScript.src).href;
  const DEMO_ID = 'demo-nh753b';
  const DEMO_KEY = 'dpr-desk-demo-v1';

  // ------------------------------------------------------------------ constants
  const SEVS = ['Critical', 'Major', 'Minor', 'Advisory'];
  const SEV_COLOR = { Critical: '#B42318', Major: '#C4430A', Minor: '#D4A20B', Advisory: '#64748B' };
  const SEV_MEANING = {
    Critical: 'Affects approval',
    Major: 'Must be corrected before final DPR',
    Minor: 'Correct in next revision',
    Advisory: 'For officer judgement',
  };
  const STATUS = {
    PENDING_OFFICER_REVIEW: 'Pending review',
    CONFIRMED_BY_OFFICER: 'Confirmed',
    DISMISSED_BY_OFFICER: 'Dismissed',
    REFERRED_TO_EXPERT: 'Referred to expert',
  };
  const SUITES = [
    { id: 'S1', name: 'Scope & code consistency', what: 'Highway number, laning manual and IRC code cited consistently across every volume.' },
    { id: 'S2', name: 'Chainage arithmetic', what: 'Stretch lengths add up to printed totals; KMZ length matches design length.' },
    { id: 'S3', name: 'TCS reconciliation', what: 'Typical cross-section lengths agree across Schedule B, TCS schedule and Cost Estimate.' },
    { id: 'S4', name: 'Structures & spans', what: 'Every bridge, VUP, LVUP, FOB and culvert: count, chainage, span and proposal across Schedule B/C, Cost Estimate, P&P and PATSC PPT.' },
    { id: 'S5', name: 'Alignment vs Schedule-D', what: 'Every curve below 100 km/h is covered by an approved Schedule-D Annexure-II relaxation.' },
    { id: 'S6', name: 'Cost & BOQ integrity', what: 'Broken formulas, RECAP summation, Qty × Rate = Amount, duplicate items.' },
    { id: 'S7', name: 'IRC / MoRTH / NHAI standards', what: 'Shoulders, median, PROW, curve radii, crust layers and circular currency against the standards KB.' },
    { id: 'S8', name: 'Completeness gate', what: '17 mandatory NHAI DPR deliverables present, partial or missing.' },
    { id: 'S9', name: 'Parameter register (AI, verified)', what: 'Gemini extracts length, design speed, lanes, ROW, shoulders, MSA, CBR, cost, structure counts and EIRR from every volume with a verbatim quote; each quote and number is verified against the page before values are compared.' },
  ];
  const DELIVERABLES = [
    ['MAIN_DPR', 'Main DPR / Feasibility Report', /draft\s*dpr|main\s*report|feasibility|dpr\s*report/i, 'MoRTH DPR RFP / SOP'],
    ['SCHEDULE_A', 'Schedule A — Site of Project Highway', /schedule[\s_-]*a\b/i, 'NHAI Model Concession Agreement'],
    ['SCHEDULE_B', 'Schedule B — Development of Project Highway', /schedule[\s_-]*b\b/i, 'NHAI Model Concession Agreement'],
    ['SCHEDULE_C', 'Schedule C — Project Facilities', /schedule[\s_-]*c\b/i, 'NHAI Model Concession Agreement'],
    ['SCHEDULE_D', 'Schedule D — Specifications & Standards', /schedule[\s_-]*d\b/i, 'NHAI Model Concession Agreement'],
    ['COST_BOQ', 'Cost Estimate & Abstract / BOQ', /cost\s*estimate|boq|estimate|recap/i, 'PATSC Cost Estimate checklist'],
    ['PATSC_PPT', 'PATSC Appraisal Presentation', /patsc|\.pptx$/i, 'NHAI PATSC SOP'],
    ['PAVEMENT_REPORT', 'Pavement Design Report', /pavement\s*design/i, 'IRC:37-2018'],
    ['TRAFFIC_REPORT', 'Traffic Survey & Forecast Report', /traffic\s*survey|traffic\s*report/i, 'IRC:SP:19-2020'],
    ['PLAN_PROFILE', 'Plan & Profile Drawings', /plan\s*(&|and)\s*profile/i, 'IRC:SP:19-2020'],
    ['TCS_DRAWINGS', 'Typical Cross Sections (drawings & schedule)', /\btcs\b|typical\s+cross/i, 'IRC:SP:84-2019'],
    ['CURVE_DATA', 'Curve report / alignment KMZ', /curve\s*report|alignment|\.kmz$|\.kml$/i, 'MoRTH alignment approval OM'],
    ['ROAD_FURNITURE', 'Road furniture, signage & marking', /road\s*furniture|signage/i, 'IRC:67-2022 / IRC:119-2015'],
    ['GAD_STRUCTURES', 'Bridge / VUP / culvert / ROB GADs', /\bgad\b|general\s*arrangement|bridge\s*drawing|\brob\b|\brub\b/i, 'NHAI Datalake DPR SOP 7.3.6'],
    ['GEOTECH_REPORT', 'Geotechnical & soil investigation report', /geotech|soil\s*investigation|bore\s*log/i, 'IRC:78-2024'],
    ['HYDROLOGY_REPORT', 'Hydrology & hydraulic design report', /hydrology|hydraulic/i, 'IRC:SP:13-2022 / IRC:5-2024'],
    ['ROAD_SAFETY_AUDIT', 'Stage road safety audit report', /safety\s*audit|\brsa\b/i, 'IRC:SP:88-2019'],
  ];
  const STAGES = [
    ['particulars', 'Particulars', 'Project & DPR stage'],
    ['submission', 'Submission', 'Documents & gate'],
    ['audit', 'Automated audit', '8 validation suites'],
    ['review', 'Officer review', 'Confirm · dismiss · refer'],
    ['decision', 'Decision & memo', 'Observations to consultant'],
  ];
  const STD_RX = /^(IRC|MoRTH|RW\/NH|NHAI|Datalake|MoRT&H|IS[: ])/i;

  // ------------------------------------------------------------------ utils
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtCh = (m) => {
    if (m == null || !isFinite(m)) return '—';
    const km = Math.floor(m / 1000);
    const r = m - km * 1000;
    return `${km}+${String(Math.round(r)).padStart(3, '0')}`;
  };
  const fmtDate = (s) => {
    if (!s) return '—';
    const d = new Date(s);
    return isNaN(d) ? s : d.toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
  };
  const slug = (s) => String(s || '').trim().replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60);
  function toast(msg) {
    const t = $('#toast');
    t.textContent = msg;
    t.hidden = false;
    clearTimeout(toast._t);
    toast._t = setTimeout(() => { t.hidden = true; }, 2600);
  }
  async function api(path, opts = {}) {
    const r = await fetch(path, opts);
    if (!r.ok) {
      let msg = `${r.status}`;
      try { const j = await r.json(); msg = j.detail || msg; } catch { /* ignore */ }
      throw new Error(msg);
    }
    return r.json();
  }
  function shortDoc(name) {
    const n = String(name || '');
    const m = n.match(/schedule[\s_-]*([a-d])\b/i);
    if (m && !/tcs/i.test(n)) return `Sch-${m[1].toUpperCase()}`;
    if (/cost\s*estimate/i.test(n)) return 'Cost Estimate';
    if (/patsc/i.test(n)) return 'PATSC PPT';
    if (/plan\s*(&|and)\s*profile/i.test(n)) return 'Plan & Profile';
    if (/curve\s*report/i.test(n)) return 'Curve Report';
    if (/tcs\s*schedule/i.test(n)) return 'TCS Schedule';
    if (/\btcs\b/i.test(n)) return 'TCS Drawings';
    if (/main\s*report|draft\s*dpr/i.test(n)) return 'Main DPR';
    if (/pavement/i.test(n)) return 'Pavement Rpt';
    if (/traffic/i.test(n)) return 'Traffic Rpt';
    if (/furniture/i.test(n)) return 'Road Furniture';
    if (/\.km[lz]$/i.test(n)) return 'Alignment KMZ';
    if (/uploaded dpr bundle/i.test(n)) return 'DPR bundle';
    return n.length > 26 ? n.slice(0, 24) + '…' : n;
  }
  function locOf(ev) {
    if (!ev) return '';
    const parts = [];
    const p = ev.page_or_sheet;
    if (p !== '' && p != null) {
      const s = String(p).trim();
      if (/^\d+$/.test(s)) parts.push(/\.pptx$/i.test(ev.doc_name) ? `Slide ${s}` : `p. ${s}`);
      else parts.push(/^(slide|p\.)/i.test(s) ? s : `Sheet “${s}”`);
    }
    if (ev.table_id) parts.push(`Table ${ev.table_id}`);
    if (ev.row_idx) parts.push(`Row ${ev.row_idx}`);
    return parts.join(' · ');
  }

  // chainage parsing: "117+585", "126+764.56m", "@ 117585" (design chainage in metres)
  function chainagesIn(text) {
    const s = String(text || '');
    const out = [];
    for (const m of s.matchAll(/(\d{1,3})\+(\d{3}(?:\.\d+)?)/g)) out.push(+m[1] * 1000 + parseFloat(m[2]));
    for (const m of s.matchAll(/@\s*(\d{5,6})(?!\d)/g)) out.push(+m[1]);
    return out;
  }
  function spanOf(text) {
    const m = String(text || '').match(/(\d+)\s*\|?\s*[x×]\s*\|?\s*(\d+(?:\.\d+)?)/i);
    return m ? { n: +m[1], l: +m[2], txt: `${m[1]} × ${(+m[2]).toString()}` } : null;
  }

  // ------------------------------------------------------------------ observation enrichment
  function enrich(rep, docsChecked) {
    const checked = new Set(docsChecked || rep.documents_checked || []);
    for (const c of rep.completeness_matrix || []) {
      c.deliverable_id = c.deliverable_id || c.id;
      c.matched_files = c.matched_files || c.matched_docs || [];
      c.notes = c.notes || c.note || '';
    }
    for (const o of rep.observations || []) {
      o.sev = o.officer_severity || o.severity;
      o.review_status = o.review_status || 'PENDING_OFFICER_REVIEW';
      const sm = String(o.suite || '').match(/Suite\s*(\d)/i);
      o.suiteId = sm ? `S${sm[1]}` : (String(o.obs_id).match(/^S\d/) || ['S?'])[0];
      const a = o.evidence_a || {};
      const b = o.evidence_b || null;
      o.docA = a.doc_name || '';
      o.docB = b ? b.doc_name || '' : '';
      o.bIsStd = !!(b && b.doc_name && (STD_RX.test(b.doc_name) || (!checked.has(b.doc_name) && !/\.(pdf|xlsx|pptx|kmz|kml|docx)$/i.test(b.doc_name))));
      // chainage: S5 intervals from evidence A, structures from evidence/title
      const chA = chainagesIn(a.raw_value);
      const chT = chainagesIn(o.title);
      let ch = null;
      if (/^S5/.test(o.suiteId) || /^S7-CRV/.test(o.obs_id)) {
        if (chA.length >= 2) ch = { from: Math.min(chA[0], chA[1]), to: Math.max(chA[0], chA[1]) };
        else if (chA.length) ch = { from: chA[0], to: chA[0] };
      } else if (chT.length) ch = { from: chT[0], to: chT[0] };
      else if (/^S4/.test(o.suiteId) && chA.length) ch = { from: chA[0], to: chA[0] };
      o.ch = ch;
      // structure
      o.struct = null;
      if (o.suiteId === 'S4') {
        const tm = `${o.title} ${a.raw_value}`.match(/\b(MNB|MJB|VUP|LVUP|SVUP|FOB|ROB|RUB|PUP|CUP|Culvert)\b/);
        let type = tm ? tm[1] : null;
        if (!type && /Minor Bridge/i.test(a.raw_value)) type = 'MNB';
        if (!type && /Major Bridge/i.test(a.raw_value)) type = 'MJB';
        if (type && ch) {
          const items = [];
          for (const ev of [a, b]) {
            if (!ev || !ev.doc_name) continue;
            const c = chainagesIn(ev.raw_value);
            items.push({
              doc: shortDoc(ev.doc_name),
              ch: c.length ? c[0] : null,
              span: spanOf(ev.raw_value),
              absent: /no matching structure/i.test(ev.raw_value),
              ev,
            });
          }
          o.struct = { type, ch: ch.from, items };
        }
      }
    }
    return rep;
  }

  // ------------------------------------------------------------------ store (live API or demo replay)
  const store = {
    live: false,
    async init() {
      try {
        const r = await fetch('/api/desk/health', { cache: 'no-store' });
        this.live = r.ok;
      } catch { this.live = false; }
    },
    demoState() {
      try { return JSON.parse(localStorage.getItem(DEMO_KEY)) || { reviews: {}, meta: {}, log: [] }; } catch { return { reviews: {}, meta: {}, log: [] }; }
    },
    saveDemo(s) { localStorage.setItem(DEMO_KEY, JSON.stringify(s)); },
    async demoReport() {
      if (!this._demo) this._demo = await api(BASE + 'demo/project-one.json');
      return JSON.parse(JSON.stringify(this._demo));
    },
    async projects() {
      const list = [];
      if (this.live) {
        try { list.push(...(await api('/api/desk/projects')).projects); } catch (e) { console.warn(e); }
      }
      try {
        const d = await this.loadDemo();
        list.push({ project_id: DEMO_ID, demo: true, meta: d.meta, summary: summarize(d.report) });
      } catch (e) { console.warn('demo fixture unavailable', e); }
      return list;
    },
    async loadDemo() {
      const rep = await this.demoReport();
      const st = this.demoState();
      for (const o of rep.observations) Object.assign(o, st.reviews[o.obs_id] || {});
      return {
        project_id: DEMO_ID,
        demo: true,
        meta: { ...rep._meta, ...st.meta },
        report: rep,
        files: rep.documents_checked.map((f) => ({ filename: f, status: 'indexed' })),
        revisions: [],
        review_log: st.log.slice().reverse(),
        active_job: null,
      };
    },
    async load(pid) {
      if (pid === DEMO_ID) return this.loadDemo();
      return api(`/api/desk/projects/${encodeURIComponent(pid)}`);
    },
    async review(pid, ids, patch, reviewer) {
      if (pid === DEMO_ID) {
        const st = this.demoState();
        const ts = new Date().toISOString();
        for (const id of ids) {
          const cur = st.reviews[id] || {};
          const after = { ...cur, ...patch, reviewed_by: reviewer, reviewed_at: ts };
          if (patch.officer_severity === '') delete after.officer_severity;
          st.reviews[id] = after;
          st.log.push({ ts, reviewer, obs_id: id, after: { review_status: after.review_status, officer_note: after.officer_note, officer_severity: after.officer_severity } });
        }
        this.saveDemo(st);
        return { ok: true, ts };
      }
      return api(`/api/desk/projects/${encodeURIComponent(pid)}/review`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ obs_ids: ids, reviewer, ...patch }),
      });
    },
    async saveMeta(pid, meta) {
      if (pid === DEMO_ID) {
        const st = this.demoState();
        st.meta = { ...st.meta, ...meta };
        this.saveDemo(st);
        return { project_id: DEMO_ID, meta: st.meta };
      }
      return api(`/api/desk/projects/${encodeURIComponent(pid)}/meta`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(meta),
      });
    },
    async run(pid, files, title) {
      const fd = new FormData();
      fd.append('project_id', pid);
      fd.append('async_job', '1');
      fd.append('document_title', title || '');
      for (const f of files) fd.append('files', f, f.name);
      return api('/api/validation/run', { method: 'POST', body: fd });
    },
    async parameters(pid) {
      if (pid === DEMO_ID) return api(BASE + 'demo/parameter_register.json');
      return api(`/api/desk/projects/${encodeURIComponent(pid)}/parameters`);
    },
    askCodes: (question) => api('/api/desk/standards/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question }) }),
    async llm() {
      if (!this.live) return null;
      try { return await api('/api/desk/llm'); } catch { return null; }
    },
    job: (id) => api(`/api/validation/jobs/${encodeURIComponent(id)}`),
    cancel: (id) => api(`/api/validation/jobs/${encodeURIComponent(id)}/cancel`, { method: 'POST' }),
    revision: (pid, rev) => api(`/api/desk/projects/${encodeURIComponent(pid)}/revisions/${encodeURIComponent(rev)}`),
    deleteProject: (pid) => api(`/api/projects/${encodeURIComponent(pid)}`, { method: 'DELETE' }),
    deleteFile: (pid, filename) => api(`/api/projects/${encodeURIComponent(pid)}/files?filename=${encodeURIComponent(filename)}`, { method: 'DELETE' }),
    books: (pid) => api(`/api/bridge/books?project=${encodeURIComponent(pid)}`),
    async ask({ project, query, bookSlug, image }) {
      const fd = new FormData();
      fd.append('query', query || '');
      fd.append('project', project || '');
      if (bookSlug) fd.append('book_slugs', bookSlug);
      if (image) fd.append('image', image, image.name || 'image.png');
      return api('/api/bridge/chat', { method: 'POST', body: fd });
    },
    lookup(pid, q) { return this.ask({ project: pid, query: q }); },
  };

  function summarize(rep) {
    if (!rep) return null;
    const sev = { Critical: 0, Major: 0, Minor: 0, Advisory: 0 };
    const review = { PENDING_OFFICER_REVIEW: 0, CONFIRMED_BY_OFFICER: 0, DISMISSED_BY_OFFICER: 0, REFERRED_TO_EXPERT: 0 };
    for (const o of rep.observations || []) {
      const s = o.officer_severity || o.severity;
      sev[s] = (sev[s] || 0) + 1;
      const st = o.review_status || 'PENDING_OFFICER_REVIEW';
      review[st] = (review[st] || 0) + 1;
    }
    const comp = rep.completeness_matrix || [];
    return {
      generated_at: rep.generated_at,
      total: (rep.observations || []).length,
      severity: sev,
      review,
      documents: (rep.documents_checked || []).length,
      completeness: {
        present: comp.filter((c) => c.status === 'PRESENT').length,
        partial: comp.filter((c) => c.status === 'PARTIAL').length,
        missing: comp.filter((c) => c.status === 'MISSING').length,
        total: comp.length,
      },
    };
  }

  // Machine indication only; the outcome is the officer's decision on stage 5.
  function readiness(rep) {
    const obs = (rep && rep.observations) || [];
    const live = obs.filter((o) => o.review_status !== 'DISMISSED_BY_OFFICER');
    const crit = live.filter((o) => o.sev === 'Critical');
    const pending = obs.filter((o) => o.review_status === 'PENDING_OFFICER_REVIEW');
    const referred = obs.filter((o) => o.review_status === 'REFERRED_TO_EXPERT');
    const missing = ((rep && rep.completeness_matrix) || []).filter((c) => c.status === 'MISSING');
    const confirmedCrit = crit.filter((o) => o.review_status === 'CONFIRMED_BY_OFFICER');
    const confirmedMajor = live.filter((o) => o.sev === 'Major' && o.review_status === 'CONFIRMED_BY_OFFICER');
    let key = 'clear';
    let label = 'No blocking observations';
    if (crit.length || missing.length) { key = 'block'; label = `${crit.length + missing.length} approval blocker${crit.length + missing.length === 1 ? '' : 's'}`; }
    else if (live.some((o) => o.sev === 'Major')) { key = 'cond'; label = 'Major observations open'; }
    const reviewed = obs.length - pending.length;
    return { key, label, crit, pending, referred, missing, confirmedCrit, confirmedMajor, reviewed, total: obs.length, pct: obs.length ? Math.round((reviewed / obs.length) * 100) : 0 };
  }

  // ------------------------------------------------------------------ app state & routing
  const S = {
    role: localStorage.getItem('dpr-desk-role') || 'Reviewing Officer',
    pid: null,
    proj: null,
    sel: null,
    checked: new Set(),
    f: { sev: '', suite: '', status: '', doc: '', q: '', group: 'suite' },
    lens: 'queue',
    staged: [],
    poll: null,
    corr: null,
  };

  function route() {
    const h = location.hash.replace(/^#\/?/, '');
    const parts = h.split('/').filter(Boolean);
    if (parts[0] === 'p' && parts[1]) return { pid: decodeURIComponent(parts[1]), stage: parts[2] || 'review', extra: parts[3] };
    if (parts[0] === 'new') return { stage: 'new' };
    return { stage: 'home' };
  }
  const go = (pid, stage) => { location.hash = pid ? `#/p/${encodeURIComponent(pid)}/${stage}` : '#/'; };

  async function render() {
    clearInterval(S.poll);
    const r = route();
    const main = $('#main');
    $('#modePill').hidden = false;
    $('#modePill').textContent = store.live ? `LIVE · ${store.llmLabel || 'engine connected'}` : 'DEMO · offline replay';
    $('#chatFab').hidden = !store.live;
    if (!store.live) { $('#chatBox').hidden = true; document.body.classList.remove('chat-docked'); }
    if (r.stage === 'home') { S.pid = null; S.proj = null; renderStepper(null); crumbs([]); return renderHome(main); }
    if (r.stage === 'new') { S.pid = null; S.proj = null; renderStepper(null, 'particulars'); crumbs([['New appraisal']]); return renderParticulars(main, null); }
    if (S.pid !== r.pid || !S.proj) {
      main.innerHTML = '<div class="empty"><div class="spin" style="margin:0 auto 10px"></div>Loading project…</div>';
      try {
        S.proj = await store.load(r.pid);
      } catch (e) {
        main.innerHTML = `<div class="empty">Could not open project “${esc(r.pid)}”: ${esc(e.message)}. <a href="#/">Back to projects</a></div>`;
        return;
      }
      if (S.pid !== r.pid) { S.sel = null; S.checked.clear(); S.corr = null; }
      S.pid = r.pid;
      if (store.live && S.pid !== DEMO_ID && !C.manualProj) {
        C.pid = S.pid;
        C.book = '';
        if (C.open) refreshChatScope();
      }
      if (S.proj.report) enrich(S.proj.report);
    }
    const title = projTitle(S.proj);
    crumbs([[title, `#/p/${encodeURIComponent(S.pid)}/review`], [STAGES.find((s) => s[0] === r.stage)?.[1] || '']]);
    renderStepper(S.proj, r.stage);
    const fn = { particulars: renderParticulars, submission: renderSubmission, audit: renderAudit, review: renderReview, decision: renderDecision }[r.stage];
    (fn || renderReview)(main, S.proj, r.extra);
    main.focus({ preventScroll: true });
  }

  function projTitle(p) {
    const m = (p && p.meta) || {};
    return m.nh_number ? `${m.nh_number}${m.section ? ' · ' + m.section : ''}` : (p ? p.project_id : '');
  }
  function crumbs(items) {
    const el = $('#crumbs');
    el.innerHTML = ['<a href="#/">Projects</a>', ...items.map(([t, href]) => (href ? `<a href="${href}">${esc(t)}</a>` : `<b>${esc(t)}</b>`))].join('<span class="sep">/</span>');
  }
  function stageDone(p, id) {
    if (!p) return false;
    const rep = p.report;
    const rd = rep ? readiness(rep) : null;
    if (id === 'particulars') return !!(p.meta && p.meta.nh_number);
    if (id === 'submission') return (p.files || []).length > 0;
    if (id === 'audit') return !!rep;
    if (id === 'review') return !!rep && rd.pending.length === 0 && rd.total > 0;
    if (id === 'decision') return !!(p.meta && p.meta.decision);
    return false;
  }
  function renderStepper(p, cur) {
    const el = $('#stepper');
    if (!cur) { el.hidden = true; return; }
    el.hidden = false;
    el.innerHTML = STAGES.map(([id, t, sub], i) => {
      const href = p ? `#/p/${encodeURIComponent(p.project_id)}/${id}` : (id === 'particulars' ? '#/new' : null);
      const cls = `step ${id === cur ? 'cur' : ''} ${stageDone(p, id) ? 'done' : ''}`;
      const inner = `<span class="n">${stageDone(p, id) && id !== cur ? '✓' : i + 1}</span><span class="t"><b>${t}</b><small>${sub}</small></span>`;
      return href ? `<a class="${cls}" href="${href}" ${id === cur ? 'aria-current="step"' : ''}>${inner}</a>` : `<span class="${cls}" aria-disabled="true">${inner}</span>`;
    }).join('');
  }

  // ------------------------------------------------------------------ HOME / portfolio
  async function renderHome(main) {
    main.innerHTML = '<div class="empty"><div class="spin" style="margin:0 auto 10px"></div>Loading appraisals…</div>';
    const list = await store.projects();
    const tot = { obs: 0, crit: 0, pend: 0, proj: list.length };
    for (const p of list) {
      if (!p.summary) continue;
      tot.obs += p.summary.total;
      tot.crit += p.summary.severity.Critical || 0;
      tot.pend += p.summary.review.PENDING_OFFICER_REVIEW || 0;
    }
    main.innerHTML = `
      <section class="hero">
        <div class="lead">
          <div class="eyebrow" style="color:#A9B4CA">NHAI · DPR appraisal</div>
          <h1>Every observation traced to its page, its value and the clause it fails.</h1>
          <p>The desk reads the whole DPR — reports, schedules, drawings, BOQ and cost estimate — runs eight deterministic validation suites plus a Gemini parameter register whose every value is checked verbatim against its page,
          and hands the officer a queue of evidence-linked findings to confirm, dismiss or refer. Nothing reaches the consultant without an officer’s decision.</p>
          <div class="row">
            ${store.live ? '<a class="btn amber" href="#/new">+ New DPR appraisal</a>' : ''}
            <a class="btn ${store.live ? 'ghost' : 'amber'}" href="#/p/${DEMO_ID}/review" style="${store.live ? 'color:#fff;border-color:#4A5B7E' : ''}">Open NH-753B sample run</a>
          </div>
        </div>
        <div class="card pad">
          <div class="eyebrow" style="margin-bottom:10px">How the desk works</div>
          <ul class="principles">
            <li><span class="ic">1</span><span><b>Gate first.</b> 17 mandatory deliverables are checked before technical appraisal starts.</span></li>
            <li><span class="ic">2</span><span><b>Deterministic checks.</b> Arithmetic, chainages, spans and code clauses are computed, not generated. Model output is used only where its quote is found in the source.</span></li>
            <li><span class="ic">3</span><span><b>Evidence chain.</b> Document → page/sheet/row → extracted value → requirement → delta → action.</span></li>
            <li><span class="ic">4</span><span><b>Officer decides.</b> Machine findings stay marked until confirmed, dismissed or referred; every decision is logged.</span></li>
            <li><span class="ic">5</span><span><b>Revision aware.</b> A resubmission is compared with the last run: resolved, persisting, new.</span></li>
          </ul>
        </div>
      </section>
      <div class="grid g4" style="margin-bottom:16px">
        ${kpi(tot.proj, 'DPR appraisals on the desk')}
        ${kpi(tot.obs, 'Machine observations raised')}
        ${kpi(tot.crit, 'Critical (affecting approval)', 'var(--crit)')}
        ${kpi(tot.pend, 'Awaiting officer decision', 'var(--amber-ink)')}
      </div>
      <div class="card">
        <div class="card-h"><h2>Appraisals</h2><span class="grow"></span>${store.live ? '' : '<span class="muted" style="font-size:12px">Engine offline — showing the bundled sample run. Start the FastAPI server to appraise new DPRs.</span>'}</div>
        <table class="ptable">
          <thead><tr><th>Project</th><th>Stage / revision</th><th>Observations by severity</th><th>Completeness</th><th>Officer review</th><th>Machine indication</th><th></th></tr></thead>
          <tbody>${list.map(projRow).join('') || '<tr><td colspan="7" class="empty">No projects yet.</td></tr>'}</tbody>
        </table>
      </div>`;
    $$('tr.click', main).forEach((tr) => tr.addEventListener('click', (e) => {
      if (e.target.closest('button')) return;
      go(tr.dataset.pid, tr.dataset.stage);
    }));
    $$('[data-del-proj]', main).forEach((b) => b.addEventListener('click', (e) => {
      e.stopPropagation();
      const pid = b.dataset.delProj;
      const item = list.find((x) => x.project_id === pid);
      confirmDeleteProject(pid, item?.meta?.nh_number || pid, b, render);
    }));
  }
  async function confirmDeleteProject(pid, label, btn, onDone) {
    if (!confirm(`Delete "${label}" (${pid}) along with all uploaded files, reports, and Qdrant index? This cannot be undone.`)) return;
    btn.disabled = true;
    try {
      await store.deleteProject(pid);
      if (S.pid === pid) { S.pid = null; S.proj = null; }
      if (C.pid === pid) { C.pid = ''; C.book = ''; C.manualProj = false; }
      if (C.open) refreshChatScope();
      toast(`Deleted ${pid}`);
      onDone();
    } catch (err) {
      toast('Delete failed: ' + err.message);
      btn.disabled = false;
    }
  }
  function kpi(v, l, color) {
    return `<div class="card kpi"><div class="v" style="${color ? 'color:' + color : ''}">${esc(v)}</div><div class="l">${esc(l)}</div></div>`;
  }
  function projRow(p) {
    const m = p.meta || {};
    const s = p.summary;
    const job = p.active_job && p.active_job.status === 'running';
    let ind = '<span class="verdict none">NOT AUDITED</span>';
    let stage = 'submission';
    if (job) { ind = '<span class="verdict none">AUDIT RUNNING</span>'; stage = 'audit'; }
    else if (s) {
      stage = 'review';
      const crit = s.severity.Critical || 0;
      ind = crit || s.completeness.missing ? `<span class="verdict block">${crit + s.completeness.missing} BLOCKERS</span>` : (s.severity.Major ? '<span class="verdict cond">CONDITIONAL</span>' : '<span class="verdict clear">CLEAR</span>');
    }
    const bar = s ? `<div class="minibar" title="${SEVS.map((k) => `${k}: ${s.severity[k] || 0}`).join(' · ')}">${SEVS.map((k) => `<i style="width:${((s.severity[k] || 0) / Math.max(1, s.total)) * 100}%;background:${SEV_COLOR[k]}"></i>`).join('')}</div><div class="mono muted" style="margin-top:3px">${s.total} total · ${s.severity.Critical || 0} critical</div>` : '<span class="muted">—</span>';
    const rv = s ? (() => { const done = s.total - (s.review.PENDING_OFFICER_REVIEW || 0); const pct = s.total ? Math.round((done / s.total) * 100) : 0; return `<div class="minibar"><i style="width:${pct}%;background:var(--ok)"></i></div><div class="mono muted" style="margin-top:3px">${done}/${s.total} decided (${pct}%)</div>`; })() : '—';
    const comp = s && s.completeness.total ? `<span class="mono">${s.completeness.present}/${s.completeness.total}</span> <span class="muted">present</span>${s.completeness.missing ? ` · <span style="color:var(--crit)">${s.completeness.missing} missing</span>` : ''}` : '—';
    return `<tr class="click" data-pid="${esc(p.project_id)}" data-stage="${stage}" tabindex="0">
      <td><b>${esc(m.nh_number || p.project_id)}</b>${p.demo ? ' <span class="tag">sample</span>' : ''}<div class="muted" style="font-size:12px">${esc(m.section || '')}${m.length_km ? ` · ${esc(m.length_km)} km` : ''}</div></td>
      <td>${esc(m.stage || '—')}${m.revision ? ` <span class="tag">${esc(m.revision)}</span>` : ''}<div class="muted" style="font-size:12px">${esc(m.mode || '')}${m.lanes ? ' · ' + esc(m.lanes) : ''}</div></td>
      <td>${bar}</td><td>${comp}</td><td>${rv}</td><td>${ind}</td>
      <td class="p-del">${store.live && !p.demo ? `<button type="button" class="btn sm ghost danger" data-del-proj="${esc(p.project_id)}" title="Delete project and vector index">Delete</button>` : ''}</td></tr>`;
  }

  // ------------------------------------------------------------------ 1. PARTICULARS
  function renderParticulars(main, p) {
    const m = (p && p.meta) || {};
    const isNew = !p;
    const val = (k, d = '') => esc(m[k] ?? d);
    const opt = (k, arr) => arr.map((o) => `<option ${m[k] === o ? 'selected' : ''}>${esc(o)}</option>`).join('');
    main.innerHTML = `
      <div class="page-head"><div><div class="eyebrow">Stage 1</div><h1>${isNew ? 'Register a DPR for appraisal' : 'Project particulars'}</h1>
      <p>These particulars scope the checks: the NH number drives the foreign-identifier check (Suite 1), the laning configuration selects the IRC manual (IRC:SP:84 / SP:73 / SP:87), and the DPR stage and revision label the observation memo.</p></div></div>
      ${p && p.demo ? '<div class="banner info">Sample project: particulars are pre-filled from the NH-753B DPR cover and can be edited for the demo (kept in this browser).</div>' : ''}
      <form class="card pad" id="pForm">
        <div class="form-grid">
          <label class="f">NH number *<input type="text" name="nh_number" required value="${val('nh_number')}" placeholder="NH-753B"></label>
          <label class="f span2">Section / package<input type="text" name="section" value="${val('section')}" placeholder="Netrang – Dediapada – Sagbara – GJ/MH Border"></label>
          <label class="f">State<input type="text" name="state" value="${val('state')}"></label>
          <label class="f">Design length (km)<input type="number" step="0.001" name="length_km" value="${val('length_km')}"></label>
          <label class="f">Laning<select name="lanes">${opt('lanes', ['2-lane with paved shoulder', '2-lane to 4-lane', '4-lane', '4-lane to 6-lane', '6-lane', 'Expressway (access-controlled)'])}</select></label>
          <label class="f">Mode of implementation<select name="mode">${opt('mode', ['HAM', 'EPC', 'BOT (Toll)', 'Item rate'])}</select></label>
          <label class="f">DPR stage<select name="stage">${opt('stage', ['Feasibility', 'Draft DPR', 'Final DPR', 'PATSC submission', 'Revised after PATSC'])}</select></label>
          <label class="f">Revision<input type="text" name="revision" value="${val('revision', 'R0')}" placeholder="R0"></label>
          <label class="f">DPR consultant<input type="text" name="consultant" value="${val('consultant')}"></label>
          <label class="f">PIU<input type="text" name="piu" value="${val('piu')}"></label>
          <label class="f">Regional Office<input type="text" name="ro" value="${val('ro')}"></label>
          <label class="f span3">Notes for reviewers<textarea name="notes" placeholder="Scope notes, sanctioned deviations, earlier PATSC directions…">${val('notes')}</textarea></label>
        </div>
        <div class="row" style="margin-top:14px">
          ${!isNew && store.live && !p.demo ? '<button class="btn ghost danger" type="button" id="delProjBtn">Delete project</button>' : ''}
          <span class="grow"></span>
          <button class="btn pri" type="submit">${isNew ? 'Create & continue to submission →' : 'Save particulars'}</button></div>
      </form>`;
    const delProjBtn = $('#delProjBtn');
    if (delProjBtn) delProjBtn.addEventListener('click', () => {
      confirmDeleteProject(p.project_id, m.nh_number || p.project_id, delProjBtn, () => { location.hash = '#/'; });
    });
    $('#pForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const fd = Object.fromEntries(new FormData(e.target).entries());
      if (fd.length_km) fd.length_km = +fd.length_km;
      if (isNew && !store.live) { toast('Start the backend to register new projects.'); return; }
      const pid = isNew ? slug(`${fd.nh_number}-${fd.section || ''}`.slice(0, 40)) || slug(fd.nh_number) : p.project_id;
      try {
        const r = await store.saveMeta(pid, fd);
        if (S.proj && S.pid === pid) S.proj.meta = r.meta;
        toast('Particulars saved');
        if (isNew) { S.pid = null; go(r.project_id, 'submission'); } else renderStepper(S.proj, 'particulars');
      } catch (err) { toast('Save failed: ' + err.message); }
    });
  }

  // ------------------------------------------------------------------ 2. SUBMISSION & GATE
  function classify(names) {
    return DELIVERABLES.map(([id, label, rx, ref]) => ({ id, label, ref, files: names.filter((n) => rx.test(n)) }));
  }
  function renderSubmission(main, p) {
    const existing = (p.files || []).map((f) => f.filename);
    const rep = p.report;
    const engine = new Map(((rep && rep.completeness_matrix) || []).map((c) => [c.deliverable_id || c.id, c]));
    const draw = () => {
      const names = [...existing, ...S.staged.map((f) => f.name)];
      const cls = classify(names);
      const have = cls.filter((c) => c.files.length || engine.get(c.id)?.status === 'PRESENT').length;
      const missing = cls.filter((c) => !c.files.length && engine.get(c.id)?.status !== 'PRESENT' && engine.get(c.id)?.status !== 'PARTIAL');
      $('#gateSum').innerHTML = `<b style="font-size:22px">${have}/17</b> <span class="muted">deliverables identified</span>${missing.length ? ` · <span style="color:var(--crit);font-weight:600">${missing.length} missing</span>` : ' · <span style="color:var(--ok);font-weight:600">gate passed</span>'}`;
      $('#slots').innerHTML = cls.map((c) => {
        const eng = engine.get(c.id);
        const st = eng ? eng.status : (c.files.length ? 'PRESENT' : 'MISSING');
        const k = st === 'PRESENT' || c.files.length ? 'have' : st === 'PARTIAL' ? 'partial' : 'miss';
        const files = c.files.length ? c.files : (eng && eng.matched_files) || [];
        return `<div class="slot ${k}"><span class="dot">${k === 'have' ? '✓' : k === 'partial' ? '~' : ''}</span><div>
          <div class="nm">${esc(c.label)}</div>
          <div class="fl">${files.length ? files.map(esc).join('<br>') : (k === 'partial' ? esc(eng.notes || 'Referenced only') : 'Not submitted')}</div>
          <div class="ref">${esc(c.ref)}${eng ? ` · engine: ${esc(eng.status)}` : ''}</div></div></div>`;
      }).join('');
      $('#staged').innerHTML = S.staged.length ? S.staged.map((f, i) => {
        const hit = DELIVERABLES.find(([, , rx]) => rx.test(f.name));
        return `<li><span class="fn">${esc(f.name)} <span class="muted mono">${(f.size / 1048576).toFixed(1)} MB</span></span><span class="tag">${esc(hit ? hit[1] : 'Unclassified — indexed for search')}</span><button class="btn sm ghost" data-rm="${i}" aria-label="Remove ${esc(f.name)}">Remove</button></li>`;
      }).join('') : '<li class="muted">No files staged.</li>';
      $$('[data-rm]').forEach((b) => b.addEventListener('click', () => { S.staged.splice(+b.dataset.rm, 1); draw(); }));
      $('#runBtn').disabled = !store.live || p.demo || (!S.staged.length && !existing.length);
      $('#runBtn').textContent = S.staged.length ? `Upload ${S.staged.length} file(s) & run audit →` : 'Re-run audit on submitted documents →';
    };
    main.innerHTML = `
      <div class="page-head"><div><div class="eyebrow">Stage 2</div><h1>Submission & completeness gate</h1>
      <p>Drop the DPR bundle. Each file is matched to an NHAI deliverable as it is staged, so missing volumes (geotechnical, hydrology, road safety audit, GADs) are visible <i>before</i> any technical appraisal starts. Supported: PDF, XLSX/XLSM, DOCX, PPTX, KMZ/KML, CSV, images (convert legacy .xls to .xlsx).</p></div></div>
      ${p.demo ? '<div class="banner info">Sample project: the 15 NH-753B documents below were ingested by the engine. Uploading needs the live backend.</div>' : ''}
      <div class="grid" style="grid-template-columns:minmax(0,1fr) minmax(0,1.25fr);align-items:start">
        <div class="grid">
          <div class="drop card" id="drop" tabindex="0" role="button" aria-label="Add DPR files">
            <b>Drop DPR files here</b><span class="muted">or <u>browse</u> — reports, schedules, BOQ, drawings, KMZ, PATSC PPT</span>
            <input type="file" id="fileIn" multiple hidden accept=".pdf,.xlsx,.xlsm,.pptx,.kmz,.kml,.csv,.png,.jpg,.jpeg,.docx">
          </div>
          <div class="card"><div class="card-h"><h3>Staged for upload</h3></div><div class="card-b"><ul class="filelist" id="staged"></ul></div></div>
          <div class="card"><div class="card-h"><h3>Already in this project</h3><span class="grow"></span><span class="mono muted">${existing.length} file(s)</span></div>
            <div class="card-b"><ul class="filelist">${(p.files || []).map((f) => `<li><span class="fn">${esc(f.filename)}</span><span class="row" style="gap:6px"><span class="tag">${esc(f.status)}</span>${f.chunks_count != null ? `<span class="mono muted">${esc(f.chunks_count)} chunks</span>` : ''}</span>${store.live && !p.demo ? `<button type="button" class="btn sm ghost danger" data-del-file="${esc(f.filename)}" aria-label="Delete ${esc(f.filename)}">Delete</button>` : ''}</li>`).join('') || '<li class="muted">None yet.</li>'}</ul></div></div>
          <div class="row"><span class="grow"></span><button class="btn pri" id="runBtn">Run audit →</button></div>
        </div>
        <div class="card"><div class="card-h"><h3>Completeness gate — 17 mandatory deliverables</h3><span class="grow"></span><span id="gateSum"></span></div>
          <div class="card-b"><div class="slots" id="slots"></div>
          <p class="muted" style="font-size:12px;margin:10px 0 0">Pre-check by file name. After the audit, Suite 8 confirms each deliverable from extracted section headers as well, and turns gaps into observations.</p></div></div>
      </div>`;
    const drop = $('#drop');
    const fin = $('#fileIn');
    const add = (files) => {
      const badXls = [];
      for (const f of files) {
        if (/\.xls$/i.test(f.name)) { badXls.push(f.name); continue; }
        if (!S.staged.some((x) => x.name === f.name)) S.staged.push(f);
      }
      if (badXls.length) toast(`Legacy .xls is not supported — convert to .xlsx first (${badXls.join(', ')})`);
      draw();
    };
    drop.addEventListener('click', () => fin.click());
    drop.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fin.click(); } });
    fin.addEventListener('change', () => { add(fin.files); fin.value = ''; });
    $$('[data-del-file]', main).forEach((b) => b.addEventListener('click', async () => {
      const fname = b.dataset.delFile;
      if (!confirm(`Delete "${fname}" from project ${p.project_id}? This removes the file, extracted data, and Qdrant index entries.`)) return;
      b.disabled = true;
      try {
        await store.deleteFile(p.project_id, fname);
        S.proj = null;
        if (C.open && C.pid === p.project_id) loadChatDocs(C.pid);
        toast(`Deleted ${fname}`);
        render();
      } catch (err) {
        toast('Delete failed: ' + err.message);
        b.disabled = false;
      }
    }));
    ['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
    ['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
    drop.addEventListener('drop', (e) => add(e.dataTransfer.files));
    $('#runBtn').addEventListener('click', async () => {
      $('#runBtn').disabled = true;
      try {
        const r = await store.run(p.project_id, S.staged, `${projTitle(p)} — ${p.meta?.revision || ''}`);
        S.staged = [];
        S.jobId = r.job_id;
        S.proj = null;
        go(p.project_id, 'audit');
      } catch (e) { toast('Could not start: ' + e.message); $('#runBtn').disabled = false; }
    });
    draw();
  }

  // ------------------------------------------------------------------ 3. AUTOMATED AUDIT
  function renderAudit(main, p) {
    const job = p.active_job;
    const running = job && job.status === 'running';
    const rep = p.report;
    const counts = {};
    for (const o of (rep && rep.observations) || []) {
      counts[o.suiteId] = counts[o.suiteId] || { n: 0, sev: { Critical: 0, Major: 0, Minor: 0, Advisory: 0 } };
      counts[o.suiteId].n++;
      counts[o.suiteId].sev[o.sev]++;
    }
    main.innerHTML = `
      <div class="page-head"><div><div class="eyebrow">Stage 3</div><h1>Automated audit</h1>
      <p>Extraction (Docling tables, vector-CAD data bands, Excel streaming, PPTX, KMZ) feeds canonical schedules; eight suites then compare them with each other and with the IRC / MoRTH / NHAI standards knowledge base.</p></div>
      <span class="grow"></span>${rep ? `<a class="btn pri" href="#/p/${encodeURIComponent(p.project_id)}/review">Start officer review →</a>` : ''}</div>
      <div id="jobBox"></div><div id="aiBox"></div>
      ${rep ? `<div class="card pad" style="margin-bottom:14px"><div class="row"><b>Last run</b><span class="mono muted">${esc(fmtDate(rep.generated_at))}</span><span class="tag">${(rep.documents_checked || []).length} documents</span><span class="tag">${rep.observations.length} observations</span>${(p.revisions || []).length ? `<span class="tag">${p.revisions.length} earlier run(s) archived</span>` : ''}</div></div>` : ''}
      <div class="grid g4">${SUITES.map((s) => {
        const c = counts[s.id];
        const clean = rep && !c;
        return `<a class="card pad" style="text-decoration:none;color:inherit" href="#/p/${encodeURIComponent(p.project_id)}/review" data-suite="${s.id}">
          <div class="row"><span class="tag">${s.id}</span><h3>${esc(s.name)}</h3></div>
          <p class="muted" style="font-size:12.5px;margin:6px 0 10px">${esc(s.what)}</p>
          ${c ? `<div class="row">${SEVS.filter((k) => c.sev[k]).map((k) => `<span class="sev ${k}">${c.sev[k]} ${k}</span>`).join('')}</div>` : clean ? '<span class="st CONFIRMED_BY_OFFICER">✓ No discrepancies</span>' : '<span class="muted">—</span>'}
        </a>`;
      }).join('')}</div>`;
    $$('[data-suite]', main).forEach((a) => a.addEventListener('click', () => { S.f = { ...S.f, suite: a.dataset.suite, sev: '', status: '' }; S.lens = 'queue'; }));
    if (running || S.jobId) pollJob(p, job ? job.job_id : S.jobId);
    store.llm().then((st) => {
      if (!st || !$('#aiBox')) return;
      const kb = st.standards_kb || {};
      const sm = st.summary || {};
      $('#aiBox').innerHTML = `<div class="card pad" style="margin-bottom:14px"><div class="row"><b>AI layer</b>
        <span class="tag">${esc(st.provider === 'vertex' ? 'Gemini on Vertex AI · ' + (st.auth || 'ADC') : st.provider)}</span>
        ${(st.models || []).map((m) => `<span class="tag">${esc(m)}</span>`).join('')}
        <span class="tag">Standards KB: ${esc(kb.ok ? `${kb.mode || 'remote'} · ${kb.points_count} clauses` : 'offline')}</span>
        ${sm.live_calls != null ? `<span class="tag">${sm.live_calls} live calls · ${sm.cache_hits} cached · ${sm.tokens_in + sm.tokens_out} tokens · ${sm.mean_latency_ms} ms avg</span>` : ''}</div>
        <p class="muted" style="margin:6px 0 0;font-size:12.5px">AI is used for extraction (figures, parameters) and for two cross-checks; every model statement must quote the page it relies on and is discarded if the quote or its numbers are not found there. Responses are cached, so a re-run is reproducible.</p></div>`;
    });
  }
  function pollJob(p, id) {
    const box = $('#jobBox');
    const tick = async () => {
      let j;
      try { j = await store.job(id); } catch { clearInterval(S.poll); return; }
      const done = j.completed_files || [];
      const queued = j.queued_files || [];
      const pct = j.files_total ? Math.round(((j.files_done || 0) / j.files_total) * 100) : (j.status === 'done' ? 100 : 50);
      box.innerHTML = `<div class="card" style="margin-bottom:14px"><div class="card-h">${j.status === 'running' ? '<span class="spin"></span>' : ''}<h3>${esc(j.stage || j.status)}</h3><span class="grow"></span>
        ${j.status === 'running' ? '<button class="btn sm" id="stopJob">Stop after current file</button>' : ''}</div>
        <div class="card-b"><div class="minibar" style="width:100%;height:6px"><i style="width:${pct}%;background:var(--amber)"></i></div>
        <div class="pipe" style="margin-top:10px">
          ${done.map((f) => `<div class="pipe-row"><span style="color:var(--ok)">✓</span><span>${esc(f)}</span><span class="tag">indexed</span></div>`).join('')}
          ${j.current_file ? `<div class="pipe-row"><span class="spin"></span><span>${esc(j.current_file)}</span><span class="tag">extracting</span></div>` : ''}
          ${queued.filter((f) => f !== j.current_file).map((f) => `<div class="pipe-row"><span class="muted">○</span><span class="muted">${esc(f)}</span><span class="tag">queued</span></div>`).join('')}
        </div>
        ${(j.warnings || []).length ? `<div class="banner" style="margin-top:10px">${j.warnings.map(esc).join('<br>')}</div>` : ''}
        ${j.error ? `<div class="banner" style="margin-top:10px">${esc(j.error)}</div>` : ''}
        ${j.carried_forward ? `<div class="banner info" style="margin-top:10px">${j.carried_forward} officer decision(s) carried forward from the previous run.</div>` : ''}</div></div>`;
      const stop = $('#stopJob');
      if (stop) stop.onclick = async () => { await store.cancel(id); toast('Stop requested'); };
      if (j.status !== 'running') {
        clearInterval(S.poll);
        S.jobId = null;
        if (j.status === 'done') { toast('Audit complete'); S.proj = null; render(); }
      }
    };
    tick();
    S.poll = setInterval(tick, 2000);
  }

  // ------------------------------------------------------------------ 4. OFFICER REVIEW
  function filtered(rep) {
    const f = S.f;
    const q = f.q.trim().toLowerCase();
    return rep.observations.filter((o) =>
      (!f.sev || o.sev === f.sev) &&
      (!f.suite || o.suiteId === f.suite) &&
      (!f.status || o.review_status === f.status) &&
      (!f.doc || shortDoc(o.docA) === f.doc || shortDoc(o.docB) === f.doc) &&
      (!q || `${o.obs_id} ${o.title} ${o.description} ${o.evidence_a?.raw_value} ${o.evidence_b?.raw_value} ${o.suggested_action}`.toLowerCase().includes(q)));
  }
  function gaugeSvg(pct) {
    const r = 22;
    const c = 2 * Math.PI * r;
    return `<svg width="56" height="56" viewBox="0 0 56 56" aria-hidden="true"><circle cx="28" cy="28" r="${r}" fill="none" stroke="#ECEAE2" stroke-width="7"/>
      <circle cx="28" cy="28" r="${r}" fill="none" stroke="#0F766E" stroke-width="7" stroke-dasharray="${(c * pct) / 100} ${c}" transform="rotate(-90 28 28)" stroke-linecap="round"/>
      <text x="28" y="32" text-anchor="middle" font-family="IBM Plex Mono" font-size="12" font-weight="600" fill="#13203A">${pct}%</text></svg>`;
  }
  function renderReview(main, p) {
    const rep = p.report;
    if (!rep) {
      main.innerHTML = `<div class="empty">No audit has run for this project yet. <a href="#/p/${encodeURIComponent(p.project_id)}/submission">Go to submission →</a></div>`;
      return;
    }
    if (S.role === 'Domain Expert' && !S._roleApplied) { S.f.status = 'REFERRED_TO_EXPERT'; S._roleApplied = true; }
    const rd = readiness(rep);
    const sevCount = (k) => rep.observations.filter((o) => o.sev === k).length;
    main.innerHTML = `
      ${p.demo ? '<div class="banner info">Sample run replayed from the verified NH-753B audit (15 documents, 1,511 chunks, 502 tables). Your decisions are kept in this browser only.</div>' : ''}
      <div class="rv-head">
        <div class="card gauge">${gaugeSvg(rd.pct)}<div><div class="v">${rd.reviewed}/${rd.total}</div><div class="l">decided by officer</div></div></div>
        ${SEVS.map((k) => `<button class="card kpi click ${S.f.sev === k ? 'sel' : ''}" data-sev="${k}" style="text-align:left" aria-pressed="${S.f.sev === k}">
          <div class="v" style="color:${SEV_COLOR[k]}">${sevCount(k)}</div><div class="l">${k} · ${SEV_MEANING[k]}</div></button>`).join('')}
        <div class="card kpi"><div class="row"><span class="verdict ${rd.key}">${esc(rd.label)}</span></div>
          <div class="l" style="margin-top:6px">${rd.crit.length} critical not dismissed · ${rd.missing.length} deliverable(s) missing · ${rd.referred.length} with experts</div>
          <a class="btn sm" style="margin-top:8px" href="#/p/${encodeURIComponent(p.project_id)}/decision">Decision & memo →</a></div>
      </div>
      <div class="lenses no-print">
        <div class="seg" role="group" aria-label="Lens">
          ${[['queue', 'Review queue'], ['corridor', 'Corridor lens'], ['structures', 'Structure matrix'], ['params', 'Parameter register'], ['codes', 'Ask the codes'], ['heatmap', 'Document heatmap'], ['completeness', 'Completeness']].map(([k, t]) => `<button data-lens="${k}" aria-pressed="${S.lens === k}">${t}</button>`).join('')}
        </div>
        <span class="grow"></span>
        <span class="ai-flag" title="Every finding is machine-generated and needs an officer decision before it reaches the consultant">⚑ Machine-generated findings — officer decision required</span>
      </div>
      <div id="lens"></div>`;
    $$('[data-sev]', main).forEach((b) => b.addEventListener('click', () => { S.f.sev = S.f.sev === b.dataset.sev ? '' : b.dataset.sev; S.lens = 'queue'; renderReview(main, p); }));
    $$('[data-lens]', main).forEach((b) => b.addEventListener('click', () => { S.lens = b.dataset.lens; renderReview(main, p); }));
    const lens = $('#lens');
    ({ queue: lensQueue, corridor: lensCorridor, structures: lensStructures, params: lensParams, codes: lensCodes, heatmap: lensHeatmap, completeness: lensCompleteness }[S.lens] || lensQueue)(lens, p);
  }

  function lensQueue(el, p) {
    const rep = p.report;
    const docs = [...new Set(rep.observations.flatMap((o) => [shortDoc(o.docA), o.docB && !o.bIsStd ? shortDoc(o.docB) : null]).filter(Boolean))].sort();
    const suitesPresent = SUITES.filter((s) => rep.observations.some((o) => o.suiteId === s.id));
    el.innerHTML = `<div class="wb">
      <div class="card qpanel">
        <div class="qtools">
          <input type="search" id="qSearch" placeholder="Search findings, values, chainage…  ( / )" value="${esc(S.f.q)}" aria-label="Search findings">
          <div class="row">
            <select id="fSuite" aria-label="Suite"><option value="">All suites</option>${suitesPresent.map((s) => `<option value="${s.id}" ${S.f.suite === s.id ? 'selected' : ''}>${s.id} ${esc(s.name)}</option>`).join('')}</select>
            <select id="fStatus" aria-label="Review status"><option value="">Any status</option>${Object.entries(STATUS).map(([k, v]) => `<option value="${k}" ${S.f.status === k ? 'selected' : ''}>${v}</option>`).join('')}</select>
          </div>
          <div class="row">
            <select id="fDoc" aria-label="Document"><option value="">All documents</option>${docs.map((d) => `<option ${S.f.doc === d ? 'selected' : ''}>${esc(d)}</option>`).join('')}</select>
            <select id="fGroup" aria-label="Group by"><option value="suite" ${S.f.group === 'suite' ? 'selected' : ''}>Group: suite</option><option value="sev" ${S.f.group === 'sev' ? 'selected' : ''}>Group: severity</option><option value="doc" ${S.f.group === 'doc' ? 'selected' : ''}>Group: document</option><option value="none" ${S.f.group === 'none' ? 'selected' : ''}>No grouping</option></select>
          </div>
        </div>
        <div class="qlist" id="qlist" role="listbox" aria-label="Findings"></div>
        <div class="bulk" id="bulk" hidden></div>
      </div>
      <div class="card detail" id="detail"></div>
    </div>`;
    const bind = (id, key) => $(id).addEventListener('input', (e) => { S.f[key] = e.target.value; drawList(); });
    bind('#qSearch', 'q'); bind('#fSuite', 'suite'); bind('#fStatus', 'status'); bind('#fDoc', 'doc'); bind('#fGroup', 'group');
    drawList();

    function drawList() {
      const items = filtered(rep);
      const sevRank = (o) => SEVS.indexOf(o.sev);
      items.sort((a, b) => (a.suiteId > b.suiteId ? 1 : a.suiteId < b.suiteId ? -1 : 0) || sevRank(a) - sevRank(b));
      if (S.f.group === 'sev') items.sort((a, b) => sevRank(a) - sevRank(b));
      const gk = (o) => (S.f.group === 'suite' ? `${o.suiteId} · ${SUITES.find((s) => s.id === o.suiteId)?.name || o.suite}` : S.f.group === 'sev' ? o.sev : S.f.group === 'doc' ? shortDoc(o.docA) : '');
      if (S.f.group === 'doc') items.sort((a, b) => gk(a).localeCompare(gk(b)) || sevRank(a) - sevRank(b));
      let last = null;
      const html = [];
      for (const o of items) {
        const g = gk(o);
        if (g && g !== last) {
          const n = items.filter((x) => gk(x) === g).length;
          html.push(`<div class="qgroup">${esc(g)}<span class="grow"></span>${n}</div>`);
          last = g;
        }
        html.push(`<div class="qitem ${o.review_status} ${S.sel === o.obs_id ? 'sel' : ''}" data-id="${esc(o.obs_id)}" role="option" aria-selected="${S.sel === o.obs_id}">
          <input type="checkbox" ${S.checked.has(o.obs_id) ? 'checked' : ''} aria-label="Select ${esc(o.obs_id)}">
          <div><div class="qt">${esc(o.title)}</div>
          <div class="qm"><span class="sev ${o.sev}">${o.sev}</span>${o.officer_severity && o.officer_severity !== o.severity ? `<span class="tag" title="Re-classified by officer from ${esc(o.severity)}">↺ ${esc(o.severity)}</span>` : ''}<span class="st ${o.review_status}">${STATUS[o.review_status]}</span>${o.ch ? `<span class="tag">Ch ${fmtCh(o.ch.from)}</span>` : ''}<span class="mono muted" style="font-size:11px">${esc(o.obs_id)}</span></div></div></div>`);
      }
      const ql = $('#qlist');
      ql.innerHTML = html.join('') || '<div class="empty">No findings match these filters.</div>';
      $$('.qitem', ql).forEach((it) => {
        it.addEventListener('click', (e) => {
          if (e.target.matches('input')) {
            e.target.checked ? S.checked.add(it.dataset.id) : S.checked.delete(it.dataset.id);
            drawBulk();
            return;
          }
          select(it.dataset.id);
        });
      });
      if (!S.sel || !items.some((o) => o.obs_id === S.sel)) S.sel = items[0]?.obs_id || null;
      drawDetail();
      drawBulk();
      S._items = items;
    }
    function select(id) {
      S.sel = id;
      $$('.qitem').forEach((x) => { x.classList.toggle('sel', x.dataset.id === id); x.setAttribute('aria-selected', x.dataset.id === id); });
      const it = $(`.qitem[data-id="${CSS.escape(id)}"]`);
      if (it) it.scrollIntoView({ block: 'nearest' });
      drawDetail();
    }
    S._select = select;
    function drawBulk() {
      const b = $('#bulk');
      if (!S.checked.size) { b.hidden = true; return; }
      b.hidden = false;
      b.innerHTML = `<b>${S.checked.size} selected</b><span class="grow"></span>
        <button class="btn sm ok" data-b="CONFIRMED_BY_OFFICER">Confirm</button>
        <button class="btn sm dis" data-b="DISMISSED_BY_OFFICER">Dismiss</button>
        <button class="btn sm ref" data-b="REFERRED_TO_EXPERT">Refer</button>
        <button class="btn sm ghost" data-b="clear">Clear</button>`;
      $$('[data-b]', b).forEach((x) => x.addEventListener('click', async () => {
        if (x.dataset.b === 'clear') { S.checked.clear(); drawList(); return; }
        await decide([...S.checked], { review_status: x.dataset.b });
        S.checked.clear();
      }));
    }
    async function decide(ids, patch) {
      try {
        await store.review(p.project_id, ids, patch, S.role);
        for (const o of rep.observations) {
          if (!ids.includes(o.obs_id)) continue;
          Object.assign(o, patch, { reviewed_by: S.role, reviewed_at: new Date().toISOString() });
          if (patch.officer_severity === '') delete o.officer_severity;
          o.sev = o.officer_severity || o.severity;
        }
        if (!p.demo) { try { const fresh = await store.load(p.project_id); p.review_log = fresh.review_log; } catch { /* ignore */ } }
        else p.review_log = store.demoState().log.slice().reverse();
        toast(`${ids.length} finding${ids.length > 1 ? 's' : ''} → ${STATUS[patch.review_status] || 'updated'}`);
        // advance to next pending in the visible list
        if (ids.length === 1 && patch.review_status && patch.review_status !== 'PENDING_OFFICER_REVIEW') {
          const vis = filtered(rep);
          const idx = vis.findIndex((o) => o.obs_id === ids[0]);
          const next = vis.slice(idx + 1).find((o) => o.review_status === 'PENDING_OFFICER_REVIEW') || vis[idx + 1];
          if (next) S.sel = next.obs_id;
        }
        const top = $('#main');
        const scroll = $('#qlist')?.scrollTop;
        renderReview(top, p);
        renderStepper(p, 'review');
        if ($('#qlist') && scroll != null) $('#qlist').scrollTop = scroll;
      } catch (e) { toast('Save failed: ' + e.message); }
    }
    S._decide = decide;

    function drawDetail() {
      const d = $('#detail');
      const o = rep.observations.find((x) => x.obs_id === S.sel);
      if (!o) { d.innerHTML = '<div class="empty">Select a finding.</div>'; return; }
      const a = o.evidence_a || {};
      const b = o.evidence_b;
      const evCard = (ev, label, std) => ev && (ev.doc_name || ev.raw_value) ? `<div class="ev ${std ? 'std' : ''}">
          <div class="lbl">${label}${std ? '<span class="tag">requirement</span>' : `<span class="tag">${esc(shortDoc(ev.doc_name))}</span>`}</div>
          <div class="doc">${esc(ev.doc_name)}</div><div class="loc">${esc(locOf(ev)) || '—'}</div>
          ${ev.raw_value ? `<blockquote>${esc(ev.raw_value)}</blockquote>` : ''}</div>` : `<div class="ev"><div class="lbl">${label}</div><div class="muted">No second source — single-document check.</div></div>`;
      const suite = SUITES.find((s) => s.id === o.suiteId);
      d.innerHTML = `
        <div class="d-head">
          <div class="row"><span class="sev ${o.sev}">${o.sev}</span><span class="tag">${esc(o.suiteId)} · ${esc(suite?.name || o.suite)}</span><span class="mono muted">${esc(o.obs_id)}</span><span class="grow"></span><span class="st ${o.review_status}">${STATUS[o.review_status]}</span></div>
          <h2>${esc(o.title)}</h2>
          <div class="muted">${esc(o.description)}</div>
        </div>
        <div class="d-body">
          <div class="chain">
            ${evCard(a, 'Evidence A · extracted from DPR', false)}
            <div class="vs">${o.delta ? `<small>Delta</small><div class="delta">${esc(o.delta)}</div>` : '<div class="ne">≠</div>'}<small>${o.bIsStd ? 'vs requirement' : 'vs other volume'}</small>${o.ch ? `<span class="tag">Ch ${fmtCh(o.ch.from)}${o.ch.to !== o.ch.from ? '–' + fmtCh(o.ch.to) : ''}</span>` : ''}</div>
            ${evCard(b, o.bIsStd ? 'Evidence B · code / circular relied upon' : 'Evidence B · conflicting DPR source', o.bIsStd)}
          </div>
          <div class="act"><div class="lbl">Suggested compliance action (for the consultant)</div>${esc(o.suggested_action)}</div>
          <div class="prov">Provenance: deterministic ${esc(o.suiteId)} check over extracted tables/text${o.bIsStd ? ' paired with the standards knowledge base' : ''}. Values are quoted verbatim from the source; nothing in this card is generated prose.
            ${o.reviewed_at ? `<br>Last decision: <b>${esc(STATUS[o.review_status])}</b> by ${esc(o.reviewed_by || 'officer')} · ${esc(fmtDate(o.reviewed_at))}${o.carried_forward ? ' · carried forward from previous run' : ''}` : ''}</div>
          ${store.live && !p.demo ? `<div class="lookup"><button class="btn sm" id="lkBtn">Search DPR & standards for corroborating passages</button><div id="lkOut"></div></div>` : ''}
        </div>
        <div class="decide">
          <div class="row">
            <button class="btn ok" data-d="CONFIRMED_BY_OFFICER" title="Confirm — include in observations to the consultant">Confirm <kbd>C</kbd></button>
            <button class="btn dis" data-d="DISMISSED_BY_OFFICER" title="Dismiss — not a deficiency">Dismiss <kbd>D</kbd></button>
            <button class="btn ref" data-d="REFERRED_TO_EXPERT" title="Refer to domain expert">Refer <kbd>R</kbd></button>
            <button class="btn ghost" data-d="PENDING_OFFICER_REVIEW">Reset <kbd>U</kbd></button>
            <span class="grow"></span>
            <label class="row" style="font-size:12px;color:var(--ink-2)">Severity
              <select id="sevSel" aria-label="Re-classify severity"><option value="">as raised (${esc(o.severity)})</option>${SEVS.map((k) => `<option ${o.officer_severity === k ? 'selected' : ''}>${k}</option>`).join('')}</select></label>
          </div>
          <textarea id="note" placeholder="Officer note — reason for dismissal, clarification sought, condition attached…  ( N )" aria-label="Officer note">${esc(o.officer_note || '')}</textarea>
          <div class="row"><span class="muted" style="font-size:12px">Keys: <kbd>J</kbd>/<kbd>K</kbd> next/previous · <kbd>X</kbd> select · <kbd>/</kbd> search</span><span class="grow"></span><button class="btn sm" id="saveNote">Save note</button></div>
        </div>`;
      $$('[data-d]', d).forEach((x) => x.addEventListener('click', () => decide([o.obs_id], { review_status: x.dataset.d, officer_note: $('#note').value })));
      $('#sevSel').addEventListener('change', (e) => decide([o.obs_id], { officer_severity: e.target.value, officer_note: $('#note').value }));
      $('#saveNote').addEventListener('click', () => decide([o.obs_id], { officer_note: $('#note').value }));
      const lk = $('#lkBtn');
      if (lk) lk.addEventListener('click', async () => {
        const out = $('#lkOut');
        out.innerHTML = '<div class="row muted"><span class="spin"></span> Searching project and standards collections…</div>';
        try {
          const r = await store.lookup(p.project_id, `${o.title}. ${o.evidence_a?.raw_value || ''}`.slice(0, 400));
          const ps = (r.passages || []).slice(0, 5);
          const vf = r.verification || {};
          const ans = r.answer ? `<div class="act" style="margin-top:8px;background:#F5F8FF;border-color:#C9D6F2"><div class="lbl" style="color:var(--brand)">Answer · ${esc(r.model || '')}${vf.sentences != null ? ` · ${vf.verified}/${vf.sentences} sentences verified against passages` : ''}</div>${esc(r.answer)}</div>` : '';
          out.innerHTML = ans + (ps.length ? ps.map((x) => `<div class="passage"><div class="src">${esc(x.book_title)} · p. ${esc(x.page_number)}</div>${esc(String(x.text || '').slice(0, 420))}</div>`).join('') : '<div class="muted">No passages found.</div>');
        } catch (e) { out.innerHTML = `<div class="muted">Lookup unavailable: ${esc(e.message)}</div>`; }
      });
    }
  }

  // Corridor lens: every chainage-tied finding on a straight-line diagram of the project.
  function lensCorridor(el, p) {
    const rep = p.report;
    const tied = rep.observations.filter((o) => o.ch);
    const untied = rep.observations.length - tied.length;
    if (!tied.length) { el.innerHTML = '<div class="card empty">No chainage-referenced findings in this run.</div>'; return; }
    const lo = Math.min(...tied.map((o) => o.ch.from));
    const hi = Math.max(...tied.map((o) => o.ch.to));
    const ext = S.corr || { from: Math.floor(lo / 1000) * 1000 - 500, to: Math.ceil(hi / 1000) * 1000 + 500 };
    S.corr = ext;
    const laneKey = (o) => (o.suiteId === 'S4' || o.suiteId === 'S5' || o.suiteId === 'S7' ? o.suiteId : 'other');
    const lanes = [
      ['S4', 'Structures (Sch-B · Cost Est. · PATSC · P&P)'],
      ['S5', 'Reduced-speed stretches vs Schedule-D'],
      ['S7', 'Geometry & standards'],
      ['other', 'Other chainage-tied'],
    ].filter(([k]) => tied.some((o) => laneKey(o) === k));
    el.innerHTML = `<div class="card corr">
      <div class="card-h"><h3>Corridor lens</h3><span class="muted" style="font-size:12.5px">${tied.length} findings placed by design chainage · ${untied} corridor-wide findings (scope, cost, completeness) are in the queue</span><span class="grow"></span>
        <label class="row mono" style="font-size:12px">km <input type="number" id="cFrom" value="${(ext.from / 1000).toFixed(1)}" step="0.5" style="width:80px"> to <input type="number" id="cTo" value="${(ext.to / 1000).toFixed(1)}" step="0.5" style="width:80px"></label>
        <button class="btn sm" id="cReset">Full extent</button></div>
      <div class="card-b"><div id="cSvg"></div>
      <div class="legend" style="margin-top:8px">${SEVS.map((k) => `<span><i style="background:${SEV_COLOR[k]}"></i>${k}</span>`).join('')}<span><i style="background:#fff;border:1.5px solid #13203A"></i>Officer-confirmed (outlined)</span><span class="muted">Click a mark to open it in the review queue.</span></div></div></div>
      <div class="card" style="margin-top:12px"><div class="card-h"><h3>Hotspots — 1 km windows with the most findings</h3></div><div class="card-b" id="hot"></div></div>`;
    const W = Math.max(640, $('#cSvg').clientWidth || 1000);
    const L = 210;
    const laneH = 54;
    const H = 34 + lanes.length * laneH;
    const x = (m) => L + ((m - ext.from) / (ext.to - ext.from)) * (W - L - 16);
    const inView = (o) => o.ch.to >= ext.from && o.ch.from <= ext.to;
    const laneOf = (o) => lanes.findIndex(([k]) => k === laneKey(o));
    const span = ext.to - ext.from;
    const step = span > 30000 ? 5000 : span > 10000 ? 2000 : span > 4000 ? 1000 : 500;
    let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Straight-line diagram of findings by chainage">`;
    svg += `<rect x="${L}" y="14" width="${W - L - 16}" height="8" fill="#13203A" rx="2"/>`;
    for (let t = Math.ceil(ext.from / step) * step; t <= ext.to; t += step) {
      svg += `<line x1="${x(t)}" x2="${x(t)}" y1="14" y2="${H}" stroke="#E7E4DB"/><text class="tick" x="${x(t)}" y="10" text-anchor="middle">${fmtCh(t)}</text>`;
      svg += `<line x1="${x(t)}" x2="${x(t)}" y1="14" y2="22" stroke="#E3A008" stroke-width="2"/>`;
    }
    lanes.forEach(([, name], i) => {
      const y = 30 + i * laneH;
      svg += `<line x1="${L}" x2="${W - 16}" y1="${y + laneH - 4}" y2="${y + laneH - 4}" stroke="#E7E4DB"/>`;
      svg += `<text class="lane-l" x="8" y="${y + 26}">${esc(name)}</text>`;
    });
    // stack overlapping marks within a lane
    const rows = {};
    for (const o of tied.filter(inView).sort((a, b) => a.ch.from - b.ch.from)) {
      const li = laneOf(o);
      const x0 = x(o.ch.from);
      const x1 = Math.max(x(o.ch.to), x0 + 8);
      rows[li] = rows[li] || [];
      let r = rows[li].findIndex((end) => end < x0 - 2);
      if (r === -1) { r = rows[li].length; rows[li].push(0); }
      rows[li][r] = x1;
      const y = 36 + li * laneH + (r % 4) * 10;
      const conf = o.review_status === 'CONFIRMED_BY_OFFICER';
      const dim = o.review_status === 'DISMISSED_BY_OFFICER' ? 0.25 : 1;
      const tipTxt = `<b>${esc(o.sev)}</b> · ${esc(o.obs_id)}<br>${esc(o.title)}<br>Ch ${fmtCh(o.ch.from)}${o.ch.to !== o.ch.from ? '–' + fmtCh(o.ch.to) : ''} · ${esc(STATUS[o.review_status])}`;
      svg += `<rect class="mk" data-id="${esc(o.obs_id)}" data-tip="${esc(tipTxt)}" x="${x0}" y="${y}" width="${x1 - x0}" height="8" rx="2" fill="${SEV_COLOR[o.sev]}" opacity="${dim}" ${conf ? 'stroke="#13203A" stroke-width="1.5"' : ''}/>`;
    }
    svg += '</svg>';
    $('#cSvg').innerHTML = svg;
    const tip = $('#tip');
    $$('.mk', el).forEach((m) => {
      m.addEventListener('mousemove', (e) => { tip.innerHTML = m.dataset.tip; tip.hidden = false; tip.style.left = Math.min(e.clientX + 12, innerWidth - 350) + 'px'; tip.style.top = e.clientY + 14 + 'px'; });
      m.addEventListener('mouseleave', () => { tip.hidden = true; });
      m.addEventListener('click', () => { tip.hidden = true; S.sel = m.dataset.id; S.lens = 'queue'; S.f = { ...S.f, sev: '', suite: '', status: '', doc: '', q: '' }; renderReview($('#main'), p); });
    });
    const upd = () => {
      const f = +$('#cFrom').value * 1000;
      const t = +$('#cTo').value * 1000;
      if (t - f >= 500) { S.corr = { from: f, to: t }; lensCorridor(el, p); }
    };
    $('#cFrom').addEventListener('change', upd);
    $('#cTo').addEventListener('change', upd);
    $('#cReset').addEventListener('click', () => { S.corr = null; lensCorridor(el, p); });
    // hotspots
    const bins = {};
    for (const o of tied) {
      const k = Math.floor(o.ch.from / 1000);
      bins[k] = bins[k] || [];
      bins[k].push(o);
    }
    const hot = Object.entries(bins).sort((a, b) => b[1].length - a[1].length).slice(0, 6);
    $('#hot').innerHTML = `<table class="mx"><thead><tr><th>Window</th><th>Findings</th><th>Severity</th><th>What</th><th></th></tr></thead><tbody>${hot.map(([k, os]) => `<tr>
      <td class="c">${fmtCh(+k * 1000)} – ${fmtCh(+k * 1000 + 1000)}</td><td class="c">${os.length}</td>
      <td>${SEVS.filter((s) => os.some((o) => o.sev === s)).map((s) => `<span class="sev ${s}">${os.filter((o) => o.sev === s).length}</span>`).join(' ')}</td>
      <td style="font-size:12px">${esc([...new Set(os.map((o) => o.title.replace(/\s*\(.*$/, '').replace(/ at Ch\..*$/, '')))].slice(0, 3).join(' · '))}</td>
      <td><button class="btn sm" data-zoom="${k}">Zoom</button></td></tr>`).join('')}</tbody></table>`;
    $$('[data-zoom]', el).forEach((b) => b.addEventListener('click', () => { const k = +b.dataset.zoom; S.corr = { from: (k - 1) * 1000, to: (k + 2) * 1000 }; lensCorridor(el, p); }));
  }

  // Structure matrix: one row per structure, one column per DPR volume that lists it.
  function lensStructures(el, p) {
    const rep = p.report;
    const clusters = [];
    for (const o of rep.observations.filter((x) => x.struct)) {
      const s = o.struct;
      let c = clusters.find((k) => k.type === s.type && Math.abs(k.ch - s.ch) <= 60);
      if (!c) { c = { type: s.type, ch: s.ch, cells: {}, obs: [] }; clusters.push(c); }
      c.obs.push(o);
      for (const it of s.items) {
        if (!c.cells[it.doc] || (!c.cells[it.doc].span && it.span)) c.cells[it.doc] = it;
      }
    }
    clusters.sort((a, b) => a.ch - b.ch);
    const pref = ['Sch-B', 'Cost Estimate', 'PATSC PPT', 'Plan & Profile', 'Sch-C'];
    const cols = [...new Set(clusters.flatMap((c) => Object.keys(c.cells)))].sort((a, b) => (pref.indexOf(a) + 1 || 99) - (pref.indexOf(b) + 1 || 99));
    const key = (sp) => (sp ? `${sp.n}x${sp.l}` : null);
    const mode = (arr) => { const m = {}; let best = null; for (const v of arr.filter((v) => v != null)) { m[v] = (m[v] || 0) + 1; if (best == null || m[v] > m[best]) best = v; } return best; };
    const byType = {};
    clusters.forEach((c) => { byType[c.type] = (byType[c.type] || 0) + 1; });
    el.innerHTML = `<div class="card">
      <div class="card-h"><h3>Structure reconciliation matrix</h3><span class="muted" style="font-size:12.5px">${clusters.length} structures with at least one cross-document discrepancy · ${Object.entries(byType).map(([t, n]) => `${n} ${t}`).join(' · ')}</span></div>
      <div style="overflow:auto;max-height:calc(100dvh - 300px)"><table class="mx"><thead><tr><th>Design Ch.</th><th>Type</th>${cols.map((c) => `<th>${esc(c)}</th>`).join('')}<th>Findings</th></tr></thead><tbody>
      ${clusters.map((c) => {
        const spanMode = mode(cols.map((d) => key(c.cells[d]?.span)));
        const chMode = mode(cols.map((d) => c.cells[d]?.ch));
        return `<tr><td class="c"><b>${fmtCh(c.ch)}</b></td><td><span class="tag">${esc(c.type)}</span></td>
          ${cols.map((d) => {
            const it = c.cells[d];
            if (!it) return '<td class="c none">—</td>';
            if (it.absent) return '<td class="c bad">absent</td>';
            const badSpan = it.span && spanMode && key(it.span) !== spanMode;
            const badCh = it.ch != null && chMode != null && Math.abs(it.ch - chMode) > 0.5;
            return `<td class="c ${badSpan ? 'bad' : badCh ? 'warn' : ''}" title="${esc(it.ev.doc_name)} ${esc(locOf(it.ev))}">${it.ch != null ? fmtCh(it.ch) : ''}<br><span style="font-size:11.5px">${it.span ? esc(it.span.txt) + ' m' : ''}</span></td>`;
          }).join('')}
          <td>${c.obs.map((o) => `<button class="btn sm" data-open="${esc(o.obs_id)}" title="${esc(o.title)}"><span class="sev ${o.sev}" style="padding:0 4px">${esc(o.obs_id.replace(/^S4-/, ''))}</span></button>`).join(' ')}</td></tr>`;
      }).join('')}
      </tbody></table></div>
      <div class="card-b legend"><span><i style="background:var(--crit-bg);border:1px solid var(--crit)"></i>Span differs from the other volumes</span><span><i style="background:var(--major-bg);border:1px solid var(--major)"></i>Chainage differs</span><span class="muted">Built from the evidence of Suite 4 findings; hover a cell for its page/sheet.</span></div></div>`;
    $$('[data-open]', el).forEach((b) => b.addEventListener('click', () => { S.sel = b.dataset.open; S.lens = 'queue'; S.f = { ...S.f, sev: '', suite: '', status: '', doc: '', q: '' }; renderReview($('#main'), p); }));
  }

  // Parameter register: model-extracted, quote-verified headline parameters across volumes.
  async function lensParams(el, p) {
    el.innerHTML = '<div class="card empty"><div class="spin" style="margin:0 auto 10px"></div>Loading parameter register…</div>';
    let reg;
    try { reg = await store.parameters(p.project_id); } catch (e) {
      el.innerHTML = `<div class="card empty">No parameter register for this project yet. It is built by Suite 9 during the audit when the Gemini model is available (${esc(e.message)}).</div>`;
      return;
    }
    const v = reg.verification || {};
    const stCls = { MISMATCH: 'bad', CONSISTENT: '', SINGLE_SOURCE: '', NOT_STATED: 'none' };
    const stTag = (st) => st === 'MISMATCH' ? '<span class="sev Critical">MISMATCH</span>' : st === 'CHECK_BASIS' ? '<span class="sev Advisory" title="Values differ but the headings show different definitions (e.g. incl. utility shifting)">confirm basis</span>' : st === 'CONSISTENT' ? '<span class="st CONFIRMED_BY_OFFICER">consistent</span>' : st === 'SINGLE_SOURCE' ? '<span class="tag">one source</span>' : '<span class="muted">not stated</span>';
    const docs = [...new Set(reg.parameters.flatMap((r) => r.values.map((x) => x.doc)))];
    el.innerHTML = `
      <div class="grid g4" style="margin-bottom:12px">
        ${kpi(v.claims_total ?? '—', 'statements extracted by the model')}
        ${kpi(v.verified ?? '—', 'verified verbatim on the cited page', 'var(--ok)')}
        ${kpi(v.rejected ?? '—', 'rejected (quote or number not in source)', 'var(--crit)')}
        ${kpi(v.rate != null ? Math.round(v.rate * 100) + '%' : '—', 'verification rate')}
      </div>
      <div class="card"><div class="card-h"><h3>Key-parameter register</h3><span class="muted" style="font-size:12.5px">Whole-project values as each volume states them · model: ${esc((reg.llm || []).join(', ') || '—')} · ${esc(fmtDate(reg.generated_at))}</span></div>
      <div style="overflow:auto"><table class="mx"><thead><tr><th>Parameter</th><th>Status</th>${docs.map((d) => `<th title="${esc(d)}">${esc(shortDoc(d))}</th>`).join('')}</tr></thead><tbody>
      ${reg.parameters.filter((r) => r.values.length).map((r) => {
        const vals = r.values.map((x) => +x.value);
        const modeV = vals.sort((a, b) => vals.filter((y) => y === b).length - vals.filter((y) => y === a).length)[0];
        return `<tr><td><b>${esc(r.label)}</b><div class="muted mono" style="font-size:11px">${esc(r.unit)}</div></td><td>${stTag(r.status)}</td>
        ${docs.map((d) => { const x = r.values.find((y) => y.doc === d); if (!x) return '<td class="c none">—</td>';
          const off = (r.status === 'MISMATCH' || r.status === 'CHECK_BASIS') && +x.value !== modeV;
          return `<td class="c ${off ? (r.status === 'MISMATCH' ? 'bad' : 'warn') : ''}" data-tip="${esc(`<b>${esc(shortDoc(d))} p.${esc(x.page)}</b>${x.label ? `<br>Heading: “${esc(x.label)}”` : ''}<br>“${esc(x.quote)}”`)}">${esc(x.value)} <span style="font-size:11px">${esc(x.unit)}</span><div class="muted" style="font-size:10.5px">p. ${esc(x.page)}</div></td>`; }).join('')}</tr>`;
      }).join('')}
      </tbody></table></div>
      <div class="card-b legend"><span><i style="background:var(--crit-bg);border:1px solid var(--crit)"></i>Differs from the other volumes (raised as a Suite 9 finding)</span><span><i style="background:var(--major-bg);border:1px solid var(--major)"></i>Differs, but headings show a different definition (Advisory: confirm basis)</span><span class="muted">Hover a value for its heading and verbatim quote. Only like-for-like whole-project figures are compared.</span>
      ${reg.parameters.filter((r) => !r.values.length).length ? `<span class="muted">Not stated in any volume: ${reg.parameters.filter((r) => !r.values.length).map((r) => esc(r.label)).join(', ')}</span>` : ''}</div></div>
      ${(() => { const ctx = reg.parameters.filter((r) => (r.context || []).length); return ctx.length ? `<details class="card" style="margin-top:12px"><summary class="card-h" style="cursor:pointer"><h3>Other figures found (${ctx.reduce((n, r) => n + r.context.length, 0)})</h3><span class="muted" style="font-size:12.5px">existing-road, new-construction-only, segment or differently-defined values — shown for context, not compared</span></summary>
        <div class="card-b"><table class="mx"><thead><tr><th>Parameter</th><th>Document</th><th>Value</th><th>Basis</th><th>Heading in source</th><th>Quote</th></tr></thead><tbody>
        ${ctx.flatMap((r) => r.context.map((x) => `<tr><td>${esc(r.label)}</td><td>${esc(shortDoc(x.doc))} <span class="muted">p.${esc(x.page)}</span></td><td class="c">${esc(x.value)} ${esc(x.unit)}</td><td style="font-size:12px">${esc(String(x.basis || '').replace(/_/g, ' '))}${x.scope && x.scope !== 'whole_project' ? ' · ' + esc(x.scope) : ''}</td><td style="font-size:12px">${esc(x.label || '')}</td><td style="font-size:12px">“${esc(String(x.quote || '').slice(0, 140))}”</td></tr>`)).join('')}
        </tbody></table></div></details>` : ''; })()}
      <details class="card" style="margin-top:12px"><summary class="card-h" style="cursor:pointer"><h3>Rejected model statements (${(reg.rejected || []).length})</h3><span class="muted" style="font-size:12.5px">shown for transparency; never used for findings</span></summary>
        <div class="card-b"><table class="mx"><thead><tr><th>Document</th><th>Parameter</th><th>Value</th><th>Quote given by model</th><th>Why rejected</th></tr></thead><tbody>
        ${(reg.rejected || []).slice(0, 80).map((x) => `<tr><td>${esc(shortDoc(x.doc))}</td><td class="mono">${esc(x.parameter)}</td><td class="c">${esc(x.value)} ${esc(x.unit)}</td><td style="font-size:12px">“${esc(String(x.quote || '').slice(0, 160))}”</td><td style="font-size:12px">${esc(x.reason)}</td></tr>`).join('') || '<tr><td colspan="5" class="muted">None.</td></tr>'}
        </tbody></table></div></details>`;
    const tip = $('#tip');
    $$('[data-tip]', el).forEach((c) => {
      c.addEventListener('mousemove', (e) => { tip.innerHTML = c.dataset.tip; tip.hidden = false; tip.style.left = Math.min(e.clientX + 12, innerWidth - 350) + 'px'; tip.style.top = e.clientY + 14 + 'px'; });
      c.addEventListener('mouseleave', () => { tip.hidden = true; });
    });
  }

  // Ask IRC / MoRTH / NHAI: an answer is shown only when its quote is found verbatim in a retrieved clause.
  function lensCodes(el, p) {
    const samples = ['Minimum right of way for a 4-lane highway under IRC:SP:84?', 'Vertical clearance for an LVUP on a 4-lane NH?',
      'Design period for flexible pavement on a National Highway (IRC:37)?', 'Paved shoulder width for 2-lane in open country (IRC:SP:73)?'];
    el.innerHTML = `<div class="card"><div class="card-h"><h3>Ask the codes</h3><span class="muted" style="font-size:12.5px">IRC · MoRTH · NHAI circulars in the standards knowledge base. The answer is withheld unless its quote is found verbatim in a retrieved clause.</span></div>
      <div class="card-b">${store.live && !p.demo ? `<form id="cqF" style="display:flex;gap:8px"><input id="cqQ" type="search" style="flex:1" placeholder="e.g. What vertical clearance is required at a VUP on a 4-lane NH?"><button class="btn pri">Ask</button></form>
        <div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">${samples.map((q) => `<button class="btn sm" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div>
        <div id="cqOut" style="margin-top:12px"></div>` : '<div class="muted">Available when the desk is connected to the server (not in demo mode).</div>'}</div></div>`;
    const out = $('#cqOut', el);
    const ask = async (q) => {
      if (!q) return;
      out.innerHTML = '<div class="muted"><span class="spin" style="display:inline-block;vertical-align:middle;margin-right:8px"></span>Searching the codes…</div>';
      try {
        const r = await store.askCodes(q);
        const c = r.citation || {};
        const head = r.verified
          ? `<div class="act" style="background:#F1F8F3;border-color:#BFDCC8"><div class="lbl" style="color:var(--ok)">Verified answer · ${esc(c.document || '')} p.${esc(c.pdf_page || '')}${c.clause ? ' · cl. ' + esc(c.clause) : ''} · ${esc(r.model || '')}</div><div style="font-size:15px;margin:4px 0"><b>${esc(r.value)}</b> — ${esc(r.answer)}</div><div class="muted" style="font-size:12.5px">“${esc(r.quote)}”</div></div>`
          : `<div class="act" style="background:#FBF7EE;border-color:#E8D9B0"><div class="lbl" style="color:var(--major)">No verified answer</div>${esc(r.reason || r.note || 'The retrieved clauses do not state this.')} Read the clauses below.</div>`;
        out.innerHTML = head + `<div style="margin-top:10px"><div class="lbl muted" style="margin-bottom:4px">Retrieved clauses</div>${(r.passages || []).slice(0, 6).map((x) => `<div class="card-b" style="border-top:1px solid var(--line);font-size:12.5px"><b>${esc(x.document)}</b> <span class="muted">p.${esc(x.pdf_page)}${x.clause ? ' · cl. ' + esc(x.clause) : ''}</span><div style="white-space:pre-wrap;max-height:120px;overflow:auto">${esc(String(x.text || '').slice(0, 700))}</div></div>`).join('')}</div>`;
      } catch (e) { out.innerHTML = `<div class="muted">Could not answer: ${esc(e.message)}</div>`; }
    };
    $('#cqF', el)?.addEventListener('submit', (e) => { e.preventDefault(); ask($('#cqQ', el).value.trim()); });
    $$('[data-q]', el).forEach((b) => b.addEventListener('click', () => { $('#cqQ', el).value = b.dataset.q; ask(b.dataset.q); }));
  }

  // Document × suite heatmap: where the DPR is weakest.
  function lensHeatmap(el, p) {
    const rep = p.report;
    const docs = new Map();
    for (const o of rep.observations) {
      for (const d of [o.docA, o.bIsStd ? null : o.docB]) {
        if (!d) continue;
        const k = shortDoc(d);
        if (!docs.has(k)) docs.set(k, { full: d, cells: {} });
        const c = (docs.get(k).cells[o.suiteId] = docs.get(k).cells[o.suiteId] || { n: 0, worst: 3, ids: [] });
        c.n++;
        c.worst = Math.min(c.worst, SEVS.indexOf(o.sev));
      }
    }
    for (const d of rep.documents_checked || []) { const k = shortDoc(d); if (!docs.has(k)) docs.set(k, { full: d, cells: {} }); }
    const rows = [...docs.entries()].sort((a, b) => Object.values(b[1].cells).reduce((s, c) => s + c.n, 0) - Object.values(a[1].cells).reduce((s, c) => s + c.n, 0));
    const max = Math.max(1, ...rows.flatMap(([, d]) => Object.values(d.cells).map((c) => c.n)));
    const bg = (c) => { if (!c) return ''; const a = 0.12 + 0.75 * (c.n / max); const col = ['180,35,24', '196,67,10', '212,162,11', '100,116,139'][c.worst]; return `background:rgba(${col},${a.toFixed(2)});color:${a > 0.5 ? '#fff' : '#13203A'}`; };
    el.innerHTML = `<div class="card"><div class="card-h"><h3>Document × suite heatmap</h3><span class="muted" style="font-size:12.5px">Count of findings citing each volume; colour = worst severity. Click a cell to filter the queue.</span></div>
      <div style="overflow:auto"><table class="mx hm"><thead><tr><th>Document</th>${SUITES.map((s) => `<th title="${esc(s.name)}">${s.id}</th>`).join('')}<th>Total</th></tr></thead><tbody>
      ${rows.map(([k, d]) => `<tr><td title="${esc(d.full)}"><b>${esc(k)}</b><div class="muted" style="font-size:11px;max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(d.full)}</div></td>
        ${SUITES.map((s) => { const c = d.cells[s.id]; return c ? `<td class="cell" style="${bg(c)}" data-doc="${esc(k)}" data-suite="${s.id}">${c.n}</td>` : '<td class="cell none" style="color:#C9C5B8">·</td>'; }).join('')}
        <td class="c"><b>${Object.values(d.cells).reduce((s, c) => s + c.n, 0)}</b></td></tr>`).join('')}
      </tbody></table></div></div>`;
    $$('td[data-doc]', el).forEach((td) => td.addEventListener('click', () => { S.f = { ...S.f, doc: td.dataset.doc, suite: td.dataset.suite, sev: '', status: '', q: '' }; S.sel = null; S.lens = 'queue'; renderReview($('#main'), p); }));
  }

  function lensCompleteness(el, p) {
    const comp = p.report.completeness_matrix || [];
    el.innerHTML = `<div class="card"><div class="card-h"><h3>Suite 8 — mandatory deliverables</h3><span class="grow"></span><span class="mono">${comp.filter((c) => c.status === 'PRESENT').length}/${comp.length} present</span></div>
      <table class="mx"><thead><tr><th>#</th><th>Deliverable</th><th>Status</th><th>Matched submission</th><th>Requirement</th></tr></thead><tbody>
      ${comp.map((c, i) => `<tr><td class="c">${i + 1}</td><td>${esc(c.deliverable || c.label)}</td>
        <td><span class="st ${c.status === 'PRESENT' ? 'CONFIRMED_BY_OFFICER' : c.status === 'PARTIAL' ? 'PENDING_OFFICER_REVIEW' : ''}" style="${c.status === 'MISSING' ? 'color:var(--crit);background:var(--crit-bg)' : ''}">${esc(c.status)}</span></td>
        <td style="font-size:12px">${esc((c.matched_files || []).join(', ') || c.notes || '—')}</td><td style="font-size:12px">${esc(c.standard_ref || '')}</td></tr>`).join('')}
      </tbody></table></div>`;
  }

  // ------------------------------------------------------------------ 5. DECISION & MEMO
  async function renderDecision(main, p) {
    const rep = p.report;
    if (!rep) { main.innerHTML = '<div class="empty">Run the audit first.</div>'; return; }
    const rd = readiness(rep);
    const m = p.meta || {};
    const dec = m.decision || '';
    const outcomes = [
      ['return', 'Return to consultant for compliance', 'Observations must be complied with and the DPR resubmitted before appraisal continues.'],
      ['conditional', 'Accept subject to compliance of observations', 'No approval blockers remain; listed observations to be complied with in the final DPR.'],
      ['recommend', 'Recommend for PATSC / approval', 'DPR is complete and all observations are closed or dismissed with reasons.'],
    ];
    const memoInclPending = S.memoPending ?? false;
    main.innerHTML = `
      <div class="page-head no-print"><div><div class="eyebrow">Stage 5</div><h1>Decision & observations to the consultant</h1>
      <p>The system lists blockers; the outcome is the officer’s call. The memo uses the observation–compliance format: only officer-confirmed findings are included unless you choose to add unreviewed ones as a draft.</p></div></div>
      <div class="grid g3 no-print" style="margin-bottom:14px;align-items:start">
        <div class="card"><div class="card-h"><h3>Approval blockers</h3><span class="grow"></span><span class="verdict ${rd.key}">${esc(rd.label)}</span></div><div class="card-b">
          <ul class="blockers" style="padding-left:18px;margin:0">
            <li><b>${rd.crit.length}</b> critical observation(s) not dismissed (${rd.confirmedCrit.length} confirmed, ${rd.crit.filter((o) => o.review_status === 'PENDING_OFFICER_REVIEW').length} pending)</li>
            <li><b>${rd.missing.length}</b> mandatory deliverable(s) missing${rd.missing.length ? ': ' + rd.missing.map((c) => esc(c.deliverable)).join('; ') : ''}</li>
            <li><b>${rd.pending.length}</b> finding(s) still awaiting an officer decision</li>
            <li><b>${rd.referred.length}</b> referred to domain experts</li>
          </ul></div></div>
        <div class="card"><div class="card-h"><h3>Officer’s outcome</h3></div><div class="card-b outcomes" id="outcomes">
          ${outcomes.map(([k, t, sub]) => `<label class="outcome"><input type="radio" name="dec" value="${k}" ${dec === k ? 'checked' : ''}><span><b>${t}</b><small>${sub}</small></span></label>`).join('')}
          <textarea id="decNote" placeholder="Reasoning / directions recorded with the decision">${esc(m.decision_note || '')}</textarea>
          <div class="row"><span class="muted" style="font-size:12px">${m.decision_by ? `Recorded by ${esc(m.decision_by)} · ${esc(fmtDate(m.decision_at))}` : 'Not recorded yet'}</span><span class="grow"></span><button class="btn pri" id="decSave">Record decision</button></div>
        </div></div>
        <div class="card"><div class="card-h"><h3>Exports</h3></div><div class="card-b grid" style="gap:8px">
          <button class="btn" id="printMemo">Print / save memo as PDF</button>
          <button class="btn" id="csvBtn">Download observation register (.csv)</button>
          ${store.live && !p.demo ? `<a class="btn" href="/api/validation/export.xlsx?project=${encodeURIComponent(p.project_id)}">Download formatted register (.xlsx)</a>` : ''}
          <button class="btn" id="jsonBtn">Download machine-readable report (.json)</button>
          <label class="row" style="font-size:12.5px"><input type="checkbox" id="inclPending" ${memoInclPending ? 'checked' : ''}> Include unreviewed findings in the memo as DRAFT</label>
        </div></div>
      </div>
      <div class="grid g2 no-print" style="margin-bottom:14px;align-items:start">
        <div class="card"><div class="card-h"><h3>Revision comparison</h3><span class="grow"></span>
          ${(p.revisions || []).length ? `<select id="revSel" aria-label="Compare with revision">${p.revisions.map((r) => `<option value="${esc(r.rev_id)}">${esc(fmtDate(r.generated_at) || r.rev_id)} · ${r.total} obs</option>`).join('')}</select>` : ''}</div>
          <div class="card-b" id="revOut">${(p.revisions || []).length ? '' : '<span class="muted">No earlier run archived for this project. When the consultant resubmits and the audit is re-run, the previous register is archived automatically and compared here (resolved · persisting · new); officer decisions on persisting findings carry forward.</span>'}</div></div>
        <div class="card"><div class="card-h"><h3>Decision audit trail</h3><span class="grow"></span><span class="mono muted">${(p.review_log || []).length} entries</span></div>
          <div class="card-b" style="max-height:260px;overflow:auto"><ul class="audit">${(p.review_log || []).slice(0, 80).map((l) => `<li><span class="mono muted">${esc(fmtDate(l.ts))}</span><span><b>${esc(l.reviewer)}</b> · <span class="mono">${esc(l.obs_id)}</span> → ${esc(STATUS[l.after?.review_status] || 'updated')}${l.after?.officer_severity ? ` · severity ${esc(l.after.officer_severity)}` : ''}${l.after?.officer_note ? ` · “${esc(String(l.after.officer_note).slice(0, 80))}”` : ''}</span></li>`).join('') || '<li class="muted">No decisions yet.</li>'}</ul></div></div>
      </div>
      <div id="memo"></div>`;
    $('#decSave').addEventListener('click', async () => {
      const v = $('input[name=dec]:checked')?.value;
      if (!v) { toast('Choose an outcome first'); return; }
      const patch = { decision: v, decision_note: $('#decNote').value, decision_by: S.role, decision_at: new Date().toISOString() };
      try { const r = await store.saveMeta(p.project_id, patch); p.meta = r.meta || { ...p.meta, ...patch }; toast('Decision recorded'); renderDecision(main, p); renderStepper(p, 'decision'); } catch (e) { toast('Save failed: ' + e.message); }
    });
    $('#inclPending').addEventListener('change', (e) => { S.memoPending = e.target.checked; drawMemo(); });
    $('#printMemo').addEventListener('click', () => window.print());
    $('#csvBtn').addEventListener('click', () => download(`${p.project_id}_observation_register.csv`, toCsv(rep), 'text/csv'));
    $('#jsonBtn').addEventListener('click', () => download(`${p.project_id}_consistency_report.json`, JSON.stringify(stripDerived(rep), null, 2), 'application/json'));
    const rs = $('#revSel');
    if (rs) { rs.addEventListener('change', () => drawDiff(rs.value)); drawDiff(rs.value); }
    drawMemo();

    async function drawDiff(rev) {
      const out = $('#revOut');
      out.innerHTML = '<span class="spin"></span>';
      try {
        const old = await store.revision(p.project_id, rev);
        const k = (o) => `${o.obs_id}|${o.title}`;
        const oldK = new Map((old.observations || []).map((o) => [k(o), o]));
        const curK = new Map(rep.observations.map((o) => [k(o), o]));
        const resolved = [...oldK.entries()].filter(([x]) => !curK.has(x)).map(([, o]) => o);
        const persisting = [...curK.entries()].filter(([x]) => oldK.has(x)).map(([, o]) => o);
        const added = [...curK.entries()].filter(([x]) => !oldK.has(x)).map(([, o]) => o);
        const col = (t, cls, arr) => `<div class="diff-col"><h3><span class="st ${cls}">${arr.length}</span>${t}</h3><ul>${arr.slice(0, 12).map((o) => `<li><span class="sev ${o.officer_severity || o.severity}">${esc(o.officer_severity || o.severity)}</span> ${esc(o.title)}</li>`).join('')}${arr.length > 12 ? `<li class="muted">+${arr.length - 12} more</li>` : ''}</ul></div>`;
        out.innerHTML = `<div class="grid g3">${col('Resolved', 'CONFIRMED_BY_OFFICER', resolved)}${col('Persisting', 'PENDING_OFFICER_REVIEW', persisting)}${col('New', 'REFERRED_TO_EXPERT', added)}</div>`;
      } catch (e) { out.innerHTML = `<span class="muted">Could not load revision: ${esc(e.message)}</span>`; }
    }

    function drawMemo() {
      const incl = rep.observations.filter((o) => o.review_status === 'CONFIRMED_BY_OFFICER' || (S.memoPending && o.review_status === 'PENDING_OFFICER_REVIEW'));
      const groups = new Map();
      for (const o of incl.sort((a, b) => SEVS.indexOf(a.sev) - SEVS.indexOf(b.sev))) {
        const g = o.docA || 'General';
        if (!groups.has(g)) groups.set(g, []);
        groups.get(g).push(o);
      }
      const outcomeTxt = outcomes.find((x) => x[0] === dec)?.[1];
      let n = 0;
      $('#memo').innerHTML = `<div class="memo">
        <h2>Observations on ${esc(m.stage || 'DPR')} ${m.revision ? '(' + esc(m.revision) + ')' : ''} — ${esc(m.nh_number || p.project_id)}</h2>
        <div class="sub">${esc(m.section || '')}${m.state ? ', ' + esc(m.state) : ''}${m.length_km ? ' · ' + esc(m.length_km) + ' km' : ''}${m.mode ? ' · ' + esc(m.mode) : ''}${m.consultant ? '<br>DPR Consultant: ' + esc(m.consultant) : ''}</div>
        <p style="font-family:var(--sans);font-size:12.5px">The DPR submission (${(rep.documents_checked || []).length} documents, audit of ${esc(fmtDate(rep.generated_at))}) has been examined.
        ${incl.length} observation(s) are listed below for compliance. Each cites the document, page / sheet and the value relied upon; the consultant shall furnish point-wise compliance in the column provided.
        ${outcomeTxt ? `<br><b>Outcome recorded:</b> ${esc(outcomeTxt)}${m.decision_note ? ' — ' + esc(m.decision_note) : ''}` : ''}</p>
        ${rd.missing.length ? `<h3>A. Deliverables not submitted</h3><table><thead><tr><th style="width:36px">S.No.</th><th>Deliverable</th><th>Requirement</th><th style="width:24%">Consultant’s compliance</th></tr></thead><tbody>${rd.missing.map((c, i) => `<tr><td>${i + 1}</td><td>${esc(c.deliverable)}</td><td>${esc(c.standard_ref)}</td><td></td></tr>`).join('')}</tbody></table>` : ''}
        <h3>${rd.missing.length ? 'B. ' : ''}Technical observations</h3>
        ${incl.length ? [...groups.entries()].map(([g, os]) => `<div style="font-family:var(--sans);font-weight:600;font-size:12.5px;margin-top:12px">${esc(g)}</div>
          <table><thead><tr><th style="width:36px">S.No.</th><th style="width:70px">Severity</th><th>Observation</th><th style="width:24%">Reference & value relied upon</th><th style="width:20%">Action required</th><th style="width:16%">Consultant’s compliance</th><th style="width:12%">NHAI remarks</th></tr></thead><tbody>
          ${os.map((o) => { n++; return `<tr><td>${n}</td><td>${esc(o.sev)}${o.review_status === 'PENDING_OFFICER_REVIEW' ? '<br><i>DRAFT</i>' : ''}</td><td><b>${esc(o.title)}</b><br>${esc(o.description)}${o.officer_note ? `<br><i>Officer: ${esc(o.officer_note)}</i>` : ''}</td>
            <td>${esc(shortDoc(o.docA))} ${esc(locOf(o.evidence_a))}: “${esc(String(o.evidence_a?.raw_value || '').slice(0, 140))}”${o.evidence_b?.doc_name ? `<br>${o.bIsStd ? 'Requirement' : 'vs'}: ${esc(o.evidence_b.doc_name)} ${esc(locOf(o.evidence_b))}` : ''}${o.delta ? `<br>Δ ${esc(o.delta)}` : ''}<br><span style="color:#777">[${esc(o.obs_id)}]</span></td>
            <td>${esc(o.suggested_action)}</td><td></td><td></td></tr>`; }).join('')}</tbody></table>`).join('') : '<p style="font-family:var(--sans);font-size:12.5px;color:#777">No observations confirmed yet. Confirm findings in the review stage, or tick “include unreviewed findings” to preview a draft.</p>'}
        <div class="foot">Prepared with the DPR Appraisal Desk. Findings are produced by deterministic cross-document checks with cited evidence and were ${S.memoPending ? 'in part not yet' : ''} reviewed by the appraising officer (${esc(S.role)}). Machine-generated content is not a substitute for the officer’s technical judgement.</div>
      </div>`;
    }
  }
  function stripDerived(rep) {
    return { ...rep, observations: rep.observations.map(({ sev, suiteId, docA, docB, bIsStd, ch, struct, ...o }) => o) };
  }
  function toCsv(rep) {
    const cols = ['obs_id', 'severity', 'officer_severity', 'suite', 'title', 'description', 'evidence_a', 'evidence_b', 'delta', 'chainage', 'suggested_action', 'review_status', 'officer_note', 'reviewed_by', 'reviewed_at'];
    const ev = (e) => (e && e.doc_name ? `${e.doc_name} | ${locOf(e)} | ${e.raw_value || ''}` : '');
    const q = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    return '﻿' + [cols.join(','), ...rep.observations.map((o) => [o.obs_id, o.severity, o.officer_severity, o.suite, o.title, o.description, ev(o.evidence_a), ev(o.evidence_b), o.delta, o.ch ? fmtCh(o.ch.from) + (o.ch.to !== o.ch.from ? '-' + fmtCh(o.ch.to) : '') : '', o.suggested_action, o.review_status, o.officer_note, o.reviewed_by, o.reviewed_at].map(q).join(','))].join('\r\n');
  }
  function download(name, text, type) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type }));
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // ------------------------------------------------------------------ floating Aagento Dual-KB chat
  const C = { open: false, max: false, pid: '', book: '', manualProj: false, img: null, urls: [], busy: false };

  function fmtAnswer(s) {
    return esc(s)
      .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
      .replace(/\[(\d+)\]/g, '<span class="tag" style="padding:0 4px">[$1]</span>');
  }
  function renderChatWelcome() {
    const log = $('#chatLog');
    if (log.children.length) return;
    const starters = [
      'Summarize critical discrepancies in this DPR',
      'Check TCS & carriageway width requirements',
      'Which mandatory deliverables are missing?',
    ];
    log.innerHTML = `<div class="chat-welcome">Ask across the selected DPR documents and the IRC / MoRTH / NHAI standards library. Attach a drawing or cross-section with <b>+</b> if needed.
      <div class="chat-starters">${starters.map((q) => `<button type="button" data-q="${esc(q)}">${esc(q)}</button>`).join('')}</div></div>`;
    $$('[data-q]', log).forEach((b) => b.addEventListener('click', () => sendChat(b.dataset.q)));
  }
  async function loadChatDocs(pid) {
    const docSel = $('#chatDoc');
    docSel.innerHTML = '<option value="">Loading documents…</option>';
    const baseOpts = '<option value="">All project docs + Standards KB</option><option value="__standards__">Standards KB only (IRC/MoRTH)</option>';
    if (!pid) { docSel.innerHTML = '<option value="__standards__">Standards KB only (IRC/MoRTH)</option>'; C.book = '__standards__'; return; }
    try {
      const res = await store.books(pid);
      const books = res.books || [];
      docSel.innerHTML = baseOpts + books.map((b) => `<option value="${esc(b.book_slug)}">${esc(b.book_title)} (${b.indexed_pages ?? 0}p)</option>`).join('');
      if ([...docSel.options].some((o) => o.value === C.book)) docSel.value = C.book;
      else { C.book = ''; docSel.value = ''; }
    } catch {
      docSel.innerHTML = baseOpts;
      C.book = '';
    }
  }
  async function refreshChatScope() {
    if (!store.live) return;
    const projSel = $('#chatProj');
    try {
      const res = await api('/api/desk/projects');
      const list = res.projects || [];
      if (!list.length) {
        projSel.innerHTML = '<option value="">No project (Standards KB)</option>';
        C.pid = '';
        await loadChatDocs('');
        return;
      }
      projSel.innerHTML = list.map((p) => {
        const lbl = p.meta?.nh_number ? `${p.meta.nh_number} · ${p.project_id}` : p.project_id;
        return `<option value="${esc(p.project_id)}">${esc(lbl)}</option>`;
      }).join('');
      const has = (id) => id && list.some((p) => p.project_id === id);
      if (!has(C.pid)) {
        C.pid = (S.pid && S.pid !== DEMO_ID && has(S.pid)) ? S.pid : list[0].project_id;
        C.book = '';
      }
      projSel.value = C.pid;
      await loadChatDocs(C.pid);
    } catch {
      projSel.innerHTML = '<option value="">Unavailable</option>';
    }
  }
  function syncChatLayout() {
    $('#chatBox').classList.toggle('max', C.max);
    document.body.classList.toggle('chat-docked', C.open && C.max);
    const mb = $('#chatMax');
    if (mb) {
      mb.setAttribute('aria-pressed', String(C.max));
      mb.title = C.max ? 'Restore compact popup' : 'Dock to side (view alongside project)';
    }
    requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
  }
  function setChatMax(max) {
    C.max = !!max;
    syncChatLayout();
  }
  function setChatOpen(open) {
    C.open = open;
    $('#chatBox').hidden = !open;
    $('#chatFab').setAttribute('aria-expanded', String(open));
    syncChatLayout();
    if (open) {
      renderChatWelcome();
      refreshChatScope();
      $('#chatIn').focus();
    }
  }
  function clearChatImage() {
    C.img = null;
    $('#chatImgIn').value = '';
    const bar = $('#chatImgBar');
    bar.hidden = true;
    bar.innerHTML = '';
  }
  function clearChat() {
    C.urls.forEach((u) => URL.revokeObjectURL(u));
    C.urls = [];
    $('#chatLog').innerHTML = '';
    clearChatImage();
    renderChatWelcome();
  }
  async function sendChat(overrideText) {
    const inp = $('#chatIn');
    const q = (overrideText ?? inp.value).trim();
    const img = C.img;
    if ((!q && !img) || C.busy) return;
    C.busy = true;
    $('#chatSend').disabled = true;
    const log = $('#chatLog');
    const wel = $('.chat-welcome', log);
    if (wel) wel.remove();
    const me = document.createElement('div');
    me.className = 'chat-msg me';
    let thumbHtml = '';
    if (img) {
      const u = URL.createObjectURL(img);
      C.urls.push(u);
      thumbHtml = `<img class="chat-thumb" src="${u}" alt="${esc(img.name)}">`;
    }
    me.innerHTML = `${thumbHtml}${esc(q || `[Image: ${img?.name}]`)}`;
    log.append(me);
    if (overrideText == null) inp.value = '';
    clearChatImage();
    const bot = document.createElement('div');
    bot.className = 'chat-msg bot';
    bot.innerHTML = '<div class="row muted"><span class="spin"></span> Searching DPR &amp; IRC/MoRTH knowledge bases…</div>';
    log.append(bot);
    log.scrollTop = log.scrollHeight;
    try {
      const r = await store.ask({ project: C.pid, query: q, bookSlug: C.book, image: img });
      const ps = r.passages || [];
      const ms = r.timings_ms?.total != null ? ` · ${r.timings_ms.total} ms` : '';
      const cites = ps.length ? `<details class="chat-cites"><summary>${ps.length} grounded source(s)${ms}</summary>${ps.slice(0, 6).map((x) => `<div class="chat-cite-item"><div class="src">[${esc(x.n)}] ${esc(x.book_title)} · p. ${esc(x.page_number)}</div>${esc(String(x.text || '').slice(0, 320))}</div>`).join('')}</details>` : '';
      bot.innerHTML = `<div class="chat-ans">${fmtAnswer(r.answer || 'No grounded answer returned.')}</div>${cites}`;
    } catch (e) {
      bot.innerHTML = `<div class="muted">Chat failed: ${esc(e.message)}</div>`;
    } finally {
      C.busy = false;
      $('#chatSend').disabled = false;
      log.scrollTop = log.scrollHeight;
    }
  }
  $('#chatFab').addEventListener('click', () => setChatOpen(!C.open));
  $('#chatClose').addEventListener('click', () => setChatOpen(false));
  $('#chatMax').addEventListener('click', () => setChatMax(!C.max));
  $('#chatClear').addEventListener('click', clearChat);
  $('#chatProj').addEventListener('change', (e) => {
    C.pid = e.target.value;
    C.manualProj = true;
    C.book = '';
    loadChatDocs(C.pid);
  });
  $('#chatDoc').addEventListener('change', (e) => { C.book = e.target.value; });
  $('#chatImgBtn').addEventListener('click', () => $('#chatImgIn').click());
  $('#chatImgIn').addEventListener('change', (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    C.img = f;
    const u = URL.createObjectURL(f);
    C.urls.push(u);
    const bar = $('#chatImgBar');
    bar.hidden = false;
    bar.innerHTML = `<img src="${u}" alt=""><span class="fn grow">${esc(f.name)}</span><button type="button" class="btn sm ghost" id="chatImgRm" aria-label="Remove image">×</button>`;
    $('#chatImgRm').onclick = clearChatImage;
  });
  $('#chatForm').addEventListener('submit', (e) => { e.preventDefault(); sendChat(); });
  $('#chatIn').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); }
  });

  // ------------------------------------------------------------------ keyboard
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && C.open && e.target.closest('#chatBox')) { setChatOpen(false); return; }
    if (e.target.closest('#chatBox')) return;
    if (route().stage !== 'review' || S.lens !== 'queue' || !S.proj?.report) return;
    if (e.target.matches('input, textarea, select') || e.ctrlKey || e.metaKey || e.altKey) {
      if (e.key === 'Escape') e.target.blur();
      return;
    }
    const items = S._items || [];
    const idx = items.findIndex((o) => o.obs_id === S.sel);
    const k = e.key.toLowerCase();
    if (k === 'j' || k === 'arrowdown') { e.preventDefault(); if (items[idx + 1]) S._select(items[idx + 1].obs_id); }
    else if (k === 'k' || k === 'arrowup') { e.preventDefault(); if (items[idx - 1]) S._select(items[idx - 1].obs_id); }
    else if (k === '/') { e.preventDefault(); $('#qSearch')?.focus(); }
    else if (k === 'n') { e.preventDefault(); $('#note')?.focus(); }
    else if (k === 'x' && S.sel) { S.checked.has(S.sel) ? S.checked.delete(S.sel) : S.checked.add(S.sel); renderReview($('#main'), S.proj); }
    else if (S.sel && { c: 1, d: 1, r: 1, u: 1 }[k]) {
      e.preventDefault();
      const map = { c: 'CONFIRMED_BY_OFFICER', d: 'DISMISSED_BY_OFFICER', r: 'REFERRED_TO_EXPERT', u: 'PENDING_OFFICER_REVIEW' };
      S._decide([S.sel], { review_status: map[k], officer_note: $('#note')?.value ?? '' });
    }
  });

  // ------------------------------------------------------------------ boot
  $('#roleSel').value = S.role;
  $('#roleSel').addEventListener('change', (e) => {
    S.role = e.target.value;
    localStorage.setItem('dpr-desk-role', S.role);
    S._roleApplied = false;
    if (S.role !== 'Domain Expert' && S.f.status === 'REFERRED_TO_EXPERT') S.f.status = '';
    toast(`Acting as ${S.role}`);
    if (route().stage === 'review') render();
  });
  window.addEventListener('hashchange', render);
  window.addEventListener('resize', () => { if (S.lens === 'corridor' && route().stage === 'review') { clearTimeout(S._rz); S._rz = setTimeout(render, 150); } });
  store.init().then(async () => {
    const st = await store.llm();
    if (st) store.llmLabel = st.provider === 'vertex' ? `${(st.models || [])[0] || 'Gemini'} · Vertex ADC` : st.provider === 'offline' ? 'deterministic only' : st.provider;
    render();
  });
})();
