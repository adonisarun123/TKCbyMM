// Keyword Radar: small progressive enhancements on top of server-rendered pages.
(() => {
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  // ---- Theme: follows the system until the toggle stores a choice --------------------------
  const html = document.documentElement;
  const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
  const theme = () => html.dataset.theme || (darkQuery.matches ? "dark" : "light");
  const themeLabel = $("[data-theme-label]");
  const syncThemeLabel = () => {
    if (themeLabel) themeLabel.textContent = theme() === "dark" ? "Light mode" : "Dark mode";
  };
  syncThemeLabel();
  darkQuery.addEventListener?.("change", syncThemeLabel);
  $("[data-theme-toggle]")?.addEventListener("click", () => {
    const next = theme() === "dark" ? "light" : "dark";
    html.dataset.theme = next;
    try { localStorage.setItem("kr-theme", next); } catch (err) { /* private mode */ }
    syncThemeLabel();
  });

  // ---- Mobile navigation drawer --------------------------------------------------------------
  const sidebar = $("#sidebar");
  const scrim = $(".scrim");
  const opener = $("[data-nav-open]");
  const setNav = (open) => {
    if (!sidebar) return;
    sidebar.classList.toggle("open", open);
    if (scrim) {
      scrim.hidden = !open;
      requestAnimationFrame(() => scrim.classList.toggle("show", open));
    }
    opener?.setAttribute("aria-expanded", String(open));
    document.body.style.overflow = open ? "hidden" : "";
    if (open) $(".sidebar-close", sidebar)?.focus();
    else opener?.focus();
  };
  opener?.addEventListener("click", () => setNav(true));
  $$("[data-nav-close]").forEach((el) => el.addEventListener("click", () => setNav(false)));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && sidebar?.classList.contains("open")) setNav(false);
  });

  // ---- Dismissible alerts ----------------------------------------------------------------------
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-dismiss]");
    if (button) button.closest(".alert")?.remove();
  });

  // ---- Tabs (WAI-ARIA tabs pattern; the main report tabs also follow the URL hash) -------------
  const ownTabs = (list) => $$('[role="tab"]', list).filter((t) => t.closest("[data-tabs]") === list);
  const activate = (tab, focus = false) => {
    const list = tab.closest("[data-tabs]");
    ownTabs(list).forEach((t) => {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      const panel = document.getElementById(t.getAttribute("aria-controls"));
      if (panel) panel.hidden = !on;
    });
    if (focus) tab.focus();
    if (list.dataset.tabs === "main" && tab.dataset.hash) history.replaceState(null, "", `#${tab.dataset.hash}`);
  };
  $$("[data-tabs]").forEach((list) => {
    list.addEventListener("click", (event) => {
      const tab = event.target.closest('[role="tab"]');
      if (tab && tab.closest("[data-tabs]") === list) activate(tab);
    });
    list.addEventListener("keydown", (event) => {
      const tabs = ownTabs(list);
      const i = tabs.indexOf(document.activeElement);
      if (i < 0) return;
      const moves = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 };
      if (!(event.key in moves)) return;
      event.preventDefault();
      activate(tabs[(moves[event.key] + tabs.length) % tabs.length], true);
    });
  });
  const mainTabs = $('[data-tabs="main"]');
  const openTab = (id) => {
    const tab = mainTabs && $(`[role="tab"][data-hash="${CSS.escape(id)}"]`, mainTabs);
    if (!tab) return false;
    activate(tab);
    return true;
  };
  if (location.hash) openTab(decodeURIComponent(location.hash.slice(1)));

  // ---- Findings filters: search text, priority and type ---------------------------------------
  let setCategory = () => {};
  const filters = $("[data-findings-filters]");
  if (filters) {
    const search = $("[data-find-search]", filters);
    const sevButtons = $$("[data-find-sev]", filters);
    const groups = $$(".fgroup");
    const empty = $("[data-find-empty]");
    const state = { q: "", cat: "all", sev: new Set(sevButtons.map((b) => b.dataset.findSev)) };

    const apply = () => {
      let shown = 0;
      groups.forEach((group) => {
        const typeOk = state.cat === "all" || group.dataset.category === state.cat;
        let rows = 0;
        $$("tbody tr", group).forEach((row) => {
          const ok = typeOk && state.sev.has(row.dataset.sev) && (!state.q || row.dataset.text.includes(state.q));
          row.hidden = !ok;
          if (ok) rows += 1;
        });
        group.hidden = rows === 0;
        if (rows && state.q) group.open = true;
        shown += rows;
      });
      empty?.classList.toggle("show", shown === 0);
    };
    setCategory = (cat) => {
      state.cat = cat;
      $$("[data-find-cat]", filters).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.findCat === cat)));
      apply();
    };

    let timer;
    search?.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(() => { state.q = search.value.trim().toLowerCase(); apply(); }, 120);
    });
    filters.addEventListener("click", (event) => {
      const sev = event.target.closest("[data-find-sev]");
      if (sev) {
        const on = sev.getAttribute("aria-pressed") !== "true";
        sev.setAttribute("aria-pressed", String(on));
        if (on) state.sev.add(sev.dataset.findSev); else state.sev.delete(sev.dataset.findSev);
        apply();
      }
      const cat = event.target.closest("[data-find-cat]");
      if (cat) setCategory(cat.dataset.findCat);
    });
    $("[data-find-reset]")?.addEventListener("click", () => {
      state.q = "";
      if (search) search.value = "";
      sevButtons.forEach((b) => { b.setAttribute("aria-pressed", "true"); state.sev.add(b.dataset.findSev); });
      setCategory("all");
    });
  }

  // Buttons that jump to a report tab (optionally pre-filtering findings by type).
  document.addEventListener("click", (event) => {
    const go = event.target.closest("[data-goto]");
    if (!go || !openTab(go.dataset.goto)) return;
    if (go.dataset.gotoCat) setCategory(go.dataset.gotoCat);
    mainTabs.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  });

  // ---- Sortable tables ---------------------------------------------------------------------------
  $$("table[data-sortable]").forEach((table) => {
    const heads = $$("th[data-sort]", table);
    heads.forEach((th) => {
      th.tabIndex = 0;
      const sort = () => {
        const current = th.getAttribute("aria-sort");
        const dir = current ? (current === "ascending" ? "descending" : "ascending")
          : (th.dataset.sort === "text" ? "ascending" : "descending");
        heads.forEach((h) => h.removeAttribute("aria-sort"));
        th.setAttribute("aria-sort", dir);
        const col = th.cellIndex;
        const body = table.tBodies[0];
        const value = (row) => row.cells[col].dataset.v ?? row.cells[col].textContent.trim();
        const sign = dir === "ascending" ? 1 : -1;
        Array.from(body.rows)
          .sort((a, b) => sign * (th.dataset.sort === "num"
            ? (parseFloat(value(a)) || 0) - (parseFloat(value(b)) || 0)
            : value(a).localeCompare(value(b))))
          .forEach((row) => body.appendChild(row));
      };
      th.addEventListener("click", sort);
      th.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); sort(); }
      });
    });
  });

  // ---- Forms: confirm destructive actions, show progress on long-running submits -----------------
  document.addEventListener("submit", (event) => {
    const form = event.target;
    const message = form.dataset.confirm;
    if (message && !window.confirm(message)) {
      event.preventDefault();
      return;
    }
    if (form.hasAttribute("data-busy")) {
      const button = event.submitter || $('button[type="submit"]', form);
      if (button) {
        button.classList.add("loading");
        button.setAttribute("aria-busy", "true");
        const glyph = $(".icon", button);
        if (glyph) glyph.outerHTML = '<span class="spinner" aria-hidden="true"></span>';
      }
    }
  });

  // Report picker submits on change.
  $$("[data-autosubmit]").forEach((el) => el.addEventListener("change", () => el.form.submit()));

  // Domain form: show the day picker only for weekly schedules, the time only when scheduled.
  const schedule = $("#schedule");
  if (schedule) {
    const day = $("#day-field");
    const hour = $("#hour-field");
    const sync = () => {
      if (day) day.hidden = schedule.value !== "weekly";
      if (hour) hour.hidden = schedule.value === "off";
    };
    schedule.addEventListener("change", sync);
    sync();
  }

  // ---- Live run log: poll until the run finishes, then reload to show the report -----------------
  const progress = $("#progress");
  if (progress) {
    const log = $("#run-log");
    const poll = async () => {
      try {
        const response = await fetch(`/api/runs/${progress.dataset.run}`, { credentials: "same-origin" });
        const data = await response.json();
        log.textContent = data.log;
        log.scrollTop = log.scrollHeight;
        if (data.status !== "queued" && data.status !== "running") {
          window.location.reload();
          return;
        }
      } catch (err) {
        // Network blip: keep polling.
      }
      setTimeout(poll, 2000);
    };
    setTimeout(poll, 1500);
  }

  // Dashboard refreshes itself while any run is in progress.
  const auto = $("[data-autorefresh]");
  if (auto) setTimeout(() => window.location.reload(), Number(auto.dataset.autorefresh) * 1000);
})();
