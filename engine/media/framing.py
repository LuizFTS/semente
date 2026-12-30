"""Find where the speaker is along a stretch of video and turn it into crop keyframes."""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from engine.media import smartcrop
from engine.media.probe import VideoInfo

ANALYSIS_HEIGHT = 480  # keeps medium/wide-shot faces sharp enough for reliable detection
MAX_SAMPLES = 90
YUNET_MODEL = Path(__file__).resolve().parent.parent / "assets" / "models" / "face_detection_yunet_2023mar.onnx"


@dataclass
class FramingResult:
    """Crop centers (fractions of the source width) at source times, plus stretches with nobody."""

    points: list[tuple[float, float]] = field(default_factory=list)
    empty: list[tuple[float, float]] = field(default_factory=list)


def simplify(points: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """Fewest points that stay within ``tolerance`` of the original path (Ramer-Douglas-Peucker)."""
    if len(points) < 3:
        return list(points)
    (t0, x0), (t1, x1) = points[0], points[-1]
    worst, index = 0.0, 0
    for i in range(1, len(points) - 1):
        t, x = points[i]
        expected = x0 + (x1 - x0) * (t - t0) / max(1e-9, t1 - t0)
        if abs(x - expected) > worst:
            worst, index = abs(x - expected), i
    if worst <= tolerance:
        return [points[0], points[-1]]
    return simplify(points[: index + 1], tolerance)[:-1] + simplify(points[index:], tolerance)


def empty_ranges(
    times: list[float],
    xs: list[float | None],
    moving: list[bool],
    step: float,
    min_samples: int = 2,
    edge: float = 0.18,
) -> list[tuple[float, float]]:
    """Stretches where the speaker left the shot.

    ``xs`` is where a person was seen in each sample (fraction of the width) or ``None``. Somebody
    turning their back also goes undetected, so a gap only counts when it starts or ends near the
    edge of the frame, or when nothing moves in it.
    """
    out: list[tuple[float, float]] = []
    i, n = 0, len(times)
    while i < n:
        if xs[i] is not None:
            i += 1
            continue
        j = i
        while j < n and xs[j] is None:
            j += 1
        around = [xs[k] for k in (i - 1, j) if 0 <= k < n]
        left_by_the_edge = any(x is not None and (x < edge or x > 1 - edge) for x in around)
        if j - i >= min_samples and (left_by_the_edge or not any(moving[i:j])):
            out.append((times[i], times[j - 1] + step))
        i = j
    return out


class _Detector:
    """People in a frame: YuNet faces when available, Haar cascades otherwise, HOG bodies last."""

    def __init__(self, width: int, height: int, scale: float):
        import cv2

        self.scale = scale
        self.yunet = None
        if hasattr(cv2, "FaceDetectorYN") and YUNET_MODEL.is_file():
            try:
                self.yunet = cv2.FaceDetectorYN.create(str(YUNET_MODEL), "", (width, height), 0.6, 0.3, 50)
            except cv2.error:
                self.yunet = None
        data = cv2.data.haarcascades
        self.alt2 = cv2.CascadeClassifier(data + "haarcascade_frontalface_alt2.xml")
        self.default = cv2.CascadeClassifier(data + "haarcascade_frontalface_default.xml")
        self.profile = cv2.CascadeClassifier(data + "haarcascade_profileface.xml")
        self.hog = cv2.HOGDescriptor()
        self.hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

    def __call__(self, bgr, gray, skin) -> list[smartcrop.Detection]:
        if self.yunet is None:
            return smartcrop.detect_subject_candidates(
                gray, skin, self.alt2, self.default, self.profile, self.hog, scale=self.scale
            )
        _, faces = self.yunet.detect(bgr)
        if faces is not None and len(faces):
            area = bgr.shape[0] * bgr.shape[1] * 0.008
            return [
                smartcrop.Detection(
                    x=float(f[0] + f[2] / 2) / self.scale,
                    kind="face",
                    score=3.0 * float(f[-1]) * min(4.0, max(0.35, (float(f[2] * f[3]) / area) ** 0.5)),
                )
                for f in faces
            ]
        return smartcrop.detect_bodies(gray, skin, self.hog, self.scale)


def analyze_framing(
    video_path: Path,
    start: float,
    end: float,
    info: VideoInfo,
    crop_w: int,
    log=print,
    progress: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> FramingResult:
    """Track the speaker with a multi-signal detector (face, profile, standing body, motion).

    Returns an empty result when nobody is found reliably: the caller should center the crop.
    """
    if not smartcrop.available() or crop_w >= info.width:
        return FramingResult()

    import cv2
    import numpy as np

    def check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Operação cancelada pelo usuário.")

    dur = max(0.2, end - start)
    scale = ANALYSIS_HEIGHT / info.height if info.height > ANALYSIS_HEIGHT else 1.0
    sw = max(2, int(round(info.width * scale)) & ~1)
    sh = max(2, int(round(info.height * scale)) & ~1)
    sample_fps = min(1.0, MAX_SAMPLES / dur)
    if dur < 8:
        sample_fps = min(4.0, 8 / dur)
    expected = max(1, int(round(dur * sample_fps)))

    log("Analisando enquadramento (rosto, corpo e movimento)...")
    if progress is not None:
        progress(0.0, f"Analisando enquadramento (0/{expected})")

    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(video_path)]
    cmd += ["-an", "-vf", f"fps={sample_fps:.4f},scale={sw}:{sh}:flags=fast_bilinear"]
    cmd += ["-frames:v", str(MAX_SAMPLES), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    frame_bytes = sw * sh * 3
    times: list[float] = []
    frames: list[np.ndarray] = []
    grays: list[np.ndarray] = []
    skins: list[np.ndarray | None] = []

    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        assert proc.stdout is not None
        while len(times) < MAX_SAMPLES:
            check_cancel()
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            bgr = np.frombuffer(buf, dtype=np.uint8).reshape((sh, sw, 3))
            frames.append(bgr)
            grays.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
            skins.append(smartcrop.compute_skin_mask(bgr, is_bgr=True))
            times.append(start + len(times) / sample_fps)
            if progress is not None:
                progress(min(60.0, len(times) / expected * 60.0), f"Lendo quadros ({len(times)}/{expected})")
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait()

    n = len(times)
    if n < 2:
        log("Poucas amostras de vídeo: recorte centralizado")
        return FramingResult()

    # Detect and cover any persistent slide/PiP presentation overlay BEFORE tracking.
    slides = smartcrop.detect_persistent_slide_boxes(grays)
    if slides:
        log(f"Slide/apresentação detectado e isolado na análise ({len(slides)}).")

    detect = _Detector(sw, sh, scale)
    candidates: list[list[smartcrop.Detection]] = []
    motion_centers: list[float | None] = []
    col_activity = np.zeros(sw, dtype=np.float64)
    previous = None
    for i, (bgr, gray, skin) in enumerate(zip(frames, grays, skins, strict=True)):
        check_cancel()
        masked = smartcrop.mask_slide_boxes(gray.copy(), slides, fill=128)
        masked_skin = smartcrop.mask_slide_boxes(skin.copy(), slides, fill=0) if skin is not None else None
        masked_bgr = smartcrop.mask_slide_boxes(bgr.copy(), slides, fill=128)
        candidates.append(detect(masked_bgr, masked, masked_skin))
        center = None
        if previous is not None:
            # Concentrated motion peak (ignores slide animations and full-slide transitions).
            _, mask = cv2.threshold(cv2.absdiff(masked, previous), 18, 255, cv2.THRESH_BINARY)
            smartcrop.mask_slide_boxes(mask, slides, fill=0)
            center, energy = smartcrop.motion_peak_x(mask[int(sh * 0.08) : int(sh * 0.90), :], sw, scale)
            if energy is not None:
                col_activity += energy
        motion_centers.append(center)
        previous = masked
        if progress is not None:
            progress(60.0 + (i + 1) / n * 40.0, f"Procurando o pregador ({i + 1}/{n})")

    merged, counts = smartcrop.select_subject_positions(
        candidates, motion_centers, col_activity.tolist(), float(info.width)
    )
    hits = sum(1 for v in merged if v is not None)
    if hits < max(2, int(n * 0.15)):
        log("Nenhum pregador detectado com segurança: recorte centralizado")
        return FramingResult()

    cleaned = smartcrop.reject_outliers(merged)
    # Fill gaps, then smooth centered so the camera has no lag behind a walking speaker.
    last = next((v for v in cleaned if v is not None), info.width / 2)
    filled: list[float] = []
    for v in cleaned:
        last = v if v is not None else last
        filled.append(last)
    dead_zone = info.width * 0.04
    smoothed: list[float] = []
    for i in range(n):
        window = filled[max(0, i - 1) : i + 2]
        avg = sum(window) / len(window)
        hold = bool(smoothed) and abs(avg - smoothed[-1]) < dead_zone
        smoothed.append(smoothed[-1] if hold else avg)

    min_x0, max_x0 = smartcrop.safe_crop_x_bounds(slides, sw, info.width, crop_w)
    half = crop_w / 2
    path = [
        (t, min(max(cx, min_x0 + half), max_x0 + half) / info.width)
        for t, cx in zip(times, smoothed, strict=True)
    ]

    # Only trust "nobody here" when a person was clearly seen in most of the stretch.
    seen = [max(c, key=lambda d: d.score).x / info.width if c else None for c in candidates]
    moving = [m is not None for m in motion_centers]
    found = sum(1 for x in seen if x is not None)
    empty = empty_ranges(times, seen, moving, 1.0 / sample_fps) if found >= n * 0.5 else []

    log(
        f"Enquadramento inteligente: {hits}/{n} amostras (rosto={counts['face']}, "
        f"perfil={counts['profile']}, corpo={counts['body']}, movimento={counts['motion']})"
    )
    return FramingResult(points=simplify(path, 0.004), empty=empty)
