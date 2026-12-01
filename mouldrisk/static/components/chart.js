import { escapeHtml, formatDayShort, formatLevelLabel } from "./format.js";

function pathFromPoints(points) {
  return points
    .map((pt, idx) => `${idx === 0 ? "M" : "L"}${pt[0].toFixed(1)},${pt[1].toFixed(1)}`)
    .join(" ");
}

export function renderSurfaceChart(chartEl, tableEl, readoutEl, room, outdoor) {
  if (!chartEl || !room) return;
  const hours = room.hours || [];
  if (!hours.length) {
    chartEl.innerHTML = "<p class=\"card-sub\">No hourly data available.</p>";
    return;
  }

  const W = 880;
  const H = 250;
  const padL = 44;
  const padR = 16;
  const padT = 18;
  const padB = 34;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const minRh = 40;
  const maxRh = 102;

  const xFor = (i) => padL + (i / Math.max(1, hours.length - 1)) * plotW;
  const yFor = (rh) => {
    const clamped = Math.max(minRh, Math.min(maxRh, rh));
    return padT + (1 - (clamped - minRh) / (maxRh - minRh)) * plotH;
  };

  const gridLines = [50, 75, 80, 90, 100].map((v) => {
    const y = yFor(v).toFixed(1);
    return `
      <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--line)" stroke-width="1" />
      <text x="${padL - 8}" y="${Number(y) + 4}" text-anchor="end" fill="var(--muted)" font-size="11" font-family="var(--font-mono)">${v}%</text>
    `;
  }).join("");

  // Day dividers and date labels
  const dayTicks = [];
  for (let i = 0; i < hours.length; i += 24) {
    const x = xFor(i).toFixed(1);
    const label = formatDayShort(hours[i].time.slice(0, 10));
    dayTicks.push(`
      <line x1="${x}" y1="${padT}" x2="${x}" y2="${H - padB}" stroke="var(--line)" stroke-dasharray="3,4" stroke-width="1" />
      <text x="${Number(x) + 4}" y="${H - 12}" fill="var(--muted)" font-size="11" font-family="var(--font-mono)">${escapeHtml(label)}</text>
    `);
  }

  // Condensation shaded bands
  const stepW = plotW / Math.max(1, hours.length);
  const condRects = hours
    .map((h, i) => {
      if (!h.condensing) return "";
      const x = (padL + i * stepW).toFixed(1);
      return `<rect x="${x}" y="${padT}" width="${Math.max(stepW, 2).toFixed(1)}" height="${plotH}" fill="var(--danger)" fill-opacity="0.22" />`;
    })
    .join("");

  const surfPts = hours.map((h, i) => [xFor(i), yFor(h.surfaceRh)]);
  const critPts = hours.map((h, i) => [xFor(i), yFor(h.critRh ?? 80)]);

  const surfPath = pathFromPoints(surfPts);
  const critPath = pathFromPoints(critPts);
  const areaPath = `${surfPath} L${xFor(hours.length - 1).toFixed(1)},${(H - padB).toFixed(1)} L${padL},${(H - padB).toFixed(1)} Z`;

  const sampleWatermark = outdoor && outdoor.sample
    ? `<text x="${W - padR - 4}" y="${padT + 14}" text-anchor="end" fill="var(--warn)" font-size="11" font-family="var(--font-mono)">${escapeHtml(outdoor.source)}</text>`
    : "";

  chartEl.innerHTML = `
    <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="168-hour surface relative humidity chart for ${escapeHtml(room.name)}">
      ${gridLines}
      ${dayTicks.join("")}
      ${condRects}
      <path d="${areaPath}" fill="var(--accent)" fill-opacity="0.12" />
      <path d="${critPath}" fill="none" stroke="var(--warn)" stroke-width="2" stroke-dasharray="6,4" />
      <path d="${surfPath}" fill="none" stroke="var(--accent)" stroke-width="2.2" />
      ${sampleWatermark}
    </svg>
  `;

  if (readoutEl) {
    readoutEl.textContent = `${room.name}: peak ${room.peakSurfaceRh.toFixed(1)}% surface RH · ${room.condensationHours} condensation hours · mean wall ${room.meanSurfaceC.toFixed(1)} °C · indoor dew point ${room.indoorDewC.toFixed(1)} °C`;
  }

  if (tableEl) {
    const rowsHtml = (room.days || []).map((d) => `
      <tr>
        <td>${escapeHtml(d.date)}</td>
        <td>${d.condensationHours} h</td>
        <td>${Number(d.minSurfaceC).toFixed(1)} °C</td>
        <td>${Number(d.peakSurfaceRh).toFixed(1)}%</td>
        <td>${Number(d.indexEnd).toFixed(2)}</td>
        <td>${escapeHtml(d.actionType)}</td>
      </tr>
    `).join("");

    tableEl.innerHTML = `
      <table class="data-table">
        <caption>7-day surface humidity summary for ${escapeHtml(room.name)} (${escapeHtml(formatLevelLabel(room.level))})</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Condensation</th>
            <th scope="col">Min wall °C</th>
            <th scope="col">Peak surface RH</th>
            <th scope="col">Mould index</th>
            <th scope="col">Action</th>
          </tr>
        </thead>
        <tbody>${rowsHtml}</tbody>
      </table>
    `;
  }
}

export function renderSevenDayStrip(container, rooms, selectedRoomId, onSelectRoom) {
  if (!container) return;
  if (!rooms || !rooms.length) {
    container.innerHTML = "";
    return;
  }

  const days = rooms[0].days || [];
  const headerCells = days.map((d) => `<span>${escapeHtml(formatDayShort(d.date))}</span>`).join("");

  const rowsHtml = rooms.map((r) => {
    const isActive = r.id === selectedRoomId;
    const cells = (r.days || []).map((d) => {
      const h = Number(d.condensationHours || 0);
      const cls = h === 0 ? "c-zero" : h >= 6 ? "c-high" : "c-low";
      return `<div class="strip-cell ${cls}" title="${escapeHtml(r.name)} ${escapeHtml(d.date)}: ${h} h condensation">${h}h</div>`;
    }).join("");
    return `
      <div class="strip-row">
        <button type="button" class="strip-room-btn ${isActive ? "is-active" : ""}" data-strip-room="${escapeHtml(r.id)}">
          ${escapeHtml(r.name)}
        </button>
        ${cells}
      </div>
    `;
  }).join("");

  container.innerHTML = `
    <div class="strip-header">
      <span>Room</span>
      ${headerCells}
    </div>
    ${rowsHtml}
  `;

  container.querySelectorAll("[data-strip-room]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const rid = btn.getAttribute("data-strip-room");
      if (rid && onSelectRoom) onSelectRoom(rid);
    });
  });
}

export function renderDriversChart(chartEl, tableEl, outdoor) {
  if (!chartEl || !outdoor || !Array.isArray(outdoor.hours) || !outdoor.hours.length) return;
  const hours = outdoor.hours;
  const W = 420;
  const H = 148;
  const padL = 36;
  const padR = 12;
  const padT = 14;
  const padB = 26;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const dews = hours.map((h) => Number(h.dewC));
  const minD = Math.floor(Math.min(...dews) - 1);
  const maxD = Math.ceil(Math.max(...dews) + 1);
  const spanD = Math.max(1, maxD - minD);
  const maxRain = Math.max(1.0, ...hours.map((h) => Number(h.precipMm || 0)));

  const xFor = (i) => padL + (i / Math.max(1, hours.length - 1)) * plotW;
  const yDew = (d) => padT + (1 - (d - minD) / spanD) * plotH;

  const dewPath = pathFromPoints(hours.map((h, i) => [xFor(i), yDew(Number(h.dewC))]));
  const stepW = Math.max(1.5, plotW / hours.length);
  const rainBars = hours
    .map((h, i) => {
      const r = Number(h.precipMm || 0);
      if (r <= 0) return "";
      const bh = (r / maxRain) * (plotH * 0.65);
      const y = H - padB - bh;
      return `<rect x="${(padL + i * stepW).toFixed(1)}" y="${y.toFixed(1)}" width="${stepW.toFixed(1)}" height="${bh.toFixed(1)}" fill="var(--accent)" fill-opacity="0.55" />`;
    })
    .join("");

  const midD = Math.round((minD + maxD) / 2);
  const yTicks = [minD, midD, maxD].map((v) => {
    const y = yDew(v).toFixed(1);
    return `
      <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--line)" stroke-width="1" />
      <text x="${padL - 6}" y="${Number(y) + 4}" text-anchor="end" fill="var(--muted)" font-size="10" font-family="var(--font-mono)">${v}°</text>
    `;
  }).join("");

  const dayLabels = [];
  for (let i = 0; i < hours.length; i += 48) {
    const x = xFor(i).toFixed(1);
    dayLabels.push(`<text x="${x}" y="${H - 8}" fill="var(--muted)" font-size="10" font-family="var(--font-mono)">${escapeHtml(formatDayShort(hours[i].time.slice(0, 10)))}</text>`);
  }

  chartEl.innerHTML = `
    <svg class="chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="7-day outdoor dew point and rainfall sparkline">
      ${yTicks}
      ${rainBars}
      <path d="${dewPath}" fill="none" stroke="var(--accent-2)" stroke-width="2" />
      ${dayLabels.join("")}
    </svg>
  `;

  if (tableEl) {
    const dailyRows = [];
    for (let i = 0; i < hours.length; i += 24) {
      const slice = hours.slice(i, i + 24);
      if (!slice.length) continue;
      const dVals = slice.map((h) => Number(h.dewC));
      const tVals = slice.map((h) => Number(h.tempC));
      const rain = slice.reduce((acc, h) => acc + Number(h.precipMm || 0), 0);
      dailyRows.push(`
        <tr>
          <td>${escapeHtml(slice[0].time.slice(0, 10))}</td>
          <td>${Math.min(...tVals).toFixed(1)}–${Math.max(...tVals).toFixed(1)} °C</td>
          <td>${Math.min(...dVals).toFixed(1)}–${Math.max(...dVals).toFixed(1)} °C</td>
          <td>${rain.toFixed(1)} mm</td>
        </tr>
      `);
    }
    tableEl.innerHTML = `
      <table class="data-table">
        <caption>7-day outdoor temperature, dew point, and rainfall</caption>
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">Temp</th>
            <th scope="col">Dew point</th>
            <th scope="col">Rain</th>
          </tr>
        </thead>
        <tbody>${dailyRows.join("")}</tbody>
      </table>
    `;
  }
}
