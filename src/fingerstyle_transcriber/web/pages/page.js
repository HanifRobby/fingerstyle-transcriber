const root = document.documentElement;
const computerIsDark = matchMedia("(prefers-color-scheme: dark)");

function rememberedTheme() {
  return localStorage.getItem("theme");
}

function showTheme() {
  root.dataset.theme = rememberedTheme() ?? (computerIsDark.matches ? "dark" : "light");
  const button = document.getElementById("theme");
  if (button) {
    const other = root.dataset.theme === "dark" ? "light" : "dark";
    button.ariaLabel = button.title = `Switch to ${other} mode`;
  }
}

function switchTheme() {
  localStorage.setItem("theme", root.dataset.theme === "dark" ? "light" : "dark");
  showTheme();
}

function loadFonts() {
  const families = ["M+PLUS+Rounded+1c:wght@400;500;700;800", "Noto+Music&text=%E2%99%AD%E2%99%AF"];
  for (const family of families) {
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = `https://fonts.googleapis.com/css2?family=${family}&display=swap`;
    document.head.append(link);
  }
}

function fromTemplate(id) {
  return document.getElementById(id).content.firstElementChild.cloneNode(true);
}

function setText(element, text) {
  if (element.textContent !== text) {
    element.textContent = text;
  }
}

function say(text) {
  document.getElementById("news").textContent = text;
}

async function send(path, body) {
  const answer = await fetch(path, { method: "POST", body });
  if (!answer.ok) {
    throw new Error((await answer.json()).error);
  }
}

async function readState(path, show) {
  const lost = document.getElementById("lost");
  try {
    const answer = await fetch(path);
    if (!answer.ok) {
      throw new Error(answer.statusText);
    }
    show(await answer.json());
    lost.hidden = true;
  } catch {
    if (lost.hidden) {
      lost.textContent = "The program is closed. Start it again, and this page continues by itself.";
      lost.hidden = false;
    }
  }
}

function keepReading(path, show) {
  const read = async () => {
    if (!document.hidden) {
      await readState(path, show);
    }
    setTimeout(read, 1000);
  };
  read();
}

showTheme();
loadFonts();
computerIsDark.addEventListener("change", showTheme);
document.addEventListener("DOMContentLoaded", () => {
  showTheme();
  document.getElementById("theme").addEventListener("click", switchTheme);
});
