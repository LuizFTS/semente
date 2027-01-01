"""Render edit plans end to end with FFmpeg on a small synthetic video."""

import json
import subprocess
import threading

import pytest
from PIL import Image

from engine.ai.clips import Clip
from engine.core.config import Settings, VideoGrade
from engine.edit.plan import Cut, EditPlan, Framing, Keyframe
from engine.edit.planner import plan_clip
from engine.media.probe import probe_video
from engine.render.ffmpeg_render import _piecewise, render_frame, render_plan


@pytest.fixture
def settings():
    return Settings(
        width=270, height=480, crop="center", video_encoder="libx264", dynamic_zoom=False, grade=VideoGrade(preset="none")
    )


def quiet(*_args, **_kwargs):
    pass


def durations(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return {s["codec_type"]: float(s["duration"]) for s in json.loads(out)["streams"]}


def pixel(path, t, xy=(135, 40)):
    frame = path.with_name(f"{path.stem}-{t}.png")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", str(path), "-frames:v", "1", str(frame)], check=True)
    return Image.open(frame).convert("RGB").getpixel(xy)


def test_manual_times_are_respected(sample_video, segments, settings):
    """Regression: the renderer used to move the edges the user had chosen."""
    clip = Clip(0.7, 3.2)
    exact = plan_clip(sample_video, clip, segments, settings, exact=True, log=quiet)
    assert (exact.start, exact.end) == (0.7, 3.2)
    snapped = plan_clip(sample_video, clip, segments, settings, log=quiet)
    assert (snapped.start, snapped.end) != (0.7, 3.2)


def test_render_with_a_part_removed(sample_video, segments, settings, tmp_path):
    plan = plan_clip(sample_video, Clip(0.5, 5.0), segments, settings, exact=True, log=quiet)
    plan.cuts = [Cut(0.5, 1.7), Cut(2.9, 5.0)]
    out = render_plan(sample_video, plan, tmp_path / "out.mp4", settings, log=quiet, progress=quiet)
    info = probe_video(out)
    assert (info.width, info.height, info.has_audio) == (270, 480, True)
    lengths = durations(out)
    assert lengths["video"] == pytest.approx(3.3, abs=0.05)
    assert lengths["audio"] == pytest.approx(lengths["video"], abs=0.05)
    assert [p.name for p in tmp_path.glob("out*")] == ["out.mp4"]


def test_framing_follows_keyframes(sample_video, settings, tmp_path):
    settings.video_fade_out = 0
    plan = EditPlan(cuts=[Cut(0, 4)], framing=Framing(keyframes=[Keyframe(1, 0.1), Keyframe(2, 0.9)]))
    out = render_plan(sample_video, plan, tmp_path / "pan.mp4", settings, log=quiet, progress=quiet)
    red, blue = pixel(out, 0.5), pixel(out, 3.0)
    assert red[0] > 200 > 60 > red[2] and blue[2] > 200 > 60 > blue[0]


def test_exact_frame_matches_the_render(sample_video, segments, settings, tmp_path):
    settings.dynamic_zoom = True
    settings.grade = VideoGrade(preset="clean")
    plan = plan_clip(sample_video, Clip(0.5, 4.0), segments, settings, exact=True, log=quiet)
    out = render_plan(sample_video, plan, tmp_path / "full.mp4", settings, log=quiet, progress=quiet)
    frame = Image.open(render_frame(sample_video, plan, 1.5, tmp_path / "frame.png", settings)).convert("RGB")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "1.0", "-i", str(out), "-frames:v", "1", str(tmp_path / "v.png")], check=True)
    video = Image.open(tmp_path / "v.png").convert("RGB")
    diff = [abs(a - b) for p, q in zip(frame.getdata(), video.getdata(), strict=True) for a, b in zip(p, q, strict=True)]
    assert sum(diff) / len(diff) < 4
    with pytest.raises(ValueError, match="removido"):
        render_frame(sample_video, plan, 5.5, tmp_path / "x.png", settings)


def test_proof_extras_and_audio_options(sample_video, segments, settings, tmp_path):
    settings.progress_bar = settings.dynamic_zoom = True
    plan = plan_clip(sample_video, Clip(0.5, 3.0), segments, settings, exact=True, log=quiet)
    plan.volume_db, plan.normalize_audio, plan.framing.zoom = 3.0, True, 1.5
    settings.width, settings.height = 1080, 1920
    out = render_plan(sample_video, plan, tmp_path / "proof.mp4", settings, proof=True, log=quiet, progress=quiet)
    assert (probe_video(out).width, probe_video(out).height) == (360, 640)


def test_cancel_leaves_no_broken_file(sample_video, settings, tmp_path):
    event = threading.Event()
    event.set()
    with pytest.raises(RuntimeError, match="cancelada"):
        render_plan(sample_video, EditPlan(cuts=[Cut(0, 5)]), tmp_path / "c.mp4", settings, log=quiet, progress=quiet, cancel_event=event)
    assert list(tmp_path.glob("c*")) == []


def test_piecewise_expression():
    assert _piecewise([(0, 5), (3, 5)]) == "5"
    assert _piecewise([(0, 0), (2, 10)]) == "if(lt(t,2.000),0+(10)*(t-0.000)/2.000,10)"


def _wav(path, parts, rate=8000):
    """``parts`` are (seconds, amplitude) of a tone."""
    import wave

    import numpy as np

    sound = np.concatenate([a * np.sin(np.arange(int(rate * s)) * 0.3) for s, a in parts])
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes((sound * 32767).astype("<i2").tobytes())
    return path


def test_silences_come_from_the_audio_not_from_stretched_words(tmp_path):
    from engine.media.waveform import silences

    # Speech, real pause, speech, background noise, speech.
    audio = _wav(tmp_path / "a.wav", [(2, 0.5), (1, 0.0), (2, 0.5), (1, 0.05), (2, 0.5)])
    whole = [(0.0, 8.0)]
    assert silences(audio, 0, 8, whole) == [(pytest.approx(2, abs=0.05), pytest.approx(3, abs=0.05))]
    # The noise only counts as a pause where the transcript has no words.
    gaps = silences(audio, 0, 8, [(0.0, 5.0), (6.0, 8.0)])
    assert [round(a) for a, _ in gaps] == [2, 5]


def test_grade_does_not_tint_neutral_gray(tmp_path):
    import numpy as np

    from engine.render.color_grade import build_color_filters

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=0xC8C8C8:s=64x64:d=0.1,format=yuv420p", "-frames:v", "1"]
        + ["-vf", ",".join(build_color_filters(VideoGrade(preset="clean"))) + ",format=yuv420p"]
        + ["-f", "rawvideo", "-"],
        capture_output=True,
        check=True,
    ).stdout
    chroma = np.frombuffer(raw, np.uint8)[64 * 64 :]
    assert set(chroma) == {128}


def test_very_long_filter_graphs_go_through_a_file(sample_video, tmp_path, settings, monkeypatch):
    from engine.render import ffmpeg_render

    monkeypatch.setattr(ffmpeg_render, "MAX_INLINE_GRAPH", 0)
    out = render_plan(sample_video, EditPlan(cuts=[Cut(1, 2)]), tmp_path / "o.mp4", settings, log=quiet, progress=quiet)
    assert durations(out)["video"] == pytest.approx(1, abs=0.05)


def _tone_wav(path, seconds, freq=1000.0, amp=0.5, rate=48000):
    import wave

    import numpy as np

    t = np.arange(int(round(seconds * rate))) / rate
    sound = amp * np.sin(2 * np.pi * freq * t)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes((sound * 32767).astype("<i2").tobytes())
    return path


def _decode_audio(path):
    """Decode audio stream to float64 array of shape (samples, channels) at 48 kHz."""
    import numpy as np

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate,channels", "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    info = json.loads(probe)["streams"][0]
    rate, channels = int(info["sample_rate"]), int(info["channels"])
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-"],
        capture_output=True,
        check=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64).reshape(-1, channels), rate, channels


def _freq_energy(samples, rate, freq, t0, t1):
    """Energy (RMS magnitude) near ``freq`` Hz between ``t0`` and ``t1`` seconds."""
    import numpy as np

    chunk = samples[int(t0 * rate) : int(t1 * rate)]
    if chunk.ndim > 1:
        chunk = chunk.mean(axis=1)
    if len(chunk) == 0:
        return 0.0
    spectrum = np.abs(np.fft.rfft(chunk)) / len(chunk)
    freqs = np.fft.rfftfreq(len(chunk), d=1.0 / rate)
    mask = np.abs(freqs - freq) <= 25
    return float(np.sqrt(np.sum(spectrum[mask] ** 2)))


def _dub_plan(sample_video, segments, settings, tmp_path, *, original_db=None, audio=True, captions=True, cuts=None):
    from engine.edit.plan import Translation
    from engine.edit.sentences import sync_sentences

    plan = plan_clip(sample_video, Clip(0.5, 5.0), segments, settings, exact=True, log=quiet)
    plan.normalize_audio = False  # these tests measure the level of the mix
    if cuts is not None:
        plan.cuts = cuts
    folder = tmp_path / "dub"
    folder.mkdir(exist_ok=True)
    plan.translation = Translation(language="en", captions=captions, audio=audio, original_db=original_db)
    sentences = sync_sentences(plan)
    for i, s in enumerate(sentences):
        name = f"s{i}.wav"
        dur = 0.8
        _tone_wav(folder / name, dur, freq=1000.0, amp=0.5)
        s.text = f"Translated {i}"
        s.translated_from = s.source
        s.audio = name
        s.duration = dur
    plan.translation.sentences = sentences
    return plan, folder


def test_render_with_dub_muted_original(sample_video, segments, settings, tmp_path):
    import numpy as np

    settings.audio_fade_in = 0
    settings.audio_fade_out = 0
    plan, folder = _dub_plan(sample_video, segments, settings, tmp_path, original_db=None)
    out = render_plan(sample_video, plan, tmp_path / "dubbed.mp4", settings, dub_folder=folder, log=quiet, progress=quiet)

    lengths = durations(out)
    assert lengths["audio"] == pytest.approx(lengths["video"], abs=0.05)

    samples, rate, channels = _decode_audio(out)
    assert (rate, channels) == (48000, 2)
    # Sentence starts at source 0.5 -> output 0.0, lasts 0.8 s.
    assert _freq_energy(samples, rate, 1000.0, 0.1, 0.7) > 0.1
    assert _freq_energy(samples, rate, 440.0, 0.1, 0.7) < 0.01
    # Check loudness in both stereo channels matches the mono dub track (amp 0.5 -> rms ~0.354).
    left_rms = float(np.sqrt(np.mean(samples[int(0.1 * rate) : int(0.7 * rate), 0] ** 2)))
    right_rms = float(np.sqrt(np.mean(samples[int(0.1 * rate) : int(0.7 * rate), 1] ** 2)))
    expected_rms = 0.5 / np.sqrt(2)
    assert left_rms == pytest.approx(expected_rms, rel=0.1)
    assert right_rms == pytest.approx(expected_rms, rel=0.1)


def test_render_with_dub_original_db(sample_video, segments, settings, tmp_path):
    settings.audio_fade_in = 0
    settings.audio_fade_out = 0
    plan, folder = _dub_plan(sample_video, segments, settings, tmp_path, original_db=-10.0)
    out = render_plan(sample_video, plan, tmp_path / "mixed.mp4", settings, dub_folder=folder, log=quiet, progress=quiet)

    samples, rate, _channels = _decode_audio(out)
    assert _freq_energy(samples, rate, 1000.0, 0.1, 0.7) > 0.05
    assert _freq_energy(samples, rate, 440.0, 0.1, 0.7) > 0.01


def test_render_with_translation_captions_only(sample_video, segments, settings, tmp_path):
    settings.audio_fade_in = 0
    settings.audio_fade_out = 0
    plan, folder = _dub_plan(sample_video, segments, settings, tmp_path, audio=False, captions=True)
    out = render_plan(sample_video, plan, tmp_path / "caps.mp4", settings, dub_folder=folder, log=quiet, progress=quiet)

    samples, rate, _channels = _decode_audio(out)
    assert _freq_energy(samples, rate, 440.0, 0.1, 0.7) > 0.05
    assert _freq_energy(samples, rate, 1000.0, 0.1, 0.7) < 0.01


def test_render_dub_on_silent_video(sample_video, segments, settings, tmp_path):
    silent = tmp_path / "noaudio.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(sample_video), "-an", "-c:v", "copy", str(silent)],
        check=True,
    )
    settings.audio_fade_in = 0
    settings.audio_fade_out = 0
    plan, folder = _dub_plan(silent, segments, settings, tmp_path, original_db=-10.0)
    out = render_plan(silent, plan, tmp_path / "silent_dub.mp4", settings, dub_folder=folder, log=quiet, progress=quiet)

    assert probe_video(out).has_audio is True
    samples, rate, channels = _decode_audio(out)
    assert (rate, channels) == (48000, 2)
    assert _freq_energy(samples, rate, 1000.0, 0.1, 0.7) > 0.1


def test_render_dub_with_removed_part_and_proof(sample_video, segments, settings, tmp_path, monkeypatch):
    from engine.render import ffmpeg_render

    seen_cmds = []
    real_run = ffmpeg_render._run_ffmpeg

    def spy_run(cmd, *args, **kwargs):
        seen_cmds.append(cmd)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(ffmpeg_render, "_run_ffmpeg", spy_run)
    settings.audio_fade_in = 0
    settings.audio_fade_out = 0
    plan, folder = _dub_plan(
        sample_video,
        segments,
        settings,
        tmp_path,
        original_db=None,
        cuts=[Cut(0.5, 1.7), Cut(2.9, 5.0)],
    )
    out = render_plan(
        sample_video,
        plan,
        tmp_path / "proof_dub.mp4",
        settings,
        proof=True,
        dub_folder=folder,
        log=quiet,
        progress=quiet,
    )
    # Source audio must not be decoded/concatenated when muted.
    assert "concat=n=2:v=1:a=0[vc]" in " ".join(seen_cmds[0])

    lengths = durations(out)
    assert lengths["audio"] == pytest.approx(lengths["video"], abs=0.05)
    samples, rate, channels = _decode_audio(out)
    assert (rate, channels) == (48000, 2)
    assert _freq_energy(samples, rate, 1000.0, 0.1, 0.7) > 0.1
    assert _freq_energy(samples, rate, 440.0, 0.1, 0.7) < 0.01


def test_check_ready_errors_and_no_output_file(sample_video, segments, settings, tmp_path):
    from engine.edit.dubbing import check_ready
    from engine.edit.plan import TimeMap, Translation

    plan, folder = _dub_plan(sample_video, segments, settings, tmp_path)
    out = tmp_path / "blocked.mp4"

    # Pending text
    plan.translation.sentences[0].text = "   "
    with pytest.raises(RuntimeError, match="A tradução deste corte está incompleta"):
        render_plan(sample_video, plan, out, settings, dub_folder=folder, log=quiet, progress=quiet)
    assert not out.exists()

    # Edited sentence with blank text is still pending
    plan.translation.sentences[0].edited = True
    with pytest.raises(RuntimeError, match="A tradução deste corte está incompleta"):
        check_ready(plan, TimeMap(plan.cuts), folder)

    # Outdated sentence not edited by hand
    plan.translation.sentences[0].edited = False
    plan.translation.sentences[0].text = "Translated 0"
    plan.translation.sentences[0].translated_from = "different source"
    with pytest.raises(RuntimeError, match="A tradução deste corte está incompleta"):
        check_ready(plan, TimeMap(plan.cuts), folder)

    # Outdated sentence edited by hand (non-blank) is accepted
    plan.translation.sentences[0].edited = True
    check_ready(plan, TimeMap(plan.cuts), folder)

    # Reset and test missing audio file
    plan.translation.sentences[0].translated_from = plan.translation.sentences[0].source
    (folder / plan.translation.sentences[0].audio).unlink()
    with pytest.raises(RuntimeError, match="A dublagem deste corte está incompleta"):
        render_plan(sample_video, plan, out, settings, dub_folder=folder, log=quiet, progress=quiet)
    assert not out.exists()

    # dub_folder=None with audio on counts as missing audio
    with pytest.raises(RuntimeError, match="A dublagem deste corte está incompleta"):
        check_ready(plan, TimeMap(plan.cuts), None)

    # Unvoiced audio (empty audio name)
    plan.translation.sentences[0].audio = ""
    with pytest.raises(RuntimeError, match="A dublagem deste corte está incompleta"):
        check_ready(plan, TimeMap(plan.cuts), folder)

    # Overflow
    plan, folder = _dub_plan(sample_video, segments, settings, tmp_path, cuts=[Cut(0.5, 2.0)])
    long_text = "Esta é uma frase extremamente longa que definitivamente não cabe no corte atual"
    plan.translation.sentences[0].text = long_text
    plan.translation.sentences[0].duration = 10.0
    expected_msg = f"A frase “{long_text[:40]}…” não cabe no corte. Encurte o texto ou estenda o fim do corte."
    with pytest.raises(RuntimeError) as exc:
        render_plan(sample_video, plan, out, settings, dub_folder=folder, log=quiet, progress=quiet)
    assert str(exc.value) == expected_msg
    assert not out.exists()

    # Inactive translation does nothing
    inactive = EditPlan(cuts=[Cut(0.5, 2.0)], translation=Translation())
    check_ready(inactive, TimeMap(inactive.cuts), None)

    # Active translation with no speech at all
    no_speech_caps = EditPlan(cuts=[Cut(0.5, 2.0)], translation=Translation(captions=True, audio=False))
    check_ready(no_speech_caps, TimeMap(no_speech_caps.cuts), None)
    no_speech_dub = EditPlan(cuts=[Cut(0.5, 2.0)], translation=Translation(captions=True, audio=True))
    with pytest.raises(RuntimeError, match="Este corte não tem fala para dublar."):
        check_ready(no_speech_dub, TimeMap(no_speech_dub.cuts), folder)


def test_render_without_translation_matches_inactive_translation(sample_video, segments, settings, tmp_path, monkeypatch):
    from engine.edit.plan import Translation
    from engine.render import ffmpeg_render

    cmds = []

    def fake_run(cmd, *_args, **_kwargs):
        cmds.append(cmd)
        # Touch partial output so replace() succeeds.
        from pathlib import Path

        Path(cmd[-1]).write_bytes(b"")

    monkeypatch.setattr(ffmpeg_render, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(ffmpeg_render, "detect_video_encoder", lambda *_args, **_kwargs: "libx264")

    plan_none = plan_clip(sample_video, Clip(0.5, 3.0), segments, settings, exact=True, log=quiet)
    plan_inactive = plan_clip(sample_video, Clip(0.5, 3.0), segments, settings, exact=True, log=quiet)
    plan_inactive.translation = Translation()

    render_plan(sample_video, plan_none, tmp_path / "a.mp4", settings, log=quiet, progress=quiet)
    render_plan(sample_video, plan_inactive, tmp_path / "b.mp4", settings, log=quiet, progress=quiet)

    def normalize(cmd):
        # Replace temp dir paths and output file paths so we compare the exact structure.
        return [
            "<ass>" if "captions.ass" in part else "<out>" if part.endswith(".parcial.mp4") else part
            for part in cmd
        ]

    assert normalize(cmds[0]) == normalize(cmds[1])


def test_render_plan_checks_ready_before_encoder_probe(sample_video, segments, settings, tmp_path, monkeypatch):
    from engine.render import ffmpeg_render

    probed = []
    monkeypatch.setattr(ffmpeg_render, "detect_video_encoder", lambda *_args, **_kwargs: probed.append(True) or "libx264")

    plan, folder = _dub_plan(sample_video, segments, settings, tmp_path)
    plan.translation.sentences[0].text = ""
    with pytest.raises(RuntimeError, match="A tradução deste corte está incompleta"):
        render_plan(sample_video, plan, tmp_path / "never.mp4", settings, dub_folder=folder, log=quiet, progress=quiet)
    assert probed == []
    assert list(tmp_path.glob("never*")) == []


def test_sound_is_cut_to_the_millisecond(tmp_path, settings):
    """Two clicks end up exactly as far apart as the cuts between them say."""
    import wave

    import numpy as np

    from engine.edit.plan import Cut, EditPlan, Framing
    from engine.media.probe import probe_video

    rate = 48000
    sound = np.zeros(rate * 5, dtype=np.int16)
    for at in (0.5, 4.0):
        sound[int(at * rate) : int(at * rate) + 24] = 30000
    with wave.open(str(tmp_path / "clicks.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(sound.tobytes())
    source = tmp_path / "clicks.mov"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=gray:s=320x180:r=30:d=5", "-i", str(tmp_path / "clicks.wav")]
        + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le", str(source)],
        check=True,
    )
    cuts, at = [], 0.0
    for start, end in [(1.0, 1.007), (1.5, 1.513), (2.0, 2.111), (2.5, 2.505), (3.0, 3.017)]:
        cuts.append(Cut(at, start))
        at = end
    cuts.append(Cut(at, 5.0))
    removed = 0.007 + 0.013 + 0.111 + 0.005 + 0.017
    plan = EditPlan(clip_id="x", cuts=cuts, framing=Framing(mode="fixed"), captions=[], normalize_audio=False)
    out = render_plan(source, plan, tmp_path / "out.mp4", settings, log=quiet)
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(out), "-ac", "1", "-ar", str(rate), "-f", "s16le", "-"], capture_output=True, check=True
    ).stdout
    heard = np.abs(np.frombuffer(raw, dtype=np.int16).astype(float))
    first, second = heard[: rate * 2].argmax(), rate * 2 + heard[rate * 2 :].argmax()
    assert (second - first) / rate == pytest.approx(3.5 - removed, abs=0.001)
    assert probe_video(out).duration == pytest.approx(5.0 - removed, abs=0.03)
