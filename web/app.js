const $ = (selector) => document.querySelector(selector);
const state = { catalog: [], inputs: [], prompts: [], batches: [], runs: [], detail: null, progressRuns: null, promptFilter: "", loaded: false };
const pages = { overview: "Overview", inputs: "Inputs", progress: "Progress", codebases: "Codebases", batches: "Test batches", runs: "Test runs" };
const activeStatuses = new Set(["queued", "running", "evaluating"]);
const statusNames = {
  queued: "Queued",
  running: "Running",
  ready: "Ready to evaluate",
  evaluating: "Evaluating",
  complete: "Complete",
  failed: "Failed",
  env_failure: "env failure",
  correct: "Correct", incorrect: "Incorrect", partial: "Partial",
  pass: "Pass",
  fail: "Fail",
  unverified: "Unverified",
  not_applicable: "Not applicable",
};

function escape(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function score(value) {
  return Number.isFinite(value) ? `${Math.round(value)}%` : "—";
}

function pill(status) {
  return `<span class="pill ${escape(status)}">${escape(statusNames[status] || status || "Unknown")}</span>`;
}

function date(value) {
  const parsed = new Date(value);
  return value && !isNaN(parsed)
    ? new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(parsed)
    : "—";
}

function route() {
  const [page, id] = location.hash.slice(1).split("/");
  if (page === "runs" && !id) return { page: "batches" };
  return { page: Object.hasOwn(pages, page) ? page : "overview", id };
}

async function api(path, body, method = body === undefined ? "GET" : "POST") {
  const response = await fetch(path, body === undefined ? { method } : {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error(`Server returned HTTP ${response.status} without a JSON response.`);
  }
  if (!response.ok) throw new Error(data.error || `Request failed (HTTP ${response.status}).`);
  return data;
}

function notice(message = "", error = false) {
  const element = $("#notice");
  element.textContent = message;
  element.hidden = !message;
  element.classList.toggle("error", error);
}

const heading = (title, description = "", action = "") => `<div class="page-heading">
  <div><h1>${escape(title)}</h1>${description ? `<p>${escape(description)}</p>` : ""}</div>${action}
</div>`;

const empty = (title, description, action = "") => `<div class="empty">
  <p><strong>${escape(title)}</strong></p><p class="muted small">${escape(description)}</p>${action}
</div>`;

const button = (label, action, id, className = "quiet") => `<button type="button" class="${className}" data-action="${action}"
  ${id === undefined ? "" : `data-id="${escape(id)}"`}>${escape(label)}</button>`;

let confirmingRun = null;
let deletingRun = null;

function deleteButton(run) {
  if (activeStatuses.has(run.status) || run.investigation?.status === "running") return "";
  const id = String(run.id);
  if (deletingRun === id) return '<span role="status">Deleting…</span>';
  if (deletingRun !== null) return "";
  if (confirmingRun !== id) return button("Delete", "delete-run", id, "quiet error");
  return `<span class="delete-actions">
    ${button("Confirm delete", "confirm-delete", id, "quiet error")}
    ${button("Cancel delete", "cancel-delete", id)}
  </span>`;
}

async function deleteRun(id) {
  if (confirmingRun !== id || deletingRun !== null) return;
  const run = state.runs.find(run => String(run.id) === id);
  confirmingRun = null;
  deletingRun = id;
  render();
  try {
    await api(`/api/runs/${encodeURIComponent(id)}`, undefined, "DELETE");
    if (route().page === "runs" && route().id === id) location.hash = batchHref(run?.batch_id ?? legacyBatch.id);
    notice(`Test run #${id} deleted.`);
    await refresh();
  } catch (error) {
    notice(error.message, true);
  } finally {
    deletingRun = null;
    render();
  }
}

const runFolder = (run) => `.gravity/runs/${run.id}`;
const runStatus = (run) => activeStatuses.has(run.status) || !run.environment_failure ? run.status : "env_failure";
const benchmarkRuns = (runs) => runs.filter(run => !run.environment_failure);
const batchHref = (id) => `#batches/${encodeURIComponent(id)}`;
const legacyBatch = { id: "legacy", name: "Earlier test runs" };

function runTable(runs) {
  if (!runs.length) return empty("No test runs yet", "Create a test batch to start running simulations.", button("New test batch", "new-batch"));
  return `<div class="table-wrap"><table><thead><tr>
    <th scope="col">Folder</th><th scope="col">Codebase</th><th scope="col">Input</th><th scope="col">Model</th>
    <th scope="col">Status</th><th scope="col">Discovered</th><th scope="col">Installed</th><th scope="col">Installation quality</th><th scope="col">Started</th><th scope="col">Actions</th>
    </tr></thead><tbody>${runs.map((run) => `<tr>
      <td><code title="${escape(runFolder(run))}">${escape(run.id)}</code></td>
      <td><a href="#runs/${encodeURIComponent(run.id)}">${escape(run.codebase)}</a></td>
      <td>${run.input_id ? `Input #${run.input_id} · CLI ${escape(run.cli_version)} · ` : "Legacy · "}${escape(run.prompt_name)}${run.prompt_revision ? ` <span class="muted small">v${escape(run.prompt_revision)} (#${escape(run.prompt_id)})</span>` : ""}</td>
      <td>${escape(run.model)}</td>
      <td>${pill(runStatus(run))}</td>
      <td class="scored">${run.environment_failure || run.event_counts?.discovered == null ? "—" : run.event_counts.discovery_unknown === run.expected_count ? "Unknown" : `${run.event_counts.discovered}/${run.expected_count}`}</td>
      <td class="scored">${run.environment_failure ? "—" : run.expected_count != null ? `${run.installed_count}/${run.expected_count}` : score(run.installation_score)}</td>
      <td class="scored">${!run.environment_failure && run.expected_count != null ? `${run.correct_count}/${run.expected_count}` : "—"}</td>
      <td class="muted small">${escape(date(run.created_at))}</td>
      <td class="run-delete-cell">${deleteButton(run)}</td>
    </tr>`).join("")}</tbody></table></div>`;
}

function batchSummary(runs) {
  let scored = 0;
  let successful = 0;
  let correct = 0;
  let expected = 0;
  let environmentFailures = 0;
  for (const run of runs) {
    if (run.environment_failure) environmentFailures++;
    else if (run.status === "complete" && run.expected_count > 0 && Number.isFinite(run.correct_count)) {
      scored++;
      if (run.correct_count === run.expected_count) successful++;
      correct += run.correct_count;
      expected += run.expected_count;
    }
  }
  return { scored, successful, correct, expected, environmentFailures, successRate: scored ? 100 * successful / scored : null };
}

function batchList() {
  const grouped = new Map();
  for (const run of state.runs) {
    const key = run.batch_id ?? legacyBatch.id;
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(run);
  }
  const batches = grouped.has(legacyBatch.id) ? [...state.batches, legacyBatch] : state.batches;
  return heading("Test batches", "Open a batch to see its success rate and individual test runs.") +
    (!batches.length ? empty("No test batches yet", "Name a batch and select the codebases and models you want to test.", button("New test batch", "new-batch")) : `
    <div class="table-wrap"><table class="batch-table"><thead><tr>
      <th scope="col">Batch name</th><th scope="col">Test runs</th><th scope="col">Scored</th><th scope="col">Success rate</th><th scope="col">Created</th>
    </tr></thead><tbody>${batches.map(batch => {
      const runs = grouped.get(batch.id) || [];
      const stats = batchSummary(runs);
      return `<tr>
        <td><a href="${batchHref(batch.id)}">${escape(batch.name)}</a></td>
        <td>${runs.length}</td><td>${stats.scored}</td><td class="scored">${score(stats.successRate)}</td>
        <td class="muted small">${escape(date(batch.created_at))}</td>
      </tr>`;
    }).join("")}</tbody></table></div>`);
}

function batchDetail(id) {
  const back = '<a class="back" href="#batches">← Test batches</a>';
  const batch = id === legacyBatch.id ? legacyBatch : state.batches.find(item => String(item.id) === id);
  if (!batch) return back + empty("Test batch unavailable", "Choose a batch from the list.");
  const runs = state.runs.filter(run => (run.batch_id == null ? legacyBatch.id : String(run.batch_id)) === id);
  const queueEvaluation = runs.some(run => ["ready", "complete"].includes(run.status))
    ? button("Queue all for evaluation", "evaluate-batch", id, "primary")
    : `<button type="button" class="primary" disabled>${runs.some(run => run.status === "evaluating")
      ? "Evaluations in progress" : "No runs available for evaluation"}</button>`;
  const stats = batchSummary(runs);
  const metrics = [
    ["Test runs", runs.length, `${stats.scored} scored`],
    ["Success rate", score(stats.successRate), stats.scored ? `${stats.successful} of ${stats.scored} scored runs fully correct` : "Awaiting scored test runs"],
    ["Correct event coverage", score(stats.expected ? 100 * stats.correct / stats.expected : null), stats.expected ? `${stats.correct} of ${stats.expected} expected items correct` : ""],
    ["Environment failures", stats.environmentFailures, "Excluded from success and coverage"],
  ];
  const retryFailed = batch !== legacyBatch && runs.some(run => run.status === "failed")
    ? button("Retry failed runs", "retry-failed", id) : "";
  const rerun = batch !== legacyBatch && runs.length ? button("Rerun batch", "rerun-batch", id) : "";
  return back + heading(batch.name, batch.created_at ? `Created ${date(batch.created_at)}` : "Test runs created before named batches.", retryFailed + rerun + queueEvaluation) + `
    <dl class="batch-metrics">
      ${metrics.map(([label, value, description]) => `<div class="card batch-metric"><dt>${label}</dt>
        <dd class="batch-metric-value">${value}</dd>${description ? `<dd class="small muted">${description}</dd>` : ""}</div>`).join("")}
    </dl>
    <section><div class="section-heading"><h2>Test runs</h2></div>
      ${runs.length ? runTable(runs) : empty("No test runs in this batch", "The batch has no remaining runs.")}
    </section>`;
}

function gradeChart(counts) {
  if (!counts.installed) return '<span class="muted small">No installations</span>';
  const grades = Object.hasOwn(counts, "incorrect") ? ["correct", "partial", "incorrect"] : ["correct", "partial"];
  return `<div class="grade-chart">
    <div class="grade-strip" aria-hidden="true">${grades.map(key =>
      `<span class="tone-${key}" style="width:${100 * counts[key] / counts.installed}%"></span>`).join("")}</div>
    <div class="grade-key">${grades.map(key => {
      const percent = score(100 * counts[key] / counts.installed);
      return `<span title="${statusNames[key]}: ${counts[key]} of ${counts.installed} installed (${percent})"><i class="tone-${key}"></i>${statusNames[key]} <b>${counts[key]}</b> (${percent})</span>`;
    }).join("")}</div></div>`;
}

function stageChart(counts) {
  const discoveryUnknown = counts.discovery_unknown === counts.expected;
  return `<div class="stage-chart">
    ${["discovered", "installed"].map(key => {
      if (key === "discovered" && discoveryUnknown) {
        return '<div class="stage-line"><span>Discovered</span><div class="stage-track"></div><span>Unknown</span></div>';
      }
      const value = 100 * counts[key] / counts.expected;
      return `<div class="stage-line"><span>${key === "installed" ? "Installed" : "Discovered"}</span>
        <div class="stage-track"><div class="tone-${key}" style="width:${value}%"></div></div>
        <span>${counts[key]}/${counts.expected}</span><b>${score(value)}</b></div>`;
    }).join("")}
    ${counts.discovery_unknown && !discoveryUnknown ? `<small class="muted">${counts.discovery_unknown} with unknown discovery</small>` : ""}
    ${counts.installed ? '<strong class="small">Quality of installed items</strong>' : ""}
    ${gradeChart(counts)}</div>`;
}

function performanceRows(field, runs) {
  const groups = new Map();
  const legacy = [];
  for (const run of runs) {
    if (!Number.isFinite(run.installation_score)) continue;
    const counts = run.event_counts;
    if (counts?.discovered == null) {
      legacy.push(run);
      continue;
    }
    const name = run[field];
    const row = groups.get(name) || { name, runs: 0, counts: {} };
    row.runs++;
    for (const key of ["expected", "discovered", "installed", "discovery_unknown", "correct", "partial"]) {
      row.counts[key] = (row.counts[key] || 0) + (counts[key] ?? 0);
    }
    if (Object.hasOwn(counts, "incorrect")) row.counts.incorrect = (row.counts.incorrect || 0) + counts.incorrect;
    groups.set(name, row);
  }
  const rows = [...groups.values()].sort((a,b) => a.name.localeCompare(b.name));
  const ratings = rows.map(row => `<div class="rating"><strong>${escape(row.name)}</strong>
    <small>${row.runs} evaluated ${row.runs === 1 ? "run" : "runs"} &middot; includes browser pixel</small>
    ${stageChart(row.counts)}</div>`).join("");
  return { ratings, legacy };
}

function performance(title, field, runs) {
  const jev = runs.filter(run => run.rubric_version >= 10);
  const earlier = runs.filter(run => !(run.rubric_version >= 10) && Number.isFinite(run.installation_score));
  const { ratings } = performanceRows(field, jev);
  const history = performanceRows(field, earlier);
  return `<section class="card"><h2>${escape(title)}</h2>
    ${ratings || '<p class="muted small">Evaluate a run with Jev to see scores here.</p>'}
    ${earlier.length ? `<details><summary>Earlier scoring &middot; ${earlier.length} runs</summary>
      ${history.ratings}${history.legacy.length ? legacyPerformance(title, field, history.legacy) : ""}</details>` : ""}
  </section>`;
}

function legacyPerformance(title, field, runs) {
  const groups = new Map();
  for (const run of runs) {
    if (!Number.isFinite(run.installation_score)) continue;
    const name = run[field];
    const group = groups.get(name) || { name, total: 0, correct: 0, graded: 0, failed: 0, unverified: 0, count: 0 };
    if (run.expected_count > 0) {
      group.correct += 100 * run.correct_count / run.expected_count;
      group.graded += 1;
    }
    group.total += run.installation_score;
    group.failed += Number(Boolean(run.installation_failed));
    group.unverified += Number(Boolean(run.installation_unverified));
    group.count += 1;
    groups.set(name, group);
  }
  const failureRate = (row) => row.count ? row.failed / row.count : -1;
  const rows = [...groups.values()].sort((a, b) => failureRate(b) - failureRate(a) || a.name.localeCompare(b.name));
  return `<section class="card"><h2>${escape(title)}</h2>
    ${rows.length ? rows.map((row) => {
      const installation = row.total / row.count;
      return `<div class="rating">
        <strong>${escape(row.name)}</strong>
        <small>${row.count ? `${row.failed} of ${row.count} scored runs with an installation failure · ${row.unverified} with unverified checks` : "Installation unscored"}</small>
        ${[["Installed", installation], ["Correct", row.correct / row.graded]].map(([label, value]) => `
          <div class="rating-row">
            <span>${label}</span>
            ${Number.isFinite(value) ? `<meter min="0" max="100" value="${value}" aria-label="${escape(row.name)} average ${label.toLowerCase()} score"></meter>` : "<span></span>"}
            <span class="scored">${score(value)}</span>
          </div>`).join("")}
      </div>`;
    }).join("") : '<p class="muted small">Installation scores will appear here after evaluation.</p>'}
  </section>`;
}

let discoveryGroup = "event";

function discoveryOverview(runs) {
  const groups = new Map();
  let measured = 0, missing = 0, total = 0, suggested = 0;
  for (const run of runs) {
    const data = run.discovery;
    if (!data?.expected.length || !Array.isArray(data.suggested)) {
      if (["ready", "complete", "failed", "evaluating"].includes(run.status)) missing++;
      continue;
    }
    measured++;
    const found = new Set(data.suggested);
    for (const event of data.expected) {
      const key = discoveryGroup === "event" ? event : run[discoveryGroup];
      const row = groups.get(key) || { name: key, total: 0, suggested: 0 };
      row.total++;
      total++;
      if (found.has(event)) {
        row.suggested++;
        suggested++;
      }
      groups.set(key, row);
    }
  }
  const rows = [...groups.values()].sort((a, b) =>
    a.suggested / a.total - b.suggested / b.total || a.name.localeCompare(b.name));
  return `<section class="card coverage">
    <div class="section-heading"><h2>Gravity CLI discovery</h2>
      <label class="filter">Group by <select id="discovery-group">
        ${selectOptions([["event", "Event"], ["codebase", "Codebase"], ["model", "Model"]], discoveryGroup)}
      </select></label></div>
    ${total ? `<p><strong>${score(100 * suggested / total)}</strong> ${suggested} of ${total} expected events suggested across ${measured} ${measured === 1 ? "run" : "runs"}</p>
    <div class="coverage-rows">${rows.map(row => {
      const percent = 100 * row.suggested / row.total;
      return `<div><span>${escape(row.name)}</span>
        <meter min="0" max="100" value="${percent}" aria-label="${escape(row.name)} CLI suggestion rate"></meter>
        <span>${row.suggested} / ${row.total}</span><b>${score(percent)}</b></div>`;
    }).join("")}</div>` : "<p>No captured discovery plans with benchmark events in this selection.</p>"}
    <p class="muted small">Counts each expected conversion event once per run if any scan located it, at any confidence. Excludes the browser pixel.
    ${missing ? `${missing} ${missing === 1 ? "run excluded" : "runs excluded"} without a usable plan or benchmark.` : ""}</p>
  </section>`;
}

function overview() {
  const lineages = new Map();
  for (const run of state.runs) {
    lineages.set(String(run.input_id || `legacy-${run.prompt_id}`), `${run.input_id ? `Input #${run.input_id} · CLI ${run.cli_version}` : "Legacy"} · ${run.prompt_name} v${run.prompt_revision}`);
  }
  const filter = lineages.size ? `<label class="filter">Input
      <select id="score-filter">${selectOptions([["", "All versions"], ...lineages], state.promptFilter)}</select></label>` : "";
  const runs = state.promptFilter
    ? state.runs.filter((run) => String(run.input_id || `legacy-${run.prompt_id}`) === state.promptFilter)
    : state.runs;
  const measured = benchmarkRuns(runs);
  return heading("Evaluation overview", "Compare how reliably prompts install tracking across codebases and models.") + `
    ${filter}
    ${discoveryOverview(measured)}
    <div class="overview-grid">${performance("Scores by codebase", "codebase", measured)}${performance("Scores by model", "model", measured)}</div>
    <section><div class="section-heading"><h2>Recent test runs</h2><a href="#batches" class="small">All test batches</a></div>
    ${runTable(runs.slice(0, 8))}</section>`;
}

function revisionLabel(prompt) {
  if (prompt.cli_version) return `Input #${prompt.id} · ${prompt.name} v${prompt.revision} · CLI ${prompt.cli_version}`;
  return `${prompt.name} · v${prompt.revision} (#${prompt.id})`;
}

const progressMetrics = {
  correctInstallation: { label: "Correctly installed out of required events", unit: "%", numerator: "correct", denominator: "expected" },
  discovered: { label: "Event discovery", unit: "%", denominator: "expected" },
  installed: { label: "Event installed", unit: "%", numerator: "installed", denominator: "expected" },
  correct: { label: "Correct out of installed events", unit: "%", numerator: "correct", denominator: "installed" },
  partial: { label: "Partial", unit: "%", numerator: "partial", denominator: "installed" },
  missing: { label: "Not installed", unit: "%", numerator: "missing", denominator: "expected" },
  steps: { label: "Steps to completion", unit: "count" },
  install_seconds: { label: "Install time", unit: "s" },
  verbosity: { label: "Verbosity", unit: "count" },
  tool_calls: { label: "Tool calls", unit: "count" },
  file_changes: { label: "File changes", unit: "count" },
};
const progressSelection = { metric: "correctInstallation", model: new Set(), codebase: new Set() };
const branchColors = ["#007e78", "#8148c7", "#b84a21", "#255dcc", "#a83271", "#60782a", "#975b15", "#416b91"];

function progressSample(run, key, metric) {
  if (!metric.denominator) return [run.effort?.[key], 1];
  const counts = run.event_counts;
  if (!counts) return [];
  if (key === "discovered") return [counts.discovered, counts.expected - (counts.discovery_unknown ?? 0)];
  const numerator = key === "missing" && Number.isFinite(counts.installed)
    ? counts.expected - counts.installed : counts[metric.numerator];
  return [numerator, counts[metric.denominator]];
}

function progressPoints(runs, key, metric) {
  const totals = new Map();
  for (const run of runs) {
    if (["model", "codebase"].some(field => progressSelection[field].size && !progressSelection[field].has(run[field]))) continue;
    const [value, weight] = progressSample(run, key, metric);
    if (!Number.isFinite(value) || !Number.isFinite(weight) || weight <= 0) continue;
    const promptKey = run.input_id;
    const total = totals.get(promptKey) || { sum: 0, weight: 0, runs: 0 };
    total.sum += value;
    total.weight += weight;
    total.runs++;
    totals.set(promptKey, total);
  }

  const prompts = [...state.inputs].sort((a, b) => a.id - b.id);
  const byId = new Map();
  let nextColor = 0;
  for (const prompt of prompts) {
    const parent = byId.get(prompt.parent_id);
    const continuesBranch = parent?.children === 0;
    if (parent) parent.children++;
    const colorIndex = continuesBranch ? parent.colorIndex : nextColor++;
    const color = branchColors[colorIndex] ?? `hsl(${(colorIndex * 137.508) % 360} 58% 34%)`;
    const total = totals.get(prompt.id);
    const value = total ? total.sum / total.weight * (metric.denominator ? 100 : 1) : null;
    byId.set(prompt.id, { prompt, parent, color, colorIndex, value, runs: total?.runs, children: 0 });
  }
  return [...byId.values()];
}

function progressFilter(runs, field, label) {
  const values = [...new Set(runs.map(run => run[field]))].sort();
  const selected = progressSelection[field];
  return `<details class="progress-filter" name="progress-filters" data-progress-filter="${field}">
    <summary>${label} · ${selected.size ? `${selected.size} selected` : "All"}</summary>
    <div class="progress-options">${values.map((value, index) => `<label>
      <input id="progress-${field}-${index}" type="checkbox" data-progress-field="${field}"
        value="${escape(value)}" ${selected.has(value) ? "checked" : ""}> ${escape(value)}
    </label>`).join("") || '<p class="small muted">No test runs yet.</p>'}</div>
  </details>`;
}

function progressChart(points, metric) {
  const measured = points.filter(point => point.value !== null);
  if (!measured.length) return empty("No measurements for this selection", "Choose another metric or adjust the filters.");

  const width = Math.max(690, 104 + points.length * 66);
  const plot = { left: 72, right: width - 32, top: 42, bottom: 328 };
  const maximum = measured.reduce((max, point) => Math.max(max, point.value), 0);
  const magnitude = 10 ** Math.floor(Math.log10(maximum / 5 || 1));
  const step = metric.unit === "%" ? 20 : Math.max(1, Math.ceil(maximum / (5 * magnitude)) * magnitude);
  const format = value => `${Number(value.toFixed(1))}${metric.unit === "%" ? "%" : metric.unit === "s" ? " s" : ""}`;
  for (const [index, point] of points.entries()) {
    point.x = plot.left + (plot.right - plot.left) * (index + 0.5) / points.length;
    point.y = plot.bottom - (plot.bottom - plot.top) * point.value / (step * 5);
  }

  return `<div class="progress-plot" tabindex="0" role="region" aria-label="Scrollable revision chart">
    <svg width="${width}" height="390" viewBox="0 0 ${width} 390" role="img" aria-labelledby="progress-chart-title">
      <title id="progress-chart-title">${metric.label} by Input. Values are also listed below.</title>
      <text x="${plot.left}" y="22" class="progress-axis-title">${metric.label} (${metric.unit})</text>
      ${Array.from({ length: 6 }, (_, index) => {
        const y = plot.bottom - (plot.bottom - plot.top) * index / 5;
        return `<line class="progress-gridline" x1="${plot.left}" x2="${plot.right}" y1="${y}" y2="${y}"/>
          <text x="${plot.left - 10}" y="${y + 4}" text-anchor="end">${format(index * step)}</text>`;
      }).join("")}
      ${points.map(({ x, prompt }) => `<line class="progress-gridline" x1="${x}" x2="${x}" y1="${plot.top}" y2="${plot.bottom}"/>
        <text x="${x}" y="${plot.bottom + 22}" text-anchor="middle">#${escape(prompt.id)}</text>`).join("")}
      ${measured.filter(({ parent }) => parent && parent.value !== null).map(({ parent, x, y, color }) =>
        `<line x1="${parent.x}" y1="${parent.y}" x2="${x}" y2="${y}" stroke="${color}" stroke-width="2.5"/>`).join("")}
      ${measured.map(({ prompt, x, y, value, runs, color }) => `<circle cx="${x}" cy="${y}" r="5" fill="${color}" stroke="white" stroke-width="1.5">
        <title>${escape(revisionLabel(prompt))} · ${format(value)} · ${runs} ${runs === 1 ? "run" : "runs"}</title></circle>`).join("")}
      <text x="${(plot.left + plot.right) / 2}" y="378" text-anchor="middle" class="progress-axis-title">Inputs in creation order</text>
    </svg>
  </div>
  <details class="progress-values"><summary>Chart values</summary>
    <div class="progress-table"><table>
      <thead><tr><th>Input</th><th>Parent</th><th>${metric.label}</th><th>Runs</th></tr></thead>
      <tbody>${measured.map(({ prompt, parent, color, value, runs }) => `<tr>
        <td><span class="progress-swatch" style="background:${color}"></span>${escape(revisionLabel(prompt))}</td>
        <td>${parent ? `#${escape(parent.prompt.id)}` : "—"}</td><td>${format(value)}</td><td>${runs}</td>
      </tr>`).join("")}</tbody>
    </table></div>
  </details>`;
}

function progressPage() {
  const title = heading("Progress", "Compare evaluation results across Inputs.");
  if (!state.progressRuns) return title + '<p class="muted loading">Loading evaluation progress…</p>';
  const runs = benchmarkRuns(state.progressRuns);
  const key = progressSelection.metric;
  const metric = progressMetrics[key];
  const options = Object.entries(progressMetrics).map(([value, item]) => [
    value, `${item.label}${value === "verbosity" ? " (coming soon)" : ` (${item.unit})`}`,
  ]);
  return title + `<section class="card progress-card">
    <div class="progress-controls">
      <label class="filter">Y-axis metric <select id="progress-metric">${selectOptions(options, key)}</select></label>
      ${progressFilter(runs, "model", "Models")}
      ${progressFilter(runs, "codebase", "Codebases")}
    </div>
    ${key === "verbosity" ? empty("Verbosity is coming soon", "The evaluation harness does not record this metric yet.")
      : progressChart(progressPoints(runs, key, metric), metric)}
    ${key === "steps" ? '<p class="muted small progress-note">Fewer steps is better.</p>' : ""}
  </section>`;
}

function promptList() {
  const create = button("New root input", "new-input", undefined, "primary");
  const children = new Map();
  for (const prompt of state.inputs) {
    const parent = prompt.parent_id ?? null;
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent).push(prompt);
  }
  function branches(parent) {
    const nodes = children.get(parent);
    if (!nodes) return "";
    return `<ul class="prompt-tree" role="list">${nodes.map(prompt => `<li class="prompt-branch">
      <article class="card prompt-node">
        <div class="prompt-version small muted">${parent === null ? "Original" : "Revision"} Input #${escape(prompt.id)} · CLI ${escape(prompt.cli_version)}</div>
        <h2><button type="button" class="prompt-title" data-action="view-prompt" data-id="${escape(prompt.id)}"
          aria-label="View ${escape(revisionLabel(prompt))}">${escape(prompt.name)} v${prompt.revision}</button></h2>
        <p class="prompt-preview muted">${escape(prompt.revision_comment || prompt.explanation || prompt.text)}</p>
        <footer>
          <span class="small muted">${prompt.runs_count} test ${prompt.runs_count === 1 ? "run" : "runs"}${prompt.overall_score == null ? "" : ` · ${score(prompt.overall_score)} score`}</span>
          ${button("New test batch", "batch-input", prompt.id)}
        </footer>
        <button type="button" class="prompt-revise" data-action="new-input" data-id="${escape(prompt.id)}"
          title="Create revision" aria-label="Create revision of ${escape(revisionLabel(prompt))}"><span aria-hidden="true">→</span></button>
      </article>
      ${branches(prompt.id)}
    </li>`).join("")}</ul>`;
  }
  const graph = branches(null);
  return heading("Inputs", "Each Input pins a prompt revision and CLI version. Use the arrow to branch from an Input.", create) +
    (graph ? `<section class="prompt-graph" aria-label="Input graph" tabindex="0">${graph}</section>`
      : empty("No Inputs yet", "Choose a prompt and CLI version to create the first Input."));
}

function repoLink(codebase, tail = "") {
  try {
    const url = new URL(codebase.repoUrl);
    if (url.origin === "https://github.com" && !url.search && !url.hash) return escape(url.href.replace(/\/$/, "") + tail);
  } catch {
    return "";
  }
  return "";
}

const catalogueFilters = [
  ["businessCategory", "Business category"],
  ["framework", "Framework"],
  ["platform", "Website platform"],
  ["complexity", "Complexity"],
  ["benchmarkCategory", "Benchmark category"],
  ["repositoryOrigin", "Repository origin"],
];
const catalogueSelection = {};

function ruleList(rules) {
  return `<ul class="event-rules">${rules.map(rule => `<li>${escape(rule)}</li>`).join("")}</ul>`;
}

function catalog() {
  const matches = state.catalog.filter((base) => catalogueFilters.every(([field]) => {
    const selected = catalogueSelection[field];
    return !selected || base[field]?.toLowerCase() === selected;
  }));
  const filters = catalogueFilters.map(([field, label]) => {
    const values = new Map(state.catalog.flatMap((base) =>
      base[field] ? [[base[field].toLowerCase(), base[field]]] : []));
    const options = [...values].sort(([, left], [, right]) => left.localeCompare(right));
    return `<label>${label}<select id="catalogue-${field}" data-catalogue-filter="${field}">
      ${selectOptions([["", "All"], ...options], catalogueSelection[field])}
    </select></label>`;
  }).join("");
  const cards = matches.map((base) => {
      const repo = repoLink(base, `/tree/${encodeURIComponent(base.repoRef)}`);
      const metadata = [base.businessCategory, base.framework, base.complexity, base.benchmarkCategory]
        .filter(Boolean).map(escape).join(" · ");
      return `<article class="card">
        <div class="card-header"><div><h2>${escape(base.name)}</h2>
          <div class="muted small">${metadata}</div>
          <div class="muted small">Website platform · ${escape(base.platform)}</div>
          ${repo ? `<a class="repo-sha mono" href="${repo}">${escape(base.repoRef.slice(0, 8))} ↗</a>` : ""}
          ${base.repoPath ? `<div class="small mono catalogue-source" title="${escape(base.repoRef)}">${escape(base.repoPath)} · ${escape(base.repoRef.slice(0, 8))}</div>` : ""}</div>
          ${button("New test batch", "batch-codebase", base.name)}</div>
        <h3>Expected events</h3>
        <ul class="summary-list">${base.eventRequirements.map(({event, fileHint, musts = [], mustNots = []}) => {
          const file = fileHint && repoLink(base, `/blob/${encodeURIComponent(base.repoRef)}/${fileHint.split("/").map(encodeURIComponent).join("/")}`);
          const hint = file ? `<a href="${file}">${escape(fileHint)}</a>` : escape(fileHint);
          return `<li><strong>${escape(event)}</strong>${hint ? `<div class="small catalogue-source">${hint}</div>` : ""}
            <details class="event-criteria"><summary>Grading criteria</summary>
              <strong>MUST</strong>${ruleList(musts)}
              ${mustNots.length ? `<strong>MUST NOT</strong>${ruleList(mustNots)}` : ""}
            </details></li>`;
        }).join("")}</ul>
      </article>`;
    }).join("");
  return heading("Codebases", "Inspect each pinned project’s expected conversions and the source files behind them.") +
    `<div class="catalogue-filters">${filters}</div>
      <p class="muted small catalogue-count">${matches.length} of ${state.catalog.length} codebases</p>
      ${cards ? `<div class="catalog-grid">${cards}</div>` : empty("No matching codebases", "Change the catalogue filters to see more results.")}`;
}

function findingsList(findings) {
  if (!findings?.length) return '<p class="muted small">No findings recorded.</p>';
  return `<ul class="summary-list">${findings.map((item) => {
    const label = item.event || item.id;
    const evidence = item.evidence;
    const citation = typeof evidence === "string" ? evidence : evidence ? JSON.stringify(evidence) : "";
    return `<li>
      <div class="label-line"><strong>${escape(label)}</strong>${pill(item.verdict)}</div>
      <dl class="verdict-details">
        <dt>Criterion</dt><dd>${escape(item.expected || label)}</dd>
        <dt>Reasoning</dt><dd>${escape(item.reason || "No reasoning recorded.")}</dd>
        <dt>Evidence</dt><dd>${citation ? `<blockquote>${escape(citation)}</blockquote>` : "No evidence cited."}</dd>
      </dl>
    </li>`;
  }).join("")}</ul>`;
}

function eventScorecard(result) {
  if (!result.event_counts) return findingsList(result.checks);
  if (result.rubric_version >= 10) {
    return `<div class="table-wrap"><table><thead><tr>
      <th scope="col">Expected event</th><th scope="col">Discovered</th><th scope="col">Installed</th>
      <th scope="col">Correctness</th><th scope="col">Violated MUST NOTs</th></tr></thead>
      <tbody>${result.checks.map(item => `<tr>
        <th scope="row">${escape(item.event)}</th>
        <td>${item.discovered == null ? "Unknown" : item.discovered ? "Yes" : "No"}</td>
        <td>${item.installed ? "Yes" : "No"}</td>
        <td>${item.verdict ? pill(item.verdict) : "—"}</td>
        <td>${item.violated_must_nots?.length ? ruleList(item.violated_must_nots) : "—"}</td>
      </tr>`).join("")}</tbody></table></div>`;
  }
  if (result.rubric_version >= 7) {
    return `<div class="table-wrap"><table><thead><tr><th>Expected event</th><th>Discovered</th><th>Installed</th><th>Correctness</th></tr></thead>
      <tbody>${result.checks.map(item => {
        const gate = item.discovered === null ? "Discovery unknown" : "CLI did not discover this item";
        return `<tr><th>${escape(item.event)}</th><td>${item.discovered === null ? "Unknown" : item.discovered ? "Yes" : "No"}</td>
          <td>${item.installed ? "Yes" : "No"}</td><td>${item.installed ? pill(item.verdict) : "&mdash;"}
          ${!item.installed && item.observed_verdict && item.observed_verdict !== "not_installed" ? `<div class="small">${gate}. No credit. Observed: ${escape(statusNames[item.observed_verdict])}</div>` : ""}
          <details><summary>Evidence</summary><p>${escape(item.reason)}</p><small>${escape(item.evidence)}</small></details></td></tr>`;
      }).join("")}</tbody></table></div>
      <h3>Unexpected events (${result.unexpected_events.length})</h3>${result.unexpected_events.map(item =>
        `<p><strong>${escape(item.event)}</strong> · ${escape(item.evidence)}</p>`).join("")}`;
  }
  const rows = new Map();
  for (const item of result.checks) {
    if (!rows.has(item.event)) rows.set(item.event, {});
    rows.get(item.event)[item.id.split(".").pop()] = item;
  }
  const cell = (check) => check ? `<td>${pill(check.verdict)}<details><summary>Evidence</summary>
    <p>${escape(check.reason)}</p><small>${escape(check.evidence)}</small></details></td>` : "<td>—</td>";
  return `<div class="table-wrap"><table><thead><tr><th>Expected event</th><th>Installed</th><th>Correct</th></tr></thead>
    <tbody>${[...rows].map(([event, checks]) => `<tr><th>${escape(event)}</th>${cell(checks.installed)}${cell(checks.correct)}</tr>`).join("")}</tbody></table></div>
    <h3>Unexpected events (${result.unexpected_events.length})</h3>${result.unexpected_events.map(item =>
      `<p><strong>${escape(item.event)}</strong> · ${escape(item.evidence)}</p>`).join("")}`;
}

function artifact(title, value) {
  if (!value) return "";
  return `<details><summary>${escape(title)}</summary>
    <pre>${escape(typeof value === "string" ? value : JSON.stringify(value, null, 2))}</pre></details>`;
}

// A setup call may print the plan immediately or leave a path for a later read.
function parseGravityPlan(output) {
  if (typeof output !== "string") return null;
  const start = output.indexOf("{");
  if (start < 0) return null;
  try {
    const plan = JSON.parse(output.slice(start, output.lastIndexOf("}") + 1));
    if (plan.event_selection === "discover" && Array.isArray(plan.scan?.events)) return plan;
  } catch {
    // Truncated output stays available as raw tool evidence.
  }
  return null;
}

function discoveryCard(run, entry, command, output) {
  const { plan, seq, readSeq } = entry;
  const source = `Setup #${seq}${readSeq != null ? ` · Plan read #${readSeq}` : ""}`;
  const evidence = artifact("Setup command", command) + artifact("Plan JSON", plan)
    + (!plan || readSeq != null ? artifact("Setup output", output) : "");
  if (!plan) return `<div class="discovery"><p>${escape(source)} · No complete discovery plan captured.</p>${evidence}</div>`;

  const { scan, install, default_events: defaults } = plan;
  const list = value => Array.isArray(value) ? value : [];
  const names = new Set([...list(defaults?.website), ...list(defaults?.app)].filter(name => typeof name === "string"));
  const scanned = new Map(list(scan.events).filter(item => typeof item?.event === "string").map(item => [item.event, item]));
  const located = [...scanned.values()].filter(item => item.status === "located").length;
  const absent = [...scanned.values()].filter(item => item.status === "absent").length;
  const edited = new Set(list(install?.edits).filter(edit => edit?.kind !== "pixel" && typeof edit?.event === "string").map(edit => edit.event));
  const expected = new Set(run.discovery.expected);
  const checks = new Map(list(run.result?.checks).filter(check => check.id?.endsWith(".installed") || check.id?.endsWith(".grade")).map(check => [check.event, check.id.endsWith(".grade") ? check.installed : check.verdict]));
  const extras = new Set(list(run.result?.unexpected_events).map(item => item.event));
  const events = new Set([...scanned.keys(), ...names, ...expected, ...edited, ...extras]);
  events.delete("Browser pixel");
  const stats = [["Default events", names.size], ["Candidates found", located],
    ["CLI auto-installs", install?.written === true ? edited.size : "—"], ["Absent", absent]];
  const meta = [scan.files_scanned != null && `${scan.files_scanned} files scanned`,
    scan.elapsed_ms != null && `${scan.elapsed_ms} ms`, scan.stack?.framework || plan.framework,
    scan.truncated && "Partial scan", source].filter(Boolean);
  return `<div class="discovery">
    <p class="muted small">${escape(meta.join(" · "))}</p>
    <div class="discovery-stats">${stats.map(([label, value]) => `<div>${label}<strong>${value}</strong></div>`).join("")}</div>
    <div class="table-wrap"><table><thead><tr><th>Event</th><th>Expected</th><th>CLI discovery</th><th>Confidence</th><th>Locations</th><th>Final installation</th></tr></thead>
    <tbody>${[...events].sort((a, b) => Number(expected.has(b)) - Number(expected.has(a))).map(name => {
      const item = scanned.get(name);
      const locations = list(item?.locations);
      const verdict = checks.get(name);
      const isExpected = expected.has(name);
      const final = typeof verdict === "boolean" ? (isExpected
        ? `<span class="pill ${verdict ? "correct" : "incorrect"}">${verdict ? "Yes" : "No"}</span>`
        : verdict ? "Yes" : "No") : verdict ? pill(verdict) : extras.has(name) ? "Installed (extra)" : run.result ? "Not assessed" : "Not evaluated";
      return `<tr><td>${escape(name)}</td><td>${isExpected ? "Yes" : "No"}</td>
        <td>${escape(item?.status || "Not scanned")}${install?.written && edited.has(name) ? " · CLI edit" : ""}</td>
        <td>${escape(item?.confidence ?? "—")}</td>
        <td>${locations.length ? artifact(String(locations.length), locations) : item ? "0" : "—"}</td>
        <td>${final}</td></tr>`;
    }).join("")}</tbody></table></div>
    <p class="muted small">Conversion events only. CLI auto-installs count event edits reported written by setup. Final installation reflects the full run.</p>
    ${evidence}</div>`;
}

function investigationSummary(investigation) {
  const { report, status, error } = investigation || {};
  if (!status) return "";
  const model = report && (codexModels.find(([id]) => id === report.model)?.[1] || report.model || "CLI default");
  return `<div class="investigation-summary" aria-live="polite">
    ${status === "running" ? '<p role="status">Investigating session with Codex…</p>' : ""}
    ${error ? `<p class="error" role="alert">${escape(error)}</p>` : ""}
    ${report ? `<div class="investigation-title"><h3>Investigation summary</h3><span class="muted small">${escape(model)}</span></div>
      <p>${escape(report.summary)}</p>` : ""}
  </div>`;
}

function sessionTimeline(run) {
  const { transcript, diff } = run.evidence || {};
  const outcome = run.evidence?.outcome || (run.status === "failed" ? "failed" : null);
  const exitReason = run.evidence?.exit_reason || (run.status === "failed" ? run.error : null);
  const events = Array.isArray(transcript) ? transcript.map((event, index) => ({ ...event, stepId: `step-${index + 1}` }))
    .sort((a, b) => a.seq - b.seq) : [];
  const investigation = run.investigation;
  const findings = new Map();
  for (const finding of investigation?.report?.findings || []) {
    if (!findings.has(finding.step_id)) findings.set(finding.step_id, []);
    findings.get(finding.step_id).push(finding.explanation);
  }
  const results = new Map();
  const calls = new Map();
  for (const event of events) {
    const { payload: p } = event;
    if (!p?.tool_id) continue;
    if (p.type === "tool_call") calls.set(p.tool_id, event);
    if (p.type === "tool_result") {
      if (!results.has(p.tool_id)) results.set(p.tool_id, []);
      results.get(p.tool_id).push(event);
    }
  }
  const start = Date.parse(events[0]?.observedAt);
  const callsBySeq = new Map(events.map(event => [event.seq, event.payload]));
  const discoveries = new Map();
  for (const attempt of run.discovery?.attempts || []) {
    const source = callsBySeq.get(attempt.readSeq ?? attempt.seq);
    const plan = attempt.captured ? parseGravityPlan(results.get(source?.tool_id)?.at(-1)?.payload.output) : null;
    discoveries.set(callsBySeq.get(attempt.seq), { ...attempt, plan });
  }
  const entries = [];
  function add(kind, label, title, body, event, status = "", outputs = []) {
    const seconds = Math.floor((Date.parse(event?.observedAt) - start) / 1000);
    const time = seconds >= 0 ? `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}` : "";
    const targets = [[event.stepId, label], ...outputs.map(output => [output.stepId, "Tool result"])];
    const annotations = targets.flatMap(([id, target]) => (findings.get(id) || []).map(explanation =>
      `<div class="timeline-finding"><button type="button" class="finding-target" data-find-step="${id}"
        aria-label="View ${target.toLowerCase()} evidence">${target}</button><p>${escape(explanation)}</p></div>`));
    entries.push({ kind, annotated: annotations.length > 0, html: `<li data-kind="${kind}"${annotations.length ? " data-annotated" : ""}>
      <details${kind === "discovery" ? " open" : ""}><summary id="timeline-${event.stepId}">
        <time title="${escape(event?.observedAt)}">${time}</time>
        <span class="step-label">${label}</span>
        <span class="step-title">${escape(title)}</span>
        ${status ? `<span class="error">${escape(status)}</span>` : ""}
      </summary>${body}</details>${annotations.length ? `<div class="timeline-findings">${annotations.join("")}</div>` : ""}</li>` });
  }
  const text = value => typeof value === "string" ? value : JSON.stringify(value ?? "", null, 2);
  const block = (value, id) => `<pre${id ? ` id="timeline-${id}" tabindex="-1"` : ""}>${escape(text(value))}</pre>`;
  if (run.prompt_text) add("message", "Prompt", run.prompt_text, block(run.prompt_text), { stepId: "prompt" });
  for (const event of events) {
    const p = event.payload;
    if (p?.type === "agent_message") {
      add("message", "Agent", p.text, block(p.text), event);
    } else if (p?.type === "tool_call") {
      const outputs = calls.get(p.tool_id) === event ? results.get(p.tool_id) || [] : [];
      const output = outputs.map(result => block(result.payload.output ?? "No output", result.stepId)).join("");
      const status = outputs.some(result => result.payload.is_error) || p.input?.status === "failed" ? "Failed" : "";
      if (discoveries.has(p)) {
        const annotatedOutputs = outputs.filter(result => findings.has(result.stepId));
        add("discovery", "Gravity CLI", "Event discovery",
          discoveryCard(run, discoveries.get(p), p.input.command, outputs.at(-1)?.payload.output)
          + annotatedOutputs.map(result => `<details class="timeline-output"><summary>Recorded tool result</summary>
            ${block(result.payload.output ?? "No output", result.stepId)}</details>`).join(""), event, status, outputs);
      } else if (p.tool_kind === "file_edit" || p.name === "file_change") {
        const files = (p.input?.changes || []).map(file =>
          `${file.kind} · ${String(file.path).replace(/^\/gauge\/session\/workspace\//, "")}`);
        add("change", "File edit", files.join(", ") || p.name, block(p.input) + output, event, status, outputs);
      } else {
        const command = p.input?.command;
        const title = command ? String(command).replace(/^\/usr\/bin\/bash -lc '([\s\S]*)'$/, "$1") : p.name;
        add("tool", "Tool call", title, block(command || p.input) + output, event, status, outputs);
      }
    } else if (p?.type === "tool_result" && !calls.has(p.tool_id)) {
      add("tool", "Result", p.tool_kind || "Tool output", block(p.output), event, p.is_error ? "Failed" : "");
    }
  }
  if (outcome || exitReason) {
    add("message", "Session exit", exitReason || outcome, block({ outcome, reason: exitReason }), { stepId: "exit" });
  }
  if (diff?.trim()) {
    const lines = diff.split("\n");
    const added = lines.filter(line => /^\+(?!\+\+ )/.test(line)).length;
    const removed = lines.filter(line => /^-(?!-- )/.test(line)).length;
    const patch = lines.map(line => {
      const color = line.startsWith("+") ? "addition" : line.startsWith("-") ? "removal" : "";
      return color ? `<span class="${color}">${escape(line)}</span>` : escape(line);
    }).join("\n");
    add("change", "Final diff", `Session total · +${added} −${removed} lines`, `<pre>${patch}</pre>`, { stepId: "final-diff" });
  }
  const canInvestigate = entries.some(item => item.kind !== "message") || Boolean(outcome || exitReason)
    || events.some(event => event.payload?.type === "agent_message");
  const filters = [["all", "All"], ["message", "Messages"], ["tool", "Tools"], ["discovery", "Discovery"], ["change", "Changes"]];
  if (entries.some(item => item.annotated)) filters.push(["findings", "Findings"]);
  return `<section class="card spaced timeline">
    <div class="section-heading"><h2>Session timeline</h2>
      ${investigation?.status === "running" ? '<button type="button" class="quiet" disabled>Investigating…</button>' :
        canInvestigate && state.investigatorReady ? button(investigation?.report ? "Investigate again" : "Investigate errors", "investigate", run.id) : ""}
    </div>
    ${canInvestigate && investigation?.status !== "running" && !state.investigatorReady ?
      `<p class="muted small">Sign in to the Codex CLI with ChatGPT to investigate this run.
        <button type="button" class="quiet" data-action="check-investigator">Check login</button></p>` : ""}
    ${investigationSummary(investigation)}
    <div class="step-filters" aria-label="Timeline filters">${filters.map(([key, label]) => {
        const count = entries.filter(item => key === "all" || (key === "findings" ? item.annotated : item.kind === key)).length;
        return `<button type="button" data-filter="${key}" aria-pressed="${key === "all"}" ${count ? "" : "disabled"}>${label} ${count}</button>`;
      }).join("")}</div>
    <p class="muted small">${events.length ? "Time since the first recorded event (m:ss). Expand a step to inspect it. Tool results appear with their calls." :
      activeStatuses.has(run.status) ? "Session events will appear when the simulation finishes." : "No session events were recorded."}</p>
    <ol>${entries.map(item => item.html).join("")}</ol>
  </section>`;
}

document.addEventListener("click", event => {
  const finding = event.target.closest("[data-find-step]");
  if (finding) {
    const target = document.getElementById(`timeline-${finding.dataset.findStep}`);
    if (!target) return;
    let details = target.closest("details");
    while (details) {
      details.open = true;
      details = details.parentElement.closest("details");
    }
    target.focus();
    target.scrollIntoView({ block: "nearest" });
    return;
  }
  const filter = event.target.closest(".timeline [data-filter]");
  if (!filter) return;
  const timeline = filter.closest(".timeline");
  for (const option of timeline.querySelectorAll("[data-filter]")) {
    option.setAttribute("aria-pressed", String(option === filter));
  }
  for (const row of timeline.querySelectorAll("[data-kind]")) {
    const kind = filter.dataset.filter;
    row.hidden = kind === "findings" ? !row.hasAttribute("data-annotated") : kind !== "all" && row.dataset.kind !== kind;
  }
});

function runCodebaseDetails(requirements) {
  const fields = [
    ["Website platform", "platform"], ["Framework", "framework"],
    ["Language", "programmingLanguage"], ["Architecture", "architecture"],
    ["Complexity", "complexity"], ["Business category", "businessCategory"],
    ["Benchmark category", "benchmarkCategory"], ["Repository origin", "repositoryOrigin"],
    ["License", "license"], ["Payment provider", "paymentProvider"],
    ["Analytics providers", "analyticsProviders"], ["Repository", "repoUrl"],
    ["Local bundle", "repoPath"], ["Pinned commit", "repoRef"],
  ];
  const values = fields.flatMap(([label, key]) => {
    const value = requirements?.[key];
    const display = Array.isArray(value) ? value.join(", ") : value;
    return display ? [`<div><dt>${label}</dt><dd>${escape(display)}</dd></div>`] : [];
  });
  return `<section class="card run-codebase"><h2>Codebase tested</h2>
    ${values.length ? `<dl class="run-facts">${values.join("")}</dl>` : '<p class="muted">No codebase details were recorded.</p>'}
  </section>`;
}

function runEventRequirements(events = []) {
  return `<section class="card run-requirements"><h2>Event requirements</h2>
    ${events.length ? `<div class="run-event-grid">
      ${events.map(({event, musts, mustNots, instructions}) => `<section class="run-event">
        <h3>${escape(event)}</h3>
        ${musts?.length ? `<strong>MUST</strong>${ruleList(musts)}` : ""}
        ${mustNots?.length ? `<strong>MUST NOT</strong>${ruleList(mustNots)}` : ""}
        ${instructions ? `<p>${escape(instructions)}</p>` : ""}
      </section>`).join("")}
    </div>` : '<p class="muted">No event requirements were recorded.</p>'}
  </section>`;
}

function runDetail(run) {
  if (!run) return '<p class="muted loading">Loading test run…</p>';
  const evidence = run.evidence || {};
  const result = run.result || {};
  const judgedEnvironment = typeof result.environment_failure === "boolean";
  const canEvaluate = Boolean(run.evidence) && !activeStatuses.has(run.status);
  const batch = run.batch_id == null ? legacyBatch : state.batches.find(item => item.id === run.batch_id);
  return `<a class="back" href="${batchHref(run.batch_id ?? legacyBatch.id)}">← ${escape(batch?.name || "Test batch")}</a>${heading(run.codebase, run.prompt_revision ? `${run.input_id ? `Input #${run.input_id} · CLI ${run.cli_version}` : "Legacy"} · ${run.prompt_name} v${run.prompt_revision}` : run.prompt_name,
    canEvaluate ? button(run.result ? "Re-evaluate" : "Evaluate run", "evaluate", run.id, "primary") : "")}
    <div class="run-detail-grid">
    <section class="card run-summary"><h2>Run summary</h2>
      <div class="detail-meta">${pill(runStatus(run))}<strong>${escape(run.model)}</strong><span class="muted small">${escape(run.agent)}</span>
        <time class="muted small">${escape(date(run.created_at))}</time>
        <span class="small">Folder <code>${escape(runFolder(run))}</code></span>
        ${run.status === "failed" ? button("Retry run", "retry-run", run.id) : ""}
        ${deleteButton(run)}
        ${evidence.gauge_run_id ? `<span class="muted small">Gauge ${escape(evidence.gauge_run_id)}</span>` : ""}
      </div>
      ${run.error ? `<p class="error">${escape(run.error)}</p>` : ""}
      <h3>Environment failure</h3>
      <p>${judgedEnvironment ? (result.environment_failure ? pill("env_failure") : "No environment failure detected") : "Not evaluated"}</p>
      ${Number.isFinite(result.environment_failure_score) ? `<p class="muted small">Jev score ${score(100 * result.environment_failure_score)}</p>` : ""}
      ${result.environment_failure ? '<p class="muted small">This run is excluded from benchmark statistics.</p>' : ""}
    </section>
    ${runCodebaseDetails(run.requirements)}
    <section class="card artifacts run-evidence"><div class="section-heading"><h2>Run evidence</h2></div>
      ${artifact("Prompt as run", run.prompt_text)}
      ${artifact("Agent transcript", evidence.transcript)}${artifact("Installation diff", evidence.diff)}
      ${evidence.gateway_observations?.length ? artifact("Gateway requests", evidence.gateway_observations) : ""}
      ${!run.prompt_text && !evidence.transcript && !evidence.diff ? '<p class="muted small">Evidence will appear when the harness completes.</p>' : ""}
    </section>
    <section class="card run-scorecard"><h2>Event scorecard</h2>
      ${result.notes ? `<p class="muted">${escape(Array.isArray(result.notes) ? result.notes.join(" ") : result.notes)}</p>` : ""}
      ${eventScorecard(result)}
    </section>
    ${runEventRequirements(run.requirements?.eventRequirements)}
    ${sessionTimeline(run)}
    </div>`;
}

let lastMarkup = "";

function render() {
  const { page, id } = route();
  $("#breadcrumb").textContent = pages[page];
  for (const link of document.querySelectorAll("[data-nav]")) {
    if (link.dataset.nav === (page === "runs" ? "batches" : page)) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  if (!state.loaded) return;
  let markup;
  if (page === "inputs") markup = promptList();
  else if (page === "progress") markup = progressPage();
  else if (page === "codebases") markup = catalog();
  else if (page === "batches") markup = id ? batchDetail(id) : batchList();
  else if (page === "runs") markup = runDetail(String(state.detail?.id) === id ? state.detail : null);
  else markup = overview();
  if (markup !== lastMarkup) {
    const focusedId = document.activeElement?.id;
    const graphScroll = $(".prompt-graph")?.scrollLeft ?? 0;
    const plotScroll = $(".progress-plot")?.scrollLeft ?? 0;
    const openProgressFilters = [...document.querySelectorAll("[data-progress-filter][open]")]
      .map(filter => filter.dataset.progressFilter);
    const valuesOpen = $(".progress-values")?.open;
    $("#page").innerHTML = markup;
    const graph = $(".prompt-graph");
    if (graph) graph.scrollLeft = graphScroll;
    const plot = $(".progress-plot");
    if (plot) plot.scrollLeft = plotScroll;
    for (const field of openProgressFilters) {
      const filter = $(`[data-progress-filter="${field}"]`);
      if (filter) filter.open = true;
    }
    if (valuesOpen && $(".progress-values")) $(".progress-values").open = true;
    if (focusedId === "score-filter" || focusedId?.startsWith("progress-")) {
      document.getElementById(focusedId)?.focus({ preventScroll: true });
    }
    lastMarkup = markup;
  }
}

let refreshCount = 0;

async function refresh() {
  const request = ++refreshCount;
  const { page, id } = route();
  const detailPath = page === "runs" && id && /^[a-zA-Z0-9_-]+$/.test(id) ? `/api/runs/${id}` : null;
  try {
    const [catalogData, cliVersions, inputs, prompts, batches, runs, detail, investigator] = await Promise.all([
      state.loaded ? state.catalog : api("/api/catalog"),
      api("/api/cli-versions"),
      api("/api/inputs"),
      api("/api/prompts"),
      api("/api/batches"),
      api(page === "progress" ? "/api/progress" : "/api/runs"),
      detailPath ? api(detailPath) : null,
      detailPath ? api("/api/investigator-login") : null,
    ]);
    if (request !== refreshCount) return;
    if (page === "progress") {
      state.progressRuns = runs;
      for (const field of ["model", "codebase"]) {
        const available = new Set(benchmarkRuns(runs).map(run => run[field]));
        for (const value of progressSelection[field]) {
          if (!available.has(value)) progressSelection[field].delete(value);
        }
      }
    }
    Object.assign(state, { catalog: catalogData, cliVersions, inputs, prompts, batches, runs, detail,
      investigatorReady: Boolean(investigator?.ready), loaded: true });
    render();
  } catch (error) {
    if (request !== refreshCount) return;
    notice(error.message, true);
    if (!state.loaded) $("#page").innerHTML = empty("Workspace unavailable", "Refresh the page once the local server is running.");
  }
}

function selectOptions(values, selected = "") {
  return values.map(([value, label]) =>
    `<option value="${escape(value)}" ${String(value) === String(selected) ? "selected" : ""}>${escape(label)}</option>`
  ).join("");
}

let submitEditor;
function showEditor(title, fields, submitLabel, action, { runPicker = false } = {}) {
  const editor = $("#editor");
  editor.classList.toggle("run-editor", runPicker);
  $("#run-total").hidden = !runPicker;
  $("#editor-fields").oninput = null;
  $("#editor-title").textContent = title;
  $("#editor-fields").innerHTML = fields;
  $("#editor-submit").textContent = submitLabel;
  $("#editor-error").hidden = true;
  submitEditor = action;
  editor.showModal();
}

function inputPicker() {
  const versions = state.cliVersions;
  const carousel = (label, name, options, selected) => `<label>${label}</label><div class="input-carousel">
    <button type="button" data-action="cycle" data-id="-1" aria-label="Previous ${label}">‹</button>
    <select aria-label="${label}" name="${name}">${selectOptions(options, selected)}</select>
    <button type="button" data-action="cycle" data-id="1" aria-label="Next ${label}">›</button></div>`;
  return `<div class="input-picker">${carousel("Prompt revision", "prompt_id", state.prompts.map(p => [p.id, revisionLabel(p)]), undefined)}
    ${carousel("CLI version", "version_choice", [...versions.map(v => [v,v]), ["", "Enter another version"]], versions[0])}
    <label class="custom-version" hidden>Exact CLI version<input name="cli_version" placeholder="0.1.2"></label></div>`;
}

function editInput(id) {
  const parent = state.inputs.find(i => String(i.id) === id);
  if (parent) {
    editInputRevision(parent);
    return;
  }
  showEditor("New root input", inputPicker(), "Save input", async fields => {
    await api("/api/inputs", {prompt_id: Number(fields.prompt_id), cli_version: fields.version_choice || fields.cli_version});
    location.hash = "#inputs";
  });
}

document.addEventListener("change", event => {
  if (event.target.name === "version_choice")
    event.target.closest(".input-picker").querySelector(".custom-version").hidden = Boolean(event.target.value);
});

function editInputRevision(parent) {
  const versions = state.cliVersions;
  showEditor(`Create revision of Input #${parent.id}`, `
    <label>Prompt<textarea name="prompt_text" required maxlength="30000" rows="11" aria-describedby="prompt-variables" autofocus>${escape(parent.text)}</textarea></label>
    <p class="muted small" id="prompt-variables">Use <code>{{advertiser}}</code> and <code>{{platform}}</code> for values supplied at run time.</p>
    <label>CLI version<input name="cli_version" list="revision-cli-versions" value="${escape(parent.cli_version)}" required><datalist id="revision-cli-versions">${selectOptions(versions.map(version => [version, version]))}</datalist></label>
    <label>Revision comment<textarea name="revision_comment" maxlength="4000" required rows="3" placeholder="Describe what changed"></textarea></label>
  `, "Create revision", async fields => {
    if (fields.prompt_text.trim() === parent.text.trim() && fields.cli_version.trim() === parent.cli_version) {
      throw new Error("Change the prompt or CLI version to create a revision.");
    }
    await api("/api/inputs", {...fields, parent_id: parent.id});
    location.hash = "#inputs";
  });
}

function viewPrompt(id) {
  const prompt = state.inputs.find((item) => String(item.id) === id);
  if (!prompt) return;
  const comment = prompt.revision_comment || prompt.explanation;
  $("#prompt-details-title").textContent = revisionLabel(prompt);
  $("#prompt-details-content").innerHTML = `
    ${comment ? `<div class="change-note"><strong>Revision comment</strong><p>${escape(comment)}</p></div>` : ""}
    <div class="prompt-body">${escape(prompt.text)}</div>`;
  $("#prompt-details").showModal();
}

const codexModels = [
  ["gpt-6.2-sol", "GPT-6.2 Sol"],
  ["gpt-6.2-astra", "GPT-6.2 Astra"],
  ["gpt-6.1-terra", "GPT-6.1 Terra"],
  ["gpt-6.1-sol", "GPT-6.1 Sol"],
  ["gpt-6-astra", "GPT-6 Astra"],
  ["gpt-6-sol", "GPT-6 Sol"],
  ["gpt-6-luna", "GPT-6 Luna"],
  ["gpt-5.6-luna", "GPT-5.6 Luna"],
];

const agents = {
  CODEX_CLI: { label: "Codex CLI", provider: "OpenAI", login: "codex login", models: codexModels },
  CLAUDE_CODE: { label: "Claude Code", provider: "Anthropic", login: "claude auth login", models: [
    ["claude-sonnet-5-5", "Claude Sonnet 5.5"], ["claude-opus-4-8", "Claude Opus 4.8"],
  ] },
  PI: { label: "Pi", provider: "OpenRouter", models: [
    ["openrouter/openai/gpt-6-astra", "GPT-6 Astra"], ["openrouter/anthropic/claude-opus-4.8", "Claude Opus 4.8"],
  ] },
};

const runFilters = [
  ["businessCategory", "Business category"],
  ["framework", "Framework"],
  ["programmingLanguage", "Language"],
  ["complexity", "Difficulty"],
  ["platform", "Website platform"],
  ["benchmarkCategory", "Benchmark category"],
  ["repositoryOrigin", "Repository origin"],
  ["eventRequirements", "Expected event"],
];

function runFilterValues(base, field) {
  if (field === "eventRequirements") return base.eventRequirements.map(({ event }) => event);
  const value = base[field] || "Not specified";
  return ["framework", "programmingLanguage"].includes(field) ? value.split(/\s*\/\s*/) : [value];
}

function runCodebaseCard(base, index, checked) {
  const events = new Set(runFilterValues(base, "eventRequirements"));
  const nameId = `run-codebase-name-${index}`;
  const detailsId = `run-codebase-details-${index}`;
  return `<label class="run-codebase-card">
    <input class="run-card-input" name="codebase" type="checkbox" value="${escape(base.name)}"
      aria-labelledby="${nameId}" aria-describedby="${detailsId}" ${checked ? "checked" : ""}>
    <span class="run-card-heading">
      <strong id="${nameId}">${escape(base.name)}</strong>
      <span class="run-card-check" aria-hidden="true"></span>
    </span>
    <span class="run-card-details" id="${detailsId}">
      <span class="run-card-context">${escape(base.businessCategory || "Not specified")} · ${escape(base.benchmarkCategory || "Not specified")}</span>
      <span class="run-card-facts">
        <span><small>Framework</small>${escape(base.framework || "Not specified")}</span>
        <span><small>Language</small>${escape(base.programmingLanguage || "Not specified")}</span>
        <span><small>Difficulty</small>${escape(base.complexity || "Not specified")}</span>
      </span>
      <span class="run-card-events"><small>Expected events</small>${[...events].map(escape).join(" · ")}</span>
    </span>
  </label>`;
}

function startBatch(inputId, codebaseName) {
  if (!state.loaded) return;
  if (!state.inputs.length) {
    editInput();
    return;
  }
  const bases = state.catalog;
  const facets = bases.map(base => runFilters.map(([field]) => runFilterValues(base, field)));
  const filters = runFilters.map(([field, label], index) => {
    const values = new Map();
    facets.forEach(facet => facet[index].forEach(value => values.set(value.toLowerCase(), value)));
    const options = field === "complexity"
      ? ["low", "medium", "high"].filter(value => values.has(value)).map(value => [value, values.get(value)])
        .concat([...values].filter(([value]) => !["low", "medium", "high"].includes(value)))
      : [...values].sort(([, left], [, right]) => left.localeCompare(right));
    return `<label>${label}<select data-run-filter="${field}">${selectOptions([["", "All"], ...options])}</select></label>`;
  }).join("");
  showEditor("New test batch", `
    <div class="batch-setup">
      <label>Batch name<input name="name" required maxlength="120" autofocus></label>
      <label>Input<select name="input_id" required>${selectOptions(state.inputs.map((input) => [input.id, revisionLabel(input)]), inputId)}</select></label>
    </div>
    <section class="run-catalog" aria-labelledby="run-catalog-title">
      <h3 id="run-catalog-title">Codebases</h3>
      <div class="run-filter-panel">
        <label>Search codebases<input type="search" id="run-search" placeholder="Search by name, technology, or event"></label>
        <div class="run-filters">${filters}</div>
      </div>
      <div class="run-picker-toolbar">
        <span id="run-matches" class="small muted" aria-live="polite"></span>
        <div class="run-picker-actions">
          <button type="button" class="quiet" id="run-reset">Reset filters</button>
          <button type="button" class="quiet" id="run-select">Select all matches</button>
          <button type="button" class="quiet" id="run-clear">Clear selection</button>
        </div>
      </div>
      <div class="run-card-grid">
        ${bases.map((base, index) => runCodebaseCard(base, index, base.name === codebaseName || !codebaseName && index === 0)).join("")}
      </div>
      <div id="run-empty" hidden>${empty("No matching codebases", "Change the search or filters to see more results.")}</div>
    </section>
    <section class="run-settings" aria-labelledby="run-settings-title">
      <h3 id="run-settings-title">Test run settings</h3>
      <div class="batch-setup">
        <label>Coding agent<select name="agent">${selectOptions(Object.entries(agents).map(([id, agent]) => [id, agent.label]))}</select></label>
        <label>Credentials<select name="auth_mode">${selectOptions([["cli", "CLI login"], ["api_key", "API key"]])}</select></label>
      </div>
      <div id="run-cli-auth">
        <p id="run-cli-status" class="muted small" aria-live="polite"></p>
        <button type="button" class="quiet" id="check-harness-login">Check login</button>
      </div>
      <div id="run-api-auth" hidden>
        <label><span id="run-api-label">API key</span><input name="api_key" type="password" autocomplete="off" maxlength="512" spellcheck="false" aria-describedby="run-api-status"></label>
        <p id="run-api-status" class="muted small"></p>
        <p id="run-openrouter-key" class="small" hidden><a href="https://openrouter.ai/settings/keys" target="_blank" rel="noopener noreferrer">Create an OpenRouter API key</a></p>
        <label class="credential-confirmation"><input name="confirm_api_cost" type="checkbox" aria-describedby="run-api-warning"> I agree to use the paid API for this batch.</label>
        <p id="run-api-warning" class="muted small">The provider will bill your API account for model usage. Each simulation can incur charges.</p>
      </div>
      <fieldset class="run-models"><legend>Models</legend>
        <div class="run-picker-actions">
          <button type="button" class="quiet" id="models-all">Select all</button>
          <button type="button" class="quiet" id="models-clear">Clear models</button>
        </div>
        <div class="choices" id="run-model-choices"></div>
      </fieldset>
      <label>Parallel workers<input name="workers" type="number" min="1" max="100" required value="10"></label>
      <label>Simulations per codebase and model<input name="sample_size" type="number" min="1" max="100" required value="1"></label>
      <label>Advertiser<input name="advertiser" required maxlength="120" value="yipee"></label>
    </section>
  `, "Start test batch", async (fields) => {
    const codebases = choices.filter(choice => choice.checked).map(choice => choice.value);
    const selectedModels = modelChoices().filter(model => model.checked && !model.matches(":disabled")).map(model => model.value);
    if (!fields.name.trim()) throw new Error("Enter a batch name.");
    if (!codebases.length) throw new Error("Select at least one codebase.");
    if (!selectedModels.length) throw new Error("Select at least one model.");
    const batch = await api("/api/batches", {
      name: fields.name.trim(), input_id: Number(fields.input_id), advertiser: fields.advertiser,
      agent: fields.agent, workers: Number(fields.workers), sample_size: Number(fields.sample_size), codebases, models: selectedModels,
      auth_mode: fields.auth_mode, api_key: fields.api_key, confirm_api_cost: fields.confirm_api_cost === "on",
    });
    location.hash = batchHref(batch.id);
    const count = batch.run_ids.length;
    notice(count === 1 ? "1 test run queued." : `${count} test runs queued.`);
  }, { runPicker: true });
  const choices = [...$("#editor-fields").querySelectorAll('[name="codebase"]')];
  const modelFields = $("#run-model-choices");
  const modelChoices = () => [...modelFields.querySelectorAll('[name="model"]')];
  const form = $("#editor-form").elements;
  const agentSelect = form.namedItem("agent");
  const authSelect = form.namedItem("auth_mode");
  const apiKey = form.namedItem("api_key");
  const confirmation = form.namedItem("confirm_api_cost");
  const cliOption = authSelect.querySelector('[value="cli"]');
  const cliStatus = $("#run-cli-status");
  const loginButton = $("#check-harness-login");
  let credentials = {};
  let checking = false;
  function updateCredentials() {
    const agent = agents[agentSelect.value];
    const isPi = agentSelect.value === "PI";
    const available = credentials[agentSelect.value] || {};
    const usingKey = authSelect.value === "api_key";
    $("#run-cli-auth").hidden = usingKey;
    $("#run-api-auth").hidden = !usingKey;
    cliStatus.textContent = checking ? "Checking CLI login…" : available.cli ? "CLI login detected." :
      `Run \`${agent.login}\` on the machine running Gravity, then check login.`;
    $("#run-api-label").textContent = `${agent.provider} API key`;
    $("#run-openrouter-key").hidden = !isPi;
    $("#run-api-status").textContent = available.api_key ?
      "Leave blank to use the key configured on the app server." : "Enter a key to enable the models for this batch.";
    apiKey.disabled = !usingKey;
    apiKey.required = usingKey && !available.api_key;
    confirmation.disabled = !usingKey;
    confirmation.required = usingKey;
    const ready = usingKey ? Boolean(apiKey.value.trim() || available.api_key) : Boolean(available.cli) && !checking;
    const fieldset = modelFields.closest("fieldset");
    fieldset.disabled = !ready;
    if (!ready) modelChoices().forEach(model => { model.checked = false; });
  }
  function updateAgent() {
    const agent = agents[agentSelect.value];
    cliOption.disabled = !agent.login;
    if (!agent.login) authSelect.value = "api_key";
    modelFields.innerHTML = agent.models.map(([id, label]) =>
      `<label><input name="model" type="checkbox" value="${escape(id)}"> ${escape(label)}</label>`).join("");
  }
  const filterControls = [...$("#editor-fields").querySelectorAll("[data-run-filter]")];
  const search = $("#run-search");
  const searchable = bases.map((base, index) =>
    [base.name, base.architecture, ...facets[index].flat()].join(" ").toLowerCase());
  function updatePicker() {
    const terms = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let matches = 0;
    let hiddenSelections = 0;
    choices.forEach((choice, index) => {
      const visible = filterControls.every(({ value }, facetIndex) =>
        !value || facets[index][facetIndex].some(label => label.toLowerCase() === value)) &&
        terms.every(term => searchable[index].includes(term));
      choice.parentElement.hidden = !visible;
      if (visible) matches++;
      else if (choice.checked) hiddenSelections++;
    });
    const count = choices.filter(choice => choice.checked).length;
    $("#run-matches").textContent = `${matches} of ${choices.length} shown${hiddenSelections ? ` · ${hiddenSelections} selected outside filters` : ""}`;
    $("#run-empty").hidden = matches > 0;
    $("#run-select").disabled = matches === 0;
    $("#run-clear").disabled = count === 0;
    const modelCount = modelChoices().filter(model => model.checked).length;
    const samples = Number($("#editor-form").elements.sample_size.value);
    const total = count * modelCount * samples;
    $("#run-total").textContent = `${count} codebase${count === 1 ? "" : "s"} selected · ${modelCount} model${modelCount === 1 ? "" : "s"} · ${total} test run${total === 1 ? "" : "s"}`;
  }
  const editorFields = $("#editor-fields");
  editorFields.oninput = event => {
    if (event.target === agentSelect || event.target === authSelect || event.target === apiKey) {
      if (event.target === agentSelect) updateAgent();
      if (event.target !== apiKey) apiKey.value = "";
      confirmation.checked = false;
      updateCredentials();
    }
    updatePicker();
  };
  async function checkLogin() {
    checking = true;
    loginButton.disabled = true;
    updateCredentials();
    updatePicker();
    try {
      credentials = await api("/api/harness-credentials");
    } catch (error) {
      notice(error.message, true);
    } finally {
      if (modelFields.isConnected && $("#editor").open) {
        checking = false;
        loginButton.disabled = false;
        updateCredentials();
        updatePicker();
      }
    }
  }
  loginButton.onclick = checkLogin;
  updateAgent();
  checkLogin();
  for (const [id, checked] of [["models-all", true], ["models-clear", false]]) {
    document.getElementById(id).onclick = () => {
      modelChoices().forEach(model => { model.checked = checked; });
      updatePicker();
    };
  }
  $("#run-select").onclick = () => {
    choices.filter(choice => !choice.parentElement.hidden).forEach(choice => { choice.checked = true; });
    updatePicker();
  };
  $("#run-clear").onclick = () => {
    choices.forEach(choice => { choice.checked = false; });
    updatePicker();
  };
  $("#run-reset").onclick = () => {
    search.value = "";
    filterControls.forEach(control => { control.value = ""; });
    updatePicker();
  };
  updatePicker();
}

$("#editor-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const fields = Object.fromEntries(new FormData(event.currentTarget));
  const submit = $("#editor-submit");
  submit.disabled = true;
  $("#editor-error").hidden = true;
  try {
    await submitEditor(fields);
    $("#editor").close();
    await refresh();
  } catch (error) {
    $("#editor-error").textContent = error.message;
    $("#editor-error").hidden = false;
  } finally {
    submit.disabled = false;
  }
});

$("#editor").addEventListener("close", () => {
  const password = $("#editor-fields input[name=api_key]");
  if (password) password.value = "";
});

document.addEventListener("change", (event) => {
  const progressField = event.target.dataset.progressField;
  if (progressField) {
    const selected = progressSelection[progressField];
    if (event.target.checked) selected.add(event.target.value);
    else selected.delete(event.target.value);
    render();
  }
  if (event.target.id === "progress-metric") {
    progressSelection.metric = event.target.value;
    render();
  }
  const catalogueField = event.target.dataset.catalogueFilter;
  if (catalogueField) {
    catalogueSelection[catalogueField] = event.target.value;
    render();
    document.getElementById(event.target.id)?.focus({ preventScroll: true });
  }
  if (event.target.id === "discovery-group") {
    discoveryGroup = event.target.value;
    render();
    $("#discovery-group")?.focus({ preventScroll: true });
  }
  if (event.target.id === "score-filter") {
    state.promptFilter = event.target.value;
    render();
  }
});

document.addEventListener("click", (event) => {
  const element = event.target.closest("[data-action]");
  if (!element) return;
  const { action, id } = element.dataset;
  if (action === "cycle") {
    const select = element.parentElement.querySelector("select");
    select.selectedIndex = (select.selectedIndex + Number(id) + select.length) % select.length;
    select.dispatchEvent(new Event("change", {bubbles:true}));
  }
  if (action === "new-input") editInput(id);
  if (action === "new-batch") startBatch();
  if (action === "batch-input") startBatch(id);
  if (action === "view-prompt") viewPrompt(id);
  if (action === "batch-codebase") startBatch(undefined, id);
  if (action === "close-dialog") $("#editor").close();
  if (action === "delete-run" || action === "cancel-delete") {
    confirmingRun = action === "delete-run" ? id : null;
    render();
    const next = confirmingRun ? "cancel-delete" : "delete-run";
    document.querySelector(`[data-action="${next}"][data-id="${id}"]`)?.focus({ preventScroll: true });
  }
  if (action === "confirm-delete") deleteRun(id);
  if (action === "check-investigator") refresh();
  if (action === "investigate") {
    const previous = state.detail?.investigation?.model;
    const options = [["", "CLI default"], ...codexModels];
    showEditor("Investigate session errors", `
      <label>Model<select name="model" autofocus>${selectOptions(options, previous)}</select></label>
      <p class="muted small">Send this run’s recorded evidence to Codex using your CLI login.</p>
    `, "Start investigation", async fields => {
      await api(`/api/runs/${encodeURIComponent(id)}/investigate`, fields);
    });
  }
  if (action === "evaluate") {
    showEditor("Evaluate test run", '<p>Send this run’s transcript, diff, and exit details to Jev.</p>', "Start evaluation", async () => {
      await api(`/api/runs/${encodeURIComponent(id)}/evaluate`, {});
      notice("Evaluation queued.");
    });
  }
  if (action === "rerun-batch" || action === "retry-run" || action === "retry-failed") {
    const failedOnly = action === "retry-failed";
    const retry = action === "retry-run";
    const runs = state.runs.filter(run => String(retry ? run.id : run.batch_id) === id &&
      (!failedOnly || run.status === "failed"));
    const agent = runs[0]?.agent;
    if (!agent) return;
    const authOptions = agent === "PI" ? [["api_key", "API key"]] : [["cli", "CLI login"], ["api_key", "API key"]];
    const title = retry ? "Retry run" : failedOnly ? "Retry failed runs" : "Rerun batch";
    showEditor(title, `
      <p>${retry || failedOnly ? "Replace" : "Rerun"} ${runs.length} ${retry || failedOnly ? "failed " : ""}test ${runs.length === 1 ? "run" : "runs"} using the saved settings.</p>
      ${retry ? "" : '<label>Parallel workers<input name="workers" type="number" min="1" max="100" required value="10"></label>'}
      <label>Credentials<select name="auth_mode">${selectOptions(authOptions)}</select></label>
      <div id="rerun-api-auth">
        <label>API key<input name="api_key" type="password" autocomplete="off" maxlength="512" spellcheck="false"></label>
        <p class="muted small">Leave blank to use the server’s configured API key.</p>
        <label class="credential-confirmation"><input name="confirm_api_cost" type="checkbox"> I agree to use the paid API for this batch.</label>
      </div>
    `, title, async fields => {
      if (retry) {
        const attempt = await api(`/api/runs/${encodeURIComponent(id)}/retry`, {
          ...fields, confirm_api_cost: fields.confirm_api_cost === "on",
        });
        location.hash = `#runs/${attempt.id}`;
        notice("Retry queued.");
        return;
      }
      const batch = await api(`/api/batches/${encodeURIComponent(id)}/${failedOnly ? "retry-failed" : "rerun"}`, {
        ...fields, workers: Number(fields.workers), confirm_api_cost: fields.confirm_api_cost === "on",
      });
      location.hash = batchHref(batch.id);
      notice(`Queued ${batch.run_ids.length} test runs.`);
    });
    const auth = $("#editor-fields").querySelector('[name="auth_mode"]');
    const updateAuth = () => { $("#rerun-api-auth").hidden = auth.value !== "api_key"; };
    auth.addEventListener("change", updateAuth);
    updateAuth();
  }
  if (action === "evaluate-batch") {
    const runs = state.runs.filter(run => String(run.batch_id ?? legacyBatch.id) === id);
    const ready = runs.filter(run => run.status === "ready").length;
    const complete = runs.filter(run => run.status === "complete").length;
    showEditor("Evaluate test batch", `<p>Send ${ready} ready and ${complete} previously evaluated runs to Jev. Successful re-evaluations replace the saved scores.</p>`, "Queue evaluations", async () => {
      const { run_ids } = await api(`/api/batches/${encodeURIComponent(id)}/evaluate`, {});
      const count = run_ids.length;
      notice(count ? `Queued ${count} ${count === 1 ? "evaluation" : "evaluations"}.` : "No runs are available for evaluation.");
    });
  }
});

window.addEventListener("hashchange", () => {
  confirmingRun = null;
  const { page, id } = route();
  if (page !== "progress") state.progressRuns = null;
  if (page !== "batches" || !id || id === legacyBatch.id || state.batches.some(batch => String(batch.id) === id)) render();
  refresh();
});

render();
refresh();
setInterval(() => {
  if (state.detail?.investigation?.status === "running" || state.runs.some(run => activeStatuses.has(run.status))) refresh();
}, 3000);
