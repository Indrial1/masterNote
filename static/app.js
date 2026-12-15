"use strict";
const $ = (s, el = document) => el.querySelector(s);
const GRADES = [1.0, 1.3, 1.7, 2.0, 2.3, 2.7, 3.0, 3.3, 3.7, 4.0, 5.0];
let state = null;      // { settings, areas, courses }
let editing = null;    // id of course/area being edited

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const f1 = (x) => (x == null ? "–" : x.toFixed(1));
const f2 = (x) => (x == null ? "–" : x.toFixed(2));
const cp = (x) => (Math.round(x * 10) / 10).toString();

async function api(method, path, body) {
  const res = await fetch("/api" + path, {
    method, headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined, credentials: "same-origin",
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== "/login") { showAuth(); throw new Error(data.error || "Not logged in"); }
  if (!res.ok) throw new Error(data.error || "Request failed");
  return data;
}

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 2600);
}

/* ---------------- auth ---------------- */
let authMode = "login";
async function showAuth() {
  $("#app").hidden = true; $("#auth").hidden = false;
  try {
    const cfg = await (await fetch("/api/config")).json();
    $("#regTab").hidden = !cfg.registration;
    $("#authForm").dataset.invite = cfg.invite ? "1" : "";
  } catch (e) { /* ignore */ }
  setAuthMode("login");
}
function setAuthMode(m) {
  authMode = m;
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.mode === m));
  $("#authSubmit").textContent = m === "login" ? "Log in" : "Create account";
  $("#inviteRow").hidden = !(m === "register" && $("#authForm").dataset.invite);
  $("#authForm").password.autocomplete = m === "login" ? "current-password" : "new-password";
  $("#authError").textContent = "";
}
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => setAuthMode(t.dataset.mode)));
$("#authForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await api("POST", authMode === "login" ? "/login" : "/register",
      { username: f.username.value, password: f.password.value, invite: f.invite.value });
    f.password.value = "";
    start();
  } catch (err) { $("#authError").textContent = err.message; }
});

/* ---------------- main ---------------- */
async function start() {
  try {
    const me = await api("GET", "/me");
    state = await api("GET", "/data");
    $("#whoami").textContent = me.username;
    $("#auth").hidden = true; $("#app").hidden = false;
    render();
  } catch (e) { /* showAuth already called on 401 */ }
}

function setState(d) { state = d; render(); }

function render() {
  const s = state.settings;
  const r = MNCalc.compute(state);
  const t = r.total;
  $("#programName").textContent = s.program || "masterNote";
  document.title = (s.program || "masterNote") + " · masterNote";

  // hero
  $("#finalGrade").textContent = f1(r.final);
  $("#gradeDetail").innerHTML = t.current == null
    ? "No graded courses yet"
    : `${MNCalc.label(r.final)} · exact ${t.current.toFixed(3)}<br>${cp(t.gradedDoneCredits)} graded CP`;
  $("#earned").textContent = cp(t.earned);
  $("#totalCp").textContent = cp(r.totalCredits);
  const pct = (x) => Math.max(0, Math.min(100, (x / r.totalCredits) * 100)) + "%";
  const gradedEarned = t.earned - t.earnedUngraded;
  $("#bar").innerHTML = `<div class="graded" style="width:${pct(gradedEarned)}"></div>` +
    `<div class="ungraded" style="width:${pct(t.earnedUngraded)}"></div>` +
    `<div class="planned" style="width:${pct(t.plannedCredits)}"></div>`;
  const missing = Math.max(0, r.totalCredits - t.earned - t.plannedCredits);
  $("#stats").innerHTML = [
    [cp(Math.max(0, r.totalCredits - t.earned)), "CP still open"],
    [cp(t.earnedUngraded), "CP credits-only"],
    [r.finalProjected != null && t.projectedCredits > t.gradedDoneCredits ? f1(r.finalProjected) : "–", "with expected grades"],
  ].map(([b, l]) => `<div class="stat"><b>${b}</b><span>${l}</span></div>`).join("") +
    (missing > 0 ? `<div class="stat" style="grid-column:1/-1"><span>${cp(missing)} CP not planned yet — add courses to reach ${cp(r.totalCredits)} CP</span></div>` : "");

  // target
  const sel = $("#targetSel");
  if (sel.options.length === 1) {
    for (let g = 10; g <= 40; g++) sel.add(new Option((g / 10).toFixed(1), (g / 10).toFixed(1)));
  }
  sel.value = s.target != null ? Number(s.target).toFixed(1) : "";
  const nt = $("#neededText"); nt.className = "needed";
  const n = r.needed;
  if (s.target == null) {
    nt.classList.add("muted");
    nt.textContent = "Pick a target to see the average you need in your remaining graded courses.";
  } else if (!n) {
    nt.classList.add("muted");
    nt.textContent = "No open graded courses. Add planned graded courses (e.g. the thesis) to see what you need.";
  } else if (n.state === "impossible") {
    nt.classList.add("bad");
    nt.innerHTML = `A final ${Number(s.target).toFixed(1)} isn't reachable anymore, even with 1.0 in the remaining ${cp(n.openCredits)} graded CP.`;
  } else if (n.state === "safe") {
    nt.classList.add("good");
    nt.innerHTML = `You're safe: even 4.0 in the remaining ${cp(n.openCredits)} graded CP keeps you at ${Number(s.target).toFixed(1)} or better.`;
  } else {
    nt.innerHTML = `You need an average ${n.strict ? "better than" : "of at most"} <b>${n.value.toFixed(2)}</b> in your remaining <b>${cp(n.openCredits)}</b> graded CP.`;
  }

  // areas
  const box = $("#areas");
  if (!state.areas.length) {
    box.innerHTML = `<div class="card empty">No areas yet. Add an area (e.g. "Core modules", "Minor", "Master thesis"), or import a JSON file from the menu.</div>`;
    return;
  }
  box.innerHTML = r.areas.map((a, i) => {
    const as = a.summary;
    const courses = state.courses.filter((c) => c.area_id === a.id);
    const req = a.required_credits;
    const bar = req ? `<div class="mini-bar">
        <div class="graded" style="width:${Math.min(100, ((as.earned - as.earnedUngraded) / req) * 100)}%"></div>
        <div class="ungraded" style="width:${Math.min(100, (as.earnedUngraded / req) * 100)}%"></div>
        <div class="planned" style="width:${Math.min(100, (as.plannedCredits / req) * 100)}%"></div></div>` : "";
    const rows = courses.map((c) => {
      let chip, gradeCell;
      const failed = c.graded && c.grade != null && c.grade > 4;
      if (c.status === "planned") chip = `<span class="chip planned">planned</span>`;
      else if (failed) chip = `<span class="chip fail">failed</span>`;
      else if (!c.graded) chip = `<span class="chip co">credits only</span>`;
      else chip = `<span class="chip done">done</span>`;
      if (!c.graded) gradeCell = `<span class="muted">—</span>`;
      else if (c.grade == null) gradeCell = `<span class="muted">open</span>`;
      else gradeCell = c.status === "planned" ? `<span class="exp" title="expected">~${c.grade.toFixed(1)}</span>` : c.grade.toFixed(1);
      return `<tr class="course" data-id="${c.id}">
        <td class="sem col-sem">${esc(c.semester)}</td>
        <td>${esc(c.name)}${c.note ? `<div class="sub">${esc(c.note)}</div>` : ""}</td>
        <td class="col-exam muted">${esc(c.exam)}</td>
        <td>${chip}</td>
        <td class="num">${cp(c.credits)}</td>
        <td class="num">${gradeCell}</td></tr>`;
    }).join("");
    return `<section class="card area" data-id="${a.id}">
      <div class="area-head">
        <h2 data-edit-area="${a.id}" title="Edit area">${esc(a.name)}</h2>
        <div class="area-meta">
          <span><b>${cp(as.earned)}</b>${req ? " / " + cp(req) : ""} CP</span>
          <span>Ø <b>${as.current == null ? "–" : as.current.toFixed(2)}</b></span>
        </div>
      </div>
      ${bar}
      ${courses.length ? `<table><thead><tr><th class="col-sem">Sem</th><th>Course</th><th class="col-exam">Exam</th><th>Status</th><th class="num">CP</th><th class="num">Grade</th></tr></thead><tbody>${rows}</tbody></table>`
        : `<div class="empty">No courses yet.</div>`}
      <div class="area-foot">
        <button class="btn small" data-add-course="${a.id}">+ Add course</button>
        <span>
          ${i > 0 ? `<button class="btn small" data-move="${a.id}" data-dir="-1" title="Move up">↑</button>` : ""}
          ${i < r.areas.length - 1 ? `<button class="btn small" data-move="${a.id}" data-dir="1" title="Move down">↓</button>` : ""}
        </span>
      </div>
    </section>`;
  }).join("");
}

$("#targetSel").addEventListener("change", async (e) => {
  setState(await api("PUT", "/settings", { target: e.target.value || null }));
});

$("#areas").addEventListener("click", async (e) => {
  const row = e.target.closest("tr.course");
  if (row) return openCourse(Number(row.dataset.id));
  const add = e.target.closest("[data-add-course]");
  if (add) return openCourse(null, Number(add.dataset.addCourse));
  const ed = e.target.closest("[data-edit-area]");
  if (ed) return openArea(Number(ed.dataset.editArea));
  const mv = e.target.closest("[data-move]");
  if (mv) setState(await api("PUT", "/areas/" + mv.dataset.move, { move: Number(mv.dataset.dir) }));
});
$("#addArea").addEventListener("click", () => openArea(null));

/* ---------------- course dialog ---------------- */
const cf = $("#courseForm");
function fillGradeOptions(planned) {
  const cur = cf.grade.value;
  cf.grade.innerHTML = `<option value="">${planned ? "no estimate" : "not graded yet"}</option>` +
    GRADES.map((g) => `<option value="${g.toFixed(1)}">${g.toFixed(1)}${g === 5 ? " (failed)" : ""}</option>`).join("");
  cf.grade.value = cur;
  $("#gradeHint").textContent = planned ? "(expected — for the what-if projection)" : "";
}
function syncCourseForm() {
  $("#gradeRow").hidden = !cf.graded.checked;
  fillGradeOptions(cf.status.value === "planned");
}
cf.graded.addEventListener("change", syncCourseForm);
cf.status.addEventListener("change", syncCourseForm);

function openCourse(id, areaId) {
  editing = id;
  const c = id ? state.courses.find((x) => x.id === id) : null;
  cf.reset();
  cf.area_id.innerHTML = state.areas.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("");
  $("#courseTitle").textContent = c ? "Edit course" : "Add course";
  $("#courseDelete").hidden = !c;
  $("#courseError").textContent = "";
  cf.name.value = c ? c.name : "";
  cf.semester.value = c ? c.semester : "";
  cf.credits.value = c ? c.credits : 5;
  cf.status.value = c ? c.status : "done";
  cf.area_id.value = c ? c.area_id : areaId;
  cf.graded.checked = c ? c.graded : true;
  cf.exam.value = c ? c.exam : "";
  cf.note.value = c ? c.note : "";
  syncCourseForm();
  cf.grade.value = c && c.grade != null ? c.grade.toFixed(1) : "";
  $("#courseDlg").showModal();
  if (!c) cf.name.focus();
}
cf.addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {
    name: cf.name.value, semester: cf.semester.value, credits: cf.credits.value, status: cf.status.value,
    area_id: Number(cf.area_id.value), graded: cf.graded.checked, grade: cf.graded.checked ? cf.grade.value || null : null,
    exam: cf.exam.value, note: cf.note.value,
  };
  try {
    setState(await api(editing ? "PUT" : "POST", editing ? "/courses/" + editing : "/courses", body));
    $("#courseDlg").close();
  } catch (err) { $("#courseError").textContent = err.message; }
});
$("#courseDelete").addEventListener("click", async () => {
  if (!confirm("Delete this course?")) return;
  setState(await api("DELETE", "/courses/" + editing));
  $("#courseDlg").close();
});

/* ---------------- area dialog ---------------- */
const af = $("#areaForm");
function openArea(id) {
  editing = id;
  const a = id ? state.areas.find((x) => x.id === id) : null;
  af.reset();
  $("#areaTitle").textContent = a ? "Edit area" : "Add area";
  $("#areaDelete").hidden = !a;
  $("#areaError").textContent = "";
  af.name.value = a ? a.name : "";
  af.required_credits.value = a && a.required_credits != null ? a.required_credits : "";
  $("#areaDlg").showModal();
}
af.addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = { name: af.name.value, required_credits: af.required_credits.value || null };
  try {
    setState(await api(editing ? "PUT" : "POST", editing ? "/areas/" + editing : "/areas", body));
    $("#areaDlg").close();
  } catch (err) { $("#areaError").textContent = err.message; }
});
$("#areaDelete").addEventListener("click", async () => {
  const n = state.courses.filter((c) => c.area_id === editing).length;
  if (!confirm(n ? `Delete this area and its ${n} course(s)?` : "Delete this area?")) return;
  setState(await api("DELETE", "/areas/" + editing));
  $("#areaDlg").close();
});

/* ---------------- menu ---------------- */
$("#menuBtn").addEventListener("click", (e) => { e.stopPropagation(); $("#menu").hidden = !$("#menu").hidden; });
document.addEventListener("click", () => ($("#menu").hidden = true));
$("#menu").addEventListener("click", async (e) => {
  const act = e.target.dataset.act;
  $("#menu").hidden = true;
  if (act === "settings") {
    const sf = $("#settingsForm"), s = state.settings;
    sf.program.value = s.program; sf.total_credits.value = s.total_credits; sf.truncate.checked = s.truncate;
    $("#settingsError").textContent = "";
    $("#settingsDlg").showModal();
  } else if (act === "export") {
    window.location = "/api/export";
  } else if (act === "import") {
    $("#importFile").value = ""; $("#importFile").click();
  } else if (act === "password") {
    $("#pwForm").reset(); $("#pwError").textContent = ""; $("#pwDlg").showModal();
  } else if (act === "logout") {
    await api("POST", "/logout"); state = null; showAuth();
  }
});
$("#settingsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    setState(await api("PUT", "/settings", { program: f.program.value, total_credits: f.total_credits.value, truncate: f.truncate.checked }));
    $("#settingsDlg").close();
  } catch (err) { $("#settingsError").textContent = err.message; }
});
$("#pwForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("POST", "/password", { old: e.target.old.value, new: e.target.new.value });
    $("#pwDlg").close(); toast("Password changed");
  } catch (err) { $("#pwError").textContent = err.message; }
});
$("#importFile").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  if ((state.areas.length || state.courses.length) && !confirm("Importing replaces all your current areas and courses. Continue?")) return;
  try {
    setState(await api("POST", "/import", JSON.parse(await file.text())));
    toast("Imported");
  } catch (err) { alert("Import failed: " + err.message); }
});
document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

start();
