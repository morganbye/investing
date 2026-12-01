import { checkAlerts, checkAlertsOnOpen, refreshMarketData } from "./alert-check.js";

const rules = {
  crossover: {
    name: "20/200 bullish crossover",
    description: "Alert when SMA 20 crosses above SMA 200 on a daily close.",
    alert: "SMA 20 crossed above SMA 200",
  },
  rollover: {
    name: "20-day SMA rollover",
    description: "Sell signal after two consecutive sessions with a falling SMA 20 and closes below it, following a rise over the preceding week of trading.",
    alert: "Sell signal · SMA 20 rolled over",
  },
  bearish_crossover: {
    name: "20/50 bearish crossover",
    description: "Sell alert when SMA 50 crosses above SMA 20 on a daily close.",
    alert: "Sell signal · SMA 50 crossed above SMA 20",
  },
  heartbeat: {
    name: "Heartbeat exit",
    description: "Alert when a daily close breaks below support or above resistance after repeated swings within a 30-session range.",
  },
};

const status = document.querySelector("#alert-status");
const alerts = document.querySelector("#alerts");
const alertWindow = document.querySelector("#alert-window");
const watchlist = document.querySelector("#watchlist");
const heartbeatRangeStatus = document.querySelector("#heartbeat-range-status");
const template = document.querySelector("#watch-template");
const dateFormatter = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });
const priceFormatter = new Intl.NumberFormat(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const dateLabel = date => dateFormatter.format(new Date(date + "T00:00:00Z"));
function chartUrl(ticker, rule, date) {
  const query = new URLSearchParams({ ticker });
  if (rule === "heartbeat") {
    query.set("heartbeat", "1");
    if (date) query.set("date", date);
  } else if (rule === "bearish_crossover") {
    query.set("sma50", "1");
    if (date) query.set("date", date);
  } else {
    query.set("sma200", "1");
  }
  return `/chart?${query}`;
}

function watchCard(watch) {
  const card = template.content.cloneNode(true);
  const rule = rules[watch.rule];
  const link = card.querySelector("a");
  link.href = chartUrl(watch.ticker, watch.rule);
  link.textContent = watch.ticker;
  card.querySelector(".rule-name").textContent = watch.rule === "heartbeat" ? "Heartbeat watch" : rule.name;
  card.querySelector(".rule").textContent = rule.description;
  if (watch.as_of) {
    const readings = [["Close", watch.close]];
    if (watch.rule === "heartbeat") {
      readings.push(["Support", watch.heartbeat?.support], ["Resistance", watch.heartbeat?.resistance]);
    } else if (watch.rule === "bearish_crossover") {
      readings.push(["SMA 20", watch.sma20], ["SMA 50", watch.sma50]);
    } else {
      readings.push(["SMA 20", watch.sma20], ["SMA 200", watch.sma200]);
    }
    card.querySelector(".readings").textContent = readings
      .filter(([, value]) => value != null)
      .map(([label, value]) => `${label} ${priceFormatter.format(value)}`).join(" · ");
    const readiness = watch.ready ? "" : " · More history needed";
    card.querySelector(".as-of").textContent = `Latest stored close · ${dateLabel(watch.as_of)}${readiness}`;
  } else {
    card.querySelector(".as-of").textContent = "No stored daily closes";
  }
  return card;
}

function alertItem({ ticker, rule, date, heartbeat_exits }) {
  const item = document.createElement("li");
  const link = document.createElement("a");
  link.href = chartUrl(ticker, rule, date);
  link.textContent = ticker;
  const signal = document.createElement("strong");
  signal.className = rule;
  const direction = heartbeat_exits?.[date];
  if (rule === "heartbeat") {
    const labels = { below: "Heartbeat closed below support", above: "Heartbeat closed above resistance" };
    signal.textContent = labels[direction] ?? "Heartbeat exit";
    signal.classList.toggle("downside", direction === "below");
  } else {
    signal.textContent = rules[rule].alert;
  }
  item.append(link, " · ", signal, ` · ${dateLabel(date)}`);
  return item;
}

const ruleForm = document.querySelector("#rules-form");
const ruleFields = document.querySelector("#rules");
const ruleStatus = document.querySelector("#rules-status");
const saveButton = ruleForm.querySelector("button");
const ruleTemplate = document.querySelector("#rule-template");

function ruleEditor(rule, settings, catalog) {
  const fields = ruleTemplate.content.cloneNode(true);
  const editor = fields.querySelector("fieldset");
  editor.dataset.rule = rule;
  editor.querySelector("legend").textContent = rules[rule].name;
  editor.querySelector(".rule-enabled").checked = settings.enabled;

  const scope = editor.querySelector(".rule-scope");
  const tickers = editor.querySelector(".rule-tickers");
  scope.value = settings.tickers === "all" ? "all" : "specific";
  tickers.hidden = scope.value === "all";
  scope.addEventListener("change", () => { tickers.hidden = scope.value === "all"; });
  const selected = new Set(settings.tickers === "all" ? [] : settings.tickers);
  for (const { symbol } of catalog) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.value = symbol;
    input.checked = selected.has(symbol);
    label.append(input, symbol);
    tickers.append(label);
  }
  return fields;
}

async function loadRules() {
  try {
    const [response, catalogResponse] = await Promise.all([
      fetch("/recommendations/rules", { cache: "no-store" }),
      fetch("/tickers?include_us=true", { cache: "no-store" }),
    ]);
    if (!response.ok || !catalogResponse.ok) throw new Error("Could not load settings.");
    const [config, catalog] = await Promise.all([response.json(), catalogResponse.json()]);
    const uniqueCatalog = [...new Map(catalog.map(item => [item.symbol, item])).values()];
    ruleFields.replaceChildren(...Object.keys(rules).map(rule =>
      ruleEditor(rule, config[rule] ?? { enabled: false, tickers: "all" }, uniqueCatalog)
    ));
    saveButton.disabled = false;
    ruleStatus.textContent = "";
  } catch {
    ruleStatus.textContent = "Could not load alert settings. Reload the page to try again.";
  }
}

ruleForm.addEventListener("submit", async event => {
  event.preventDefault();
  const editors = [...ruleFields.querySelectorAll("[data-rule]")];
  const config = {};
  for (const editor of editors) {
    const rule = editor.dataset.rule;
    const scope = editor.querySelector(".rule-scope");
    const tickers = scope.value === "all" ? "all" : [...editor.querySelectorAll(".rule-tickers input:checked")]
      .map(input => input.value);
    if (tickers.length === 0) {
      ruleStatus.textContent = `Choose at least one ticker for ${rules[rule].name}.`;
      editor.querySelector(".rule-tickers input")?.focus();
      return;
    }
    config[rule] = { enabled: editor.querySelector(".rule-enabled").checked, tickers };
  }

  saveButton.disabled = true;
  for (const editor of editors) editor.disabled = true;
  ruleStatus.textContent = "Saving rules…";
  try {
    const response = await fetch("/recommendations/rules", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rules: config }),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      const message = typeof body?.detail === "string" ? body.detail : "Could not save alert settings.";
      throw new Error(message);
    }
    ruleStatus.textContent = "Rules saved.";
    checkWatchlist();
  } catch (error) {
    ruleStatus.textContent = error.message;
  } finally {
    for (const editor of editors) editor.disabled = false;
    saveButton.disabled = false;
  }
});

let nextCheck;
let needsRefresh = true;
let checking = false;
let checkAgain = false;

async function checkWatchlist() {
  if (checking) {
    checkAgain = true;
    return;
  }
  clearTimeout(nextCheck);
  checking = true;
  try {
    if (needsRefresh) {
      status.textContent = "Waiting for the market data refresh…";
      needsRefresh = !await refreshMarketData();
      if (needsRefresh) {
        status.textContent = "Alert checks are waiting for a successful refresh. Retrying in one minute.";
        return;
      }
    }
    if (watchlist.childElementCount === 0 && !watchlist.textContent) {
      status.textContent = "Checking alert rules…";
    }
    const days = alertWindow.value;
    const watches = await checkAlerts(days);
    if (days !== alertWindow.value) return;
    const events = watches.flatMap(watch => watch.alerts.map(date => ({ ...watch, date })));
    events.sort((a, b) => b.date.localeCompare(a.date));
    const summary = events.length
      ? `${events.length} ${events.length === 1 ? "signal" : "signals"} in the last ${days} days.`
      : `No signals in the last ${days} days.`;
    if (status.textContent !== summary) status.textContent = summary;
    alerts.replaceChildren(...events.map(alertItem));
    alerts.hidden = events.length === 0;
    const currentWatches = watches.filter(watch =>
      watch.rule !== "heartbeat" || (watch.heartbeat && !watch.heartbeat.exit_direction)
    );
    heartbeatRangeStatus.hidden = !watches.some(watch => watch.rule === "heartbeat")
      || currentWatches.some(watch => watch.rule === "heartbeat");
    heartbeatRangeStatus.textContent = "No active heartbeat ranges at the latest stored closes.";
    watchlist.replaceChildren(...currentWatches.map(watchCard));
    if (!watches.length) watchlist.textContent = "No active rules.";
  } catch {
    status.textContent = "Could not check for new signals. Retrying in one minute.";
  } finally {
    checking = false;
    nextCheck = setTimeout(checkWatchlist, checkAgain ? 0 : 60_000);
    checkAgain = false;
  }
}

alertWindow.addEventListener("change", () => {
  alerts.hidden = true;
  status.textContent = "Loading alerts for the selected period…";
  checkWatchlist();
});

loadRules();
checkAlertsOnOpen(() => {
  needsRefresh = true;
  checkWatchlist();
});
