export function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function formatLevelLabel(level) {
  const map = {
    severe: "Severe",
    high: "High",
    moderate: "Moderate",
    low: "Low",
  };
  return map[level] || "Low";
}

export function formatIndexBand(index, band) {
  const idx = Number(index ?? 0).toFixed(1);
  const b = Number(band ?? 1).toFixed(2).replace(/0$/, "");
  return `${idx} ± ${b}`;
}

export function formatDayShort(isoDate) {
  if (!isoDate) return "";
  const [y, m, d] = isoDate.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  return `${days[dt.getUTCDay()]} ${String(d).padStart(2, "0")}`;
}

export function formatWeekday(isoDate) {
  if (!isoDate) return "";
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  return days[dt.getUTCDay()];
}

export function formatTimeRange(startIso, endIso, todayDate = null) {
  if (!startIso || !endIso) return "—";
  const range = `${startIso.slice(11, 16)}–${endIso.slice(11, 16)}`;
  const startDate = startIso.slice(0, 10);
  if (todayDate && startDate !== todayDate.slice(0, 10)) {
    return `${formatWeekday(startDate)} ${range}`;
  }
  return range;
}

export function formatTimestampShort(iso) {
  if (!iso) return "";
  return iso.replace("T", " ").slice(0, 16);
}

export function formatDataBadge(outdoor) {
  if (!outdoor) {
    return { text: "No data", isStale: true };
  }
  if (outdoor.sample) {
    const datePart = (outdoor.fetchedAt || "2026-12-02").slice(0, 10);
    return {
      text: `Sample · ${datePart} (Melbourne)`,
      isStale: true,
    };
  }
  if (outdoor.stale) {
    const hrs = Math.max(1, Math.round(Number(outdoor.ageHours || 1)));
    return {
      text: `Cached ${hrs} h ago · ${formatTimestampShort(outdoor.fetchedAt)}`,
      isStale: true,
    };
  }
  return {
    text: `${outdoor.source || "Open-Meteo"} · ${formatTimestampShort(outdoor.fetchedAt)}`,
    isStale: false,
  };
}
