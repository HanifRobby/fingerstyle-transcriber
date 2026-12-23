const countWords = ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"];
const octaveOptions = [
  [-2, "2 lower"],
  [-1, "1 lower"],
  [0, "As heard"],
  [1, "1 higher"],
];
const octavePhrases = {
  [-2]: "2 lower",
  [-1]: "1 lower",
  0: "as heard",
  1: "1 higher",
};

const songId = songIdFromPath();
const lostEl = document.getElementById("lost");
const emptyEl = document.getElementById("empty-state");
const mainEl = document.getElementById("check-main");
const playerEl = document.getElementById("player");
const makeTabButton = document.getElementById("make-tab");
const openTabLink = document.getElementById("open-tab");

const wholeSvg = document.getElementById("whole-svg");
const wholeScrub = document.getElementById("whole-scrub");
const chordsGrid = document.getElementById("chords-grid");
const melodySvg = document.getElementById("melody-svg");
const recordingSvg = document.getElementById("recording-svg");

const partsSummary = document.getElementById("parts-summary");
const partsList = document.getElementById("parts-list");
const chordHeading = document.getElementById("chord-heading");
const chordSummary = document.getElementById("chord-summary");
const chordButtons = document.getElementById("chord-buttons");
const chordInput = document.getElementById("chord-input");
const chordError = document.getElementById("chord-error");
const beatRow = document.getElementById("beat-row");
const beatChoices = document.getElementById("beat-choices");
const changeAllLabel = document.getElementById("change-all-label");
const changeAllBox = document.getElementById("change-all");
const changeAllText = document.getElementById("change-all-text");

const playButton = document.getElementById("play-button");
const playIcon = document.getElementById("play-icon");
const pauseIcon = document.getElementById("pause-icon");
const loadingLabel = document.getElementById("loading-label");
const barLabel = document.getElementById("bar-label");
const timeLabel = document.getElementById("time-label");
const soundGroup = document.getElementById("sound-group");
const chordsToggle = document.getElementById("chords-toggle");
const keySelect = document.getElementById("key-select");

let savedPage = null;
let page = null;
let barMap = new Map();
let barIndexByNumber = new Map();
let sectionByBar = new Map();
let songEnd = 0;

let groupSize = 16;
let shownGroupStart = -1;
let selectedBar = 1;
let selectedChordAt = 0;
let chosenBeatAt = 0;
let playTime = 0;
let lastWidth = 0;

let soundMode = "both";
let chordsOn = false;
let pendingEdits = [];
let saveRunning = false;
let saveIdleResolvers = [];

let wholeGroupRect = null;
let wholePeaksGroup = null;
let wholePlayLine = null;
let melodyPlayLine = null;
let melodySelectedRect = null;
let recordingPlayLine = null;

class SaveError extends Error {}

const sound = createCheckSound({
  onTime: (now) => {
    playTime = now;
    updatePlayhead();
  },
  onState: (isPlaying) => {
    playIcon.toggleAttribute("hidden", isPlaying);
    pauseIcon.toggleAttribute("hidden", !isPlaying);
    playButton.ariaLabel = isPlaying ? "Pause" : "Play";
  },
  onLoading: (isLoading) => {
    loadingLabel.hidden = !isLoading || !page?.recording;
  },
  onLost: () => showSoundLost(true),
  onClearLost: hideLost,
  onPeaksReady: () => {
    drawWholePeaks();
    drawRecordingLane();
  },
  onEnded: () => {
    playTime = startTimeOfSong();
    const first = page?.bars[0];
    if (first) {
      selectedBar = first.number;
      selectedChordAt = first.chords[0]?.at ?? 0;
      chosenBeatAt = selectedChordAt;
    }
    renderAll();
  },
});

function countWord(n) {
  return countWords[n] ?? String(n);
}

function startTimeOfSong() {
  if (!page?.bars.length) {
    return 0;
  }
  const first = page.bars[0];
  const at = first.chords[0]?.at ?? 0;
  return Math.max(0, timeOf(first, at));
}

function chordInBarAt(bar, at) {
  if (!bar?.chords.length) {
    return null;
  }
  return bar.chords.find((item) => item.at === at) ?? bar.chords[0];
}

function activeChordAtTime(bar, time) {
  if (!bar?.chords.length) {
    return null;
  }
  const at = atOf(bar, time);
  let chosen = bar.chords[0];
  for (const chord of bar.chords) {
    if (chord.at <= at) {
      chosen = chord;
    }
  }
  return chosen;
}

function buildLookups() {
  barMap = new Map();
  barIndexByNumber = new Map();
  sectionByBar = new Map();
  let activeBlock = null;
  page.bars.forEach((bar, index) => {
    barMap.set(bar.number, bar);
    barIndexByNumber.set(bar.number, index);
    if (bar.section) {
      activeBlock = { name: bar.section, barNumbers: [] };
    }
    if (activeBlock) {
      activeBlock.barNumbers.push(bar.number);
    }
    sectionByBar.set(bar.number, activeBlock);
  });
  songEnd = Math.max(0.1, page.seconds ?? (page.bars.length ? page.bars[page.bars.length - 1].end : 1));
}

function computeGroupSize() {
  const width = chordsGrid.clientWidth || Math.max(300, mainEl.clientWidth - 130);
  for (const size of [16, 8, 4, 2]) {
    const barWidth = width / size;
    const ok = page.bars.every((bar) =>
      bar.chords.every((chord) => barWidth * (chord.length / Math.max(1, bar.length)) - 4 >= 44),
    );
    if (ok) {
      return size;
    }
  }
  return 2;
}

function shownBars() {
  if (!page?.bars.length) {
    return [];
  }
  const bar = barAtTime(page.bars, playTime);
  const index = barIndexByNumber.get(bar.number) ?? 0;
  const start = Math.floor(index / groupSize) * groupSize;
  shownGroupStart = start;
  return page.bars.slice(start, start + groupSize);
}

function groupX(time, group) {
  if (!group.length) {
    return 0;
  }
  if (time <= group[0].start) {
    return (atOf(group[0], time) / Math.max(1, group[0].length) / groupSize) * 100;
  }
  for (let index = 0; index < group.length; index++) {
    const bar = group[index];
    if (time < bar.end || index === group.length - 1) {
      const clamped = Math.min(bar.end, Math.max(bar.start, time));
      const frac = atOf(bar, clamped) / Math.max(1, bar.length);
      return ((index + frac) / groupSize) * 100;
    }
  }
  return (group.length / groupSize) * 100;
}

function wholeSectionRanges() {
  const blocks = [];
  let current = null;
  page.bars.forEach((bar) => {
    if (bar.section) {
      current = { name: bar.section, start: Math.max(0, bar.start), end: bar.end };
      blocks.push(current);
    } else if (current) {
      current.end = bar.end;
    }
  });
  return blocks.map((block) => {
    const start = Math.max(0, Math.min(songEnd, block.start));
    const end = Math.max(start, Math.min(songEnd, block.end));
    return {
      name: block.name,
      x: `${(start / songEnd) * 100}%`,
      w: `${Math.max(0, ((end - start) / songEnd) * 100 - 0.25)}%`,
      fill: "var(--pale)",
      weight: 500,
    };
  });
}

function drawWholeLane() {
  const sections = drawSections(wholeSectionRanges(), 46, {
    labelY: 61,
    sectionRx: 10,
    labelFill: "var(--ink)",
  });
  wholeGroupRect = svgEl("rect", {
    x: "0%",
    y: 0,
    width: "0%",
    height: 46,
    rx: 10,
    fill: "var(--nowpale)",
  });
  wholePeaksGroup = svgEl("g");
  wholePlayLine = svgEl("line", {
    x1: "0%",
    x2: "0%",
    y1: 1,
    y2: 45,
    stroke: "var(--ink)",
    "stroke-width": 2.5,
    "stroke-linecap": "round",
  });
  wholeSvg.replaceChildren(...sections.children, wholeGroupRect, wholePeaksGroup, wholePlayLine);
  observeSectionLabels(wholeSvg, sections.items);
  drawWholePeaks();
  updateWholeWindow();
}

function drawWholePeaks() {
  if (!wholePeaksGroup) {
    return;
  }
  const peaks = sound.getSongPeaks();
  if (!peaks.length) {
    wholePeaksGroup.replaceChildren();
    return;
  }
  const bars = peaks.map((peak, index) => {
    const h = peak * 30;
    return svgEl("rect", {
      x: `${(index / peaks.length) * 100}%`,
      y: 40 - h,
      width: "0.15%",
      height: h,
      rx: 0.9,
      fill: "var(--hand)",
    });
  });
  wholePeaksGroup.replaceChildren(...bars);
}

function updateWholeWindow() {
  if (!wholeGroupRect || !page?.bars.length) {
    return;
  }
  const group = page.bars.slice(shownGroupStart, shownGroupStart + groupSize);
  if (!group.length) {
    return;
  }
  const start = Math.max(0, Math.min(songEnd, group[0].start));
  const end = Math.max(start, Math.min(songEnd, group[group.length - 1].end));
  wholeGroupRect.setAttribute("x", `${(start / songEnd) * 100}%`);
  wholeGroupRect.setAttribute("width", `${Math.max(0, ((end - start) / songEnd) * 100)}%`);
}

function fitChordLabels() {
  const buttons = [...chordsGrid.querySelectorAll(".chord-btn")];
  const plans = [];
  for (const button of buttons) {
    const numEl = button.querySelector(".chord-bar-num");
    const nameEl = button.querySelector(".chord-name");
    nameEl.style.fontSize = "";
    numEl.style.fontSize = "";
    plans.push({ button, numEl, nameEl });
  }
  const writes = [];
  for (const { button, numEl, nameEl } of plans) {
    const avail = button.clientWidth - 6;
    if (avail <= 0) {
      continue;
    }
    const nameWidth = nameEl.getBoundingClientRect().width;
    const numWidth = numEl.textContent ? numEl.getBoundingClientRect().width : 0;
    if (nameWidth > avail) {
      const size = Math.max(10, Math.floor(((20 * avail) / nameWidth) * 10) / 10);
      writes.push([nameEl, `${size}px`]);
    }
    if (numWidth > avail) {
      const size = Math.max(9, Math.floor(((12 * avail) / numWidth) * 10) / 10);
      writes.push([numEl, `${size}px`]);
    }
  }
  for (const [element, size] of writes) {
    element.style.fontSize = size;
  }
}

function keepFocus(container, draw) {
  const active = document.activeElement;
  const key = active && container.contains(active) ? active.dataset.focusKey : null;
  draw();
  if (!key) {
    return;
  }
  const buttons = [...container.querySelectorAll("button")];
  const target =
    buttons.find((button) => button.dataset.focusKey === key) ??
    buttons.find((button) => button.ariaPressed === "true") ??
    buttons[0];
  target?.focus({ preventScroll: true });
}

function drawChordsLane(group) {
  keepFocus(chordsGrid, () => {
    chordsGrid.style.gridTemplateColumns = `repeat(${groupSize}, minmax(0, 1fr))`;
    const nodes = group.map((bar) => {
      const barBox = document.createElement("div");
      barBox.className = "chord-bar";
      barBox.style.gridTemplateColumns = `repeat(${Math.max(1, bar.length)}, minmax(0, 1fr))`;
      bar.chords.forEach((chord, index) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = chord.changed ? "chord-btn changed" : "chord-btn";
        button.dataset.focusKey = `${bar.number}:${chord.at}`;
        button.style.gridColumn = `${chord.at + 1} / span ${Math.max(1, chord.length)}`;
        const isSelected = bar.number === selectedBar && chord.at === selectedChordAt;
        button.ariaPressed = String(isSelected);
        button.ariaLabel = `Bar ${bar.number}, ${chord.name}`;

        const numSpan = document.createElement("span");
        numSpan.className = "chord-bar-num";
        numSpan.textContent = index === 0 ? String(bar.number) : "\u00a0";

        const nameSpan = document.createElement("span");
        nameSpan.className = "chord-name";
        nameSpan.textContent = chord.name;

        button.append(numSpan, nameSpan);
        button.addEventListener("click", () => {
          pickChord(bar, chord);
        });
        barBox.append(button);
      });
      return barBox;
    });
    chordsGrid.replaceChildren(...nodes);
  });
  fitChordLabels();
}

function drawMelodyLane(group) {
  const playable = page.notes.filter((note) => !note.left_out);
  let lowPitch = 60;
  let highPitch = 72;
  if (playable.length) {
    const pitches = playable.map((note) => note.pitch + 12 * page.parts[note.part].octaves);
    lowPitch = Math.min(...pitches);
    highPitch = Math.max(...pitches);
    if (lowPitch === highPitch) {
      lowPitch -= 1;
      highPitch += 1;
    }
  }

  const children = [];
  const selectedIndex = group.findIndex((bar) => bar.number === selectedBar);
  melodySelectedRect = svgEl("rect", {
    x: `${(Math.max(0, selectedIndex) / groupSize) * 100}%`,
    y: 0,
    width: `${(1 / groupSize) * 100}%`,
    height: 258,
    rx: 14,
    fill: "var(--nowpale)",
  });
  if (selectedIndex < 0) {
    melodySelectedRect.setAttribute("hidden", "");
  }
  children.push(melodySelectedRect);

  for (let i = 0; i < groupSize; i++) {
    children.push(
      svgEl("line", {
        x1: `${(i / groupSize) * 100}%`,
        x2: `${(i / groupSize) * 100}%`,
        y1: 0,
        y2: 258,
        stroke: "var(--line)",
        "stroke-width": 1.25,
      }),
    );
  }

  const startBound = group[0].start;
  const endBound = group[group.length - 1].end;
  const ordered = playable
    .filter((note) => note.end > startBound && note.start < endBound)
    .sort((a, b) => (a.line === b.line ? a.start - b.start : a.line === "instrumental" ? -1 : 1));
  for (const note of ordered) {
    const s = Math.max(startBound, note.start);
    const e = Math.min(endBound, note.end);
    const x0 = groupX(s, group);
    const x1 = groupX(e, group);
    const pitch = note.pitch + 12 * page.parts[note.part].octaves;
    const y = 240 - ((pitch - lowPitch) / Math.max(1, highPitch - lowPitch)) * 230;
    children.push(
      svgEl("rect", {
        x: `${x0}%`,
        y,
        width: `${Math.max(0.6, x1 - x0 - 0.2)}%`,
        height: 11,
        rx: 4,
        fill: note.line === "vocal" ? "var(--melody)" : "var(--paper)",
        stroke: "var(--melody)",
        "stroke-width": 2,
      }),
    );
  }

  melodyPlayLine = svgEl("line", {
    x1: "0%",
    x2: "0%",
    y1: 1,
    y2: 257,
    stroke: "var(--ink)",
    "stroke-width": 2.5,
    "stroke-linecap": "round",
  });
  children.push(melodyPlayLine);
  melodySvg.replaceChildren(...children);
}

function drawRecordingLane(group = page?.bars.slice(shownGroupStart, shownGroupStart + groupSize) ?? []) {
  if (!group.length) {
    recordingSvg.replaceChildren();
    return;
  }
  const binsPerBar = Math.max(12, Math.round(400 / groupSize));
  const peaks = sound.getGroupPeaks(group, binsPerBar);
  const totalSlots = groupSize * binsPerBar;
  const children = peaks.map((peak, index) => {
    const h = peak * 46;
    return svgEl("rect", {
      x: `${(index / totalSlots) * 100}%`,
      y: 48 - h,
      width: "0.15%",
      height: h,
      rx: 0.9,
      fill: "var(--hand)",
    });
  });
  recordingPlayLine = svgEl("line", {
    x1: "0%",
    x2: "0%",
    y1: 1,
    y2: 49,
    stroke: "var(--ink)",
    "stroke-width": 2.5,
    "stroke-linecap": "round",
  });
  children.push(recordingPlayLine);
  recordingSvg.replaceChildren(...children);
  updatePlayhead();
}

function drawGroupLanes() {
  const group = shownBars();
  if (!group.length) {
    return;
  }
  drawChordsLane(group);
  drawMelodyLane(group);
  drawRecordingLane(group);
  updateWholeWindow();
  updatePlayhead();
}

function updatePlayhead() {
  if (!page?.bars.length) {
    return;
  }
  const activeBar = barAtTime(page.bars, playTime);
  const activeIndex = barIndexByNumber.get(activeBar.number) ?? 0;
  const targetGroupStart = Math.floor(activeIndex / groupSize) * groupSize;
  if (targetGroupStart !== shownGroupStart) {
    drawGroupLanes();
  }

  const wholePct = `${Math.max(0, Math.min(100, (playTime / songEnd) * 100))}%`;
  wholePlayLine?.setAttribute("x1", wholePct);
  wholePlayLine?.setAttribute("x2", wholePct);
  wholeScrub.value = String(Math.round((Math.max(0, Math.min(songEnd, playTime)) / songEnd) * 1000));

  const group = page.bars.slice(shownGroupStart, shownGroupStart + groupSize);
  const xPct = `${Math.max(0, Math.min(100, groupX(playTime, group)))}%`;
  melodyPlayLine?.setAttribute("x1", xPct);
  melodyPlayLine?.setAttribute("x2", xPct);
  recordingPlayLine?.setAttribute("x1", xPct);
  recordingPlayLine?.setAttribute("x2", xPct);

  setText(barLabel, `Bar ${activeBar.number}`);
  setText(timeLabel, `${clock(playTime)} of ${clock(songEnd)}`);
}

function partText(part) {
  const when = `${clock(part.start)} to ${clock(part.end)}`;
  let text = when;
  if (part.match !== null) {
    const percent = Math.round(part.match * 100);
    text += part.sure ? `. ${percent}% match` : `. Only ${percent}% match`;
  }
  if (part.octaves !== part.found_octaves) {
    text += `. The program chose ${octavePhrases[part.found_octaves]}.`;
  }
  return text;
}

function renderParts() {
  const unsureCount = page.parts.filter((part) => !part.sure).length;
  if (unsureCount === 0) {
    partsSummary.textContent = "Change a part when it sounds too high or too low.";
  } else {
    const noun = unsureCount === 1 ? "part needs" : "parts need";
    const poss = unsureCount === 1 ? "its" : "their";
    partsSummary.textContent = `${countWord(unsureCount)} ${noun} your ear, because too few of ${poss} notes match the recording.`;
  }

  const rows = page.parts.map((part) => {
    const row = document.createElement("div");
    row.className = "part-row";
    const name = part.line === "vocal" ? "Voice" : "Instrument";
    const when = `${clock(part.start)} to ${clock(part.end)}`;

    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "button round";
    playBtn.dataset.focusKey = `play:${part.line}:${part.start}`;
    playBtn.ariaLabel = `Play ${name.toLowerCase()}, ${when}`;
    const icon = svgEl("svg", { "aria-hidden": "true", width: 20, height: 20, viewBox: "0 0 20 20" });
    icon.append(
      svgEl("path", {
        d: "M6.5 4.2v11.6L15.8 10z",
        fill: "currentColor",
        stroke: "currentColor",
        "stroke-width": 2.4,
        "stroke-linejoin": "round",
      }),
    );
    playBtn.append(icon);
    playBtn.addEventListener("click", () => {
      goToTime(Math.max(0, part.start), true);
    });

    const info = document.createElement("div");
    info.className = "part-info";
    const strong = document.createElement("strong");
    strong.textContent = name;
    const desc = document.createElement("span");
    desc.className = "note";
    desc.textContent = ` ${partText(part)}`;
    info.append(strong, desc);

    const segs = document.createElement("div");
    segs.className = "segs";
    segs.role = "group";
    segs.ariaLabel = `Octave of the ${name.toLowerCase()}, ${when}`;
    for (const [value, label] of octaveOptions) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.dataset.focusKey = `oct:${part.line}:${part.start}:${value}`;
      btn.textContent = label;
      btn.ariaPressed = String(part.octaves === value);
      btn.addEventListener("click", () => changePartOctave(part, value));
      segs.append(btn);
    }

    row.append(playBtn, info, segs);
    return row;
  });
  keepFocus(partsList, () => partsList.replaceChildren(...rows));
}

function keyPlaceForBar(barNumber) {
  let chosen = page.key.places[0];
  for (const place of page.key.places) {
    if (place.bar <= barNumber) {
      chosen = place;
    }
  }
  return chosen;
}

function clearChordError() {
  chordError.textContent = "";
  chordError.hidden = true;
}

function renderChordPanel() {
  const bar = barMap.get(selectedBar) ?? page.bars[0];
  if (!bar) {
    return;
  }
  selectedBar = bar.number;
  const chord = chordInBarAt(bar, selectedChordAt);
  if (!chord) {
    return;
  }
  selectedChordAt = chord.at;

  const beatIndex = bar.beats.findIndex((beat) => beat.at === chord.at);
  chordHeading.textContent =
    bar.chords.length > 1 && beatIndex >= 0
      ? `Chord in bar ${bar.number}, beat ${beatIndex + 1}`
      : `Chord in bar ${bar.number}`;

  const place = keyPlaceForBar(bar.number);
  chordSummary.textContent = `These ${countWord(place.chords.length).toLowerCase()} fit the key of ${place.name}. You can also type another one.`;

  const heardInKey = place.chords.some((item) => item.name === chord.heard);
  const buttons = [];
  if (chord.changed || !heardInKey) {
    const heardBtn = document.createElement("button");
    heardBtn.type = "button";
    heardBtn.className = "button";
    heardBtn.dataset.focusKey = "heard";
    heardBtn.textContent = `Heard: ${chord.heard}`;
    heardBtn.ariaPressed = String(!chord.changed && chord.name === chord.heard);
    heardBtn.addEventListener("click", () => chooseChord(chord.heard));
    buttons.push(heardBtn);
  }
  for (const item of place.chords) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "button";
    btn.dataset.focusKey = item.name;
    btn.textContent = item.name;
    btn.ariaPressed = String(chord.name === item.name);
    btn.addEventListener("click", () => chooseChord(item.name, item.pitches));
    buttons.push(btn);
  }
  keepFocus(chordButtons, () => chordButtons.replaceChildren(...buttons));

  const validBeats = bar.beats.filter(
    (beat) => beat.at >= chord.at && beat.at < chord.at + chord.length,
  );
  if (!validBeats.some((beat) => beat.at === chosenBeatAt)) {
    chosenBeatAt = chord.at;
  }
  if (validBeats.length > 1) {
    const beatButtons = validBeats.map((beat) => {
      const idx = bar.beats.indexOf(beat);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.dataset.focusKey = String(beat.at);
      btn.textContent = String(idx + 1);
      btn.ariaLabel = `Beat ${idx + 1}`;
      btn.ariaPressed = String(beat.at === chosenBeatAt);
      btn.addEventListener("click", () => {
        chosenBeatAt = beat.at;
        renderChordPanel();
      });
      return btn;
    });
    keepFocus(beatChoices, () => beatChoices.replaceChildren(...beatButtons));
    beatRow.hidden = false;
  } else {
    beatChoices.replaceChildren();
    beatRow.hidden = true;
  }

  const block = sectionByBar.get(bar.number);
  const sameCount = block
    ? block.barNumbers.reduce(
        (total, num) => total + barMap.get(num).chords.filter((item) => item.name === chord.name).length,
        0,
      )
    : 0;
  if (block && chosenBeatAt === chord.at && sameCount > 1) {
    changeAllLabel.hidden = false;
    changeAllText.textContent = `Change every ${chord.name} in this ${block.name.toLowerCase()}`;
  } else {
    changeAllBox.checked = false;
    changeAllLabel.hidden = true;
  }
}

function renderPlayerHeader() {
  fillSongHeader(page, "check");
  if (!page.changed_since_tab) {
    makeTabButton.hidden = true;
    openTabLink.href = `/song/${songId}/tab`;
    openTabLink.hidden = false;
  } else if (page.recording) {
    openTabLink.hidden = true;
    makeTabButton.hidden = false;
  } else {
    openTabLink.hidden = true;
    makeTabButton.hidden = true;
  }

  const hasRecording = Boolean(page.recording);
  if (!hasRecording) {
    soundMode = "melody";
    loadingLabel.hidden = true;
  }
  for (const btn of soundGroup.querySelectorAll("button[data-sound]")) {
    const mode = btn.dataset.sound;
    btn.hidden = !hasRecording && mode !== "melody";
    btn.ariaPressed = String(mode === soundMode);
  }
  sound.setSoundMode(soundMode);

  const options = [];
  const autoOpt = document.createElement("option");
  autoOpt.value = "";
  autoOpt.textContent = `${page.key.found}, as the program found`;
  options.push(autoOpt);
  for (const item of page.key.all) {
    const opt = document.createElement("option");
    opt.value = item.key;
    opt.textContent = `${item.name}, whole song`;
    options.push(opt);
  }
  keySelect.replaceChildren(...options);
  keySelect.value = page.key.chosen ?? "";
}

function renderAll() {
  if (!page) {
    return;
  }
  groupSize = computeGroupSize();
  renderPlayerHeader();
  drawWholeLane();
  drawGroupLanes();
  renderParts();
  renderChordPanel();
}

function cloneChoices(source) {
  return {
    octaves: source.octaves.map((item) => ({ ...item })),
    chords: source.chords.map((item) => ({ ...item })),
    key: source.key,
  };
}

function handleOffline() {
  showLost();
  waitUntilBack(`/api/songs/${songId}/check`, (serverPage) => {
    savedPage = serverPage;
    applyServerPage(serverPage);
  });
}

function enqueueEdit(edit) {
  pendingEdits.push(edit);
  if (!saveRunning) {
    drainSaveQueue();
  }
}

async function drainSaveQueue() {
  saveRunning = true;
  let hadFailure = false;
  while (pendingEdits.length) {
    const batch = pendingEdits[0].fromField
      ? [pendingEdits.shift()]
      : [];
    if (!batch.length) {
      while (pendingEdits.length && !pendingEdits[0].fromField) {
        batch.push(pendingEdits.shift());
      }
    }
    let payload = cloneChoices(savedPage.choices);
    for (const edit of batch) {
      payload = edit.apply(payload);
    }
    const lastEdit = batch[batch.length - 1];
    try {
      const answer = await fetch(`/api/songs/${songId}/check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        keepalive: true,
      });
      if (!answer.ok) {
        let message = "The changes could not be saved.";
        try {
          message = (await answer.json()).error || message;
        } catch {
        }
        throw new SaveError(message);
      }
      const nextPage = await answer.json();
      savedPage = nextPage;
      hideLost();
      if (lastEdit.fromField) {
        if (chordInput.value.trim() === lastEdit.typedValue) {
          chordInput.value = "";
        }
        clearChordError();
      }
      if (lastEdit.previewAt && !sound.isPlaying()) {
        const bar = nextPage.bars.find((item) => item.number === lastEdit.previewAt.bar);
        const updated = chordInBarAt(bar, lastEdit.previewAt.at);
        if (updated) {
          sound.playChordPreview(updated);
        }
      }
      if (!pendingEdits.length) {
        applyServerPage(nextPage);
      }
    } catch (error) {
      hadFailure = true;
      if (error instanceof SaveError) {
        if (lastEdit.fromField) {
          chordError.textContent = error.message;
          chordError.hidden = false;
          say(error.message);
        } else {
          showLost(error.message);
        }
      } else {
        pendingEdits = [];
        applyServerPage(savedPage);
        handleOffline();
        break;
      }
    }
  }
  if (hadFailure) {
    applyServerPage(savedPage);
  }
  saveRunning = false;
  const waiters = saveIdleResolvers;
  saveIdleResolvers = [];
  for (const resolve of waiters) {
    resolve();
  }
}

function waitForSaves() {
  if (!saveRunning && !pendingEdits.length) {
    return Promise.resolve();
  }
  return new Promise((resolve) => saveIdleResolvers.push(resolve));
}

function changePartOctave(part, value) {
  const apply = (source) => {
    const next = cloneChoices(source);
    next.octaves = next.octaves.filter(
      (item) => !(item.line === part.line && item.start === part.start),
    );
    next.octaves.push({ line: part.line, start: part.start, octaves: value });
    return next;
  };
  part.octaves = value;
  page.choices = apply(page.choices);
  sound.setPage(page);
  drawMelodyLane(page.bars.slice(shownGroupStart, shownGroupStart + groupSize));
  renderParts();
  enqueueEdit({ apply, fromField: false });
}

function applyLocalChord(bar, targetAt, newName, pitches) {
  const existing = chordInBarAt(bar, targetAt);
  if (existing && existing.at === targetAt) {
    existing.name = newName;
    existing.changed = newName !== existing.heard;
    if (pitches) {
      existing.pitches = pitches;
    }
  } else if (existing) {
    const end = existing.at + existing.length;
    existing.length = targetAt - existing.at;
    bar.chords.push({
      at: targetAt,
      length: end - targetAt,
      name: newName,
      pitches: pitches ?? existing.pitches,
      continues: false,
      heard: existing.heard,
      changed: newName !== existing.heard,
    });
    bar.chords.sort((a, b) => a.at - b.at);
  }
}

function chooseChord(name, pitches = null, fromField = false) {
  const bar = barMap.get(selectedBar);
  const current = chordInBarAt(bar, selectedChordAt);
  if (!bar || !current) {
    return;
  }
  const targetAt = chosenBeatAt;
  const batchAll = changeAllBox.checked && targetAt === current.at;
  const targetPairs = [];

  if (batchAll) {
    const block = sectionByBar.get(bar.number);
    const numbers = block ? block.barNumbers : [bar.number];
    for (const num of numbers) {
      const b = barMap.get(num);
      for (const item of b.chords) {
        if (item.name === current.name) {
          targetPairs.push([b.number, item.at]);
        }
      }
    }
  } else {
    targetPairs.push([bar.number, targetAt]);
  }

  const apply = (source) => {
    const next = cloneChoices(source);
    for (const [barNumber, at] of targetPairs) {
      next.chords = next.chords.filter((item) => !(item.bar === barNumber && item.at === at));
      next.chords.push({ bar: barNumber, at, name });
    }
    return next;
  };

  changeAllBox.checked = false;
  const previewAt = pitches ? null : { bar: bar.number, at: targetAt };
  if (!fromField) {
    clearChordError();
    for (const [barNumber, at] of targetPairs) {
      applyLocalChord(barMap.get(barNumber), at, name, pitches);
    }
    selectedChordAt = targetAt;
    chosenBeatAt = targetAt;
    page.choices = apply(page.choices);
    if (pitches) {
      sound.setPage(page);
    }
    drawGroupLanes();
    renderChordPanel();
    if (pitches && !sound.isPlaying()) {
      sound.playChordPreview(chordInBarAt(bar, targetAt));
    }
    enqueueEdit({ apply, fromField: false, previewAt });
  } else {
    enqueueEdit({ apply, fromField: true, typedValue: name, previewAt });
  }
}

function submitTypedChord() {
  const value = chordInput.value.trim();
  if (!value) {
    return;
  }
  chooseChord(value, null, true);
}

function pickChord(bar, chord) {
  clearChordError();
  selectedBar = bar.number;
  selectedChordAt = chord.at;
  chosenBeatAt = chord.at;
  const time = Math.max(0, timeOf(bar, chord.at));
  playTime = time;
  if (sound.isPlaying()) {
    sound.play(time);
  } else {
    sound.playChordPreview(chord);
  }
  drawGroupLanes();
  renderChordPanel();
  updatePlayhead();
}

function goToTime(time, startPlaying = false) {
  if (!page?.bars.length) {
    return;
  }
  const clamped = Math.max(0, Math.min(songEnd, time));
  const bar = barAtTime(page.bars, clamped);
  const chord = activeChordAtTime(bar, clamped);
  playTime = clamped;
  selectedBar = bar.number;
  selectedChordAt = chord?.at ?? 0;
  chosenBeatAt = selectedChordAt;
  if (startPlaying || sound.isPlaying()) {
    sound.play(clamped);
  }
  drawGroupLanes();
  renderChordPanel();
  updatePlayhead();
}

function togglePlay() {
  if (!page) {
    return;
  }
  if (sound.isPlaying()) {
    playTime = sound.getSongTime();
    sound.stop();
    updatePlayhead();
  } else {
    sound.play(playTime);
  }
}

function applyServerPage(nextPage) {
  page = {
    ...nextPage,
    bars: nextPage.bars.map((bar) => ({
      ...bar,
      chords: bar.chords.map((chord) => ({ ...chord })),
    })),
    parts: nextPage.parts.map((part) => ({ ...part })),
    choices: cloneChoices(nextPage.choices),
  };
  buildLookups();
  if (!barMap.has(selectedBar)) {
    selectedBar = page.bars[0]?.number ?? 1;
    selectedChordAt = page.bars[0]?.chords[0]?.at ?? 0;
  } else {
    const bar = barMap.get(selectedBar);
    const active = chordInBarAt(bar, chosenBeatAt);
    selectedChordAt = active?.at ?? bar.chords[0]?.at ?? 0;
  }
  chosenBeatAt = selectedChordAt;
  sound.setPage(page);
  renderAll();
}

async function init() {
  for (const name of ["check", "versions", "tab"]) {
    document.getElementById(`nav-${name}`).href = `/song/${songId}/${name}`;
  }
  const answer = await fetch(`/api/songs/${songId}/check`);
  if (answer.status === 404) {
    showSongNotice(emptyEl, "This song has nothing to check.", "Add it again on the Songs page.");
    return;
  }
  if (!answer.ok) {
    showSongNotice(emptyEl, "This song could not be read.", "Go back to Songs and try again.");
    return;
  }

  savedPage = await answer.json();
  mainEl.hidden = false;
  playerEl.hidden = false;
  if (savedPage.bars.length) {
    selectedBar = savedPage.bars[0].number;
    selectedChordAt = savedPage.bars[0].chords[0]?.at ?? 0;
    chosenBeatAt = selectedChordAt;
    playTime = Math.max(0, timeOf(savedPage.bars[0], selectedChordAt));
  }
  applyServerPage(savedPage);
}

blurMouseClicks(mainEl);
blurMouseClicks(playerEl);

playButton.addEventListener("click", togglePlay);

wholeScrub.addEventListener("input", () => {
  goToTime((Number(wholeScrub.value) / 1000) * songEnd);
});

soundGroup.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-sound]");
  if (!button || button.hidden) {
    return;
  }
  soundMode = button.dataset.sound;
  sound.setSoundMode(soundMode);
  for (const item of soundGroup.querySelectorAll("button[data-sound]")) {
    item.ariaPressed = String(item === button);
  }
});

chordsToggle.addEventListener("click", () => {
  chordsOn = !chordsOn;
  chordsToggle.ariaPressed = String(chordsOn);
  sound.setChordsEnabled(chordsOn);
});

keySelect.addEventListener("change", () => {
  const nextKey = keySelect.value || null;
  const apply = (source) => ({ ...cloneChoices(source), key: nextKey });
  page.key.chosen = nextKey;
  page.choices = apply(page.choices);
  enqueueEdit({ apply, fromField: false });
});

chordInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    submitTypedChord();
  }
});

makeTabButton.addEventListener("click", async () => {
  makeTabButton.disabled = true;
  await waitForSaves();
  try {
    const answer = await fetch(`/api/songs/${songId}/tab`, { method: "POST" });
    if (!answer.ok) {
      let message = "Could not start making the tab.";
      try {
        message = (await answer.json()).error || message;
      } catch {
      }
      throw new SaveError(message);
    }
    location.assign("/songs");
  } catch (error) {
    makeTabButton.disabled = false;
    if (error instanceof SaveError) {
      showLost(error.message);
    } else {
      handleOffline();
    }
  }
});

listenTransportKeys({
  canPlay: () => Boolean(page),
  canStep: () => Boolean(page?.bars.length),
  onToggle: togglePlay,
  onStepBar: (step) => {
    const currentBar = barAtTime(page.bars, playTime);
    const index = barIndexByNumber.get(currentBar.number) ?? 0;
    const nextBar = page.bars[Math.max(0, Math.min(page.bars.length - 1, index + step))];
    if (nextBar) {
      goToTime(Math.max(0, timeOf(nextBar, nextBar.chords[0]?.at ?? 0)));
    }
  },
});

new ResizeObserver(() => {
  if (!page?.bars.length) {
    return;
  }
  const width = chordsGrid.clientWidth;
  if (width && width !== lastWidth) {
    lastWidth = width;
    renderAll();
  }
}).observe(mainEl);

init();
