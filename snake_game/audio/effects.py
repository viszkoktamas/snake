"""Short synthesized sound effects."""

from __future__ import annotations

from enum import Enum, auto

import numpy as np

from snake_game.audio import synth
from snake_game.audio.synth import SAMPLE_RATE, Envelope, Instrument, Pcm


class Effect(Enum):
    """Every sound effect of the game."""

    EAT = auto()
    GAME_OVER = auto()
    CLICK = auto()
    NAVIGATE = auto()


_BELL = Instrument((1.0, 0.0, 0.25, 0.0, 0.08), Envelope(0.003, 0.12, 0.15, 0.08))
_SIGH = Instrument(
    (1.0, 0.4, 0.2), Envelope(0.015, 0.2, 0.6, 0.35), detune_cents=5, vibrato_cents=20
)
_TICK = Instrument((1.0, 0.2), Envelope(0.002, 0.03, 0.0, 0.01))

# Peak level and (start seconds, held seconds, MIDI note) per effect.
_SCORES: dict[Effect, tuple[float, Instrument, tuple[tuple[float, float, int], ...]]] = {
    Effect.EAT: (0.55, _BELL, ((0.0, 0.05, 76), (0.06, 0.09, 84))),
    Effect.GAME_OVER: (
        0.6,
        _SIGH,
        ((0.0, 0.16, 69), (0.18, 0.16, 64), (0.36, 0.16, 60), (0.54, 0.5, 57)),
    ),
    Effect.CLICK: (0.45, _TICK, ((0.0, 0.03, 72), (0.035, 0.04, 79))),
    Effect.NAVIGATE: (0.25, _TICK, ((0.0, 0.03, 81),)),
}


def build_effect(effect: Effect) -> Pcm:
    """Synthesize one effect as 16-bit stereo samples."""
    peak, instrument, notes = _SCORES[effect]
    sounds = [
        (round(start * SAMPLE_RATE), instrument.render(pitch, held))
        for start, held, pitch in notes
    ]
    length = max(start + len(sound) for start, sound in sounds)
    mix = np.zeros((length, 2), dtype=np.float32)
    centre = synth.pan_gain(1.0, 0.0)
    for start, sound in sounds:
        synth.add_wrapped(mix, sound, start, centre)
    return synth.to_pcm(synth.normalize(mix, peak))
