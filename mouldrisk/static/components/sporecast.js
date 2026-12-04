import { escapeHtml, formatDayShort, formatWeekday } from "./format.js";

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

function sporeLevel(index) {
  const val = Number(index ?? 0);
  if (val < 20) return "low";
  if (val < 45) return "moderate";
  if (val < 70) return "high";
  return "severe";
}

function levelFill(level) {
  if (level === "low") return "var(--success)";
  if (level === "moderate") return "var(--warn)";
  return "var(--danger)";
}

function formatDayMonth(isoDate) {
  if (!isoDate || typeof isoDate !== "string") return "";
  const parts = isoDate.slice(0, 10).split("-").map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return isoDate;
  const [y, m, d] = parts;
  const dt = new Date(Date.UTC(y, m - 1, d));
  return `${DAYS[dt.getUTCDay()]} ${d} ${MONTHS[m - 1] || ""}`.trim();
}

function formatPeakTime(isoTime) {
  if (!isoTime || typeof isoTime !== "string" || isoTime.length < 16) return "";
  const day = formatWeekday(isoTime);
  const hhmm = isoTime.slice(11, 16);
  return day ? `${day} ${hhmm}` : hhmm;
}

export function renderSporecast(chartEl, tableEl, roomsEl, sporecast) {
  if (!sporecast || typeof sporecast !== "object") {
    if (chartEl) chartEl.innerHTML = "";
    if (tableEl) tableEl.innerHTML = "";
    if (roomsEl) roomsEl.innerHTML = "";
    return;
  }

  const days = Array.isArray(sporecast.outdoor?.days) ? sporecast.outdoor.days : [];
  const rooms = Array.isArray(sporecast.rooms) ? sporecast.rooms : [];

  if (chartEl) {
    if (!days.length) {
      chartEl.innerHTML = '<p class="card-sub">No sporecast data available.</p>';
    } else {
      const W = 420;
      const H = 156;
      const padL = 34;
      const padR = 12;
      const padT = 16;
      const padB = 28;
      const plotW = W - padL - padR;
      const plotH = H - padT - padB;
      const baseY = H - padB;

      const slotW = plotW / days.length;
      const barW = Math.max(12, Math.min(34, slotW * 0.56));

      const yGrid = [0, 50, 100]
        .map((v) => {
          const y = (baseY - (v / 100) * plotH).toFixed(1);
          const label = v === 50 ? "" : `<text x="${padL - 6}" y="${Number(y) + 4}" text-anchor="end" fill="var(--muted)" font-size="10" font-family="var(--font-mono)">${v}</text>`;
          return `
            <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--line)" stroke-width="1" />
            ${label}
          `;
        })
        .join("");

      const bars = days
        .map((day, i) => {
          const rawPeak = Number(day?.peakIndex ?? 0);
          const peak = Number.isFinite(rawPeak) ? Math.max(0, Math.min(100, rawPeak)) : 0;
          const level = day?.level || sporeLevel(peak);
          const fill = levelFill(level);
          const barH = (peak / 100) * plotH;
          const x = padL + i * slotW + (slotW - barW) / 2;
          const y = baseY - barH;
          const labelX = padL + i * slotW + slotW / 2;
          const titleText = `${formatDayMonth(day?.date)}  -  ${Math.round(peak)}/100`;
          const axisLabel = formatDayShort(day?.date || "");
          return `
            <rect class="spore-bar" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${barH.toFixed(1)}" rx="3" fill="${fill}">
              <title>${escapeHtml(titleText)}</title>
            </rect>
            <text x="${labelX.toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="var(--muted)" font-size="10" font-family="var(--font-mono)">${escapeHtml(axisLabel)}</text>
          `;
        })
        .join("");

      const summaryHtml = sporecast.summary
        ? `<div class="chart-readout">${escapeHtml(sporecast.summary)}</div>`
        : "";

      chartEl.innerHTML = `
        <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="7-day outdoor spore release chart (0 to 100 scale)">
          ${yGrid}
          ${bars}
        </svg>
        ${summaryHtml}
      `;
    }
  }

  if (tableEl) {
    if (!days.length) {
      tableEl.innerHTML = "";
    } else {
      const roomHeaders = rooms
        .map((r) => `<th scope="col">${escapeHtml(r?.name || r?.id || "Room")}</th>`)
        .join("");

      const rowsHtml = days
        .map((day, idx) => {
          const peak = Math.round(Number(day?.peakIndex ?? 0));
          const level = day?.level || sporeLevel(day?.peakIndex);
          const roomCells = rooms
            .map((r) => {
              const rDays = Array.isArray(r?.days) ? r.days : [];
              const match = rDays.find((rd) => rd?.date === day?.date) || rDays[idx];
              const val = Math.round(Number(match?.peakIndex ?? 0));
              return `<td>${val}</td>`;
            })
            .join("");
          return `
            <tr>
              <td>${escapeHtml(day?.date || "")}</td>
              <td>${peak}</td>
              <td>${escapeHtml(level)}</td>
              ${roomCells}
            </tr>
          `;
        })
        .join("");

      tableEl.innerHTML = `
        <table class="data-table">
          <caption>7-day outdoor and room peak spore release index (0–100)</caption>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Outdoor peak</th>
              <th scope="col">Level</th>
              ${roomHeaders}
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      `;
    }
  }

  if (roomsEl) {
    const lines = rooms.map((r) => {
      const name = r?.name || r?.id || "Room";
      const peak = Math.round(Number(r?.peakIndex ?? 0));
      const level = r?.level || sporeLevel(r?.peakIndex);
      const timeStr = formatPeakTime(r?.peakTime);
      const text = timeStr
        ? `${name} - ${level} - peak ${peak} at ${timeStr}`
        : `${name} - ${level} - peak ${peak}`;
      return `<div class="spore-room-line">${escapeHtml(text)}</div>`;
    });

    const noteHtml = sporecast.note
      ? `<p class="card-sub">${escapeHtml(sporecast.note)}</p>`
      : "";

    roomsEl.innerHTML = `${lines.join("")}${noteHtml}`;
  }
}
