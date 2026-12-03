/* NHAI Highways & Bridges KB (Qdrant + Cross-PDF KG + Multimodal RAG) UI integration.
   Loaded before app.js; uses app.js helpers ($, $$, esc, api, pill, toast, go, S) at call time. */
"use strict";

const BR = {
  enabled: false,
  askMode: "bridge", // "bridge" | "tenant"
  projectId: "",
  projects: [],
  inFlight: false,
  pendingImg: null,
  pendingImgUrl: null,
  ingestFiles: [],
  ingestPollTimer: null,
  byDomain: {
    highways: { health: null, books: [], sections: null, dprFolders: [], counts: null, scopeTier: "all", bookSlug: "", turns: [], sel: null },
  },
};

function brActiveProject() {
  if (typeof VAL !== "undefined" && VAL.projectId) return VAL.projectId;
  if (BR.projectId) return BR.projectId;
  try { return localStorage.getItem("nhai.project") || ""; } catch (_) { return ""; }
}

function brSetActiveProject(proj) {
  const p = String(proj || "").trim();
  BR.projectId = p;
  if (typeof VAL !== "undefined") VAL.projectId = p;
  try { if (p) localStorage.setItem("nhai.project", p); } catch (_) { }
}

function brDomain() {
  return "highways";
}

function brDom() {
  if (!BR.byDomain.highways) {
    BR.byDomain.highways = { health: null, books: [], sections: null, dprFolders: [], counts: null, scopeTier: "all", bookSlug: "", turns: [], sel: null };
  }
  return BR.byDomain.highways;
}

for (const prop of ["health", "books", "sections", "dprFolders", "counts", "scopeTier", "bookSlug", "turns", "sel"]) {
  Object.defineProperty(BR, prop, {
    get() { return brDom()[prop]; },
    set(v) { brDom()[prop] = v; },
  });
}

const BR_SUGGEST_BY_DOMAIN = {
  highways: [
    ["IRC:6 live loads (70R / Class A)", "According to the indexed IRC:6 highway bridge standards, what live load combinations (Class 70R, Class A, SV) apply?"],
    ["IRC:112 concrete & durability", "What minimum concrete grades, cover, and crack width limits are specified in the indexed IRC:112 documents?"],
    ["MoRTH & IRC:37 pavement", "Summarize the flexible pavement design criteria (CBR, MSA, bituminous crust) in the indexed NHAI/IRC:37 manuals."],
    ["VUP & flyover clearances", "What vertical clearances and carriageway widths are required for NHAI VUPs, flyovers, and ROBs per IRC:SP:84/SP:87?"],
    ["Schedule-D & NH-753B deviations", "List the approved speed-deviation stretches and governing circulars in Schedule D of NH-753B."],
  ],
};

function brSuggestList(dom = brDomain()) {
  const dm = typeof S !== "undefined" ? S.domainsMeta?.[dom] : null;
  if (dm?.ask_suggestions?.length) {
    return dm.ask_suggestions.map((x) => [x.label, x.prompt]);
  }
  return BR_SUGGEST_BY_DOMAIN.highways;
}

function brStopPolling() {
  if (BR.ingestPollTimer) {
    clearInterval(BR.ingestPollTimer);
    BR.ingestPollTimer = null;
  }
}

function brFmtBytes(bytes) {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

async function brRefreshCatalog(fetchHealth = false, dom = brDomain()) {
  if (!BR.enabled) return;
  try {
    const activeProj = brActiveProject();
    const q = `domain=${encodeURIComponent(dom)}${activeProj ? `&project=${encodeURIComponent(activeProj)}` : ""}`;
    const reqs = [
      api(`/api/bridge/books?${q}`),
      api(`/api/domains${activeProj ? `?project=${encodeURIComponent(activeProj)}` : ""}`).catch(() => null),
    ];
    if (fetchHealth) reqs.push(fetch(`/api/bridge/health?${q}`).then((r) => r.json()).catch(() => null));
    const [bData, dData, hData] = await Promise.all(reqs);
    const st = brDom(dom);
    if (bData?.project_id) brSetActiveProject(bData.project_id);
    if (Array.isArray(bData?.projects)) BR.projects = bData.projects;
    if (typeof S !== "undefined" && Array.isArray(dData?.domains)) {
      S.domainsMeta = S.domainsMeta || {};
      dData.domains.forEach((d) => { S.domainsMeta[d.id] = d; });
    }
    st.books = bData?.books || [];
    st.projectFiles = bData?.project_files || [];
    st.activeJob = bData?.active_job || null;
    st.sections = bData?.sections || null;
    st.dprFolders = bData?.dpr_folders || [];
    st.counts = bData?.counts || null;
    if (hData) st.health = hData;
    const badgeEl = $("#domCountHighways");
    if (badgeEl) {
      badgeEl.textContent = `${st.books.length} docs`;
    }
  } catch (_) { }
}

function brOpenImageModal(src, title, caption) {
  const dlg = $("#bridgeImageModal");
  if (!dlg) return;
  $("#bridgeImgTitle").textContent = title || "Source Media Preview";
  $("#bridgeImgCaption").textContent = caption || "";
  const img = $("#bridgeImgEl");
  img.src = src;
  img.alt = caption || title || "Indexed PDF page or engineering drawing";
  dlg.showModal();
}

function brInitModal() {
  const dlg = $("#bridgeImageModal");
  if (!dlg) return;
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const outside = (e) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let downOut = false;
    dlg.addEventListener("pointerdown", (e) => { downOut = outside(e); });
    dlg.addEventListener("pointerup", (e) => { if (downOut && outside(e)) dlg.close(); downOut = false; });
  }
  dlg.addEventListener("close", () => { dlg.returnValue = ""; });
  const closeBtn = $("#bridgeImgClose");
  if (closeBtn) closeBtn.onclick = () => dlg.close("close");
}

function brRenderFormattedAnswer(text) {
  const cleaned = String(text || "").replace(/`+\s*(\[\d{1,2}(?:\s*,\s*\d{1,2})*\])\s*`+/g, "$1");
  const lines = cleaned.split(/\r?\n/);
  const inlineFmt = (seg) =>
    esc(seg)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\[(\d{1,2}(?:\s*,\s*\d{1,2})*)\]/g, (_, nums) =>
        nums
          .split(",")
          .map((n) => n.trim())
          .filter(Boolean)
          .map((n) => `<span class="cite" data-n="${esc(n)}">${esc(n)}</span>`)
          .join("")
      );
  let html = "";
  let inList = false;
  for (const raw of lines) {
    const t = raw.trim();
    if (!t) {
      if (inList) { html += "</ul>"; inList = false; }
      continue;
    }
    if (/^#{1,6}\s+/.test(t)) {
      if (inList) { html += "</ul>"; inList = false; }
      html += `<p class="br-ans-h">${inlineFmt(t.replace(/^#{1,6}\s+/, ""))}</p>`;
    } else if (/^[-*•]\s+/.test(t)) {
      if (!inList) { html += "<ul class='br-ans-ul'>"; inList = true; }
      html += `<li>${inlineFmt(t.replace(/^[-*•]\s+/, ""))}</li>`;
    } else {
      if (inList) { html += "</ul>"; inList = false; }
      html += `<p>${inlineFmt(t)}</p>`;
    }
  }
  if (inList) html += "</ul>";
  return html;
}

/* ------------------------------------------------------------ Ask: Bridge KB mode */

function brClearPendingImg() {
  if (BR.pendingImgUrl) {
    URL.revokeObjectURL(BR.pendingImgUrl);
    BR.pendingImgUrl = null;
  }
  BR.pendingImg = null;
  const inp = $("#brImgInput");
  if (inp) inp.value = "";
  const wrap = $("#brImgPreviewWrap");
  if (wrap) wrap.hidden = true;
}

function brSetPendingImg(file) {
  if (!file || !file.type.startsWith("image/")) {
    toast("Please choose a valid image file (PNG, JPEG, WEBP, or GIF).");
    return;
  }
  brClearPendingImg();
  BR.pendingImg = file;
  BR.pendingImgUrl = URL.createObjectURL(file);
  const img = $("#brImgPreview");
  if (img) {
    img.src = BR.pendingImgUrl;
    img.alt = `Preview of attached image ${file.name || "pasted image"}`;
  }
  const nm = $("#brImgName");
  if (nm) nm.textContent = `${file.name || "pasted-image.png"} · ${brFmtBytes(file.size)}`;
  const wrap = $("#brImgPreviewWrap");
  if (wrap) wrap.hidden = false;
}

function brBuildScopeOptionsHtml(st) {
  const books = st.books || [];
  return `
    <option value="" ${!st.bookSlug ? "selected" : ""}>All ${books.length} Highways Document(s)</option>
    ${books.map((b) => `<option value="${esc(b.book_slug)}" ${b.book_slug === st.bookSlug ? "selected" : ""}>${esc(b.book_title)} (${b.indexed_pages}p)</option>`).join("")}
  `;
}

async function renderBridgeAskPane(container) {
  const gen = typeof S !== "undefined" ? S._renderGen : 0;
  const dom = brDomain();
  const dm = (typeof S !== "undefined" && S.domainsMeta?.[dom]) || {};
  const domName = dm.name || "Highways & Bridges (NHAI)";
  const domShort = dm.short_label || "Highways";
  const prefix = dm.collection_prefix || "hwy_";
  const st = brDom(dom);
  await brRefreshCatalog(false, dom);
  if (!container.isConnected || (typeof S !== "undefined" && S._renderGen !== gen)) return;
  const nBooks = st.books.length;
  const suggests = brSuggestList(dom);

  container.innerHTML = `
  <div class="grid2">
    <div class="stack">
      <div>
        <div class="eyebrow">${esc(dm.ask_eyebrow || `${domName} KB · Qdrant (${prefix}*) + KG`)}</div>
        <h1>${esc(dm.ask_headline || `Ask the ${domName} knowledge base`)}</h1>
        <p class="lede">${esc(dm.ask_lede || `Multimodal RAG strictly grounded in indexed ${domName} manuals & DPRs (${nBooks} doc(s) in Qdrant ${prefix}* + KG).`)}</p>
      </div>
      ${nBooks === 0 ? `
        <div class="banner abst">
          <b>${esc(domName)} corpus has 0 indexed documents yet (<code>${esc(prefix)}*</code> on Qdrant).</b>
          Upload NHAI, IRC, or MoRTH documents to start grounded querying.
          <div style="margin-top:8px"><button type="button" class="btn accent sm" id="brEmptyUploadBtn">+ Upload ${esc(domShort)} Corpus</button></div>
        </div>` : ""}
      <div class="card br-scope-bar">
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <label for="brAskProjSel" class="eyebrow" style="margin:0">Project</label>
          <select id="brAskProjSel" style="min-width:130px">
            ${(BR.projects.length ? BR.projects : [brActiveProject() || "NH-753B"]).map((p) => `<option value="${esc(p)}" ${p === brActiveProject() ? "selected" : ""}>${esc(p)}</option>`).join("")}
          </select>
          <label for="bridgeBookSel" class="eyebrow" style="margin:0">Scope</label>
          <select id="bridgeBookSel" style="flex:1;min-width:200px">
            <option value="">All ${nBooks} ${esc(brActiveProject())} Docs + Standards KB (IRC/MoRTH)</option>
            <option value="__standards__" ${st.bookSlug === "__standards__" ? "selected" : ""}>[Standards KB Only] IRC / MoRTH / NHAI Circulars</option>
            ${st.books.map((b) => `<option value="${esc(b.book_slug)}" ${b.book_slug === st.bookSlug ? "selected" : ""}>${b.source_group === "uploaded" ? "[Project] " : ""}${esc(b.book_title)} (${b.indexed_pages}p)</option>`).join("")}
          </select>
          <button type="button" class="btn ghost sm" id="brInspectBooksBtn">Indexed Docs (${nBooks})</button>
          <button type="button" class="btn ghost sm" id="brOpenUploadBtn">+ Upload Docs</button>
        </div>
        <div class="row" style="margin-top:8px">
          <label class="inline-check" style="margin:0"><input type="checkbox" id="brMultiTurn" ${BR.multiTurn !== false ? "checked" : ""}> Use sanitized chat history</label>
          <span class="spacer"></span>
          <button type="button" class="btn ghost sm" id="brNewChatBtn">New conversation</button>
        </div>
      </div>
      <form class="askbox" id="brAskForm">
        <div id="brImgPreviewWrap" class="br-img-preview" ${BR.pendingImg ? "" : "hidden"}>
          <img id="brImgPreview" ${BR.pendingImgUrl ? `src="${esc(BR.pendingImgUrl)}"` : ""} alt="Attached query image" width="56" height="56">
          <span id="brImgName" class="mono muted">${BR.pendingImg ? esc(`${BR.pendingImg.name} · ${brFmtBytes(BR.pendingImg.size)}`) : ""}</span>
          <span class="spacer"></span>
          <button type="button" class="btn ghost sm" id="brClearImgBtn">Remove image</button>
        </div>
        <textarea id="brQ" placeholder="${esc(dm.ask_placeholder || "Ask an engineering question, or paste/drop a drawing or site photo…")}" rows="2"></textarea>
        <div class="row">
          <input type="file" id="brImgInput" class="visually-hidden" accept="image/png,image/jpeg,image/webp,image/gif">
          <label for="brImgInput" class="btn ghost sm" style="cursor:pointer">Attach Image</label>
          <span class="mono muted" style="font-size:11px">${esc(domShort)} Qdrant (${esc(prefix)}*) + KG</span>
          <span class="spacer"></span>
          <button class="btn accent" id="brAskBtn" type="submit">Ask ${esc(domShort)} KB</button>
        </div>
      </form>
      <div class="suggest">${suggests.map((s, i) => `<button data-brs="${i}" type="button">${esc(s[0])}</button>`).join("")}</div>
      <div class="stack" id="brTurns"></div>
    </div>
    <div class="stack" id="brEvidence"><div class="empty">Verification, Guardrails Audit, Qdrant point IDs, Knowledge Graph paths, and source PDF/drawing renders appear here.</div></div>
  </div>`;

  const emptyUp = $("#brEmptyUploadBtn");
  if (emptyUp) emptyUp.onclick = () => { go("validation"); };
  const askProjEl = $("#brAskProjSel");
  if (askProjEl) {
    askProjEl.onchange = () => {
      brSetActiveProject(askProjEl.value);
      st.bookSlug = "";
      if (typeof VAL !== "undefined") VAL.reports.highways = null;
      refreshSideFoot();
      renderBridgeAskPane(container);
    };
  }
  const tierEl = $("#bridgeScopeTier");
  const bookSelEl = $("#bridgeBookSel");
  if (tierEl && bookSelEl) {
    tierEl.onchange = (e) => {
      st.scopeTier = e.target.value;
      st.bookSlug = st.scopeTier === "kb_dprs" ? "__corpus__:dpr" : (st.scopeTier === "kb_civilBooks" ? "__corpus__:book" : "");
      bookSelEl.innerHTML = brBuildScopeOptionsHtml(st);
      bookSelEl.value = st.bookSlug;
    };
  }
  if (bookSelEl) bookSelEl.onchange = (e) => { st.bookSlug = e.target.value; };
  $("#brMultiTurn").onchange = (e) => { BR.multiTurn = e.target.checked; };
  $("#brInspectBooksBtn").onclick = () => { go("library"); };
  $("#brOpenUploadBtn").onclick = () => { go("validation"); };
  $("#brNewChatBtn").onclick = () => {
    st.turns = [];
    st.sel = null;
    brClearPendingImg();
    brRenderTurns();
    brRenderEvidence(null);
    toast(`Started a new ${domShort} KB conversation.`);
  };
  $("#brImgInput").onchange = (e) => { if (e.target.files?.[0]) brSetPendingImg(e.target.files[0]); };
  $("#brClearImgBtn").onclick = () => brClearPendingImg();

  const askBox = $("#brAskForm");
  askBox.onsubmit = (e) => { e.preventDefault(); brDoAsk(); };
  askBox.addEventListener("dragover", (e) => { e.preventDefault(); askBox.classList.add("br-drag"); });
  askBox.addEventListener("dragleave", () => askBox.classList.remove("br-drag"));
  askBox.addEventListener("drop", (e) => {
    e.preventDefault();
    askBox.classList.remove("br-drag");
    const f = e.dataTransfer?.files?.[0];
    if (f) brSetPendingImg(f);
  });
  $("#brQ").addEventListener("paste", (e) => {
    for (const item of e.clipboardData?.items || []) {
      if (item.type.startsWith("image/")) {
        const f = item.getAsFile();
        if (f) { brSetPendingImg(f); break; }
      }
    }
  });
  $("#brQ").onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      brDoAsk();
    }
  };
  $$("[data-brs]", container).forEach((b) => (b.onclick = () => {
    $("#brQ").value = suggests[+b.dataset.brs][1];
    brDoAsk();
  }));

  brRenderTurns();
  if (st.sel !== null && st.turns[st.sel]) brRenderEvidence(st.turns[st.sel]);
}

function brRenderTurns() {
  const box = $("#brTurns");
  if (!box) return;
  box.innerHTML = BR.turns.slice().reverse().map((t, ri) => {
    const i = BR.turns.length - 1 - ri;
    const r = t.res;
    let banner = "";
    if (t.err) banner = `<div class="banner block">Request failed: ${esc(t.err)}</div>`;
    else if (r?.blocked) banner = `<div class="banner block">Blocked by input guardrail (${esc(r.blocked_category || "policy")}).</div>`;
    else if (r?.abstained) banner = `<div class="banner abst">Abstained strictly (${esc(r.refusal_reason || "insufficient indexed evidence")}).</div>`;
    const faith = r?.verification?.faithfulness;
    const fCls = faith >= 0.9 ? "ok" : faith >= 0.6 ? "warn" : "bad";
    return `<div class="turn ${BR.sel === i ? "br-turn-sel" : ""}" data-bi="${i}">
      <div class="q">${esc(t.q || "[Image query]")} ${t.bookLabel ? `<span class="chip">${esc(t.bookLabel)}</span>` : ""}</div>
      ${t.imgDataUrl ? `<img class="br-turn-img" src="${esc(t.imgDataUrl)}" alt="Uploaded query image">` : ""}
      ${banner}
      <div class="answer ${r?.abstained ? "abstain" : ""}">${r ? brRenderFormattedAnswer(r.answer) : t.err ? "" : '<span class="spin"></span> Searching Qdrant collections + Knowledge Graph &amp; verifying citations…<span class="br-elapsed mono muted"></span>'}</div>
      ${r ? `<div class="notice">
        ${pill(r.route || "search", "violet")}
        ${!r.blocked && typeof faith === "number" ? pill(`faithfulness ${Math.round(faith * 100)}%`, fCls) : ""}
        ${r.retrieval?.retrieval_mode === "offline_sqlite_kg" || r.retrieval?.qdrant_offline ? pill("SQLite + KG offline fallback", "warn") : ""}
        ${r.cache_hit ? pill("cache hit", "neutral") : ""}
        <span class="mono">${esc(r.model || "")}</span>
        <span class="mono">${r.timings_ms?.total !== undefined ? r.timings_ms.total + " ms" : ""}</span>
        <span class="spacer"></span>
        <button type="button" class="btn ghost sm" data-bev="${i}">Evidence &amp; KG</button>
      </div><div class="notice" style="border:0;padding:0;margin-top:4px">${esc(r.notice || "")}</div>` : ""}
    </div>`;
  }).join("");

  $$(".cite", box).forEach((c) => (c.onclick = (e) => {
    const i = +e.target.closest(".turn").dataset.bi;
    BR.sel = i;
    brRenderTurns();
    brRenderEvidence(BR.turns[i], +c.dataset.n);
  }));
  $$("[data-bev]", box).forEach((b) => (b.onclick = () => {
    BR.sel = +b.dataset.bev;
    brRenderTurns();
    brRenderEvidence(BR.turns[BR.sel]);
  }));
}

function brRenderEvidence(turn, hlN = null) {
  const box = $("#brEvidence");
  if (!box) return;
  if (!turn || (!turn.res && !turn.err)) {
    box.innerHTML = `<div class="empty">Verification, Guardrails Audit, Qdrant point IDs, Knowledge Graph paths, and source PDF/drawing renders appear here.</div>`;
    return;
  }
  if (turn.err) {
    box.innerHTML = `<div class="card"><h2>Error</h2><p class="muted">${esc(turn.err)}</p></div>`;
    return;
  }
  const r = turn.res;
  const passages = r.passages || [];
  const cited = new Set((r.citations || []).map((c) => Number(c.n)));
  const v = r.verification || {};
  let html = "";

  if (!r.blocked) {
    const pct = Math.round((v.faithfulness || 0) * 100);
    const sents = v.sentences || [];
    html += `<div class="card"><div class="row"><h2 style="margin:0">Output Verification</h2><span class="spacer"></span>${pill(v.passed ? "verified" : "failed", v.passed ? "ok" : "warn")}</div>
      <div class="row" style="margin:10px 0 6px"><div class="meter" style="flex:1"><div style="width:${pct}%"></div></div><span class="mono">${pct}% supported</span></div>
      <div class="steps">${sents.length ? sents.map((s) => {
      const extra = [
        s.citations?.length ? `[${s.citations.join(",")}]` : "uncited",
        `support=${s.support}`,
        s.numbers_not_in_source?.length ? `ungrounded: ${s.numbers_not_in_source.join(", ")}` : "",
        s.cited && s.polarity_ok === false ? "polarity mismatch" : "",
        s.cited && s.quantifier_ok === false ? "bound mismatch" : "",
      ].filter(Boolean).join(" · ");
      return `<div class="s"><span class="dot ${s.supported ? "" : "b"}"></span><div>${esc(s.sentence)} <span class="mono muted">(${esc(extra)})</span></div></div>`;
    }).join("") : `<span class="muted">${r.abstained ? "Abstained safely — no ungrounded claims emitted." : "No factual sentences checked."}</span>`}</div></div>`;
  }

  const g = r.guardrails || [];
  html += `<div class="card"><h2>Guardrails Audit</h2><div class="steps">${g.length ? g.map((e) => {
    const msg = e.result || (e.score !== undefined ? `score=${e.score}` : e.verdict || "");
    const warn = /block|abstain|flagged|redacted|missing/i.test(`${e.check} ${msg}`);
    return `<div class="s"><span class="dot ${warn ? "w" : ""}"></span><div><span class="mono">${esc(e.layer)} · ${esc(e.check)}</span> ${esc(msg)}</div></div>`;
  }).join("") : '<div class="s"><span class="dot"></span><div>All guardrails passed.</div></div>'}</div></div>`;

  html += `<div><div class="row"><h2 style="margin:0">Retrieved Evidence (${passages.length})</h2><span class="spacer"></span><span class="mono muted">Qdrant + Cross-PDF KG</span></div></div>`;
  html += passages.length ? passages.map((p) => `
    <div class="passage ${cited.has(Number(p.n)) ? "cited" : ""} ${Number(hlN) === Number(p.n) ? "hl" : ""}" id="bp-${p.n}">
      <div class="ph"><span class="n">[${p.n}]</span><span class="t" data-br-book="${esc(p.book_slug)}">${esc(p.book_title || p.book_slug)}</span>
        ${pill(`p. ${p.page_number}`, "neutral")}
        ${pill(p.item_type === "drawing_multimodal" ? "drawing" : "page", "violet")}
        ${p.source_origin === "kg_expansion" ? pill("KG hop", "ok") : p.source_origin === "rare_term_match" ? pill("exact term", "info") : ""}
        ${p.masked ? pill("PII masked", "violet") : ""}</div>
      <div class="meta">dense=${esc(p.dense_score)} · lexical=${esc(p.lexical_score)} · ${esc(p.collection_name)} · point=${esc(p.point_id)}</div>
      ${p.kg_reason ? `<div class="meta" style="color:var(--blue)">KG path: ${esc(p.kg_reason)}</div>` : ""}
      ${p.kg_codes?.length ? `<div class="meta">Codes: ${esc(p.kg_codes.slice(0, 6).join(", "))}</div>` : ""}
      <div class="body">${esc(p.text || "")}</div>
      ${p.injection_flag ? `<div class="warn">⚠ Contains instruction-like text. Treated strictly as data.</div>` : ""}
      ${p.image_url ? `<div style="margin-top:8px"><button type="button" class="btn ghost sm br-thumb-btn" data-src="${esc(p.image_url)}" data-title="${esc(`${p.book_title} · p. ${p.page_number}`)}" data-cap="${esc(`Item: ${p.item_key} · Collection: ${p.collection_name} · Point: ${p.point_id}`)}"><img class="br-thumb" src="${esc(p.image_url)}" alt="${esc(`Preview of ${p.book_title} page ${p.page_number}`)}" loading="lazy"></button></div>` : ""}
    </div>`).join("") : `<div class="empty">No grounded passages passed the relevance gate.</div>`;

  const rt = r.retrieval || {};
  const at = r.agent_trace || null;
  if (at) {
    html += `<div class="card">
      <div class="row"><h2 style="margin:0">Agentic Multi-Hop Retrieval (${esc(at.hops_executed ?? 1)} hop)</h2><span class="spacer"></span>${pill(esc(r.retrieval_mode || rt.retrieval_mode || "qdrant"), "ok")}</div>
      <div class="steps" style="margin-top:8px">
        ${(at.sub_queries || []).map((sq) => `<div class="s"><span class="dot"></span><div><span class="mono">H${esc(sq.hop)} · ${esc(sq.target)}${sq.project_names?.length ? ` [${esc(sq.project_names.join(", "))}]` : ""}</span> — ${esc(sq.query)}${sq.rationale ? ` <span class="muted">(${esc(sq.rationale)})</span>` : ""}</div></div>`).join("")}
        ${(at.followup_rationale || []).length ? `<div class="s"><span class="dot w"></span><div><b>Gap check:</b> ${esc(at.followup_rationale.join(" · "))}</div></div>` : ""}
      </div>
    </div>`;
  }
  html += `<div class="card"><h2>Retrieval &amp; KG Trace</h2><dl class="kv">
    <dt>trace</dt><dd class="mono">${esc(r.trace_id)}</dd>
    <dt>mode</dt><dd>${esc(rt.retrieval_mode === "offline_sqlite_kg" ? "Local SQLite + KG (Qdrant offline fallback)" : "Hybrid Qdrant + KG")}</dd>
    <dt>collections</dt><dd>${esc(rt.searched_collections ?? 0)} Qdrant collections searched</dd>
    <dt>dense max</dt><dd class="mono">${esc(rt.max_dense_score ?? 0)} (floor ${esc(rt.dense_threshold ?? 0.44)})</dd>
    <dt>hits / KG</dt><dd>${esc(rt.seed_hits ?? 0)} vector seeds · ${esc(rt.kg_expanded_hits ?? 0)} KG expanded</dd>
    ${rt.query_matched_entities?.length ? `<dt>KG entities</dt><dd>${esc(rt.query_matched_entities.map((x) => x.canonical_name || x.entity_id || x).slice(0, 8).join(", "))}</dd>` : ""}
    <dt>models</dt><dd class="mono">${esc(r.embed_model)} · ${esc(r.model)}</dd>
    <dt>timings</dt><dd class="mono">${Object.entries(r.timings_ms || {}).map(([k, val]) => `${k} ${val}ms`).join(" · ")}</dd>
  </dl></div>`;

  box.innerHTML = html;
  $$("[data-br-book]", box).forEach((el) => (el.onclick = () => brOpenBookDrawer(el.dataset.brBook)));
  $$(".br-thumb-btn", box).forEach((btn) => (btn.onclick = () => brOpenImageModal(btn.dataset.src, btn.dataset.title, btn.dataset.cap)));
  if (hlN !== null) $(`#bp-${hlN}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
}

async function brDoAsk() {
  if (BR.inFlight) return;
  const dom = brDomain();
  const st = brDom(dom);
  const qEl = $("#brQ");
  const q = (qEl?.value || "").trim();
  const imgFile = BR.pendingImg;
  if (!q && !imgFile) {
    toast("Enter a question or attach an image first.");
    qEl?.focus();
    return;
  }
  const bookSlug = st.bookSlug || "";
  const bookObj = st.books.find((b) => b.book_slug === bookSlug);
  const domShort = "Highways";
  const bookLabel = bookObj ? bookObj.book_title : `All ${st.books.length} Highways Docs`;
  const history = BR.multiTurn !== false
    ? st.turns
      .filter((t) => t.res && !t.res.blocked && !t.res.abstained)
      .slice(-3)
      .flatMap((t) => [
        { role: "user", content: t.q || "[Image query]" },
        { role: "assistant", content: t.res.answer || "" },
      ])
    : [];

  let imgDataUrl = null;
  if (imgFile) {
    imgDataUrl = await new Promise((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => resolve(null);
      reader.readAsDataURL(imgFile);
    });
  }

  const turn = { q, bookSlug, bookLabel, imgDataUrl, res: null, err: null, startedAt: Date.now() };
  st.turns.push(turn);
  st.sel = st.turns.length - 1;

  const fd = new FormData();
  fd.append("domain", dom);
  fd.append("project", brActiveProject());
  fd.append("question", q);
  fd.append("book_slugs", bookSlug);
  fd.append("history", JSON.stringify(history));
  if (imgFile) fd.append("image", imgFile, imgFile.name || "query.png");

  if (qEl) qEl.value = "";
  brClearPendingImg();
  BR.inFlight = true;
  const btn = $("#brAskBtn");
  if (btn) btn.disabled = true;
  brRenderTurns();
  brRenderEvidence(turn);

  const timerId = setInterval(() => {
    const el = $(".br-elapsed");
    if (el) el.textContent = ` (${((Date.now() - turn.startedAt) / 1000).toFixed(1)}s)`;
  }, 200);

  try {
    const headers = S.user ? { "X-Smriti-User": S.user } : {};
    const resp = await fetch("/api/bridge/chat", { method: "POST", headers, body: fd });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    turn.res = data;
    brRenderTurns();
    brRenderEvidence(turn);
  } catch (err) {
    turn.err = err?.message || `Unexpected error contacting ${domShort} KB.`;
    brRenderTurns();
    brRenderEvidence(turn);
  } finally {
    clearInterval(timerId);
    BR.inFlight = false;
    if (btn) btn.disabled = false;
  }
}

/* ------------------------------------------------------------ Library: Indexed Books (Qdrant + KG) */

async function renderBridgeLibraryPane(container) {
  const gen = typeof S !== "undefined" ? S._renderGen : 0;
  const dom = brDomain();
  const dm = (typeof S !== "undefined" && S.domainsMeta?.[dom]) || {};
  const domName = dm.name || "Highways & Bridges (NHAI)";
  const prefix = dm.collection_prefix || "hwy_";
  await brRefreshCatalog(false, dom);
  if (!container.isConnected || (typeof S !== "undefined" && S._renderGen !== gen)) return;
  const st = brDom(dom);
  const h = st.health || {};
  const hasSplit = false;
  const civilBooks = st.books;
  const dprFolders = [];
  const pendingBooks = st.books.filter((b) => b.status === "pending_qdrant_sync");
  container.innerHTML = `
    <div class="grid3" style="margin-bottom:16px">
      <div class="card"><div class="stat">${esc(st.books.length)}</div><div class="stat-l">${esc(`${domName} DataBank Docs`)}</div></div>
      <div class="card"><div class="stat" id="brLibChunksStat">${esc(h.chunks_indexed ?? "…")}</div><div class="stat-l">Indexed Vector Chunks</div></div>
      <div class="card"><div class="stat ${h.ok ? "good" : ""}" id="brLibQdrantStat">${esc(h.qdrant_offline ? "offline" : (h.qdrant_collections ?? st.books.length))}</div><div class="stat-l" id="brLibQdrantLbl">${esc(`Vector Store (${prefix}* · ${h.status || "checking"})`)}</div></div>
    </div>
    ${st.activeJob?.status === "running" ? `<div class="banner warn row" id="brLibJobBanner" style="margin-bottom:12px">
      <span class="spin"></span>
      <span><b>Processing ${esc(brActiveProject())}:</b> ${esc(st.activeJob.stage || "Running…")}</span>
      <span class="spacer"></span>
      <button type="button" class="btn ghost sm" id="brLibStopJobBtn" ${st.activeJob.cancel_requested ? "disabled" : ""}>${st.activeJob.cancel_requested ? "Stopping…" : "Stop Processing"}</button>
    </div>` : ""}
    ${pendingBooks.length ? `<div class="banner abst row" id="brLibPendingBanner" style="margin-bottom:12px">
      <span><b>${pendingBooks.length} DataBank document(s) staged locally in SQLite</b> (<code>status=pending_qdrant_sync</code>) waiting to be synced to the Vector Store.</span>
      <span class="spacer"></span>
      <button type="button" class="btn accent sm" id="brLibSyncBtn">Sync Pending to Qdrant</button>
    </div>` : ""}
    ${st.books.length === 0 ? `<div class="banner abst"><b>${esc(domName)} DataBank currently contains 0 indexed documents.</b> Add documents to expand the Knowledge Base &amp; Vector Store.</div>` : ""}
    <div class="row" style="margin-bottom:12px">
      <search style="display:flex;gap:10px;flex-wrap:wrap;flex:1">
        <select id="brLibProjSel" aria-label="Select project" style="min-width:140px">
          ${(BR.projects.length ? BR.projects : [brActiveProject() || "NH-753B"]).map((p) => `<option value="${esc(p)}" ${p === brActiveProject() ? "selected" : ""}>Project: ${esc(p)}</option>`).join("")}
        </select>
        <input type="search" id="brBookFilter" placeholder="Filter NHAI DataBank by title, slug, or collection…" style="min-width:220px;flex:1">
        <select id="brGroupFilter">
          <option value="">All DataBank sources</option>
          <option value="core">Core manuals (IRC / MoRTH / NHAI)</option>
          <option value="uploaded">Ingested DPR docs</option>
        </select>
      </search>
      <button type="button" class="btn accent sm" id="brLibUploadBtn">+ Add to Highways DataBank</button>
    </div>
    <div tabindex="0" role="region" aria-labelledby="bridgeBooksCaption" class="tablewrap br-table-wrap">
      <table class="t br-books-table">
        <caption id="bridgeBooksCaption" class="visually-hidden">Indexed NHAI highway manuals and DPR documents stored in Qdrant</caption>
        <thead><tr>
          <th scope="col">Title</th>
          <th scope="col">Qdrant Collection</th>
          <th scope="col">Pages / Sheets</th>
          <th scope="col">Drawings</th>
          <th scope="col">Formulas</th>
          <th scope="col">Tables</th>
          <th scope="col">Actions</th>
        </tr></thead>
        <tbody id="brBookRows"></tbody>
      </table>
    </div>`;

  const filterEl = $("#brBookFilter", container);
  const groupEl = $("#brGroupFilter", container);
  const rowsEl = $("#brBookRows", container);
  const dprRowsEl = $("#brDprRows", container);
  const upBtn = $("#brLibUploadBtn", container);
  const libSyncBtn = $("#brLibSyncBtn", container);
  const libStopBtn = $("#brLibStopJobBtn", container);
  if (libStopBtn && st.activeJob?.job_id) {
    libStopBtn.onclick = async () => {
      libStopBtn.disabled = true;
      libStopBtn.textContent = "Stopping…";
      if (typeof valCancelJob === "function") await valCancelJob(st.activeJob.job_id);
      else await api(`/api/validation/jobs/${encodeURIComponent(st.activeJob.job_id)}/cancel`, { method: "POST" });
      await renderBridgeLibraryPane(container);
    };
  }
  if (!filterEl || !groupEl || !rowsEl) return;
  if (libSyncBtn) {
    libSyncBtn.onclick = async () => {
      libSyncBtn.disabled = true;
      try {
        const res = await api(`/api/bridge/ingest/sync?domain=${encodeURIComponent(dom)}`, { method: "POST" });
        toast(res.job_id ? `Started Qdrant sync job ${res.job_id}` : (res.message || "Nothing pending."));
        if (res.job_id) {
          BR._pendingSyncJobId = res.job_id;
          ING.tab = "bridge";
          go("ingest");
        }
      } catch (err) {
        toast(err.message || "Qdrant unavailable — staged docs remain saved locally.");
      } finally {
        if (libSyncBtn.isConnected) libSyncBtn.disabled = false;
      }
    };
  }

  const draw = () => {
    if (!container.isConnected || (typeof S !== "undefined" && S._renderGen !== gen)) return;
    const q = (filterEl.value || "").trim().toLowerCase();
    const grp = groupEl.value;
    const pendingUploads = (st.projectFiles || []).filter((f) => f.status !== "indexed");
    const filtPending = pendingUploads.filter((f) => {
      if (grp === "core") return false;
      if (!q) return true;
      return `${f.filename} ${f.status}`.toLowerCase().includes(q);
    });
    const rows = st.books.filter((b) => {
      if (grp === "uploaded" && b.source_group !== "uploaded") return false;
      if (grp === "core" && b.source_group === "uploaded") return false;
      if (!q) return true;
      return `${b.book_title} ${b.book_slug} ${b.collection_name} ${b.source_group || ""}`.toLowerCase().includes(q);
    });
    const pendingHtml = filtPending.map((f) => {
      const lbl = f.status === "processing" ? "Processing" : (f.status === "queued" ? "Queued" : "Not extracted");
      const cls = f.status === "not_extracted" ? "bad" : "warn";
      return `
      <tr>
        <th scope="row"><b>${esc(f.filename)}</b> ${pill(lbl, cls)}</th>
        <td class="mono muted">${esc(st.health?.collection_prefix || `dpr_proj_${brActiveProject()}`)}</td>
        <td class="mono muted">—</td>
        <td class="mono muted">—</td>
        <td class="mono muted">—</td>
        <td class="mono muted">—</td>
        <td class="row">
          ${f.status === "not_extracted" ? `<button type="button" class="btn ghost sm" data-br-del-raw="${esc(f.filename)}">Delete</button>` : `<span class="muted" style="font-size:12px">${esc(lbl)}…</span>`}
        </td>
      </tr>`;
    }).join("");
    rowsEl.innerHTML = pendingHtml + rows.map((b) => `
      <tr>
        <th scope="row" class="click" data-br-inspect="${esc(b.book_slug)}"><b>${esc(b.book_title)}</b> ${b.source_group === "uploaded" ? pill("indexed", "ok") : ""} ${b.status === "pending_qdrant_sync" ? pill("pending sync", "warn") : ""}</th>
        <td class="mono">${esc(b.collection_name)}</td>
        <td class="mono">${esc(b.indexed_pages)}</td>
        <td class="mono">${esc(b.indexed_drawings)}</td>
        <td class="mono">${esc(b.formulas_count)}</td>
        <td class="mono">${esc(b.tables_count)}</td>
        <td class="row">
          <button type="button" class="btn ghost sm" data-br-inspect="${esc(b.book_slug)}">Inspect</button>
          <button type="button" class="btn sm" data-br-query="${esc(b.book_slug)}">Query</button>
          ${b.source_group === "uploaded" ? `<button type="button" class="btn ghost sm" data-br-del="${esc(b.book_slug)}">Delete</button>` : ""}
        </td>
      </tr>`).join("") || `<tr><td colspan="7" class="muted">No indexed NHAI/IRC documents match the filter.</td></tr>`;

    $$("[data-br-inspect]", container).forEach((el) => (el.onclick = () => brOpenBookDrawer(el.dataset.brInspect, dom)));
    $$("[data-br-query]", container).forEach((el) => (el.onclick = () => {
      st.bookSlug = el.dataset.brQuery;
      BR.askMode = "bridge";
      go("ask");
      const targetObj = st.books.find((x) => x.book_slug === st.bookSlug);
      toast(`Scoped Ask to ${targetObj?.book_title || st.bookSlug}`);
    }));
    $$("[data-br-del]", container).forEach((el) => (el.onclick = () => brDeleteBook(el.dataset.brDel, () => renderBridgeLibraryPane(container), dom)));
    $$("[data-br-del-raw]", container).forEach((el) => (el.onclick = async () => {
      const proj = brActiveProject();
      const fname = el.dataset.brDelRaw;
      if (!confirm(`Delete unfinished upload "${fname}" from project ${proj}?`)) return;
      el.disabled = true;
      try {
        await api(`/api/projects/${encodeURIComponent(proj)}/files?filename=${encodeURIComponent(fname)}`, { method: "DELETE" });
        toast(`Deleted ${fname}.`);
        await renderBridgeLibraryPane(container);
      } catch (err) {
        toast(err.message || "Delete failed.");
        el.disabled = false;
      }
    }));
  };

  const libProjEl = $("#brLibProjSel", container);
  if (libProjEl) {
    libProjEl.onchange = () => {
      brSetActiveProject(libProjEl.value);
      st.bookSlug = "";
      if (typeof VAL !== "undefined") VAL.reports.highways = null;
      refreshSideFoot();
      renderBridgeLibraryPane(container);
    };
  }
  filterEl.oninput = draw;
  groupEl.onchange = draw;
  if (upBtn) upBtn.onclick = () => { go("validation"); };
  draw();

  // Refresh health counters non-blockingly so switching domains stays instantaneous
  fetch(`/api/bridge/health?domain=${encodeURIComponent(dom)}&project=${encodeURIComponent(brActiveProject())}`)
    .then((r) => r.json())
    .then((hd) => {
      if (!hd) return;
      st.health = hd;
      if (!container.isConnected || (typeof S !== "undefined" && S._renderGen !== gen)) return;
      const cs = $("#brLibChunksStat", container);
      const qs = $("#brLibQdrantStat", container);
      const ql = $("#brLibQdrantLbl", container);
      if (cs) cs.textContent = String(hd.chunks_indexed ?? 0);
      if (qs) {
        qs.textContent = hd.qdrant_offline ? "offline" : String(hd.qdrant_collections ?? st.books.length);
        qs.className = `stat ${hd.qdrant_offline ? "" : (hd.ok ? "good" : "")}`;
      }
      if (ql) {
        const pend = hd.pending_qdrant_sync ? ` · ${hd.pending_qdrant_sync} pending sync` : "";
        ql.textContent = hd.qdrant_offline
          ? `Vector Store (offline · SQLite+KG fallback${pend})`
          : `Vector Store (${prefix}* · ${hd.status || "ready"}${pend})`;
      }
    })
    .catch(() => { });
}

async function brOpenBookDrawer(bookSlug, dom = brDomain()) {
  const dr = $("#drawer"), body = $("#drawerBody");
  if (!dr || !body) return;
  dr.hidden = false;
  body.innerHTML = '<span class="spin"></span> Loading book &amp; Knowledge Graph details…';
  dr.onclick = (e) => { if (e.target === dr) dr.hidden = true; };
  try {
    const d = await api(`/api/bridge/books/${encodeURIComponent(bookSlug)}?domain=${encodeURIComponent(dom)}&project=${encodeURIComponent(brActiveProject())}`);
    const b = d.book;
    body.innerHTML = `
      <div class="row"><span class="eyebrow">Qdrant + KG Book</span><span class="spacer"></span>
        <button type="button" class="btn accent sm" id="brDrQuery">Query this book</button>
        <button type="button" class="btn ghost sm" id="brDrClose">Close</button></div>
      <h1>${esc(b.book_title)}</h1>
      <div class="row" style="margin-bottom:12px">
        ${pill(b.status || "indexed", "ok")}
        ${b.source_group === "uploaded" ? pill("uploaded", "violet") : pill(b.source_group || "manual", "info")}
        <span class="chip">${esc(b.collection_name)}</span>
      </div>
      <dl class="kv">
        <dt>slug</dt><dd class="mono">${esc(b.book_slug)}</dd>
        <dt>indexed</dt><dd>${esc(b.indexed_pages)} pages · ${esc(b.indexed_drawings)} drawings · ${esc(b.formulas_count)} formulas · ${esc(b.tables_count)} tables</dd>
        <dt>source</dt><dd class="mono">${esc(b.source_pdf_path || "—")}</dd>
      </dl>
      ${d.entities?.length ? `<h3>Top Knowledge Graph Entities (${d.entities.length})</h3>
        <div class="chips" style="margin-bottom:12px">${d.entities.map((e) => `<span class="chip v">${esc(e.canonical_name)} <span class="muted">(${esc(e.entity_type)} · ${e.mentions})</span></span>`).join("")}</div>` : ""}
      ${d.related_books?.length ? `<h3>Cross-PDF KG Linked Books</h3><ul>${d.related_books.map((rb) => `<li><a href="#" data-br-rel="${esc(rb.book_slug)}">${esc(rb.book_title)}</a> <span class="mono muted">${rb.shared_mentions} shared entity links</span></li>`).join("")}</ul>` : ""}
      <h3>Indexed Chunks &amp; Media Preview <span class="mono muted">(first ${d.samples.length})</span></h3>
      ${d.samples.map((s) => `<div class="chunk">
        <div class="meta">${esc(`p. ${s.page_number} · ${s.item_key} · ${s.item_type} · point=${s.point_id}`)}</div>
        <div>${esc(s.snippet)}</div>
        ${s.image_url ? `<div style="margin-top:6px"><button type="button" class="btn ghost sm br-dr-img" data-src="${esc(s.image_url)}" data-title="${esc(`${b.book_title} · p. ${s.page_number}`)}" data-cap="${esc(`Item: ${s.item_key} · Point: ${s.point_id}`)}">View rendered page/drawing</button></div>` : ""}
      </div>`).join("")}`;

    $("#brDrClose").onclick = () => (dr.hidden = true);
    $("#brDrQuery").onclick = () => {
      dr.hidden = true;
      const stDom = brDom(dom);
      stDom.bookSlug = b.book_slug;
      BR.askMode = "bridge";
      go("ask");
    };
    $$("[data-br-rel]", body).forEach((a) => (a.onclick = (e) => { e.preventDefault(); brOpenBookDrawer(a.dataset.brRel); }));
    $$(".br-dr-img", body).forEach((btn) => (btn.onclick = () => brOpenImageModal(btn.dataset.src, btn.dataset.title, btn.dataset.cap)));
  } catch (err) {
    body.innerHTML = `<button type="button" class="btn ghost sm" id="brDrClose">Close</button><div class="empty" style="margin-top:14px">${esc(err.message)}</div>`;
    $("#brDrClose").onclick = () => (dr.hidden = true);
  }
}

async function brDeleteBook(bookSlug, onDone, dom = brDomain()) {
  const proj = brActiveProject();
  if (!confirm(`Delete uploaded document "${bookSlug}" from project ${proj} vector store?`)) return;
  try {
    await api(`/api/bridge/ingest/books/${encodeURIComponent(bookSlug)}?domain=${encodeURIComponent(dom)}&project=${encodeURIComponent(proj)}`, { method: "DELETE" });
    toast(`Deleted ${bookSlug} from ${dom} KB.`);
    await brRefreshCatalog(true, dom);
    refreshSideFoot();
    if (onDone) await onDone();
  } catch (err) {
    toast(err.message);
  }
}

/* ------------------------------------------------------------ Ingest: Bridge KB Upload tab */

async function tabBridgeIngest(box) {
  brStopPolling();
  const gen = typeof S !== "undefined" ? S._renderGen : 0;
  const dom = brDomain();
  const dm = (typeof S !== "undefined" && S.domainsMeta?.[dom]) || {};
  const domName = dm.name || "Highways & Bridges (NHAI)";
  const prefix = dm.collection_prefix || "hwy_";
  await brRefreshCatalog(false, dom);
  if (!box.isConnected || (typeof S !== "undefined" && S._renderGen !== gen)) return;
  const st = brDom(dom);
  box.innerHTML = `
    <div id="brQdrantConnBanner" class="banner" role="status" style="margin-bottom:14px">Checking Qdrant vector database connectivity…</div>
    <div class="grid2">
      <div class="card">
        <h2>Add Documents to ${esc(domName)} DataBank (<code>${esc(prefix)}*</code> + KG)</h2>
        <p class="muted" style="margin-top:0">Ingest NHAI guidelines, technical schedules, Plan &amp; Profile packages, BOQs, MoRTH/IRC codes, or cost documents to expand the permanent DataBank. If Qdrant is offline (or deferred below), documents are KG-linked and stored locally so they remain searchable now and sync to the Vector Store later.</p>
        <div class="db-targets" aria-label="DataBank expansion targets">
          <span class="chip v">Knowledge Graph</span>
          <span class="chip v">Vector Store (${esc(prefix)}*)</span>
          <span class="chip">Ask RAG</span>
          <span class="chip">Document Validation</span>
          <span class="chip">Highway Validation Agents</span>
        </div>
        <form id="brIngestForm" class="stack">
          <div class="row" style="gap:8px;align-items:end">
            <label class="field" style="flex:1;margin:0">Target Project
              <select id="brIngProjSel">
                ${(BR.projects.length ? BR.projects : [brActiveProject() || "NH-753B"]).map((p) => `<option value="${esc(p)}" ${p === brActiveProject() ? "selected" : ""}>${esc(p)}</option>`).join("")}
              </select>
            </label>
            <label class="field" style="flex:1;margin:0">Or Create New Project ID
              <input type="text" id="brIngNewProj" placeholder="e.g. NH-48-PKG2 (optional)">
            </label>
          </div>
          <label class="field">Document Title (optional)<input type="text" id="brDocTitle" placeholder="e.g. Schedule B or Cost Estimate"></label>
          <label class="field">DataBank Context &amp; Classification Notes (optional)<textarea id="brDocNotes" rows="2" placeholder="e.g. NHAI Package II · Schedule B · IRC:SP:84"></textarea></label>
          <div class="drop" id="brDrop">
            <input type="file" id="brIngFiles" class="visually-hidden" multiple accept=".pdf,.docx,.xlsx,.xlsm,.xls,.pptx,.kmz,.kml,.csv,.txt,.md,.markdown,.json,.log,.png,.jpg,.jpeg,.webp">
            <b>Drop DPR files here</b> or <label for="brIngFiles" class="btn ghost sm" style="cursor:pointer;margin-left:4px">Choose Files</label>
            <div class="fhelp" style="margin-top:6px">PDF, DOCX, XLSX/XLSM, PPTX, KMZ/KML, CSV, TXT, MD, JSON, PNG, JPG</div>
          </div>
          <label class="row" style="gap:8px;font-size:13px;cursor:pointer">
            <input type="checkbox" id="brDeferQdrant"> Save &amp; index locally into DataBank (SQLite + KG) now, defer Qdrant vector sync for later
          </label>
          <div id="brIngQueue" class="stack" aria-live="polite"></div>
          <div class="row">
            <span class="spacer"></span>
            <button type="submit" class="btn accent" id="brIngSubmit" ${BR.ingestFiles.length ? "" : "disabled"}>Add to ${esc(dm.short_label || dom)} DataBank</button>
          </div>
        </form>
        <div id="brJobCard" class="card" style="margin-top:14px" hidden>
          <div class="row"><strong id="brJobTitle">Job</strong><span id="brJobBadge" class="pill violet">queued</span><span class="spacer"></span><span id="brJobStage" class="mono muted"></span></div>
          <progress id="brJobProg" max="100" value="0" style="width:100%;margin:8px 0"></progress>
          <div id="brJobMsg" class="muted" style="font-size:12.5px" role="status" aria-live="polite"></div>
        </div>
      </div>
      <div class="stack">
        <div class="card" id="brPendingSyncCard">
          <div class="row"><h2 style="margin:0">Pending Vector Store Sync</h2><span class="spacer"></span><button type="button" class="btn ghost sm" id="brRefreshSyncBtn">Check status</button></div>
          <div id="brPendingSyncBody" style="margin-top:10px" class="muted">Checking staged DataBank documents…</div>
        </div>
        <div class="card">
          <div class="row"><h2 style="margin:0">Ingested DataBank Documents (${esc(domName)})</h2><span class="spacer"></span><button type="button" class="btn ghost sm" id="brViewAllBooks">View Library (${st.books.length})</button></div>
          <div id="brUploadedList" style="margin-top:10px"></div>
        </div>
      </div>
    </div>`;

  const renderQueue = () => {
    const qBox = $("#brIngQueue", box);
    const submitBtn = $("#brIngSubmit", box);
    if (!qBox || !submitBtn) return;
    submitBtn.disabled = !BR.ingestFiles.length;
    qBox.innerHTML = BR.ingestFiles.map((f, idx) => `
      <div class="row" style="border:1px solid var(--line);border-radius:10px;padding:6px 10px">
        <span>${esc(f.name)}</span><span class="mono muted">${esc(brFmtBytes(f.size))}</span><span class="spacer"></span>
        <button type="button" class="btn ghost sm" data-rm-f="${idx}">Remove</button>
      </div>`).join("");
    $$("[data-rm-f]", qBox).forEach((b) => (b.onclick = () => { BR.ingestFiles.splice(+b.dataset.rmF, 1); renderQueue(); }));
  };

  const renderUploaded = () => {
    const wrap = $("#brUploadedList", box);
    if (!wrap) return;
    const up = BR.books.filter((b) => b.source_group === "uploaded");
    if (!up.length) {
      wrap.innerHTML = `<div class="empty">No custom documents uploaded yet. Upload a PDF, CSV, JSON, text note, or drawing on the left.</div>`;
      return;
    }
    wrap.innerHTML = `<div class="tablewrap"><table class="t"><thead><tr><th>Title</th><th>Pages / Drawings</th><th></th></tr></thead><tbody>
      ${up.map((b) => `<tr><td><b>${esc(b.book_title)}</b> ${b.status === "pending_qdrant_sync" ? pill("pending sync", "warn") : ""}</td><td class="mono">${b.indexed_pages}p / ${b.indexed_drawings}d</td>
        <td class="row"><button type="button" class="btn sm" data-uq="${esc(b.book_slug)}">Query</button><button type="button" class="btn ghost sm" data-ud="${esc(b.book_slug)}">Delete</button></td></tr>`).join("")}
    </tbody></table></div>`;
    $$("[data-uq]", wrap).forEach((b) => (b.onclick = () => { BR.bookSlug = b.dataset.uq; BR.askMode = "bridge"; go("ask"); }));
    $$("[data-ud]", wrap).forEach((b) => (b.onclick = () => brDeleteBook(b.dataset.ud, () => { renderUploaded(); refreshPending(false); }, dom)));
  };

  const addFiles = (list) => {
    for (const f of list || []) {
      if (!BR.ingestFiles.some((x) => x.name === f.name && x.size === f.size)) BR.ingestFiles.push(f);
    }
    renderQueue();
  };

  $("#brIngFiles", box).onchange = (e) => { addFiles(e.target.files); e.target.value = ""; };
  const drop = $("#brDrop", box);
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); addFiles(e.dataTransfer?.files); });
  $("#brViewAllBooks", box).onclick = () => { go("library"); };

  const pollJob = (jobId) => {
    brStopPolling();
    const tick = async () => {
      try {
        const job = await api(`/api/bridge/ingest/jobs/${encodeURIComponent(jobId)}?domain=${encodeURIComponent(dom)}`);
        const card = $("#brJobCard", box);
        if (!card || !box.isConnected) { brStopPolling(); return; }
        card.hidden = false;
        $("#brJobTitle", box).textContent = `Job ${job.job_id}`;
        const badge = $("#brJobBadge", box);
        badge.textContent = job.status;
        badge.className = `pill ${job.status === "done" ? "ok" : job.status === "failed" ? "bad" : "violet"}`;
        $("#brJobStage", box).textContent = job.stage || "";
        const prog = $("#brJobProg", box);
        prog.max = Math.max(1, Number(job.progress_total || 100));
        prog.value = Math.max(0, Number(job.progress_current || 0));
        if (job.status === "done") {
          brStopPolling();
          const hasDeferred = (job.results || []).some((r) => r.status === "pending_qdrant_sync");
          const summary = (job.results || []).map((r) => `${r.book_title} (${r.items_indexed} chunks${r.entities_linked !== undefined ? `, ${r.entities_linked} KG entities` : ""}${r.status === "pending_qdrant_sync" ? " → staged locally for later sync" : (r.qdrant_url ? ` → Qdrant ${r.qdrant_url}` : " → synced to Qdrant")})`).join("; ");
          $("#brJobMsg", box).textContent = summary || "Completed.";
          await brRefreshCatalog(true, dom);
          renderUploaded();
          refreshPending(true);
          refreshSideFoot();
          toast(hasDeferred ? `Saved locally for later Qdrant sync.` : `Synced to ${domName} Qdrant + KG.`);
        } else if (job.status === "failed") {
          brStopPolling();
          $("#brJobMsg", box).textContent = `Failed: ${job.error || "Unknown error"}`;
        } else {
          $("#brJobMsg", box).textContent = `Processing ${(job.filenames || []).join(", ")}…`;
        }
      } catch (_) {
        brStopPolling();
      }
    };
    tick();
    BR.ingestPollTimer = setInterval(tick, 900);
  };

  const refreshPending = async (forceRefresh = false) => {
    try {
      const pData = await api(`/api/bridge/ingest/pending?domain=${encodeURIComponent(dom)}&project=${encodeURIComponent(brActiveProject())}&refresh=${forceRefresh ? "true" : "false"}`);
      if (!box.isConnected || (typeof S !== "undefined" && S._renderGen !== gen)) return;
      const connBanner = $("#brQdrantConnBanner", box);
      if (connBanner) {
        if (pData.qdrant_online) {
          connBanner.className = "banner";
          connBanner.innerHTML = `${pill("Qdrant online", "ok")} Connected to <code>${esc(pData.qdrant_url)}</code>. Uploads embed &amp; upsert directly unless deferred below.`;
        } else {
          connBanner.className = "banner abst";
          connBanner.innerHTML = `${pill("Qdrant offline", "warn")} Could not reach <code>${esc(pData.qdrant_url)}</code> (${esc(pData.qdrant_error || "unreachable")}). Uploads will be parsed &amp; saved locally in SQLite + KG (<code>pending_qdrant_sync</code>) and stay searchable offline until you sync later.`;
        }
      }
      const pendBody = $("#brPendingSyncBody", box);
      if (pendBody) {
        const items = pData.pending || [];
        if (!items.length) {
          pendBody.innerHTML = `<div class="muted" style="font-size:13px">All uploaded ${esc(domName)} documents are synced with Qdrant.</div>`;
        } else {
          pendBody.innerHTML = `
            <div class="stack">
              <div class="row">
                <span><b>${items.length}</b> staged doc(s) awaiting Qdrant vector sync.</span>
                <span class="spacer"></span>
                <button type="button" class="btn accent sm" id="brSyncNowBtn" ${pData.qdrant_online ? "" : "disabled"} title="${pData.qdrant_online ? "Embed and upload staged documents to Qdrant" : "Reconnect Qdrant first to push vectors"}">Sync ${items.length} to Qdrant</button>
              </div>
              ${items.map((x) => `<div class="row" style="border:1px solid var(--line);border-radius:10px;padding:6px 10px">
                <span style="font-weight:500">${esc(x.book_title)}</span>
                <span class="mono muted">${esc(x.indexed_pages)}p / ${esc(x.indexed_drawings)}d</span>
                <span class="spacer"></span>
                ${pill("pending sync", "warn")}
              </div>`).join("")}
            </div>`;
          const syncBtn = $("#brSyncNowBtn", box);
          if (syncBtn) {
            syncBtn.onclick = async () => {
              syncBtn.disabled = true;
              try {
                const sr = await api(`/api/bridge/ingest/sync?domain=${encodeURIComponent(dom)}`, { method: "POST" });
                if (sr.job_id) {
                  pollJob(sr.job_id);
                  toast(`Started Qdrant sync job ${sr.job_id}`);
                } else {
                  toast(sr.message || "Nothing to sync.");
                }
              } catch (err) {
                toast(err.message || "Sync failed — Qdrant may still be offline.");
                if (syncBtn.isConnected) syncBtn.disabled = false;
              }
            };
          }
        }
      }
    } catch (_) { }
  };

  $("#brRefreshSyncBtn", box).onclick = () => refreshPending(true);
  const ingProjSel = $("#brIngProjSel", box);
  if (ingProjSel) {
    ingProjSel.onchange = async () => {
      brSetActiveProject(ingProjSel.value);
      if (typeof VAL !== "undefined") VAL.reports.highways = null;
      await brRefreshCatalog(true, dom);
      renderUploaded();
      refreshPending(true);
      refreshSideFoot();
    };
  }

  $("#brIngestForm", box).onsubmit = async (e) => {
    e.preventDefault();
    if (!BR.ingestFiles.length) return;
    const newP = ($("#brIngNewProj", box)?.value || "").trim();
    const targetProj = newP || ($("#brIngProjSel", box)?.value || brActiveProject() || "");
    const fd = new FormData();
    fd.append("domain", dom);
    fd.append("project_id", targetProj);
    fd.append("book_title", ($("#brDocTitle", box).value || "").trim());
    fd.append("notes", ($("#brDocNotes", box).value || "").trim());
    fd.append("defer_qdrant", $("#brDeferQdrant", box)?.checked ? "true" : "false");
    for (const f of BR.ingestFiles) fd.append("files", f, f.name);
    $("#brIngSubmit", box).disabled = true;
    try {
      const headers = S.user ? { "X-Smriti-User": S.user } : {};
      const r = await fetch("/api/bridge/ingest/upload", { method: "POST", headers, body: fd });
      const j = await r.json();
      if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
      if (j.project_id) {
        brSetActiveProject(j.project_id);
        if (typeof VAL !== "undefined") VAL.reports.highways = null;
      }
      BR.ingestFiles = [];
      $("#brDocTitle", box).value = "";
      $("#brDocNotes", box).value = "";
      if ($("#brIngNewProj", box)) $("#brIngNewProj", box).value = "";
      renderQueue();
      pollJob(j.job_id);
      toast(`Indexed into project ${j.project_id || targetProj}`);
    } catch (err) {
      $("#brIngSubmit", box).disabled = !BR.ingestFiles.length;
      toast(err.message || "Upload failed");
    }
  };

  renderQueue();
  renderUploaded();
  refreshPending(false);
  if (BR._pendingSyncJobId) {
    const jid = BR._pendingSyncJobId;
    BR._pendingSyncJobId = null;
    pollJob(jid);
  }
}
