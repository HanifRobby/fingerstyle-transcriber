const songId = location.pathname.split("/")[2];

async function showSong() {
  const line = document.getElementById("line");
  for (const page of ["check", "versions", "tab"]) {
    document.getElementById(`nav-${page}`).href = `/song/${songId}/${page}`;
  }
  const answer = await fetch(`/api/songs/${songId}/check`);
  if (!answer.ok) {
    line.textContent = "This song could not be read. Go back to Songs and try again.";
    return;
  }
  const { title, artist } = await answer.json();
  document.title = `${title}, check`;
  document.getElementById("song-title").textContent = title;
  document.getElementById("song-artist").textContent = artist;
  document.getElementById("song-artist").hidden = !artist;
  document.getElementById("song-nav").ariaLabel = title;
  line.textContent = "This page is not ready yet.";
}

showSong();
