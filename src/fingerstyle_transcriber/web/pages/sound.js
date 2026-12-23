function computeSongPeaks(buffer, bins) {
  const channel = buffer.getChannelData(0);
  const total = channel.length;
  const raw = new Float32Array(bins);
  let maxPeak = 0.001;
  for (let i = 0; i < bins; i++) {
    const start = Math.floor((i / bins) * total);
    const end = Math.max(start + 1, Math.floor(((i + 1) / bins) * total));
    let peak = 0;
    const step = Math.max(1, Math.floor((end - start) / 400));
    for (let j = start; j < end; j += step) {
      const value = Math.abs(channel[j]);
      if (value > peak) {
        peak = value;
      }
    }
    raw[i] = peak;
    if (peak > maxPeak) {
      maxPeak = peak;
    }
  }
  const peaks = [];
  for (let i = 0; i < bins; i++) {
    peaks.push(raw[i] / maxPeak);
  }
  return { peaks, maxPeak };
}

function computeGroupPeaks(buffer, maxPeak, groupBars, binsPerBar) {
  if (!buffer) {
    return [];
  }
  const channel = buffer.getChannelData(0);
  const rate = buffer.sampleRate;
  const peaks = [];
  for (const bar of groupBars) {
    for (let i = 0; i < binsPerBar; i++) {
      const t0 = timeOf(bar, (i / binsPerBar) * bar.length);
      const t1 = timeOf(bar, ((i + 1) / binsPerBar) * bar.length);
      const start = Math.max(0, Math.floor(t0 * rate));
      const end = Math.min(channel.length, Math.ceil(t1 * rate));
      let peak = 0;
      const step = Math.max(1, Math.floor((end - start) / 120));
      for (let j = start; j < end; j += step) {
        const value = Math.abs(channel[j]);
        if (value > peak) {
          peak = value;
        }
      }
      peaks.push(Math.min(1, peak / maxPeak));
    }
  }
  return peaks;
}

function createCheckSound(handlers) {
  let context = null;
  let recordingGain = null;
  let melodyGain = null;
  let chordsGain = null;
  let previewGain = null;

  let pageData = null;
  let melodyNotes = [];
  let chordEvents = [];
  let songEnd = 0;

  let recordingUrl = null;
  let recordingBuffer = null;
  let maxPeak = 1;
  let songPeaks = [];
  let loadingPromise = null;
  let soundLost = false;

  let soundMode = "both";
  let chordsEnabled = false;
  let playing = false;
  let playEpoch = 0;
  let zero = 0;
  let melodyIndex = 0;
  let melodyCursor = 0;
  let chordIndex = 0;
  let chordCursor = 0;
  let chordsSignature = "";
  let recordingSource = null;
  let melodyNodes = new Set();
  let chordNodes = new Set();
  let previewNodes = new Set();
  let playStartAt = 0;
  let scheduleTimer = 0;
  let frameHandle = 0;

  function ensureContext() {
    if (!context) {
      context = new AudioContext();
      recordingGain = new GainNode(context, { gain: soundMode === "melody" ? 0 : 0.6 });
      melodyGain = new GainNode(context, { gain: soundMode === "recording" ? 0 : 0.5 });
      chordsGain = new GainNode(context, { gain: 0.5 });
      previewGain = new GainNode(context, { gain: 0.5 });
      recordingGain.connect(context.destination);
      melodyGain.connect(context.destination);
      chordsGain.connect(context.destination);
      previewGain.connect(context.destination);
    }
    return context;
  }

  function applyGains() {
    if (!context) {
      return;
    }
    recordingGain.gain.value = soundMode === "melody" ? 0 : 0.6;
    melodyGain.gain.value = soundMode === "recording" ? 0 : 0.5;
  }

  function stopNodes(nodes) {
    for (const node of nodes) {
      try {
        node.stop();
      } catch {
      }
    }
    nodes.clear();
  }

  function playNote(pitch, start, end, output, nodes, loudness = 0.3) {
    const audioContext = ensureContext();
    const sound = new OscillatorNode(audioContext, {
      type: "triangle",
      frequency: 440 * 2 ** ((pitch - 69) / 12),
    });
    const volume = new GainNode(audioContext, { gain: 0 });
    const last = Math.max(end, start + 0.08);
    volume.gain.setValueAtTime(0, start);
    volume.gain.linearRampToValueAtTime(loudness, start + 0.01);
    volume.gain.setValueAtTime(loudness, Math.max(start + 0.01, last - 0.03));
    volume.gain.linearRampToValueAtTime(0, last);
    sound.connect(volume).connect(output);
    nodes.add(sound);
    sound.onended = () => nodes.delete(sound);
    sound.start(start);
    sound.stop(last);
    return sound;
  }

  function rebuildEvents() {
    if (!pageData) {
      return;
    }
    songEnd = pageData.seconds ?? (pageData.bars.length ? pageData.bars[pageData.bars.length - 1].end : 0);
    melodyNotes = pageData.notes.filter((note) => !note.left_out).sort((a, b) => a.start - b.start);
    const events = [];
    for (const bar of pageData.bars) {
      for (const chord of bar.chords) {
        if (!chord.pitches?.length) {
          continue;
        }
        const start = Math.max(0, timeOf(bar, chord.at));
        const end = Math.max(start + 0.08, timeOf(bar, chord.at + chord.length));
        events.push({ start, end, pitches: chord.pitches });
      }
    }
    events.sort((a, b) => a.start - b.start);
    chordEvents = events;
    chordsSignature = events
      .map((item) => `${item.start.toFixed(4)}:${item.end.toFixed(4)}:${item.pitches.join(",")}`)
      .join("|");
  }

  function findActiveIndex(list, cursor) {
    const index = list.findIndex((item) => item.end > cursor);
    return index === -1 ? list.length : index;
  }

  function resetMelodyFrom(cursor) {
    melodyCursor = cursor;
    melodyIndex = findActiveIndex(melodyNotes, cursor);
  }

  function resetChordsFrom(cursor) {
    chordCursor = cursor;
    chordIndex = findActiveIndex(chordEvents, cursor);
  }

  function scheduleWindow() {
    if (!playing || !context || !pageData) {
      return;
    }
    const nowSong = context.currentTime - zero;
    const horizon = Math.min(songEnd + 0.05, nowSong + 1.8);
    while (melodyIndex < melodyNotes.length && melodyNotes[melodyIndex].start < horizon) {
      const note = melodyNotes[melodyIndex];
      melodyIndex += 1;
      const start = Math.max(melodyCursor, note.start);
      if (note.end <= start) {
        continue;
      }
      const pitch = note.pitch + 12 * pageData.parts[note.part].octaves;
      const when = Math.max(context.currentTime + 0.005, zero + start);
      playNote(pitch, when, Math.max(when + 0.08, zero + note.end), melodyGain, melodyNodes);
    }
    if (chordsEnabled) {
      while (chordIndex < chordEvents.length && chordEvents[chordIndex].start < horizon) {
        const chord = chordEvents[chordIndex];
        chordIndex += 1;
        const start = Math.max(chordCursor, chord.start);
        if (chord.end <= start) {
          continue;
        }
        const when = Math.max(context.currentTime + 0.005, zero + start);
        const until = Math.max(when + 0.08, zero + chord.end);
        for (const pitch of chord.pitches) {
          playNote(pitch, when, until, chordsGain, chordNodes, 0.12);
        }
      }
    }
  }

  function frameTick() {
    if (!playing || !context) {
      return;
    }
    const now = Math.max(playStartAt, context.currentTime - zero);
    if (now >= songEnd) {
      stopPlayback();
      handlers.onEnded?.();
      return;
    }
    handlers.onTime?.(now);
    frameHandle = requestAnimationFrame(frameTick);
  }

  function stopPlayback() {
    playEpoch += 1;
    playing = false;
    if (scheduleTimer) {
      clearInterval(scheduleTimer);
      scheduleTimer = 0;
    }
    if (frameHandle) {
      cancelAnimationFrame(frameHandle);
      frameHandle = 0;
    }
    if (recordingSource) {
      try {
        recordingSource.stop();
      } catch {
      }
      recordingSource = null;
    }
    stopNodes(melodyNodes);
    stopNodes(chordNodes);
    handlers.onState?.(false);
  }

  async function ensureRecording(silent) {
    if (!pageData?.recording) {
      return null;
    }
    if (recordingBuffer) {
      return recordingBuffer;
    }
    if (!loadingPromise) {
      handlers.onLoading?.(true);
      const url = pageData.recording;
      loadingPromise = (async () => {
        try {
          const answer = await fetch(url);
          if (!answer.ok) {
            throw new Error(`HTTP ${answer.status}`);
          }
          const data = await answer.arrayBuffer();
          const audioContext = ensureContext();
          const decoded = await audioContext.decodeAudioData(data);
          recordingBuffer = decoded;
          const computed = computeSongPeaks(decoded, 400);
          songPeaks = computed.peaks;
          maxPeak = computed.maxPeak;
          if (soundLost) {
            soundLost = false;
            handlers.onClearLost?.();
          }
          handlers.onPeaksReady?.();
          return decoded;
        } finally {
          handlers.onLoading?.(false);
        }
      })();
    }
    try {
      return await loadingPromise;
    } catch {
      loadingPromise = null;
      if (!silent) {
        soundLost = true;
        handlers.onLost?.();
      }
      return null;
    }
  }

  async function play(from) {
    stopPlayback();
    if (!pageData) {
      return;
    }
    const epoch = ++playEpoch;
    const audioContext = ensureContext();
    await audioContext.resume();
    if (epoch !== playEpoch) {
      return;
    }
    if (pageData.recording && !recordingBuffer) {
      const buffer = await ensureRecording(false);
      if (epoch !== playEpoch || !buffer) {
        return;
      }
    }
    const startAt = from >= songEnd - 0.02 ? 0 : Math.max(0, from);
    playStartAt = startAt;
    zero = audioContext.currentTime + 0.02 - startAt;
    if (recordingBuffer) {
      recordingSource = new AudioBufferSourceNode(audioContext, { buffer: recordingBuffer });
      recordingSource.connect(recordingGain);
      recordingSource.start(zero + startAt, startAt);
    }
    resetMelodyFrom(startAt);
    resetChordsFrom(startAt);
    playing = true;
    soundLost = false;
    handlers.onClearLost?.();
    handlers.onState?.(true);
    scheduleWindow();
    scheduleTimer = setInterval(scheduleWindow, 200);
    frameHandle = requestAnimationFrame(frameTick);
  }

  function setPage(nextPage) {
    const oldOctaves = pageData ? pageData.parts.map((part) => part.octaves).join(",") : "";
    const oldChordsSig = chordsSignature;
    pageData = nextPage;
    const nextOctaves = nextPage.parts.map((part) => part.octaves).join(",");
    const nextUrl = nextPage.recording ?? null;
    if (nextUrl !== recordingUrl) {
      recordingUrl = nextUrl;
      recordingBuffer = null;
      songPeaks = [];
      loadingPromise = null;
      if (recordingUrl) {
        ensureRecording(true);
      }
    }
    rebuildEvents();
    if (playing && context) {
      const nowSong = currentSongTime();
      if (oldOctaves !== nextOctaves) {
        stopNodes(melodyNodes);
        resetMelodyFrom(nowSong);
      }
      if (chordsEnabled && oldChordsSig !== chordsSignature) {
        stopNodes(chordNodes);
        resetChordsFrom(nowSong);
      }
      scheduleWindow();
    }
  }

  function setSoundMode(mode) {
    soundMode = mode;
    applyGains();
  }

  function setChordsEnabled(enabled) {
    chordsEnabled = enabled;
    if (!playing || !context) {
      return;
    }
    if (!enabled) {
      stopNodes(chordNodes);
      return;
    }
    resetChordsFrom(currentSongTime());
    scheduleWindow();
  }

  function playChordPreview(chord) {
    if (playing || !chord?.pitches?.length) {
      return;
    }
    const audioContext = ensureContext();
    audioContext.resume();
    stopNodes(previewNodes);
    const start = audioContext.currentTime + 0.02;
    for (const pitch of chord.pitches) {
      playNote(pitch, start, start + 1.2, previewGain, previewNodes, 0.12);
    }
  }

  function currentSongTime() {
    if (!playing || !context) {
      return 0;
    }
    return Math.max(playStartAt, context.currentTime - zero);
  }

  addEventListener("pagehide", stopPlayback);

  return {
    setPage,
    play,
    stop: stopPlayback,
    isPlaying: () => playing,
    getSongTime: currentSongTime,
    setSoundMode,
    setChordsEnabled,
    playChordPreview,
    getSongPeaks: () => songPeaks,
    getGroupPeaks: (groupBars, binsPerBar) =>
      computeGroupPeaks(recordingBuffer, maxPeak, groupBars, binsPerBar),
  };
}
