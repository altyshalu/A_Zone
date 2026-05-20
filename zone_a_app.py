"""FastAPI app for Zone A dashboard and API."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from zone_a import SQLiteZoneAStore, StartupCandidate, ZoneAWorkflowEngine
from zone_a.settings import DEFAULT_AGENT_MODE, ZONE_A_SQLITE_PATH, hermes_is_configured, normalize_agent_mode


STORE = SQLiteZoneAStore(ZONE_A_SQLITE_PATH)
app = FastAPI(title="Zone A Dashboard", version="0.3.0")


class RunPayload(BaseModel):
    agent_mode: str = DEFAULT_AGENT_MODE
    startup_name: str
    source: str = "manual_dashboard"
    website: str
    founder_email: str | None = None
    sector: str | None = None
    business_model: str | None = None
    stage: str | None = None
    funding_stage: str | None = None
    geography: str | None = None
    team_size: int | None = None
    monthly_revenue_usd: int | None = None
    monthly_growth_pct: int | None = None
    deck_text: str | None = None
    notes: str | None = None
    external_sharing_requested: bool = False


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/runs")
def list_runs(limit: int = 20) -> dict[str, Any]:
    return {"runs": [record.to_dict() for record in STORE.list_startups(limit=limit)]}


@app.get("/api/runs/{startup_id}")
def get_run(startup_id: str) -> dict[str, Any]:
    runs = STORE.list_startups(limit=500)
    match = next((record for record in runs if record.startup_id == startup_id), None)
    if match is None:
        return JSONResponse({"error": "not_found"}, status_code=404)
    return {
        "record": match.to_dict(),
        "events": [asdict(event) for event in STORE.list_events(startup_id=startup_id, limit=200)],
    }


@app.post("/api/run")
def run_pipeline(payload: RunPayload) -> dict[str, Any]:
    metadata = {
        "sector": payload.sector,
        "business_model": payload.business_model,
        "stage": payload.stage,
        "funding_stage": payload.funding_stage,
        "geography": payload.geography,
        "team_size": payload.team_size,
        "monthly_revenue_usd": payload.monthly_revenue_usd,
        "monthly_growth_pct": payload.monthly_growth_pct,
    }
    metadata = {key: value for key, value in metadata.items() if value is not None}
    agent_mode = normalize_agent_mode(payload.agent_mode)
    candidate = StartupCandidate(
        source=payload.source,
        startup_name=payload.startup_name,
        website=payload.website,
        founder_email=payload.founder_email,
        deck_text=payload.deck_text,
        notes=payload.notes,
        metadata=metadata,
    )
    engine = ZoneAWorkflowEngine(store=STORE, agent_mode=agent_mode)
    record = engine.ingest(candidate, external_sharing_requested=payload.external_sharing_requested)
    return {
        "record": record.to_dict(),
        "events": [asdict(event) for event in STORE.list_events(startup_id=record.startup_id, limit=200)],
    }


@app.get("/", response_class=HTMLResponse)
def dashboard() -> str:
    samples = json.dumps(SAMPLES)
    default_agent_mode = DEFAULT_AGENT_MODE
    hermes_enabled = "true" if hermes_is_configured() else "false"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Zone A Dashboard</title>
  <style>
    :root {{
      --panel: rgba(255,255,255,0.86);
      --line: #ddd4c7;
      --ink: #1f1e1a;
      --muted: #726d62;
      --success: #14532d;
      --success-bg: #dcfce7;
      --warn: #92400e;
      --warn-bg: #fef3c7;
      --danger: #991b1b;
      --danger-bg: #fee2e2;
    }}
    * {{ box-sizing:border-box; }}
    body {{
      margin:0;
      font-family: ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      color:var(--ink);
      background:
        radial-gradient(circle at top left, #f7d8dc 0, transparent 28%),
        radial-gradient(circle at top right, #d8f5e4 0, transparent 30%),
        linear-gradient(135deg, #efe9df 0%, #f8f4ee 45%, #ecebf9 100%);
    }}
    .page {{ max-width:1440px; margin:0 auto; padding:28px 18px 42px; }}
    .hero,.card {{ background:var(--panel); border:1px solid rgba(255,255,255,.8); border-radius:24px; box-shadow:0 18px 50px rgba(45,39,31,.08); backdrop-filter:blur(14px); }}
    .hero {{ padding:28px; margin-bottom:22px; }}
    .hero h1 {{ margin:0 0 10px; font-size:clamp(2.3rem,4vw,4rem); letter-spacing:-.05em; line-height:.95; }}
    .hero p {{ margin:0; color:var(--muted); max-width:920px; font-size:1.04rem; }}
    .grid {{ display:grid; grid-template-columns:minmax(340px,520px) minmax(0,1fr); gap:22px; }}
    .card {{ padding:22px; }}
    .sticky {{ position:sticky; top:14px; }}
    .field-grid {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; }}
    .field {{ display:flex; flex-direction:column; gap:6px; margin-bottom:12px; }}
    .full {{ grid-column:1 / -1; }}
    label {{ font-size:.86rem; color:var(--muted); font-weight:700; }}
    input,textarea {{ width:100%; padding:12px 14px; border-radius:14px; border:1px solid var(--line); background:#fffdf9; color:var(--ink); font:inherit; }}
    textarea {{ min-height:118px; resize:vertical; }}
    .checkbox {{ display:flex; gap:10px; align-items:center; padding:12px 14px; border:1px solid var(--line); border-radius:14px; background:#fffdf9; margin-top:4px; }}
    .checkbox input {{ width:auto; margin:0; }}
    .buttons {{ display:flex; gap:10px; flex-wrap:wrap; margin-top:16px; }}
    button {{ border:none; cursor:pointer; border-radius:999px; padding:12px 18px; font:inherit; font-weight:700; }}
    .primary {{ background:#18181b; color:#fff; }}
    .secondary {{ background:#ece6d8; color:#2f2b24; }}
    .samples {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; margin-top:12px; }}
    .sample {{ padding:12px; border-radius:16px; text-align:left; border:1px solid var(--line); background:#fbf7ef; }}
    .kpis {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin-bottom:18px; }}
    .kpi {{ border:1px solid var(--line); border-radius:18px; background:#fbf7ef; padding:16px; }}
    .kpi .label {{ color:var(--muted); font-size:.76rem; text-transform:uppercase; letter-spacing:.07em; }}
    .kpi .value {{ margin-top:8px; font-size:1.3rem; font-weight:800; letter-spacing:-.03em; }}
    .section {{ margin-top:18px; padding-top:18px; border-top:1px solid var(--line); }}
    .pill {{ display:inline-flex; align-items:center; gap:8px; padding:8px 12px; border-radius:999px; font-size:.83rem; font-weight:700; margin:0 8px 8px 0; }}
    .success {{ background:var(--success-bg); color:var(--success); }}
    .warn {{ background:var(--warn-bg); color:var(--warn); }}
    .danger {{ background:var(--danger-bg); color:var(--danger); }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:.84rem; white-space:pre-wrap; word-break:break-word; color:#413b31; }}
    .list {{ margin:0; padding-left:18px; color:var(--muted); }}
    .log {{ border:1px solid var(--line); border-radius:18px; overflow:hidden; background:#faf5ed; }}
    .row {{ padding:14px 16px; border-top:1px solid var(--line); }}
    .row:first-child {{ border-top:0; }}
    .rowhead {{ display:flex; justify-content:space-between; gap:10px; margin-bottom:6px; font-size:.88rem; }}
    .empty {{ border:1px dashed var(--line); border-radius:18px; padding:28px; color:var(--muted); background:rgba(255,255,255,.55); }}
    @media (max-width:980px) {{
      .grid {{ grid-template-columns:1fr; }}
      .sticky {{ position:static; }}
      .field-grid,.samples,.kpis {{ grid-template-columns:1fr; }}
    }}
  </style>
</head>
<body>
  <div class="page">
    <section class="hero">
      <h1>Zone A Dashboard</h1>
      <p>Zone A now prepares startup assets for your existing scoring site. This dashboard runs sourcing, intake, enrichment, validation, QA, founder feedback, and external-scoring handoff preparation. It does not evaluate startups itself. You can run it in heuristic mode or hand the work to Hermes-backed agents.</p>
    </section>
    <div class="grid">
      <section class="card sticky">
        <h2>Run Pipeline</h2>
        <form id="run-form">
          <div class="field-grid">
            <div class="field"><label>Startup name</label><input name="startup_name" required></div>
            <div class="field"><label>Source</label><input name="source" value="manual_dashboard"></div>
            <div class="field"><label>Agent mode</label><input name="agent_mode" value="{default_agent_mode}"></div>
            <div class="field full"><label>Website</label><input name="website" required></div>
            <div class="field full"><label>Founder email</label><input name="founder_email"></div>
            <div class="field"><label>Sector</label><input name="sector"></div>
            <div class="field"><label>Business model</label><input name="business_model"></div>
            <div class="field"><label>Stage</label><input name="stage"></div>
            <div class="field"><label>Funding stage</label><input name="funding_stage"></div>
            <div class="field"><label>Geography</label><input name="geography"></div>
            <div class="field"><label>Team size</label><input name="team_size" type="number"></div>
            <div class="field"><label>Monthly revenue USD</label><input name="monthly_revenue_usd" type="number"></div>
            <div class="field"><label>Monthly growth %</label><input name="monthly_growth_pct" type="number"></div>
            <div class="field full"><label>Deck text</label><textarea name="deck_text"></textarea></div>
            <div class="field full"><label>Notes</label><textarea name="notes"></textarea></div>
          </div>
          <div class="checkbox">
            <input id="external_sharing_requested" name="external_sharing_requested" type="checkbox">
            <label for="external_sharing_requested">Require human review before exporting to the scoring site</label>
          </div>
          <div class="buttons">
            <button class="primary" type="submit">Run Zone A</button>
            <button class="secondary" type="button" onclick="document.getElementById('run-form').reset()">Reset</button>
          </div>
        </form>
        <div class="section">
          <h2>Samples</h2>
          <div class="samples" id="samples"></div>
        </div>
      </section>
      <section class="card">
        <div id="result-root" class="empty">Run a startup to inspect validation, handoff readiness, founder feedback, stored documents, the selected agent runtime, and the event log.</div>
        <div class="section">
          <h2>Saved Runs</h2>
          <div id="saved-runs" class="empty">Loading...</div>
        </div>
      </section>
    </div>
  </div>
  <script>
    const samples = {samples};
    const hermesConfigured = {hermes_enabled};
    function esc(value) {{
      return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
    }}
    function clsForStatus(status) {{
      if (status === "ready_for_external_scoring") return "success";
      if (status === "parked") return "danger";
      return "warn";
    }}
    function renderList(values, emptyLabel) {{
      if (!values || values.length === 0) return `<div class="mono">${{esc(emptyLabel)}}</div>`;
      return `<ul class="list">${{values.map((value) => `<li>${{esc(value)}}</li>`).join("")}}</ul>`;
    }}
    function renderReviewTasks(tasks) {{
      if (!tasks || tasks.length === 0) return '<div class="mono">No review tasks.</div>';
      return tasks.map((task) => `<div class="pill ${{task.level === "escalate" ? "danger" : "warn"}}">${{esc(task.level)}} · ${{esc(task.step)}} · ${{esc(task.reason)}}</div>`).join("");
    }}
    function renderEvents(events) {{
      if (!events || events.length === 0) return '<div class="mono">No events.</div>';
      return `<div class="log">${{events.map((event) => `
        <div class="row">
          <div class="rowhead"><strong>${{esc(event.event_type)}}</strong><span>${{esc(event.startup_id)}}</span></div>
          <div class="mono">${{esc(JSON.stringify(event.detail, null, 2))}}</div>
        </div>
      `).join("")}}</div>`;
    }}
    function renderSavedRuns(runs) {{
      const root = document.getElementById("saved-runs");
      if (!runs.length) {{
        root.className = "empty";
        root.innerHTML = "No saved runs yet.";
        return;
      }}
      root.className = "log";
      root.innerHTML = runs.map((run) => `
        <div class="row">
          <div class="rowhead"><strong>${{esc(run.name)}}</strong><span>${{esc(run.output_status || "unknown")}}</span></div>
          <div class="mono">website=${{esc(run.website)}} | state=${{esc(run.state)}} | next_action=${{esc(run.next_action || "unknown")}} | agent_mode=${{esc(run.source_payload?.zone_a_runtime?.agent_mode || "unknown")}}</div>
        </div>
      `).join("");
    }}
    function renderResult(record, events) {{
      const css = clsForStatus(record.output_status);
      const runtimeMode = record.source_payload?.zone_a_runtime?.agent_mode || "unknown";
      document.getElementById("result-root").className = "";
      document.getElementById("result-root").innerHTML = `
        <div class="kpis">
          <div class="kpi"><div class="label">Startup</div><div class="value">${{esc(record.name)}}</div></div>
          <div class="kpi"><div class="label">State</div><div class="value">${{esc(record.state)}}</div></div>
          <div class="kpi"><div class="label">Output</div><div class="value">${{esc(record.output_status || "unknown")}}</div></div>
          <div class="kpi"><div class="label">Next Action</div><div class="value">${{esc(record.next_action || "unknown")}}</div></div>
        </div>
        <div class="pill warn">Agent Mode ${{esc(runtimeMode)}}</div>
        <div class="pill ${{css}}">Confidence ${{esc(record.confidence.toFixed(2))}}</div>
        <div class="pill ${{css}}">Handoff ${{esc(record.external_scoring_handoff?.status || "unknown")}}</div>
        <div class="section"><h2>External Scoring Handoff</h2><div class="mono">${{esc(JSON.stringify(record.external_scoring_handoff || {{}}, null, 2))}}</div></div>
        <div class="section"><h2>Review Tasks</h2>${{renderReviewTasks(record.review_tasks)}}</div>
        <div class="section"><h2>Risk Flags</h2>${{renderList(record.risk_flags, "No risk flags")}}</div>
        <div class="section"><h2>Validation Issues</h2>${{renderList((record.validation_issues || []).map(issue => `${{issue.severity}} · ${{issue.code}} · ${{issue.message}}`), "No validation issues")}}</div>
        <div class="section"><h2>QA Summary</h2><div class="mono">${{esc(record.qa_summary || "")}}</div></div>
        <div class="section"><h2>Founder Feedback</h2><div class="mono">${{esc(record.founder_feedback_draft || "No founder feedback draft")}}</div></div>
        <div class="section"><h2>Documents</h2>${{renderList((record.documents || []).map(doc => `${{doc.kind}} · ${{doc.title}}`), "No documents")}}</div>
        <div class="section"><h2>Stored Snapshot</h2><div class="mono">${{esc(JSON.stringify(record, null, 2))}}</div></div>
        <div class="section"><h2>Event Log</h2>${{renderEvents(events)}}</div>
      `;
    }}
    async function refreshRuns() {{
      const response = await fetch("/api/runs");
      const data = await response.json();
      renderSavedRuns(data.runs);
    }}
    function loadSamples() {{
      const root = document.getElementById("samples");
      root.innerHTML = Object.entries(samples).map(([key, sample]) => `
        <button class="sample" type="button" data-key="${{esc(key)}}">
          <strong>${{esc(key.replaceAll("_", " "))}}</strong>
          <span style="color:#726d62;font-size:.9rem;">${{esc(sample.startup_name)}}</span>
        </button>
      `).join("");
      root.querySelectorAll(".sample").forEach((button) => {{
        button.addEventListener("click", () => {{
          const sample = samples[button.dataset.key];
          const form = document.getElementById("run-form");
          form.reset();
          Object.entries(sample).forEach(([key, value]) => {{
            const field = form.elements.namedItem(key);
            if (!field) return;
            if (field.type === "checkbox") field.checked = Boolean(value);
            else field.value = value;
          }});
        }});
      }});
    }}
    document.getElementById("run-form").addEventListener("submit", async (event) => {{
      event.preventDefault();
      const form = event.currentTarget;
      const payload = Object.fromEntries(new FormData(form).entries());
      payload.team_size = payload.team_size ? Number(payload.team_size) : null;
      payload.monthly_revenue_usd = payload.monthly_revenue_usd ? Number(payload.monthly_revenue_usd) : null;
      payload.monthly_growth_pct = payload.monthly_growth_pct ? Number(payload.monthly_growth_pct) : null;
      payload.external_sharing_requested = form.external_sharing_requested.checked;
      if (payload.agent_mode === "hermes" && !hermesConfigured) {{
        alert("Hermes mode is not configured yet. Add ZONE_A_HERMES_API_BASE, ZONE_A_HERMES_API_KEY, and ZONE_A_HERMES_MODEL, or switch back to heuristic.");
        return;
      }}
      const response = await fetch("/api/run", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(payload),
      }});
      const data = await response.json();
      renderResult(data.record, data.events);
      refreshRuns();
    }});
    loadSamples();
    refreshRuns();
  </script>
</body>
</html>"""


SAMPLES = {
    "ready_for_handoff": {
        "startup_name": "Signal Forge",
        "source": "inbound_form",
        "website": "https://signalforge.ai",
        "founder_email": "founder@signalforge.ai",
        "sector": "ai",
        "business_model": "b2b",
        "stage": "pre-seed",
        "funding_stage": "pre-seed",
        "geography": "us",
        "team_size": 6,
        "monthly_revenue_usd": 18000,
        "monthly_growth_pct": 28,
        "deck_text": "Signal Forge is a B2B AI devtools startup. Pre-seed today, targeting seed in 6 months. Team of 6. US-based.",
        "notes": "Strong operator-led team.",
        "external_sharing_requested": False,
    },
    "needs_review": {
        "startup_name": "Findrift",
        "source": "referral",
        "website": "https://findrift.com",
        "founder_email": "team@findrift.com",
        "sector": "fintech",
        "business_model": "b2b",
        "stage": "seed",
        "funding_stage": "seed",
        "geography": "uk",
        "team_size": 5,
        "monthly_revenue_usd": 12000,
        "monthly_growth_pct": 20,
        "deck_text": "B2B fintech startup. Seed stage. Team of 5. Wants external scoring but should require review.",
        "notes": "Will create a review task at handoff.",
        "external_sharing_requested": True,
    },
    "escalate": {
        "startup_name": "Stealth Loop",
        "source": "founder_form",
        "website": "https://stealthloop.ai",
        "founder_email": "ceo@stealthloop.ai",
        "sector": "ai",
        "business_model": "b2b",
        "stage": "pre-seed",
        "funding_stage": "pre-seed",
        "geography": "us",
        "team_size": 3,
        "monthly_revenue_usd": 0,
        "monthly_growth_pct": 400,
        "deck_text": "B2B AI startup under NDA with contradiction in reported pipeline.",
        "notes": "Should escalate due to contradiction and suspicious growth.",
        "external_sharing_requested": False,
    },
}
