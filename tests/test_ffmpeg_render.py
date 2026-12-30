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
