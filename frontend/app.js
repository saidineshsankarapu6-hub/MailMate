/* ---- MailMate frontend logic (plain JavaScript, no framework) ---- */

const CATS = {
  TODAY:    { label: "🔆 Today" },
  ALL:      { label: "All" },
  JOB:      { label: "Jobs" },
  LINKEDIN: { label: "LinkedIn" },
  EXAM:     { label: "Exams" },
  COURSE:   { label: "Courses" },
  GOVT:     { label: "Govt" },
  STUDY:    { label: "Study" },
};
const STATUS_LABEL = {
  APPLIED: "Applied", SHORTLISTED: "Shortlisted", ASSESSMENT: "Assessment",
  INTERVIEW: "Interview", OFFER: "Offer", REJECTED: "Rejected",
  REGISTRATION: "Registration", ADMIT_CARD: "Admit card", EXAM_SCHEDULE: "Exam schedule",
  RESULT: "Result", NOTIFICATION: "Notification", UPDATE: "Update",
  ASSIGNMENT: "Assignment", ENROLLED: "Enrolled", CERTIFICATE: "Certificate", EXAM: "Exam",
  OTHER: "Notification",
};

// Which LinkedIn statuses count as "jobs I applied / interviews".
const LINKEDIN_JOB_STATUSES = new Set(["APPLIED", "INTERVIEW", "ASSESSMENT", "OFFER", "REJECTED"]);

// Sidebar navigation (order + icon + label). `sep` draws a divider, `in` is the LinkedIn badge.
const NAV = [
  { key: "TODAY",    icon: "🔆",  label: "Today" },
  { key: "ALL",      icon: "📥",  label: "All Mail" },
  { sep: true },
  { key: "JOB",      icon: "💼",  label: "Jobs" },
  { key: "LINKEDIN", in: true,    label: "LinkedIn" },
  { key: "EXAM",     icon: "🎓",  label: "Competitive Exams" },
  { key: "COURSE",   icon: "📘",  label: "Online Courses" },
  { key: "GOVT",     icon: "🏛️",  label: "Govt Exams" },
  { key: "STUDY",    icon: "📚",  label: "Study" },
];

// Section header title + subtitle for each view.
const SECTION = {
  TODAY:    { title: "Today",              sub: "Emails that arrived today" },
  ALL:      { title: "All Mail",           sub: "Everything MailMate is tracking" },
  JOB:      { title: "Jobs",               sub: "Company jobs & internships" },
  LINKEDIN: { title: "LinkedIn",           sub: "Applications & other LinkedIn mail" },
  EXAM:     { title: "Competitive Exams",  sub: "GATE, CAT, JEE, GRE…" },
  COURSE:   { title: "Online Courses",     sub: "NPTEL, SWAYAM, Coursera, Udemy…" },
  GOVT:     { title: "Government Exams",    sub: "SSC, UPSC, IBPS, Railways…" },
  STUDY:    { title: "Study / Academic",   sub: "College & university mail" },
};

let activeCat = "ALL";
let searchText = "";

// Multi-select (delete) state.
let selectMode = false;
const selected = new Set();
let lpTimer = null;       // long-press timer
let lpFired = false;      // true right after a long-press, to swallow the click

const $ = (sel) => document.querySelector(sel);

// ---- helpers ----
async function api(path, options) {
  const res = await fetch("/api" + path, options);
  if (res.status === 401) {          // session expired or not logged in
    location.href = "/login";
    throw new Error("Not logged in");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Request failed");
  }
  return res.status === 204 ? null : res.json();
}
function showBanner(msg, kind = "info") {
  const b = $("#banner");
  b.textContent = msg;
  b.className = "banner " + kind;
}
function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
function syncAgeMinutes(lastSync) {
  // Minutes since the last sync (from /api/status), or null if unknown.
  if (!lastSync || !lastSync.started_at) return null;
  const t = new Date(lastSync.started_at.replace(" ", "T") + "Z");
  return isNaN(t) ? null : (Date.now() - t.getTime()) / 60000;
}
function fmtDateTime(sqlUtc) {
  // sqlUtc looks like "2026-11-27 16:27:33" (UTC). Show it in local time.
  const d = new Date(sqlUtc.replace(" ", "T") + "Z");
  if (isNaN(d)) return sqlUtc;
  return d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
function catClass(c) { return "c-" + c; }

// ---- initial load ----
async function init() {
  buildNav();
  $("#syncBtn").addEventListener("click", doSync);
  $("#search").addEventListener("input", debounce((e) => { searchText = e.target.value; loadItems(); }, 300));
  $("#modalClose").addEventListener("click", () => $("#modal").classList.add("hidden"));
  $("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") $("#modal").classList.add("hidden"); });
  $("#logoutBtn").addEventListener("click", async () => {
    try { await api("/logout", { method: "POST" }); } catch {}
    location.href = "/login";
  });

  // Mobile slide-in drawer.
  $("#menuBtn")?.addEventListener("click", openDrawer);
  $("#backdrop")?.addEventListener("click", closeDrawer);
  $("#mSyncBtn")?.addEventListener("click", doSync);

  // Selection toolbar (multi-delete).
  $("#selCancel")?.addEventListener("click", exitSelectMode);
  $("#selDelete")?.addEventListener("click", deleteSelected);
  $("#selAll")?.addEventListener("click", selectAllVisible);

  // Show the "Sign out" button only when a password is configured.
  try {
    const a = await fetch("/api/auth").then((r) => r.json());
    if (a.loginRequired) $("#logoutBtn").classList.remove("hidden");
  } catch {}

  const s = await loadStatus();
  await loadDashboard();   // fills the sidebar counts + overview cards
  setCat(activeCat);       // sets the section title, active nav item + loads the list

  // Auto-sync on open — but ONLY if the mail is stale. The cron job keeps it
  // fresh every 15 min, so usually we skip this and the app opens instantly.
  if (s && s.gmailConfigured) {
    const age = syncAgeMinutes(s.lastSync);
    if (age === null || age > 12) autoSyncOnOpen();
  }

  // Keep the view fresh while open (picks up background auto-syncs too).
  setInterval(() => { loadDashboard(); loadItems(); }, 90_000);
}

async function autoSyncOnOpen() {
  const btn = $("#syncBtn");
  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "⏳ Syncing…";
  try {
    const r = await api("/sync", { method: "POST" });
    if (r.stored > 0) {
      showBanner(`✅ Auto-sync added ${r.stored} new email(s).`, "ok");
    }
    await Promise.all([loadDashboard(), loadItems()]);
  } catch (e) {
    // Stay quiet on open unless it's a real credential problem.
    showBanner("Auto-sync couldn't run: " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

async function loadStatus() {
  try {
    const s = await api("/status");
    if (!s.gmailConfigured) {
      showBanner("⚠️ Gmail is not set up yet. Add GMAIL_ADDRESS and GMAIL_APP_PASSWORD in backend/.env, then click Sync.", "error");
      $("#account").textContent = "Not connected";
      $("#acctDot").classList.remove("ok");
    } else {
      $("#account").textContent = s.gmailAddress;
      $("#acctDot").classList.add("ok");
      if (s.lastSync && s.lastSync.started_at) {
        $("#syncedLabel").textContent = "Last synced " + fmtDateTime(s.lastSync.started_at);
      }
      if (s.totalTracked === 0) {
        showBanner("👋 Connected! Click “Sync” to read your inbox and sort it.", "info");
      } else {
        $("#banner").classList.add("hidden");
      }
    }
    return s;
  } catch (e) {
    showBanner("Backend not reachable: " + e.message, "error");
    return null;
  }
}

async function doSync() {
  const btn = $("#syncBtn");
  btn.disabled = true;
  btn.textContent = "⏳ Syncing…";
  showBanner("Reading your inbox… (the first sync can take a little while)", "info");
  try {
    const r = await api("/sync", { method: "POST" });
    showBanner(`✅ Done. Read ${r.fetched} emails → kept ${r.stored} relevant, skipped ${r.skipped} junk.`, "ok");
    await Promise.all([loadDashboard(), loadItems(), loadStatus()]);
  } catch (e) {
    showBanner("Sync failed: " + e.message, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "🔄 Sync";
  }
}

// ---- dashboard cards + upcoming ----
async function loadDashboard() {
  const d = await api("/dashboard");
  // A highlighted "Today" card first, then one card per category.
  const todayCard = `
    <div class="card today-card" data-cat="TODAY">
      <div class="count">${d.todayCount || 0}</div>
      <div class="label"><span class="dot" style="background:#f59e0b"></span>Today's mail</div>
    </div>`;
  const catCards = d.categories.map((c) => `
    <div class="card" data-cat="${c.key}">
      <div class="count ${catClass(c.key)}">${c.count}</div>
      <div class="label"><span class="dot b-${c.key}"></span>${c.label}</div>
    </div>
  `).join("");
  $("#dashboard").innerHTML = todayCard + catCards;
  document.querySelectorAll(".card").forEach((el) =>
    el.addEventListener("click", () => setCat(el.dataset.cat)));

  // Fill the sidebar count badges.
  const counts = { TODAY: d.todayCount || 0, ALL: d.totalTracked || 0 };
  d.categories.forEach((c) => { counts[c.key] = c.count; });
  document.querySelectorAll(".nav-count").forEach((el) => {
    el.textContent = counts[el.dataset.count] ?? 0;
  });

  const up = $("#upcoming");
  if (!d.upcoming.length) {
    up.innerHTML = `<div class="empty">No upcoming dates found yet.</div>`;
  } else {
    up.innerHTML = d.upcoming.map((u) => `
      <div class="up">
        <div class="d ${catClass(u.category)}">${fmtDate(u.important_date)}</div>
        <div class="t">${esc(u.title || u.organization || "Untitled")}</div>
        <div class="l">${u.date_label || ""} · ${esc(u.organization || "")}</div>
      </div>`).join("");
  }
}

// ---- mobile drawer helpers ----
function openDrawer() {
  document.querySelector(".sidebar")?.classList.add("open");
  $("#backdrop")?.classList.remove("hidden");
}
function closeDrawer() {
  document.querySelector(".sidebar")?.classList.remove("open");
  $("#backdrop")?.classList.add("hidden");
}

// ---- sidebar nav + section switching ----
function buildNav() {
  $("#nav").innerHTML = NAV.map((n) => {
    if (n.sep) return `<div class="nav-sep"></div>`;
    const ico = n.in
      ? `<span class="nav-ico badge-in">in</span>`
      : `<span class="nav-ico">${n.icon}</span>`;
    return `<button class="nav-item" data-cat="${n.key}">
        ${ico}<span class="nav-label">${n.label}</span>
        <span class="nav-count" data-count="${n.key}">0</span>
      </button>`;
  }).join("");
  document.querySelectorAll(".nav-item").forEach((el) =>
    el.addEventListener("click", () => setCat(el.dataset.cat)));
}

function setCat(cat) {
  activeCat = cat;
  document.querySelectorAll(".nav-item").forEach((t) =>
    t.classList.toggle("active", t.dataset.cat === cat));
  const meta = SECTION[cat] || { title: cat, sub: "" };
  $("#sectionTitle").textContent = meta.title;
  $("#sectionSub").textContent = meta.sub;
  // The overview stat cards only make sense on the "All Mail" view.
  $("#cardsWrap").classList.toggle("hidden", cat !== "ALL");
  if (selectMode) exitSelectMode();   // leave select mode when changing section
  closeDrawer();  // on mobile, close the menu after picking a section
  loadItems();
}

function renderItem(it) {
  const sel = selected.has(it.id) ? " selected" : "";
  return `
    <div class="item${sel}" data-id="${it.id}">
      <span class="item-check" aria-hidden="true">✓</span>
      <div class="bar b-${it.category}"></div>
      <div class="main">
        <div class="subject">${esc(it.subject || "(no subject)")}</div>
        <div class="meta">${esc(it.organization || it.sender_email)} · ${fmtDate(it.received_at)}</div>
        <div class="snippet">${esc(it.snippet || "")}</div>
        <div class="badges">
          <span class="badge ${catClass(it.category)}">${CATS[it.category]?.label || it.category}</span>
          <span class="badge status">${STATUS_LABEL[it.status] || it.status}</span>
          ${it.important_date ? `<span class="badge date">${it.date_label || "Date"}: ${fmtDate(it.important_date)}</span>` : ""}
          ${it.action_required ? `<span class="badge action">Action needed</span>` : ""}
          ${it.from_spam ? `<span class="badge spam" title="Gmail had this in Spam — MailMate rescued it">⚠️ from Spam</span>` : ""}
        </div>
      </div>
    </div>`;
}

// Renders a titled sub-section (used to split LinkedIn into two groups).
function renderGroup(title, arr) {
  const body = arr.length
    ? arr.map(renderItem).join("")
    : `<div class="empty">Nothing here yet.</div>`;
  return `<div class="subhead">${title} <span class="subcount">${arr.length}</span></div>${body}`;
}

async function loadItems() {
  const box = $("#items");

  // "Today" view: emails that arrived today, grouped by category.
  if (activeCat === "TODAY") {
    let items = await api("/today");
    if (searchText) {
      const q = searchText.toLowerCase();
      items = items.filter((it) =>
        (it.subject || "").toLowerCase().includes(q) ||
        (it.organization || "").toLowerCase().includes(q) ||
        (it.sender_email || "").toLowerCase().includes(q));
    }
    box.innerHTML = items.length
      ? items.map(renderItem).join("")
      : `<div class="empty">No new emails today yet. You're all caught up 🎉</div>`;
    bindItems();
    return;
  }

  const params = new URLSearchParams();
  if (activeCat !== "ALL") params.set("category", activeCat);
  if (searchText) params.set("q", searchText);
  const items = await api("/items?" + params.toString());

  if (activeCat === "LINKEDIN") {
    // Split LinkedIn into: jobs I applied/interviews  vs  other LinkedIn.
    const jobs = items.filter((it) => LINKEDIN_JOB_STATUSES.has(it.status));
    const other = items.filter((it) => !LINKEDIN_JOB_STATUSES.has(it.status));
    box.innerHTML = renderGroup("💼 Jobs I applied / Interviews", jobs)
                  + renderGroup("🔔 Other LinkedIn", other);
  } else if (!items.length) {
    box.innerHTML = `<div class="empty">Nothing here yet. Try “Sync Now”.</div>`;
    return;
  } else {
    box.innerHTML = items.map(renderItem).join("");
  }

  bindItems();
}

// ---- selection / bulk delete ----
function bindItems() {
  document.querySelectorAll(".item").forEach((el) => {
    const id = Number(el.dataset.id);

    el.addEventListener("click", () => {
      if (lpFired) { lpFired = false; return; }   // ignore the click after a long-press
      if (selectMode) toggleSelect(id);
      else openItem(id);
    });

    // Long-press (hold ~450ms) starts selection mode and picks this email.
    el.addEventListener("pointerdown", () => {
      lpFired = false;
      clearTimeout(lpTimer);
      lpTimer = setTimeout(() => {
        lpFired = true;
        if (!selectMode) enterSelectMode();
        toggleSelect(id);
        if (navigator.vibrate) navigator.vibrate(25);
      }, 450);
    });
    const cancelLp = () => clearTimeout(lpTimer);
    el.addEventListener("pointerup", cancelLp);
    el.addEventListener("pointermove", cancelLp);
    el.addEventListener("pointercancel", cancelLp);
    el.addEventListener("pointerleave", cancelLp);
  });
}

function enterSelectMode() {
  selectMode = true;
  document.body.classList.add("select-mode");
  $("#selectBar").classList.remove("hidden");
  updateSelBar();
}

function exitSelectMode() {
  selectMode = false;
  selected.clear();
  document.body.classList.remove("select-mode");
  $("#selectBar").classList.add("hidden");
  document.querySelectorAll(".item.selected").forEach((el) => el.classList.remove("selected"));
}

function toggleSelect(id) {
  if (selected.has(id)) selected.delete(id);
  else selected.add(id);
  const el = document.querySelector(`.item[data-id="${id}"]`);
  if (el) el.classList.toggle("selected", selected.has(id));
  updateSelBar();
}

function updateSelBar() {
  const n = selected.size;
  $("#selCount").textContent = `${n} selected`;
  $("#selDelete").disabled = n === 0;
}

function selectAllVisible() {
  if (!selectMode) enterSelectMode();
  document.querySelectorAll(".item").forEach((el) => {
    const id = Number(el.dataset.id);
    selected.add(id);
    el.classList.add("selected");
  });
  updateSelBar();
}

async function deleteSelected() {
  const ids = [...selected];
  if (!ids.length) return;
  if (!confirm(`Delete ${ids.length} email(s) from MailMate only?\n\nThey stay in your Gmail — this just removes them here.`)) return;
  try {
    await api("/items/bulk-delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids }),
    });
    showBanner(`🗑 Removed ${ids.length} email(s) from MailMate (still safe in Gmail).`, "ok");
    exitSelectMode();
    await Promise.all([loadDashboard(), loadItems()]);
  } catch (e) {
    showBanner("Delete failed: " + e.message, "error");
  }
}

// ---- detail modal ----
async function openItem(id) {
  const it = await api("/items/" + id);
  $("#modalBody").innerHTML = `
    <h3>${esc(it.subject || "(no subject)")}</h3>
    <span class="badge ${catClass(it.category)}">${CATS[it.category]?.label || it.category}</span>
    <span class="badge status">${STATUS_LABEL[it.status] || it.status}</span>
    ${it.from_spam ? `<span class="badge spam">⚠️ rescued from Spam</span>` : ""}
    <div class="kv">
      <div class="k">From</div><div>${esc(it.sender_name || "")} &lt;${esc(it.sender_email)}&gt;</div>
      <div class="k">Organization</div><div>${esc(it.organization || "—")}</div>
      <div class="k">Title</div><div>${esc(it.title || "—")}</div>
      <div class="k">Received</div><div>${fmtDate(it.received_at)}</div>
      <div class="k">Important date</div><div>${it.important_date ? `${fmtDate(it.important_date)} (${it.date_label || ""})` : "—"}</div>
      <div class="k">Why this category</div><div>${esc(it.reason || "")} · confidence ${Math.round((it.confidence || 0) * 100)}%</div>
      ${it.link ? `<div class="k">Link</div><div><a href="${esc(it.link)}" target="_blank" rel="noopener">Open link ↗</a></div>` : ""}
    </div>
    <div class="body-label">Full email</div>
    <div class="body-text">${esc(it.body_text || it.snippet || "(no readable text in this email)")}</div>
    <div class="row-actions">
      <button class="btn" onclick="window.open('${esc(it.link || "")}','_blank')" ${it.link ? "" : "disabled"}>Open link</button>
      <button class="btn" id="delBtn">🗑 Delete</button>
    </div>`;
  $("#delBtn").addEventListener("click", async () => {
    await api("/items/" + id, { method: "DELETE" });
    $("#modal").classList.add("hidden");
    await Promise.all([loadDashboard(), loadItems()]);
  });
  $("#modal").classList.remove("hidden");
}

// ---- small utilities ----
function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}
function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

// Register the service worker so MailMate can be installed as an app.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}

init();
