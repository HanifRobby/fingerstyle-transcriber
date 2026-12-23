const queueList = document.getElementById("queue");
const songList = document.getElementById("songs");
const filePicker = document.getElementById("files");
const dropZone = document.getElementById("drop");
const adding = document.getElementById("adding");
const refused = document.getElementById("refused");
const buttonNames = { stop: "Stop", start: "Start again", remove: "Remove", cancel: "Cancel", tab: "Make the tab" };
const buttonsOf = {
  running: ["stop"],
  waiting: ["remove"],
  refused: ["remove"],
  stopped: ["start", "remove"],
  failed: ["start", "remove"],
};
const shown = new Map();
let waitingFiles = [];
let isAdding = false;

function fillSong(row, song) {
  row.querySelector(".song strong").textContent = song.title;
  row.querySelector(".song .note").textContent = song.note;
}

function fillFacts(row, line, more) {
  row.querySelector(".line").textContent = line;
  row.querySelector(".more").textContent = more;
}

function actionButton(song, action) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "button";
  button.textContent = buttonNames[action];
  button.ariaLabel = `${buttonNames[action]}: ${song.title}`;
  button.addEventListener("click", async () => {
    await send(`/api/songs/${song.id}/${action}`).catch(() => {});
    await readState("/api/songs", showSongs);
  });
  return button;
}

function queueRow(song) {
  const isRunning = song.state === "running";
  const row = fromTemplate(isRunning ? "running-row" : "queue-row");
  if (isRunning) {
    song.steps.forEach((name, index) => {
      const step = document.createElement("li");
      step.textContent = name;
      row.querySelector(".steps").append(step);
      step.classList.toggle("past", index < song.step);
      if (index === song.step) {
        step.ariaCurrent = "step";
      }
    });
  } else {
    fillFacts(row, ...song.problem);
    row.querySelector("svg").toggleAttribute("hidden", !["refused", "failed"].includes(song.state));
  }
  row.querySelector(".actions").append(
    ...(song.can_cancel ? ["cancel"] : buttonsOf[song.state]).map((action) => actionButton(song, action)),
  );
  return row;
}

function songRow(song) {
  const row = fromTemplate("song-row");
  const actions = row.querySelector(".actions");
  fillFacts(row, song.line, song.more);
  if (song.can_make_tab) {
    const button = actionButton(song, "tab");
    button.classList.add("primary");
    actions.append(button);
  }
  if (!song.has_tab_page && song.has_check_page) {
    const link = document.createElement("a");
    link.className = "button";
    link.href = `/song/${song.id}/check`;
    link.textContent = "Check";
    link.ariaLabel = `Check: ${song.title}`;
    actions.append(link);
  }
  if (song.has_tab_page) {
    const link = document.createElement("a");
    link.className = "button";
    link.href = `/song/${song.id}/tab`;
    link.textContent = "Open tab";
    link.ariaLabel = `Open tab: ${song.title}`;
    actions.append(link);
  } else if (song.pdf) {
    const link = document.createElement("a");
    link.className = "button";
    link.href = `/pdf/${song.id}/${song.pdf}`;
    link.target = "_blank";
    link.textContent = song.pdf === "tab" ? "Open tab" : "Open lead sheet";
    link.ariaLabel = `${link.textContent}: ${song.title} (PDF, new tab)`;
    actions.append(link);
  }
  return row;
}

function showRows(list, songs, makeRow) {
  const rows = songs.map((song) => {
    const { elapsed, ...lasting } = song;
    const look = JSON.stringify(lasting);
    let row = shown.get(song.id);
    if (row?.look !== look) {
      row = { look, element: makeRow(song) };
      row.element.dataset.song = song.id;
      fillSong(row.element, song);
      shown.set(song.id, row);
    }
    if (elapsed !== undefined) {
      setText(row.element.querySelector(".elapsed"), describeTime(elapsed));
    }
    return row.element;
  });
  if (rows.length !== list.children.length || rows.some((row, at) => row !== list.children[at])) {
    list.replaceChildren(...rows);
  }
}

function describeTime(seconds) {
  const whole = Math.floor(seconds / 60);
  const rest = seconds % 60;
  const parts = [];
  if (whole) {
    parts.push(`${whole} ${whole === 1 ? "minute" : "minutes"}`);
  }
  if (rest || !whole) {
    parts.push(`${rest} ${rest === 1 ? "second" : "seconds"}`);
  }
  return `${parts.join(" ")} so far`;
}

function showSongs({ queue, songs }) {
  const focused = document.activeElement.closest("[data-song]")?.dataset.song;
  document.getElementById("progress").hidden = queue.length === 0;
  showRows(queueList, queue, queueRow);
  if (songs.length) {
    showRows(songList, songs, songRow);
  } else if (!songList.children.length || songList.querySelector("[data-song]")) {
    const empty = document.createElement("li");
    empty.className = "row note";
    empty.textContent = "Your finished songs appear here.";
    songList.replaceChildren(empty);
  }
  if (focused && document.activeElement === document.body) {
    const button = document.querySelector(`[data-song="${focused}"] .button`);
    (button ?? document.getElementById("add")).focus();
  }
  tellNews(queue, songs);
}

const told = new Map();
let isFirstLook = true;

function tellNews(queue, songs) {
  const news = [];
  const now = new Map();
  for (const song of queue) {
    now.set(song.id, `${song.title}: ${song.steps?.[song.step] ?? song.problem[0]}`);
  }
  for (const song of songs) {
    now.set(song.id, `${song.title}: ${song.problem ? song.line : "finished"}`);
  }
  for (const [id, text] of now) {
    if (told.get(id) !== text) {
      told.set(id, text);
      news.push(text);
    }
  }
  if (news.length && !isFirstLook) {
    say(news.join(". "));
  }
  isFirstLook = false;
}

async function addFiles(files) {
  if (!files.length) {
    return;
  }
  waitingFiles.push(...files);
  if (isAdding) {
    return;
  }

  isAdding = true;
  refused.replaceChildren();
  while (waitingFiles.length) {
    const file = waitingFiles.shift();
    const left = waitingFiles.length ? `, ${waitingFiles.length} more to go` : "";
    adding.textContent = `Adding ${file.name}${left}`;
    try {
      await send(`/api/songs?name=${encodeURIComponent(file.name.toWellFormed())}`, file);
    } catch {
      const item = document.createElement("li");
      item.textContent = `${file.name} could not be added. Check that it is a file and that the disk has space, then try again.`;
      refused.append(item);
    }
    await readState("/api/songs", showSongs);
  }
  adding.textContent = "";
  isAdding = false;
}

document.getElementById("add").addEventListener("click", () => filePicker.click());
filePicker.addEventListener("change", () => {
  addFiles([...filePicker.files]);
  filePicker.value = "";
});
addEventListener("dragover", (event) => {
  event.preventDefault();
  dropZone.classList.add("over");
});
addEventListener("dragleave", (event) => {
  if (!event.relatedTarget) {
    dropZone.classList.remove("over");
  }
});
addEventListener("drop", (event) => {
  event.preventDefault();
  dropZone.classList.remove("over");
  addFiles([...event.dataTransfer.files]);
});
addEventListener("beforeunload", (event) => {
  if (isAdding) {
    event.preventDefault();
  }
});
keepReading("/api/songs", showSongs);
