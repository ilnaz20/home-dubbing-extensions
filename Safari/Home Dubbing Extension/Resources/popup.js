const ext = globalThis.browser ?? chrome;
const byId = (id) => document.getElementById(id);
const status = byId("status");
const controls = ["prepare", "attach", "demo"].map(byId);

(async () => {
  const values = await ext.storage.local.get(["endpoint", "token", "voice"]);
  if (values.endpoint) byId("api").value = values.endpoint;
  if (values.token) byId("token").value = values.token;
  if (values.voice) byId("voice").value = values.voice;
})().catch((error) => { status.textContent = error.message; });

function endpoint() {
  const url = new URL(byId("api").value.trim());
  if (url.username || url.password || url.search || url.hash
      || (url.protocol !== "https:" && !(url.protocol === "http:" && url.hostname === "127.0.0.1"))) {
    throw new Error("Укажи HTTPS-адрес API или локальный http://127.0.0.1.");
  }
  return url.href.replace(/\/$/, "");
}

async function connection() {
  const base = endpoint();
  const url = new URL(base);
  const scope = url.protocol + "//" + url.hostname + "/*";
  if (!await ext.permissions.request({origins: [scope]})) {
    throw new Error("Разреши расширению доступ к адресу API.");
  }
  const token = byId("token").value.trim();
  if (!token) throw new Error("Введи токен API.");
  const voice = byId("voice").value;
  await ext.storage.local.set({endpoint: base, token, voice});
  return {base, token, voice};
}

async function api(config, path, init = {}) {
  const response = await fetch(config.base + path, {
    ...init,
    headers: {...init.headers, Authorization: "Bearer " + config.token},
    credentials: "omit", redirect: "error", cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error ?? "Ответ сервера " + response.status);
  }
  return response;
}

function youtubeId(address) {
  const url = new URL(address ?? "https://invalid.invalid");
  if (url.protocol !== "https:") return "";
  const id = ["www.youtube.com", "youtube.com", "m.youtube.com"].includes(url.hostname)
    && url.pathname === "/watch" ? url.searchParams.get("v") : "";
  return /^[a-zA-Z0-9_-]{11}$/.test(id ?? "") ? id : "";
}

async function connectTrack(config, tab, job) {
  const path = "/api/jobs/" + job;
  const result = await (await api(config, path)).json();
  if (result.status === "processing") {
    status.textContent = "Озвучка готовится. Открой расширение позже и нажми «Подключить дорожку».";
    return;
  }
  if (result.status === "error") throw new Error(result.error);
  const response = await api(config, path + "/audio");
  const bytes = new Uint8Array(await response.arrayBuffer());
  let raw = "";
  for (let start = 0; start < bytes.length; start += 8192) {
    raw += String.fromCharCode(...bytes.subarray(start, start + 8192));
  }
  const inserted = await ext.scripting.executeScript({
    target: {tabId: tab.id},
    func: mountDubbing,
    args: [btoa(raw)],
  });
  if (!inserted.some(({result: found}) => found)) {
    throw new Error("Открой вкладку с обычным HTML5-видео и повтори.");
  }
  status.textContent = "Нажми «Включить русский звук» на странице видео.";
}

for (const control of controls) {
  control.addEventListener("click", async () => {
    controls.forEach((element) => { element.disabled = true; });
    status.textContent = "";
    try {
      if (control.id === "demo") {
        await ext.tabs.create({url: endpoint() + "/demo"});
        return;
      }
      const config = await connection();
      const [tab] = await ext.tabs.query({active: true, currentWindow: true});
      if (!tab?.id || !tab.url) throw new Error("Открой вкладку с видео.");
      const storageKey = "job:" + config.base + ":" + tab.id;
      if (control.id === "attach") {
        const entry = (await ext.storage.local.get(storageKey))[storageKey];
        const job = entry?.url === tab.url ? entry.id : tab.url === config.base + "/demo" ? "demo" : "";
        if (!job) throw new Error("Сначала нажми «Перевести» на этой вкладке.");
        await connectTrack(config, tab, job);
        return;
      }
      const file = byId("file").files[0];
      const id = file ? "" : youtubeId(tab.url);
      const kind = file ? file.name.split(".").pop().toLowerCase() : "youtube";
      if (!file && !id) throw new Error("Выбери файл или открой ролик YouTube.");
      const response = await api(config, "/api/jobs", {
        method: "POST",
        headers: {"X-Media-Kind": kind, "X-Voice": config.voice},
        body: file ?? id,
      });
      const {job} = await response.json();
      await ext.storage.local.set({[storageKey]: {url: tab.url, id: job}});
      status.textContent = "Озвучка готовится. Нажми «Подключить дорожку», когда она будет готова.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      controls.forEach((element) => { element.disabled = false; });
    }
  });
}
