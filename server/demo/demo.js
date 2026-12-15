document.querySelector("#prepare").addEventListener("click", async (event) => {
  const status = document.querySelector("#status");
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const response = await fetch("demo/dub.mp3", {credentials: "omit", redirect: "error"});
    if (!response.ok) throw new Error("Не удалось загрузить демонстрационную дорожку.");
    const bytes = new Uint8Array(await response.arrayBuffer());
    let raw = "";
    for (let start = 0; start < bytes.length; start += 8192) {
      raw += String.fromCharCode(...bytes.subarray(start, start + 8192));
    }
    if (!await mountDubbing(btoa(raw))) throw new Error("Плеер не найден.");
    status.textContent = "Нажми «Включить русский звук».";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
