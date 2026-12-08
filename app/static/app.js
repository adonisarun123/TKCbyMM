// Tabs (keyword clouds) and category filter chips (findings).
document.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-tab]");
  if (tab) {
    const card = tab.closest(".card");
    card.querySelectorAll("[data-tab]").forEach((t) => {
      t.classList.toggle("active", t === tab);
      t.setAttribute("aria-selected", t === tab ? "true" : "false");
    });
    card.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === tab.dataset.tab));
  }

  const chip = event.target.closest("[data-filter]");
  if (chip) {
    const category = chip.dataset.filter;
    chip.parentElement.querySelectorAll("[data-filter]").forEach((c) => c.classList.toggle("active", c === chip));
    document.querySelectorAll(".finding-group").forEach((group) => {
      group.hidden = category !== "all" && group.dataset.category !== category;
    });
  }
});

// Ask before destructive actions.
document.addEventListener("submit", (event) => {
  const message = event.target.dataset.confirm;
  if (message && !window.confirm(message)) event.preventDefault();
});

// Report picker submits on change.
document.querySelectorAll("[data-autosubmit]").forEach((el) => {
  el.addEventListener("change", () => el.form.submit());
});

// Show the day picker only for weekly schedules.
const schedule = document.getElementById("schedule");
if (schedule) {
  const day = document.getElementById("day-field");
  const hour = document.getElementById("hour-field");
  const sync = () => {
    day.hidden = schedule.value !== "weekly";
    hour.hidden = schedule.value === "off";
  };
  schedule.addEventListener("change", sync);
  sync();
}

// Live run log: poll until the run finishes, then reload to show the report.
const progress = document.getElementById("progress");
if (progress) {
  const log = document.getElementById("run-log");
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
const auto = document.querySelector("[data-autorefresh]");
if (auto) setTimeout(() => window.location.reload(), Number(auto.dataset.autorefresh) * 1000);
