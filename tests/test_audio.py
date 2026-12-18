"""Music theory, synthesis and playback. No audio hardware is used."""

from __future__ import annotations

import random
import threading
from typing import Any

import numpy as np
import pygame
import pytest
from conftest import FakeBackend, InlineExecutor

from snake_game.audio import engine as engine_module
from snake_game.audio import music, synth
from snake_game.audio.effects import Effect, build_effect
from snake_game.audio.engine import AudioEngine, MixerBackend, open_backend
from snake_game.audio.music import BEATS_PER_BAR, PROGRESSION, SONG, SONG_BEATS, Part
from snake_game.audio.synth import SAMPLE_RATE, Envelope, Instrument

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
EVENTS = music.compose()


def bar_of(event: music.NoteEvent) -> int:
    return int(event.beat // BEATS_PER_BAR)


@pytest.fixture(scope="module")
def soundtrack() -> synth.Pcm:
    return music.build_music()


class TestComposition:
    def test_progression_and_chord_notes(self) -> None:
        assert [(chord.name, chord.notes) for chord in PROGRESSION] == [
            ("C", ("C", "E", "G")),
            ("G", ("G", "B", "D")),
            ("Am", ("A", "C", "E")),
            ("F", ("F", "A", "C")),
        ]

    def test_tempo_and_time_signature(self) -> None:
        assert music.TEMPO_BPM == 110
        assert BEATS_PER_BAR == 4
        assert len(SONG) * 4 * 4 == SONG_BEATS
        assert music.beats_to_samples(110) == 60 * SAMPLE_RATE

    @pytest.mark.parametrize("part", [Part.PAD, Part.ARPEGGIO, Part.BASS])
    def test_accompaniment_follows_the_chord_of_every_bar(self, part: Part) -> None:
        heard: dict[int, set[str]] = {}
        for event in EVENTS:
            if event.part is part:
                heard.setdefault(bar_of(event), set()).add(NOTE_NAMES[event.pitch % 12])
        assert sorted(heard) == list(range(SONG_BEATS // 4))
        for bar, names in heard.items():
            chord = set(PROGRESSION[bar % 4].notes)
            assert names <= chord
            if part is Part.PAD:
                assert names == chord

    def test_bass_starts_every_bar_with_the_root(self) -> None:
        for event in EVENTS:
            if event.part is Part.BASS and event.beat % 4 == 0:
                root = PROGRESSION[bar_of(event) % 4].notes[0]
                assert NOTE_NAMES[event.pitch % 12] == root

    def test_everything_stays_in_c_major(self) -> None:
        scale = set("CDEFGAB")
        pitched = [e for e in EVENTS if e.part not in music.DRUMS]
        assert {NOTE_NAMES[event.pitch % 12] for event in pitched} <= scale

    def test_drums_mark_the_four_beats(self) -> None:
        bar = [e for e in EVENTS if e.part in music.DRUMS and bar_of(e) == 4]
        beats = {
            part: [e.beat % 4 for e in bar if e.part is part]
            for part in (Part.KICK, Part.SNARE)
        }
        assert beats == {Part.KICK: [0, 2], Part.SNARE: [1, 3]}

    def test_arrangement_varies(self) -> None:
        assert len(set(SONG)) >= 5
        assert {event.part for event in EVENTS} == set(Part)


class TestSoundtrack:
    def test_format_and_duration(self, soundtrack: synth.Pcm) -> None:
        assert soundtrack.dtype == np.int16
        assert soundtrack.flags["C_CONTIGUOUS"]
        seconds = SONG_BEATS * 60 / 110
        assert soundtrack.shape == (round(seconds * SAMPLE_RATE), 2)

    def test_peak_leaves_headroom(self, soundtrack: synth.Pcm) -> None:
        peak = np.abs(soundtrack.astype(int)).max() / synth.PCM_FULL_SCALE
        assert peak == pytest.approx(music.MUSIC_PEAK, abs=0.001)

    def test_never_silent_and_never_jumps_in_level(self, soundtrack: synth.Pcm) -> None:
        bars = np.array_split(soundtrack / synth.PCM_FULL_SCALE, SONG_BEATS // 4)
        levels = np.array([np.sqrt(np.mean(bar**2)) for bar in bars])
        assert levels.min() > 0.03
        assert levels.max() / levels.min() < 3

    def test_loop_point_is_as_smooth_as_the_rest(self, soundtrack: synth.Pcm) -> None:
        steps = np.abs(np.diff(soundtrack.astype(int), axis=0))
        seam = np.abs(soundtrack[0].astype(int) - soundtrack[-1])
        assert seam.max() <= np.percentile(steps, 99)

    def test_generation_is_deterministic(self) -> None:
        events = [event for event in EVENTS if event.beat < 4]
        first, second = (music.render(events, 4) for _ in range(2))
        np.testing.assert_array_equal(first, second)

    def test_note_is_audible_at_its_pitch(self) -> None:
        loop = music.render([music.NoteEvent(Part.PAD, 0, 4, 69)], 8)
        spectrum = np.abs(np.fft.rfft(loop[:, 0]))
        loudest = np.argmax(spectrum) * SAMPLE_RATE / len(loop)
        assert loudest == pytest.approx(440, abs=4)


class TestSynthesis:
    def test_envelope_shape(self) -> None:
        curve = Envelope(0.01, 0.02, 0.5, 0.05).render(0.1)
        assert len(curve) == round(0.15 * SAMPLE_RATE)
        assert curve[0] == 0
        assert curve[-1] == 0
        assert curve.max() == pytest.approx(1, abs=0.01)
        assert curve[round(0.08 * SAMPLE_RATE)] == pytest.approx(0.5)
        assert np.abs(np.diff(curve)).max() < 0.01

    def test_release_during_the_attack_does_not_jump(self) -> None:
        curve = Envelope(0.1, 0.1, 0.5, 0.05).render(0.02)
        assert curve.max() == pytest.approx(0.2, abs=0.01)
        assert np.abs(np.diff(curve)).max() < 0.01

    def test_notes_are_cached_read_only_and_bounded(self) -> None:
        instrument = Instrument((1.0, 0.5), Envelope(0.01, 0.1, 0.5, 0.1), 5, 10)
        note = instrument.render(60, 0.2)
        assert instrument.render(60, 0.2) is note
        assert not note.flags.writeable
        assert np.abs(note).max() <= 1

    def test_partials_above_the_audible_limit_are_left_out(self) -> None:
        envelope = Envelope(0.01, 0.1, 0.5, 0.1)
        plain = Instrument((0.5,), envelope).render(127, 0.1)
        rich = Instrument((0.5, 0.5), envelope).render(127, 0.1)
        np.testing.assert_allclose(rich * 2, plain, atol=1e-6)

    @pytest.mark.parametrize("drum", [synth.kick, synth.snare, synth.hat])
    def test_drums_are_reproducible_and_fade_out(self, drum: Any) -> None:
        hit = drum()
        np.testing.assert_array_equal(hit, drum())
        assert 0.1 < np.abs(hit).max() <= 1
        assert hit[0] == 0
        assert hit[-1] == 0

    def test_mixing_wraps_around_the_end(self) -> None:
        target = np.zeros((4, 2), dtype=np.float32)
        signal = np.arange(1, 7, dtype=np.float32)
        synth.add_wrapped(target, signal, 3, np.array([1, 2], dtype=np.float32))
        np.testing.assert_array_equal(target[:, 0], [2 + 6, 3, 4, 1 + 5])
        np.testing.assert_array_equal(target[:, 1], 2 * target[:, 0])

    def test_pan_keeps_the_power_constant(self) -> None:
        for pan in (-1, -0.3, 0, 1):
            assert np.sum(synth.pan_gain(0.5, pan) ** 2) == pytest.approx(0.25)

    def test_normalize(self) -> None:
        signal = np.array([0.1, -4.0], dtype=np.float32)
        assert np.abs(synth.normalize(signal, 0.5)).max() == pytest.approx(0.5)
        silence = np.zeros(3, dtype=np.float32)
        np.testing.assert_array_equal(synth.normalize(silence, 0.5), silence)

    def test_pcm_conversion_limits_instead_of_overflowing(self) -> None:
        pcm = synth.to_pcm(np.array([-9.0, -1.0, 0.0, 1.0, 9.0], dtype=np.float32))
        assert pcm.tolist() == [-32767, -32767, 0, 32767, 32767]


class TestEffects:
    @pytest.mark.parametrize("effect", list(Effect))
    def test_effect_is_short_clean_stereo(self, effect: Effect) -> None:
        samples = build_effect(effect)
        assert samples.dtype == np.int16
        assert samples.shape[1] == 2
        assert 0.02 < len(samples) / SAMPLE_RATE < 1.6
        assert 0.2 < np.abs(samples.astype(int)).max() / 32767 < 0.7
        assert not samples[0].any()
        assert not samples[-1].any()

    def test_effects_differ(self) -> None:
        assert len({build_effect(effect).tobytes() for effect in Effect}) == 4


@pytest.mark.usefixtures("quick_music")
class TestAudioEngine:
    @pytest.fixture
    def backend(self) -> FakeBackend:
        return FakeBackend()

    @pytest.fixture
    def audio(self, backend: FakeBackend) -> AudioEngine:
        engine = AudioEngine(backend, 60, 70, InlineExecutor())
        engine.start()
        engine.update()
        return engine

    def test_start_loads_everything_once(
        self, audio: AudioEngine, backend: FakeBackend
    ) -> None:
        for _ in range(5):
            audio.update()
        assert len(backend.loaded) == len(Effect) + 1
        assert len(backend.music) == 1
        assert backend.music[0].volume == 0.6
        assert {sound.volume for sound in backend.loaded[:-1]} == {0.7}

    def test_volumes_are_independent_and_immediate(
        self, audio: AudioEngine, backend: FakeBackend
    ) -> None:
        (music_sound,), effects = backend.music, backend.loaded[:-1]
        audio.set_music_volume(0)
        assert music_sound.volume == 0
        assert {sound.volume for sound in effects} == {0.7}
        audio.set_effects_volume(0)
        audio.set_music_volume(100)
        assert music_sound.volume == 1
        assert {sound.volume for sound in effects} == {0}

    def test_volume_set_before_the_music_is_ready(self, backend: FakeBackend) -> None:
        audio = AudioEngine(backend, 60, 70, InlineExecutor())
        audio.start()
        audio.set_music_volume(25)
        audio.update()
        assert backend.music[0].volume == 0.25

    def test_each_effect_has_its_own_sound(
        self, audio: AudioEngine, backend: FakeBackend
    ) -> None:
        for effect in Effect:
            audio.play(effect)
        assert backend.effects == backend.loaded[:-1]

    def test_music_is_generated_off_the_main_thread(
        self, backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        release = threading.Event()
        threads = []

        def slow_music() -> synth.Pcm:
            threads.append(threading.current_thread())
            release.wait(10)
            return np.zeros((8, 2), dtype=np.int16)

        monkeypatch.setattr(engine_module, "build_music", slow_music)
        audio = AudioEngine(backend, 60, 70)
        audio.start()
        audio.update()
        assert backend.music == []
        pending = audio._pending
        assert pending is not None
        release.set()
        pending.result(timeout=10)
        audio.update()
        assert len(backend.music) == 1
        assert threads[0] is not threading.main_thread()
        audio.shutdown()

    def test_failed_generation_leaves_effects_working(
        self,
        backend: FakeBackend,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        def fail() -> None:
            raise MemoryError

        monkeypatch.setattr(engine_module, "build_music", fail)
        audio = AudioEngine(backend, 60, 70, InlineExecutor())
        audio.start()
        audio.update()
        audio.play(Effect.EAT)
        assert backend.music == []
        assert len(backend.effects) == 1
        assert "Music generation failed" in caplog.text

    def test_without_a_device_everything_is_a_no_op(self) -> None:
        executor = InlineExecutor()
        audio = AudioEngine(None, 60, 70, executor)
        audio.start()
        audio.update()
        audio.play(Effect.CLICK)
        audio.set_music_volume(10)
        audio.set_effects_volume(10)
        audio.shutdown()
        assert executor.closed

    def test_shutdown_releases_once(self, audio: AudioEngine, backend: FakeBackend) -> None:
        audio.shutdown()
        audio.shutdown()
        audio.play(Effect.CLICK)
        assert backend.closed == 1
        assert backend.effects == []


class TestMixerBackend:
    def test_plays_through_pygame_with_the_dummy_driver(self) -> None:
        backend = open_backend()
        assert isinstance(backend, MixerBackend)
        assert pygame.mixer.get_init() == (SAMPLE_RATE, -16, 2)
        samples = np.zeros((SAMPLE_RATE, 2), dtype=np.int16)
        samples[:] = random.Random(1).randrange(100)
        tune, blip = backend.load(samples), backend.load(samples)
        assert tune.get_length() == pytest.approx(1.0)
        backend.play_music(tune)
        backend.play_effect(blip)
        assert pygame.mixer.Channel(0).get_sound() is tune
        assert blip.get_num_channels() == 1
        # One percent must still be audible rather than rounded down to zero.
        tune.set_volume(0.01)
        assert tune.get_volume() > 0
        backend.close()
        assert pygame.mixer.get_init() is None

    def test_missing_device_is_not_fatal(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        def fail(*args: object, **kwargs: object) -> None:
            raise pygame.error("no audio device")

        monkeypatch.setattr(pygame.mixer, "init", fail)
        assert open_backend() is None
        assert "no audio device" in caplog.text
