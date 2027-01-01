"""Tests for orchestrating translation, voicing, shortening, and word timing."""

from __future__ import annotations

import threading
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from engine.core.config import Settings
from engine.edit import localize
from engine.edit.localize import Job, complete
from engine.edit.plan import CaptionBlock, CaptionWord, Cut, EditPlan, Sentence, Translation


def _make_wav(path: Path, seconds: float, rate: int = 48000) -> Path:
    t = np.arange(int(rate * seconds)) / rate
    samples = (0.5 * np.sin(2 * np.pi * 440.0 * t) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(samples.tobytes())
    return path


def _make_plan(
    specs: list[tuple[float, float, str]],
    *,
    language: str = "pt-BR",
    captions: bool = True,
    audio: bool = True,
    engine: str = "",
    voice: str = "",
    title: str = "",
    sentences: list[Sentence] | None = None,
) -> EditPlan:
    blocks = [
        CaptionBlock(words=[CaptionWord(start, end, text)])
        for start, end, text in specs
    ]
    cuts = [Cut(0.0, specs[-1][1])] if specs else [Cut(0.0, 1.0)]
    tr = Translation(
        language=language,
        captions=captions,
        audio=audio,
        engine=engine,
        voice=voice,
        title=title,
        sentences=sentences or [],
    )
    return EditPlan(cuts=cuts, captions=blocks, translation=tr)


class FakeBackend:
    name = "fake-llm"

    def __init__(self, events: list[str] | None = None):
        self.events = events if events is not None else []
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def complete(self, prompt: str, task) -> str:
        return ""


class FakeSpeaker:
    def __init__(self, engine: str = "gemini", model: str = "fake-tts"):
        self.engine = engine
        self.model = model

    def speak(self, text: str, voice: str, language: str) -> bytes:
        raise AssertionError("voice_sentence should be stubbed in these tests")


def _patch_pipeline(
    monkeypatch,
    events: list[str],
    *,
    durations: dict[str, float] | None = None,
    translate_fn=None,
    shorten_fn=None,
    post_fn=None,
    voice_fn=None,
    time_words_fn=None,
    default_voice_value: str = "Charon",
    backend_factory=None,
    speaker_factory=None,
):
    durations = durations or {}

    def _make_backend(settings):
        events.append("make_backend")
        return backend_factory(settings) if backend_factory else FakeBackend(events)

    def _make_speaker(settings, engine=""):
        events.append(f"make_speaker:{engine or settings.tts_backend}")
        return speaker_factory(settings, engine) if speaker_factory else FakeSpeaker(engine=engine or settings.tts_backend)

    def _default_voice(settings, language, engine=""):
        events.append(f"default_voice:{engine or settings.tts_backend}")
        return default_voice_value

    def _translate_lines(backend, lines, language, log=print):
        events.append(f"translate:{len(lines)}")
        if translate_fn is not None:
            return translate_fn(backend, lines, language)
        return [f"PT:{line.source}" for line in lines]

    def _shorten_lines(backend, lines, language, log=print):
        events.append(f"shorten:{len(lines)}")
        if shorten_fn is not None:
            return shorten_fn(backend, lines, language)
        return [f"SH:{line.current}" for line in lines]

    def _translate_post(backend, title, description, hashtags, language, log=print):
        events.append(f"post:{title}")
        if post_fn is not None:
            return post_fn(backend, title, description, hashtags, language)
        return f"PT {title}", f"PT {description}", ["#pt"]

    def _voice_sentence(s, voice, speaker, language, folder):
        events.append(f"voice:{s.text}")
        if voice_fn is not None:
            voice_fn(s, voice, speaker, language, folder)
            return
        name = f"{abs(hash((s.text, voice, speaker.engine, language))) % 10**12:012d}.wav"
        dur = durations.get(s.text, 1.0)
        _make_wav(folder / name, max(0.05, dur))
        s.audio = name
        s.duration = dur
        s.words = []

    def _time_words(sentences, language, folder, settings):
        events.append(f"time_words:{len(sentences)}")
        if time_words_fn is not None:
            time_words_fn(sentences, language, folder, settings)
            return
        for s in sentences:
            s.words = [CaptionWord(0.0, max(0.01, s.duration), s.text)]

    monkeypatch.setattr(localize, "make_backend", _make_backend)
    monkeypatch.setattr(localize, "make_speaker", _make_speaker)
    monkeypatch.setattr(localize, "default_voice", _default_voice)
    monkeypatch.setattr(localize, "translate_lines", _translate_lines)
    monkeypatch.setattr(localize, "shorten_lines", _shorten_lines)
    monkeypatch.setattr(localize, "translate_post", _translate_post)
    monkeypatch.setattr(localize, "voice_sentence", _voice_sentence)
    monkeypatch.setattr(localize, "time_words", _time_words)


def _settings(**overrides) -> Settings:
    defaults = dict(backend="gemini", tts_backend="gemini", gemini_tts_voice="Charon")
    defaults.update(overrides)
    return Settings(**defaults)


def test_order_translate_voice_shorten_revoice_and_resumable(monkeypatch, tmp_path):
    events: list[str] = []
    # First clip has one sentence that is initially too long (5.0s for a 2.0s slot).
    # After shortening it fits (1.8s).
    durations = {
        "PT:Hello one.": 5.0,
        "PT:Hello two.": 1.0,
        "PT:World one.": 1.0,
        "SH:PT:Hello one.": 1.8,
    }
    _patch_pipeline(monkeypatch, events, durations=durations)

    job1 = Job(plan=_make_plan([(0.0, 2.0, "Hello one."), (3.0, 5.0, "Hello two.")]), title="First")
    job2 = Job(plan=_make_plan([(0.0, 2.0, "World one.")]), title="Second")
    saved: list[str] = []

    complete(
        [job1, job2],
        _settings(),
        tmp_path,
        spoken="en",
        save=lambda j: saved.append(j.title),
    )

    assert events == [
        "make_backend",
        "translate:2",
        "post:First",
        "translate:1",
        "post:Second",
        "default_voice:gemini",
        "make_speaker:gemini",
        "voice:PT:Hello one.",
        "voice:PT:Hello two.",
        "default_voice:gemini",
        "voice:PT:World one.",
        "shorten:1",
        "voice:SH:PT:Hello one.",
        "time_words:2",
        "time_words:1",
    ]
    assert job1.error == ""
    assert job2.error == ""
    s0 = job1.plan.translation.sentences[0]
    assert s0.text == "SH:PT:Hello one."
    assert s0.translated_from == "Hello one."
    assert s0.shortened == 1
    assert s0.audio != ""
    assert s0.words != []
    assert job1.plan.translation.title == "PT First"
    assert job2.plan.translation.title == "PT Second"
    assert saved.count("First") >= 3
    assert saved.count("Second") >= 2

    # Second run does nothing at all.
    events.clear()
    complete([job1, job2], _settings(), tmp_path, spoken="en")
    assert events == []

    # Changing one sentence's text and clearing its audio triggers only one voice + time_words.
    s1 = job1.plan.translation.sentences[1]
    s1.text = "Manual edit"
    s1.edited = True
    s1.audio = ""
    s1.duration = 0.0
    s1.words = []
    events.clear()
    complete([job1, job2], _settings(), tmp_path, spoken="en")
    assert events == [
        "make_speaker:gemini",
        "voice:Manual edit",
        "time_words:1",
    ]


def test_shortened_twice_max_and_blank_shorten_counts(monkeypatch, tmp_path):
    events: list[str] = []
    durations = {
        "PT:Long": 6.0,
        "SH1:PT:Long": 5.0,
        "SH2:SH1:PT:Long": 4.0,
    }

    def shorten_fn(backend, lines, language):
        if lines[0].current == "PT:Long":
            return ["SH1:PT:Long"]
        return ["SH2:SH1:PT:Long"]

    _patch_pipeline(monkeypatch, events, durations=durations, shorten_fn=shorten_fn)

    job = Job(plan=_make_plan([(0.0, 2.0, "Long")]))
    complete([job], _settings(), tmp_path, spoken="en")

    s = job.plan.translation.sentences[0]
    assert s.shortened == 2
    assert s.text == "SH2:SH1:PT:Long"
    assert s.translated_from == "Long"
    assert events.count("shorten:1") == 2

    # Blank shortening still counts as an attempt and keeps previous audio.
    events.clear()
    job2 = Job(plan=_make_plan([(0.0, 2.0, "Stubborn")]))
    _patch_pipeline(
        monkeypatch,
        events,
        durations={"PT:Stubborn": 6.0},
        shorten_fn=lambda b, lines, lang: ["" for _ in lines],
    )
    complete([job2], _settings(), tmp_path, spoken="en")
    s2 = job2.plan.translation.sentences[0]
    assert s2.shortened == 2
    assert s2.text == "PT:Stubborn"
    assert s2.audio != ""
    assert events.count("voice:PT:Stubborn") == 1


def test_edited_sentence_rules(monkeypatch, tmp_path):
    events: list[str] = []
    _patch_pipeline(monkeypatch, events, durations={"My custom line": 10.0, "PT:Now pending.": 1.0})

    plan = _make_plan(
        [(0.0, 2.0, "Updated source."), (3.0, 5.0, "Now pending.")],
        sentences=[
            Sentence(
                id="s0",
                start=0.0,
                end=2.0,
                source="Old source.",
                text="My custom line",
                translated_from="Old source.",
                edited=True,
                shortened=0,
            ),
            Sentence(
                id="s3000",
                start=3.0,
                end=5.0,
                source="Now pending.",
                text="   ",
                translated_from="Now pending.",
                edited=True,
            ),
        ],
    )
    job = Job(plan=plan)
    complete([job], _settings(), tmp_path, spoken="en")

    s0, s1 = job.plan.translation.sentences
    # Outdated edited sentence is never retranslated or shortened, but it IS voiced.
    assert s0.text == "My custom line"
    assert s0.edited is True
    assert s0.shortened == 0
    assert s0.audio != ""
    # Blank edited sentence reverts to normal pending and gets translated.
    assert s1.text == "PT:Now pending."
    assert s1.edited is False
    assert s1.translated_from == "Now pending."
    assert "shorten:1" not in events


def test_speaker_failure_saves_progress_and_resumes(monkeypatch, tmp_path):
    events: list[str] = []
    calls = {"n": 0}

    def voice_fn(s, voice, speaker, language, folder):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("TTS boom")
        name = f"a{calls['n']}.wav"
        _make_wav(folder / name, 1.0)
        s.audio = name
        s.duration = 1.0
        s.words = []

    _patch_pipeline(monkeypatch, events, voice_fn=voice_fn)

    job = Job(plan=_make_plan([(0.0, 2.0, "One."), (3.0, 5.0, "Two."), (6.0, 8.0, "Three.")]))
    saved_snapshots: list[list[bool]] = []
    with pytest.raises(RuntimeError, match="TTS boom"):
        complete(
            [job],
            _settings(),
            tmp_path,
            spoken="en",
            save=lambda j: saved_snapshots.append([bool(s.audio) for s in j.plan.translation.sentences]),
        )

    assert [bool(s.audio) for s in job.plan.translation.sentences] == [True, True, False]
    assert [True, True, False] in saved_snapshots
    assert job.plan.translation.engine == "gemini"
    assert job.plan.translation.voice == "Charon"

    # Resume: only sentence 3 is voiced, no translation calls.
    events.clear()
    calls["n"] = 0
    _patch_pipeline(monkeypatch, events)
    complete([job], _settings(), tmp_path, spoken="en")
    assert events == ["make_speaker:gemini", "voice:PT:Three.", "time_words:3"]


def test_audio_false_and_stored_engine_voice(monkeypatch, tmp_path):
    events: list[str] = []
    _patch_pipeline(monkeypatch, events)

    job = Job(plan=_make_plan([(0.0, 2.0, "Hello")], audio=False))
    complete([job], _settings(tts_backend="server"), tmp_path, spoken="en")
    assert events == ["make_backend", "translate:1"]
    assert job.plan.translation.engine == ""
    assert job.plan.translation.voice == ""

    # Stored engine/voice do not follow later changes in settings.
    events.clear()
    job2 = Job(plan=_make_plan([(0.0, 2.0, "Hello")], engine="server", voice="SavedVoice"))
    _patch_pipeline(monkeypatch, events, default_voice_value="OtherVoice")
    complete([job2], _settings(tts_backend="gemini", gemini_tts_voice="Charon"), tmp_path, spoken="en")
    assert "make_speaker:server" in events
    assert "default_voice:gemini" not in events
    assert job2.plan.translation.engine == "server"
    assert job2.plan.translation.voice == "SavedVoice"


def test_overflow_sets_error_only_on_that_job(monkeypatch, tmp_path):
    events: list[str] = []
    _patch_pipeline(
        monkeypatch,
        events,
        durations={"PT:TooLong": 10.0, "PT:Fits": 1.0},
        shorten_fn=lambda b, lines, lang: ["" for _ in lines],
    )
    bad = Job(plan=_make_plan([(0.0, 2.0, "TooLong")]))
    good = Job(plan=_make_plan([(0.0, 2.0, "Fits")]))
    complete([bad, good], _settings(), tmp_path, spoken="en")
    assert "não cabe" in bad.error
    assert good.error == ""


def test_no_ai_raises_only_when_text_missing_and_skips_shortening(monkeypatch, tmp_path):
    events: list[str] = []
    _patch_pipeline(monkeypatch, events, durations={"Already translated": 5.0})

    job = Job(plan=_make_plan([(0.0, 2.0, "Hello")]))
    with pytest.raises(
        RuntimeError,
        match="Traduzir precisa de uma IA. Escolha uma IA local ou externa em Configurações.",
    ):
        complete([job], _settings(backend="none"), tmp_path, spoken="en")
    assert events == []

    # When text already exists, backend="none" succeeds and skips shortening.
    plan = _make_plan(
        [(0.0, 2.0, "Hello")],
        sentences=[
            Sentence(
                id="s0",
                start=0.0,
                end=2.0,
                source="Hello",
                text="Already translated",
                translated_from="Hello",
            )
        ],
    )
    job_ready = Job(plan=plan)
    complete([job_ready], _settings(backend="none"), tmp_path, spoken="en")
    assert "make_backend" not in events
    assert "shorten:1" not in events
    assert job_ready.plan.translation.sentences[0].audio != ""


@pytest.mark.parametrize(
    ("spoken", "target", "expected_name"),
    [
        ("pt", "pt-BR", "português"),
        ("en-US", "en", "inglês"),
        ("es", "es", "espanhol"),
    ],
)
def test_forced_language_is_explained(monkeypatch, tmp_path, spoken, target, expected_name):
    events: list[str] = []
    _patch_pipeline(monkeypatch, events)
    job = Job(plan=_make_plan([(0.0, 2.0, "Hello")], language=target))
    msg = (
        f"A transcrição está marcada como {expected_name}, o mesmo idioma da tradução. "
        "Se o vídeo está em outro idioma, escolha-o em Origem e analise de novo."
    )
    with pytest.raises(RuntimeError, match=msg):
        complete([job], _settings(), tmp_path, spoken=spoken)
    assert events == []


def test_forced_language_ignored_when_unknown_or_already_translated(monkeypatch, tmp_path):
    events: list[str] = []
    _patch_pipeline(monkeypatch, events)
    for spoken in ("", None):
        job = Job(plan=_make_plan([(0.0, 2.0, "Hello")], language="pt-BR"))
        complete([job], _settings(), tmp_path, spoken=spoken)
    # Already translated text does not trigger the same-language error.
    events.clear()
    plan = _make_plan(
        [(0.0, 2.0, "Hello")],
        language="pt-BR",
        sentences=[
            Sentence(
                id="s0",
                start=0.0,
                end=2.0,
                source="Hello",
                text="Olá",
                translated_from="Hello",
            )
        ],
    )
    complete([Job(plan=plan)], _settings(), tmp_path, spoken="pt")
    assert "make_backend" not in events


def test_cancel_stops_before_next_call_and_maps_closed_ai_error(monkeypatch, tmp_path):
    events: list[str] = []
    cancel = threading.Event()
    cancel.set()
    _patch_pipeline(monkeypatch, events)
    job = Job(plan=_make_plan([(0.0, 2.0, "One"), (2.0, 4.0, "Two")]))
    with pytest.raises(RuntimeError, match="Operação cancelada pelo usuário."):
        complete([job], _settings(), tmp_path, spoken="en", cancel_event=cancel)
    assert events == []

    # Simulate the watcher closing the backend mid-request.
    cancel2 = threading.Event()

    def failing_translate(backend, lines, language):
        cancel2.set()
        raise ConnectionError("socket closed")

    _patch_pipeline(monkeypatch, events, translate_fn=failing_translate)
    job2 = Job(plan=_make_plan([(0.0, 2.0, "One")]))
    with pytest.raises(RuntimeError, match="Operação cancelada pelo usuário."):
        complete([job2], _settings(), tmp_path, spoken="en", cancel_event=cancel2)


def test_missing_audio_file_revoices_and_inactive_skipped(monkeypatch, tmp_path):
    events: list[str] = []
    _patch_pipeline(monkeypatch, events)
    plan = _make_plan(
        [(0.0, 2.0, "Hello")],
        engine="gemini",
        voice="Charon",
        sentences=[
            Sentence(
                id="s0",
                start=0.0,
                end=2.0,
                source="Hello",
                text="Olá",
                translated_from="Hello",
                audio="missing.wav",
                duration=1.0,
            )
        ],
    )
    inactive = Job(plan=_make_plan([(0.0, 2.0, "Skip")], captions=False, audio=False))
    complete([inactive, Job(plan=plan)], _settings(), tmp_path, spoken="en")
    assert events == ["make_speaker:gemini", "voice:Olá", "time_words:1"]
    assert inactive.plan.translation.sentences == []


def test_shorten_batches_at_most_20_per_language(monkeypatch, tmp_path):
    events: list[str] = []
    specs = [(i * 3.0, i * 3.0 + 2.0, f"S{i}.") for i in range(25)]
    durations = {f"PT:S{i}.": 5.0 for i in range(25)}
    _patch_pipeline(
        monkeypatch,
        events,
        durations=durations,
        shorten_fn=lambda b, lines, lang: ["" for _ in lines],
    )
    job = Job(plan=_make_plan(specs))
    complete([job], _settings(), tmp_path, spoken="en")
    shorten_sizes = [int(e.split(":")[1]) for e in events if e.startswith("shorten:")]
    assert shorten_sizes == [20, 5, 20, 5]


def test_progress_never_goes_backwards(monkeypatch, tmp_path):
    events: list[str] = []
    _patch_pipeline(monkeypatch, events, durations={"PT:A": 5.0, "SH:PT:A": 1.0})
    recorded: list[tuple[float, str]] = []
    job = Job(plan=_make_plan([(0.0, 2.0, "A"), (2.0, 4.0, "B")]))
    complete(
        [job],
        _settings(),
        tmp_path,
        spoken="en",
        progress=lambda pct, detail: recorded.append((pct, detail)),
    )
    assert recorded
    pcts = [p for p, _ in recorded]
    assert pcts == sorted(pcts)
    assert any("Dublando frase" in d for _, d in recorded)
    assert pcts[-1] == 100.0


@pytest.mark.parametrize("backend,spoken", [("none", "en"), ("gemini", "pt")])
def test_missing_post_text_never_blocks_a_translated_clip(monkeypatch, tmp_path, backend, spoken):
    events: list[str] = []
    _patch_pipeline(monkeypatch, events)
    plan = _make_plan([(0.0, 2.0, "One.")], audio=False)
    complete([Job(plan=plan)], _settings(), tmp_path, spoken="en")
    events.clear()

    job = Job(plan=plan, title="Title")
    complete([job], _settings(backend=backend), tmp_path, spoken=spoken)
    assert job.error == ""
    assert ("post:Title" in events) == (backend != "none")


def test_cancel_does_not_wait_for_a_slow_voice(monkeypatch, tmp_path):
    cancel = threading.Event()
    release = threading.Event()

    def slow_voice(s, voice, speaker, language, folder):
        cancel.set()
        release.wait(10)

    _patch_pipeline(monkeypatch, [], voice_fn=slow_voice)
    job = Job(plan=_make_plan([(0.0, 2.0, "One.")]))
    started = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match="Operação cancelada pelo usuário."):
            complete([job], _settings(), tmp_path, spoken="en", cancel_event=cancel)
        assert time.monotonic() - started < 5
    finally:
        release.set()
