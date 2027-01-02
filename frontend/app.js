const $ = id => document.getElementById(id);
const esc = text => String(text ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
let projectId = localStorage.veriforgeProject || "", taskId = "", editor, currentTask = null, shownEvents = 0;

function splitPatch(patch) {
  const original = [], modified = [];
  for (const line of (patch || "").split("\n")) {
    if (line.startsWith("diff --git") || line.startsWith("index ") || line.startsWith("new file") || line.startsWith("deleted file")) {
      original.push(line); modified.push(line);
    } else if (line.startsWith("--- ") || line.startsWith("+++ ")) {
      (line.startsWith("---") ? original : modified).push(line);
    } else if (line.startsWith("-")) original.push(line.slice(1));
    else if (line.startsWith("+")) modified.push(line.slice(1));
    else { original.push(line.replace(/^ /, "")); modified.push(line.replace(/^ /, "")); }
  }
  return {original: original.join("\n"), modified: modified.join("\n")};
}

function setPatch(patch) {
  $("diffState").textContent = patch ? "Original → modified" : "No patch yet";
  if (!editor) { $("editor").innerHTML = `<pre style="padding:16px;overflow:auto">${esc(patch || "No patch yet")}</pre>`; return; }
  const parts = splitPatch(patch);
  const old = editor.getModel();
  editor.setModel({
    original: monaco.editor.createModel(parts.original, "python"),
    modified: monaco.editor.createModel(parts.modified, "python"),
  });
  if (old) { old.original.dispose(); old.modified.dispose(); }
}

if (window.require) {
  require.config({ paths: { vs: "https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs" } });
  require(["vs/editor/editor.main"], () => {
    editor = monaco.editor.createDiffEditor($("editor"), { theme: "vs", automaticLayout: true, readOnly: true, renderSideBySide: true });
    setPatch(currentTask?.patch || "");
  });
} else setPatch("");

function event(title, detail) {
  $("events").insertAdjacentHTML("beforeend", `<div class="event"><i>✓</i><div><strong>${title}</strong><small>${detail}</small></div></div>`);
}
async function api(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
async function ensureProject() {
  if (projectId) return projectId;
  const projects = await api("/api/projects").catch(() => []);
  if (projects.length) projectId = projects[0].id;
  else {
    const project = await api("/api/projects", { method: "POST", body: JSON.stringify({ name: "demo-project", source: "local", location: "/app/examples/demo_project" }) });
    projectId = project.id;
  }
  localStorage.veriforgeProject = projectId; return projectId;
}
function renderTask(task) {
  currentTask = task; taskId = task.id;
  const events = task.events || [];
  events.slice(shownEvents).forEach(item => event(item.kind, item.message));
  shownEvents = events.length;
  $("timeline").innerHTML = events.length
    ? events.slice(-5).map(item => `<p><i></i>${esc(item.kind)}: ${esc(item.message)}</p>`).join("")
    : "<p><i></i>No activity yet</p>";
  if (task.patch) setPatch(task.patch);
  $("status").textContent = task.status.replaceAll("_", " ");
  const checks = task.verification?.checks || [];
  const passed = checks.filter(c => c.status === "passed").length;
  $("verifyState").textContent = !checks.length ? "Not run"
    : task.verification.passed ? "All checks passed" : "Checks failed";
  $("score").textContent = checks.length ? `${Math.round(100 * passed / checks.length)}%` : "—";
  $("checks").innerHTML = checks.length
    ? checks.map(c => `<li>${c.status === "passed" ? "✓" : "✗"} ${esc(c.command.join(" "))} — ${esc(c.status)}</li>`).join("")
      + `<li>${task.verification.secret_found ? "✗" : "✓"} Secret scan</li>`
      + `<li>${(task.verification.changed_tests || []).length ? "✗" : "✓"} Test integrity</li>`
    : "<li>No task run yet</li>";
  $("lastRun").textContent = task.status.replaceAll("_", " ");
  $("lastRunDetail").textContent = `Attempts: ${task.attempts}${task.risky ? " · risky patch" : ""}`;
}

async function pollTask(id) {
  for (let i = 0; i < 150; i++) {
    const task = await api(`/api/tasks/${id}`);
    renderTask(task);
    if (!["queued", "running"].includes(task.status)) return task;
    await new Promise(resolve => setTimeout(resolve, 2000));
  }
  throw new Error("Task is still running; check the Tasks view.");
}

const SLASH = {"/fix": "Fix this issue: ", "/test": "Add or repair tests for: ", "/verify": "Verify and fix: "};
$("composer").addEventListener("submit", async e => {
  e.preventDefault();
  let prompt = $("prompt").value.trim(); if (!prompt) return;
  const cmd = Object.keys(SLASH).find(c => prompt.startsWith(c + " "));
  if (prompt === "/memory" || prompt === "/runs") { showView(prompt.slice(1)); return; }
  if (cmd) prompt = SLASH[cmd] + prompt.slice(cmd.length).trim();
  shownEvents = 0; $("events").innerHTML = "";
  $("status").textContent = "Queued…"; $("verifyState").textContent = "Running"; $("score").textContent = "—";
  event("Task received", prompt);
  try {
    const task = await api("/api/tasks", { method: "POST", body: JSON.stringify({ project_id: await ensureProject(), prompt }) });
    $("taskCount").textContent = Number($("taskCount").textContent) + 1;
    renderTask(task);
    if (["queued", "running"].includes(task.status)) await pollTask(task.id);
  } catch (error) {
    event("Error", `Backend unavailable or task failed: ${error.message}`);
    $("status").textContent = "Error"; $("verifyState").textContent = "Not run"; $("score").textContent = "—";
  }
});
document.querySelectorAll(".slash").forEach(btn => btn.onclick = () => { $("prompt").value = btn.dataset.cmd; $("prompt").focus(); });
$("newTask").onclick = () => { $("prompt").value = ""; $("prompt").focus(); };
$("approve").onclick = async () => {
  if (!taskId) { event("Approve", "Run a task first."); return; }
  let confirmRisk = false;
  if (currentTask?.risky) {
    confirmRisk = window.confirm("This patch was flagged risky. Apply it anyway?");
    if (!confirmRisk) { event("Approve", "Cancelled — risky patch not applied."); return; }
  }
  try {
    const task = await api(`/api/tasks/${taskId}/approve`, { method: "POST", body: JSON.stringify({ confirm: confirmRisk }) });
    renderTask(task);
    event("Approve", task.status === "applied" ? "Patch applied." : `Apply result: ${task.status}`);
  } catch (error) { event("Approve failed", error.message); }
};
$("downloadPatch").onclick = () => { if (taskId) location.href = `/api/tasks/${taskId}/patch`; };
$("reportBtn").onclick = async () => alert(taskId ? JSON.stringify(await api(`/api/tasks/${taskId}/report`), null, 2) : "Run a task first.");
$("uploadBtn").onclick = () => $("zipInput").click();
$("zipInput").onchange = async e => {
  const form = new FormData(); form.append("name", e.target.files[0].name.replace(".zip", "")); form.append("file", e.target.files[0]);
  const project = await fetch("/api/projects/upload", { method: "POST", body: form }).then(r => r.json());
  projectId = project.id; localStorage.veriforgeProject = projectId; $("projectName").textContent = project.name; event("Project uploaded", project.name);
};
$("githubBtn").onclick = async () => {
  const locationUrl = prompt("GitHub repository URL"); if (!locationUrl) return;
  const project = await api("/api/projects", { method: "POST", body: JSON.stringify({ name: locationUrl.split("/").pop(), source: "github", location: locationUrl }) });
  projectId = project.id; $("projectName").textContent = project.name; event("Repository cloned", locationUrl);
};


function showPanel(title, detail, items = []) {
  $("headline").textContent = title; $("subhead").textContent = detail;
  $("events").innerHTML = items.length ? items.map(([a,b]) => `<div class="event"><i>✓</i><div><strong>${esc(a)}</strong><small>${esc(b)}</small></div></div>`).join("")
    : `<div class="event"><i>i</i><div><strong>Nothing here yet</strong><small>${esc(detail)}</small></div></div>`;
}
async function showView(view) {
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("active", a.dataset.view === view));
  if (view === "agents") return showPanel("Forge code. Verify everything.", "Explore → plan → reproduce → patch → verify → repair → approve.", [["Veriforge Agent", $("status").textContent]]);
  if (view === "prs") return showPanel("Pull requests", "GitHub PR creation is not implemented. Download the patch and open a PR manually.", []);
  if (view === "settings") {
    const health = await api("/api/health").catch(() => ({}));
    return showPanel("Settings", "Model is configured in .env.", [["Mode", health.mock_mode ? "Mock mode — add GEMINI_API_KEY" : "Gemini connected"], ["Model", "gemini-3.8-flash (LLM_STRONG_MODEL)"]]);
  }
  const [tasks, projects] = await Promise.all([api("/api/tasks").catch(() => []), api("/api/projects").catch(() => [])]);
  $("taskCount").textContent = tasks.length;
  if (view === "tasks" || view === "runs") return showPanel(view === "tasks" ? "Tasks" : "Runs", `${tasks.length} task(s) created.`, tasks.map(t => [t.prompt, `${t.status} · attempts ${t.attempts}`]));
  if (view === "projects") return showPanel("Projects", `${projects.length} project(s) added.`, projects.map(p => [p.name, p.source]));
  if (view === "verification") return showPanel("Verification", "Proof before approval.", tasks.map(t => [t.prompt, t.verification?.passed ? "All checks passed" : t.status]));
  if (view === "memory") {
    const id = projectId || projects[0]?.id, memories = id ? await api(`/api/memory/${id}`).catch(() => []) : [];
    return showPanel("Memory", "Saved project preferences and outcomes.", memories.map(m => [m.kind, m.text]));
  }
}
document.querySelectorAll("nav a").forEach(a => a.onclick = () => showView(a.dataset.view));
api("/api/tasks").then(tasks => $("taskCount").textContent = tasks.length).catch(() => {});
api("/api/health").then(health => {
  $("backendState").textContent = "● Backend connected";
  $("modeCard").textContent = health.mock_mode ? "Mock mode — add GEMINI_API_KEY in .env" : "Gemini connected";
}).catch(() => { $("backendState").textContent = "● Backend unavailable"; $("modeCard").textContent = "Backend unavailable"; });
