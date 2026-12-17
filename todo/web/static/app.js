// Confirm destructive forms and tick the running-timer display.
document.addEventListener("submit", (e) => {
  const msg = e.target.dataset.confirm;
  if (msg && !window.confirm(msg)) e.preventDefault();
});

(function tickTimer() {
  const el = document.querySelector(".timer-bar .elapsed");
  if (!el) return;
  const base = parseInt(el.dataset.elapsed, 10) || 0;
  const t0 = Date.now();
  const fmt = (s) => {
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return (h ? h + "h " : "") + (h || m ? m + "m " : "") + sec + "s";
  };
  setInterval(() => { el.textContent = fmt(base + Math.floor((Date.now() - t0) / 1000)); }, 1000);
})();

// Remember each group's open/folded state per browser, overriding the
// server default (projects folded, Focus open). Harmless without storage.
(function foldableGroups() {
  const KEY = "todo.groups";
  let state = {};
  try { state = JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) {}
  document.querySelectorAll("details.group[data-group]").forEach((d) => {
    const g = d.dataset.group;
    if (g in state) d.open = state[g];
    d.addEventListener("toggle", () => {
      state[g] = d.open;
      try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {}
    });
  });
})();

// Selects marked data-autosubmit (e.g. quick priority) submit on change.
document.addEventListener("change", (e) => {
  if (e.target.matches("select[data-autosubmit]")) e.target.form.submit();
});

// Drag project groups by their grip to reorder them (pointer events, so it
// works with mouse and touch); arrow keys on a focused grip move it too.
// The new order is saved to the server for every device.
(function reorderGroups() {
  const box = document.querySelector(".groups[data-order-url]");
  if (!box) return;
  const items = () => [...box.querySelectorAll(":scope > details[data-project-id]")];
  const save = () => fetch(box.dataset.orderUrl, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify({order: items().map((d) => parseInt(d.dataset.projectId, 10))}),
  });

  box.addEventListener("click", (e) => {
    if (e.target.closest(".grip")) e.preventDefault();  // don't toggle the group
  });

  box.addEventListener("keydown", (e) => {
    const grip = e.target.closest(".grip");
    if (!grip || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault();
    const d = grip.closest("details");
    const list = items(), i = list.indexOf(d);
    const j = e.key === "ArrowUp" ? i - 1 : i + 1;
    if (j < 0 || j >= list.length) return;
    if (e.key === "ArrowUp") list[j].before(d); else list[j].after(d);
    grip.focus();
    save();
  });

  box.addEventListener("pointerdown", (e) => {
    const grip = e.target.closest(".grip");
    if (!grip || e.button > 0) return;
    e.preventDefault();
    const dragged = grip.closest("details");
    const before = items().map((d) => d.dataset.projectId).join();
    // Listen on window: moving the group in the DOM drops pointer capture.
    dragged.classList.add("dragging");

    const move = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      for (const other of items()) {
        if (other === dragged) continue;
        const r = other.getBoundingClientRect();
        const mid = r.top + r.height / 2;
        const isAbove = other.compareDocumentPosition(dragged) & Node.DOCUMENT_POSITION_FOLLOWING;
        if (isAbove && ev.clientY < mid) { other.before(dragged); break; }
        if (!isAbove && ev.clientY > mid) { other.after(dragged); }
      }
      const edge = 60;  // auto-scroll near the viewport edges
      if (ev.clientY < edge) window.scrollBy(0, -12);
      else if (ev.clientY > window.innerHeight - edge) window.scrollBy(0, 12);
    };
    const end = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
      dragged.classList.remove("dragging");
      if (items().map((d) => d.dataset.projectId).join() !== before) save();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
  });
})();

// Show the most recent weeks of the heatmap when it overflows (phones).
document.querySelectorAll(".heatmap").forEach((el) => { el.scrollLeft = el.scrollWidth; });

// Small screens: the menu button slides the sidebar in as a drawer;
// tapping outside it or pressing Escape closes it.
(function menuDrawer() {
  const btn = document.querySelector(".menu-btn");
  if (!btn) return;
  const set = (open) => {
    document.body.classList.toggle("menu-open", open);
    btn.setAttribute("aria-expanded", String(open));
  };
  btn.addEventListener("click", () => set(!document.body.classList.contains("menu-open")));
  document.querySelector("[data-close-menu]")?.addEventListener("click", () => set(false));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") set(false); });
})();

// Task list search: hidden until the magnifier (or "/") opens it. Escape
// on an empty box closes it again.
(function searchToggle() {
  const btn = document.querySelector(".search-toggle");
  const form = document.getElementById("search");
  if (!btn || !form) return;
  const input = form.querySelector("input[type=search]");
  const set = (open) => {
    form.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    if (open) input.focus();
  };
  btn.addEventListener("click", () => set(form.hidden));
  document.addEventListener("keydown", (e) => {
    const typing = e.target.closest("input, textarea, select, [contenteditable]");
    if (e.key === "/" && !typing && form.hidden) { e.preventDefault(); set(true); }
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !input.value) { set(false); btn.focus(); }
  });
})();
