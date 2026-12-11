// Keyword Radar: small progressive enhancements on top of server-rendered pages.
(() => {
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  // ---- Theme: follows the system until the button stores a choice --------------------------
  const html = document.documentElement;
  const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
  const theme = () => html.dataset.theme || (darkQuery.matches ? "dark" : "light");
  const themeButton = $("[data-theme-toggle]");
  const syncThemeLabel = () => {
    if (!themeButton) return;
    const label = theme() === "dark" ? "Use light theme" : "Use dark theme";
    themeButton.setAttribute("aria-label", label);
    themeButton.title = label;
  };
  syncThemeLabel();
  darkQuery.addEventListener?.("change", syncThemeLabel);
  themeButton?.addEventListener("click", () => {
    const next = theme() === "dark" ? "light" : "dark";
    html.dataset.theme = next;
    try { localStorage.setItem("kr-theme", next); } catch (err) { /* private mode */ }
    syncThemeLabel();
  });

  // ---- Menus (the client switcher): close on Escape or a click elsewhere ------------------------
  const menus = $$("[data-menu]");
  document.addEventListener("click", (event) => {
    menus.forEach((menu) => { if (menu.open && !menu.contains(event.target)) menu.open = false; });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    menus.forEach((menu) => {
      if (!menu.open) return;
      menu.open = false;
      $("summary", menu)?.focus();
    });
  });

  // ---- Tooltips for chart marks: "Title|line|line" in data-tip ----------------------------------
  const tip = $(".tip");
  let tipFor = null;
  const hideTip = () => {
    if (!tip || !tipFor) return;
    tip.hidden = true;
    tipFor.classList.remove("is-tip");
    tipFor = null;
  };
  const showTip = (el) => {
    if (!tip) return;
    if (tipFor && tipFor !== el) tipFor.classList.remove("is-tip");
    tipFor = el;
    el.classList.add("is-tip");
    const [title, ...lines] = el.dataset.tip.split("|");
    tip.replaceChildren();
    const strong = document.createElement("strong");
    strong.textContent = title;
    tip.append(strong, ...lines.flatMap((line, i) => (i ? [document.createElement("br"), line] : [line])));
    tip.hidden = false;
    const box = el.getBoundingClientRect();
    const plot = el.closest(".ruler")?.getBoundingClientRect() || box;
    const { width, height } = tip.getBoundingClientRect();
    const left = Math.min(Math.max(8, box.left + box.width / 2 - width / 2), window.innerWidth - width - 8);
    const top = Math.max(8, Math.min(box.top, plot.top + 20) - height - 10);
    tip.style.left = `${left}px`;
    tip.style.top = `${top}px`;
  };
  document.addEventListener("pointerover", (event) => {
    const el = event.target.closest?.("[data-tip]");
    if (el) showTip(el); else hideTip();
  });
  document.addEventListener("scroll", hideTip, { passive: true });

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
        $$("[data-sev]", group).forEach((row) => {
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
        // First click: A to Z for text, biggest first for numbers, unless the column says otherwise
        // (position: best, so lowest, first).
        const dir = current ? (current === "ascending" ? "descending" : "ascending")
          : (th.dataset.sortFirst || (th.dataset.sort === "text" ? "ascending" : "descending"));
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
    // Steps follow the log: a step is under way once its first log line appears, done once the next one does.
    const steps = $$("[data-run-steps] li");
    const now = $("[data-run-now]");
    const showSteps = (text) => {
      const started = steps.map((li) => li.dataset.start.split("|").some((marker) => text.includes(marker)));
      let current = "";
      steps.forEach((li, i) => {
        const done = i < steps.length - 1 ? started[i + 1] : text.includes("Finished with");
        const state = done ? "done" : started[i] ? "current" : "todo";
        li.dataset.state = state;
        if (state === "current") {
          li.setAttribute("aria-current", "step");
          current = $(".rs-name", li).textContent;
        } else {
          li.removeAttribute("aria-current");
        }
        $(".rs-state", li).textContent = state === "done" ? " (done)" : state === "current" ? " (in progress)" : "";
      });
      if (now && current && now.textContent !== `Now: ${current}`) now.textContent = `Now: ${current}`;
    };
    showSteps(log.textContent);
    const poll = async () => {
      try {
        const response = await fetch(`/api/runs/${progress.dataset.run}`, { credentials: "same-origin" });
        const data = await response.json();
        log.textContent = data.log;
        log.scrollTop = log.scrollHeight;
        showSteps(data.log);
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
