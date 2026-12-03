/* Engineering Document Validation view for CivilSmriti by Aagento Systems.
   Focused exclusively on Highway & Bridge Document Validation (NHAI / IRC / MoRTH).
   Loaded before app.js; uses app.js & bridge.js helpers at call time. */
"use strict";

const VAL = {
  checklists: null,
  docType: { highways: "nhai_technical_schedules" },
  docSubsection: { highways: "schedule_a" },
  projectId: "",
  reportTab: "overview",
  severityFilter: "ALL",
  suiteFilter: "ALL",
  reviewFilter: "ALL",
  searchQuery: "",
  files: [],
  inFlight: false,
  reports: { highways: null },
  history: { highways: [] },
};

function valSecFor(dom) {
  return (VAL.checklists?.sections || []).find((s) => s.domain === dom) || null;
}

function valVerdictCls(v) {
  if (v === "PASS") return "ok";
  if (v === "CONDITIONAL" || v === "CORPUS_EMPTY" || v === "PARTIAL" || v === "PRESENT_UNVERIFIED" || v === "NEEDS_REVIEW" || v === "PENDING" || v === "PROCESSING") {
    return "warn";
  }
  return "bad";
}

function valFileStatusMeta(st) {
  if (st === "indexed") return ["Indexed", "ok"];
  if (st === "processing") return ["Processing", "warn"];
  if (st === "queued") return ["Queued", "warn"];
  return ["Not extracted", "bad"];
}

function valRenderProjFileRows(it) {
  const files = Array.isArray(it.files) ? it.files : [];
  if (!files.length) return "";
  const hasPending = files.some((f) => f.status !== "indexed");
  const idxCnt = files.filter((f) => f.status === "indexed").length;
  return `
    <details style="margin:2px 0" ${hasPending ? "open" : ""}>
      <summary style="cursor:pointer;font-size:12px;font-weight:600;color:var(--muted)">
        Uploaded Files (${idxCnt}/${files.length} Indexed)
      </summary>
      <div class="stack" style="gap:4px;margin-top:6px;max-height:145px;overflow:auto;padding-right:2px">
        ${files.map((f) => {
          const [lbl, cls] = valFileStatusMeta(f.status);
          const sz = f.size_bytes && typeof brFmtBytes === "function" ? brFmtBytes(f.size_bytes) : "";
          const canDel = f.status === "not_extracted" || f.status === "indexed";
          return `
            <div class="row" style="gap:6px;align-items:center;font-size:12px;padding:4px 6px;border-radius:6px;background:var(--bg);border:1px solid var(--line)">
              <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(f.filename)}">${esc(f.filename)}</span>
              ${sz ? `<span class="mono muted" style="font-size:11px">${esc(sz)}</span>` : ""}
              ${pill(lbl, cls)}
              ${canDel && f.status === "not_extracted" ? `<button type="button" class="btn ghost sm" style="padding:1px 6px;font-size:11px" data-proj-del-proj="${esc(it.project_id)}" data-proj-del-file="${esc(f.filename)}" title="Delete unfinished upload">Delete</button>` : ""}
            </div>`;
        }).join("")}
      </div>
    </details>`;
}

async function valCancelJob(jobId) {
  if (!jobId) return;
  try {
    const res = await api(`/api/validation/jobs/${encodeURIComponent(jobId)}/cancel`, { method: "POST" });
    toast(res.stage || "Stopping processing after current file…");
    if (typeof VAL._refreshProjCards === "function") await VAL._refreshProjCards();
  } catch (err) {
    toast(err?.message || "Failed to stop job.");
  }
}

function valRenderProjCardsHtml(items, activeProj) {
  if (!items.length) {
    return `<div class="empty">No DPR project workspaces found yet. Click <b>+ New DPR Project</b> to upload your first corridor package.</div>`;
  }
  return `
    <div class="proj-grid">
      ${items.map((it) => {
        const isCur = it.project_id === activeProj;
        const sev = it.severity_counts || {};
        const comp = it.completeness || {};
        const score = typeof it.compliance_score === "number" ? it.compliance_score : null;
        const job = it.active_job || null;
        const isRunning = job?.status === "running";
        const isErr = job?.status === "error";
        const upCnt = Number(it.uploads_count || 0);
        const docCnt = Number(it.docs_count || 0);
        const fileDisp = upCnt > docCnt ? `${docCnt} / ${upCnt}` : `${docCnt}`;
        const pct = isRunning && job.files_total
          ? Math.max(8, Math.round(((job.files_done || 0) / job.files_total) * 100))
          : null;
        return `
        <article class="proj-card ${isCur ? "active" : ""}" data-proj-card="${esc(it.project_id)}">
          <div class="row" style="align-items:flex-start">
            <div>
              <div class="eyebrow">${isCur ? "Active Workspace" : (isRunning ? "Ingesting DPR…" : "DPR Workspace")}</div>
              <h2 style="margin:2px 0 0;font-size:18px">${esc(it.project_id)}</h2>
            </div>
            <span class="spacer"></span>
            ${pill(it.overall_verdict || "PENDING", valVerdictCls(it.overall_verdict))}
            ${score !== null && !isRunning ? pill(`${score}%`, valVerdictCls(it.overall_verdict)) : ""}
          </div>

          ${isRunning ? `
            <div style="padding:8px 10px;border-radius:8px;background:#FFFBEB;border:1px solid #FDE68A;color:#92400E;font-size:12px">
              <div class="row" style="gap:6px;align-items:center">
                <span class="spin"></span>
                <b style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(job.stage || "Processing DPR…")}</b>
                <button type="button" class="btn ghost sm" style="border-color:#F59E0B;color:#92400E;padding:2px 8px;font-size:11px" data-job-cancel="${esc(job.job_id)}" ${job.cancel_requested ? "disabled" : ""}>${job.cancel_requested ? "Stopping…" : "Stop"}</button>
              </div>
              ${pct !== null ? `<progress class="val-progress" style="margin-top:6px" max="100" value="${pct}"></progress>` : ""}
            </div>
          ` : isErr ? `
            <div style="padding:8px 10px;border-radius:8px;background:#FEF2F2;border:1px solid #FECACA;color:#991B1B;font-size:12px">
              <b>Upload / Audit Error:</b> ${esc(job.error || "Failed")}
            </div>
          ` : score !== null ? `<progress class="val-progress" max="100" value="${score}"></progress>` : (upCnt > 0 && (it.overall_verdict || "PENDING") === "PENDING" ? `
            <div class="muted" style="font-size:12px">${esc(docCnt)} of ${esc(upCnt)} uploaded file(s) extracted · Audit pending</div>
          ` : "")}

          <div class="proj-stats">
            <div><div class="n">${esc(fileDisp)}</div><div class="l">DPR Files</div></div>
            <div><div class="n">${esc(it.chunks_count ?? 0)}</div><div class="l">Vectors</div></div>
            <div><div class="n">${esc(it.tables_count ?? 0)}</div><div class="l">Tables</div></div>
          </div>

          ${valRenderProjFileRows(it)}

          <div class="chips">
            <span class="chip" style="color:#B91C1C;border-color:#FECACA;background:#FEF2F2">Critical: ${sev.Critical || 0}</span>
            <span class="chip" style="color:#B45309;border-color:#FDE68A;background:#FFFBEB">Major: ${sev.Major || 0}</span>
            <span class="chip" style="color:#1D4ED8;border-color:#DBEAFE;background:#EFF6FF">Minor: ${sev.Minor || 0}</span>
            ${comp.total ? `<span class="chip">Deliverables: ${comp.present || 0}/${comp.total} Present</span>` : ""}
          </div>

          <div class="row" style="margin-top:auto;padding-top:6px;border-top:1px dashed var(--line);flex-wrap:wrap;gap:6px">
            <button type="button" class="btn accent sm" data-proj-open="${esc(it.project_id)}" data-proj-dest="validation">${isRunning ? "View Progress →" : "Open Validation →"}</button>
            <button type="button" class="btn ghost sm" data-proj-open="${esc(it.project_id)}" data-proj-dest="ask">Ask Dual-KB</button>
            <button type="button" class="btn ghost sm" data-proj-open="${esc(it.project_id)}" data-proj-dest="library">Library</button>
            <span class="spacer"></span>
            <button type="button" class="btn ghost sm" style="color:#B91C1C;border-color:#FECACA" data-proj-del="${esc(it.project_id)}" ${isRunning ? 'disabled title="Click Stop first before deleting"' : 'title="Delete project, files, reports & Qdrant collection"'}>Delete</button>
          </div>
        </article>`;
      }).join("")}
    </div>`;
}

async function viewProjects() {
  const gen = S._renderGen;
  if (VAL._projPollTimer) { clearTimeout(VAL._projPollTimer); VAL._projPollTimer = null; }
  const data = await api("/api/projects");
  if (gen !== S._renderGen) return;
  let items = data.items || [];
  const getActiveProj = (d) => VAL.projectId || (typeof brActiveProject === "function" ? brActiveProject() : "") || d?.active_project || "";

  $("#view").innerHTML = `
    <div class="row" style="align-items:flex-end;margin-bottom:14px">
      <div>
        <div class="eyebrow">NHAI DPR Appraisal · IRC / MoRTH / Circular Verification</div>
        <h1 style="margin:2px 0 4px">Highway &amp; Bridge Document Validation (NHAI)</h1>
        <p class="lede" style="margin:0">Automated cross-document reconciliation across Schedules A–D, Plan &amp; Profile, Curve/TCS drawings, and Cost Estimates — grounded in IRC:SP:84, IRC:37, IRC:6, MoRTH &amp; NHAI Circulars.</p>
      </div>
      <span class="spacer"></span>
      <button type="button" class="btn accent" id="projNewBtn">+ New DPR Project</button>
    </div>

    <div id="projCardsWrap">${valRenderProjCardsHtml(items, getActiveProj(data))}</div>
  `;

  const selectProject = (pid, dest) => {
    VAL.projectId = pid;
    VAL.reports.highways = null;
    VAL.reportTab = "overview";
    VAL.severityFilter = "ALL";
    VAL.suiteFilter = "ALL";
    VAL.reviewFilter = "ALL";
    VAL.searchQuery = "";
    if (typeof brSetActiveProject === "function") brSetActiveProject(pid);
    refreshSideFoot();
    go(dest || "validation");
  };

  const bindCardActions = () => {
    const wrap = $("#projCardsWrap");
    $$("[data-proj-open]", wrap).forEach((btn) => {
      btn.onclick = () => selectProject(btn.dataset.projOpen, btn.dataset.projDest);
    });
    $$("[data-job-cancel]", wrap).forEach((btn) => {
      btn.onclick = () => {
        btn.disabled = true;
        btn.textContent = "Stopping…";
        valCancelJob(btn.dataset.jobCancel);
      };
    });
    $$("[data-proj-del-file]", wrap).forEach((btn) => {
      btn.onclick = async () => {
        const pid = btn.dataset.projDelProj;
        const fname = btn.dataset.projDelFile;
        if (!confirm(`Delete "${fname}" from project ${pid}?`)) return;
        btn.disabled = true;
        try {
          await api(`/api/projects/${encodeURIComponent(pid)}/files?filename=${encodeURIComponent(fname)}`, { method: "DELETE" });
          toast(`Deleted ${fname} from ${pid}.`);
          await refreshProjCards();
        } catch (err) {
          toast(err?.message || "Delete failed.");
          btn.disabled = false;
        }
      };
    });
    $$("[data-proj-del]", wrap).forEach((btn) => {
      btn.onclick = async () => {
        const pid = btn.dataset.projDel;
        if (!confirm(`Delete project "${pid}" permanently?\n\nThis removes all uploaded & extracted files, audit reports, and its Qdrant vector collection.`)) return;
        btn.disabled = true;
        btn.textContent = "Deleting…";
        try {
          await api(`/api/projects/${encodeURIComponent(pid)}`, { method: "DELETE" });
          if (VAL.projectId === pid) {
            VAL.projectId = "";
            VAL.reports.highways = null;
            VAL.history.highways = [];
          }
          if (typeof brActiveProject === "function" && brActiveProject() === pid) {
            brSetActiveProject("");
            if (typeof brDom === "function") brDom("highways").books = [];
          }
          refreshSideFoot();
          await refreshProjCards();
          toast(`Deleted project ${pid}.`);
        } catch (err) {
          toast(err?.message || "Failed to delete project.");
          btn.disabled = false;
          btn.textContent = "Delete";
        }
      };
    });
  };
  bindCardActions();

  const refreshProjCards = async () => {
    if (VAL._projPollTimer) { clearTimeout(VAL._projPollTimer); VAL._projPollTimer = null; }
    if (gen !== S._renderGen || S.view !== "projects") return;
    try {
      const fresh = await api("/api/projects");
      if (gen !== S._renderGen || S.view !== "projects") return;
      items = fresh.items || [];
      const wrap = $("#projCardsWrap");
      if (wrap) {
        wrap.innerHTML = valRenderProjCardsHtml(items, getActiveProj(fresh));
        bindCardActions();
      }
      if (items.some((it) => it.active_job?.status === "running")) {
        VAL._projPollTimer = setTimeout(refreshProjCards, 2500);
      }
    } catch (_) {}
  };
  VAL._refreshProjCards = refreshProjCards;
  if (items.some((it) => it.active_job?.status === "running")) {
    VAL._projPollTimer = setTimeout(refreshProjCards, 2500);
  }

  const newBtn = $("#projNewBtn");
  if (newBtn) {
    newBtn.onclick = () => {
      valOpenSubmitModal({
        mode: "new",
        projects: items.map((it) => it.project_id),
      });
    };
  }
}

async function valStartAsyncJob(fd) {
  fd.set("async_job", "1");
  const headers = S.user ? { "X-Smriti-User": S.user } : {};
  const resp = await fetch("/api/validation/run", { method: "POST", headers, body: fd });
  const initData = await resp.json();
  if (!resp.ok) throw new Error(initData.detail || `HTTP ${resp.status}`);
  return initData;
}

async function valPollJobUntilDone(initData, onProgress) {
  if (!initData.job_id || initData.status === "done") return initData.report || initData;
  const headers = S.user ? { "X-Smriti-User": S.user } : {};
  VAL.activeJobId = initData.job_id;
  if (S.view === "projects" && typeof VAL._refreshProjCards === "function") {
    VAL._refreshProjCards();
  }
  let job = initData;
  if (typeof onProgress === "function") onProgress(job);
  while (job.status === "running") {
    await new Promise((r) => setTimeout(r, 1500));
    const jr = await fetch(`/api/validation/jobs/${encodeURIComponent(initData.job_id)}`, { headers });
    if (!jr.ok) throw new Error(`Job status check failed (HTTP ${jr.status})`);
    job = await jr.json();
    if (typeof onProgress === "function") onProgress(job);
  }
  if (VAL.activeJobId === initData.job_id) VAL.activeJobId = "";
  if (job.status === "cancelled") {
    const err = new Error(job.stage || "Stopped by user.");
    err.cancelled = true;
    err.job = job;
    throw err;
  }
  if (job.status === "error") {
    throw new Error(job.error || "Validation job failed.");
  }
  return job.report;
}

async function valRunAsyncJob(fd, onProgress) {
  const initData = await valStartAsyncJob(fd);
  return await valPollJobUntilDone(initData, onProgress);
}

function valEnsureSubmitModal() {
  let dlg = $("#valSubmitModal");
  if (dlg) return dlg;
  dlg = document.createElement("dialog");
  dlg.id = "valSubmitModal";
  dlg.className = "modal modal-wide";
  dlg.setAttribute("closedby", "any");
  dlg.setAttribute("aria-labelledby", "valFormHeading");
  dlg.innerHTML = `
    <div class="row" style="margin-bottom:10px">
      <h2 id="valFormHeading" style="margin:0">Submit DPR Package for Validation</h2>
      <span class="spacer"></span>
      <button type="button" class="btn ghost sm" id="valModalCloseBtn" aria-label="Close popup">Close</button>
    </div>
    <p class="muted" id="valModalIntro" style="margin:0 0 12px">Upload new DPR schedules, BOQs, Curve Reports, PATSC PPT, KMZ, or CAD drawings into an existing project or create a new project workspace. All 8 validation suites run automatically after upload.</p>
    <form id="valForm" class="stack" novalidate>
      <div class="row" style="gap:10px;align-items:end">
        <label class="field" for="valModalProjSel" style="flex:1;margin:0">
          Target Existing Project
          <select id="valModalProjSel"></select>
        </label>
        <label class="field" for="valNewProjectId" style="flex:1;margin:0">
          <span id="valNewProjLabel">Or Create New Project ID</span>
          <input type="text" id="valNewProjectId" placeholder="e.g. NH-48-PKG2">
        </label>
      </div>

      <label class="field" for="valDocTitle">
        Report / Submission Title (optional)
        <input type="text" id="valDocTitle" name="document_title" placeholder="e.g. NH-48 Package II — Schedules & Cost Audit">
      </label>

      <div>
        <div class="field" style="margin-bottom:4px"><span>Upload DPR File(s) — Schedules A–D, Cost Estimate (.xlsx), Curve Reports, PATSC PPT, TCS / Plan &amp; Profile, KMZ</span></div>
        <div class="drop val-drop" id="valDrop">
          <input type="file" id="valFile" class="visually-hidden" multiple accept=".pdf,.docx,.xlsx,.xlsm,.xls,.pptx,.ppt,.kmz,.kml,.txt,.md,.markdown,.csv,.json,.log,.png,.jpg,.jpeg,.webp">
          <b>Drop DPR file(s) here</b> or <label for="valFile" class="btn ghost sm" style="cursor:pointer;margin-left:4px">Choose File(s)</label>
        </div>
        <div id="valFileInfo" aria-live="polite"></div>
      </div>

      <label class="field" for="valFocusNotes">
        Appraisal Officer Notes (optional)
        <input type="text" id="valFocusNotes" name="focus_notes" placeholder="e.g. Audit Package II Schedule B structures and Cost Estimate arithmetic">
      </label>

      <div class="row">
        <span id="valStatusMsg" class="muted" role="status" aria-live="polite"></span>
        <span class="spacer"></span>
        <button type="button" class="btn ghost" id="valStopBtn" hidden style="border-color:#F59E0B;color:#B45309">Stop Processing</button>
        <button type="button" class="btn ghost" id="valModalCancelBtn">Cancel</button>
        <button type="submit" class="btn accent" id="valRunBtn">Upload &amp; Validate DPR</button>
      </div>
    </form>`;
  document.body.appendChild(dlg);

  const closeSubmitModal = () => { if (dlg.open) dlg.close(); };
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    let downOut = false;
    const out = (e) => {
      const r = dlg.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    dlg.addEventListener("pointerdown", (e) => { downOut = out(e); });
    dlg.addEventListener("pointerup", (e) => { if (downOut && out(e)) closeSubmitModal(); downOut = false; });
  }
  $("#valModalCloseBtn", dlg).onclick = closeSubmitModal;
  $("#valModalCancelBtn", dlg).onclick = closeSubmitModal;
  $("#valStopBtn", dlg).onclick = async () => {
    const sb = $("#valStopBtn", dlg);
    if (!VAL.activeJobId) return;
    sb.disabled = true;
    sb.textContent = "Stopping…";
    await valCancelJob(VAL.activeJobId);
  };

  const drawFiles = () => {
    const fi = $("#valFileInfo", dlg);
    if (!fi) return;
    if (!VAL.files.length) {
      fi.innerHTML = "";
      return;
    }
    fi.innerHTML = VAL.files.map((f, idx) => `
      <div class="val-file-pill" style="margin-top:4px">
        <span style="font-weight:500">${esc(f.name)}</span>
        <span class="mono muted">${esc(typeof brFmtBytes === "function" ? brFmtBytes(f.size) : f.size + " B")}</span>
        <span class="spacer"></span>
        <button type="button" class="btn ghost sm" data-val-rm="${idx}">Remove</button>
      </div>`).join("");
    $$("[data-val-rm]", fi).forEach((btn) => {
      btn.onclick = () => {
        VAL.files.splice(Number(btn.dataset.valRm), 1);
        if (!VAL.files.length && $("#valFile", dlg)) $("#valFile", dlg).value = "";
        drawFiles();
      };
    });
  };
  dlg._drawFiles = drawFiles;

  const addFiles = (fileList) => {
    const seen = new Set(VAL.files.map((f) => `${f.name}:${f.size}`));
    for (const f of Array.from(fileList || [])) {
      if (!f) continue;
      const sig = `${f.name}:${f.size}`;
      if (!seen.has(sig)) {
        VAL.files.push(f);
        seen.add(sig);
      }
    }
    drawFiles();
  };
  $("#valFile", dlg).onchange = (e) => {
    addFiles(e.target.files);
    e.target.value = "";
  };
  const drop = $("#valDrop", dlg);
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    addFiles(e.dataTransfer?.files);
  });

  $("#valForm", dlg).onsubmit = async (e) => {
    e.preventDefault();
    if (VAL.inFlight) return;
    const dom = "highways";
    const title = ($("#valDocTitle", dlg)?.value || "").trim();
    const newProj = ($("#valNewProjectId", dlg)?.value || "").trim();
    const selProj = ($("#valModalProjSel", dlg)?.value || "").trim();
    const targetProj = newProj || selProj;
    if (!targetProj) {
      toast("Enter a New Project ID or choose an existing project.");
      $("#valNewProjectId", dlg)?.focus();
      return;
    }
    if (!VAL.files.length && dlg.dataset.mode === "new") {
      toast("Upload at least one DPR file to create and validate a new project.");
      return;
    }
    const fd = new FormData();
    fd.append("domain", dom);
    fd.append("project_id", targetProj);
    fd.append("doc_type", VAL.docType[dom] || "nhai_technical_schedules");
    fd.append("doc_subsection", targetProj);
    fd.append("document_title", title);
    fd.append("focus_notes", ($("#valFocusNotes", dlg)?.value || "").trim());
    for (const f of VAL.files) {
      fd.append("files", f, f.name);
    }

    const runBtn = $("#valRunBtn", dlg);
    const stopBtn = $("#valStopBtn", dlg);
    const statusEl = $("#valStatusMsg", dlg);
    if (stopBtn) stopBtn.hidden = true;
    runBtn.disabled = true;
    const startedAt = Date.now();
    statusEl.innerHTML = `<span class="spin"></span> <span id="valStageText">Uploading DPR file(s)…</span> <span class="mono" id="valElapsed">0.0s</span>`;
    const timer = setInterval(() => {
      const el = $("#valElapsed", dlg);
      if (el) el.textContent = `${((Date.now() - startedAt) / 1000).toFixed(1)}s`;
    }, 200);

    let initData;
    try {
      initData = await valStartAsyncJob(fd);
    } catch (err) {
      clearInterval(timer);
      runBtn.disabled = false;
      statusEl.textContent = err?.message || "Upload failed.";
      toast(err?.message || "Upload failed.");
      return;
    }

    clearInterval(timer);
    runBtn.disabled = false;
    statusEl.textContent = "";
    VAL.files = [];
    if (typeof dlg._drawFiles === "function") dlg._drawFiles();
    const projId = initData.project_id || targetProj;
    closeSubmitModal();
    if (S.view === "projects" && typeof VAL._refreshProjCards === "function") {
      await VAL._refreshProjCards();
    } else if (S.view !== "projects") {
      toast(`Started background processing for ${projId} — view live progress on Projects.`);
    } else {
      toast(`Started processing ${projId}.`);
    }

    // Track background job completion without trapping the modal open
    valPollJobUntilDone(initData, () => {}).then(async (data) => {
      if (!data) return;
      if (VAL.projectId === (data.project_id || projId)) {
        VAL.reports[dom] = data;
        if (S.view === "validation") await viewValidation();
      }
      refreshSideFoot();
      if (S.view === "projects" && typeof VAL._refreshProjCards === "function") {
        await VAL._refreshProjCards();
      }
      if (Array.isArray(data.upload_warnings) && data.upload_warnings.length) {
        toast(`${projId}: completed with warning — ${data.upload_warnings[0]}`);
      } else {
        toast(`${projId} ready: ${data.overall_verdict}${data.compliance_score !== null ? ` (${data.compliance_score}%)` : ""}`);
      }
    }).catch(async (err) => {
      if (S.view === "projects" && typeof VAL._refreshProjCards === "function") {
        await VAL._refreshProjCards();
      }
      if (err?.cancelled) {
        toast(`${projId}: ${err.message}`);
      } else {
        toast(`${projId} failed: ${err?.message || "Validation error"}`);
      }
    });
  };

  return dlg;
}

function valOpenSubmitModal(opts = {}) {
  const dlg = valEnsureSubmitModal();
  const mode = opts.mode || (VAL.projectId ? "existing" : "new");
  dlg.dataset.mode = mode;

  const projList = (opts.projects && opts.projects.length)
    ? opts.projects
    : (VAL.checklists?.projects || (VAL.projectId ? [VAL.projectId] : []));
  const sel = $("#valModalProjSel", dlg);
  const emptyOpt = mode === "new" ? `<option value="">— Create New Project (enter ID) —</option>` : "";
  sel.innerHTML = emptyOpt + projList.map((p) => `<option value="${esc(p)}">${esc(p)}</option>`).join("");
  sel.value = mode === "new" ? "" : (opts.activeProject || VAL.projectId || projList[0] || "");

  $("#valFormHeading", dlg).textContent = mode === "new"
    ? "New DPR Project & Initial Audit"
    : "Submit DPR Package for Validation";
  $("#valNewProjLabel", dlg).textContent = mode === "new" ? "New Project ID (required unless adding to existing)" : "Or Create New Project ID";
  $("#valNewProjectId", dlg).value = "";
  $("#valDocTitle", dlg).placeholder = opts.sampleTitle ? `e.g. ${opts.sampleTitle}` : "e.g. NH-48 Package II — Schedules & Cost Audit";
  $("#valRunBtn", dlg).disabled = !!VAL.inFlight;
  if (!VAL.inFlight) $("#valStatusMsg", dlg).textContent = "";
  if (typeof dlg._drawFiles === "function") dlg._drawFiles();

  dlg.showModal();
  if (mode === "new") setTimeout(() => $("#valNewProjectId", dlg)?.focus(), 40);
}

function valRenderEvBox(label, ev) {
  if (!ev || (!ev.doc_name && !ev.raw_value && !ev.page_or_sheet)) return "";
  const locParts = [];
  if (ev.page_or_sheet !== undefined && ev.page_or_sheet !== null && ev.page_or_sheet !== "") {
    const ps = String(ev.page_or_sheet).trim();
    const isPpt = (ev.doc_name || "").toLowerCase().endsWith(".pptx");
    locParts.push(/^\d+$/.test(ps) ? (isPpt ? `Slide ${ps}` : `p. ${ps}`) : ps);
  }
  if (ev.row_idx) locParts.push(`Row ${ev.row_idx}`);
  if (ev.chainage) locParts.push(ev.chainage);
  const loc = locParts.join(" · ");
  return `
    <div class="val-ev-box">
      <div class="ev-src">${esc(label)}: ${esc(ev.doc_name || "Document")}${loc ? ` (${esc(loc)})` : ""}</div>
      <div class="mono" style="word-break:break-word">${esc(ev.raw_value || "—")}</div>
    </div>`;
}

function valRenderFindingsTable(list, emptyMsg) {
  const revBadgeInfo = (st) => {
    if (st === "CONFIRMED_BY_OFFICER") return ["confirmed", "Confirmed by Officer"];
    if (st === "DISMISSED_BY_OFFICER") return ["dismissed", "Dismissed by Officer"];
    return ["pending", "Machine-Generated · Pending Officer Review"];
  };
  return `
    <div tabindex="0" role="region" aria-label="Validation checklist findings" class="tablewrap">
      <table class="t val-table">
        <thead><tr>
          <th scope="col">Criterion &amp; Suite</th>
          <th scope="col">Severity</th>
          <th scope="col">Cross-Document Evidence, Delta &amp; Officer Review</th>
        </tr></thead>
        <tbody>
          ${list.length ? list.map((f) => {
            const [revCls, revTxt] = revBadgeInfo(f.review_status);
            const evA = valRenderEvBox("Evidence A", f.evidence_a);
            const evB = valRenderEvBox("Evidence B", f.evidence_b);
            return `
            <tr${f.obs_id ? ` id="obs-${esc(f.obs_id)}"` : ""}>
              <td>
                <b>${esc(f.criterion)}</b>
                <div class="mono muted" style="font-size:11px;margin-top:2px">${esc(f.obs_id ? `${f.obs_id} · ` : "")}${esc(f.suite || f.standard_ref || "")}</div>
              </td>
              <td>
                ${pill(f.severity || f.status, f.severity === "Critical" ? "bad" : (f.severity === "Major" ? "warn" : "neutral"))}
                <div class="mono muted" style="font-size:10.5px;margin-top:3px">${esc(f.status || "")}</div>
              </td>
              <td>
                ${(evA || evB) ? `<div class="val-ev-grid">${evA}${evB}</div>` : `<div>${esc(f.document_evidence || "")}</div>`}
                ${f.delta ? `<div class="val-delta-pill">Delta: ${esc(f.delta)}</div>` : ""}
                ${(f.description || f.standard_requirement) ? `<div class="muted" style="font-size:12px;margin-top:5px">${esc(f.description || f.standard_requirement)}</div>` : ""}
                ${f.recommendation ? `<div style="font-size:12px;margin-top:4px;color:var(--ink)"><b>Recommended Action:</b> ${esc(f.recommendation)}</div>` : ""}
                ${f.obs_id ? `
                <div class="val-review-bar">
                  <span class="val-review-badge ${revCls}">${esc(revTxt)}</span>
                  <input type="text" class="val-review-note" data-rev-note="${esc(f.obs_id)}" value="${esc(f.officer_note || "")}" placeholder="Officer remark / justification...">
                  <button type="button" class="btn ghost sm" data-rev-obs="${esc(f.obs_id)}" data-rev-act="CONFIRMED_BY_OFFICER">Confirm</button>
                  <button type="button" class="btn ghost sm" data-rev-obs="${esc(f.obs_id)}" data-rev-act="DISMISSED_BY_OFFICER">Dismiss</button>
                  ${f.review_status && f.review_status !== "PENDING_OFFICER_REVIEW" ? `<button type="button" class="btn ghost sm" data-rev-obs="${esc(f.obs_id)}" data-rev-act="PENDING_OFFICER_REVIEW">Reset</button>` : ""}
                </div>` : ""}
              </td>
            </tr>`;
          }).join("") : `<tr><td colspan="3" class="muted">${esc(emptyMsg)}</td></tr>`}
        </tbody>
      </table>
    </div>`;
}

function valRenderReportHtml(r, opts = {}) {
  const isJobRunning = !!opts.isJobRunning;
  if (!r) {
    return isJobRunning
      ? `<div class="empty">Extraction and Suites 1–8 validation are running above. Results will appear here automatically once complete.</div>`
      : `<div class="empty">Select a DPR project above or click <b>+ Submit / Upload DPR</b> to run 8-suite cross-document &amp; IRC/MoRTH validation.</div>`;
  }
  const vCls = valVerdictCls(r.overall_verdict);
  const scoreVal = typeof r.compliance_score === "number" ? r.compliance_score : null;
  const sig = r.signals || {};
  const passages = r.passages || [];
  const da = r.dpr_audit || {};
  const comp = da.completeness_matrix || [];
  const rec = da.reconciliation || {};
  const recRows = (rec.rows || []).filter((x) => x.schedule !== undefined || x.vol1 !== null || x.vol2 !== null || x.excel !== null || x.ppt !== null);
  const rfList = da.rule_findings || [];
  const xa = da.excel_audit || null;

  const allFindings = r.findings || [];
  const s7Findings = allFindings.filter((f) => String(f.obs_id || "").startsWith("S7-") || String(f.suite || "").includes("Standards Compliance"));
  const sevCounts = { Critical: 0, Major: 0, Minor: 0, Advisory: 0 };
  const suiteMap = {};
  const suiteMaxSev = {};
  const sevRank = { Critical: 4, Major: 3, Minor: 2, Advisory: 1 };
  let confirmedCnt = 0, dismissedCnt = 0, pendingCnt = 0;
  for (const f of allFindings) {
    const sv = f.severity || "Major";
    if (sevCounts[sv] !== undefined) sevCounts[sv] += 1;
    const su = f.suite || f.standard_ref || "General";
    suiteMap[su] = (suiteMap[su] || 0) + 1;
    if (!suiteMaxSev[su] || (sevRank[sv] || 0) > (sevRank[suiteMaxSev[su]] || 0)) suiteMaxSev[su] = sv;
    if (f.review_status === "CONFIRMED_BY_OFFICER") confirmedCnt += 1;
    else if (f.review_status === "DISMISSED_BY_OFFICER") dismissedCnt += 1;
    else pendingCnt += 1;
  }

  const compPresent = comp.filter((c) => c.status === "PRESENT").length;
  const compPartial = comp.filter((c) => c.status === "PARTIAL").length;
  const compMissing = comp.filter((c) => c.status === "MISSING").length;
  const tab = VAL.reportTab || "overview";

  const fmtVal = (v, u) => (v === null || v === undefined ? '<span class="muted">—</span>' : `<span class="mono">${esc(v)} ${u === "%" ? "%" : ""}</span>`);
  const fmtGapSrc = (lbl, s) => (!s || (!s.doc_name && !s.raw_value))
    ? ""
    : `<span class="val-crit-src"><b>${esc(lbl)}:</b> ${esc(s.doc_name)}${s.location ? ` <code>${esc(s.location)}</code>` : ""}${s.raw_value ? ` — “${esc(s.raw_value)}”` : ""}</span>`;

  const q = (VAL.searchQuery || "").trim().toLowerCase();
  const filtered = allFindings.filter((f) => {
    const okSev = VAL.severityFilter === "ALL" || (f.severity || "Major") === VAL.severityFilter;
    const okSuite = VAL.suiteFilter === "ALL" || (f.suite || f.standard_ref || "General") === VAL.suiteFilter;
    const okRev = VAL.reviewFilter === "ALL" || (f.review_status || "PENDING_OFFICER_REVIEW") === VAL.reviewFilter;
    if (!okSev || !okSuite || !okRev) return false;
    if (!q) return true;
    const hay = `${f.obs_id || ""} ${f.criterion || ""} ${f.suite || ""} ${f.description || ""} ${f.delta || ""} ${(f.evidence_a?.doc_name || "")} ${(f.evidence_a?.raw_value || "")} ${(f.evidence_b?.doc_name || "")} ${(f.evidence_b?.raw_value || "")}`.toLowerCase();
    return hay.includes(q);
  });

  const suiteEntries = [
    "Suite 1: Scope & Code Consistency",
    "Suite 2: Chainage Math & Continuity",
    "Suite 3: TCS Reconciliation",
    "Suite 4: Structure Reconciliation",
    "Suite 5: Alignment vs. Schedule-D Deviations",
    "Suite 6: Cost & Excel Integrity",
    "Suite 7: IRC / MoRTH / NHAI Standards Compliance",
    "Suite 8: DPR Completeness & Deliverable Gate",
  ];
  for (const su of Object.keys(suiteMap)) {
    if (!suiteEntries.includes(su)) suiteEntries.push(su);
  }

  let tabBody = "";
  if (tab === "overview") {
    tabBody = `
      <div class="card">
        <div class="row" style="margin-bottom:10px">
          <h2 style="margin:0">8-Suite Audit Coverage (click any suite to inspect findings)</h2>
          <span class="spacer"></span>
          <span class="mono muted" style="font-size:11.5px">Confirmed: ${confirmedCnt} · Dismissed: ${dismissedCnt} · Pending: ${pendingCnt}</span>
        </div>
        <div class="val-suite-grid">
          ${suiteEntries.map((su) => {
            const cnt = suiteMap[su] || 0;
            const maxSv = suiteMaxSev[su] || "Clean";
            const badgeCls = cnt === 0 ? "ok" : (maxSv === "Critical" ? "bad" : (maxSv === "Major" ? "warn" : "neutral"));
            const destTab = su.includes("Standards Compliance") ? "standards" : "discrepancies";
            return `
              <button type="button" class="val-suite-card" data-jump-suite="${esc(su)}" data-jump-tab="${esc(destTab)}">
                <div class="row" style="gap:6px">
                  <b style="font-size:12.5px;color:var(--ink)">${esc(su.split(":")[0])}</b>
                  <span class="spacer"></span>
                  ${pill(cnt === 0 ? "0 MATCH" : `${cnt} · ${maxSv}`, badgeCls)}
                </div>
                <div class="muted" style="font-size:11.5px">${esc(su.includes(":") ? su.split(":").slice(1).join(":").trim() : su)}</div>
              </button>`;
          }).join("")}
        </div>
      </div>

      <div class="grid2">
        <div class="card">
          <div class="row" style="margin-bottom:8px">
            <h2 style="margin:0">Top Critical DPR Mismatches</h2>
            <span class="spacer"></span>
            <button type="button" class="btn ghost sm" data-rep-tab="discrepancies">View All (${allFindings.length}) →</button>
          </div>
          ${(r.critical_gaps || []).length ? `<div class="banner block" style="margin:0"><ul class="val-crit-list" style="margin-top:0">${r.critical_gaps.map((g) => {
            if (typeof g === "string") return `<li>${esc(g)}</li>`;
            const sA = fmtGapSrc("A", g.source_a);
            const sB = fmtGapSrc("B", g.source_b);
            return `<li>
              <div class="val-crit-head">
                <b>${esc(g.title || "")}</b>
                ${g.delta ? `<span class="val-delta-pill" style="margin-top:0">Delta: ${esc(g.delta)}</span>` : ""}
                ${g.obs_id ? `<button type="button" class="val-crit-jump" data-jump-obs="${esc(g.obs_id)}" title="Open ${esc(g.obs_id)} in Discrepancies">${esc(g.obs_id)} ↓</button>` : ""}
              </div>
              ${(sA || sB) ? `<div class="val-crit-srcs">${sA}${sB}</div>` : ""}
            </li>`;
          }).join("")}</ul></div>` : `<div class="empty">No critical mismatches flagged.</div>`}
        </div>

        <div class="card">
          <div class="row" style="margin-bottom:8px">
            <h2 style="margin:0">Broken IRC / MoRTH / NHAI Standards (Suite 7)</h2>
            <span class="spacer"></span>
            <button type="button" class="btn accent sm" data-rep-tab="standards">Inspect Standards (${s7Findings.length}) →</button>
          </div>
          ${s7Findings.length ? `<div class="val-criteria-list" style="margin-top:0">
            ${s7Findings.map((f) => {
              const eb = f.evidence_b || {};
              const ea = f.evidence_a || {};
              const codeRef = eb.doc_name ? `${eb.doc_name}${eb.page_or_sheet ? ` (${eb.page_or_sheet})` : ""}` : (f.standard_ref || "");
              const dprRef = ea.doc_name ? `${ea.doc_name}${ea.page_or_sheet ? ` (${ea.page_or_sheet})` : ""}` : "";
              return `
                <div class="val-crit-row" style="align-items:flex-start;padding-bottom:8px">
                  <div style="min-width:0">
                    <div class="row" style="gap:6px;margin-bottom:2px">
                      ${pill(f.severity || "Major", f.severity === "Critical" ? "bad" : (f.severity === "Major" ? "warn" : "neutral"))}
                      <b>${esc(f.criterion)}</b>
                    </div>
                    ${dprRef ? `<div class="mono muted" style="font-size:11px">DPR: ${esc(dprRef)} — ${esc((ea.raw_value || "").slice(0, 90))}</div>` : ""}
                    ${codeRef ? `<div class="mono" style="font-size:11px;color:var(--violet)">Standard: ${esc(codeRef)}</div>` : ""}
                  </div>
                  ${f.obs_id ? `<button type="button" class="btn ghost sm" data-jump-std="${esc(f.obs_id)}" style="flex:none">Open</button>` : ""}
                </div>`;
            }).join("")}
          </div>` : `<div class="empty">No Suite 7 IRC / MoRTH violations flagged.</div>`}
        </div>
      </div>`;
  } else if (tab === "standards") {
    tabBody = `
      <div class="card">
        <div class="row" style="margin-bottom:8px">
          <div>
            <h2 style="margin:0">IRC / MoRTH / NHAI Standards Compliance (${s7Findings.length} findings)</h2>
            <div class="muted" style="font-size:12.5px">Compares extracted TCS geometry, horizontal curves, pavement crust thickness, and MoRTH editions against indexed Standards KB (<code>nh753b_reference_docling_v1</code>).</div>
          </div>
          <span class="spacer"></span>
          ${rfList.length ? `<span class="mono muted" style="font-size:11px">${esc((da.circular_sources || []).map((c) => c.ref).join(" · "))}</span>` : ""}
        </div>
        ${valRenderFindingsTable(s7Findings, "No IRC / MoRTH / NHAI standards violations detected.")}
      </div>`;
  } else if (tab === "discrepancies") {
    tabBody = `
      <div class="card">
        <div class="row" style="margin-bottom:6px">
          <h2 style="margin:0">All Discrepancies &amp; Officer Review (${filtered.length}${filtered.length !== allFindings.length ? ` of ${allFindings.length}` : ""})</h2>
          <span class="spacer"></span>
          <span class="mono muted" role="status" aria-atomic="true" style="font-size:11.5px">Showing ${filtered.length} of ${allFindings.length} findings · Confirmed: ${confirmedCnt} · Dismissed: ${dismissedCnt} · Pending: ${pendingCnt}</span>
        </div>

        <div class="val-sev-grid" role="group" aria-label="Filter by severity">
          <button type="button" class="val-sev-card ${VAL.severityFilter === "ALL" ? "active" : ""}" data-sev-filter="ALL">
            <span class="n">${allFindings.length}</span><span class="lbl">All Findings</span>
          </button>
          <button type="button" class="val-sev-card sev-crit ${VAL.severityFilter === "Critical" ? "active" : ""}" data-sev-filter="Critical">
            <span class="n">${sevCounts.Critical}</span><span class="lbl">Critical</span>
          </button>
          <button type="button" class="val-sev-card sev-maj ${VAL.severityFilter === "Major" ? "active" : ""}" data-sev-filter="Major">
            <span class="n">${sevCounts.Major}</span><span class="lbl">Major</span>
          </button>
          <button type="button" class="val-sev-card sev-min ${VAL.severityFilter === "Minor" ? "active" : ""}" data-sev-filter="Minor">
            <span class="n">${sevCounts.Minor}</span><span class="lbl">Minor</span>
          </button>
          <button type="button" class="val-sev-card sev-adv ${VAL.severityFilter === "Advisory" ? "active" : ""}" data-sev-filter="Advisory">
            <span class="n">${sevCounts.Advisory}</span><span class="lbl">Advisory</span>
          </button>
        </div>

        <div class="val-filter-bar">
          <label for="valSuiteFilter" style="font-size:12px;font-weight:600">Suite:</label>
          <select id="valSuiteFilter">
            <option value="ALL" ${VAL.suiteFilter === "ALL" ? "selected" : ""}>All Suites (${allFindings.length})</option>
            ${Object.entries(suiteMap).map(([su, cnt]) => `<option value="${esc(su)}" ${VAL.suiteFilter === su ? "selected" : ""}>${esc(su)} (${cnt})</option>`).join("")}
          </select>
          <label for="valReviewFilter" style="font-size:12px;font-weight:600">Review:</label>
          <select id="valReviewFilter">
            <option value="ALL" ${VAL.reviewFilter === "ALL" ? "selected" : ""}>All Statuses</option>
            <option value="PENDING_OFFICER_REVIEW" ${VAL.reviewFilter === "PENDING_OFFICER_REVIEW" ? "selected" : ""}>Pending (${pendingCnt})</option>
            <option value="CONFIRMED_BY_OFFICER" ${VAL.reviewFilter === "CONFIRMED_BY_OFFICER" ? "selected" : ""}>Confirmed (${confirmedCnt})</option>
            <option value="DISMISSED_BY_OFFICER" ${VAL.reviewFilter === "DISMISSED_BY_OFFICER" ? "selected" : ""}>Dismissed (${dismissedCnt})</option>
          </select>
          <input type="search" id="valSearchInp" class="val-search-inp" value="${esc(VAL.searchQuery)}" placeholder="Search chainage (e.g. 119+192), file, or code...">
          ${(VAL.severityFilter !== "ALL" || VAL.suiteFilter !== "ALL" || VAL.reviewFilter !== "ALL" || q) ? `<button type="button" class="btn ghost sm" id="valClearFiltersBtn">Reset Filters</button>` : ""}
        </div>
        ${valRenderFindingsTable(filtered, "No findings match the current Severity / Suite / Search filter.")}
      </div>`;
  } else if (tab === "reconciliation") {
    tabBody = `
      ${recRows.length ? `
      <div class="card">
        <div class="row" style="margin-bottom:8px">
          <h2 style="margin:0">Cross-Document Cost, Chainage &amp; Scope Reconciliation (Schedules ↔ Cost Estimate ↔ PATSC PPT)</h2>
          <span class="spacer"></span>
          ${pill(rec.status || "SINGLE_SOURCE", rec.status === "MATCH" ? "ok" : (rec.status === "MISMATCH" ? "bad" : "warn"))}
        </div>
        <div class="tablewrap" tabindex="0">
          <table class="t val-table">
            <thead><tr><th>Metric</th><th>Schedules / Reports</th><th>Curve / TCS</th><th>Cost Estimate (Excel)</th><th>PATSC PPT</th><th>Status</th></tr></thead>
            <tbody>
              ${recRows.map((row) => `
                <tr>
                  <td><b>${esc(row.label)}</b> <span class="muted">(${esc(row.unit)})</span></td>
                  <td>${fmtVal(row.schedule ?? row.vol1, row.unit)}</td>
                  <td>${fmtVal(row.curve_tcs ?? row.vol2, row.unit)}</td>
                  <td>${fmtVal(row.excel, row.unit)}</td>
                  <td>${fmtVal(row.ppt, row.unit)}</td>
                  <td>${pill(row.status, row.status === "MATCH" ? "ok" : (row.status === "MISMATCH" ? "bad" : "warn"))}</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>` : `<div class="empty">No cross-document reconciliation matrix available for this project.</div>`}

      ${(sig.codes_referenced?.length || sig.parameters?.length || xa) ? `
      <div class="card">
        <div class="row" style="margin-bottom:8px">
          <h2 style="margin:0">Extracted Engineering Signals &amp; Workbook Integrity</h2>
          <span class="spacer"></span>
          ${xa ? pill(`Excel sheets: ${xa.sheets_count ?? "?"} · ${xa.row_count ?? xa.capex_details_count ?? 0} rows`, (xa.formula_errors?.length ? "bad" : "ok")) : ""}
        </div>
        ${sig.codes_referenced?.length ? `<div class="chips" style="margin-bottom:10px">${sig.codes_referenced.map((c) => `<span class="chip v">${esc(c)}</span>`).join("")}</div>` : ""}
        ${sig.parameters?.length ? `<dl class="kv">${sig.parameters.map((p) => `<dt>${esc(p.name)}</dt><dd class="mono">${esc(p.values)}</dd>`).join("")}</dl>` : ""}
      </div>` : ""}`;
  } else if (tab === "completeness") {
    tabBody = comp.length ? `
      <div class="card">
        <div class="row" style="margin-bottom:8px">
          <h2 style="margin:0">DPR Submission Completeness Gate (${comp.length} mandatory deliverables)</h2>
          <span class="spacer"></span>
          <span class="mono muted" style="font-size:11.5px">Present: ${compPresent} · Partial: ${compPartial} · Missing: ${compMissing}</span>
        </div>
        <div class="tablewrap" tabindex="0">
          <table class="t val-table">
            <thead><tr><th>Deliverable</th><th>Status</th><th>Matched Source / Notes</th><th>Reference</th></tr></thead>
            <tbody>
              ${comp.map((c) => `
                <tr>
                  <td><b>${esc(c.deliverable)}</b></td>
                  <td>${pill(c.status, c.status === "PRESENT" ? "ok" : (c.status === "PARTIAL" ? "warn" : "bad"))}</td>
                  <td style="font-size:12px">${esc(c.note || "")}</td>
                  <td class="mono muted" style="font-size:11px">${esc(c.standard_ref || "")}</td>
                </tr>`).join("")}
            </tbody>
          </table>
        </div>
      </div>` : `<div class="empty">No completeness checklist data available for this run.</div>`;
  }

  return `
    <div class="card">
      <div class="row">
        <div>
          <div class="eyebrow">${esc(r.domain_name)} · ${esc(r.doc_type_label)}${r.doc_subsection_label ? ` · ${esc(r.doc_subsection_label)}` : ""}</div>
          <h2 style="margin:4px 0 0">${esc(r.document_title)}</h2>
        </div>
        <span class="spacer"></span>
        ${pill(r.overall_verdict || "REVIEW", vCls)}
        ${scoreVal !== null ? pill(`${scoreVal}% compliant`, vCls) : pill("preflight", "neutral")}
        ${r.retrieval_mode === "offline_sqlite_kg" ? pill("SQLite + KG offline fallback", "warn") : ""}
      </div>
      ${scoreVal !== null ? `<div class="row" style="margin:8px 0 4px"><progress class="val-progress" max="100" value="${scoreVal}"></progress></div>` : ""}
      <div class="row" style="margin-top:6px">
        <span style="font-size:13px">${esc(r.executive_summary)}</span>
        <span class="spacer"></span>
        <a class="btn ghost sm" id="valDlXlsxBtn" href="/api/validation/export.xlsx?project=${encodeURIComponent(r.project_id || VAL.projectId || "")}" download>Download Excel (.xlsx)</a>
        <button type="button" class="btn ghost sm" id="valCopyMdBtn">Copy Markdown</button>
        <button type="button" class="btn ghost sm" id="valDlJsonBtn">Download JSON</button>
      </div>
      ${r.corpus_status === "empty" && !isJobRunning ? `
        <div class="banner abst" style="margin-top:10px">
          <b>${esc(r.domain_name)} DataBank is empty (0 indexed documents in <code>${esc(r.collection_prefix)}</code>).</b>
          <button type="button" class="btn accent sm" id="valGoIngestBtn" style="margin-left:8px">+ Upload DPR Files</button>
        </div>` : ""}
    </div>

    <div class="val-kpi-strip" role="group" aria-label="Quick validation sections">
      <button type="button" class="val-kpi-card ${tab === "overview" ? "active" : ""}" data-rep-tab="overview">
        <span class="k-lbl">1. Executive Brief</span>
        <span class="k-num">${allFindings.length} Total</span>
        <span class="k-sub">8-suite summary &amp; top risks</span>
      </button>
      <button type="button" class="val-kpi-card kpi-std ${tab === "standards" ? "active" : ""}" data-rep-tab="standards">
        <span class="k-lbl">2. IRC / MoRTH Codes</span>
        <span class="k-num">${s7Findings.length} Flagged</span>
        <span class="k-sub">Suite 7 compliance vs KB</span>
      </button>
      <button type="button" class="val-kpi-card kpi-crit ${tab === "discrepancies" ? "active" : ""}" data-rep-tab="discrepancies">
        <span class="k-lbl">3. Discrepancy Workbench</span>
        <span class="k-num">${sevCounts.Critical} Crit · ${sevCounts.Major} Maj</span>
        <span class="k-sub">${sevCounts.Minor} Minor · ${sevCounts.Advisory} Advisory</span>
      </button>
      <button type="button" class="val-kpi-card ${tab === "reconciliation" ? "active" : ""}" data-rep-tab="reconciliation">
        <span class="k-lbl">4. Reconciliation &amp; Cost</span>
        <span class="k-num">${recRows.length} Metrics</span>
        <span class="k-sub">${xa?.formula_errors?.length ? `${xa.formula_errors.length} Excel errors` : "TCS, Structure & BOQ sums"}</span>
      </button>
      <button type="button" class="val-kpi-card ${tab === "completeness" ? "active" : ""}" data-rep-tab="completeness">
        <span class="k-lbl">5. Completeness Gate</span>
        <span class="k-num">${compPresent}/${comp.length || 17} Present</span>
        <span class="k-sub">${compPartial} Partial · ${compMissing} Missing</span>
      </button>
    </div>

    <div class="tabs val-subtabs" role="tablist" aria-label="Validation Report Sections">
      <button type="button" role="tab" aria-selected="${tab === "overview"}" class="${tab === "overview" ? "on" : ""}" data-rep-tab="overview">Overview</button>
      <button type="button" role="tab" aria-selected="${tab === "standards"}" class="${tab === "standards" ? "on" : ""}" data-rep-tab="standards">IRC &amp; Standards (${s7Findings.length})</button>
      <button type="button" role="tab" aria-selected="${tab === "discrepancies"}" class="${tab === "discrepancies" ? "on" : ""}" data-rep-tab="discrepancies">All Discrepancies (${allFindings.length})</button>
      <button type="button" role="tab" aria-selected="${tab === "reconciliation"}" class="${tab === "reconciliation" ? "on" : ""}" data-rep-tab="reconciliation">Reconciliation &amp; Cost</button>
      <button type="button" role="tab" aria-selected="${tab === "completeness"}" class="${tab === "completeness" ? "on" : ""}" data-rep-tab="completeness">Completeness (${comp.length})</button>
    </div>

    ${tabBody}

    ${passages.length ? `
      <div><div class="row"><h2 style="margin:0">Grounded Reference Evidence (${passages.length})</h2><span class="spacer"></span><span class="mono muted">${esc(r.collection_prefix)}* · Qdrant</span></div></div>
      ${passages.map((p) => `
        <div class="passage" id="vp-${p.n}">
          <div class="ph"><span class="n">[${p.n}]</span><span class="t" data-br-book="${esc(p.book_slug)}">${esc(p.book_title)}</span>
            ${pill(`p. ${p.page_number}`, "neutral")}
          </div>
          <div class="body">${esc(p.text || "")}</div>
        </div>`).join("")}
    ` : ""}
  `;
}

function valToMarkdown(r) {
  const lines = [
    `# CivilSmriti Validation Report — ${r.document_title}`,
    `- **Domain:** ${r.domain_name} (${r.authority})`,
    `- **Profile:** ${r.doc_type_label}${r.doc_subsection_label ? ` -> ${r.doc_subsection_label}` : ""}`,
    `- **Verdict:** ${r.overall_verdict}${r.compliance_score !== null ? ` (${r.compliance_score}%)` : ""}`,
    `- **Report ID:** ${r.report_id}`,
    "",
    `## Executive Summary`,
    r.executive_summary || "",
    "",
    `## Findings`,
  ];
  for (const f of r.findings || []) {
    const rev = f.review_status || "PENDING_OFFICER_REVIEW";
    lines.push(`- **[${f.severity || f.status} | ${rev}] ${f.criterion}** (${f.suite || f.standard_ref}): ${f.document_evidence}${f.delta ? ` | Delta: ${f.delta}` : ""} Action: ${f.recommendation}`);
  }
  return lines.join("\n");
}

function valBindReportActions(col, report) {
  if (!report) return;
  const rerender = () => {
    col.innerHTML = valRenderReportHtml(report, { isJobRunning: VAL.activeJob?.status === "running" });
    valBindReportActions(col, report);
  };
  const flashObsRow = (targetId) => {
    const row = col.querySelector(`#obs-${CSS.escape(targetId)}`);
    if (row) {
      row.scrollIntoView({ behavior: "smooth", block: "center" });
      row.classList.remove("val-row-flash");
      void row.offsetWidth;
      row.classList.add("val-row-flash");
    }
  };
  $$("[data-rep-tab]", col).forEach((btn) => {
    btn.onclick = () => {
      VAL.reportTab = btn.dataset.repTab || "overview";
      rerender();
    };
  });
  $$("[data-jump-suite]", col).forEach((btn) => {
    btn.onclick = () => {
      const su = btn.dataset.jumpSuite || "ALL";
      const destTab = btn.dataset.jumpTab || "discrepancies";
      VAL.suiteFilter = su;
      VAL.severityFilter = "ALL";
      VAL.reviewFilter = "ALL";
      VAL.searchQuery = "";
      VAL.reportTab = destTab;
      rerender();
    };
  });
  $$("[data-jump-std]", col).forEach((btn) => {
    btn.onclick = () => {
      const targetId = btn.dataset.jumpStd;
      VAL.reportTab = "standards";
      rerender();
      if (targetId) flashObsRow(targetId);
    };
  });
  $$("[data-sev-filter]", col).forEach((btn) => {
    btn.onclick = () => {
      VAL.severityFilter = btn.dataset.sevFilter || "ALL";
      rerender();
    };
  });
  $$("[data-jump-obs]", col).forEach((btn) => {
    btn.onclick = () => {
      const targetId = btn.dataset.jumpObs;
      if (!targetId) return;
      VAL.reportTab = "discrepancies";
      VAL.severityFilter = "ALL";
      VAL.suiteFilter = "ALL";
      VAL.reviewFilter = "ALL";
      VAL.searchQuery = "";
      rerender();
      flashObsRow(targetId);
    };
  });
  const suiteSel = $("#valSuiteFilter", col);
  if (suiteSel) {
    suiteSel.onchange = () => {
      VAL.suiteFilter = suiteSel.value || "ALL";
      rerender();
    };
  }
  const revSel = $("#valReviewFilter", col);
  if (revSel) {
    revSel.onchange = () => {
      VAL.reviewFilter = revSel.value || "ALL";
      rerender();
    };
  }
  const searchInp = $("#valSearchInp", col);
  if (searchInp) {
    searchInp.oninput = () => {
      const pos = searchInp.selectionStart ?? searchInp.value.length;
      VAL.searchQuery = searchInp.value;
      rerender();
      const nextInp = $("#valSearchInp", col);
      if (nextInp) {
        nextInp.focus();
        try { nextInp.setSelectionRange(pos, pos); } catch (_) {}
      }
    };
  }
  const clrBtn = $("#valClearFiltersBtn", col);
  if (clrBtn) {
    clrBtn.onclick = () => {
      VAL.severityFilter = "ALL";
      VAL.suiteFilter = "ALL";
      VAL.reviewFilter = "ALL";
      VAL.searchQuery = "";
      rerender();
    };
  }
  $$("[data-rev-obs]", col).forEach((btn) => {
    btn.onclick = async () => {
      const obsId = btn.dataset.revObs;
      const reviewStatus = btn.dataset.revAct;
      const noteEl = col.querySelector(`[data-rev-note="${CSS.escape(obsId)}"]`);
      const officerNote = noteEl ? noteEl.value.trim() : "";
      btn.disabled = true;
      try {
        const res = await api("/api/validation/review", {
          method: "POST",
          json: {
            project_id: report.project_id || VAL.projectId || "",
            obs_id: obsId,
            review_status: reviewStatus,
            officer_note: officerNote,
          },
        });
        for (const f of report.findings || []) {
          if (f.obs_id === obsId) {
            f.review_status = res.review_status;
            f.officer_note = res.officer_note;
          }
        }
        rerender();
        toast(`Saved review for ${obsId}: ${reviewStatus}`);
      } catch (err) {
        btn.disabled = false;
        toast(err.message || "Failed to save officer review");
      }
    };
  });
  const goIng = $("#valGoIngestBtn", col);
  if (goIng) goIng.onclick = () => valOpenSubmitModal({ mode: "existing", activeProject: report?.project_id || VAL.projectId });
  const copyBtn = $("#valCopyMdBtn", col);
  if (copyBtn) copyBtn.onclick = async () => {
    try { await navigator.clipboard.writeText(valToMarkdown(report)); toast("Validation report copied as Markdown."); }
    catch (_) { toast("Clipboard unavailable in this browser context."); }
  };
  const dlBtn = $("#valDlJsonBtn", col);
  if (dlBtn) dlBtn.onclick = () => {
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${report.report_id || "validation-report"}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
  };
  $$("[data-vcite]", col).forEach((btn) => (btn.onclick = () => $(`#vp-${btn.dataset.vcite}`)?.scrollIntoView({ behavior: "smooth", block: "center" })));
  $$("[data-br-book]", col).forEach((el) => (el.onclick = () => typeof brOpenBookDrawer === "function" && brOpenBookDrawer(el.dataset.brBook)));
  $$(".val-thumb-btn", col).forEach((btn) => (btn.onclick = () => typeof brOpenImageModal === "function" && brOpenImageModal(btn.dataset.src, btn.dataset.title, btn.dataset.cap)));
}

function valRenderJobBannerHtml(job) {
  if (!job || job.status !== "running") return "";
  const done = Number(job.files_done || 0);
  const tot = Number(job.files_total || 0);
  const pct = tot > 0 ? Math.max(8, Math.round((done / tot) * 100)) : null;
  const elapsedSec = job.started_at ? Math.max(0, (Date.now() / 1000) - Number(job.started_at)).toFixed(0) : null;
  const completed = new Set(job.completed_files || []);
  const queued = Array.isArray(job.queued_files) ? job.queued_files : [];
  const cur = job.current_file || "";
  const allNames = Array.from(new Set([...completed, ...(cur ? [cur] : []), ...queued])).filter(Boolean);
  return `
    <div class="card" style="background:#FFFBEB;border-color:#FDE68A;color:#92400E">
      <div class="row" style="gap:10px;align-items:center">
        <span class="spin"></span>
        <div style="flex:1;min-width:0">
          <div style="font-weight:700;font-size:14px">${esc(job.stage || "Processing DPR…")}${elapsedSec !== null ? ` <span class="mono" style="font-weight:500;font-size:12px">(${elapsedSec}s)</span>` : ""}</div>
          ${tot > 0 ? `<div class="muted" style="font-size:12px;color:#B45309">${done} of ${tot} uploaded file(s) extracted · Audit runs after extraction completes</div>` : ""}
        </div>
        <button type="button" class="btn ghost sm" id="valBannerStopBtn" style="border-color:#F59E0B;color:#92400E" ${job.cancel_requested ? "disabled" : ""}>${job.cancel_requested ? "Stopping…" : "Stop Processing"}</button>
      </div>
      ${pct !== null ? `<progress class="val-progress" style="margin-top:8px" max="100" value="${pct}"></progress>` : `<progress class="val-progress" style="margin-top:8px"></progress>`}
      ${allNames.length ? `
        <div class="chips" style="margin-top:8px">
          ${allNames.map((fn) => {
            if (fn === cur) return `<span class="chip" style="background:#FEF3C7;border-color:#F59E0B;color:#92400E">Processing: ${esc(fn)}</span>`;
            if (completed.has(fn)) return `<span class="chip" style="background:#ECFDF5;border-color:#A7F3D0;color:#065F46">Indexed: ${esc(fn)}</span>`;
            return `<span class="chip" style="background:#FFFBEB;border-color:#FDE68A;color:#B45309">Queued: ${esc(fn)}</span>`;
          }).join("")}
        </div>` : ""}
    </div>`;
}

async function viewValidation() {
  const gen = S._renderGen;
  if (VAL._valPollTimer) { clearTimeout(VAL._valPollTimer); VAL._valPollTimer = null; }
  const dom = "highways";
  if (!VAL.projectId && typeof brActiveProject === "function") VAL.projectId = brActiveProject();
  const projQ = VAL.projectId ? `?project=${encodeURIComponent(VAL.projectId)}` : "";
  const chkData = await api(`/api/validation/checklists${projQ}`);
  if (gen !== S._renderGen) return;
  VAL.checklists = chkData;
  VAL.activeJob = chkData.active_job || null;
  if (!VAL.projectId || !(chkData.projects || []).includes(VAL.projectId)) {
    VAL.projectId = chkData.active_project || (chkData.projects || [])[0] || "";
  }
  if (typeof brSetActiveProject === "function") brSetActiveProject(VAL.projectId);
  const histData = await api(`/api/validation/history?domain=${encodeURIComponent(dom)}&project=${encodeURIComponent(VAL.projectId)}&limit=10`).catch(() => ({ reports: [] }));
  if (gen !== S._renderGen) return;
  VAL.history[dom] = histData.reports || [];
  if ((!VAL.reports[dom] || VAL.reports[dom].project_id !== VAL.projectId) && VAL.history[dom].length) {
    VAL.reports[dom] = VAL.history[dom][0];
  }

  const sec = valSecFor(dom);
  if (!sec) {
    $("#view").innerHTML = `<div class="empty">Validation checklists unavailable.</div>`;
    return;
  }
  const activeType = VAL.docType[dom] && sec.doc_types.some((d) => d.id === VAL.docType[dom]) ? VAL.docType[dom] : sec.doc_types[0].id;
  VAL.docType[dom] = activeType;
  const activeProfile = sec.doc_types.find((d) => d.id === activeType) || sec.doc_types[0];
  const activeSubs = activeProfile.subsections || [];
  let activeSub = "";
  if (activeSubs.length) {
    activeSub = VAL.docSubsection[dom] && activeSubs.some((s) => s.id === VAL.docSubsection[dom]) ? VAL.docSubsection[dom] : activeSubs[0].id;
  }
  VAL.docSubsection[dom] = activeSub;

  $("#view").innerHTML = `
    <div class="row" style="align-items:center;margin-bottom:14px">
      <div style="min-width:240px;flex:1">
        <div class="eyebrow">Active Project · DPR Validation</div>
        <h1 style="margin:2px 0 0">${esc(VAL.projectId || "DPR")} — Consistency &amp; Compliance</h1>
      </div>
      <div class="row" style="gap:8px;align-items:center">
        <button type="button" class="btn ghost sm" id="valQuickRerunBtn" ${VAL.inFlight ? "disabled" : ""}>Re-run Audit</button>
        <button type="button" class="btn accent" id="valOpenSubmitBtn">+ Submit / Upload DPR</button>
      </div>
    </div>

    <div role="tabpanel" aria-label="Project DPR Validation" class="stack">
      <div id="valJobBannerWrap">${valRenderJobBannerHtml(VAL.activeJob)}</div>
      <div id="valReportCol" class="stack">${valRenderReportHtml(VAL.reports[dom], { isJobRunning: VAL.activeJob?.status === "running" })}</div>

      <details class="card">
        <summary style="cursor:pointer;font-weight:600">Recent Validations (${VAL.history[dom].length}) &amp; Validation Criteria (${activeProfile.criteria.length})</summary>
        <div class="grid2" style="margin-top:12px">
          <div>
            <h3 style="margin-top:0">Recent ${esc(sec.name)} Runs</h3>
            <div class="stack" id="valHistList">
              ${VAL.history[dom].length ? VAL.history[dom].map((h) => `
                <button type="button" class="val-hist-item" data-vhid="${esc(h.report_id)}">
                  <div style="min-width:0">
                    <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(h.document_title)}</div>
                    <div class="mono muted" style="font-size:11px">${esc(h.doc_type_label || h.doc_type)}${h.doc_subsection_label ? ` · ${esc(h.doc_subsection_label)}` : ""} · ${esc(fmtTime(h.created_at))}</div>
                  </div>
                  ${pill(h.overall_verdict, valVerdictCls(h.overall_verdict))}
                </button>`).join("") : `<div class="muted" style="font-size:13px">No ${esc(sec.name)} validations recorded yet.</div>`}
            </div>
          </div>
          <div>
            <h3 style="margin-top:0">Checklist Criteria — ${esc(activeProfile.label)}</h3>
            <div class="val-criteria-list" id="valCriteriaPreview">
              ${activeProfile.criteria.map((c) => `
                <div class="val-crit-row">
                  <div><b>${esc(c.criterion)}</b><div class="mono muted" style="font-size:11px">${esc(c.standard_ref)}</div></div>
                  ${pill(c.severity_on_fail || "major", valVerdictCls(c.severity_on_fail === "critical" ? "FAIL" : "PARTIAL"))}
                </div>`).join("")}
            </div>
          </div>
        </div>
      </details>
    </div>
  `;

  // Sync validation section tabs cleanly with sidebar domain switcher + ArrowLeft/ArrowRight navigation
  const tabs = $$('[role="tab"][data-vdom]', $("#view"));
  tabs.forEach((tb, idx) => {
    tb.onclick = () => {
      if (tb.dataset.vdom !== dom) setDomain(tb.dataset.vdom);
    };
    tb.onkeydown = (e) => {
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        const nxt = tabs[(idx + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
        nxt.focus();
        if (nxt.dataset.vdom !== dom) setDomain(nxt.dataset.vdom);
      }
    };
  });

  const openExistingModal = () => valOpenSubmitModal({
    mode: "existing",
    projects: chkData.projects || [VAL.projectId],
    activeProject: VAL.projectId,
    sampleTitle: sec.sample_title,
  });
  const openBtn = $("#valOpenSubmitBtn");
  if (openBtn) openBtn.onclick = openExistingModal;
  const upCorp = $("#valUploadCorpusBtn");
  if (upCorp) upCorp.onclick = openExistingModal;

  valBindReportActions($("#valReportCol"), VAL.reports[dom]);
  const goIng = $("#valGoIngestBtn", $("#valReportCol"));
  if (goIng) goIng.onclick = openExistingModal;

  const bindBannerStop = () => {
    const sb = $("#valBannerStopBtn", $("#valJobBannerWrap"));
    if (sb && VAL.activeJob?.job_id) {
      sb.onclick = async () => {
        sb.disabled = true;
        sb.textContent = "Stopping…";
        await valCancelJob(VAL.activeJob.job_id);
      };
    }
  };
  bindBannerStop();

  if (VAL.activeJob?.status === "running" && VAL.activeJob?.job_id) {
    const watchedId = VAL.activeJob.job_id;
    const pollBanner = async () => {
      if (VAL._valPollTimer) { clearTimeout(VAL._valPollTimer); VAL._valPollTimer = null; }
      if (gen !== S._renderGen || S.view !== "validation") return;
      try {
        const j = await api(`/api/validation/jobs/${encodeURIComponent(watchedId)}`);
        if (gen !== S._renderGen || S.view !== "validation") return;
        VAL.activeJob = j;
        const bw = $("#valJobBannerWrap");
        if (bw) {
          bw.innerHTML = valRenderJobBannerHtml(j);
          bindBannerStop();
        }
        if (j.status === "running") {
          VAL._valPollTimer = setTimeout(pollBanner, 2000);
          return;
        }
        if (j.status === "done" && j.report) {
          VAL.reports[dom] = j.report;
          toast(`Audit complete for ${VAL.projectId}: ${j.report.overall_verdict}${j.report.compliance_score !== null ? ` (${j.report.compliance_score}%)` : ""}`);
        } else if (j.status === "cancelled") {
          toast(j.stage || "Stopped processing.");
        } else if (j.status === "error") {
          toast(j.error || "Validation failed.");
        }
        await viewValidation();
      } catch (_) {}
    };
    VAL._valPollTimer = setTimeout(pollBanner, 2000);
  }

  const rerunBtn = $("#valQuickRerunBtn");
  if (rerunBtn) {
    rerunBtn.onclick = async () => {
      if (VAL.inFlight || !VAL.projectId) return;
      VAL.inFlight = true;
      rerunBtn.disabled = true;
      rerunBtn.textContent = "Running Suites 1–8…";
      try {
        const fd = new FormData();
        fd.append("domain", dom);
        fd.append("project_id", VAL.projectId);
        fd.append("doc_type", VAL.docType[dom]);
        fd.append("doc_subsection", VAL.projectId);
        const data = await valRunAsyncJob(fd, (job) => {
          if (rerunBtn.isConnected && job?.stage) rerunBtn.textContent = job.stage;
        });
        VAL.reports[dom] = data;
        VAL.severityFilter = "ALL";
        VAL.suiteFilter = "ALL";
        await viewValidation();
        toast(`Re-run complete: ${data.overall_verdict}${data.compliance_score !== null ? ` (${data.compliance_score}%)` : ""}`);
      } catch (err) {
        toast(err?.message || "Re-run failed.");
      } finally {
        VAL.inFlight = false;
        if (rerunBtn.isConnected) {
          rerunBtn.disabled = false;
          rerunBtn.textContent = "Re-run Audit";
        }
      }
    };
  }

  $$("[data-vhid]", $("#valHistList")).forEach((btn) => {
    btn.onclick = async () => {
      try {
        const full = await api(`/api/validation/reports/${encodeURIComponent(btn.dataset.vhid)}?project=${encodeURIComponent(VAL.projectId)}`);
        VAL.reports[dom] = full;
        VAL.severityFilter = "ALL";
        VAL.suiteFilter = "ALL";
        const col = $("#valReportCol");
        col.innerHTML = valRenderReportHtml(full, { isJobRunning: VAL.activeJob?.status === "running" });
        valBindReportActions(col, full);
      } catch (err) { toast(err.message); }
    };
  });
}
