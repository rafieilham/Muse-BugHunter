const $ = (id) => document.getElementById(id);

async function loadSettings() {
  const cfg = await chrome.storage.local.get({
    bridgeUrl: "http://127.0.0.1:8765",
    bridgeToken: "",
    scopePath: "",
    guardEnabled: true
  });
  $("bridgeUrl").value = cfg.bridgeUrl;
  $("bridgeToken").value = cfg.bridgeToken;
  $("scopePath").value = cfg.scopePath;
  $("guardEnabled").checked = cfg.guardEnabled;
}

async function checkHealth() {
  const res = await chrome.runtime.sendMessage({ type: "HEALTH" });
  if (res && res.status === "ok") {
    $("status").textContent = `Bridge AKTIF (${res.skills_count} skill, scope: ${res.active_scope || "belum disetel"})`;
    $("status").style.background = "#dcfce7";
  } else {
    $("status").textContent = "Bridge OFFLINE — jalankan scripts/start-muse-bridge.sh";
    $("status").style.background = "#fee2e2";
  }
}

$("saveBtn").addEventListener("click", async () => {
  await chrome.storage.local.set({
    bridgeUrl: $("bridgeUrl").value.trim(),
    bridgeToken: $("bridgeToken").value.trim(),
    scopePath: $("scopePath").value.trim(),
    guardEnabled: $("guardEnabled").checked
  });
  await checkHealth();
});

$("classifyBtn").addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.url) return;
  const res = await chrome.runtime.sendMessage({ type: "CLASSIFY_URL", url: tab.url });
  const matches = Object.keys((res && res.matches) || {});
  $("results").innerHTML = matches.length
    ? "<b>Rekomendasi skill untuk tab ini:</b><br>" + matches.map(s => renderSkillRow(s)).join("")
    : "Tidak ada kecocokan pola URL khusus pada tab ini.";
  bindInjectButtons();
});

function renderSkillRow(name) {
  return `<div class="skill-item"><span>${name}</span><button class="inject-btn" data-skill="${name}">Muat ke Muse</button></div>`;
}

function bindInjectButtons() {
  document.querySelectorAll(".inject-btn").forEach(btn => {
    btn.addEventListener("click", async () => {
      const name = btn.dataset.skill;
      const data = await chrome.runtime.sendMessage({ type: "FETCH_SKILL", name });
      if (!data || !data.content) {
        alert("Gagal memuat skill: " + (data && data.error ? data.error : "unknown"));
        return;
      }
      const promptBlock = `[MUSE-BUGHUNTER SKILL: ${name}]\n\n${data.content}`;
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tab && tab.id) {
        chrome.tabs.sendMessage(tab.id, { type: "INJECT_PROMPT", text: promptBlock }, (resp) => {
          if (chrome.runtime.lastError || !(resp && resp.injected)) {
            navigator.clipboard.writeText(promptBlock).catch(() => {});
            btn.textContent = "Disalin!";
          } else {
            btn.textContent = "Dimuat!";
          }
        });
      }
    });
  });
}

let timer = null;
$("skillSearch").addEventListener("input", () => {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const q = $("skillSearch").value.trim();
    const res = await chrome.runtime.sendMessage({ type: "LIST_SKILLS", query: q });
    const list = (res && res.skills) || [];
    if (!list.length) {
      $("results").textContent = "Skill tidak ditemukan.";
      return;
    }
    $("results").innerHTML = list.slice(0, 20).map(s => renderSkillRow(s.name)).join("");
    bindInjectButtons();
  }, 200);
});

loadSettings().then(checkHealth);
