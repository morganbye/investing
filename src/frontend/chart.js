import { checkNavigationAlerts, refreshMarketData } from "./alert-check.js";

checkNavigationAlerts();

const element = id => document.getElementById(id);
const ticker = element("ticker");
const canvas = element("chart");
const ctx = canvas.getContext("2d");
const heartbeatToggle = element("heartbeat");
const plot = element("plot");
const zoomIn = element("zoom-in");
const zoomOut = element("zoom-out");
const resetZoom = element("reset-zoom");
const pan = element("pan");
const MIN_ZOOM_SESSIONS = 5;
const params = new URLSearchParams(location.search);
const averages = [...document.querySelectorAll("[data-days]")];
const candlestickMode = () => document.querySelector("[name=chart-style]:checked").value === "candlesticks";
const colors = { close: "#72e5c3", 20: "#f4bd72", 50: "#8ab9ff", 200: "#e3a7f4" };
const heartbeatColors = { support: "#8ab9ff", resistance: "#f4bd72" };
const price = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const toDate = iso => new Date(iso + "T00:00:00Z");
const isoDate = date => date.toISOString().slice(0, 10);
const formatDate = (iso, options = { dateStyle: "medium" }) =>
  toDate(iso).toLocaleDateString(undefined, { ...options, timeZone: "UTC" });

let catalog = [];
let bars = [];
let candles = [];
let series = [];
let heartbeatLevels = new Map();
let requestedSession = params.get("date");
let active;
let selection = null;
let hoveredSession = null;
let first = 0;
let count = 0;
let loadedQuery;
let firstSessionX;
let sessionSpacing;

function candleFor(bar) {
  if ([bar.open_price, bar.high_price, bar.low_price].some(value => value == null)) return null;
  return {
    open: Number(bar.open_price),
    high: Number(bar.high_price),
    low: Number(bar.low_price),
    close: Number(bar.close_price),
  };
}

async function get(url, signal) {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
}

function bounds(instrument) {
  const range = document.querySelector("[name=range]:checked").value;
  const end = toDate(instrument.last_date);
  end.setUTCDate(end.getUTCDate() + 1);
  if (range === "all") return [instrument.first_date, isoDate(end)];
  const start = new Date(end);
  start.setUTCDate(1);
  start.setUTCMonth(start.getUTCMonth() - Number(range));
  const lastDay = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0)).getUTCDate();
  start.setUTCDate(Math.min(end.getUTCDate(), lastDay));
  return [instrument.first_date > isoDate(start) ? instrument.first_date : isoDate(start), isoDate(end)];
}

async function loadChart() {
  active?.abort();
  const controller = new AbortController();
  active = controller;
  const { signal } = controller;
  const instrument = catalog.find(item => item.symbol === ticker.value);
  element("instrument").textContent = instrument.symbol;
  element("sector").textContent = instrument.sector || "";
  for (const id of ["close", "change", "coverage"]) element(id).textContent = "";
  plot.hidden = true;
  hoveredSession = null;
  if (!instrument.last_date) {
    element("status").textContent = "No daily prices have been loaded for this ticker.";
    return;
  }
  element("status").textContent = "Loading daily prices…";
  const [start, end] = bounds(instrument);
  const query = new URLSearchParams({ tickers: instrument.symbol, start, end });
  const windows = averages.filter(input => input.checked).map(input => input.dataset.days);
  try {
    const heartbeatQuery = new URLSearchParams({ ticker: instrument.symbol, start, end });
    const [prices, heartbeat, ...transforms] = await Promise.allSettled([
      get(`/daily-prices?${query}`, signal),
      heartbeatToggle.checked ? get(`/daily-prices/heartbeat?${heartbeatQuery}`, signal) : [],
      ...windows.map(days => get(`/daily-prices/transform?${query}&transform=moving_average&days=${days}`, signal)),
    ]);
    if (signal.aborted) return;
    if (prices.status === "rejected") throw prices.reason;
    bars = prices.value;
    if (!bars.length) {
      element("status").textContent = "No daily prices in this date range.";
      return;
    }
    if (loadedQuery !== query.toString() || first + count > bars.length || count === 0) {
      first = 0;
      count = bars.length;
      selection = null;
    }
    loadedQuery = query.toString();
    candles = bars.map(candleFor);
    heartbeatLevels = new Map(heartbeat.status === "fulfilled"
      ? heartbeat.value.map(level => [level.trade_date, level]) : []);
    element("heartbeat-legend").hidden = heartbeatLevels.size === 0;
    series = [{ key: "close", label: "Close", values: bars.map(bar => Number(bar.close_price)) }];
    const missing = [];
    const failed = [];
    transforms.forEach((result, index) => {
      const days = windows[index];
      const label = `SMA ${days}`;
      if (result.status === "rejected") {
        failed.push(label);
        return;
      }
      if (!result.value.length) missing.push(label);
      const byDate = new Map(result.value.map(point => [point.trade_date, Number(point.value)]));
      series.push({ key: days, label, values: bars.map(bar => byDate.get(bar.trade_date)) });
    });
    const latest = bars.at(-1);
    const previous = bars.at(-2);
    element("close").textContent = `${price.format(latest.close_price)} ${latest.quote_currency}`;
    if (previous && Number(previous.close_price) > 0) {
      const change = Number(latest.close_price) / Number(previous.close_price) - 1;
      element("change").textContent = new Intl.NumberFormat(undefined, {
        style: "percent", maximumFractionDigits: 2, signDisplay: "exceptZero",
      }).format(change) + " vs. previous close";
      element("change").style.color = change < 0 ? "#ffaaa5" : colors.close;
    }
    element("status").textContent = [
      missing.length && `Insufficient history for ${missing.join(", ")}.`,
      failed.length && `Could not load ${failed.join(", ")}.`,
      heartbeat.status === "rejected" && "Could not load heartbeat levels.",
      heartbeatToggle.checked && heartbeat.status === "fulfilled" && !heartbeatLevels.size
        && "No qualifying heartbeat ranges in this date range.",
    ].filter(Boolean).join(" ");
    if (requestedSession) {
      const index = bars.findIndex(bar => bar.trade_date === requestedSession);
      if (index >= 0) selection = index;
      requestedSession = null;
    }
    plot.hidden = false;
    updateViewport();
  } catch (error) {
    if (!signal.aborted) element("status").textContent = `Could not load daily prices. ${error.message}.`;
  }
}

function updateViewport() {
  hoveredSession = null;
  const last = first + count - 1;
  if (selection !== null && (selection < first || selection > last)) selection = null;
  zoomIn.disabled = count <= MIN_ZOOM_SESSIONS;
  zoomOut.disabled = resetZoom.disabled = count === bars.length;
  element("pan-control").hidden = count === bars.length;
  pan.max = bars.length - count;
  pan.value = first;
  element("coverage").textContent = `${formatDate(bars[first].trade_date)} – ${formatDate(bars[last].trade_date)} · ${count} sessions`;
  inspect();
}

function zoom(factor) {
  if (plot.hidden) return;
  const nextCount = Math.min(bars.length, Math.max(MIN_ZOOM_SESSIONS, Math.round(count * factor)));
  if (nextCount === count) return;
  if (hoveredSession !== null) selection = hoveredSession;
  const anchor = selection ?? first + (count - 1) / 2;
  const position = (anchor - first) / Math.max(1, count - 1);
  first = Math.max(0, Math.min(bars.length - nextCount, Math.round(anchor - position * (nextCount - 1))));
  count = nextCount;
  updateViewport();
}

function draw() {
  if (plot.hidden) return;
  const end = first + count;
  const visibleBars = bars.slice(first, end);
  const { width, height } = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  ctx.scale(ratio, ratio);
  ctx.font = "13px system-ui";
  const volume = element("volume").checked;
  const showCandles = candlestickMode();
  const top = 20;
  const right = width - 10;
  const bottom = height - 29;
  const priceBottom = volume ? bottom - 85 : bottom;
  let low = Infinity;
  let high = -Infinity;
  for (const { values } of series) {
    for (const value of values.slice(first, end)) {
      if (value === undefined) continue;
      low = Math.min(low, value);
      high = Math.max(high, value);
    }
  }
  if (showCandles) {
    for (const candle of candles.slice(first, end)) {
      if (!candle) continue;
      low = Math.min(low, candle.low, candle.open);
      high = Math.max(high, candle.high, candle.open);
    }
  }
  for (const bar of visibleBars) {
    const level = heartbeatLevels.get(bar.trade_date);
    if (!level) continue;
    low = Math.min(low, Number(level.support));
    high = Math.max(high, Number(level.resistance));
  }
  const padding = (high - low || Math.abs(high) || 1) * .08;
  low -= padding;
  high += padding;
  const plotLeft = Math.ceil(Math.max(ctx.measureText(price.format(low)).width, ctx.measureText(price.format(high)).width)) + 13;
  const plotWidth = Math.max(1, right - plotLeft);
  sessionSpacing = plotWidth / (showCandles ? count : Math.max(1, count - 1));
  firstSessionX = plotLeft + (count === 1 || showCandles ? sessionSpacing / 2 : 0);
  const x = i => firstSessionX + (i - first) * sessionSpacing;
  const y = value => priceBottom - (value - low) / (high - low) * (priceBottom - top);
  const guide = (x1, y1, x2, y2, color = "#30424e") => {
    ctx.strokeStyle = color;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
  };
  ctx.fillStyle = "#a6bac8";
  ctx.textAlign = "right";
  for (let i = 0; i <= 4; i++) {
    const value = low + (high - low) * i / 4;
    guide(plotLeft, y(value), right, y(value));
    ctx.fillText(price.format(value), plotLeft - 7, y(value) + 4);
  }
  if (volume) {
    const volumeTop = priceBottom + 22;
    const maxVolume = visibleBars.reduce((max, bar) => Math.max(max, bar.volume ?? 0), 0);
    guide(plotLeft, bottom, right, bottom);
    ctx.fillText("Vol", plotLeft - 7, volumeTop + 8);
    if (maxVolume) ctx.fillText(compact.format(maxVolume), plotLeft - 7, volumeTop + 25);
    const barWidth = Math.min(12, Math.max(1, plotWidth / count * .7));
    ctx.fillStyle = "#4b8f89";
    visibleBars.forEach((bar, i) => {
      const barHeight = maxVolume ? (bar.volume ?? 0) / maxVolume * (bottom - volumeTop) : 0;
      ctx.fillRect(x(first + i) - barWidth / 2, bottom - barHeight, barWidth, barHeight);
    });
  }
  ctx.fillStyle = "#a6bac8";
  const ticks = Math.min(count, Math.max(2, Math.floor(plotWidth / 155) + 1));
  for (let i = 0; i < ticks; i++) {
    const index = first + (ticks === 1 ? 0 : Math.round(i * (count - 1) / (ticks - 1)));
    ctx.textAlign = ticks === 1 ? "center" : i === 0 ? "left" : i === ticks - 1 ? "right" : "center";
    const tickX = ticks === 1 ? x(index) : i === 0 ? plotLeft : i === ticks - 1 ? right : x(index);
    ctx.fillText(formatDate(bars[index].trade_date), tickX, bottom + 22);
  }
  if (showCandles) {
    const bodyWidth = Math.min(48, sessionSpacing * .8);
    ctx.lineWidth = Math.min(1, sessionSpacing);
    for (let i = first; i < end; i++) {
      const candle = candles[i];
      const center = x(i);
      if (!candle) {
        ctx.fillStyle = "#a6bac8";
        ctx.fillRect(center - bodyWidth / 2, y(series[0].values[i]) - 1, bodyWidth, 2);
        continue;
      }
      const color = candle.close < candle.open ? "#ffaaa5" : colors.close;
      guide(center, y(candle.high), center, y(candle.low), color);
      const openY = y(candle.open);
      const closeY = y(candle.close);
      ctx.fillStyle = color;
      ctx.fillRect(center - bodyWidth / 2, Math.min(openY, closeY), bodyWidth, Math.max(1, Math.abs(openY - closeY)));
    }
  }
  for (const { key, values } of series) {
    if (showCandles && key === "close") continue;
    ctx.strokeStyle = ctx.fillStyle = colors[key];
    ctx.lineWidth = key === "close" ? 2 : 1.5;
    ctx.beginPath();
    for (let i = first; i < end; i++) {
      const value = values[i];
      if (value === undefined) continue;
      const startsLine = i === first || values[i - 1] === undefined;
      if (startsLine) ctx.moveTo(x(i), y(value));
      else ctx.lineTo(x(i), y(value));
      if (startsLine && (i === end - 1 || values[i + 1] === undefined)) {
        ctx.fillRect(x(i) - 2, y(value) - 2, 4, 4);
      }
    }
    ctx.stroke();
  }
  ctx.lineWidth = 1.5;
  ctx.setLineDash([5, 3]);
  for (const [key, color] of Object.entries(heartbeatColors)) {
    ctx.strokeStyle = color;
    ctx.beginPath();
    let previous;
    const halfWidth = Math.max(2, sessionSpacing / 2);
    for (let index = first; index < end; index++) {
      const bar = bars[index];
      const value = heartbeatLevels.get(bar.trade_date)?.[key];
      if (value !== undefined) {
        const height = y(Number(value));
        if (value !== previous) ctx.moveTo(Math.max(plotLeft, x(index) - halfWidth), height);
        ctx.lineTo(Math.min(right, x(index) + halfWidth), height);
      }
      previous = value;
    }
    ctx.stroke();
  }
  ctx.setLineDash([]);
  for (let index = first; index < end; index++) {
    const bar = bars[index];
    const direction = heartbeatLevels.get(bar.trade_date)?.exit_direction;
    if (!direction) continue;
    ctx.fillStyle = direction === "below" ? "#ffaaa5" : colors.close;
    ctx.beginPath();
    ctx.arc(x(index), y(Number(bar.close_price)), 4, 0, 2 * Math.PI);
    ctx.fill();
  }
  const inspected = hoveredSession ?? selection;
  if (inspected !== null) {
    ctx.lineWidth = 1;
    guide(x(inspected), top, x(inspected), bottom, "#a6bac8");
  }
}

function inspect() {
  if (plot.hidden) return;
  draw();
  const index = hoveredSession ?? selection ?? first + count - 1;
  const bar = bars[index];
  const values = series.filter(({ values }) => values[index] !== undefined)
    .map(({ label, values }) => `${label} ${price.format(values[index])}`);
  if (candlestickMode()) {
    const candle = candles[index];
    if (candle) {
      values.unshift(`Open ${price.format(candle.open)}`, `High ${price.format(candle.high)}`, `Low ${price.format(candle.low)}`);
    } else {
      values.splice(1, 0, "Candlestick data unavailable");
    }
  }
  if (element("volume").checked && bar.volume != null) values.push(`Volume ${compact.format(bar.volume)}`);
  const heartbeat = heartbeatLevels.get(bar.trade_date);
  if (heartbeat) {
    values.push(`Support ${price.format(heartbeat.support)}`, `Resistance ${price.format(heartbeat.resistance)}`);
    if (heartbeat.exit_direction) {
      values.push(heartbeat.exit_direction === "below" ? "Closed below support" : "Closed above resistance");
    }
  }
  element("inspection").textContent = [formatDate(bar.trade_date), ...values].join(" · ");
}

function sessionAtPointer(event) {
  const x = event.clientX - canvas.getBoundingClientRect().left;
  return first + Math.max(0, Math.min(count - 1, Math.round((x - firstSessionX) / sessionSpacing)));
}
canvas.addEventListener("pointermove", event => {
  hoveredSession = sessionAtPointer(event);
  inspect();
});
canvas.addEventListener("pointerleave", () => {
  hoveredSession = null;
  inspect();
});
canvas.addEventListener("click", event => {
  selection = sessionAtPointer(event);
  inspect();
});
canvas.addEventListener("keydown", event => {
  if (plot.hidden) return;
  if (["+", "=", "-"].includes(event.key)) {
    event.preventDefault();
    zoom(event.key === "-" ? 2 : .5);
    return;
  }
  if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
  event.preventDefault();
  const current = hoveredSession ?? selection ?? first + count - 1;
  hoveredSession = null;
  selection = Math.max(first, Math.min(first + count - 1, current + (event.key === "ArrowLeft" ? -1 : 1)));
  inspect();
});
zoomIn.addEventListener("click", () => zoom(.5));
zoomOut.addEventListener("click", () => zoom(2));
resetZoom.addEventListener("click", () => {
  first = 0;
  count = bars.length;
  updateViewport();
});
pan.addEventListener("input", () => {
  first = Number(pan.value);
  updateViewport();
});
new ResizeObserver(draw).observe(canvas);
ticker.addEventListener("change", () => {
  requestedSession = null;
  loadChart();
});
heartbeatToggle.addEventListener("change", () => { if (ticker.value) loadChart(); });
element("ranges").addEventListener("change", () => { if (ticker.value) loadChart(); });
element("chart-style").addEventListener("change", () => { if (!element("plot").hidden) inspect(); });
for (const input of averages) input.addEventListener("change", () => { if (ticker.value) loadChart(); });
element("volume").addEventListener("change", () => { if (!element("plot").hidden) inspect(); });

try {
  await refreshMarketData();
  catalog = await get("/tickers?include_us=true");
  for (const { symbol, sector } of catalog) {
    ticker.add(new Option(sector ? `${symbol} · ${sector}` : symbol, symbol));
  }
  if (catalog.length) {
    const requested = params.get("ticker");
    ticker.value = (catalog.find(item => item.symbol === requested)
      ?? catalog.find(item => item.last_date) ?? catalog[0]).symbol;
    heartbeatToggle.checked = params.get("heartbeat") === "1";
    for (const input of averages) {
      if (params.get(`sma${input.dataset.days}`) === "1") input.checked = true;
    }
    ticker.disabled = false;
    await loadChart();
  } else {
    element("status").textContent = "No configured tickers.";
  }
} catch (error) {
  element("status").textContent = `Could not load configured tickers. ${error.message}.`;
}
