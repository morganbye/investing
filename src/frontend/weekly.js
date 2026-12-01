import { checkNavigationAlerts, refreshMarketData } from "./alert-check.js";

checkNavigationAlerts();

const element = id => document.getElementById(id);
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });
const percent = new Intl.NumberFormat(undefined, {
  style: "percent", signDisplay: "exceptZero", maximumFractionDigits: 2,
});
const usd = new Intl.NumberFormat(undefined, {
  style: "currency", currency: "USD", currencyDisplay: "code",
  notation: "compact", maximumFractionDigits: 2,
});
const toDate = iso => new Date(iso + "T00:00:00Z");
const displayDate = iso => dateFormat.format(toDate(iso));

function shift(iso, days) {
  const date = toDate(iso);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

async function get(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
}

function heat(value, threshold) {
  if (value == null || value === 0) return "";
  const direction = value > 0 ? "up" : "down";
  return Math.abs(value) >= threshold ? direction + "-strong" : direction;
}

function tile(instrument, value, detail, color, symbol = instrument.symbol) {
  const item = document.createElement("li");
  const link = document.createElement(symbol ? "a" : "div");
  if (symbol) link.href = "/chart?" + new URLSearchParams({ ticker: symbol });
  link.className = color;
  const heading = document.createElement("h3");
  heading.textContent = instrument.sector || instrument.symbol;
  const metric = document.createElement("strong");
  metric.textContent = value;
  const caption = document.createElement("small");
  caption.textContent = [symbol, detail].filter(Boolean).join(" · ");
  link.append(heading, metric, caption);
  item.append(link);
  return item;
}

function dollarVolume(barsByDate, dates) {
  let total = 0;
  let sessions = 0;
  for (const date of dates) {
    const bar = barsByDate?.get(date);
    if (bar?.volume == null || bar.close_price == null) continue;
    total += bar.volume * Number(bar.close_price);
    sessions++;
  }
  return { total, sessions };
}

async function load() {
  const catalog = await get("/tickers");
  const latest = catalog.map(item => item.last_date).filter(Boolean).sort().at(-1);
  if (!latest) {
    element("week").textContent = "No daily prices have been loaded for the watchlist.";
    return;
  }
  const cutoff = shift(latest, -7);
  const priorCutoff = shift(latest, -14);
  const query = new URLSearchParams({ start: shift(latest, -21), end: shift(latest, 1) });
  const caSymbols = new Set(catalog.map(item => item.symbol));
  const usSymbols = new Set(catalog.map(item => item.us_equivalent).filter(Boolean));
  const symbols = new Set([...caSymbols, ...usSymbols]);
  for (const symbol of symbols) query.append("tickers", symbol);
  const bars = await get(`/daily-prices?${query}`);
  const caDates = new Set();
  const usDates = new Set();
  const byTicker = new Map([...symbols].map(symbol => [symbol, new Map()]));
  for (const bar of bars) {
    byTicker.get(bar.ticker).set(bar.trade_date, bar);
    if (caSymbols.has(bar.ticker)) caDates.add(bar.trade_date);
    if (usSymbols.has(bar.ticker)) usDates.add(bar.trade_date);
  }
  const closeDate = [...caDates].filter(date => date <= cutoff).sort().at(-1);
  const thisWeek = [...usDates].filter(date => date > cutoff);
  const priorWeek = [...usDates].filter(date => date > priorCutoff && date <= cutoff);

  element("week").textContent = `Seven days ending ${displayDate(latest)} · Latest stored trading session`;
  element("price-period").textContent = closeDate
    ? `${displayDate(closeDate)} – ${displayDate(latest)}` : "Previous close unavailable";
  element("volume-period").textContent = `${displayDate(shift(cutoff, 1))} – ${displayDate(latest)}`;
  for (const instrument of catalog) {
    const history = byTicker.get(instrument.symbol);
    const start = Number(history.get(closeDate)?.close_price);
    const end = Number(history.get(latest)?.close_price);
    const change = start > 0 && end > 0 ? end / start - 1 : null;
    const usHistory = byTicker.get(instrument.us_equivalent);
    const current = dollarVolume(usHistory, thisWeek);
    const prior = dollarVolume(usHistory, priorWeek);
    const activity = current.sessions > 0 && prior.total > 0
      ? (current.total / current.sessions) / (prior.total / prior.sessions) - 1 : null;
    let volumeDetail = "No U.S. equivalent configured";
    if (usHistory) {
      if (current.sessions === 0) {
        volumeDetail = "No U.S. volume data this week";
      } else {
        volumeDetail = `${usd.format(current.total)} · ${current.sessions} ${current.sessions === 1 ? "session" : "sessions"}`;
        if (activity == null) volumeDetail += " · Prior comparison unavailable";
      }
    }
    element("returns").append(tile(
      instrument, change == null ? "—" : percent.format(change),
      change == null ? "Missing closing price" : "", heat(change, .03),
    ));
    element("volumes").append(tile(
      instrument, activity == null ? "—" : percent.format(activity),
      volumeDetail, heat(activity, .25), instrument.us_equivalent,
    ));
  }
  element("maps").hidden = false;
}

try {
  await refreshMarketData();
  await load();
} catch (error) {
  element("week").textContent = `Could not load weekly market data. ${error.message}.`;
}
