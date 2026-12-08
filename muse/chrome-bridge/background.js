// Muse-BugHunter Chrome Extension MV3 — Background Service Worker
// Performs deterministic fail-closed scope checks against the local bridge (127.0.0.1:8765).

const DEFAULT_CFG = {
  bridgeUrl: "http://127.0.0.1:8765",
  bridgeToken: "",
  scopePath: "",
  guardEnabled: true
};

async function getConfig() {
  const stored = await chrome.storage.local.get(DEFAULT_CFG);
  return { ...DEFAULT_CFG, ...stored };
}

function authHeaders(token) {
  const h = { "Content-Type": "application/json" };
  if (token) h["Authorization"] = "Bearer " + token;
  return h;
}

async function checkTabScope(tabId, url) {
  if (!url || !/^https?:\/\//i.test(url)) {
    chrome.action.setBadgeText({ tabId, text: "" });
    return;
  }
  const cfg = await getConfig();
  if (!cfg.guardEnabled) {
    chrome.action.setBadgeText({ tabId, text: "OFF" });
    chrome.action.setBadgeBackgroundColor({ tabId, color: "#6b7280" });
    return;
  }

  // Never block muse.ai itself or loopback management UI
  try {
    const u = new URL(url);
    if (u.hostname === "muse.ai" || u.hostname === "127.0.0.1" || u.hostname === "localhost") {
      chrome.action.setBadgeText({ tabId, text: "MUSE" });
      chrome.action.setBadgeBackgroundColor({ tabId, color: "#2563eb" });
      return;
    }
  } catch {
    return;
  }

  try {
    const body = { targets: [url] };
    if (cfg.scopePath) {
      if (cfg.scopePath.endsWith(".json")) body.scope_file = cfg.scopePath;
      else body.scope_md = cfg.scopePath;
    }
    const resp = await fetch(cfg.bridgeUrl.replace(/\/$/, "") + "/api/scope/check", {
      method: "POST",
      headers: authHeaders(cfg.bridgeToken),
      body: JSON.stringify(body)
    });
    const data = await resp.json();
    const ok = Boolean(data.all_in_scope);
    chrome.action.setBadgeText({ tabId, text: ok ? "IN" : "OUT" });
    chrome.action.setBadgeBackgroundColor({ tabId, color: ok ? "#16a34a" : "#dc2626" });

    chrome.tabs.sendMessage(tabId, {
      type: "MUSE_SCOPE_STATUS",
      inScope: ok,
      url,
      reason: (data.results && data.results[0] && data.results[0].reason) || data.error || ""
    }).catch(() => {});
  } catch (err) {
    chrome.action.setBadgeText({ tabId, text: "ERR" });
    chrome.action.setBadgeBackgroundColor({ tabId, color: "#d97706" });
  }
}

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.url || changeInfo.status === "complete") {
    checkTabScope(tabId, tab.url);
  }
});

chrome.tabs.onActivated.addListener(async ({ tabId }) => {
  try {
    const tab = await chrome.tabs.get(tabId);
    checkTabScope(tabId, tab.url);
  } catch {}
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    const cfg = await getConfig();
    const base = cfg.bridgeUrl.replace(/\/$/, "");
    if (msg.type === "FETCH_SKILL") {
      const r = await fetch(base + "/api/skill/" + encodeURIComponent(msg.name), {
        headers: authHeaders(cfg.bridgeToken)
      });
      sendResponse(await r.json());
      return;
    }
    if (msg.type === "LIST_SKILLS") {
      const q = msg.query ? "?query=" + encodeURIComponent(msg.query) : "";
      const r = await fetch(base + "/api/skills" + q, {
        headers: authHeaders(cfg.bridgeToken)
      });
      sendResponse(await r.json());
      return;
    }
    if (msg.type === "FETCH_COMMAND") {
      const r = await fetch(base + "/api/command/" + encodeURIComponent(msg.name), {
        headers: authHeaders(cfg.bridgeToken)
      });
      sendResponse(await r.json());
      return;
    }
    if (msg.type === "CLASSIFY_URL") {
      const r = await fetch(base + "/api/classify", {
        method: "POST",
        headers: authHeaders(cfg.bridgeToken),
        body: JSON.stringify({ url: msg.url })
      });
      sendResponse(await r.json());
      return;
    }
    if (msg.type === "HEALTH") {
      const r = await fetch(base + "/health");
      sendResponse(await r.json());
      return;
    }
    sendResponse({ error: "Unknown message type" });
  })().catch(e => sendResponse({ error: String(e) }));
  return true;
});
