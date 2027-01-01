"""Render edit plans with FFmpeg + libass. Nothing is decided here: the plan is executed as is."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from engine.ai.clips import Clip
from engine.core.config import Settings, VideoGrade
from engine.edit.dubbing import check_ready
from engine.edit.plan import EditPlan, Framing, Segment, TimeMap, frame_position, plan_captions
from engine.edit.planner import fits_for, plan_clip
from engine.media.dub import dub_track
from engine.media.probe import MAX_INLINE_GRAPH, VideoInfo, crop_box, ffmpeg_available, probe_video
from engine.render.ass import write_ass
from engine.render.color_grade import build_color_filters

__all__ = [
    "VideoInfo",
    "crop_box",
    "detect_video_encoder",
    "ffmpeg_available",
    "probe_video",
    "render_clip_ffmpeg",
    "render_frame",
    "render_plan",
]

DYNAMIC_ZOOM = 0.06  # 1.00x -> 1.06x across the clip
ZOOM_ANCHOR_Y = 0.4  # zoom towards the upper body rather than the exact middle
JOIN_FADE = 0.012  # inaudible fade on both sides of an internal cut, avoids clicks


def _encoder_args(encoder: str) -> list[str]:
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "21"]
    if encoder == "h264_qsv":
        return ["-c:v", "h264_qsv", "-global_quality", "22"]
    if encoder == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "balanced", "-qp_i", "21", "-qp_p", "21"]
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-threads", str(os.cpu_count() or 4)]


@lru_cache(maxsize=8)
def _encoder_works(encoder: str) -> bool:
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.1"]
    try:
        res = subprocess.run(
            [*cmd, *_encoder_args(encoder), "-f", "null", "-"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
        )
        return res.returncode == 0
    except Exception:
        return False


def detect_video_encoder(preferred: str = "auto") -> str:
    """Pick a working H.264 encoder (auto-probes NVENC / QSV / AMF, falls back to libx264)."""
    pref = (preferred or "auto").strip().lower()
    if pref != "auto":
        if pref == "libx264" or _encoder_works(pref):
            return pref
        return "libx264"
    for candidate in ("h264_nvenc", "h264_qsv", "h264_amf"):
        if _encoder_works(candidate):
            return candidate
    return "libx264"


def _escape_ff_path(path: Path) -> str:
    """Escape a filesystem path for FFmpeg filter option values (handles Windows drive colons)."""
    text = path.resolve().as_posix()
    return text.replace("\\", r"\\").replace(":", r"\:").replace("'", r"\'")


def _hex_ff_color(color: str) -> str:
    from PIL import ImageColor

    try:
        r, g, b = ImageColor.getrgb(color)[:3]
    except ValueError:
        r, g, b = (255, 212, 0)
    return f"0x{r:02X}{g:02X}{b:02X}"


def crop_window(info: VideoInfo, framing: Framing, width: int, height: int) -> tuple[int, int]:
    """Size in source pixels of the region that fills the output (even numbers)."""
    base_w, base_h = crop_box(info.width, info.height, width, height)
    zoom = max(1.0, framing.zoom)
    return max(2, int(base_w / zoom) & ~1), max(2, int(base_h / zoom) & ~1)


def _corner(center: float, size: int, total: int) -> int:
    return int(min(max(round(center * total - size / 2), 0), total - size))


def _piecewise(points: list[tuple[float, int]]) -> str:
    """FFmpeg expression of ``t`` interpolating linearly between ``points``."""
    if len({v for _, v in points}) == 1:
        return str(points[0][1])
    expr = str(points[-1][1])
    for (t0, v0), (t1, v1) in reversed(list(zip(points[:-1], points[1:], strict=True))):
        piece = f"{v0}+({v1 - v0})*(t-{t0:.3f})/{max(0.001, t1 - t0):.3f}" if v1 != v0 else str(v0)
        expr = f"if(lt(t,{t1:.3f}),{piece},{expr})"
    return expr


def _crop_filter(info: VideoInfo, framing: Framing, seg: Segment, crop_w: int, crop_h: int) -> str:
    """Crop following the framing during one piece of the clip (``t`` starts at 0 in it)."""
    times = [seg.start, *(k.t for k in framing.keyframes if seg.start < k.t < seg.end), seg.end]
    if framing.mode == "fixed":
        times = [seg.start]
    centers = [(t - seg.start, *frame_position(framing, t)) for t in times]
    x = _piecewise([(t, _corner(cx, crop_w, info.width)) for t, cx, _ in centers])
    y = _piecewise([(t, _corner(cy, crop_h, info.height)) for t, _, cy in centers])
    return f"crop={crop_w}:{crop_h}:'{x}':'{y}'"


def _zoom_filter(zoom: str) -> str:
    """Sub-pixel zoom. ``zoompan`` rounds to whole pixels, which makes slow zooms advance in jumps."""
    left, top = f"0.5*(W-W/({zoom}))", f"{ZOOM_ANCHOR_Y}*(H-H/({zoom}))"
    right, bottom = f"W-0.5*(W-W/({zoom}))", f"H-{1 - ZOOM_ANCHOR_Y}*(H-H/({zoom}))"
    return (
        f"perspective=x0='{left}':y0='{top}':x1='{right}':y1='{top}'"
        f":x2='{left}':y2='{bottom}':x3='{right}':y3='{bottom}'"
        ":interpolation=cubic:sense=source:eval=frame"
    )


def _picture_filters(grade: VideoGrade, crop_w: int, width: int, height: int, zoom: str | None, flags: str) -> list[str]:
    """Color, zoom and scaling. The costly filters run on whichever side of the scaling has fewer pixels."""
    scale = f"scale={width}:{height}:flags={flags}"
    filters = build_color_filters(grade)
    if zoom is None:
        return [*filters, scale]
    return [*filters, _zoom_filter(zoom), scale] if crop_w < width else [*filters, scale, _zoom_filter(zoom)]


def _uses_dynamic_zoom(plan: EditPlan, settings: Settings) -> bool:
    return settings.dynamic_zoom if plan.framing.dynamic_zoom is None else plan.framing.dynamic_zoom


def _run_ffmpeg(
    cmd: list[str],
    total: float,
    label: str,
    progress: Callable[[float, str], None] | None,
    cancel_event: threading.Event | None,
) -> None:
    """Run FFmpeg reporting real progress. Raises ``RuntimeError`` on failure or cancellation."""
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    errors: list[str] = []
    reader = threading.Thread(target=lambda: errors.append(proc.stderr.read()), daemon=True)
    reader.start()

    def report(pct: float, seconds: float) -> None:
        detail = f"{seconds:.1f}s / {total:.1f}s ({label})"
        if progress is not None:
            progress(pct, detail)
        else:
            print(f"\rRenderizando... {pct:5.1f}% ({detail})", end="\n" if pct >= 100 else "", flush=True)

    try:
        for line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                proc.wait(timeout=5)
                raise RuntimeError("Renderização cancelada pelo usuário.")
            key, _, value = line.strip().partition("=")
            if key == "out_time_us" and value.isdigit():
                seconds = int(value) / 1_000_000
                report(min(99.9, seconds / total * 100), min(seconds, total))
    finally:
        if proc.poll() is None and cancel_event is not None and cancel_event.is_set():
            proc.kill()
        code = proc.wait()
        reader.join(timeout=2)
    if code != 0:
        raise RuntimeError(f"FFmpeg falhou (código {code}): {''.join(errors).strip() or 'erro desconhecido'}")
    report(100.0, total)


def render_plan(
    video_path: Path,
    plan: EditPlan,
    output: Path,
    settings: Settings,
    info: VideoInfo | None = None,
    proof: bool = False,
    dub_folder: Path | None = None,
    log=print,
    progress: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Render the plan to a vertical MP4. ``proof`` makes a quick low-resolution copy to check it."""
    info = info or probe_video(video_path)
    fps = min(info.fps, 30.0) if proof else info.fps
    tmap = TimeMap(plan.cuts)
    check_ready(plan, tmap, dub_folder)

    total = tmap.duration
    style, grade = plan.style or settings.subtitles, plan.grade or settings.grade
    width, height = settings.width, settings.height
    if proof:
        height = min(height, 640)
        width = int(round(height * settings.width / settings.height)) & ~1
    crop_w, crop_h = crop_window(info, plan.framing, settings.width, settings.height)

    tmp = Path(tempfile.mkdtemp(prefix="semente-ass-"))
    # Written next to the final name and moved at the end: a failed or cancelled render never
    # leaves a broken video behind.
    partial = output.with_name(f"{output.stem}.parcial{output.suffix}")
    try:
        dub_active = bool(plan.translation and plan.translation.audio)
        track = dub_track(plan, tmap, dub_folder, tmp) if dub_active else None
        keep_original = info.has_audio and (not dub_active or plan.translation.original_db is not None)
        has_audio = keep_original or track is not None

        encoder = "libx264" if proof else detect_video_encoder(settings.video_encoder)
        encode = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "26"] if proof else _encoder_args(encoder)
        log(("Gerando prova" if proof else "Renderizando") + f" via FFmpeg + libass (encoder: {encoder})...")

        inputs: list[str] = []
        chains: list[str] = []
        pictures: list[str] = []
        sounds: list[str] = []
        many = len(tmap.segments) > 1
        for i, (seg, (shown, count)) in enumerate(zip(tmap.segments, tmap.frames(fps), strict=True)):
            start, end = min(seg.start, shown.start), max(seg.end, shown.end)
            inputs += ["-ss", f"{start:.6f}", "-t", f"{end - start:.6f}", "-i", str(video_path)]
            if count:
                crop = _crop_filter(info, plan.framing, shown, crop_w, crop_h)
                # Half a frame of tolerance: the times in the file are rounded too.
                skip = max(0.0, shown.start - start - 0.5 / fps)
                chains.append(
                    f"[{i}:v:0]trim=start={skip:.6f},setpts=PTS-STARTPTS,fps={fps:.6f},"
                    f"tpad=stop_mode=clone:stop=2,trim=end_frame={count},{crop},setsar=1[v{i}]"
                )
                pictures.append(f"[v{i}]")
            if keep_original:
                audio = [
                    "aresample=48000",
                    f"atrim=start={seg.start - start:.6f}:duration={seg.duration:.6f}",
                    "asetpts=PTS-STARTPTS",
                ]
                if many:
                    fade = min(JOIN_FADE, seg.duration / 3)
                    audio.append(f"afade=t=in:st=0:d={fade:.4f}")
                    audio.append(f"afade=t=out:st={seg.duration - fade:.4f}:d={fade:.4f}")
                chains.append(f"[{i}:a:0]{','.join(audio)}[a{i}]")
                sounds.append(f"[a{i}]")
        # Joined apart: together, every piece of sound would be stretched to whole frames.
        chains.append(f"{''.join(pictures)}concat=n={len(pictures)}:v=1:a=0[vc]")
        if keep_original:
            chains.append(f"{''.join(sounds)}concat=n={len(sounds)}:v=0:a=1[ac]")

        if track is not None:
            dub_idx = len(tmap.segments)
            inputs += ["-i", str(track)]
            # Duplicate mono into both stereo channels without the -3 dB down/upmix attenuation.
            stereo_dub = f"[{dub_idx}:a:0]pan=stereo|c0=c0|c1=c0"
            if keep_original:
                chains.append(f"[ac]volume={plan.translation.original_db:.1f}dB[aorig]")
                chains.append(f"{stereo_dub}[adub]")
                # longest: the original can end a little before the clip and must not cut the dub
                chains.append("[aorig][adub]amix=inputs=2:duration=longest:normalize=0[amix]")
                audio_in = "[amix]"
            else:
                chains.append(f"{stereo_dub}[ac]")
                audio_in = "[ac]"
        else:
            audio_in = "[ac]"

        zoom = f"1+{DYNAMIC_ZOOM}*min(1,on/{max(1, round(total * fps))})" if _uses_dynamic_zoom(plan, settings) else None
        # Before the captions, which keep their pure colors.
        video = _picture_filters(grade, crop_w, width, height, zoom, "bicubic" if proof else "lanczos")
        captions = plan_captions(plan, tmap, fits=fits_for(plan, settings))
        if captions:
            ass_path = tmp / "captions.ass"
            fonts = write_ass(ass_path, captions, (settings.width, settings.height), style)[-1]
            video.append(f"ass=filename='{_escape_ff_path(ass_path)}':fontsdir='{_escape_ff_path(fonts)}'")

        longest_fade = total / 3
        fade = min(settings.video_fade_out, longest_fade)
        ending = [f"fade=t=out:st={total - fade:.3f}:d={fade:.3f}"] if fade > 0.02 else []
        ending.append("format=yuv420p")
        if settings.progress_bar:
            bar_h = max(2, round(height * 0.005))
            chains.append(f"[vc]{','.join(video)}[vbase]")
            chains.append(f"color=c={_hex_ff_color(style.highlight)}:s={width}x{bar_h}:r={fps:.6f}:d={total:.3f}[vbar]")
            chains.append(
                f"[vbase][vbar]overlay=x='-w+w*(t/{total:.3f})':y=H-h:shortest=1,{','.join(ending)}[vout]"
            )
        else:
            chains.append(f"[vc]{','.join([*video, *ending])}[vout]")

        maps = ["-map", "[vout]"]
        if has_audio:
            audio = []
            if abs(plan.volume_db) > 0.05:
                audio.append(f"volume={plan.volume_db:.1f}dB")
            if plan.normalize_audio:
                audio += ["loudnorm=I=-14:TP=-1.5:LRA=11", "aresample=48000"]
                audio.append(f"atrim=end={total:.4f}")  # loudnorm works in blocks and ends up to 0.1 s later
            fade_in, fade_out = min(settings.audio_fade_in, longest_fade), min(settings.audio_fade_out, longest_fade)
            if fade_in > 0.02:
                audio.append(f"afade=t=in:st=0:d={fade_in:.3f}")
            if fade_out > 0.02:
                audio.append(f"afade=t=out:st={total - fade_out:.3f}:d={fade_out:.3f}")
            chains.append(f"{audio_in}{','.join(audio or ['anull'])}[aout]")
            maps += ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k" if proof else "192k"]

        graph = ";\n".join(chains)
        graph_args = ["-filter_complex", graph]
        if len(graph) > MAX_INLINE_GRAPH:
            file = tmp / "graph.txt"
            file.write_text(graph, encoding="utf-8")
            graph_args = ["-/filter_complex", str(file)]
        output.parent.mkdir(parents=True, exist_ok=True)
        _run_ffmpeg(
            ["ffmpeg", "-nostdin", "-y", "-hide_banner", "-loglevel", "error", "-progress", "pipe:1", "-nostats"]
            + [*inputs, *graph_args, *maps, *encode]
            + ["-movflags", "+faststart", "-r", f"{fps:.6f}", str(partial)],
            total,
            encoder,
            progress,
            cancel_event,
        )
        partial.replace(output)
        return output
    finally:
        partial.unlink(missing_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)


def render_frame(
    video_path: Path,
    plan: EditPlan,
    t: float,
    output: Path,
    settings: Settings,
    info: VideoInfo | None = None,
) -> Path:
    """One frame exactly as the render will produce it (final fade aside). ``t`` is source time."""
    info = info or probe_video(video_path)
    tmap = TimeMap(plan.cuts)
    out_t = tmap.to_output(t)
    if out_t is None:
        raise ValueError("Este momento foi removido do corte.")
    crop_w, crop_h = crop_window(info, plan.framing, settings.width, settings.height)
    cx, cy = frame_position(plan.framing, t)
    x, y = _corner(cx, crop_w, info.width), _corner(cy, crop_h, info.height)

    tmp = Path(tempfile.mkdtemp(prefix="semente-ass-"))
    try:
        zoom = f"{1 + DYNAMIC_ZOOM * min(1.0, out_t / tmap.duration):.6f}" if _uses_dynamic_zoom(plan, settings) else None
        grade = plan.grade or settings.grade
        filters = [
            f"crop={crop_w}:{crop_h}:{x}:{y}",
            *_picture_filters(grade, crop_w, settings.width, settings.height, zoom, "lanczos"),
        ]
        captions = plan_captions(plan, tmap, fits=fits_for(plan, settings))
        if captions:
            style = plan.style or settings.subtitles
            fonts = write_ass(tmp / "captions.ass", captions, (settings.width, settings.height), style)[-1]
            filters.append(f"setpts=PTS-STARTPTS+{out_t:.4f}/TB")
            filters.append(
                f"ass=filename='{_escape_ff_path(tmp / 'captions.ass')}':fontsdir='{_escape_ff_path(fonts)}'"
            )
        output.parent.mkdir(parents=True, exist_ok=True)
        res = subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{t:.4f}", "-i", str(video_path)]
            + ["-an", "-vf", ",".join(filters), "-frames:v", "1", str(output)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode != 0 or not output.is_file():
            raise RuntimeError(f"Não foi possível gerar o quadro: {res.stderr.strip() or 'erro desconhecido'}")
        return output
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def render_clip_ffmpeg(
    video_path: Path,
    clip: Clip,
    segments: list[dict],
    output: Path,
    settings: Settings,
    log=print,
    progress: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Plan and render in one go, with no manual review (CLI and legacy GUI)."""
    info = probe_video(video_path)
    plan = plan_clip(
        video_path, clip, segments, settings, info=info, log=log, progress=progress, cancel_event=cancel_event
    )
    return render_plan(
        video_path, plan, output, settings, info=info, log=log, progress=progress, cancel_event=cancel_event
    )
