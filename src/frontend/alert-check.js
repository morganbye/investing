const alertCount = document.querySelector("#recommendation-alert-count");

const refreshStatus = document.querySelector("#market-refresh-status");
let refreshPending;

export function refreshMarketData() {
  if (!refreshPending) {
    refreshStatus.hidden = false;
    refreshStatus.textContent = "Refreshing market data…";
    refreshPending = fetch("/daily-prices/refresh?reuse_recent=true", { method: "POST" })
      .then(response => {
        if (!response.ok) throw new Error(`Market data refresh failed (${response.status})`);
        refreshStatus.hidden = true;
        return true;
      })
      .catch(() => {
        refreshStatus.textContent = "Could not refresh market data. Showing saved prices.";
        return false;
      })
      .finally(() => { refreshPending = undefined; });
  }
  return refreshPending;
}

export async function checkAlerts(days = 28) {
  const query = new URLSearchParams({ days });
  const response = await fetch(`/recommendations?${query}`, { cache: "no-store" });
  if (!response.ok) throw new Error(`Alert check failed (${response.status})`);
  const watches = await response.json();
  const count = watches.reduce((total, watch) => total + watch.alerts.length, 0);
  alertCount.textContent = count ? ` · ${count} ${count === 1 ? "alert" : "alerts"}` : "";
  return watches;
}

export function checkAlertsOnOpen(check) {
  window.addEventListener("pageshow", event => {
    if (event.persisted) check();
  });
  check();
}

export function checkNavigationAlerts() {
  checkAlertsOnOpen(async () => {
    if (await refreshMarketData()) {
      await checkAlerts().catch(() => { alertCount.textContent = ""; });
    } else {
      alertCount.textContent = "";
    }
  });
}
