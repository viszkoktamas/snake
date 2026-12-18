"""Waveform building blocks: envelopes, instruments and mixing.

Mono signals have shape ``(n,)`` and stereo signals ``(n, 2)``; both are
32-bit floats where 1.0 is full scale.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import numpy.typing as npt

SAMPLE_RATE = 44_100
PCM_FULL_SCALE = 32_767
NOISE_SEED = 20_240

Signal = npt.NDArray[np.float32]
Pcm = npt.NDArray[np.int16]


@dataclass(frozen=True)
class Envelope:
    """Attack, decay and release in seconds; sustain as a level from 0 to 1."""

    attack: float
    decay: float
    sustain: float
    release: float

    def render(self, held_seconds: float) -> Signal:
        """Return the gain curve of a note held for the given time.

        The curve starts and ends at zero, which is what prevents clicks. The
        release starts from whatever level the note had reached.
        """
        held = max(1, round(held_seconds * SAMPLE_RATE))
        release = max(1, round(self.release * SAMPLE_RATE))
        times = np.arange(held + release) / SAMPLE_RATE
        knots = [0.0, self.attack, self.attack + self.decay]
        curve = np.interp(times, knots, [0.0, 1.0, self.sustain])
        curve[held:] = curve[held - 1] * np.linspace(1.0, 0.0, release)
        return curve.astype(np.float32)


@dataclass(frozen=True)
class Instrument:
    """An additive-synthesis voice."""

    partials: tuple[float, ...]
    """Loudness of the 1st, 2nd, 3rd... harmonic."""
    envelope: Envelope
    detune_cents: float = 0.0
    """Spread of the chorus voices; zero means a single voice."""
    vibrato_cents: float = 0.0

    def render(self, midi_note: int, held_seconds: float) -> Signal:
        """Return one note, with a peak level of at most 1."""
        return _render_note(self, midi_note, held_seconds)


@lru_cache(maxsize=256)
def _render_note(instrument: Instrument, midi_note: int, held: float) -> Signal:
    """Synthesize a note; repeated notes of a song come from the cache."""
    gain = instrument.envelope.render(held)
    times = np.arange(len(gain)) / SAMPLE_RATE
    spread = instrument.detune_cents
    voices = (-spread, 0.0, spread) if spread else (0.0,)
    # Vibrato fades in, as a player would do on a longer note.
    depth = instrument.vibrato_cents / 1200 * np.log(2) * np.clip(times / 0.4, 0, 1)
    wobble = depth * np.sin(2 * np.pi * 5.2 * times) / SAMPLE_RATE
    warped = times + np.cumsum(wobble)
    wave = np.zeros_like(times)
    for cents in voices:
        frequency = midi_to_hz(midi_note + cents / 100)
        for harmonic, level in enumerate(instrument.partials, start=1):
            if frequency * harmonic < SAMPLE_RATE / 2:
                wave += level * np.sin(2 * np.pi * frequency * harmonic * warped)
    wave /= len(voices) * sum(instrument.partials)
    note = (wave * gain).astype(np.float32)
    note.setflags(write=False)
    return note


def midi_to_hz(note: float) -> float:
    """Return the equal-tempered frequency; note 69 is A4 = 440 Hz."""
    return float(440.0 * 2.0 ** ((note - 69) / 12))


def kick() -> Signal:
    """Return a soft bass drum: a sine falling quickly in pitch."""
    times = np.arange(round(0.22 * SAMPLE_RATE)) / SAMPLE_RATE
    frequency = 48 + 85 * np.exp(-times * 38)
    phase = 2 * np.pi * np.cumsum(frequency) / SAMPLE_RATE
    return _percussive(np.sin(phase), times, decay=16)


def snare() -> Signal:
    """Return a brushed snare: gentle noise over a short tone."""
    times = np.arange(round(0.16 * SAMPLE_RATE)) / SAMPLE_RATE
    body = 0.35 * np.sin(2 * np.pi * 185 * times)
    return _percussive(0.65 * _bright_noise(len(times)) + body, times, decay=28)


def hat() -> Signal:
    """Return a tiny closed hi-hat."""
    times = np.arange(round(0.05 * SAMPLE_RATE)) / SAMPLE_RATE
    return _percussive(_bright_noise(len(times)), times, decay=90)


def _bright_noise(length: int) -> npt.NDArray[np.float64]:
    """Return reproducible noise without low rumble, with a peak of 1."""
    noise = np.random.default_rng(NOISE_SEED).uniform(-1, 1, length + 1)
    bright = np.diff(noise)
    return np.asarray(bright / np.max(np.abs(bright)))


def _percussive(
    wave: npt.NDArray[np.float64], times: npt.NDArray[np.float64], decay: float
) -> Signal:
    fade_in = np.clip(times / 0.002, 0, 1)
    fade_out = np.clip((times[-1] - times) / 0.01, 0, 1)
    shaped = wave * np.exp(-times * decay) * fade_in * fade_out
    return np.asarray(shaped, dtype=np.float32)


def add_wrapped(target: Signal, signal: Signal, start: int, gain: Signal) -> None:
    """Mix mono ``signal`` into stereo ``target``, wrapping at its end.

    ``gain`` holds the left and right level. Wrapping lets the tail of a note
    ring over the loop point, so a loop has no audible seam.
    """
    length = len(target)
    position = start % length
    done = 0
    while done < len(signal):
        count = min(length - position, len(signal) - done)
        chunk = signal[done : done + count, np.newaxis]
        target[position : position + count] += chunk * gain
        done += count
        position = 0


def pan_gain(level: float, pan: float) -> Signal:
    """Return equal-power left/right levels; pan runs from -1 to 1."""
    angle = (pan + 1) * np.pi / 4
    return np.array([np.cos(angle), np.sin(angle)], dtype=np.float32) * np.float32(level)


def normalize(signal: Signal, peak: float) -> Signal:
    """Scale a signal to an exact peak level; silence stays silent."""
    loudest = float(np.max(np.abs(signal)))
    return signal if loudest == 0 else signal * np.float32(peak / loudest)


def to_pcm(signal: Signal) -> Pcm:
    """Convert to contiguous 16-bit samples, the mixer's format."""
    limited = np.clip(signal, -1.0, 1.0)
    return np.ascontiguousarray(np.round(limited * PCM_FULL_SCALE).astype(np.int16))
