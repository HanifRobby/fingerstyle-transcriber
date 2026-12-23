const song = location.pathname.split("/")[2];

async function showSong() {
  const line = document.getElementById("line");
  const answer = await fetch(`/api/songs/${song}`);
  if (!answer.ok) {
    line.textContent = "This song could not be read. Go back to Songs and try again.";
    return;
  }
  const { title, versions } = await answer.json();
  document.getElementById("title").textContent = title;
  line.textContent = versions.length
    ? "The tab is made. This page cannot show it yet; open the PDF from Songs."
    : "This song has no tab yet. Make it on the Songs page.";
}

showSong();
