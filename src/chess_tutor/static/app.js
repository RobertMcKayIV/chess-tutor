// Chess Tutor UI. Plain JS, no build step. Every piece of data is inserted with textContent.
const $app = document.getElementById("app");
const $status = document.getElementById("status");

function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) e.append(kid.nodeType ? kid : document.createTextNode(kid));
  return e;
}
const when = (ts) => ts ? new Date(ts * 1000).toLocaleDateString() : "never";
const label = (key) => key.replace(/_/g, " ").replace(/^./, c => c.toUpperCase());
const pct = (a, b) => b ? Math.round(100 * a / b) + "%" : "-";

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  const res = await fetch(path, { ...opts, headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && !location.hash.startsWith("#/login")) { location.hash = "#/login"; throw new Error("Please sign in."); }
  if (res.status === 403 && data.detail === "terms_required") { location.hash = "#/terms"; throw new Error("Please accept the terms to continue."); }
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

function mount(...nodes) { $app.replaceChildren(...nodes.flat(Infinity).filter(n => n != null && n !== false)); window.scrollTo(0, 0); }
function fail(e) { mount(h("div", { class: "card err" }, String(e.message || e))); }

async function pollJob(id, onMsg) {
  for (;;) {
    const j = await api("/api/jobs/" + id);
    if (j.messages.length) onMsg(j.messages[j.messages.length - 1]);
    if (j.status === "done") return j.result;
    if (j.status === "error") throw new Error(j.error);
    await new Promise(r => setTimeout(r, 1200));
  }
}

// ---------- roster ----------
async function roster() {
  const [health, students] = await Promise.all([api("/api/health"), api("/api/students")]);
  const banner = [];
  if (!health.engine) banner.push(h("div", { class: "banner" }, "Stockfish was not found, so games cannot be analysed. Install it or set STOCKFISH_PATH."));
  if (!health.llm) banner.push(h("div", { class: "banner" }, "No ANTHROPIC_API_KEY set: feedback is written from templates. Add a key for tutor-style notes written by an LLM."));
  const input = h("input", { placeholder: "chess.com username", "aria-label": "chess.com username" });
  const add = async () => { if (!input.value.trim()) return; try { await api("/api/students", { method: "POST", body: { username: input.value } }); roster().catch(fail); } catch (e) { alert(e.message); } };
  input.addEventListener("keydown", (e) => e.key === "Enter" && add());
  const rows = students.map(s => {
    const msg = h("span", { class: "muted small" });
    const btn = h("button", { onclick: async () => {
      btn.disabled = true;
      try { const { job } = await api(`/api/students/${encodeURIComponent(s.username)}/sync`, { method: "POST", body: { limit: 100 } });
        await pollJob(job, m => msg.textContent = m); roster().catch(fail);
      } catch (e) { msg.textContent = e.message; msg.className = "err small"; btn.disabled = false; } } }, "Sync");
    return h("tr", {},
      h("td", {}, h("a", { href: "#/s/" + encodeURIComponent(s.username) }, s.username)),
      h("td", {}, s.games_analyzed), h("td", {}, s.mistakes_per_game ?? "-"),
      h("td", {}, s.top_weakness || "-"), h("td", {}, s.trend ? h("span", { class: "tag" + (s.trend === "worsening" ? " bad" : "") }, s.trend) : "-"),
      h("td", {}, `${s.drills.due} due / ${s.drills.total}`), h("td", {}, when(s.last_sync_ts)),
      h("td", {}, btn, " ", msg));
  });
  mount(h("h1", {}, "Students"), h("p", { class: "muted" }, "Sync pulls new chess.com games, analyses them, and updates each student's weaknesses, drills and feedback."),
    banner, h("div", { class: "card row" }, input, h("button", { class: "primary", onclick: add }, "Add student")),
    students.length ? h("div", { class: "card" }, h("table", {},
      h("thead", {}, h("tr", {}, ["Student", "Games", "Mistakes/game", "Top weakness", "Trend", "Drills", "Last sync", ""].map(t => h("th", {}, t)))),
      h("tbody", {}, rows))) : h("p", { class: "muted" }, "Add a chess.com username to begin."));
}

// ---------- student profile ----------
async function student(user) {
  const d = await api(`/api/students/${encodeURIComponent(user)}/profile`);
  const p = d.profile;
  const stat = (v, l) => h("div", { class: "card stat" }, h("b", {}, v ?? "-"), h("span", {}, l));
  const weak = p.weaknesses.slice(0, 5).map(w => h("div", { class: "card weak" },
    h("div", { class: "row" }, h("h3", {}, w.label), h("span", { class: "muted small" }, `${w.count} times in ${w.games} of ${p.games_analyzed} games`)),
    h("p", { class: "small" }, w.meaning), h("p", { class: "small" }, h("b", {}, "Habit: "), w.habit),
    w.examples.slice(0, 2).map(ex => {
      const b = Board.create({ fen: ex.fen, orientation: ex.fen.split(" ")[1] === "w" ? "white" : "black", legal: {}, interactive: false });
      const wrap = h("div", { class: "board-small" }); wrap.append(b.svg);
      return h("div", { class: "example" }, wrap, h("div", { class: "small" },
        h("div", {}, `Move ${ex.move_number}: you played `, h("b", {}, ex.played), ", better was ", h("b", {}, ex.best), "."),
        h("div", { class: "muted" }, `${ex.severity}, cost ${Math.round(ex.wp_loss)} points of win chance`)));
    }),
    h("div", { class: "row", style: "margin-top:10px" }, h("button", { onclick: () => makeAssignment(user, w.theme, w.label) }, "Assign drills on this"))));
  const note = h("textarea", { placeholder: "Your note to this student (shown above the assignment link you share)" }, d.student.coach_note || "");
  const assignRows = d.assignments.map(a => h("tr", {},
    h("td", {}, a.title), h("td", {}, `${a.solved}/${a.total} solved`), h("td", {}, pct(a.first_try_correct, a.attempted) + " first try"),
    h("td", {}, h("a", { href: "#/r/" + a.token }, "Results"), " ", h("a", { href: "#/a/" + a.token }, "Student view"))));
  mount(
    h("p", {}, h("a", { href: "#/" }, "All students")),
    h("h1", {}, user), h("p", { class: "muted" }, `${p.games_analyzed} games analysed, ${p.moves_analyzed} of your moves reviewed`),
    h("div", { class: "grid" }, stat(p.accuracy != null ? p.accuracy + "%" : null, "win chance kept per move"), stat(p.mistakes_per_game, "mistakes per game"),
      stat(p.blunders_per_game, "blunders per game"), stat(`${d.drills.due} / ${d.drills.total}`, "drills due / total"),
      stat(p.trend ? p.trend.direction : "-", "trend")),
    h("h2", {}, "Tutor feedback"),
    d.report ? h("div", { class: "card" }, h("div", { class: "note" }, d.report.body), h("p", { class: "muted small" }, `${d.report.source === "llm" ? "Written by an LLM" : "Written from a template"} on ${when(d.report.ts)}`)) : h("p", { class: "muted" }, "Sync this student to get feedback."),
    h("div", { class: "row" }, h("a", { class: "btn primary", href: "#/practice/" + encodeURIComponent(user) }, "Practise drills"),
      h("button", { onclick: () => makeAssignment(user, null, "") }, "Assign drills")),
    h("h2", {}, "Recurring weaknesses"), weak.length ? weak : h("p", { class: "muted" }, "No patterns yet. They appear once the same kind of mistake shows up in several games."),
    p.openings.length ? [h("h2", {}, "Openings where mistakes cluster"), h("div", { class: "card" }, h("table", {}, h("tbody", {}, p.openings.map(o => h("tr", {}, h("td", {}, o.opening), h("td", {}, "as " + o.color), h("td", {}, `${o.opening_mistakes} opening mistakes in ${o.games} games`))))))] : null,
    h("h2", {}, "Assignments"), d.assignments.length ? h("div", { class: "card" }, h("table", {}, h("tbody", {}, assignRows))) : h("p", { class: "muted" }, "None yet."),
    h("h2", {}, "Coach note"), note, h("p", {}, h("button", { onclick: async () => { await api(`/api/students/${encodeURIComponent(user)}/note`, { method: "PUT", body: { note: note.value } }); } }, "Save note")),
    h("h2", {}, "Remove student"), h("p", { class: "muted small" }, "Deletes this student and all their games, drills and assignments from your account."),
    h("button", { onclick: async () => { if (!confirm(`Delete ${user} and everything stored about them?`)) return; await api(`/api/students/${encodeURIComponent(user)}`, { method: "DELETE" }); location.hash = "#/"; } }, "Remove " + user));
}

async function makeAssignment(user, theme, themeLabel) {
  const title = prompt("Assignment title", themeLabel ? "Drills: " + themeLabel : "Drills for this week"); if (title === null) return;
  const note = prompt("Note for the student (optional)", "") ?? "";
  const count = parseInt(prompt("How many drills?", "5"), 10) || 5;
  try {
    const r = await api(`/api/students/${encodeURIComponent(user)}/assignments`, { method: "POST", body: { title, note, theme, count } });
    const url = location.origin + "/#/a/" + r.token;
    mount(h("h1", {}, "Assignment created"), h("div", { class: "card" }, h("p", {}, "Send this link to your student. It needs no login."), h("div", { class: "link" }, url),
      h("p", { class: "row" }, h("button", { class: "primary", onclick: () => navigator.clipboard.writeText(url) }, "Copy link"), h("a", { class: "btn", href: "#/r/" + r.token }, "Watch results"), h("a", { class: "btn", href: "#/s/" + encodeURIComponent(user) }, "Back"))));
  } catch (e) { alert(e.message); }
}

// ---------- drill runner (used for practice and assignments) ----------
function drillRunner({ drill, attemptUrl, headers, onDone, nextLabel }) {
  const out = h("div", { class: "result" });
  const actions = h("div", { class: "row", style: "margin-top:10px" });
  const board = Board.create({ fen: drill.fen, orientation: drill.side, legal: drill.legal, interactive: true, onMove: async (uci) => {
    board.lock();
    try {
      const r = await api(attemptUrl, { method: "POST", body: { move: uci }, headers });
      board.mark(uci.slice(2, 4), r.correct ? "sq-right" : "sq-wrong");
      out.className = "result " + (r.correct ? "ok" : "no");
      out.replaceChildren(h("b", {}, r.correct ? "Correct. " : "Not quite. "), r.correct ? `${r.your_move} works.` : `${r.your_move} was not the best choice. The strongest move was ${r.best}.`,
        r.best_line.length > 1 ? h("div", { class: "muted small" }, "Best line: " + r.best_line.join(" ")) : null,
        h("p", { class: "small", style: "color:var(--ink)" }, r.explanation));
      actions.replaceChildren();
      if (!r.correct) actions.append(h("button", { onclick: () => { board.setFen(drill.fen, drill.legal); out.replaceChildren(); actions.replaceChildren(); } }, "Try again"));
      actions.append(h("button", { class: "primary", onclick: () => onDone(r) }, nextLabel || "Next"));
    } catch (e) { out.className = "err"; out.textContent = e.message; board.setFen(drill.fen, drill.legal); }
  } });
  const wrap = h("div", { class: "board-wrap" }); wrap.append(board.svg);
  return h("div", { class: "drill" }, wrap, h("div", { class: "side" },
    h("p", {}, h("b", {}, drill.prompt)), h("div", { class: "row" }, (drill.themes || []).map(t => h("span", { class: "tag" }, label(t)))), out, actions));
}

async function practice(user) {
  const { drill, counts } = await api(`/api/practice/${encodeURIComponent(user)}/next`);
  if (!drill) return mount(h("p", {}, h("a", { href: "#/s/" + encodeURIComponent(user) }, "Back")), h("div", { class: "card" }, h("h2", {}, "Nothing due"), h("p", {}, "Every drill is scheduled for a later review. Sync again after new games for fresh ones.")));
  mount(h("p", {}, h("a", { href: "#/s/" + encodeURIComponent(user) }, "Back to " + user)), h("h1", {}, "Practice"), h("p", { class: "muted" }, `${counts.due} due, ${counts.mastered} mastered, ${counts.total} total`),
    h("div", { class: "card" }, drillRunner({ drill, attemptUrl: `/api/practice/${encodeURIComponent(user)}/drills/${drill.id}`, onDone: () => practice(user).catch(fail) })));
}

// ---------- student assignment page (no coach chrome) ----------
async function assignment(token) {
  const a = await api("/api/a/" + token);
  const done = a.progress.complete;
  const next = a.drills.find(d => !d.solved);
  const head = [h("h1", {}, a.title), a.note ? h("div", { class: "card note" }, a.note) : null,
    h("div", { class: "progress" }, h("i", { style: `width:${pct(a.progress.solved, a.progress.total)}` })),
    h("p", { class: "muted small" }, `${a.progress.solved} of ${a.progress.total} solved. These positions come from your own games.`)];
  if (done || !next) return mount(head, h("div", { class: "card" }, h("h2", {}, "All done"), h("p", {}, `You solved ${a.progress.solved} of ${a.progress.total}, ${a.progress.first_try_correct} on the first try. Your coach can see your results.`)));
  mount(head, h("div", { class: "card" }, drillRunner({ drill: next, attemptUrl: `/api/a/${token}/drills/${next.id}`, onDone: () => assignment(token).catch(fail), nextLabel: "Continue" })));
}

async function results(token) {
  const r = await api(`/api/assignments/${token}/results`);
  mount(h("p", {}, h("a", { href: "#/s/" + encodeURIComponent(r.username) }, "Back to " + r.username)), h("h1", {}, r.title),
    h("p", { class: "muted" }, `${r.progress.solved}/${r.progress.total} solved, ${pct(r.progress.first_try_correct, r.progress.attempted)} correct on the first try`),
    h("div", { class: "card" }, h("table", {}, h("thead", {}, h("tr", {}, ["Move", "Played in game", "Better", "Themes", "Attempts", "First try", "Solved"].map(t => h("th", {}, t)))),
      h("tbody", {}, r.drills.map(d => h("tr", {}, h("td", {}, d.move_number), h("td", {}, d.played_in_game), h("td", {}, d.best), h("td", {}, d.themes.join(", ")), h("td", {}, d.attempts), h("td", {}, d.attempts ? (d.first_try_correct ? "yes" : "no") : "-"), h("td", {}, d.solved ? "yes" : "no")))))),
    h("p", { class: "row" }, h("span", {}, "Student link:"), h("span", { class: "link" }, location.origin + "/#/a/" + token)));
}

// ---------- sign in and account ----------
async function login(params) {
  const token = params.get("token");
  if (token) {
    const msg = h("p", { class: "muted" }, "Signing you in...");
    mount(h("h1", {}, "Sign in"), h("div", { class: "card" }, msg, h("button", { class: "primary", onclick: async () => {
      try { await api("/api/auth/magic/verify", { method: "POST", body: { token } }); location.hash = "#/"; }
      catch (e) { msg.className = "err"; msg.textContent = e.message; } } }, "Finish signing in")));
    msg.textContent = "Your link is ready. Press the button to finish signing in.";
    return;
  }
  const cfg = await (await fetch("/api/auth/config")).json();
  const errors = { failed: "Sign-in did not work. Please try again.", not_allowed: "This email is not on the invite list yet." };
  const err = params.get("error");
  const status = h("p", { class: "small" });
  const email = h("input", { type: "email", placeholder: "you@example.com", "aria-label": "Email address", autocomplete: "email" });
  const send = async () => {
    status.className = "small muted"; status.textContent = "Sending...";
    try { const r = await api("/api/auth/magic", { method: "POST", body: { email: email.value } }); status.textContent = r.message; }
    catch (e) { status.className = "small err"; status.textContent = e.message; }
  };
  email.addEventListener("keydown", (e) => e.key === "Enter" && send());
  const names = { google: "Continue with Google", github: "Continue with GitHub" };
  mount(h("h1", {}, "Sign in to Chess Tutor"),
    cfg.closed_beta ? h("p", { class: "muted" }, "Chess Tutor is invite-only right now.") : h("p", { class: "muted" }, "Coaches sign in to manage students. Students never need an account."),
    err ? h("div", { class: "banner" }, errors[err] || errors.failed) : null,
    h("div", { class: "card", style: "max-width:420px" },
      cfg.providers.map(p => h("p", {}, h("a", { class: "btn", style: "width:100%;text-align:center", href: `/auth/${p}/start` }, names[p]))),
      cfg.providers.length ? h("p", { class: "muted small" }, "or use your email") : null,
      h("div", { class: "row" }, email, h("button", { class: "primary", onclick: send }, "Email me a link")), status), legalLinks());
}

const legalLinks = () => h("p", { class: "muted small" }, h("a", { href: "/terms", target: "_blank" }, "Terms"), " · ", h("a", { href: "/privacy", target: "_blank" }, "Privacy"));

async function terms() {
  const a = h("input", { type: "checkbox", id: "t1" }), b = h("input", { type: "checkbox", id: "t2" });
  const msg = h("p", { class: "small err" });
  mount(h("h1", {}, "Before you start"), h("div", { class: "card", style: "max-width:560px" },
    h("p", {}, "Please read the ", h("a", { href: "/terms", target: "_blank" }, "Terms"), " and the ", h("a", { href: "/privacy", target: "_blank" }, "Privacy Policy"), "."),
    h("p", {}, h("label", {}, a, " I have read and agree to the Terms and Privacy Policy.")),
    h("p", {}, h("label", {}, b, " I have permission from my students, or from their parents or guardians if they are under 18, to use their public chess.com games here.")),
    h("button", { class: "primary", onclick: async () => {
      try { await api("/api/me/accept-terms", { method: "POST", body: { agree_terms: a.checked, have_permission: b.checked } }); location.hash = "#/"; }
      catch (e) { msg.textContent = e.message; } } }, "Continue"), msg));
}

async function aiSection() {
  const st = await api("/api/me/ai").catch(() => null);
  if (!st) return null;
  const key = h("input", { type: "password", placeholder: "sk-ant-...", "aria-label": "Anthropic API key", autocomplete: "off" });
  const msg = h("p", { class: "small err" });
  const reload = () => account().catch(fail);
  const usage = st.own_key ? `Using your own Anthropic key ending in ${st.last4}. No monthly limit applies.`
    : st.operator_key ? `${st.used} of ${st.limit} AI explanations used this month. Without it, reports and hints fall back to built-in text.`
    : "No AI key is configured on this server. Reports and hints use built-in text.";
  return [h("h2", {}, "AI explanations"), h("div", { class: "card" }, h("p", {}, usage),
    st.own_key ? h("button", { onclick: async () => { await api("/api/me/ai", { method: "DELETE" }); reload(); } }, "Remove my key")
      : [h("p", { class: "muted small" }, "Optional: add your own Anthropic API key to lift the monthly limit. It is stored encrypted and never shown again."),
        h("div", { class: "row" }, key, h("button", { onclick: async () => {
          try { await api("/api/me/ai", { method: "PUT", body: { provider: "anthropic", api_key: key.value } }); reload(); }
          catch (e) { msg.textContent = e.message; } } }, "Save key")), msg])];
}

async function account() {
  const me = await api("/api/me");
  const confirmBox = h("input", { placeholder: me.email, "aria-label": "Type your email to confirm" });
  const ai = await aiSection();
  mount(h("p", {}, h("a", { href: "#/" }, "All students")), h("h1", {}, "Account"), h("p", { class: "muted" }, me.local ? "Running locally, no sign-in." : me.email), ai, legalLinks(),
    h("h2", {}, "Your data"), h("div", { class: "card" }, h("p", {}, "Download everything stored for your account: students, games, analysis, drills, and assignments."),
      h("a", { class: "btn", href: "/api/me/export", download: "chess-tutor-export.json" }, "Download my data")),
    h("h2", {}, "Delete account"), h("div", { class: "card" },
      h("p", {}, "This permanently deletes your account and every student, game, drill and assignment under it. Students' assignment links stop working. It cannot be undone."),
      h("div", { class: "row" }, confirmBox, h("button", { onclick: async () => {
        try { await api("/api/me", { method: "DELETE", body: { confirm_email: confirmBox.value } }); location.hash = "#/login"; refreshHeader(); }
        catch (e) { alert(e.message); } } }, "Delete everything"))));
}

async function refreshHeader() {
  const box = document.getElementById("status");
  const res = await fetch("/api/me");
  if (!res.ok) { box.replaceChildren(); return; }
  const me = await res.json();
  const signOut = h("a", { href: "#/login", onclick: async (e) => {
    e.preventDefault(); await fetch("/api/auth/logout", { method: "POST" }); box.replaceChildren(); location.hash = "#/login"; } }, "Sign out");
  box.replaceChildren(h("span", {}, me.local ? "Local mode " : me.email + " ", h("a", { href: "#/account" }, "Account"),
    me.local ? null : [" ", signOut]));
}

// ---------- router ----------
async function route() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const parts = path.split("/").map(decodeURIComponent);
  const params = new URLSearchParams(query || "");
  const student_view = parts[0] === "a";
  document.getElementById("top").style.display = student_view ? "none" : "";
  try {
    if (parts[0] === "login") await login(params);
    else if (parts[0] === "terms") await terms();
    else if (parts[0] === "account") await account();
    else if (parts[0] === "s" && parts[1]) await student(parts[1]);
    else if (parts[0] === "practice" && parts[1]) await practice(parts[1]);
    else if (parts[0] === "a" && parts[1]) await assignment(parts.slice(1).join("/"));
    else if (parts[0] === "r" && parts[1]) await results(parts.slice(1).join("/"));
    else await roster();
  } catch (e) { if (location.hash.startsWith("#/login")) return; fail(e); }
  if (!student_view) refreshHeader();
}
window.addEventListener("hashchange", route);
route();
