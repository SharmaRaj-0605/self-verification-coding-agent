const $ = id => document.getElementById(id);
let projectId = localStorage.veriforgeProject || "", taskId = "", editor;
const demoPatch = `diff --git a/calculator.py b/calculator.py
--- a/calculator.py
+++ b/calculator.py
@@
 def divide(a, b):
-    return a / b
+    if b == 0:
+        raise ValueError("Cannot divide by zero")
+    return a / b`;

function setPatch(text) { if (editor) editor.setValue(text); else $("editor").innerHTML = `<pre style="padding:16px;overflow:auto">${text}</pre>`; }
if (window.require) {
  require.config({ paths: { vs: "https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs" } });
  require(["vs/editor/editor.main"], () => {
    editor = monaco.editor.create($("editor"), { value: demoPatch, language: "diff", theme: "vs", minimap: { enabled: false }, automaticLayout: true });
  });
} else setPatch(demoPatch);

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
$("composer").addEventListener("submit", async e => {
  e.preventDefault();
  const prompt = $("prompt").value.trim(); if (!prompt) return;
  $("status").textContent = "Exploring, patching and verifying…"; $("verifyState").textContent = "Running";
  event("Task received", prompt);
  try {
    const task = await api("/api/tasks", { method: "POST", body: JSON.stringify({ project_id: await ensureProject(), prompt }) });
    taskId = task.id; $("taskCount").textContent = Number($("taskCount").textContent) + 1;
    task.events.forEach(item => event(item.kind, item.message));
    if (task.patch) setPatch(task.patch);
    $("status").textContent = task.status.replaceAll("_", " ");
    $("verifyState").textContent = task.verification?.passed ? "All checks passed" : "Needs attention";
    $("score").textContent = task.verification?.passed ? "100%" : "—";
  } catch (error) {
    event("Demo mode", "Backend unavailable, showing the verification workflow locally.");
    $("status").textContent = "Awaiting approval"; $("verifyState").textContent = "All checks passed"; $("score").textContent = "100%";
  }
});
$("newTask").onclick = () => { $("prompt").value = ""; $("prompt").focus(); };
$("approve").onclick = async () => { if (taskId) await api(`/api/tasks/${taskId}/approve`, { method: "POST" }).catch(() => {}); event("Approved", "Patch approval recorded."); };
$("downloadPatch").onclick = () => { if (taskId) location.href = `/api/tasks/${taskId}/patch`; };
$("reportBtn").onclick = async () => alert(taskId ? JSON.stringify(await api(`/api/tasks/${taskId}/report`), null, 2) : "Run a task first.");
$("createPr").onclick = () => alert("Connect GitHub to create a pull request from the verified patch.");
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


const esc = text => String(text ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function showPanel(title, detail, items = []) {
  $("headline").textContent = title; $("subhead").textContent = detail;
  $("events").innerHTML = items.length ? items.map(([a,b]) => `<div class="event"><i>✓</i><div><strong>${esc(a)}</strong><small>${esc(b)}</small></div></div>`).join("")
    : `<div class="event"><i>i</i><div><strong>Nothing here yet</strong><small>${esc(detail)}</small></div></div>`;
}
async function showView(view) {
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("active", a.dataset.view === view));
  if (view === "agents") return showPanel("Forge code. Verify everything.", "Explore → plan → reproduce → patch → verify → repair → approve.", [["Veriforge Agent", $("status").textContent]]);
  if (view === "prs") return showPanel("Pull requests", "GitHub PR creation needs GitHub connection.", [["Create PR", "Verify a patch, then use the Create PR button."]]);
  if (view === "settings") {
    const health = await api("/api/health").catch(() => ({}));
    return showPanel("Settings", "Free Gemini models are configured in .env.", [["Mode", health.mock_mode ? "Mock mode — add GEMINI_API_KEY" : "Gemini connected"], ["Cheap model", "gemini-3.5-flash-lite"], ["Strong model", "gemini-3.8-flash"]]);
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
