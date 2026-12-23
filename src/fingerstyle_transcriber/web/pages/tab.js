const stringsY = [44, 68, 92, 116, 140, 164];
const roleLook = {
  melody: ["var(--melody)", 800, 29],
  bass: ["var(--bass)", 800, 29],
  accompaniment: ["var(--inner)", 500, 25],
  hit: ["var(--soft)", 500, 25],
};
const fileLabels = [
  ["pdf", "PDF"],
  ["gp5", "Guitar Pro"],
  ["musicxml", "MusicXML"],
  ["midi", "MIDI"],
  ["mp3", "MP3"],
  ["slow_mp3", "Slow MP3"],
];

const songId = songIdFromPath();
const barsEl = document.getElementById("tab-bars");
const emptyEl = document.getElementById("empty-state");
const playerEl = document.getElementById("player");
const controlsEl = document.getElementById("player-controls");
const noSoundEl = document.getElementById("no-sound");
const saveButton = document.getElementById("save-button");
const saveMenu = document.getElementById("save-menu");
const playButton = document.getElementById("play-button");
const playIcon = document.getElementById("play-icon");
const pauseIcon = document.getElementById("pause-icon");
const barLabel = document.getElementById("bar-label");
const timeLabel = document.getElementById("time-label");
const speedLabel = document.getElementById("speed-label");
const loopButton = document.getElementById("loop-button");
const scrubInput = document.getElementById("scrub");
const soundGroup = document.getElementById("sound-group");
const hardBarsEl = document.getElementById("hard-bars");
const audio = document.getElementById("audio");

let song = null;
let version = null;
let bars = [];
let barIndexByNumber = new Map();
let rhythmByNumber = new Map();
let mapState = null;
let totalSeconds = 0;

let currentBar = 1;
let currentAt = 0;
let currentTime = 0;
let speed = 100;
let activeSound = "both";
let loop = null;
let playing = false;
let swapCounter = 0;
let activeSwap = 0;
let drawnFirstIndex = -1;
let drawnCols = 0;
let drawnRows = 0;
let layoutCols = 4;
let barStyles = new Map();
let visibleCards = new Map();
let frameHandle = 0;
let mapBar = null;
let mapLoopKey = "";
let lastWidth = 0;

const textBoxes = new Map();
let measureSvg = null;
let measureText = null;

function measureBox(text, size, weight) {
  const key = `${weight}:${size}:${text}`;
  const cached = textBoxes.get(key);
  if (cached !== undefined) {
    return cached;
  }
  if (!measureSvg) {
    measureSvg = svgEl("svg", { class: "hidden-text", "aria-hidden": "true" });
    measureText = svgEl("text", { x: 100, y: 40, "text-anchor": "middle" });
    measureSvg.append(measureText);
    document.body.append(measureSvg);
  }
  measureText.setAttribute("font-size", size);
  measureText.setAttribute("font-weight", weight);
  measureText.textContent = text;
  const svgLeft = measureSvg.getBoundingClientRect().left + 100;
  const box = measureText.getBoundingClientRect();
  const extents = [svgLeft - box.left, box.right - svgLeft, box.width];
  textBoxes.set(key, extents);
  return extents;
}

function noteLabel(note) {
  return note.role === "hit" ? "\u00d7" : String(note.fret);
}

const minGap = 6.3;

function pairWidth(a, b, scale = 1) {
  const [, wa, ba] = roleLook[a.role] ?? roleLook.accompaniment;
  const [, wb, bb] = roleLook[b.role] ?? roleLook.accompaniment;
  const [, right] = measureBox(noteLabel(a), Math.max(18, ba * scale), wa);
  const [left] = measureBox(noteLabel(b), Math.max(18, bb * scale), wb);
  return right + left;
}

function chordPairWidth(prev, next, size) {
  const [, right, full] = measureBox(prev.name, size, 700);
  const [left] = measureBox(next.name, size, 700);
  return (prev.at === 0 ? full : right) + left;
}

function fitScale(items, minScale) {
  let scale = 1;
  for (const { room, minNeed, maxNeed } of items) {
    if (room >= maxNeed || maxNeed <= 0) {
      continue;
    }
    const ratio = maxNeed <= minNeed ? room / maxNeed : minScale + ((room - minNeed) / (maxNeed - minNeed)) * (1 - minScale);
    scale = Math.min(scale, ratio);
  }
  return Math.max(minScale, Math.min(1, scale));
}

function notePairs(bar) {
  const byString = new Map();
  for (const note of bar.notes) {
    if (note.tied) {
      continue;
    }
    if (!byString.has(note.string)) {
      byString.set(note.string, []);
    }
    byString.get(note.string).push(note);
  }
  const pairs = [];
  for (const list of byString.values()) {
    list.sort((a, b) => a.at - b.at);
    for (let index = 1; index < list.length; index++) {
      const gap = list[index].at - list[index - 1].at;
      if (gap > 0) {
        pairs.push([list[index - 1], list[index], (0.9 * gap) / Math.max(1, bar.length)]);
      }
    }
  }
  return pairs;
}

function fitTabLayout() {
  const width = barsEl.clientWidth;
  if (!bars.length || !width) {
    return;
  }
  let songBarWidth = 300;
  const pairsByBar = new Map();
  for (const bar of bars) {
    const pairs = notePairs(bar);
    pairsByBar.set(bar.number, pairs);
    for (const [a, b, frac] of pairs) {
      songBarWidth = Math.max(songBarWidth, (pairWidth(a, b, 1) + minGap) / frac);
    }
  }

  const maxCols = Math.max(1, Math.min(4, Math.floor(width / 300)));
  const rawCols = Math.floor(width / songBarWidth);
  layoutCols = maxCols >= 2 ? Math.max(2, Math.min(maxCols, rawCols)) : 1;
  const barWidth = width / layoutCols;
  barsEl.style.gridTemplateColumns = `repeat(${layoutCols}, minmax(0, 1fr))`;

  barStyles = new Map();
  for (const bar of bars) {
    const noteItems = pairsByBar.get(bar.number).map(([a, b, frac]) => ({
      room: barWidth * frac - minGap,
      minNeed: pairWidth(a, b, 18 / 29),
      maxNeed: pairWidth(a, b, 1),
    }));
    const noteScale = fitScale(noteItems, 18 / 29);

    const chords = [...bar.chords].sort((a, b) => a.at - b.at);
    const chordItems = [];
    for (let index = 1; index < chords.length; index++) {
      const prev = chords[index - 1];
      const next = chords[index];
      const x0 = prev.at === 0 ? 34 : barWidth * (0.075 + (0.9 * prev.at) / Math.max(1, bar.length));
      const x1 = barWidth * (0.075 + (0.9 * next.at) / Math.max(1, bar.length));
      chordItems.push({
        room: x1 - x0 - minGap,
        minNeed: chordPairWidth(prev, next, 13),
        maxNeed: chordPairWidth(prev, next, 18),
      });
    }
    const chordSize = 18 * fitScale(chordItems, 13 / 18);
    barStyles.set(bar.number, { noteScale, chordSize });
  }
}

function noteX(bar, at) {
  return `${7.5 + (at / Math.max(1, bar.length)) * 90}%`;
}

function buildRhythm(bar) {
  const starts = [...new Set(bar.notes.filter((note) => !note.tied).map((note) => note.at))].sort(
    (a, b) => a - b,
  );
  const groupSize = bar.meter === "4/4" ? 8 : 4;
  const groups = new Map();
  for (const at of starts) {
    const bucket = Math.floor(at / groupSize);
    if (!groups.has(bucket)) {
      groups.set(bucket, []);
    }
    groups.get(bucket).push(at);
  }
  const beams = [];
  for (const group of groups.values()) {
    if (group.length < 2) {
      continue;
    }
    beams.push({ a: noteX(bar, group[0]), b: noteX(bar, group[group.length - 1]), y: 194 });
    for (let index = 1; index < group.length; index++) {
      if (group[index] - group[index - 1] <= 1) {
        beams.push({ a: noteX(bar, group[index - 1]), b: noteX(bar, group[index]), y: 186.5 });
      }
    }
  }
  return { stems: starts.map((at) => noteX(bar, at)), beams };
}

function barByNumber(number) {
  const index = barIndexByNumber.get(number);
  return index === undefined ? null : bars[index];
}

function currentSection(barNumber) {
  let found = "";
  for (const bar of bars) {
    if (bar.number > barNumber) {
      break;
    }
    if (bar.section) {
      found = bar.section;
    }
  }
  return found;
}

function gridSize() {
  const cols = layoutCols;
  const rows = Math.max(1, Math.ceil(barsEl.clientHeight / 208));
  return { cols, rows };
}

function createBarCard(bar, isFirstOnScreen) {
  const isNow = bar.number === currentBar;
  const fill = isNow ? "var(--nowpale)" : "var(--paper)";
  const card = document.createElement("div");
  card.className = isNow ? "tab-bar now" : "tab-bar";
  card.dataset.bar = String(bar.number);

  const { noteScale, chordSize } = barStyles.get(bar.number) ?? { noteScale: 1, chordSize: 18 };
  const visibleChords = bar.chords.filter((chord) => isFirstOnScreen || !chord.continues);
  const chordLabel = visibleChords.map((chord) => chord.name).join(" ");
  const svg = svgEl("svg", {
    role: "img",
    "aria-label": chordLabel ? `Bar ${bar.number}, ${chordLabel}` : `Bar ${bar.number}`,
    width: "100%",
    height: 208,
  });

  svg.append(svgEl("text", { x: 10, y: 24, "font-size": 12, fill: "var(--soft)" }, String(bar.number)));
  for (const chord of visibleChords) {
    svg.append(
      svgEl(
        "text",
        {
          x: chord.at === 0 ? 34 : noteX(bar, chord.at),
          y: 25,
          "text-anchor": chord.at === 0 ? "start" : "middle",
          "font-size": chordSize,
          "font-weight": 700,
          fill: "var(--ink)",
        },
        chord.name,
      ),
    );
  }
  if (bar.section) {
    svg.append(
      svgEl(
        "text",
        {
          x: "100%",
          dx: -12,
          y: 24,
          "text-anchor": "end",
          "font-size": 13,
          "font-weight": 500,
          fill: "var(--soft)",
        },
        bar.section,
      ),
    );
  }

  for (const y of stringsY) {
    svg.append(
      svgEl("line", { x1: 0, x2: "100%", y1: y, y2: y, stroke: "var(--staff)", "stroke-width": 1.25 }),
    );
  }
  svg.append(
    svgEl("line", {
      x1: 1,
      x2: 1,
      y1: 44,
      y2: 164,
      stroke: "var(--edge)",
      "stroke-width": 2,
      "stroke-linecap": "round",
    }),
  );

  const notes = bar.notes.filter((note) => !note.tied);
  const masks = [];
  for (const note of notes) {
    const mask = svgEl("circle", {
      cx: noteX(bar, note.at),
      cy: 44 + (note.string - 1) * 24,
      r: 13,
      fill,
    });
    masks.push(mask);
    svg.append(mask);
  }
  for (const note of notes) {
    const [colour, weight, baseSize] = roleLook[note.role] ?? roleLook.accompaniment;
    const size = Math.max(18, baseSize * noteScale);
    const cy = 44 + (note.string - 1) * 24;
    svg.append(
      svgEl(
        "text",
        {
          x: noteX(bar, note.at),
          y: cy + size * 0.36,
          "text-anchor": "middle",
          "font-size": size,
          "font-weight": weight,
          fill: colour,
        },
        noteLabel(note),
      ),
    );
  }

  const rhythm = rhythmByNumber.get(bar.number);
  for (const stemX of rhythm.stems) {
    svg.append(
      svgEl("line", {
        x1: stemX,
        x2: stemX,
        y1: 178,
        y2: 194,
        stroke: "var(--hand)",
        "stroke-width": 2,
        "stroke-linecap": "round",
      }),
    );
  }
  for (const beam of rhythm.beams) {
    svg.append(
      svgEl("line", {
        x1: beam.a,
        x2: beam.b,
        y1: beam.y,
        y2: beam.y,
        stroke: "var(--hand)",
        "stroke-width": 4,
        "stroke-linecap": "round",
      }),
    );
  }

  const playhead = svgEl("line", {
    x1: noteX(bar, currentAt),
    x2: noteX(bar, currentAt),
    y1: 36,
    y2: 196,
    stroke: "var(--ink)",
    "stroke-width": 2.5,
    "stroke-linecap": "round",
  });
  playhead.toggleAttribute("hidden", !(isNow && version.sounds));
  svg.append(playhead);

  card.append(svg);
  return { card, masks, playhead };
}

function renderBars(force = false) {
  if (!bars.length) {
    return;
  }
  const { cols, rows } = gridSize();
  const activeIndex = barIndexByNumber.get(currentBar) ?? 0;
  const firstIndex = Math.floor(activeIndex / cols) * cols;

  if (force || firstIndex !== drawnFirstIndex || cols !== drawnCols || rows !== drawnRows) {
    drawnFirstIndex = firstIndex;
    drawnCols = cols;
    drawnRows = rows;
    visibleCards = new Map();
    const shown = bars.slice(firstIndex, firstIndex + cols * rows);
    const elements = shown.map((bar, index) => {
      const built = createBarCard(bar, index === 0);
      visibleCards.set(bar.number, built);
      return built.card;
    });
    barsEl.replaceChildren(...elements);
    return;
  }

  for (const [number, entry] of visibleCards) {
    const isNow = number === currentBar;
    const fill = isNow ? "var(--nowpale)" : "var(--paper)";
    entry.card.classList.toggle("now", isNow);
    for (const mask of entry.masks) {
      mask.setAttribute("fill", fill);
    }
    entry.playhead.toggleAttribute("hidden", !(isNow && version.sounds));
    if (isNow && version.sounds) {
      const x = noteX(barByNumber(number), currentAt);
      entry.playhead.setAttribute("x1", x);
      entry.playhead.setAttribute("x2", x);
    }
  }
}

function updateMap() {
  if (!mapState || !bars.length) {
    return;
  }
  const loopKey = loop ? `${loop[0]}-${loop[1]}` : "";
  if (mapBar === currentBar && mapLoopKey === loopKey) {
    return;
  }
  mapBar = currentBar;
  mapLoopKey = loopKey;

  const total = bars.length;
  const activeIndex = barIndexByNumber.get(currentBar) ?? 0;
  mapState.headRect.setAttribute("x", `${(activeIndex / total) * 100}%`);
  mapState.headRect.setAttribute("width", `${(100 / total) * 0.8}%`);

  if (loop) {
    const startIdx = barIndexByNumber.get(loop[0]) ?? 0;
    const endIdx = barIndexByNumber.get(loop[1]) ?? startIdx;
    mapState.loopRect.setAttribute("x", `${(startIdx / total) * 100}%`);
    mapState.loopRect.setAttribute("width", `${((endIdx - startIdx + 1) / total) * 100}%`);
  } else {
    mapState.loopRect.setAttribute("width", "0%");
  }

  for (const [number, rect] of mapState.blocks) {
    rect.setAttribute("fill", number === currentBar ? "var(--onnow)" : "var(--hand)");
  }

  scrubInput.value = String(currentBar);
  const section = currentSection(currentBar);
  scrubInput.ariaValueText = section ? `Bar ${currentBar}, ${section}` : `Bar ${currentBar}`;
}

function updateControls() {
  setText(barLabel, `Bar ${currentBar}`);
  setText(timeLabel, `${clock(currentTime)} of ${clock(totalSeconds)}`);
  setText(speedLabel, `${speed}%`);

  playIcon.hidden = playing;
  pauseIcon.hidden = !playing;
  playButton.ariaLabel = playing ? "Pause" : "Play";

  for (const button of soundGroup.querySelectorAll("button")) {
    button.ariaPressed = String(button.dataset.sound === activeSound);
  }

  loopButton.ariaPressed = String(Boolean(loop));
  setText(
    loopButton,
    loop ? `Looping ${loop[0]} to ${loop[1]}` : `Loop from bar ${currentBar}`,
  );
}

function renderAll(forceBars = false) {
  renderBars(forceBars);
  updateMap();
  updateControls();
}

function syncToTime(time) {
  const bar = barAtTime(bars, time);
  if (!bar) {
    return;
  }
  currentTime = time;
  currentBar = bar.number;
  currentAt = atOf(bar, time);
}

function goToBar(number) {
  const bar = barByNumber(number);
  if (!bar) {
    return;
  }
  if (loop && (number < loop[0] || number > loop[1])) {
    loop = null;
  }
  currentBar = bar.number;
  currentAt = 0;
  currentTime = Math.max(0, bar.start);
  if (version.sounds && audio.src) {
    audio.currentTime = currentTime;
  }
  renderAll();
}

async function selectSound(key) {
  if (!version.sounds || key === activeSound) {
    return;
  }
  const savedTime = activeSwap ? currentTime : audio.src ? audio.currentTime : currentTime;
  currentTime = savedTime;
  activeSound = key;
  updateControls();

  const mySwap = ++swapCounter;
  activeSwap = mySwap;
  try {
    const url = await loadSound(version.sounds[key]);
    if (activeSwap !== mySwap || activeSound !== key) {
      return;
    }
    if (!url) {
      audio.pause();
      playing = false;
      updateControls();
      showSoundLost(true);
      return;
    }
    showSoundLost(false);
    audio.src = url;
    await waitMetadata(audio);
    if (activeSwap !== mySwap || activeSound !== key) {
      return;
    }
    audio.playbackRate = speed / 100;
    audio.currentTime = Math.min(currentTime, audio.duration || currentTime);
    if (playing) {
      await playAudio(audio);
    }
  } finally {
    if (activeSwap === mySwap) {
      activeSwap = 0;
    }
  }
}

async function togglePlay() {
  if (!version.sounds) {
    return;
  }
  if (playing) {
    playing = false;
    audio.pause();
    updateControls();
    return;
  }
  playing = true;
  updateControls();

  const chosen = activeSound;
  const url = await loadSound(version.sounds[chosen]);
  if (!playing || activeSound !== chosen) {
    return;
  }
  if (!url) {
    playing = false;
    updateControls();
    showSoundLost(true);
    return;
  }
  showSoundLost(false);

  const mySwap = ++swapCounter;
  activeSwap = mySwap;
  try {
    if (audio.src !== url) {
      audio.src = url;
      await waitMetadata(audio);
    }
    if (!playing || activeSwap !== mySwap || activeSound !== chosen) {
      return;
    }
    audio.playbackRate = speed / 100;
    if (Math.abs(audio.currentTime - currentTime) > 0.05) {
      audio.currentTime = Math.min(currentTime, audio.duration || currentTime);
    }
    await playAudio(audio);
  } finally {
    if (activeSwap === mySwap) {
      activeSwap = 0;
    }
  }
}

function stepLoop() {
  if (!playing) {
    frameHandle = 0;
    return;
  }
  if (!activeSwap) {
    let time = audio.currentTime;
    if (loop) {
      const startBar = barByNumber(loop[0]);
      const endBar = barByNumber(loop[1]);
      const loopStart = Math.max(0, startBar.start);
      if (time >= endBar.end) {
        if (!audio.seeking) {
          audio.currentTime = loopStart;
        }
        time = loopStart;
      }
    }
    syncToTime(time);
    renderAll();
  }
  frameHandle = requestAnimationFrame(stepLoop);
}

function fillSaveMenu(files) {
  const links = [];
  for (const [key, label] of fileLabels) {
    if (!files[key]) {
      continue;
    }
    const link = document.createElement("a");
    link.href = files[key];
    link.textContent = label;
    links.push(link);
  }
  saveMenu.replaceChildren(...links);
  saveButton.hidden = links.length === 0;
}

function fillHardestBars(numbers) {
  if (!numbers.length) {
    hardBarsEl.hidden = true;
    return;
  }
  const lastNumber = bars[bars.length - 1].number;
  const firstNumber = bars[0].number;
  for (const number of numbers) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "button";
    button.textContent = String(number);
    button.ariaLabel = `Loop around bar ${number}`;
    button.addEventListener("click", () => {
      const from = Math.max(firstNumber, number - 1);
      const to = Math.min(lastNumber, number + 1);
      loop = [from, to];
      goToBar(from);
    });
    hardBarsEl.append(button);
  }
  hardBarsEl.hidden = false;
}

function setupPlayer() {
  playerEl.hidden = false;
  const maxFret = Math.max(1, version.highest_fret);
  drawFretAxis(document.getElementById("fret-axis"), maxFret, 54, 16);
  mapState = drawNeckMap(document.getElementById("neck-map"), bars, maxFret, 54, {
    interactive: true,
    labelY: 69,
  });

  scrubInput.min = String(bars[0].number);
  scrubInput.max = String(bars[bars.length - 1].number);
  scrubInput.addEventListener("input", () => goToBar(Number(scrubInput.value)));

  if (!version.sounds) {
    controlsEl.hidden = true;
    noSoundEl.hidden = false;
    return;
  }

  controlsEl.hidden = false;
  noSoundEl.hidden = true;

  loadSound(version.sounds.both).then((url) => {
    if (url && !audio.src && activeSound === "both") {
      audio.src = url;
      audio.playbackRate = speed / 100;
    }
  });
  loadSound(version.sounds.recording);
  loadSound(version.sounds.guitar);

  playerEl.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button && event.detail > 0) {
      button.blur();
    }
  });

  playButton.addEventListener("click", togglePlay);
  document.getElementById("slower").addEventListener("click", () => {
    speed = Math.max(40, speed - 5);
    audio.playbackRate = speed / 100;
    updateControls();
  });
  document.getElementById("faster").addEventListener("click", () => {
    speed = Math.min(120, speed + 5);
    audio.playbackRate = speed / 100;
    updateControls();
  });

  soundGroup.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-sound]");
    if (button) {
      selectSound(button.dataset.sound);
    }
  });

  loopButton.addEventListener("click", () => {
    if (loop) {
      loop = null;
    } else {
      const lastNumber = bars[bars.length - 1].number;
      loop = [currentBar, Math.min(lastNumber, currentBar + 3)];
    }
    updateMap();
    updateControls();
  });

  fillHardestBars(version.hardest_bars);

  audio.addEventListener("play", () => {
    playing = true;
    updateControls();
    if (!frameHandle) {
      frameHandle = requestAnimationFrame(stepLoop);
    }
  });

  audio.addEventListener("pause", () => {
    if (activeSwap) {
      return;
    }
    playing = false;
    if (frameHandle) {
      cancelAnimationFrame(frameHandle);
      frameHandle = 0;
    }
    updateControls();
  });

  audio.addEventListener("ended", () => {
    if (loop) {
      const startBar = barByNumber(loop[0]);
      audio.currentTime = Math.max(0, startBar.start);
      playAudio(audio);
      return;
    }
    playing = false;
    goToBar(bars[0].number);
  });
}

function handleKey(event) {
  if (!bars.length || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) {
    return;
  }
  const focused = document.activeElement;
  if (event.code === "Space") {
    if (!version.sounds || focused?.matches("button, input, select, textarea, [contenteditable]")) {
      return;
    }
    event.preventDefault();
    togglePlay();
  } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
    if (focused?.matches("input, select, textarea, [contenteditable]")) {
      return;
    }
    event.preventDefault();
    const index = barIndexByNumber.get(currentBar) ?? 0;
    const step = event.key === "ArrowLeft" ? -1 : 1;
    const nextBar = bars[Math.max(0, Math.min(bars.length - 1, index + step))];
    if (nextBar) {
      goToBar(nextBar.number);
    }
  }
}

saveMenu.addEventListener("toggle", (event) => {
  if (event.newState === "open") {
    const rect = saveButton.getBoundingClientRect();
    saveMenu.style.top = `${rect.bottom + 6}px`;
    saveMenu.style.right = `${Math.max(8, window.innerWidth - rect.right)}px`;
  }
});

addEventListener("keydown", handleKey);

new ResizeObserver(() => {
  if (!bars.length) {
    return;
  }
  const width = barsEl.clientWidth;
  if (width && width !== lastWidth) {
    lastWidth = width;
    fitTabLayout();
    renderBars(true);
  } else {
    renderBars();
  }
}).observe(barsEl);

function refreshFontLayout() {
  if (!bars.length) {
    return;
  }
  textBoxes.clear();
  fitTabLayout();
  renderBars(true);
}

document.fonts?.ready?.then(refreshFontLayout);
document.fonts?.addEventListener("loadingdone", refreshFontLayout);

async function showSong() {
  const answer = await fetch(`/api/songs/${songId}`);
  if (!answer.ok) {
    barsEl.hidden = true;
    showSongNotice(emptyEl, "This song could not be read.", "Go back to Songs and try again.");
    return;
  }
  song = await answer.json();
  fillSongHeader(song, "tab");
  if (!song.versions.length) {
    barsEl.hidden = true;
    showSongNotice(emptyEl, "This song has no tab yet.", "Make it on the Songs page.");
    return;
  }

  const wanted = new URLSearchParams(location.search).get("version");
  version =
    (wanted === "closest" && song.versions.find((item) => item.version === "closest")) ||
    song.versions[0];
  bars = version.bars;
  if (!bars.length) {
    barsEl.hidden = true;
    showSongNotice(emptyEl, "This song has no tab yet.", "Make it on the Songs page.");
    return;
  }

  bars.forEach((bar, index) => {
    barIndexByNumber.set(bar.number, index);
    rhythmByNumber.set(bar.number, buildRhythm(bar));
  });
  totalSeconds = song.seconds ?? bars[bars.length - 1].end;
  currentBar = bars[0].number;
  currentTime = Math.max(0, bars[0].start);

  document.getElementById("version-line").textContent = version.line;
  document.getElementById("version-distance").textContent = version.distance;
  document.getElementById("hit-legend").hidden = version.hits <= 0;
  document.getElementById("tab-head").hidden = false;

  fillSaveMenu(version.files);
  setupPlayer();
  lastWidth = barsEl.clientWidth;
  fitTabLayout();
  renderAll(true);
}

showSong();
