"""Audio playback with independent music and effects channels."""

from __future__ import annotations

import logging
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from typing import Protocol

import pygame

from snake_game.audio.effects import Effect, build_effect
from snake_game.audio.music import build_music
from snake_game.audio.synth import SAMPLE_RATE, Pcm

logger = logging.getLogger(__name__)

MUSIC_FADE_IN_MS = 1500
MIXER_BUFFER = 512
STEREO_CHANNELS = 2


class Sound(Protocol):
    """The part of ``pygame.mixer.Sound`` that the engine relies on."""

    def set_volume(self, value: float, /) -> None:
        """Set the volume from 0 (silent) to 1 (maximum)."""


class AudioBackend(Protocol):
    """Playback device; replaced by a fake in tests."""

    def load(self, samples: Pcm) -> Sound:
        """Copy samples into a playable sound."""

    def play_effect(self, sound: Sound) -> None:
        """Play once on any free channel."""

    def play_music(self, sound: Sound) -> None:
        """Loop without gaps on the channel reserved for music."""

    def close(self) -> None:
        """Stop everything and release the device."""


class MixerBackend:
    """Plays through ``pygame.mixer``."""

    def __init__(self) -> None:
        # allowedchanges=0 makes SDL convert to the device's own format, so
        # the generated samples can be used as they are.
        pygame.mixer.init(SAMPLE_RATE, -16, STEREO_CHANNELS, MIXER_BUFFER, allowedchanges=0)
        pygame.mixer.set_reserved(1)

    def load(self, samples: Pcm) -> pygame.mixer.Sound:
        """Copy samples into a Pygame sound."""
        return pygame.mixer.Sound(buffer=samples.tobytes())

    def play_effect(self, sound: Sound) -> None:
        """Play on a free channel; dropped when all channels are busy."""
        assert isinstance(sound, pygame.mixer.Sound)
        sound.play()

    def play_music(self, sound: Sound) -> None:
        """Loop on the reserved channel with a gentle start."""
        assert isinstance(sound, pygame.mixer.Sound)
        pygame.mixer.Channel(0).play(sound, loops=-1, fade_ms=MUSIC_FADE_IN_MS)

    def close(self) -> None:
        """Stop all channels and close the mixer."""
        pygame.mixer.stop()
        pygame.mixer.quit()


def open_backend() -> AudioBackend | None:
    """Open the audio device, or return None when the system has none."""
    try:
        return MixerBackend()
    except pygame.error as error:
        logger.warning("Audio is unavailable, continuing silently: %s", error)
        return None


class AudioEngine:
    """Music and effects with separate volumes; silent without a backend."""

    def __init__(
        self,
        backend: AudioBackend | None,
        music_percent: int,
        effects_percent: int,
        executor: Executor | None = None,
    ) -> None:
        self._backend = backend
        self._music_percent = music_percent
        self._effects_percent = effects_percent
        self._executor = executor or ThreadPoolExecutor(1, thread_name_prefix="synth")
        self._pending: Future[Pcm] | None = None
        self._music: Sound | None = None
        self._effects: dict[Effect, Sound] = {}

    def start(self) -> None:
        """Prepare the effects and begin composing music in the background."""
        if self._backend is None:
            return
        for effect in Effect:
            self._effects[effect] = self._backend.load(build_effect(effect))
        self.set_effects_volume(self._effects_percent)
        self._pending = self._executor.submit(build_music)

    def update(self) -> None:
        """Start the music as soon as it has been generated."""
        if self._backend is None or self._pending is None or not self._pending.done():
            return
        finished, self._pending = self._pending, None
        error = finished.exception()
        if error is not None:
            logger.error("Music generation failed", exc_info=error)
            return
        self._music = self._backend.load(finished.result())
        self.set_music_volume(self._music_percent)
        self._backend.play_music(self._music)

    def set_music_volume(self, percent: int) -> None:
        """Change only the music volume, immediately."""
        self._music_percent = percent
        if self._music is not None:
            self._music.set_volume(percent / 100)

    def set_effects_volume(self, percent: int) -> None:
        """Change only the effects volume, immediately."""
        self._effects_percent = percent
        for sound in self._effects.values():
            sound.set_volume(percent / 100)

    def play(self, effect: Effect) -> None:
        """Play a sound effect."""
        if self._backend is not None and self._effects:
            self._backend.play_effect(self._effects[effect])

    def shutdown(self) -> None:
        """Stop playback and release the device; safe to call twice."""
        self._executor.shutdown(wait=False, cancel_futures=True)
        self._pending = None
        self._music = None
        self._effects.clear()
        if self._backend is not None:
            self._backend.close()
            self._backend = None
