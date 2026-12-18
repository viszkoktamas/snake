"""The original soundtrack: C - G - Am - F, 4/4, 110 BPM.

:func:`compose` describes the song as data and :func:`render` turns that data
into sound, so the musical content can be verified without listening.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

import numpy as np

from snake_game.audio import synth
from snake_game.audio.synth import SAMPLE_RATE, Envelope, Instrument, Pcm, Signal

TEMPO_BPM = 110
BEATS_PER_BAR = 4
MUSIC_PEAK = 0.6
ECHO_BEATS = 0.75
ECHO_LEVEL = 0.28


@dataclass(frozen=True)
class Chord:
    """A triad with the octave placement used by each accompaniment part."""

    name: str
    notes: tuple[str, str, str]
    bass: int
    pad: tuple[int, int, int]


# Pads move as little as possible from chord to chord (voice leading).
PROGRESSION = (
    Chord("C", ("C", "E", "G"), bass=48, pad=(60, 64, 67)),
    Chord("G", ("G", "B", "D"), bass=43, pad=(59, 62, 67)),
    Chord("Am", ("A", "C", "E"), bass=45, pad=(60, 64, 69)),
    Chord("F", ("F", "A", "C"), bass=41, pad=(60, 65, 69)),
)
CYCLE_BEATS = len(PROGRESSION) * BEATS_PER_BAR


class Part(Enum):
    """The parts of the arrangement."""

    BASS = auto()
    PAD = auto()
    ARPEGGIO = auto()
    LEAD = auto()
    KICK = auto()
    SNARE = auto()
    HAT = auto()


DRUMS = frozenset({Part.KICK, Part.SNARE, Part.HAT})


@dataclass(frozen=True)
class NoteEvent:
    """A note; ``beat`` and ``length`` are in quarter notes."""

    part: Part
    beat: float
    length: float
    pitch: int
    velocity: float = 1.0


@dataclass(frozen=True)
class Section:
    """What plays during one pass over the four chords."""

    arpeggio: tuple[int | None, ...]
    """Eighth-note pattern of chord-tone indices; 3 to 5 are an octave up."""
    melody: tuple[tuple[float, float, int], ...] = ()
    """(beat, length, MIDI note) relative to the start of the section."""
    drums: bool = True
    walking_bass: bool = True


_RISING = (0, 1, 2, 3, 2, 1, 2, 1)
_ROLLING = (0, 2, 1, 3, 2, 4, 3, 1)
_SPARSE = (0, None, 2, None, 3, None, 2, None)

_THEME = (
    (0, 1, 76), (1, 0.5, 79), (1.5, 0.5, 76), (2, 0.5, 74), (2.5, 1.5, 72),
    (4, 1, 74), (5, 0.5, 71), (5.5, 0.5, 74), (6, 1.5, 79),
    (8, 1, 76), (9, 0.5, 72), (9.5, 0.5, 76), (10, 1, 81), (11, 1, 76),
    (12, 1, 77), (13, 0.5, 81), (13.5, 0.5, 77), (14, 1.5, 72),
)  # fmt: skip
_ANSWER = (
    (0, 0.5, 79), (0.5, 0.5, 76), (1, 1, 72), (2.5, 0.5, 74), (3, 1, 76),
    (4, 0.5, 74), (4.5, 0.5, 79), (5, 1.5, 83), (7, 1, 79),
    (8, 0.5, 81), (8.5, 0.5, 76), (9, 1, 72), (10.5, 0.5, 74), (11, 1, 76),
    (12, 1.5, 77), (13.5, 0.5, 76), (14, 2, 72),
)  # fmt: skip
_REST = (
    (0, 3, 79), (4, 2, 74), (6, 2, 71), (8, 3, 72), (11, 1, 76), (12, 3, 69),
)  # fmt: skip

SONG = (
    Section(_RISING, drums=False, walking_bass=False),
    Section(_RISING),
    Section(_RISING, _THEME),
    Section(_ROLLING, _THEME),
    Section(_ROLLING, _ANSWER),
    Section(_RISING, _THEME),
    Section(_SPARSE, _REST, drums=False, walking_bass=False),
    Section(_SPARSE, _REST),
)
SONG_BEATS = len(SONG) * CYCLE_BEATS

_INSTRUMENTS = {
    Part.BASS: Instrument((1.0, 0.35, 0.1), Envelope(0.012, 0.18, 0.65, 0.09)),
    Part.PAD: Instrument(
        (1.0, 0.3, 0.14, 0.06), Envelope(0.35, 0.4, 0.75, 0.9), detune_cents=6
    ),
    Part.ARPEGGIO: Instrument((1.0, 0.0, 0.16, 0.0, 0.05), Envelope(0.004, 0.3, 0, 0.12)),
    Part.LEAD: Instrument(
        (1.0, 0.32, 0.18, 0.05), Envelope(0.02, 0.22, 0.55, 0.22), vibrato_cents=14
    ),
}
_LEVELS = {
    Part.BASS: 0.42,
    Part.PAD: 0.15,
    Part.ARPEGGIO: 0.2,
    Part.LEAD: 0.3,
    Part.KICK: 0.42,
    Part.SNARE: 0.13,
    Part.HAT: 0.06,
}
_PANS = {Part.ARPEGGIO: -0.35, Part.LEAD: 0.15, Part.HAT: 0.4}


def compose() -> list[NoteEvent]:
    """Return every note of one pass through the song."""
    events: list[NoteEvent] = []
    for index, section in enumerate(SONG):
        start = index * CYCLE_BEATS
        for bar, chord in enumerate(PROGRESSION):
            events += _accompaniment(section, chord, start + bar * BEATS_PER_BAR)
        events += [
            NoteEvent(Part.LEAD, start + beat, length, pitch)
            for beat, length, pitch in section.melody
        ]
    return events


def _accompaniment(section: Section, chord: Chord, start: float) -> list[NoteEvent]:
    """Return one bar of pads, bass, arpeggio and drums."""
    events = [NoteEvent(Part.PAD, start, BEATS_PER_BAR, pitch) for pitch in chord.pad]
    if section.walking_bass:
        fifth = chord.bass + 7
        events += [
            NoteEvent(Part.BASS, start, 1.4, chord.bass),
            NoteEvent(Part.BASS, start + 1.5, 0.45, chord.bass, 0.7),
            NoteEvent(Part.BASS, start + 2, 0.9, fifth, 0.85),
            NoteEvent(Part.BASS, start + 3, 0.9, chord.bass, 0.85),
        ]
    else:
        events.append(NoteEvent(Part.BASS, start, 3.6, chord.bass, 0.85))

    tones = [pitch + octave for octave in (12, 24) for pitch in chord.pad]
    for eighth, tone in enumerate(section.arpeggio):
        if tone is not None:
            accent = 1.0 if eighth % 4 == 0 else 0.75
            events.append(
                NoteEvent(Part.ARPEGGIO, start + eighth / 2, 0.5, tones[tone], accent)
            )
    if section.drums:
        events += _drum_bar(start)
    return events


def _drum_bar(start: float) -> list[NoteEvent]:
    """Return a light 4/4 beat: kick on 1 and 3, snare on 2 and 4."""
    hits = [NoteEvent(Part.KICK, start + beat, 0, 0) for beat in (0, 2)]
    hits += [NoteEvent(Part.SNARE, start + beat, 0, 0) for beat in (1, 3)]
    hits += [
        NoteEvent(Part.HAT, start + eighth / 2, 0, 0, 1.0 if eighth % 2 else 0.55)
        for eighth in range(2 * BEATS_PER_BAR)
    ]
    return hits


def beats_to_samples(beats: float) -> int:
    """Convert a musical position to a sample index."""
    return round(beats * 60 / TEMPO_BPM * SAMPLE_RATE)


def render(events: list[NoteEvent], total_beats: float) -> Signal:
    """Mix events into a stereo loop of exactly ``total_beats``."""
    dry = np.zeros((beats_to_samples(total_beats), 2), dtype=np.float32)
    echoed = np.zeros_like(dry)
    drums = {Part.KICK: synth.kick(), Part.SNARE: synth.snare(), Part.HAT: synth.hat()}
    for event in events:
        if event.part in DRUMS:
            sound = drums[event.part]
        else:
            seconds = event.length * 60 / TEMPO_BPM
            sound = _INSTRUMENTS[event.part].render(event.pitch, seconds)
        gain = synth.pan_gain(
            _LEVELS[event.part] * event.velocity, _PANS.get(event.part, 0.0)
        )
        bus = echoed if event.part in (Part.LEAD, Part.ARPEGGIO) else dry
        synth.add_wrapped(bus, sound, beats_to_samples(event.beat), gain)

    # Rolling is circular, so the echo crosses the loop point too. Swapping
    # the channels makes the repeats answer from the other side.
    delay = beats_to_samples(ECHO_BEATS)
    first = np.roll(echoed, delay, axis=0)[:, ::-1] * np.float32(ECHO_LEVEL)
    second = np.roll(echoed, 2 * delay, axis=0) * np.float32(ECHO_LEVEL**2)
    return synth.normalize(dry + echoed + first + second, MUSIC_PEAK)


def build_music() -> Pcm:
    """Return the complete soundtrack, ready for gapless looping."""
    return synth.to_pcm(render(compose(), SONG_BEATS))
