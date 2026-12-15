async function mountDubbing(encoded) {
  const videos = Array.from(document.querySelectorAll("video"));
  const video = videos.sort((left, right) => {
    const area = (element) => element.clientWidth * element.clientHeight;
    return area(right) - area(left);
  })[0];
  if (!video) return false;

  document.querySelector("[data-home-dubbing]")?.dispatchEvent(new Event("dispose"));
  const button = document.createElement("button");
  button.dataset.homeDubbing = "";
  button.type = "button";
  button.textContent = "Включить русский звук";
  Object.assign(button.style, {
    position: "fixed", right: "20px", bottom: "32px", zIndex: "2147483647",
    color: "#fff", background: "#155e63", border: "1px solid #ffffff80",
    borderRadius: "10px", padding: "12px 16px", font: "600 14px system-ui", cursor: "pointer",
  });
  document.body.append(button);

  const events = new AbortController();
  const options = {signal: events.signal};
  let context;
  let buffer;
  let source;
  let anchor;
  let enabled = false;
  let oldVolume;
  let reducedVolume;
  let oldPage = location.href;
  let mediaSource = video.currentSrc;

  function stop() {
    if (!source) return;
    source.stop();
    source.disconnect();
    source = undefined;
  }

  function sync(force = false) {
    if (!enabled) return;
    if (video.paused || video.ended || video.seeking || video.readyState < 3) {
      stop();
      return;
    }
    const position = video.currentTime;
    if (position >= buffer.duration) {
      stop();
      return;
    }
    const expected = anchor && anchor.media + (context.currentTime - anchor.clock) * anchor.rate;
    if (source && !force && Math.abs(position - expected) < 0.30) return;
    stop();
    source = context.createBufferSource();
    source.buffer = buffer;
    source.playbackRate.value = video.playbackRate;
    source.connect(context.destination);
    source.start(0, position);
    anchor = {media: position, clock: context.currentTime, rate: video.playbackRate};
  }

  function disable() {
    stop();
    enabled = false;
    if (reducedVolume !== undefined && Math.abs(video.volume - reducedVolume) < 0.001) {
      video.volume = oldVolume;
    }
    reducedVolume = undefined;
    button.textContent = "Включить русский звук";
  }

  const watch = setInterval(() => {
    if (!video.isConnected || location.href !== oldPage || (mediaSource && mediaSource !== video.currentSrc)) {
      button.dispatchEvent(new Event("dispose"));
      return;
    }
    if (!mediaSource) mediaSource = video.currentSrc;
    sync();
  }, 250);

  button.addEventListener("dispose", () => {
    clearInterval(watch);
    disable();
    events.abort();
    context?.close().catch(() => {});
    button.remove();
  }, {once: true});

  for (const event of ["playing", "seeked", "ratechange"]) {
    video.addEventListener(event, () => sync(true), options);
  }
  for (const event of ["pause", "ended", "seeking", "waiting"]) {
    video.addEventListener(event, stop, options);
  }

  button.addEventListener("click", async () => {
    if (enabled) {
      disable();
      return;
    }
    button.disabled = true;
    try {
      context ??= new AudioContext();
      await context.resume();
      if (!buffer) {
        const bytes = Uint8Array.from(atob(encoded), (char) => char.charCodeAt(0));
        buffer = await context.decodeAudioData(bytes.buffer);
        encoded = "";
      }
      if (events.signal.aborted) return;
      oldVolume = video.volume;
      video.volume = oldVolume * 0.15;
      reducedVolume = video.volume;
      enabled = true;
      button.textContent = "Выключить русский звук";
      await video.play();
      sync(true);
    } catch (error) {
      disable();
      button.textContent = "Повторить запуск звука";
      console.warn("Домашняя озвучка", error);
    } finally {
      button.disabled = false;
    }
  });
  return true;
}
