const element = id => document.getElementById(id);
const ticker = element("ticker");
const canvas = element("chart");
const ctx = canvas.getContext("2d");
const averages = [...document.querySelectorAll("[data-days]")];
const colors = { close: "#72e5c3", 20: "#f4bd72", 50: "#8ab9ff", 200: "#e3a7f4" };
const price = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const toDate = iso => new Date(iso + "T00:00:00Z");
const isoDate = date => date.toISOString().slice(0, 10);
const formatDate = (iso, options = { dateStyle: "medium" }) =>
  toDate(iso).toLocaleDateString(undefined, { ...options, timeZone: "UTC" });

let catalog = [];
let bars = [];
let series = [];
let active;
let selection = null;
let plotLeft;
let plotWidth;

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
  element("plot").hidden = true;
  selection = null;
  if (!instrument.last_date) {
    element("status").textContent = "No daily prices have been loaded for this ticker.";
    return;
  }
  element("status").textContent = "Loading daily prices…";
  const [start, end] = bounds(instrument);
  const query = new URLSearchParams({ tickers: instrument.symbol, start, end });
  const windows = averages.filter(input => input.checked).map(input => input.dataset.days);
  try {
    const [prices, ...transforms] = await Promise.allSettled([
      get(`/daily-prices?${query}`, signal),
      ...windows.map(days => get(`/daily-prices/transform?${query}&transform=moving_average&days=${days}`, signal)),
    ]);
    if (signal.aborted) return;
    if (prices.status === "rejected") throw prices.reason;
    bars = prices.value;
    if (!bars.length) {
      element("status").textContent = "No daily prices in this date range.";
      return;
    }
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
    element("coverage").textContent = `${formatDate(bars[0].trade_date)} – ${formatDate(latest.trade_date)} · ${bars.length} sessions`;
    element("status").textContent = [
      missing.length && `Insufficient history for ${missing.join(", ")}.`,
      failed.length && `Could not load ${failed.join(", ")}.`,
    ].filter(Boolean).join(" ");
    element("plot").hidden = false;
    inspect();
  } catch (error) {
    if (!signal.aborted) element("status").textContent = `Could not load daily prices. ${error.message}.`;
  }
}

function draw() {
  if (element("plot").hidden) return;
  const { width, height } = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  ctx.scale(ratio, ratio);
  ctx.font = "13px system-ui";
  const volume = element("volume").checked;
  const top = 20;
  const right = width - 10;
  const bottom = height - 29;
  const priceBottom = volume ? bottom - 85 : bottom;
  let low = Infinity;
  let high = -Infinity;
  for (const { values } of series) {
    for (const value of values) {
      if (value === undefined) continue;
      low = Math.min(low, value);
      high = Math.max(high, value);
    }
  }
  const padding = (high - low || Math.abs(high) || 1) * .08;
  low -= padding;
  high += padding;
  plotLeft = Math.ceil(Math.max(ctx.measureText(price.format(low)).width, ctx.measureText(price.format(high)).width)) + 13;
  plotWidth = right - plotLeft;
  const x = i => bars.length === 1 ? plotLeft + plotWidth / 2 : plotLeft + i * plotWidth / (bars.length - 1);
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
    const maxVolume = bars.reduce((max, bar) => Math.max(max, bar.volume ?? 0), 0);
    guide(plotLeft, bottom, right, bottom);
    ctx.fillText("Vol", plotLeft - 7, volumeTop + 8);
    if (maxVolume) ctx.fillText(compact.format(maxVolume), plotLeft - 7, volumeTop + 25);
    const barWidth = Math.min(12, Math.max(1, plotWidth / bars.length * .7));
    ctx.fillStyle = "#4b8f89";
    bars.forEach((bar, i) => {
      const barHeight = maxVolume ? (bar.volume ?? 0) / maxVolume * (bottom - volumeTop) : 0;
      ctx.fillRect(x(i) - barWidth / 2, bottom - barHeight, barWidth, barHeight);
    });
  }
  ctx.fillStyle = "#a6bac8";
  const ticks = Math.min(bars.length, Math.max(2, Math.floor(plotWidth / 155) + 1));
  for (let i = 0; i < ticks; i++) {
    const index = ticks === 1 ? 0 : Math.round(i * (bars.length - 1) / (ticks - 1));
    ctx.textAlign = ticks === 1 ? "center" : i === 0 ? "left" : i === ticks - 1 ? "right" : "center";
    ctx.fillText(formatDate(bars[index].trade_date), x(index), bottom + 22);
  }
  for (const { key, values } of series) {
    ctx.strokeStyle = ctx.fillStyle = colors[key];
    ctx.lineWidth = key === "close" ? 2 : 1.5;
    ctx.beginPath();
    values.forEach((value, i) => {
      if (value === undefined) return;
      if (values[i - 1] === undefined) ctx.moveTo(x(i), y(value));
      else ctx.lineTo(x(i), y(value));
      if (values[i - 1] === undefined && values[i + 1] === undefined) {
        ctx.fillRect(x(i) - 2, y(value) - 2, 4, 4);
      }
    });
    ctx.stroke();
  }
  if (selection !== null) guide(x(selection), top, x(selection), bottom, "#a6bac8");
}

function inspect() {
  draw();
  const index = selection ?? bars.length - 1;
  const bar = bars[index];
  const values = series.filter(({ values }) => values[index] !== undefined)
    .map(({ label, values }) => `${label} ${price.format(values[index])}`);
  if (element("volume").checked && bar.volume != null) values.push(`Volume ${compact.format(bar.volume)}`);
  element("inspection").textContent = [formatDate(bar.trade_date), ...values].join(" · ");
}

canvas.addEventListener("pointermove", event => {
  const x = event.clientX - canvas.getBoundingClientRect().left;
  selection = Math.max(0, Math.min(bars.length - 1, Math.round((x - plotLeft) / plotWidth * (bars.length - 1))));
  inspect();
});
canvas.addEventListener("pointerleave", () => {
  selection = null;
  inspect();
});
canvas.addEventListener("keydown", event => {
  if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
  event.preventDefault();
  const current = selection ?? bars.length - 1;
  selection = Math.max(0, Math.min(bars.length - 1, current + (event.key === "ArrowLeft" ? -1 : 1)));
  inspect();
});
new ResizeObserver(draw).observe(canvas);
ticker.addEventListener("change", loadChart);
element("ranges").addEventListener("change", () => { if (ticker.value) loadChart(); });
for (const input of averages) input.addEventListener("change", () => { if (ticker.value) loadChart(); });
element("volume").addEventListener("change", () => { if (!element("plot").hidden) inspect(); });

try {
  catalog = await get("/tickers?include_us=true");
  for (const { symbol, sector } of catalog) {
    ticker.add(new Option(sector ? `${symbol} · ${sector}` : symbol, symbol));
  }
  if (catalog.length) {
    const requested = new URLSearchParams(location.search).get("ticker");
    ticker.value = (catalog.find(item => item.symbol === requested)
      ?? catalog.find(item => item.last_date) ?? catalog[0]).symbol;
    ticker.disabled = false;
    await loadChart();
  } else {
    element("status").textContent = "No configured tickers.";
  }
} catch (error) {
  element("status").textContent = `Could not load configured tickers. ${error.message}.`;
}
