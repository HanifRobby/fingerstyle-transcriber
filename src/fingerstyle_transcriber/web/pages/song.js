const svgNs = "http://www.w3.org/2000/svg";
const fretMarks = [3, 7, 12, 15, 19];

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
  document.getElementById("song-title").textContent = song.title;
  const artist = document.getElementById("song-artist");
  artist.textContent = song.artist;
  artist.hidden = !song.artist;
  document.getElementById("song-nav").ariaLabel = song.title;
  const versions = document.getElementById("nav-versions");
  const tab = document.getElementById("nav-tab");
  versions.href = `/song/${song.id}/versions`;
  tab.href = `/song/${song.id}/tab`;
  (active === "versions" ? versions : tab).ariaCurrent = "page";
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

function beatPoints(bar) {
  const beats = bar.beats?.[0]?.at === 0 ? bar.beats : [{ at: 0, time: bar.start }, ...(bar.beats ?? [])];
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

function drawFretAxis(svg, maxFret, mapHeight, width) {
  const marks = fretMarks.filter((fret) => fret <= maxFret).map((fret) =>
    svgEl(
      "text",
      {
        x: width,
        y: fretY(fret, maxFret, mapHeight) + 4,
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

function drawNeckMap(svg, bars, maxFret, height, options = {}) {
  const total = bars.length;
  const children = [];
  for (const section of sectionRanges(bars)) {
    const group = svgEl("g");
    group.append(
      svgEl("rect", {
        x: section.x,
        y: 0,
        width: section.w,
        height,
        rx: options.sectionRx ?? 9,
        fill: "var(--pale)",
      }),
      svgEl(
        "text",
        {
          class: "wide",
          x: section.x,
          dx: options.labelDx ?? 8,
          y: options.labelY ?? height + 15,
          "font-size": 12,
          "font-weight": 500,
          fill: "var(--soft)",
        },
        section.name,
      ),
    );
    children.push(group);
  }

  let loopRect = null;
  let headRect = null;
  if (options.interactive) {
    loopRect = svgEl("rect", { x: "0%", y: 0, width: "0%", height, rx: 9, fill: "var(--nowpale)" });
    headRect = svgEl("rect", { x: "0%", y: 0, width: "0%", height, rx: 6, fill: "var(--now)" });
    children.push(loopRect, headRect);
  } else if (options.spotIndex >= 0 && total > 0) {
    children.push(
      svgEl("rect", {
        x: `${(options.spotIndex / total) * 100}%`,
        y: 0,
        width: `${(100 / total) * 0.8}%`,
        height,
        rx: 6,
        fill: "var(--now)",
      }),
    );
  }

  if (options.dottedLines) {
    for (const fret of fretMarks.filter((item) => item <= maxFret)) {
      const y = fretY(fret, maxFret, height);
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
    const yTop = fretY(bar.highest_fret, maxFret, height);
    const yBottom = fretY(bar.lowest_fret, maxFret, height);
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
    let dx = "-10";
    let anchor = "end";
    if (placeMiddle) {
      x = "50%";
      dx = "0";
      anchor = "middle";
    } else if (placeRight) {
      x = `${((options.spotIndex + 1) / total) * 100}%`;
      dx = "10";
      anchor = "start";
    }
    children.push(
      svgEl(
        "text",
        {
          x,
          dx,
          y: 24,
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
  return { loopRect, headRect, blocks };
}
