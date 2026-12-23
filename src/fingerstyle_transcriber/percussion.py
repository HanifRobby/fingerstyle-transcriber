import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import stft

from fingerstyle_transcriber.lead_sheet import STEPS_PER_BEAT
from fingerstyle_transcriber.tools import SAMPLE_RATE

FRAME_SIZE = 2048
HOP = 256
FILTER_SIZE = 31
SEPARATION_MARGIN = 2.0
BANDS = {"kick": (30, 130), "body": (200, 1500), "snap": (1500, 8000)}
WINDOW_SECONDS = 0.05
STEPS_PER_EIGHTH = 2
EIGHTHS = 8
BACKBEATS = (2, 6)
CLEAR_HIT = 1.5
CLEAR_BACKBEAT = 0.6
FEWEST_WINDOWS = 8
ATTACK_SECONDS = 0.03
HIT_LEVEL = 0.5


def hit_sound(rate):
    time = np.arange(round(0.25 * rate)) / rate
    strings = sum(
        level * np.sin(2 * np.pi * harmonic * frequency * time) / harmonic
        for frequency, level in ((110.0, 1.0), (146.8, 0.7))
        for harmonic in range(1, 9)
    )
    drop = 95 * time + 0.54 * (1 - np.exp(-time / 0.012))
    thump = np.sin(2 * np.pi * drop)
    spectrum = np.fft.rfft(np.random.default_rng(1).standard_normal(len(time)))
    frequencies = np.fft.rfftfreq(len(time), 1 / rate)
    spectrum[(frequencies < 900) | (frequencies > 3000)] = 0
    scrape = np.fft.irfft(spectrum, len(time))
    parts = ((strings, 0.7, 0.018), (thump, 0.6, 0.022), (scrape, 0.22, 0.007))
    sound = sum(
        level * part / np.abs(part).max() * np.exp(-time / decay) for part, level, decay in parts
    )
    return (sound * np.minimum(1, time / 0.001)).astype(np.float32)


def add_hits(track, hits, melody, rate):
    def loudness(sound):
        return np.sqrt(np.mean(sound[: round(ATTACK_SECONDS * rate)] ** 2))

    starts = [round(start * rate) for start in melody if 0 <= start * rate < len(track) - 1]
    if not hits or not starts:
        return track

    sound = hit_sound(rate)
    usual = np.median([loudness(track[start:]) for start in starts])
    sound *= HIT_LEVEL * usual / loudness(sound)
    mixed = track.copy()
    for start in hits:
        room = mixed[max(0, round(start * rate)) :][: len(sound)]
        room += sound[: len(room)]
    return mixed


def percussive_attacks(samples):
    _, _, spectrum = stft(samples, SAMPLE_RATE, nperseg=FRAME_SIZE, noverlap=FRAME_SIZE - HOP)
    spectrum = np.abs(spectrum).astype(np.float32)
    sustained = median_filter(spectrum, (1, FILTER_SIZE)) * SEPARATION_MARGIN
    broad = median_filter(spectrum, (FILTER_SIZE, 1))
    share = broad**2 / np.maximum(broad**2 + sustained**2, np.finfo(np.float32).tiny)
    level = np.log1p(20 * spectrum * share / max(np.percentile(spectrum, 99), 1e-9))
    rise = np.maximum(0, np.diff(level, axis=1, prepend=level[:, :1]))
    frequencies = np.fft.rfftfreq(FRAME_SIZE, 1 / SAMPLE_RATE)
    return {
        name: rise[(low <= frequencies) & (frequencies < high)].mean(axis=0)
        for name, (low, high) in BANDS.items()
    }


def drum_strengths(samples, times):
    attacks = percussive_attacks(samples)
    reach = min(WINDOW_SECONDS, np.diff(times).min() / STEPS_PER_EIGHTH / 2)
    edges = np.clip([times - reach, times + reach], 0, None) * SAMPLE_RATE / HOP
    windows = [slice(int(first), int(last) + 1) for first, last in edges.T]
    strengths = {}
    for name, attack in attacks.items():
        peaks = np.array([attack[window].max(initial=0) for window in windows])
        strengths[name] = peaks / max(peaks.mean(), 1e-9)
    return strengths["snap"] * strengths["body"] / (strengths["kick"] + 0.2)


def four_beat_windows(barlines, meters):
    starts, open_half = [], None
    for start, meter in zip(barlines, meters, strict=False):
        if meter == "4/4":
            starts.append(start)
        elif meter == "2/4" and open_half is not None:
            starts.append(open_half)
        open_half = start if meter == "2/4" and open_half is None else None
    return starts


def find_hits(samples, grid):
    barlines = [round(line * STEPS_PER_BEAT) for line in grid.barlines]
    times = np.array([grid.seconds(step) for step in range(0, barlines[-1], STEPS_PER_EIGHTH)])
    strengths = drum_strengths(samples, times)
    starts = [start // STEPS_PER_EIGHTH for start in four_beat_windows(barlines, grid.meters)]
    windows = {start: strengths[start : start + EIGHTHS] for start in starts}
    strongest = [set(np.argsort(w)[-2:]) for w in windows.values() if w.max() >= CLEAR_HIT]

    def share(is_match):
        matches = sum(map(is_match, strongest))
        return round(matches / len(strongest), 2) if strongest else 0.0

    on_backbeats = share(lambda pair: bool(pair & set(BACKBEATS)))
    between_beats = share(lambda pair: all(eighth % 2 for eighth in pair))
    is_found = on_backbeats >= CLEAR_BACKBEAT and len(strongest) >= FEWEST_WINDOWS
    hits = [
        round(float(times[start + eighth]), 3)
        for start, window in windows.items()
        for eighth in BACKBEATS
        if is_found and window[eighth] >= CLEAR_HIT
    ]
    return {
        "backbeat": is_found,
        "share_on_beats_2_and_4": on_backbeats,
        "share_between_beats": between_beats,
        "seconds": hits,
    }


def describe_hits(report):
    if report["backbeat"]:
        return (
            f"hits: {len(report['seconds'])} on beats 2 and 4, strongest there in "
            f"{report['share_on_beats_2_and_4']:.0%} of the bars"
        )
    if report["share_between_beats"] >= CLEAR_BACKBEAT:
        return (
            "hits: no clear backbeat on beats 2 and 4; the drums fall between the beats, "
            "so the song may be written at half tempo"
        )
    return "hits: no clear backbeat"
