"""Tests for dub audio files, word alignment and the mixed dub track."""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from engine.core.config import Settings
from engine.edit.plan import CaptionWord, Cut, EditPlan, Sentence, TimeMap, Translation
from engine.media import dub


def _wav_bytes(parts: list[tuple[float, float]], rate: int = 24000, freq: float = 440.0) -> bytes:
    """Build PCM16 mono WAV bytes from ``(seconds, amplitude)`` tone segments."""
    import io

    chunks = []
    for seconds, amp in parts:
        t = np.arange(int(rate * seconds)) / rate
        chunks.append(amp * np.sin(2 * np.pi * freq * t))
    sound = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float64)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes((sound * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def _write_wav(path: Path, parts: list[tuple[float, float]], rate: int = 48000, freq: float = 440.0) -> Path:
    path.write_bytes(_wav_bytes(parts, rate=rate, freq=freq))
    return path


def _wav_info(path: Path) -> tuple[int, int, int, float]:
    with wave.open(str(path), "rb") as f:
        return f.getframerate(), f.getnchannels(), f.getsampwidth(), f.getnframes() / f.getframerate()


def _rms_between(path: Path, t0: float, t1: float) -> float:
    with wave.open(str(path), "rb") as f:
        rate = f.getframerate()
        raw = f.readframes(f.getnframes())
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    a, b = max(0, int(t0 * rate)), min(len(samples), int(t1 * rate))
    if b <= a:
        return 0.0
    return float(np.sqrt(np.mean(samples[a:b] ** 2)))


@dataclass
class FakeSpeaker:
    data: bytes
    engine: str = "fake"
    model: str = "v1"
    calls: int = 0

    def speak(self, text: str, voice: str, language: str) -> bytes:
        self.calls += 1
        return self.data


def _plan_with_sentences(
    cuts: list[Cut],
    sentences: list[Sentence],
    *,
    audio: bool = True,
) -> EditPlan:
    words = [CaptionWord(s.start, s.end, s.source) for s in sentences]
    from engine.edit.plan import CaptionBlock

    return EditPlan(
        cuts=cuts,
        captions=[CaptionBlock(words=[w]) for w in words],
        translation=Translation(language="pt-BR", captions=True, audio=audio, sentences=sentences),
    )


def test_audio_name_hashes_all_inputs():
    sp = FakeSpeaker(b"")
    base = dub.audio_name("Olá", "Aoede", sp, "pt-BR")
    assert len(base) == 20 and base.endswith(".wav")
    int(base[:-4], 16)
    assert dub.audio_name("Olá", "Aoede", sp, "pt-BR") == base
    assert dub.audio_name("Oi", "Aoede", sp, "pt-BR") != base
    assert dub.audio_name("Olá", "Puck", sp, "pt-BR") != base
    assert dub.audio_name("Olá", "Aoede", sp, "es") != base
    assert dub.audio_name("Olá", "Aoede", FakeSpeaker(b"", engine="other"), "pt-BR") != base
    assert dub.audio_name("Olá", "Aoede", FakeSpeaker(b"", model="v2"), "pt-BR") != base


def test_voice_sentence_converts_trims_and_caches(tmp_path):
    raw = _wav_bytes([(0.5, 0.0), (1.0, 0.5), (0.5, 0.0)], rate=24000)
    speaker = FakeSpeaker(raw)
    s = Sentence(
        id="s1",
        start=0.0,
        end=2.0,
        source="Hello.",
        text="Olá.",
        words=[CaptionWord(0.0, 0.5, "antiga")],
    )

    dub.voice_sentence(s, "Aoede", speaker, "pt-BR", tmp_path)

    assert speaker.calls == 1
    assert s.audio == dub.audio_name("Olá.", "Aoede", speaker, "pt-BR")
    assert s.words == []
    out = tmp_path / s.audio
    assert out.is_file()
    rate, channels, width, dur = _wav_info(out)
    assert (rate, channels, width) == (48000, 1, 2)
    assert s.duration == pytest.approx(1.1, abs=0.05)
    assert dur == pytest.approx(s.duration, abs=0.01)

    # Second call reuses the file without calling speak() again.
    s.words = [CaptionWord(0.0, 0.4, "stale")]
    s.duration = 0.0
    dub.voice_sentence(s, "Aoede", speaker, "pt-BR", tmp_path)
    assert speaker.calls == 1
    assert s.duration == pytest.approx(dur, abs=0.01)
    assert s.words == []


def test_voice_sentence_preserves_internal_pause(tmp_path):
    raw = _wav_bytes([(0.4, 0.0), (0.5, 0.5), (0.6, 0.0), (0.5, 0.5), (0.4, 0.0)], rate=24000)
    speaker = FakeSpeaker(raw)
    s = Sentence(id="s1", start=0.0, end=2.0, source="A B", text="A B")

    dub.voice_sentence(s, "Aoede", speaker, "pt-BR", tmp_path)

    # Total inner content is 0.5 + 0.6 + 0.5 = 1.6 s (+ ~0.05 s margin on each side).
    assert s.duration == pytest.approx(1.6, abs=0.15)


@pytest.mark.parametrize(
    "payload",
    [
        b"not an audio file at all",
        b"",
        _wav_bytes([(1.0, 0.0)], rate=24000),
    ],
)
def test_voice_sentence_rejects_bad_or_silent_audio(tmp_path, payload):
    speaker = FakeSpeaker(payload)
    s = Sentence(id="s1", start=0.0, end=1.0, source="Hi", text="Oi")

    with pytest.raises(RuntimeError):
        dub.voice_sentence(s, "Aoede", speaker, "pt-BR", tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_time_words_aligns_matching_sentences(tmp_path, monkeypatch):
    _write_wav(tmp_path / "a.wav", [(1.0, 0.5)])
    _write_wav(tmp_path / "b.wav", [(1.2, 0.5)])
    s1 = Sentence(id="s1", start=0.0, end=1.0, source="one", text="Deus é bom", audio="a.wav", duration=1.0)
    s2 = Sentence(id="s2", start=2.0, end=3.2, source="two", text="Ele vive hoje", audio="b.wav", duration=1.2)
    s_no_audio = Sentence(id="s3", start=4.0, end=5.0, source="three", text="Sem áudio")

    seen: dict = {}

    def fake_transcribe(path, source_id, settings, log=print, **_kwargs):
        seen["duration"] = _wav_info(path)[3]
        seen["use_cache"] = settings.use_cache
        seen["language"] = settings.language
        log("should be silent")
        # s1 occupies [0.0, 1.0]; gap is [1.0, 1.5]; s2 occupies [1.5, 2.7]
        return {
            "text": "Deus é bom Ele vive hoje",
            "language": "pt",
            "segments": [
                {
                    "start": 0.05,
                    "end": 0.95,
                    "text": "Deus é bom",
                    "words": [
                        {"word": "Deus", "start": 0.05, "end": 0.35},
                        {"word": "é", "start": 0.35, "end": 0.50},
                        {"word": "bom", "start": 0.50, "end": 0.95},
                    ],
                },
                {
                    "start": 1.60,
                    "end": 2.60,
                    "text": "Ele vive hoje",
                    "words": [
                        {"word": "Ele", "start": 1.60, "end": 1.90},
                        {"word": "vive", "start": 1.90, "end": 2.25},
                        {"word": "hoje", "start": 2.25, "end": 2.60},
                    ],
                },
            ],
        }

    monkeypatch.setattr(dub, "transcribe", fake_transcribe)
    settings = Settings(use_cache=True, language="en")

    dub.time_words([s1, s_no_audio, s2], "pt-BR", tmp_path, settings)

    assert seen["duration"] == pytest.approx(2.7, abs=0.01)
    assert seen["use_cache"] is False
    assert seen["language"] == "pt"
    assert [(w.text, round(w.t0, 2), round(w.t1, 2)) for w in s1.words] == [
        ("Deus", 0.05, 0.35),
        ("é", 0.35, 0.5),
        ("bom", 0.5, 0.95),
    ]
    assert [(w.text, round(w.t0, 2), round(w.t1, 2)) for w in s2.words] == [
        ("Ele", 0.1, 0.4),
        ("vive", 0.4, 0.75),
        ("hoje", 0.75, 1.1),
    ]
    assert s_no_audio.words == []


def test_time_words_falls_back_on_unrelated_words_or_error(tmp_path, monkeypatch):
    _write_wav(tmp_path / "a.wav", [(1.0, 0.5)])
    s = Sentence(id="s1", start=0.0, end=1.0, source="one", text="Deus é bom", audio="a.wav", duration=1.0)

    def unrelated(*_args, **_kwargs):
        return {
            "text": "banana abacaxi manga",
            "language": "pt",
            "segments": [
                {
                    "start": 0.0,
                    "end": 1.0,
                    "text": "banana abacaxi manga",
                    "words": [
                        {"word": "banana", "start": 0.0, "end": 0.2},
                        {"word": "abacaxi", "start": 0.2, "end": 0.9},
                        {"word": "manga", "start": 0.9, "end": 1.0},
                    ],
                }
            ],
        }

    monkeypatch.setattr(dub, "transcribe", unrelated)
    dub.time_words([s], "pt-BR", tmp_path, Settings())
    assert [w.text for w in s.words] == ["Deus", "é", "bom"]
    assert s.words[0].t0 == pytest.approx(0.0, abs=0.01)
    assert s.words[-1].t1 == pytest.approx(1.0, abs=0.01)
    # Spread proportionally, not using the skewed recognized times.
    assert s.words[1].t1 == pytest.approx((5 + 2) / (5 + 2 + 4), abs=0.02)

    def boom(*_args, **_kwargs):
        raise RuntimeError("sem fala")

    s.words = []
    monkeypatch.setattr(dub, "transcribe", boom)
    dub.time_words([s], "pt-BR", tmp_path, Settings())
    assert [w.text for w in s.words] == ["Deus", "é", "bom"]
    assert s.words[0].t0 == pytest.approx(0.0, abs=0.01)
    assert s.words[-1].t1 == pytest.approx(1.0, abs=0.01)


def test_time_words_shared_audio_and_clamps_bounds(tmp_path, monkeypatch):
    _write_wav(tmp_path / "same.wav", [(0.8, 0.5)])
    s1 = Sentence(id="s1", start=0.0, end=1.0, source="a", text="Paz", audio="same.wav", duration=0.8)
    s2 = Sentence(id="s2", start=2.0, end=3.0, source="b", text="Paz", audio="same.wav", duration=0.8)

    def out_of_bounds(*_args, **_kwargs):
        # First word slightly before 0, second slightly past 0.8 (and s2 starts at 1.3)
        return {
            "text": "Paz Paz",
            "language": "pt",
            "segments": [
                {"start": -0.02, "end": 0.84, "text": "Paz", "words": [{"word": "Paz", "start": -0.02, "end": 0.84}]},
                {"start": 1.28, "end": 2.15, "text": "Paz", "words": [{"word": "Paz", "start": 1.28, "end": 2.15}]},
            ],
        }

    monkeypatch.setattr(dub, "transcribe", out_of_bounds)
    dub.time_words([s1, s2], "pt-BR", tmp_path, Settings())
    for s in (s1, s2):
        assert len(s.words) == 1
        assert 0.0 <= s.words[0].t0 < s.words[0].t1 <= s.duration


def test_dub_track_mixes_speeds_caches_and_handles_empty(tmp_path):
    folder = tmp_path / "audio"
    out_dir = tmp_path / "out"
    folder.mkdir()

    # Empty plan / no audio -> None
    assert dub.dub_track(EditPlan(cuts=[Cut(0.0, 4.0)]), TimeMap([Cut(0.0, 4.0)]), folder, out_dir) is None
    empty_s = Sentence(id="s1", start=0.0, end=2.0, source="One", text="Um")
    empty_plan = _plan_with_sentences([Cut(0.0, 4.0)], [empty_s])
    assert dub.dub_track(empty_plan, TimeMap(empty_plan.cuts), folder, out_dir) is None

    _write_wav(folder / "a.wav", [(1.0, 0.5)])
    _write_wav(folder / "b.wav", [(1.0, 0.5)])
    s1 = Sentence(id="s1", start=0.0, end=2.0, source="One", text="Um", audio="a.wav", duration=1.0)
    s2 = Sentence(id="s2", start=3.0, end=4.0, source="Two", text="Dois", audio="b.wav", duration=1.0)
    plan = _plan_with_sentences([Cut(0.0, 5.0)], [s1, s2])
    tmap = TimeMap(plan.cuts)

    track = dub.dub_track(plan, tmap, folder, out_dir)
    assert track is not None and track.is_file()
    rate, channels, width, dur = _wav_info(track)
    assert (rate, channels, width) == (48000, 1, 2)
    assert dur == pytest.approx(5.0, abs=0.02)

    assert _rms_between(track, 0.1, 0.9) > 0.1
    assert _rms_between(track, 1.3, 2.7) < 0.01
    assert _rms_between(track, 3.1, 3.9) > 0.1
    assert _rms_between(track, 4.2, 4.9) < 0.01

    # Reuses existing file for the same plan.
    mtime = track.stat().st_mtime_ns
    assert dub.dub_track(plan, tmap, folder, out_dir) == track
    assert track.stat().st_mtime_ns == mtime


def test_dub_track_speed_1_3_and_cuts_overflow(tmp_path):
    folder = tmp_path / "audio"
    out_dir = tmp_path / "out"
    folder.mkdir()

    # Sentence duration 1.3 s in a 1.0 s room -> speed = 1.3 -> lasts ~1.0 s.
    _write_wav(folder / "fast.wav", [(1.3, 0.5)])
    s1 = Sentence(id="s1", start=0.0, end=1.0, source="Fast", text="Rápido", audio="fast.wav", duration=1.3)
    plan = _plan_with_sentences([Cut(0.0, 1.0)], [s1])
    track = dub.dub_track(plan, TimeMap(plan.cuts), folder, out_dir)
    assert track is not None
    assert _wav_info(track)[3] == pytest.approx(1.0, abs=0.02)
    assert _rms_between(track, 0.05, 0.95) > 0.1

    # Overflow (2.0 s audio in a 1.0 s clip) is cut at the clip end.
    _write_wav(folder / "long.wav", [(2.0, 0.5)])
    s2 = Sentence(id="s2", start=0.0, end=1.0, source="Long", text="Longo", audio="long.wav", duration=2.0)
    plan2 = _plan_with_sentences([Cut(0.0, 1.0)], [s2])
    track2 = dub.dub_track(plan2, TimeMap(plan2.cuts), folder, out_dir)
    assert track2 is not None
    assert _wav_info(track2)[3] == pytest.approx(1.0, abs=0.02)


def test_dub_track_missing_audio_raises_portuguese(tmp_path):
    folder = tmp_path / "audio"
    out_dir = tmp_path / "out"
    folder.mkdir()
    s1 = Sentence(id="s1", start=0.0, end=1.0, source="One", text="Um", audio="missing.wav", duration=1.0)
    plan = _plan_with_sentences([Cut(0.0, 2.0)], [s1])

    with pytest.raises(RuntimeError, match="não encontrado"):
        dub.dub_track(plan, TimeMap(plan.cuts), folder, out_dir)


def test_dub_track_many_sentences_and_graph_file(tmp_path, monkeypatch):
    from engine.render import ffmpeg_render

    folder = tmp_path / "audio"
    out_dir = tmp_path / "out"
    folder.mkdir()
    _write_wav(folder / "one.wav", [(0.4, 0.5)])
    sentences = [
        Sentence(id=f"s{i}", start=i * 2.0, end=i * 2.0 + 1.6, source=f"w{i}.", text=f"p{i}.", audio="one.wav", duration=0.4)
        for i in range(40)
    ]
    plan = _plan_with_sentences([Cut(0.0, 80.0)], sentences)
    monkeypatch.setattr(ffmpeg_render, "MAX_INLINE_GRAPH", 0)
    monkeypatch.setattr(dub, "MAX_INLINE_GRAPH", 0)

    track = dub.dub_track(plan, TimeMap(plan.cuts), folder, out_dir)
    assert track is not None
    assert _wav_info(track)[3] == pytest.approx(80.0, abs=0.02)
    assert _rms_between(track, 0.05, 0.35) > 0.1
    assert _rms_between(track, 78.05, 78.35) > 0.1
