const songId = songIdFromPath();
const listEl = document.getElementById("versions-list");
const emptyEl = document.getElementById("empty-state");
const audio = document.getElementById("audio");

const soundUrls = new Map();
const soundPromises = new Map();
let activeButton = null;
let activeLabel = "";
let stopAt = 0;
let frameHandle = 0;

function loadSound(url) {
  if (!soundPromises.has(url)) {
    soundPromises.set(
      url,
      fetch(url)
        .then((response) => response.blob())
        .then((blob) => {
          const objectUrl = URL.createObjectURL(blob);
          soundUrls.set(url, objectUrl);
          return objectUrl;
        }),
    );
  }
  return soundPromises.get(url);
}

function waitMetadata(element) {
  if (element.readyState >= 1) {
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    element.addEventListener("loadedmetadata", resolve, { once: true });
  });
}

function stopPreview() {
  if (frameHandle) {
    cancelAnimationFrame(frameHandle);
    frameHandle = 0;
  }
  audio.pause();
  if (activeButton) {
    activeButton.textContent = activeLabel;
    activeButton.ariaPressed = "false";
    activeButton = null;
    activeLabel = "";
  }
}

function watchPreview() {
  if (!activeButton) {
    frameHandle = 0;
    return;
  }
  if (!audio.paused && audio.currentTime >= stopAt) {
    stopPreview();
    return;
  }
  frameHandle = requestAnimationFrame(watchPreview);
}

async function togglePreview(button, label, soundUrl, startAt, endAt) {
  if (activeButton === button) {
    stopPreview();
    return;
  }
  stopPreview();
  activeButton = button;
  activeLabel = label;
  stopAt = endAt;
  button.textContent = "Stop";
  button.ariaPressed = "true";

  const objectUrl = await loadSound(soundUrl);
  if (activeButton !== button) {
    return;
  }
  if (audio.src !== objectUrl) {
    audio.src = objectUrl;
    await waitMetadata(audio);
  }
  if (activeButton !== button) {
    return;
  }
  audio.currentTime = Math.min(startAt, audio.duration || startAt);
  await audio.play();
  if (activeButton === button && !frameHandle) {
    frameHandle = requestAnimationFrame(watchPreview);
  }
}

function findPeakBar(version) {
  let peakIndex = 0;
  let peakFret = -1;
  version.bars.forEach((bar, index) => {
    if (bar.highest_fret != null && bar.highest_fret > peakFret) {
      peakFret = bar.highest_fret;
      peakIndex = index;
    }
  });
  return { peakIndex, peakBar: version.bars[peakIndex] ?? null };
}

function buildCard(song, version, index, sharedMaxFret) {
  const card = fromTemplate("version-card");
  card.ariaLabel = version.line;
  card.querySelector("h2").textContent = version.line;
  card.querySelector(".distance").textContent = version.distance;
  card.querySelector(".fret").textContent = String(version.highest_fret);
  card.querySelector(".moves").textContent = String(version.hand_moves);
  card.querySelector(".suggested").hidden = !(index === 0 && song.versions.length === 2);

  const openLink = card.querySelector(".open-tab");
  openLink.href =
    version.version === "closest"
      ? `/song/${song.id}/tab?version=closest`
      : `/song/${song.id}/tab`;
  if (index === 0) {
    openLink.classList.add("primary");
  }

  const { peakIndex, peakBar } = findPeakBar(version);
  const hearButton = card.querySelector(".hear-bar");
  if (version.sounds && peakBar) {
    const label = `Hear bar ${peakBar.number}`;
    const fromBar = version.bars[Math.max(0, peakIndex - 1)];
    const toBar = version.bars[Math.min(version.bars.length - 1, peakIndex + 1)];
    const startAt = Math.max(0, fromBar.start);
    const endAt = toBar.end;
    hearButton.hidden = false;
    hearButton.textContent = label;
    loadSound(version.sounds.both);
    hearButton.addEventListener("click", () =>
      togglePreview(hearButton, label, version.sounds.both, startAt, endAt),
    );
  }

  drawFretAxis(card.querySelector(".fret-axis"), sharedMaxFret, 252, 18);
  const mapSvg = card.querySelector(".neck-map");
  mapSvg.setAttribute(
    "aria-label",
    peakBar
      ? `${version.line}, highest fret ${version.highest_fret} in bar ${peakBar.number}`
      : version.line,
  );
  drawNeckMap(mapSvg, version.bars, sharedMaxFret, 252, {
    sectionRx: 14,
    labelDx: 10,
    labelY: 269,
    dottedLines: true,
    spotIndex: peakBar ? peakIndex : -1,
    spotLabel: `Up to fret ${version.highest_fret}`,
  });

  return card;
}

audio.addEventListener("ended", stopPreview);
addEventListener("pagehide", () => {
  stopPreview();
  for (const url of soundUrls.values()) {
    URL.revokeObjectURL(url);
  }
});

async function showVersions() {
  const answer = await fetch(`/api/songs/${songId}`);
  if (!answer.ok) {
    document.getElementById("song-nav").hidden = true;
    showSongNotice(emptyEl, "This song could not be read.", "Go back to Songs and try again.");
    return;
  }
  const song = await answer.json();
  fillSongHeader(song, "versions");

  if (!song.versions.length) {
    showSongNotice(emptyEl, "This song has no tab yet.", "Make it on the Songs page.");
    return;
  }

  const heading = document.getElementById("versions-heading");
  const summary = document.getElementById("versions-summary");
  if (song.versions.length === 1) {
    heading.textContent = "One version";
    summary.textContent =
      "No other hand shape is closer to the recording and still about as easy.";
  } else {
    heading.textContent = "Pick the version you want to play";
    summary.textContent = "Both keep every melody note.";
  }

  const sharedMaxFret = Math.max(1, ...song.versions.map((item) => item.highest_fret));
  const cards = song.versions.map((version, index) =>
    buildCard(song, version, index, sharedMaxFret),
  );
  listEl.replaceChildren(...cards);
  document.getElementById("versions-intro").hidden = false;
  document.getElementById("versions-foot").hidden = false;
}

showVersions();
