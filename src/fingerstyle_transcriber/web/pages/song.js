const svgNs = "http://www.w3.org/2000/svg";
const fretMarks = [3, 7, 12, 15, 19];
const soundUrls = new Map();
const soundPromises = new Map();
const mapObservers = new WeakMap();

function svgEl(tag, attrs = {}, text) {
  const node = document.createElementNS(svgNs, tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value !== undefined && value !== null) {
      node.setAttribute(name, String(value));
    }
  }
  if (text !== undefined) {
    node.textContent = text;
  }
  return node;
}

function songIdFromPath() {
  return location.pathname.split("/")[2];
}

function clock(seconds) {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

function fillSongHeader(song, active) {
  document.title = `${song.title}, ${active}`;
  document.getElementById("song-title").textContent = song.title;
  const artist = document.getElementById("song-artist");
  artist.textContent = song.artist;
  artist.hidden = !song.artist;
  document.getElementById("song-nav").ariaLabel = song.title;
  const check = document.getElementById("nav-check");
  const versions = document.getElementById("nav-versions");
  const tab = document.getElementById("nav-tab");
  if (check) {
    check.href = `/song/${song.id}/check`;
  }
  versions.href = `/song/${song.id}/versions`;
  tab.href = `/song/${song.id}/tab`;
  const links = { check, versions, tab };
  if (links[active]) {
    links[active].ariaCurrent = "page";
  }
}

function showSongNotice(element, before, linkText) {
  const message = document.createElement("p");
  const link = document.createElement("a");
  link.href = "/songs";
  link.textContent = linkText;
  message.append(`${before} `, link);
  element.replaceChildren(message);
  element.hidden = false;
}

function showSoundLost(isLost) {
  const lost = document.getElementById("lost");
  if (!lost) {
    return;
  }
  if (isLost) {
    lost.textContent = "The sound could not be loaded. Is the app still running?";
    lost.hidden = false;
  } else {
    lost.hidden = true;
  }
}

function waitMetadata(element) {
  if (element.readyState >= 1) {
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    element.addEventListener("loadedmetadata", resolve, { once: true });
  });
}

function loadSound(url) {
  if (!url) {
    return Promise.resolve(null);
  }
  if (!soundPromises.has(url)) {
    const request = fetch(url)
      .then((response) => {
        if (!response.ok) {
          throw new Error(response.statusText);
        }
        return response.blob();
      })
      .then((blob) => {
        const objectUrl = URL.createObjectURL(blob);
        soundUrls.set(url, objectUrl);
        return objectUrl;
      })
      .catch(() => {
        soundPromises.delete(url);
        return null;
      });
    soundPromises.set(url, request);
  }
  return soundPromises.get(url);
}

async function playAudio(element) {
  try {
    await element.play();
    return true;
  } catch {
    return false;
  }
}

addEventListener("pagehide", () => {
  for (const url of soundUrls.values()) {
    URL.revokeObjectURL(url);
  }
});

function beatPoints(bar) {
  const beats =
    bar.beats?.[0]?.at === 0 ? bar.beats : [{ at: 0, time: bar.start }, ...(bar.beats ?? [])];
  return [...beats, { at: bar.length, time: bar.end }];
}

function timeOf(bar, at) {
  const points = beatPoints(bar);
  const next = Math.max(1, points.findIndex((point) => point.at > at));
  const [a, b] = at >= bar.length ? points.slice(-2) : [points[next - 1], points[next]];
  if (b.at === a.at) {
    return a.time;
  }
  return a.time + ((at - a.at) / (b.at - a.at)) * (b.time - a.time);
}

function atOf(bar, time) {
  const points = beatPoints(bar);
  if (points.length < 2 || time <= points[0].time) {
    return 0;
  }
  if (time >= points[points.length - 1].time) {
    return bar.length;
  }
  const next = Math.max(1, points.findIndex((point) => point.time > time));
  const [a, b] = [points[next - 1], points[next]];
  if (b.time === a.time) {
    return a.at;
  }
  return a.at + ((time - a.time) / (b.time - a.time)) * (b.at - a.at);
}

function barAtTime(bars, time) {
  if (!bars.length) {
    return null;
  }
  if (time < bars[0].start) {
    return bars[0];
  }
  return bars.find((bar) => time < bar.end) ?? bars[bars.length - 1];
}

function fretY(fret, maxFret, height) {
  return height - 7 - (fret * (height - 14)) / Math.max(1, maxFret);
}

function drawFretAxis(svg, maxFret, mapHeight, width, top = 0) {
  const marks = fretMarks.filter((fret) => fret <= maxFret).map((fret) =>
    svgEl(
      "text",
      {
        x: width,
        y: top + fretY(fret, maxFret, mapHeight) + 4,
        "text-anchor": "end",
        "font-size": 12,
        fill: "var(--soft)",
      },
      String(fret),
    ),
  );
  svg.replaceChildren(...marks);
}

function sectionRanges(bars) {
  const starts = [];
  bars.forEach((bar, index) => {
    if (bar.section) {
      starts.push({ name: bar.section, index });
    }
  });
  const total = bars.length;
  return starts.map((item, pos) => {
    const end = pos + 1 < starts.length ? starts[pos + 1].index : total;
    return {
      name: item.name,
      x: `${(item.index / total) * 100}%`,
      w: `${Math.max(0, ((end - item.index) / total) * 100 - 0.25)}%`,
    };
  });
}

function fitSectionLabels(svg, items) {
  if (!svg.clientWidth) {
    return;
  }
  for (const { rect, label, dx } of items) {
    label.removeAttribute("hidden");
    if (getComputedStyle(label).display === "none") {
      continue;
    }
    const available = rect.getBoundingClientRect().width;
    const needed = label.getComputedTextLength() + dx + 4;
    label.toggleAttribute("hidden", needed > available);
  }
}

function drawNeckMap(svg, bars, maxFret, height, options = {}) {
  const top = options.top ?? 0;
  const labelDx = options.labelDx ?? 8;
  const total = bars.length;
  const children = [];
  const sectionItems = [];

  for (const section of sectionRanges(bars)) {
    const group = svgEl("g");
    const rect = svgEl("rect", {
      x: section.x,
      y: top,
      width: section.w,
      height,
      rx: options.sectionRx ?? 9,
      fill: "var(--pale)",
    });
    const label = svgEl(
      "text",
      {
        class: "wide",
        x: section.x,
        dx: labelDx,
        y: options.labelY ?? top + height + 15,
        "font-size": 12,
        "font-weight": 500,
        fill: "var(--soft)",
      },
      section.name,
    );
    group.append(rect, label);
    sectionItems.push({ rect, label, dx: labelDx });
    children.push(group);
  }

  let loopRect = null;
  let headRect = null;
  if (options.interactive) {
    loopRect = svgEl("rect", { x: "0%", y: top, width: "0%", height, rx: 9, fill: "var(--nowpale)" });
    headRect = svgEl("rect", { x: "0%", y: top, width: "0%", height, rx: 6, fill: "var(--now)" });
    children.push(loopRect, headRect);
  } else if (options.spotIndex >= 0 && total > 0) {
    children.push(
      svgEl("rect", {
        x: `${(options.spotIndex / total) * 100}%`,
        y: top,
        width: `${(100 / total) * 0.8}%`,
        height,
        rx: 6,
        fill: "var(--now)",
      }),
    );
  }

  if (options.dottedLines) {
    for (const fret of fretMarks.filter((item) => item <= maxFret)) {
      const y = top + fretY(fret, maxFret, height);
      children.push(
        svgEl("line", {
          x1: 0,
          x2: "100%",
          y1: y,
          y2: y,
          stroke: "var(--staff)",
          "stroke-width": 1.5,
          "stroke-dasharray": "0.1 7",
          "stroke-linecap": "round",
        }),
      );
    }
  }

  const blocks = new Map();
  bars.forEach((bar, index) => {
    if (bar.lowest_fret == null || bar.highest_fret == null) {
      return;
    }
    const yTop = top + fretY(bar.highest_fret, maxFret, height);
    const yBottom = top + fretY(bar.lowest_fret, maxFret, height);
    const rect = svgEl("rect", {
      x: `${(index / total) * 100}%`,
      y: yTop - 3.5,
      width: `${(100 / total) * 0.8}%`,
      height: Math.max(7, yBottom - yTop + 7),
      rx: 3.5,
      fill: options.spotIndex === index ? "var(--onnow)" : "var(--hand)",
    });
    blocks.set(bar.number, rect);
    children.push(rect);
  });

  if (options.spotLabel && options.spotIndex >= 0 && total > 0) {
    const placeMiddle = total <= 2;
    const placeRight = !placeMiddle && options.spotIndex / total < 0.5;
    let x = `${(options.spotIndex / total) * 100}%`;
    let dx = "-6";
    let anchor = "end";
    if (placeMiddle) {
      x = "50%";
      dx = "0";
      anchor = "middle";
    } else if (placeRight) {
      x = `${((options.spotIndex + 1) / total) * 100}%`;
      dx = "6";
      anchor = "start";
    }
    children.push(
      svgEl(
        "text",
        {
          x,
          dx,
          y: 16,
          "text-anchor": anchor,
          "font-size": 14,
          "font-weight": 700,
          fill: "var(--ink)",
        },
        options.spotLabel,
      ),
    );
  }

  svg.replaceChildren(...children);
  mapObservers.get(svg)?.disconnect();
  const observer = new ResizeObserver(() => fitSectionLabels(svg, sectionItems));
  observer.observe(svg);
  mapObservers.set(svg, observer);
  fitSectionLabels(svg, sectionItems);
  document.fonts?.ready?.then(() => fitSectionLabels(svg, sectionItems));

  return { loopRect, headRect, blocks };
}
