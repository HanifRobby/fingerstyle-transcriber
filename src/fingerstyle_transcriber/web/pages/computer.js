const partList = document.getElementById("parts");
const heading = document.getElementById("heading");
const hint = document.getElementById("hint");
const shown = new Map();

function gigabytes(bytes) {
  return (bytes / 1e9).toFixed(1);
}

function readyPart() {
  return fromTemplate("ready-part");
}

function missingPart(part) {
  const row = fromTemplate("missing-part");
  const code = row.querySelector("code");
  const copy = row.querySelector(".copy");
  code.hidden = copy.hidden = !part.command;
  code.textContent = part.command ?? "";
  copy.ariaLabel = `Copy the line for ${part.name}`;
  copy.addEventListener("click", async () => {
    await navigator.clipboard.writeText(part.command);
    copy.textContent = "Copied";
    say("Copied");
  });
  const look = row.querySelector(".look");
  look.ariaLabel = `Look again for ${part.name}`;
  look.addEventListener("click", async () => {
    look.textContent = "Looking";
    say("");
    await readState("/api/computer", showComputer);
    look.textContent = "Look again";
    if (look.isConnected) {
      say(`${part.name}: ${row.querySelector(".state").textContent}`);
    } else {
      heading.focus();
    }
  });
  return row;
}

function downloadPart() {
  const row = fromTemplate("download-part");
  const button = row.querySelector(".switch");
  button.addEventListener("click", async () => {
    await send(`/api/download/${button.dataset.action}`);
    await readState("/api/computer", showComputer);
    if (!button.isConnected) {
      heading.focus();
    }
  });
  return row;
}

function fillDownload(row, state) {
  const percent = Math.floor((state.bytes / state.total) * 100);
  const bar = row.querySelector(".bar");
  const button = row.querySelector(".switch");
  const problem = row.querySelector(".problem");
  setText(row.querySelector(".got"), gigabytes(state.bytes));
  setText(row.querySelector(".total"), gigabytes(state.total));
  bar.ariaValueNow = percent;
  bar.ariaValueText = `${gigabytes(state.bytes)} of ${gigabytes(state.total)} GB`;
  bar.firstElementChild.style.width = `${percent}%`;
  button.dataset.action = state.running ? "pause" : "start";
  const continueText = state.bytes ? "Continue download" : "Download";
  setText(button, state.running ? "Pause download" : continueText);
  problem.hidden = !state.problem;
  setText(problem, state.problem ?? "");
}

function kindOf(part) {
  if (part.ready) {
    return "ready";
  }
  return part.download ? "download" : "missing";
}

function showComputer({ ready, heading: title, parts }) {
  if (heading.textContent !== title) {
    heading.textContent = title;
    say(title);
  }
  const makers = { ready: readyPart, missing: missingPart, download: downloadPart };
  const rows = parts.map((part) => {
    const kind = kindOf(part);
    let row = shown.get(part.name);
    if (row?.kind !== kind) {
      row = { kind, element: makers[kind](part) };
      row.element.querySelector("h2").textContent = part.name;
      shown.set(part.name, row);
    }
    setText(row.element.querySelector(".note"), part.note);
    if (kind === "missing") {
      setText(row.element.querySelector(".state"), part.state);
    }
    if (kind === "download") {
      fillDownload(row.element, part.download);
    }
    return row.element;
  });
  if (rows.length !== partList.children.length || rows.some((row, at) => row !== partList.children[at])) {
    partList.replaceChildren(...rows);
  }
  const isDownloading = parts.some((part) => part.download?.running);
  const moment = isDownloading ? "while the model downloads" : "before everything is here";
  setText(
    hint,
    ready ? "" : `You can add songs ${moment}. They wait and start by themselves.`,
  );
}

keepReading("/api/computer", showComputer);
