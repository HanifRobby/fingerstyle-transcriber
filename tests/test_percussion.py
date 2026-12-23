import numpy as np
import pytest

from fingerstyle_transcriber.lead_sheet import BeatGrid
from fingerstyle_transcriber.percussion import add_hits, describe_hits, find_hits
from fingerstyle_transcriber.tools import SAMPLE_RATE

BEAT = 0.5
BARS = 20


def song(count, drum_beats):
    beats = BARS * count
    grid = BeatGrid([(i * BEAT, i % count + 1, count, 4) for i in range(beats + 1)])
    time = np.arange(round(beats * BEAT * SAMPLE_RATE)) / SAMPLE_RATE
    samples = 0.1 * np.sin(2 * np.pi * 220 * time)
    burst = np.random.default_rng(0).standard_normal(1200) * np.exp(-np.arange(1200) / 250)
    for bar in range(BARS):
        for beat in drum_beats:
            start = round((bar * count + beat) * BEAT * SAMPLE_RATE)
            samples[start : start + len(burst)] += 0.5 * burst
    return samples, grid


@pytest.mark.parametrize(("count", "drum_beats"), [(4, (1, 3)), (2, (1,))])
def test_hits_are_found_on_a_backbeat(count, drum_beats):
    report = find_hits(*song(count, drum_beats))

    expected = [(bar * count + beat) * BEAT for bar in range(BARS) for beat in drum_beats]
    assert report["seconds"] == expected
    assert describe_hits(report).startswith(f"hits: {len(expected)} on beats 2 and 4")


@pytest.mark.parametrize(
    ("count", "drum_beats", "reason"),
    [
        (2, (0.5, 1.5), "half tempo"),
        (4, (0, 2), "no clear backbeat"),
        (3, (1, 2), "no clear backbeat"),
    ],
)
def test_other_drum_patterns_give_no_hits(count, drum_beats, reason):
    report = find_hits(*song(count, drum_beats))

    assert report["seconds"] == []
    assert reason in describe_hits(report)


def test_silence_gives_no_hits():
    samples, grid = song(4, ())

    assert find_hits(samples * 0, grid)["seconds"] == []


def test_hits_are_mixed_at_their_times_below_the_melody():
    track = np.zeros(SAMPLE_RATE * 3, dtype=np.float32)
    track[:2000] = 0.5

    mixed = add_hits(track, [1.0, 2.99], [0.0], SAMPLE_RATE)

    added = np.flatnonzero(mixed != track)
    assert added[0] == pytest.approx(SAMPLE_RATE, abs=5)
    assert len(mixed) == len(track)
    assert 0.05 < np.sqrt(np.mean(mixed[SAMPLE_RATE:][:660] ** 2)) < 0.5
