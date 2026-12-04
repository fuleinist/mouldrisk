import {
  renderDriversChart,
  renderSevenDayStrip,
  renderSurfaceChart,
} from "./components/chart.js";
import {
  escapeHtml,
  formatDataBadge,
  formatIndexBand,
  formatLevelLabel,
  formatTimeRange,
  formatTimestampShort,
} from "./components/format.js";
import { recordEvidenceBadge, renderQuest } from "./components/quest.js";
import { renderSporecast } from "./components/sporecast.js";
import { showToast } from "./components/toast.js";

const THEME_KEY = "mouldrisk:theme";

const state = {
  profile: null,
  plan: null,
  evidence: [],
  selectedRoomId: null,
  draftProfile: null,
  lastFocused: null,
};

async function apiJson(url, options = {}) {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(data.detail || `Request failed (${resp.status})`);
    err.status = resp.status;
    err.field = data.field || null;
    throw err;
  }
  return data;
}

function initTheme() {
  const saved = window.localStorage.getItem(THEME_KEY);
  const theme = saved === "light" ? "light" : "dark";
  applyTheme(theme);
  const btn = document.getElementById("theme-toggle");
  if (btn) {
    btn.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
      window.localStorage.setItem(THEME_KEY, next);
      applyTheme(next);
    });
  }
}

function applyTheme(theme) {
  if (theme === "light") {
    document.documentElement.dataset.theme = "light";
  } else {
    delete document.documentElement.dataset.theme;
  }
  const btn = document.getElementById("theme-toggle");
  if (btn) {
    btn.textContent = theme === "light" ? "Dark" : "Light";
    btn.setAttribute(
      "aria-label",
      theme === "light" ? "Switch to dark theme" : "Switch to light theme"
    );
  }
}

function showView(view) {
  document.getElementById("loading-state").hidden = view !== "loading";
  document.getElementById("error-state").hidden = view !== "error";
  document.getElementById("empty-state").hidden = view !== "empty";
  document.getElementById("dashboard").hidden = view !== "dashboard";
}

function renderBadge(outdoor) {
  const badge = document.getElementById("data-badge");
  const textEl = document.getElementById("data-badge-text");
  const info = formatDataBadge(outdoor);
  textEl.textContent = info.text;
  badge.classList.toggle("is-stale", info.isStale);

  const sampleNote = outdoor && outdoor.sample
    ? `${outdoor.source}. Shown for offline use — not current weather.`
    : "";
  for (const id of ["chart-sample-note", "drivers-sample-note"]) {
    const el = document.getElementById(id);
    if (!el) continue;
    el.hidden = !sampleNote;
    el.textContent = sampleNote;
  }
}

function renderHero(plan) {
  const hero = plan.hero;
  const loc = plan.location;
  document.getElementById("hero-location").textContent = [loc.name, loc.admin1]
    .filter(Boolean)
    .join(", ");

  const pill = document.getElementById("hero-level-pill");
  pill.className = `level-pill level-${hero.level}`;
  pill.textContent = formatLevelLabel(hero.level);

  const decision =
    hero.level === "low"
      ? `${hero.roomName} stays clear this week — ${hero.action.label}`
      : `${hero.roomName} faces ${hero.level} mould risk — ${hero.action.label}`;
  document.getElementById("hero-decision").textContent = decision;
  document.getElementById("hero-reason").textContent =
    hero.action.detail || `${hero.condensationHours} condensation hours forecast over 7 days.`;

  document.getElementById("hero-stat-room").textContent = `${hero.roomName} · Mould index (0–6)`;
  document.getElementById("hero-stat-index").textContent = Number(hero.index).toFixed(1);
  const bandStr = Number(hero.band).toFixed(2).replace(/0$/, "");
  document.getElementById("hero-stat-band").textContent = `± ${bandStr}`;
  document.getElementById("hero-stat-sub").textContent =
    `${hero.condensationHours} condensation h · ${hero.confidence} confidence`;
}

function selectRoom(roomId) {
  if (!state.plan || !state.plan.rooms.length) return;
  const room = state.plan.rooms.find((r) => r.id === roomId) || state.plan.rooms[0];
  state.selectedRoomId = room.id;

  const tabsEl = document.getElementById("room-tabs");
  tabsEl.innerHTML = state.plan.rooms
    .map(
      (r) => `
      <button type="button" class="room-tab" data-room-tab="${escapeHtml(r.id)}" aria-pressed="${r.id === room.id ? "true" : "false"}">
        <span>${escapeHtml(r.name)}</span>
        <span class="level-pill level-${r.level}">${escapeHtml(formatLevelLabel(r.level))}</span>
      </button>
    `
    )
    .join("");
  tabsEl.querySelectorAll("[data-room-tab]").forEach((btn) => {
    btn.addEventListener("click", () => selectRoom(btn.getAttribute("data-room-tab")));
  });

  renderSurfaceChart(
    document.getElementById("surface-chart"),
    document.getElementById("surface-table-wrap"),
    document.getElementById("chart-readout"),
    room,
    state.plan.outdoor
  );

  renderSevenDayStrip(
    document.getElementById("seven-day-strip"),
    state.plan.rooms,
    room.id,
    selectRoom
  );

  renderRoomsList(state.plan.rooms, room.id);
}

function renderWorstCard(plan) {
  const worst = plan.rooms[0];
  const levelEl = document.getElementById("worst-level");
  levelEl.className = `level-pill level-${worst.level}`;
  levelEl.textContent = formatLevelLabel(worst.level);

  document.getElementById("worst-name").textContent = worst.name;
  document.getElementById("worst-index").textContent = formatIndexBand(worst.index, worst.band);
  document.getElementById("worst-cond").textContent = `${worst.condensationHours} h`;
  document.getElementById("worst-rh").textContent = `${Number(worst.peakSurfaceRh).toFixed(1)}%`;
  document.getElementById("worst-action-label").textContent = worst.action.label;
  document.getElementById("worst-action-detail").textContent = worst.action.detail;

  renderQuest(document.getElementById("quest-panel"), plan.hero, showToast);
}

function renderRoomsList(rooms, selectedId) {
  const listEl = document.getElementById("rooms-list");
  listEl.innerHTML = rooms
    .map(
      (r) => `
      <button type="button" class="room-row ${r.id === selectedId ? "is-selected" : ""}" data-select-room="${escapeHtml(r.id)}">
        <div class="room-row-top">
          <span class="room-row-name">${escapeHtml(r.name)}</span>
          <span class="level-pill level-${r.level}">${escapeHtml(formatLevelLabel(r.level))}</span>
        </div>
        <div class="room-row-meta">
          Index ${escapeHtml(formatIndexBand(r.index, r.band))} · ${r.condensationHours} h condensation · Peak ${Number(r.peakSurfaceRh).toFixed(1)}% RH
        </div>
        <div class="room-row-action">${escapeHtml(r.action.label)}</div>
      </button>
    `
    )
    .join("");
  listEl.querySelectorAll("[data-select-room]").forEach((btn) => {
    btn.addEventListener("click", () => selectRoom(btn.getAttribute("data-select-room")));
  });
}

function planTodayDate(plan) {
  const genDate = (plan.generatedAt || "").slice(0, 10);
  const hours = plan.outdoor?.hours || [];
  if (genDate && hours.some((h) => (h.time || "").slice(0, 10) === genDate)) {
    return genDate;
  }
  return hours[0]?.time?.slice(0, 10) || genDate || null;
}

function renderAiringWindow(plan) {
  const body = document.getElementById("airing-window-body");
  const w = plan.airingWindow;
  if (!w) {
    body.innerHTML = `
      <div class="airing-window-none">
        <strong>No positive airing window in the next 24 hours.</strong>
        <p style="margin:6px 0 0">Outdoor air is as humid as the room or rainfall lowers the airing score. Keep windows closed and run an extractor or dehumidifier.</p>
      </div>
    `;
    return;
  }
  const dropPositive = Math.max(0, Number(w.dropAh));
  const todayDate = planTodayDate(plan);
  body.innerHTML = `
    <div class="airing-window-time">${escapeHtml(formatTimeRange(w.start, w.end, todayDate))}</div>
    <p class="hero-reason" style="margin:8px 0 12px">
      Outdoor air is <strong>${dropPositive.toFixed(1)} g/m³ drier</strong> than ${escapeHtml(plan.hero.roomName)}.
    </p>
    <div class="kpi-grid">
      <div class="kpi">
        <div class="kpi-label">Outdoor AH</div>
        <div class="kpi-val">${Number(w.outdoorAh).toFixed(1)} g/m³</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Indoor AH</div>
        <div class="kpi-val">${Number(w.indoorAh).toFixed(1)} g/m³</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Expected drop</div>
        <div class="kpi-val">${dropPositive.toFixed(1)} g/m³</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Mean rain</div>
        <div class="kpi-val">${Number(w.rainMm).toFixed(1)} mm</div>
      </div>
    </div>
  `;
}

function renderEvidence(items) {
  const select = document.getElementById("ev-room");
  const rooms = state.profile?.rooms || [];
  select.innerHTML = rooms
    .map((r) => `<option value="${escapeHtml(r.id)}">${escapeHtml(r.name)}</option>`)
    .join("");

  const list = document.getElementById("evidence-list");
  const recent = (items || []).slice(0, 5);
  if (!recent.length) {
    list.innerHTML = `<li class="card-sub">No observations logged yet. Record condensation or actions to build a timestamped CSV log.</li>`;
    return;
  }
  list.innerHTML = recent
    .map(
      (item) => `
      <li class="evidence-item">
        <div class="evidence-item-head">
          <span>${escapeHtml(item.roomName || item.roomId)} · ${escapeHtml(item.kind)}</span>
          <span>${escapeHtml(formatTimestampShort(item.at))}</span>
        </div>
        <div>${escapeHtml(item.note)}</div>
      </li>
    `
    )
    .join("");
}

async function refreshAll() {
  showView("loading");
  try {
    const [profile, evidenceRes] = await Promise.all([
      apiJson("/api/profile"),
      apiJson("/api/evidence"),
    ]);
    state.profile = profile;
    state.evidence = evidenceRes.items || [];

    const plan = await apiJson("/api/plan", {
      method: "POST",
      body: JSON.stringify({
        lat: profile.location.lat,
        lon: profile.location.lon,
      }),
    });
    state.plan = plan;
    renderBadge(plan.outdoor);

    if (!plan.rooms.length || !plan.hero) {
      showView("empty");
      return;
    }

    renderHero(plan);
    renderWorstCard(plan);
    selectRoom(state.selectedRoomId || plan.hero.roomId);
    renderAiringWindow(plan);
    renderDriversChart(
      document.getElementById("drivers-chart"),
      document.getElementById("drivers-table-wrap"),
      plan.outdoor
    );
    if (plan.sporecast) {
      renderSporecast(
        document.getElementById("spore-chart"),
        document.getElementById("spore-table-wrap"),
        document.getElementById("spore-rooms"),
        plan.sporecast
      );
    }
    renderEvidence(state.evidence);
    showView("dashboard");
  } catch (err) {
    document.getElementById("error-detail").textContent =
      err.message || "Unable to load forecast and room plan.";
    renderBadge(null);
    showView("error");
  }
}

/* Settings drawer */
function openSettings() {
  state.lastFocused = document.activeElement;
  state.draftProfile = structuredClone(state.profile);
  renderSettingsDraft();
  const backdrop = document.getElementById("settings-backdrop");
  backdrop.hidden = false;
  document.getElementById("geo-query").focus();
}

function closeSettings() {
  document.getElementById("settings-backdrop").hidden = true;
  if (state.lastFocused && typeof state.lastFocused.focus === "function") {
    state.lastFocused.focus();
  }
}

function renderSettingsDraft() {
  const draft = state.draftProfile;
  if (!draft) return;

  const loc = draft.location;
  document.getElementById("selected-location-summary").textContent =
    `Selected: ${loc.name}${loc.admin1 ? `, ${loc.admin1}` : ""} (${Number(loc.lat).toFixed(3)}, ${Number(loc.lon).toFixed(3)} · ${loc.timezone})`;

  document.getElementById("cfg-laundry-drying").checked = Boolean(draft.household.laundryDrying);
  const laundryDays = Array.isArray(draft.household.laundryDays)
    ? draft.household.laundryDays
    : ["Mon", "Thu"];
  document.getElementById("cfg-laundry-days").value = laundryDays.join(",");
  document.getElementById("cfg-showers").checked = Boolean(draft.household.showers ?? true);

  const laundryRoomSel = document.getElementById("cfg-laundry-room");
  laundryRoomSel.innerHTML = draft.rooms
    .map(
      (r) =>
        `<option value="${escapeHtml(r.id)}" ${r.id === draft.household.laundryRoomId ? "selected" : ""}>${escapeHtml(r.name)}</option>`
    )
    .join("");
  if (!draft.rooms.length) {
    laundryRoomSel.innerHTML = `<option value="">No rooms</option>`;
  }

  const editor = document.getElementById("rooms-editor");
  editor.innerHTML = draft.rooms
    .map((r, idx) => {
      const airingsStr = (r.airings || [])
        .map((a) => `${a.start}x${a.minutes}`)
        .join(", ");
      return `
      <div class="room-editor-card" data-room-idx="${idx}">
        <div class="card-header">
          <strong>${escapeHtml(r.name || `Room ${idx + 1}`)}</strong>
          <button type="button" class="btn btn-danger" data-remove-room="${idx}">Remove</button>
        </div>
        <div class="room-editor-grid">
          <div class="field-group">
            <label class="field-label">Name</label>
            <input type="text" data-field="name" value="${escapeHtml(r.name)}" />
          </div>
          <div class="field-group">
            <label class="field-label">Type</label>
            <select data-field="type">
              ${["bedroom", "bathroom", "living", "kitchen", "laundry"]
                .map((t) => `<option value="${t}" ${r.type === t ? "selected" : ""}>${t}</option>`)
                .join("")}
            </select>
          </div>
          <div class="field-group">
            <label class="field-label">Construction</label>
            <select data-field="construction">
              ${[
                ["poor", "Poor (single glazed)"],
                ["typical", "Typical (brick veneer)"],
                ["well", "Well (insulated)"],
              ]
                .map(
                  ([val, lbl]) =>
                    `<option value="${val}" ${r.construction === val ? "selected" : ""}>${lbl}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="field-group">
            <label class="field-label">Floor area (m²)</label>
            <input type="number" step="0.5" min="2" max="200" data-field="areaM2" value="${r.areaM2}" />
          </div>
          <div class="field-group">
            <label class="field-label">Indoor temp (°C)</label>
            <input type="number" step="0.5" min="5" max="35" data-field="tempC" value="${r.tempC}" />
          </div>
          <div class="field-group">
            <label class="field-label">Measured wall °C (optional)</label>
            <input type="number" step="0.5" min="-10" max="45" data-field="measuredSurfaceC" value="${r.measuredSurfaceC ?? ""}" placeholder="Estimated" />
          </div>
          <div class="field-group">
            <label class="field-label">Start mould index (0–4)</label>
            <input type="number" step="0.5" min="0" max="4" data-field="startIndex" value="${r.startIndex ?? 0}" />
          </div>
          <div class="field-group">
            <label class="field-label">Airings (HH:MMxMin)</label>
            <input type="text" data-field="airings" value="${escapeHtml(airingsStr)}" placeholder="07:00x20" />
          </div>
        </div>
        <label class="field-inline">
          <input type="checkbox" data-field="measuredTemp" ${r.measuredTemp ? "checked" : ""} />
          <span>Measured indoor temperature (medium confidence)</span>
        </label>
        <label class="field-inline">
          <input type="checkbox" data-field="extractor" ${r.extractor ? "checked" : ""} />
          <span>Extractor fan fitted</span>
        </label>
      </div>
    `;
    })
    .join("");

  editor.querySelectorAll("[data-remove-room]").forEach((btn) => {
    btn.addEventListener("click", () => {
      syncDraftFromDom();
      const idx = Number(btn.getAttribute("data-remove-room"));
      state.draftProfile.rooms.splice(idx, 1);
      if (
        state.draftProfile.household.laundryRoomId &&
        !state.draftProfile.rooms.some((r) => r.id === state.draftProfile.household.laundryRoomId)
      ) {
        state.draftProfile.household.laundryRoomId = state.draftProfile.rooms[0]?.id || null;
      }
      renderSettingsDraft();
    });
  });
}

function parseAiringsText(text) {
  const parts = String(text || "")
    .split(",")
    .map((p) => p.trim())
    .filter(Boolean);
  const out = [];
  for (const part of parts) {
    const match = part.match(/^([01]\d|2[0-3]):([0-5]\d)\s*[x×]\s*(\d+)$/i);
    if (match) {
      out.push({ start: `${match[1]}:${match[2]}`, minutes: Number(match[3]) });
    }
  }
  return out;
}

function parseLaundryDaysText(text) {
  return String(text || "")
    .split(",")
    .map((p) => p.trim())
    .filter(Boolean);
}

function syncDraftFromDom() {
  const draft = state.draftProfile;
  if (!draft) return;
  draft.household.laundryDrying = document.getElementById("cfg-laundry-drying").checked;
  draft.household.laundryDays = parseLaundryDaysText(
    document.getElementById("cfg-laundry-days").value
  );
  draft.household.showers = document.getElementById("cfg-showers").checked;
  const laundrySel = document.getElementById("cfg-laundry-room").value;
  draft.household.laundryRoomId = laundrySel || null;

  document.querySelectorAll("#rooms-editor .room-editor-card").forEach((card) => {
    const idx = Number(card.getAttribute("data-room-idx"));
    const room = draft.rooms[idx];
    if (!room) return;
    room.name = card.querySelector('[data-field="name"]').value.trim() || room.name;
    room.type = card.querySelector('[data-field="type"]').value;
    room.construction = card.querySelector('[data-field="construction"]').value;
    room.areaM2 = Number(card.querySelector('[data-field="areaM2"]').value);
    room.tempC = Number(card.querySelector('[data-field="tempC"]').value);
    const msVal = card.querySelector('[data-field="measuredSurfaceC"]').value.trim();
    room.measuredSurfaceC = msVal === "" ? null : Number(msVal);
    room.startIndex = Number(card.querySelector('[data-field="startIndex"]').value || 0);
    room.airings = parseAiringsText(card.querySelector('[data-field="airings"]').value);
    room.measuredTemp = card.querySelector('[data-field="measuredTemp"]').checked;
    room.extractor = card.querySelector('[data-field="extractor"]').checked;
  });
}

async function handleGeoSearch() {
  const q = document.getElementById("geo-query").value.trim();
  const listEl = document.getElementById("geo-results");
  if (!q) {
    showToast("Enter a suburb name to search.", "warn");
    return;
  }
  listEl.innerHTML = `<li class="card-sub">Searching…</li>`;
  try {
    const data = await apiJson(`/api/geocode?q=${encodeURIComponent(q)}`);
    if (!data.results.length) {
      listEl.innerHTML = `<li class="card-sub">No matching locations found.</li>`;
      return;
    }
    listEl.innerHTML = data.results
      .map(
        (loc, i) => `
        <li>
          <button type="button" class="btn search-result-btn" data-geo-idx="${i}">
            ${escapeHtml(loc.name)}${loc.admin1 ? `, ${escapeHtml(loc.admin1)}` : ""}${loc.country ? ` (${escapeHtml(loc.country)})` : ""}
          </button>
        </li>
      `
      )
      .join("");
    listEl.querySelectorAll("[data-geo-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const picked = data.results[Number(btn.getAttribute("data-geo-idx"))];
        syncDraftFromDom();
        state.draftProfile.location = {
          name: picked.name,
          admin1: picked.admin1 || "",
          country: picked.country || "",
          lat: picked.lat,
          lon: picked.lon,
          timezone: picked.timezone || "UTC",
        };
        listEl.innerHTML = "";
        renderSettingsDraft();
        showToast(`Location set to ${picked.name}.`, "ok");
      });
    });
  } catch (err) {
    listEl.innerHTML = `<li class="card-sub">${escapeHtml(err.message)}</li>`;
  }
}

function wireEvents() {
  document.getElementById("retry-btn").addEventListener("click", refreshAll);
  document.getElementById("settings-open").addEventListener("click", openSettings);
  document.getElementById("hero-edit-btn").addEventListener("click", openSettings);
  document.getElementById("empty-add-btn").addEventListener("click", openSettings);
  document.getElementById("settings-close").addEventListener("click", closeSettings);

  document.getElementById("hero-airing-btn").addEventListener("click", () => {
    const target = document.getElementById("airing-window-card");
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "center" });
      target.focus({ preventScroll: true });
    }
  });

  document.getElementById("settings-backdrop").addEventListener("click", (ev) => {
    if (ev.target.id === "settings-backdrop") closeSettings();
  });

  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && !document.getElementById("settings-backdrop").hidden) {
      closeSettings();
    }
  });

  document.getElementById("geo-search-btn").addEventListener("click", handleGeoSearch);
  document.getElementById("geo-query").addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") {
      ev.preventDefault();
      handleGeoSearch();
    }
  });

  document.getElementById("add-room-btn").addEventListener("click", () => {
    syncDraftFromDom();
    const num = state.draftProfile.rooms.length + 1;
    let id = `room-${num}`;
    while (state.draftProfile.rooms.some((r) => r.id === id)) {
      id = `room-${Math.floor(Math.random() * 900 + 100)}`;
    }
    state.draftProfile.rooms.push({
      id,
      name: `Room ${num}`,
      type: "bedroom",
      construction: "typical",
      areaM2: 12,
      tempC: 19,
      airings: [{ start: "07:00", minutes: 20 }],
      achOpen: 4.0,
      achClosed: 0.6,
      startIndex: 0,
      measuredTemp: false,
      measuredSurfaceC: null,
      extractor: true,
    });
    if (!state.draftProfile.household.laundryRoomId) {
      state.draftProfile.household.laundryRoomId = id;
    }
    renderSettingsDraft();
  });

  document.getElementById("save-profile-btn").addEventListener("click", async () => {
    syncDraftFromDom();
    try {
      const saved = await apiJson("/api/profile", {
        method: "PUT",
        body: JSON.stringify(state.draftProfile),
      });
      state.profile = saved;
      closeSettings();
      showToast("Profile saved. Recalculating plan…", "ok");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.getElementById("reset-defaults-btn").addEventListener("click", async () => {
    const defaults = {
      location: {
        name: "Point Cook",
        admin1: "Victoria",
        country: "Australia",
        lat: -37.91482,
        lon: 144.75089,
        timezone: "Australia/Melbourne",
      },
      household: {
        laundryDrying: true,
        laundryRoomId: "bedroom-2",
        laundryDays: ["Mon", "Thu"],
        showers: true,
      },
      rooms: [
        {
          id: "bedroom-2",
          name: "Bedroom 2",
          type: "bedroom",
          construction: "poor",
          areaM2: 12,
          tempC: 18,
          airings: [
            { start: "07:00", minutes: 20 },
            { start: "18:30", minutes: 20 },
          ],
          achOpen: 4.0,
          achClosed: 0.6,
          startIndex: 0,
          measuredTemp: false,
          measuredSurfaceC: null,
          extractor: true,
        },
        {
          id: "bathroom",
          name: "Bathroom",
          type: "bathroom",
          construction: "poor",
          areaM2: 6,
          tempC: 19,
          airings: [{ start: "07:30", minutes: 15 }],
          achOpen: 4.0,
          achClosed: 0.6,
          startIndex: 0,
          measuredTemp: false,
          measuredSurfaceC: null,
          extractor: false,
        },
        {
          id: "living",
          name: "Living room",
          type: "living",
          construction: "well",
          areaM2: 24,
          tempC: 22,
          airings: [
            { start: "07:00", minutes: 30 },
            { start: "17:00", minutes: 20 },
          ],
          achOpen: 4.0,
          achClosed: 0.6,
          startIndex: 0,
          measuredTemp: false,
          measuredSurfaceC: null,
          extractor: true,
        },
      ],
    };
    state.draftProfile = defaults;
    renderSettingsDraft();
    showToast("Defaults restored. Click Save & recalculate.", "ok");
  });

  document.getElementById("evidence-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const roomId = document.getElementById("ev-room").value;
    const kind = document.getElementById("ev-kind").value;
    const noteEl = document.getElementById("ev-note");
    const note = noteEl.value.trim();
    if (!note) return;
    try {
      const created = await apiJson("/api/evidence", {
        method: "POST",
        body: JSON.stringify({ roomId, kind, note, value: 1 }),
      });
      state.evidence.unshift(created);
      noteEl.value = "";
      renderEvidence(state.evidence);
      recordEvidenceBadge();
      if (state.plan?.hero) {
        renderQuest(document.getElementById("quest-panel"), state.plan.hero, showToast);
      }
      showToast("Observation logged to evidence history.", "ok");
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

initTheme();
wireEvents();
refreshAll();
