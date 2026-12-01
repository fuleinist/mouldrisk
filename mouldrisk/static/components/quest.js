import { escapeHtml } from "./format.js";

const STORAGE_KEY = "arcade-utility:mouldrisk:v1";

const BADGE_DEFS = [
  { id: "first-action", label: "First action" },
  { id: "airing-pro", label: "Airing pro" },
  { id: "week-watch", label: "3-day watch" },
  { id: "evidence", label: "Evidence" },
];

function todayKey() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function yesterdayKey() {
  const dt = new Date();
  dt.setDate(dt.getDate() - 1);
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, "0");
  const d = String(dt.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function loadQuestState() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      return {
        xp: Number(parsed.xp || 0),
        streak: Number(parsed.streak || 0),
        lastDoneDate: parsed.lastDoneDate || null,
        lastSkippedDate: parsed.lastSkippedDate || null,
        badges: Array.isArray(parsed.badges) ? parsed.badges : [],
      };
    }
  } catch {
    // Ignore storage errors in restricted environments.
  }
  return {
    xp: 0,
    streak: 0,
    lastDoneDate: null,
    lastSkippedDate: null,
    badges: [],
  };
}

function saveQuestState(state) {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Ignore quota errors.
  }
}

function addBadge(state, id) {
  if (!state.badges.includes(id)) {
    state.badges.push(id);
  }
}

export function recordEvidenceBadge() {
  const state = loadQuestState();
  addBadge(state, "evidence");
  saveQuestState(state);
  return state;
}

export function renderQuest(container, hero, onNotify) {
  if (!container || !hero) return;
  const state = loadQuestState();
  const today = todayKey();
  const doneToday = state.lastDoneDate === today;
  const skippedToday = state.lastSkippedDate === today && !doneToday;

  const statusText = doneToday
    ? "Completed today (+20 XP)"
    : skippedToday
      ? "Skipped for today"
      : "Today's quest (+20 XP)";

  const badgeHtml = BADGE_DEFS.map((b) => {
    const earned = state.badges.includes(b.id);
    return `<span class="badge-chip ${earned ? "is-earned" : ""}">${escapeHtml(b.label)}</span>`;
  }).join("");

  container.innerHTML = `
    <div class="quest-meta">
      <span>${escapeHtml(statusText)}</span>
      <span><span class="quest-xp">${state.xp} XP</span> · Streak ${state.streak}d</span>
    </div>
    <div class="quest-actions">
      <button type="button" class="btn btn-primary" data-quest-done ${doneToday ? "disabled" : ""}>
        ${doneToday ? "Done today" : "Mark done (+20 XP)"}
      </button>
      <button type="button" class="btn btn-ghost" data-quest-skip>
        Skip today
      </button>
    </div>
    <div class="badges-row" aria-label="Earned badges">${badgeHtml}</div>
  `;

  const doneBtn = container.querySelector("[data-quest-done]");
  const skipBtn = container.querySelector("[data-quest-skip]");

  if (doneBtn) {
    doneBtn.addEventListener("click", () => {
      const next = loadQuestState();
      if (next.lastDoneDate === today) return;
      next.xp += 20;
      next.streak = next.lastDoneDate === yesterdayKey() ? next.streak + 1 : 1;
      next.lastDoneDate = today;
      next.lastSkippedDate = null;
      addBadge(next, "first-action");
      if (hero.action && (hero.action.type === "ventilate" || hero.action.type === "laundry-out")) {
        addBadge(next, "airing-pro");
      }
      if (next.streak >= 3) {
        addBadge(next, "week-watch");
      }
      saveQuestState(next);
      renderQuest(container, hero, onNotify);
      if (onNotify) onNotify(`Quest done: +20 XP (streak ${next.streak}d).`, "ok");
    });
  }

  if (skipBtn) {
    skipBtn.addEventListener("click", () => {
      const next = loadQuestState();
      next.lastSkippedDate = today;
      saveQuestState(next);
      renderQuest(container, hero, onNotify);
      if (onNotify) onNotify("Quest skipped for today.", "warn");
    });
  }
}
