"""Fast direct FFmpeg + libass (.ass) renderer — replaces the MoviePy frame loop."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from semente.media import smartcrop
from semente.render.ass import write_ass
from semente.render.captions import build_captions, refine_clip_bounds
from semente.render.color_grade import build_color_filters
from semente.ai.clips import Clip
from semente.core.config import Settings
from semente.core.timeparse import format_time


@dataclass
class VideoInfo:
    width: int
    height: int
    duration: float
    fps: float
    has_audio: bool


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str in ("0/0", "0"):
        return 30.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            d = float(den)
            return float(num) / d if d > 0 else 30.0
        except ValueError:
            return 30.0
    try:
        return float(rate_str)
    except ValueError:
        return 30.0


def probe_video(video_path: Path) -> VideoInfo:
    """Read video dimensions, duration, fps and audio presence quickly via ffprobe."""
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).stdout
    data = json.loads(out)
    streams = data.get("streams") or []
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if vstream is None:
        raise RuntimeError(f"Nenhuma faixa de vídeo encontrada em: {video_path}")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    width = int(vstream.get("width") or 0)
    height = int(vstream.get("height") or 0)
    # Honor rotation metadata (phone videos shot vertically).
    for sd in vstream.get("side_data_list") or []:
        rot = sd.get("rotation")
        if rot is not None and abs(int(round(float(rot)))) % 180 == 90:
            width, height = height, width
            break

    dur_raw = (data.get("format") or {}).get("duration") or vstream.get("duration") or 0
    duration = float(dur_raw)
    fps = _parse_fps(vstream.get("r_frame_rate") or vstream.get("avg_frame_rate"))
    if not (1.0 <= fps <= 120.0):
        fps = 30.0
    return VideoInfo(width=width, height=height, duration=duration, fps=fps, has_audio=has_audio)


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
    try:
        res = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=256x256:d=0.1",
                *_encoder_args(encoder),
                "-f",
                "null",
                "-",
            ],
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
    text = text.replace("\\", r"\\").replace(":", r"\:").replace("'", r"\'")
    return text


def _hex_ff_color(color: str) -> str:
    from PIL import ImageColor

    try:
        r, g, b = ImageColor.getrgb(color)[:3]
    except ValueError:
        r, g, b = (255, 212, 0)
    return f"0x{r:02X}{g:02X}{b:02X}"


def crop_box(src_w: int, src_h: int, target_w: int, target_h: int) -> tuple[int, int]:
    target_ratio = target_w / target_h
    if src_w / src_h > target_ratio:
        return int(round(src_h * target_ratio)), src_h
    return src_w, int(round(src_w / target_ratio))


def _reject_outliers(values: list[float | None]) -> list[float | None]:
    """3-sample median filter over detected positions to ignore stray false positives."""
    out = list(values)
    n = len(values)
    for i in range(n):
        if values[i] is None:
            continue
        neighbors = [values[j] for j in (i - 1, i, i + 1) if 0 <= j < n and values[j] is not None]
        if len(neighbors) == 3:
            neighbors.sort()
            out[i] = neighbors[1]
    return out


def _build_piecewise_x_expr(
    times: list[float],
    xs: list[int],
    max_segments: int = 24,
) -> str:
    """Build a compact nested linear-interpolation FFmpeg ``x`` expression."""
    if not xs:
        return "0"
    step = max(1, (len(xs) - 1) // max_segments) if len(xs) > max_segments else 1
    pts = list(zip(times[::step], xs[::step], strict=False))
    if pts[-1][0] < times[-1]:
        pts.append((times[-1], xs[-1]))
    if len(pts) == 1 or len({p[1] for p in pts}) == 1:
        return str(pts[0][1])

    expr = str(pts[-1][1])
    for (t0, x0), (t1, x1) in reversed(list(zip(pts[:-1], pts[1:], strict=False))):
        dt = max(0.01, t1 - t0)
        seg = f"{x0}+({x1 - x0})*(t-{t0:.2f})/{dt:.2f}" if x1 != x0 else str(x0)
        expr = f"if(lt(t,{t1:.2f}),{seg},{expr})"
    return expr


def _smart_crop_x_expr(
    video_path: Path,
    start: float,
    end: float,
    info: VideoInfo,
    crop_w: int,
    log,
    progress: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> str:
    """Track a preacher across the stage using a multi-signal detector:
    frontal face -> left/right profile face -> HOG standing person -> motion fallback.
    """
    center_default = max(0, (info.width - crop_w) // 2)
    if not smartcrop.available() or crop_w >= info.width:
        return str(center_default)

    import cv2
    import numpy as np

    dur = max(0.2, end - start)
    # 480px height keeps medium/wide-shot sermon faces sharp enough for reliable detection.
    target_h = 480.0
    scale = target_h / info.height if info.height > target_h else 1.0
    sw = max(2, int(round(info.width * scale)) & ~1)
    sh = max(2, int(round(info.height * scale)) & ~1)
    # Uniformly sample up to 44 frames (~1 every 1.5-2s on typical 60-90s clips).
    max_samples = 44
    sample_fps = max(0.25, min(1.0, max_samples / dur))
    est_frames = max(1, min(max_samples, int(round(dur * sample_fps))))

    log("Analisando enquadramento (rosto, corpo e movimento)...")
    if progress is not None:
        progress(0.0, f"Analisando enquadramento (0/{est_frames})...")

    frontal = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    profile = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    hog = cv2.HOGDescriptor()
    hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

    def _detect_subject_x(gray: np.ndarray) -> tuple[float | None, str]:
        # 1. Frontal face (most precise anchor for head/shoulders).
        faces = frontal.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(16, 16))
        if len(faces):
            x, _, fw, _ = max(faces, key=lambda f: f[2] * f[3])
            return (x + fw / 2.0) / scale, "face"

        # 2. Profile face (looking left or right across the congregation).
        p_left = profile.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(16, 16))
        if len(p_left):
            x, _, fw, _ = max(p_left, key=lambda f: f[2] * f[3])
            return (x + fw / 2.0) / scale, "profile"

        flipped = cv2.flip(gray, 1)
        p_right = profile.detectMultiScale(flipped, scaleFactor=1.1, minNeighbors=5, minSize=(16, 16))
        if len(p_right):
            x, _, fw, _ = max(p_right, key=lambda f: f[2] * f[3])
            cx_flipped = x + fw / 2.0
            return (sw - cx_flipped) / scale, "profile"

        # 3. Standing person (works when preacher looks down at the Bible or stands further back).
        rects, weights = hog.detectMultiScale(gray, winStride=(8, 8), padding=(8, 8), scale=1.06)
        if len(rects):
            best_i = int(np.argmax(weights)) if len(weights) else 0
            if float(weights[best_i]) >= 0.4:
                x, _, rw, _ = rects[best_i]
                return (x + rw / 2.0) / scale, "body"

        return None, ""

    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{dur:.3f}",
        "-i",
        str(video_path),
        "-vf",
        f"fps={sample_fps:.4f},scale={sw}:{sh}",
        "-frames:v",
        str(max_samples),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]
    frame_bytes = sw * sh
    times: list[float] = []
    centers: list[float | None] = []
    motion_centers: list[float | None] = []
    prev_gray: np.ndarray | None = None
    counts = {"face": 0, "profile": 0, "body": 0, "motion": 0}

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        try:
            assert proc.stdout is not None
            idx = 0
            while idx < max_samples:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    raise RuntimeError("Renderização cancelada pelo usuário.")
                buf = proc.stdout.read(frame_bytes)
                if len(buf) < frame_bytes:
                    break
                gray = np.frombuffer(buf, dtype=np.uint8).reshape((sh, sw)).copy()
                cx, kind = _detect_subject_x(gray)
                centers.append(cx)
                if kind:
                    counts[kind] += 1

                # Always collect horizontal motion center as zero-cost fallback.
                if prev_gray is not None:
                    diff = cv2.absdiff(gray, prev_gray)
                    _, mask = cv2.threshold(diff, 18, 255, cv2.THRESH_BINARY)
                    # Ignore very bottom band (lower thirds/bars) and focus on speaker zone.
                    roi = mask[int(sh * 0.08) : int(sh * 0.90), :]
                    col_energy = roi.sum(axis=0).astype(np.float64)
                    total_e = float(col_energy.sum())
                    if total_e > 255 * 25:
                        xs_idx = np.arange(sw, dtype=np.float64)
                        motion_cx = float((col_energy * xs_idx).sum() / total_e) / scale
                        motion_centers.append(motion_cx)
                    else:
                        motion_centers.append(None)
                else:
                    motion_centers.append(None)
                prev_gray = gray

                times.append(idx / sample_fps)
                idx += 1
                if progress is not None:
                    pct = min(100.0, (idx / est_frames) * 100.0)
                    progress(pct, f"Analisando enquadramento ({idx}/{est_frames})")
        finally:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    except RuntimeError:
        raise
    except Exception:
        log("Falha na detecção de enquadramento: usando recorte centralizado.")
        return str(center_default)

    n_frames = len(times)
    if n_frames < 2:
        log("Poucas amostras de vídeo: recorte centralizado")
        return str(center_default)

    # Merge face/profile/body detections with motion fallback for gaps.
    merged: list[float | None] = []
    det_found = 0
    for c, mc in zip(centers, motion_centers, strict=False):
        if c is not None:
            merged.append(c)
            det_found += 1
        elif mc is not None:
            merged.append(mc)
            counts["motion"] += 1
        else:
            merged.append(None)

    total_hits = sum(1 for v in merged if v is not None)
    if total_hits < max(2, int(n_frames * 0.15)):
        log("Nenhum pregador/movimento detectado com segurança: recorte centralizado")
        return str(center_default)

    cleaned = _reject_outliers(merged)
    # Zero-lag tracking: fill gaps cleanly, apply centered smoothing so the camera
    # stays right on the preacher even when walking quickly across the stage.
    first_valid = next((v for v in cleaned if v is not None), info.width / 2)
    filled: list[float] = []
    last = first_valid
    for v in cleaned:
        if v is not None:
            last = v
        filled.append(last)

    smoothed: list[float] = []
    dead_zone = info.width * 0.03
    for i in range(len(filled)):
        win = [filled[j] for j in (i - 1, i, i + 1) if 0 <= j < len(filled)]
        avg = sum(win) / len(win)
        if smoothed and abs(avg - smoothed[-1]) < dead_zone:
            smoothed.append(smoothed[-1])
        else:
            smoothed.append(avg)

    xs = [int(min(max(round(cx - crop_w / 2), 0), info.width - crop_w)) for cx in smoothed]
    log(
        f"Enquadramento inteligente ativo: {total_hits}/{n_frames} amostras "
        f"(rosto={counts['face']}, perfil={counts['profile']}, corpo={counts['body']}, mov={counts['motion']})"
    )
    return _build_piecewise_x_expr(times, xs, max_segments=24)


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
    """Render a vertical Short directly with FFmpeg + libass (.ass) subtitles."""
    info = probe_video(video_path)
    eff_start, eff_end = clip.start, clip.end
    if settings.snap_words and segments:
        eff_start, eff_end = refine_clip_bounds(
            clip.start,
            clip.end,
            segments,
            duration=info.duration if info.duration > 0 else None,
            pad_start=settings.pad_start,
            pad_end=settings.pad_end,
        )
        if abs(eff_start - clip.start) >= 0.05 or abs(eff_end - clip.end) >= 0.05:
            log(
                f"Ajuste fino do corte: {format_time(clip.start)}→{format_time(clip.end)} "
                f"⇒ {format_time(eff_start)}→{format_time(eff_end)}"
            )

    clip_dur = max(0.2, eff_end - eff_start)
    crop_w, crop_h = crop_box(info.width, info.height, settings.width, settings.height)
    base_y0 = (info.height - crop_h) // 2

    mode = settings.crop
    if mode == "smart" or (mode == "auto" and smartcrop.available()):
        if not smartcrop.available():
            log("AVISO: --crop smart requer OpenCV 4: pip install 'semente[smartcrop]'. Usando o centro.")
            x_expr = str(max(0, (info.width - crop_w) // 2))
        else:
            x_expr = _smart_crop_x_expr(
                video_path,
                eff_start,
                eff_end,
                info,
                crop_w,
                log,
                progress=progress,
                cancel_event=cancel_event,
            )
    else:
        x_expr = str(max(0, (info.width - crop_w) // 2))

    encoder = detect_video_encoder(settings.video_encoder)
    log(f"Renderizando via FFmpeg + libass (encoder: {encoder})...")

    tmp_dir = Path(tempfile.mkdtemp(prefix="semente-ass-"))
    ass_path = tmp_dir / "captions.ass"
    try:
        captions = build_captions(segments, eff_start, eff_end, max_words=settings.subtitles.max_words)
        fonts_dirs = write_ass(ass_path, captions, (settings.width, settings.height), settings.subtitles)
        fonts_dir = fonts_dirs[-1]

        v_filters: list[str] = ["setpts=PTS-STARTPTS", f"crop={crop_w}:{crop_h}:'{x_expr}':{base_y0}"]
        if settings.dynamic_zoom:
            total_frames = max(1, int(round(clip_dur * info.fps)))
            v_filters.append(f"scale={settings.width}:{settings.height}:flags=lanczos")
            v_filters.append(
                f"zoompan=z='min(1+0.06*(on/{total_frames}),1.06)'"
                f":x='iw/2-(iw/zoom/2)':y='(ih/2-(ih/zoom/2))*0.8'"
                f":d=1:s={settings.width}x{settings.height}:fps={info.fps:.4f}"
            )
        else:
            v_filters.append(f"scale={settings.width}:{settings.height}:flags=lanczos")

        # Apply color grading, lighting and sharpness BEFORE subtitles so caption colors stay pure.
        grade_filters = build_color_filters(settings.grade)
        if grade_filters:
            log(f"Ajuste de imagem aplicado (preset: {settings.grade.preset}).")
            v_filters.extend(grade_filters)

        ass_esc = _escape_ff_path(ass_path)
        fonts_esc = _escape_ff_path(fonts_dir)
        v_filters.append(f"ass=filename='{ass_esc}':fontsdir='{fonts_esc}'")

        max_fade = max(0.0, clip_dur / 3.0)
        vf_out = min(settings.video_fade_out, max_fade) if settings.video_fade_out > 0 else 0.0

        extra_inputs: list[str] = []
        if settings.progress_bar:
            bar_h = max(4, int(round(settings.height * 0.005)))
            bar_hex = _hex_ff_color(settings.subtitles.highlight)
            base_chain = f"[0:v]{','.join(v_filters)}[vbase]"
            bar_chain = f"color=c={bar_hex}:s={settings.width}x{bar_h}:d={clip_dur:.3f}[vbar]"
            post_filters = []
            if vf_out > 0.02:
                post_filters.append(f"fade=t=out:st={clip_dur - vf_out:.3f}:d={vf_out:.3f}")
            post_filters.append("format=yuv420p")
            filter_complex = (
                f"{base_chain};{bar_chain};"
                f"[vbase][vbar]overlay=x='-w+w*(t/{clip_dur:.3f})':y=H-h:shortest=1,{','.join(post_filters)}[vout]"
            )
        else:
            if vf_out > 0.02:
                v_filters.append(f"fade=t=out:st={clip_dur - vf_out:.3f}:d={vf_out:.3f}")
            v_filters.append("format=yuv420p")
            filter_complex = f"[0:v]{','.join(v_filters)}[vout]"

        cmd: list[str] = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-progress",
            "pipe:1",
            "-nostats",
            "-ss",
            f"{eff_start:.3f}",
            "-t",
            f"{clip_dur:.3f}",
            "-i",
            str(video_path),
            *extra_inputs,
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
        ]

        if info.has_audio:
            a_filters: list[str] = []
            af_in = min(settings.audio_fade_in, max_fade) if settings.audio_fade_in > 0 else 0.0
            af_out = min(settings.audio_fade_out, max_fade) if settings.audio_fade_out > 0 else 0.0
            if af_in > 0.02:
                a_filters.append(f"afade=t=in:st=0:d={af_in:.3f}")
            if af_out > 0.02:
                a_filters.append(f"afade=t=out:st={clip_dur - af_out:.3f}:d={af_out:.3f}")
            cmd.extend(["-map", "0:a:0"])
            if a_filters:
                cmd.extend(["-af", ",".join(a_filters)])
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])

        output.parent.mkdir(parents=True, exist_ok=True)
        cmd.extend(
            [
                *_encoder_args(encoder),
                "-movflags",
                "+faststart",
                "-r",
                f"{info.fps:.4f}",
                str(output),
            ]
        )

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        stderr_chunks: list[str] = []

        def _drain_stderr() -> None:
            if proc.stderr is not None:
                stderr_chunks.append(proc.stderr.read())

        err_thread = threading.Thread(target=_drain_stderr, daemon=True)
        err_thread.start()

        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    proc.wait(timeout=5)
                    output.unlink(missing_ok=True)
                    raise RuntimeError("Renderização cancelada pelo usuário.")
                line = line.strip()
                if line.startswith("out_time_us="):
                    val = line.split("=", 1)[1].strip()
                    if val.isdigit():
                        cur_s = int(val) / 1_000_000.0
                        pct = min(100.0, max(0.0, (cur_s / clip_dur) * 100.0))
                        detail = f"{cur_s:.1f}s / {clip_dur:.1f}s ({encoder})"
                        if progress is not None:
                            progress(pct, detail)
                        else:
                            print(f"\rRenderizando... {pct:5.1f}% ({detail})", end="", flush=True)
                elif line == "progress=end":
                    if progress is not None:
                        progress(100.0, f"{clip_dur:.1f}s / {clip_dur:.1f}s ({encoder})")
                    else:
                        print(f"\rRenderizando... 100.0% ({clip_dur:.1f}s / {clip_dur:.1f}s)")
        finally:
            rc = proc.wait()
            err_thread.join(timeout=2)

        if rc != 0:
            err_text = "".join(stderr_chunks).strip()
            raise RuntimeError(f"FFmpeg falhou (código {rc}): {err_text or 'erro desconhecido'}")
        return output
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
