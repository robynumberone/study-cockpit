const REFRESH_MS = 60_000;
const STALE_MS = 30 * 60_000;
const TIMETABLE_STALE_MS = 2 * 3_600_000; // it is only synced once an hour
const $ = (id) => document.getElementById(id);

let timeZone = "Europe/Vienna";
let loaded = false;
// Ticked since the page was opened. They stay visible so that a slip can be undone.
const ticked = new Map();

const format = (date, options) => new Date(date).toLocaleString("en-GB", { timeZone, ...options });
const clock = (date) => format(date, { hour: "2-digit", minute: "2-digit" });
const day = (date) => format(date, { weekday: "short", day: "numeric", month: "short" });
const dayKey = (date) => format(date, { year: "numeric", month: "2-digit", day: "2-digit" });
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const joined = (...parts) => parts.filter(Boolean).join(", ");

function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((c) => c != null));
  return node;
}

function titled({ title, url }) {
  if (!url?.startsWith("https://")) return el("div", "title", title);
  const link = el("a", "", title);
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return el("div", "title", link);
}

function remaining(deadline) {
  if (deadline.overdue) return "overdue";
  if (deadline.days_left === 0) return "today";
  if (deadline.days_left === 1) return "tomorrow";
  return plural(deadline.days_left, "day");
}

const dueText = (d) => (d.all_day ? day(d.due) : `${day(d.due)}, ${clock(d.due)}`);

function renderNext(deadlines) {
  const next = deadlines.find((d) => !d.overdue);
  document.querySelector(".next").hidden = !next;
  if (!next) return;
  const soon = next.days_left < 2;
  $("next-number").textContent = soon ? (next.days_left ? "Tomorrow" : "Today") : next.days_left;
  $("next-unit").textContent = soon ? "" : "days";
  $("next-label").textContent = next.title;
  $("next-detail").textContent = joined(next.kind, next.course, dueText(next));
}

function renderTimetable(lectures, now) {
  const week = new Date(now.getTime() + 6 * 86_400_000);
  const isLater = (l) => new Date(l.starts) > week && dayKey(l.starts) !== dayKey(week);
  const later = lectures.filter(isLater);
  renderDays($("timetable"), lectures.filter((l) => !isLater(l)), now, true);
  renderDays($("timetable-later"), later, now, false);
  $("later").hidden = !later.length;
  $("later").querySelector("summary").textContent = `Later (${later.length})`;
}

function renderDays(target, lectures, now, withToday) {
  target.replaceChildren();
  const today = dayKey(now);
  const tomorrow = dayKey(new Date(now.getTime() + 86_400_000));
  let current = null;
  if (withToday && !lectures.some((l) => dayKey(l.starts) === today))
    target.append(el("h3", "", "Today"), el("p", "empty", "Nothing scheduled."));
  for (const l of lectures) {
    const key = dayKey(l.starts);
    if (key !== current) {
      const name = key === today ? "Today" : key === tomorrow ? "Tomorrow" : day(l.starts);
      target.append(el("h3", "", name));
      current = key;
    }
    const starts = new Date(l.starts);
    const ends = new Date(l.ends);
    const state = ends <= now ? " past" : starts <= now ? " now" : "";
    const time = l.all_day ? "All day" : `${clock(starts)}–${clock(ends)}`;
    target.append(
      el("div", `lecture${state}`, el("div", "time", time),
        el("div", "", el("div", "title", l.title), el("div", "detail", joined(l.room, l.kind, l.lecturer)))),
    );
  }
}

function renderDeadlines(deadlines) {
  const items = deadlines.map((d) => {
    const alert = d.overdue || d.days_left < 2 ? " alert" : "";
    return el("li", "",
      el("div", "", titled(d), el("div", "detail", joined(d.kind, d.course))),
      el("div", `when${alert}`, el("strong", "", remaining(d)), dueText(d)));
  });
  $("deadlines").replaceChildren(...(items.length ? items : [el("li", "empty", "No open deadlines.")]));
}

async function tick(todo, box) {
  const done = box.checked;
  box.disabled = true;
  try {
    const response = await fetch(`/api/todos/${encodeURIComponent(todo.id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ done }),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    if (done) ticked.set(todo.id, todo);
    else ticked.delete(todo.id);
    box.closest(".todo").classList.toggle("done", done);
    showTodoMessage("");
  } catch {
    box.checked = !done;
    showTodoMessage("Not saved, please try again.");
  }
  box.disabled = false;
}

function showTodoMessage(text) {
  $("todo-message").textContent = text;
  $("todo-message").hidden = !text;
}

function renderTodos(open, now) {
  const today = dayKey(now);
  // A to-do that was reopened in Notion counts as open again.
  const todos = [...open, ...[...ticked.values()].filter((t) => !open.some((o) => o.id === t.id))];
  const items = todos.map((t) => {
    const done = !open.some((o) => o.id === t.id);
    const planned = !t.planned ? "" : dayKey(t.planned) === today ? "today" : day(t.planned);
    const late = !done && t.planned && new Date(t.planned) < now && dayKey(t.planned) !== today ? " alert" : "";
    const box = el("input");
    box.type = "checkbox";
    box.checked = done;
    box.dataset.id = t.id;
    box.setAttribute("aria-label", `Done: ${t.title}`);
    box.addEventListener("change", () => tick(t, box));
    return el("li", "",
      el("div", `todo${done ? " done" : ""}`, box,
        el("div", "", titled(t), el("div", "detail", joined(t.priority && `Priority: ${t.priority}`, t.course)))),
      el("div", `when${late}`, planned && el("strong", "", planned)));
  });
  const focused = document.activeElement?.dataset?.id;
  $("todos").replaceChildren(...(items.length ? items : [el("li", "empty", "Nothing open.")]));
  if (focused) $("todos").querySelector(`[data-id="${CSS.escape(focused)}"]`)?.focus();
}

function setStatus(text, bad = false) {
  $("status").textContent = text;
  $("status").classList.toggle("bad", bad);
}

function renderStatus({ sources, demo }, now) {
  if (!sources.length) return setStatus("Waiting for the first sync");
  const failed = sources.filter((s) => s.error);
  if (failed.length)
    return setStatus(`Not up to date: ${failed.map((s) => `${s.source} (${s.error})`).join(", ")}`, true);
  const age = (s) => now - new Date(s.last_success);
  const stale = sources.filter((s) => age(s) > (s.source === "timetable" ? TIMETABLE_STALE_MS : STALE_MS));
  if (stale.length) {
    const oldest = new Date(Math.min(...stale.map((s) => new Date(s.last_success))));
    return setStatus(`Last sync ${day(oldest)}, ${clock(oldest)}`, true);
  }
  const latest = new Date(Math.max(...sources.map((s) => new Date(s.last_success))));
  setStatus(`${demo ? "Demo data, " : ""}updated ${clock(latest)}`);
}

async function refresh() {
  try {
    const response = await fetch("/api/overview", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    const now = new Date(data.now);
    timeZone = data.timezone;
    $("date").textContent = format(now, { weekday: "long", day: "numeric", month: "long" });
    renderNext(data.deadlines);
    renderTimetable(data.lectures, now);
    renderDeadlines(data.deadlines);
    renderTodos(data.todos, now);
    showTodoMessage(data.todo_error ? `Not saved in Notion yet (${data.todo_error}), will retry.` : "");
    renderStatus(data, now);
    document.querySelector("main").hidden = false;
    loaded = true;
  } catch {
    setStatus(loaded ? "Server unreachable, showing the last data" : "Server unreachable", true);
  }
}

setInterval(() => { if (!document.hidden) refresh(); }, REFRESH_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
refresh();
