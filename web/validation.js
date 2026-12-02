/* Engineering Document Validation view for CivilSmriti by Aagento Systems.
   Focused exclusively on Highway & Bridge Document Validation (NHAI / IRC / MoRTH).
   Loaded before app.js; uses app.js & bridge.js helpers at call time. */
"use strict";

const VAL = {
  checklists: null,
  docType: { highways: "nhai_technical_schedules" },
  docSubsection: { highways: "schedule_a" },
  projectId: "",
  severityFilter: "ALL",
  suiteFilter: "ALL",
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
  if (v === "CONDITIONAL" || v === "CORPUS_EMPTY" || v === "PARTIAL" || v === "PRESENT_UNVERIFIED" || v === "NEEDS_REVIEW") {
    return "warn";
  }
  return "bad";
}

function valRenderReportHtml(r) {
  if (!r) {
    return `<div class="empty">Submit or upload an engineering DPR, bridge proposal, or drawing specification on the left to run domain-isolated validation against the corpus &amp; Knowledge Graph.</div>`;
  }
  const vCls = valVerdictCls(r.overall_verdict);
  const scoreVal = typeof r.compliance_score === "number" ? r.compliance_score : null;
  const sig = r.signals || {};
  const passages = r.passages || [];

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
      ${scoreVal !== null ? `<div class="row" style="margin:10px 0 6px"><progress class="val-progress" max="100" value="${scoreVal}"></progress></div>` : ""}
      <p style="margin:8px 0 10px">${esc(r.executive_summary)}</p>
      ${r.corpus_status === "empty" ? `
        <div class="banner abst">
          <b>${esc(r.domain_name)} DataBank is empty (0 indexed documents in <code>${esc(r.collection_prefix)}*</code>).</b>
          Upload NHAI / IRC / MoRTH documents into the DataBank to enable codal clause verification.
          <div style="margin-top:8px"><button type="button" class="btn accent sm" id="valGoIngestBtn">+ Add to ${esc(r.domain_name)} DataBank</button></div>
        </div>` : ""}
      ${sig.cross_domain_notice ? `<div class="banner mark">${esc(sig.cross_domain_notice)}</div>` : ""}
      ${(r.critical_gaps || []).length ? `<div class="banner block"><b>Critical gaps (${r.critical_gaps.length} highlighted):</b><ul class="val-crit-list">${r.critical_gaps.map((g) => {
        if (typeof g === "string") return `<li>${esc(g)}</li>`;
        const fmtSrc = (lbl, s) => {
          if (!s || (!s.doc_name && !s.raw_value)) return "";
          return `<span class="val-crit-src"><b>${esc(lbl)}:</b> ${esc(s.doc_name)}${s.location ? ` <code>${esc(s.location)}</code>` : ""}${s.raw_value ? ` — “${esc(s.raw_value)}”` : ""}</span>`;
        };
        const sA = fmtSrc("A", g.source_a);
        const sB = fmtSrc("B", g.source_b);
        return `<li>
          <div class="val-crit-head">
            <b>${esc(g.title || "")}</b>
            ${g.delta ? `<span class="val-delta-pill" style="margin-top:0">Delta: ${esc(g.delta)}</span>` : ""}
            ${g.obs_id ? `<button type="button" class="val-crit-jump" data-jump-obs="${esc(g.obs_id)}" title="Scroll to ${esc(g.obs_id)} in audit table">${esc(g.obs_id)} ↓</button>` : ""}
          </div>
          ${(sA || sB) ? `<div class="val-crit-srcs">${sA}${sB}</div>` : ""}
        </li>`;
      }).join("")}</ul></div>` : ""}
      ${(r.missing_sections || []).length ? `<div class="banner abst"><b>Missing / incomplete sections:</b> ${esc(r.missing_sections.join(" · "))}</div>` : ""}
      <div class="row" style="margin-top:8px">
        <span class="mono muted">${esc(r.model || "")} · ${r.timings_ms?.total ?? "—"} ms · ${r.corpus_books_count ?? 0} domain book(s)</span>
        <span class="spacer"></span>
        <a class="btn ghost sm" id="valDlXlsxBtn" href="/api/validation/export.xlsx?project=${encodeURIComponent(r.project_id || VAL.projectId || "")}" download>Download Excel (.xlsx)</a>
        <button type="button" class="btn ghost sm" id="valCopyMdBtn">Copy Markdown</button>
        <button type="button" class="btn ghost sm" id="valDlJsonBtn">Download JSON</button>
      </div>
    </div>

    ${(sig.codes_referenced?.length || sig.parameters?.length) ? `
    <div class="card">
      <h2>Extracted Engineering Signals</h2>
      ${sig.codes_referenced?.length ? `<div class="chips" style="margin-bottom:8px">${sig.codes_referenced.map((c) => `<span class="chip v">${esc(c)}</span>`).join("")}</div>` : ""}
      ${sig.parameters?.length ? `<dl class="kv">${sig.parameters.map((p) => `<dt>${esc(p.name)}</dt><dd class="mono">${esc(p.values)}</dd>`).join("")}</dl>` : ""}
    </div>` : ""}

    ${r.dpr_audit ? (() => {
      const da = r.dpr_audit || {};
      const comp = da.completeness_matrix || [];
      const rec = da.reconciliation || {};
      const recRows = (rec.rows || []).filter((x) => x.schedule !== undefined || x.vol1 !== null || x.vol2 !== null || x.excel !== null || x.ppt !== null);
      const rfList = da.rule_findings || [];
      const xa = da.excel_audit || null;
      const fmtVal = (v, u) => (v === null || v === undefined ? '<span class="muted">—</span>' : `<span class="mono">${esc(v)} ${u === "%" ? "%" : ""}</span>`);
      const compPresent = comp.filter((c) => c.status === "PRESENT").length;
      const compPartial = comp.filter((c) => c.status === "PARTIAL").length;
      const compMissing = comp.filter((c) => c.status === "MISSING").length;
      return `
        ${comp.length ? `
        <details class="card" open>
          <summary class="row" style="cursor:pointer;list-style:none;margin-bottom:8px">
            <h2 style="margin:0">DPR Submission Completeness Matrix (${comp.length} deliverables)</h2>
            <span class="spacer"></span>
            <span class="mono muted" style="font-size:11.5px">Present: ${compPresent} · Partial: ${compPartial} · Missing: ${compMissing} · Click to toggle</span>
          </summary>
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
        </details>` : ""}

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
        </div>` : ""}

        ${rfList.length ? `
        <div class="card">
          <div class="row" style="margin-bottom:8px">
            <h2 style="margin:0">Circular Rule Engine &amp; Workbook Audit (${rfList.length} checks)</h2>
            <span class="spacer"></span>
            ${xa ? pill(`Excel sheets: ${xa.sheets_count ?? "?"} · ${xa.row_count ?? xa.capex_details_count ?? 0} rows`, (xa.formula_errors?.length ? "bad" : "ok")) : ""}
          </div>
          <div class="val-criteria-list">
            ${rfList.map((rf) => `
              <div class="val-crit-row">
                <div><b>${esc(rf.criterion)}</b><div class="mono muted" style="font-size:11px">${esc(rf.standard_ref || "")}</div><div style="font-size:12px;margin-top:2px">${esc(rf.detail || "")}</div></div>
                ${pill(rf.status, valVerdictCls(rf.status))}
              </div>`).join("")}
          </div>
          ${(da.circular_sources || []).length ? `<div class="chips" style="margin-top:8px">${da.circular_sources.map((cs) => `<span class="chip" title="${esc(cs.title)}">${esc(cs.ref)}</span>`).join("")}</div>` : ""}
        </div>` : ""}
      `;
    })() : ""}

    ${(() => {
      const allFindings = r.findings || [];
      const sevCounts = { Critical: 0, Major: 0, Minor: 0, Advisory: 0 };
      const suiteMap = {};
      let confirmedCnt = 0, dismissedCnt = 0, pendingCnt = 0;
      for (const f of allFindings) {
        const sv = f.severity || "Major";
        if (sevCounts[sv] !== undefined) sevCounts[sv] += 1;
        const su = f.suite || f.standard_ref || "General";
        suiteMap[su] = (suiteMap[su] || 0) + 1;
        if (f.review_status === "CONFIRMED_BY_OFFICER") confirmedCnt += 1;
        else if (f.review_status === "DISMISSED_BY_OFFICER") dismissedCnt += 1;
        else pendingCnt += 1;
      }
      const filtered = allFindings.filter((f) => {
        const okSev = VAL.severityFilter === "ALL" || (f.severity || "Major") === VAL.severityFilter;
        const okSuite = VAL.suiteFilter === "ALL" || (f.suite || f.standard_ref || "General") === VAL.suiteFilter;
        return okSev && okSuite;
      });
      const renderEvBox = (label, ev) => {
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
      };
      const revBadgeInfo = (st) => {
        if (st === "CONFIRMED_BY_OFFICER") return ["confirmed", "Confirmed by Officer"];
        if (st === "DISMISSED_BY_OFFICER") return ["dismissed", "Dismissed by Officer"];
        return ["pending", "Machine-Generated · Pending Officer Review"];
      };
      return `
    <div class="card">
      <div class="row" style="margin-bottom:6px">
        <h2 style="margin:0">Criterion-by-Criterion Audit (${filtered.length}${filtered.length !== allFindings.length ? ` of ${allFindings.length}` : ""})</h2>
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
        <label for="valSuiteFilter" style="font-size:12px;font-weight:600">Check Suite:</label>
        <select id="valSuiteFilter">
          <option value="ALL" ${VAL.suiteFilter === "ALL" ? "selected" : ""}>All Suites (${allFindings.length})</option>
          ${Object.entries(suiteMap).map(([su, cnt]) => `<option value="${esc(su)}" ${VAL.suiteFilter === su ? "selected" : ""}>${esc(su)} (${cnt})</option>`).join("")}
        </select>
        <span class="spacer"></span>
        ${(VAL.severityFilter !== "ALL" || VAL.suiteFilter !== "ALL") ? `<button type="button" class="btn ghost sm" id="valClearFiltersBtn">Reset Filters</button>` : ""}
      </div>

      <div tabindex="0" role="region" aria-label="Validation checklist findings" class="tablewrap">
        <table class="t val-table">
          <thead><tr>
            <th scope="col">Criterion &amp; Suite</th>
            <th scope="col">Severity</th>
            <th scope="col">Cross-Document Evidence, Delta &amp; Officer Review</th>
          </tr></thead>
          <tbody>
            ${filtered.length ? filtered.map((f) => {
              const [revCls, revTxt] = revBadgeInfo(f.review_status);
              const evA = renderEvBox("Evidence A", f.evidence_a);
              const evB = renderEvBox("Evidence B", f.evidence_b);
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
            }).join("") : `<tr><td colspan="3" class="muted">No findings match the current Severity / Suite filter.</td></tr>`}
          </tbody>
        </table>
      </div>
    </div>`;
    })()}

    ${r.agent_trace ? `
      <div class="card">
        <div class="row"><h2 style="margin:0">Agentic Validation Queries (${esc(r.agent_trace.hops_executed ?? 1)} hop · ${(r.agent_trace.sub_queries || []).length} sub-queries)</h2><span class="spacer"></span>${pill(esc(r.retrieval_mode || "qdrant"), "ok")}</div>
        <div class="steps" style="margin-top:8px">
          ${(r.agent_trace.sub_queries || []).map((sq) => `<div class="s"><span class="dot"></span><div><span class="mono">H${esc(sq.hop)} · ${esc(sq.target)}${sq.project_names?.length ? ` [${esc(sq.project_names.join(", "))}]` : ""}</span> — ${esc(sq.query)}</div></div>`).join("")}
          ${(r.agent_trace.followup_rationale || []).length ? `<div class="s"><span class="dot w"></span><div><b>Follow-up focus:</b> ${esc(r.agent_trace.followup_rationale.join(" · "))}</div></div>` : ""}
        </div>
      </div>` : ""}
    ${passages.length ? `
      <div><div class="row"><h2 style="margin:0">Grounded Reference Evidence (${passages.length})</h2><span class="spacer"></span><span class="mono muted">${esc(r.collection_prefix)}* · ${esc(r.retrieval_mode === "offline_sqlite_kg" ? "Local SQLite + KG fallback" : "Qdrant + KG")}</span></div></div>
      ${passages.map((p) => `
        <div class="passage" id="vp-${p.n}">
          <div class="ph"><span class="n">[${p.n}]</span><span class="t" data-br-book="${esc(p.book_slug)}">${esc(p.book_title)}</span>
            ${pill(`p. ${p.page_number}`, "neutral")}
            ${pill(p.item_type === "drawing_multimodal" ? "drawing" : "page", "violet")}
          </div>
          <div class="meta">dense=${esc(p.dense_score)} · ${esc(p.collection_name)} · point=${esc(p.point_id)}</div>
          ${p.kg_reason ? `<div class="meta" style="color:var(--blue)">KG: ${esc(p.kg_reason)}</div>` : ""}
          <div class="body">${esc(p.text || "")}</div>
          ${p.image_url ? `<div style="margin-top:8px"><button type="button" class="btn ghost sm val-thumb-btn" data-src="${esc(p.image_url)}" data-title="${esc(`${p.book_title} · p. ${p.page_number}`)}" data-cap="${esc(`Collection: ${p.collection_name} · Point: ${p.point_id}`)}"><img class="br-thumb" src="${esc(p.image_url)}" alt="${esc(`Preview of ${p.book_title} page ${p.page_number}`)}" loading="lazy"></button></div>` : ""}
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
    col.innerHTML = valRenderReportHtml(report);
    valBindReportActions(col, report);
  };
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
      if (VAL.severityFilter !== "ALL" || VAL.suiteFilter !== "ALL") {
        VAL.severityFilter = "ALL";
        VAL.suiteFilter = "ALL";
        rerender();
      }
      const row = col.querySelector(`#obs-${CSS.escape(targetId)}`);
      if (row) {
        row.scrollIntoView({ behavior: "smooth", block: "center" });
        row.classList.remove("val-row-flash");
        void row.offsetWidth;
        row.classList.add("val-row-flash");
      }
    };
  });
  const suiteSel = $("#valSuiteFilter", col);
  if (suiteSel) {
    suiteSel.onchange = () => {
      VAL.suiteFilter = suiteSel.value || "ALL";
      rerender();
    };
  }
  const clrBtn = $("#valClearFiltersBtn", col);
  if (clrBtn) {
    clrBtn.onclick = () => {
      VAL.severityFilter = "ALL";
      VAL.suiteFilter = "ALL";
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
  if (goIng) goIng.onclick = () => { if (typeof ING !== "undefined") ING.tab = "bridge"; go("ingest"); };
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

async function viewValidation() {
  const gen = S._renderGen;
  const dom = "highways";
  if (!VAL.projectId && typeof brActiveProject === "function") VAL.projectId = brActiveProject();
  const projQ = VAL.projectId ? `?project=${encodeURIComponent(VAL.projectId)}` : "";
  const chkData = await api(`/api/validation/checklists${projQ}`);
  if (gen !== S._renderGen) return;
  VAL.checklists = chkData;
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
  const booksCount = sec.stats?.books_indexed ?? 0;

  const renderSubsectionHtml = (profile, currentSub) => {
    const subs = profile?.subsections || [];
    if (!subs.length) return "";
    return `
      <fieldset class="fg val-sub-fg" style="margin:0">
        <legend>Subsection — ${esc(profile.label)}</legend>
        <div class="val-sub-grid">
          ${subs.map((s) => `
            <label class="val-sub-card" for="valSub_${esc(s.id)}">
              <input type="radio" id="valSub_${esc(s.id)}" name="doc_subsection" value="${esc(s.id)}" ${s.id === currentSub ? "checked" : ""}>
              <span><b>${esc(s.label)}</b><span class="fhelp">${esc(s.description || "")}</span></span>
            </label>`).join("")}
        </div>
      </fieldset>`;
  };

  $("#view").innerHTML = `
    <div class="eyebrow">NHAI DPR Appraisal · IRC / MoRTH / Circular Verification</div>
    <h1>Highway &amp; Bridge Document Validation (NHAI)</h1>
    <p class="lede">Validate NHAI Technical Schedules (A–D), Plan &amp; Profile, Curve Reports, Typical Cross Sections, Cost Estimates, and DPR Reports — cross-checked across documents and grounded in IRC / MoRTH / NHAI standards.</p>

    <div role="tabpanel" aria-label="Highway & Bridge Document Validation">
      <div class="val-banner">
        <div>
          <h2 style="margin:0">${esc(sec.validation_title)}</h2>
          <div class="muted" style="font-size:13px">${esc(sec.validation_subtitle)}</div>
          <div class="chips" style="margin-top:8px">${sec.standards.map((st) => `<span class="chip">${esc(st)}</span>`).join("")}</div>
        </div>
        <div class="row">
          ${booksCount > 0 ? pill(`${booksCount} DataBank docs (hwy_*)`, "ok") : pill("0 docs · empty DataBank (hwy_*)", "warn")}
          ${booksCount === 0 ? `<button type="button" class="btn ghost sm" id="valUploadCorpusBtn">+ Add to ${esc(sec.name)} DataBank</button>` : ""}
        </div>
      </div>

      <div class="grid2">
        <div class="stack">
          <form id="valForm" class="card stack" aria-labelledby="valFormHeading" novalidate>
            <div class="row">
              <h2 id="valFormHeading" style="margin:0">Submit Document for Validation</h2>
              <span class="spacer"></span>
              <button type="button" class="btn ghost sm" id="valLoadSampleBtn">Load sample doc</button>
            </div>

            <div class="row" style="gap:8px;align-items:end">
              <label class="field" for="valProjectSel" style="flex:1;margin:0">
                Active NHAI DPR Project
                <select id="valProjectSel">
                  ${(chkData.projects || [VAL.projectId]).map((p) => `<option value="${esc(p)}" ${p === VAL.projectId ? "selected" : ""}>${esc(p)}</option>`).join("")}
                </select>
              </label>
              <label class="field" for="valNewProjectId" style="flex:1;margin:0">
                Or Create New Project ID
                <input type="text" id="valNewProjectId" placeholder="e.g. NH-48-PKG2 (optional)">
              </label>
            </div>

            <fieldset class="fg" style="margin:0">
              <legend>Validation Profile</legend>
              <div class="radio-group">
                ${sec.doc_types.map((dt) => `
                  <label class="radio-card" for="valType_${esc(dt.id)}">
                    <input type="radio" id="valType_${esc(dt.id)}" name="doc_type" value="${esc(dt.id)}" ${dt.id === activeType ? "checked" : ""}>
                    <span>
                      <b>${esc(dt.label)}</b>
                      <span class="fhelp">${esc(dt.description)} (${dt.criteria.length} checks)</span>
                      ${(dt.subsections || []).length ? `<div class="val-sub-preview">${dt.subsections.map((s) => `<span class="val-sub-tag">${esc(s.label)}</span>`).join("")}</div>` : ""}
                    </span>
                  </label>`).join("")}
              </div>
            </fieldset>

            <div id="valSubsectionWrap">${renderSubsectionHtml(activeProfile, activeSub)}</div>

            <label class="field" for="valDocTitle">
              Document Title (optional — auto-detected from file)
              <input type="text" id="valDocTitle" name="document_title" placeholder="e.g. ${esc(sec.sample_title)}">
            </label>

            <div>
              <div class="field" style="margin-bottom:4px"><span>Upload DPR File(s) — Schedules A–D, Cost Estimate (.xlsx), Curve Reports, PATSC PPT, TCS / GAD Drawings, or Reports</span></div>
              <div class="drop val-drop" id="valDrop">
                <input type="file" id="valFile" class="visually-hidden" multiple accept=".pdf,.docx,.xlsx,.xlsm,.xls,.pptx,.ppt,.kmz,.kml,.txt,.md,.markdown,.csv,.json,.log,.png,.jpg,.jpeg,.webp">
                <b>Drop DPR file(s) here</b> or <label for="valFile" class="btn ghost sm" style="cursor:pointer;margin-left:4px">Choose File(s)</label>
              </div>
              <div id="valFileInfo" aria-live="polite"></div>
            </div>

            <label class="field" for="valDocText">
              Document Content / Design Note Excerpt (optional if file attached)
              <textarea id="valDocText" name="document_text" rows="6" placeholder="Paste DPR clauses, geometric design parameters, pavement CBR/MSA, bridge spans, or Schedule D circular references…"></textarea>
            </label>

            <label class="field" for="valFocusNotes">
              Review Focus Notes (optional)
              <input type="text" id="valFocusNotes" name="focus_notes" placeholder="e.g. Verify Schedule B vs PATSC PPT bridge spans and Schedule D Annexure-II speed deviations">
            </label>

            <div class="row">
              <span id="valStatusMsg" class="muted" role="status" aria-live="polite"></span>
              <span class="spacer"></span>
              <button type="submit" class="btn accent" id="valRunBtn" ${VAL.inFlight ? "disabled" : ""}>Validate NHAI Highway Document</button>
            </div>
          </form>

          <details class="card">
            <summary style="cursor:pointer;font-weight:600">Checklist Criteria (${activeProfile.criteria.length}) — ${esc(activeProfile.label)}</summary>
            <div class="val-criteria-list" id="valCriteriaPreview">
              ${activeProfile.criteria.map((c) => `
                <div class="val-crit-row">
                  <div><b>${esc(c.criterion)}</b><div class="mono muted" style="font-size:11px">${esc(c.standard_ref)}</div></div>
                  ${pill(c.severity_on_fail || "major", valVerdictCls(c.severity_on_fail === "critical" ? "FAIL" : "PARTIAL"))}
                </div>`).join("")}
            </div>
          </details>
        </div>

        <div class="stack">
          <div id="valReportCol" class="stack">${valRenderReportHtml(VAL.reports[dom])}</div>
          <div class="card">
            <div class="row" style="margin-bottom:8px">
              <h2 style="margin:0">Recent ${esc(sec.name)} Validations</h2>
              <span class="spacer"></span>
              <span class="mono muted">${VAL.history[dom].length}</span>
            </div>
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
        </div>
      </div>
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

  const upCorp = $("#valUploadCorpusBtn");
  if (upCorp) upCorp.onclick = () => { if (typeof ING !== "undefined") ING.tab = "bridge"; go("ingest"); };

  const drawFiles = () => {
    const fi = $("#valFileInfo");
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
        const rmIdx = Number(btn.dataset.valRm);
        VAL.files.splice(rmIdx, 1);
        if (!VAL.files.length && $("#valFile")) $("#valFile").value = "";
        drawFiles();
      };
    });
  };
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
  drawFiles();

  $("#valFile").onchange = (e) => {
    addFiles(e.target.files);
    e.target.value = "";
  };
  const drop = $("#valDrop");
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    addFiles(e.dataTransfer?.files);
  });

  const bindSubsectionRadios = () => {
    $$('input[name="doc_subsection"]', $("#valForm")).forEach((sr) => {
      sr.onchange = () => {
        VAL.docSubsection[dom] = sr.value;
      };
    });
  };
  bindSubsectionRadios();

  $$('input[name="doc_type"]', $("#valForm")).forEach((r) => {
    r.onchange = () => {
      VAL.docType[dom] = r.value;
      const prof = sec.doc_types.find((d) => d.id === r.value);
      const nextSubs = prof?.subsections || [];
      VAL.docSubsection[dom] = nextSubs.length ? nextSubs[0].id : "";
      const subWrap = $("#valSubsectionWrap");
      if (subWrap) {
        subWrap.innerHTML = renderSubsectionHtml(prof, VAL.docSubsection[dom]);
        bindSubsectionRadios();
      }
      const cp = $("#valCriteriaPreview");
      if (prof && cp) {
        cp.closest("details").querySelector("summary").textContent = `Checklist Criteria (${prof.criteria.length}) — ${prof.label}`;
        cp.innerHTML = prof.criteria.map((c) => `
          <div class="val-crit-row">
            <div><b>${esc(c.criterion)}</b><div class="mono muted" style="font-size:11px">${esc(c.standard_ref)}</div></div>
            ${pill(c.severity_on_fail || "major", valVerdictCls(c.severity_on_fail === "critical" ? "FAIL" : "PARTIAL"))}
          </div>`).join("");
      }
    };
  });

  $("#valLoadSampleBtn").onclick = () => {
    $("#valDocTitle").value = sec.sample_title;
    $("#valDocText").value = sec.sample_text;
    toast(`Loaded sample ${sec.name} DPR text.`);
  };

  const projSel = $("#valProjectSel");
  if (projSel) {
    projSel.onchange = async () => {
      VAL.projectId = projSel.value;
      if (typeof brSetActiveProject === "function") brSetActiveProject(VAL.projectId);
      VAL.reports[dom] = null;
      VAL.severityFilter = "ALL";
      VAL.suiteFilter = "ALL";
      refreshSideFoot();
      await viewValidation();
    };
  }

  valBindReportActions($("#valReportCol"), VAL.reports[dom]);

  $$("[data-vhid]", $("#valHistList")).forEach((btn) => {
    btn.onclick = async () => {
      try {
        const full = await api(`/api/validation/reports/${encodeURIComponent(btn.dataset.vhid)}?project=${encodeURIComponent(VAL.projectId)}`);
        VAL.reports[dom] = full;
        VAL.severityFilter = "ALL";
        VAL.suiteFilter = "ALL";
        const col = $("#valReportCol");
        col.innerHTML = valRenderReportHtml(full);
        valBindReportActions(col, full);
      } catch (err) { toast(err.message); }
    };
  });

  $("#valForm").onsubmit = async (e) => {
    e.preventDefault();
    if (VAL.inFlight) return;
    const title = ($("#valDocTitle").value || "").trim();
    const txt = ($("#valDocText").value || "").trim();
    const newProj = ($("#valNewProjectId")?.value || "").trim();
    const targetProj = newProj || ($("#valProjectSel")?.value || VAL.projectId || "");
    if (!targetProj && !txt && !VAL.files.length) {
      toast("Select a project or upload DPR file(s) first.");
      return;
    }
    const fd = new FormData();
    fd.append("domain", dom);
    fd.append("project_id", targetProj);
    fd.append("doc_type", VAL.docType[dom]);
    fd.append("doc_subsection", VAL.docSubsection[dom] || "");
    fd.append("document_title", title);
    fd.append("document_text", txt);
    fd.append("focus_notes", ($("#valFocusNotes").value || "").trim());
    for (const f of VAL.files) {
      fd.append("files", f, f.name);
    }

    VAL.inFlight = true;
    $("#valRunBtn").disabled = true;
    const startedAt = Date.now();
    $("#valStatusMsg").innerHTML = `<span class="spin"></span> Validating against ${esc(sec.name)} corpus… <span class="mono" id="valElapsed">0.0s</span>`;
    const timer = setInterval(() => {
      const el = $("#valElapsed");
      if (el) el.textContent = `${((Date.now() - startedAt) / 1000).toFixed(1)}s`;
    }, 200);

    try {
      const headers = S.user ? { "X-Smriti-User": S.user } : {};
      const resp = await fetch("/api/validation/run", { method: "POST", headers, body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      if (data.project_id) {
        VAL.projectId = data.project_id;
        if (typeof brSetActiveProject === "function") brSetActiveProject(data.project_id);
      }
      VAL.files = [];
      VAL.reports[dom] = data;
      VAL.severityFilter = "ALL";
      VAL.suiteFilter = "ALL";
      refreshSideFoot();
      await viewValidation();
      toast(`Validation complete: ${data.overall_verdict}${data.compliance_score !== null ? ` (${data.compliance_score}%)` : ""}`);
    } catch (err) {
      $("#valStatusMsg").textContent = err?.message || "Validation failed.";
      toast(err?.message || "Validation failed.");
    } finally {
      clearInterval(timer);
      VAL.inFlight = false;
      const b = $("#valRunBtn");
      if (b) b.disabled = false;
    }
  };
}
