// Muse-BugHunter Content Script
// 1. Shows a non-intrusive OUT-OF-SCOPE warning bar on out-of-scope domains when guard is active.
// 2. On muse.ai, allows one-click injection of fetched SKILL.md or /command text into the prompt box.

(() => {
  const BANNER_ID = "muse-bughunter-scope-banner";

  function showOutOfScopeBanner(reason) {
    let el = document.getElementById(BANNER_ID);
    if (!el) {
      el = document.createElement("div");
      el.id = BANNER_ID;
      Object.assign(el.style, {
        position: "fixed",
        top: "0",
        left: "0",
        right: "0",
        zIndex: "2147483647",
        background: "#b91c1c",
        color: "#ffffff",
        fontFamily: "system-ui, sans-serif",
        fontSize: "13px",
        fontWeight: "600",
        padding: "8px 14px",
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        boxShadow: "0 2px 6px rgba(0,0,0,0.35)"
      });
      document.documentElement.appendChild(el);
    }
    el.textContent = "MUSE-BUGHUNTER GUARD: OUT-OF-SCOPE — Jangan uji atau klik aset ini. (" + (reason || "default deny") + ")";
    const btn = document.createElement("button");
    btn.textContent = "Tutup";
    Object.assign(btn.style, {
      marginLeft: "12px",
      background: "#ffffff",
      color: "#991b1b",
      border: "none",
      borderRadius: "4px",
      padding: "2px 8px",
      cursor: "pointer",
      fontWeight: "700"
    });
    btn.onclick = () => el.remove();
    el.appendChild(btn);
  }

  function removeBanner() {
    const el = document.getElementById(BANNER_ID);
    if (el) el.remove();
  }

  function injectPromptText(text) {
    const target =
      document.querySelector("textarea") ||
      document.querySelector("[contenteditable='true']");
    if (!target) {
      navigator.clipboard.writeText(text).catch(() => {});
      return { injected: false, copiedToClipboard: true };
    }
    if (target.tagName === "TEXTAREA") {
      const prev = target.value || "";
      target.value = prev ? prev + "\n\n" + text : text;
      target.dispatchEvent(new Event("input", { bubbles: true }));
    } else {
      target.focus();
      target.textContent = (target.textContent || "") + "\n\n" + text;
      target.dispatchEvent(new Event("input", { bubbles: true }));
    }
    return { injected: true, copiedToClipboard: false };
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === "MUSE_SCOPE_STATUS") {
      if (msg.inScope) removeBanner();
      else showOutOfScopeBanner(msg.reason);
      sendResponse({ ok: true });
      return;
    }
    if (msg.type === "INJECT_PROMPT") {
      sendResponse(injectPromptText(msg.text || ""));
      return;
    }
  });
})();
