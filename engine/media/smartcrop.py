"""Follow the speaker: horizontal crop position over time from multi-signal detection (OpenCV)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Detection:
    """A single horizontal subject candidate inside a sampled video frame."""

    x: float  # center x in source pixels
    kind: str  # "face" | "profile" | "body"
    score: float = 1.0  # relative confidence (area, skin match, cascade quality)
    has_skin: bool = True  # False for back-of-head HOG bodies that require motion/anchor validation


def available() -> bool:
    try:
        import cv2
    except ImportError:
        return False
    # OpenCV 5 dropped the Haar cascades from the main package.
    return hasattr(cv2, "CascadeClassifier") and hasattr(cv2, "data")


def reject_outliers(values: list[float | None]) -> list[float | None]:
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


def smooth_track(
    times: list[float], centers: list[float | None], default: float, dead_zone: float, alpha: float = 0.25
) -> list[float]:
    """Fill gaps, then smooth: hold still unless the face moves more than ``dead_zone``."""
    filled: list[float] = []
    last = next((c for c in centers if c is not None), default)
    for c in centers:
        if c is not None:
            last = c
        filled.append(last)

    smoothed: list[float] = []
    target = position = filled[0] if filled else default
    for c in filled:
        if abs(c - target) > dead_zone:
            target = c
        position += alpha * (target - position)
        smoothed.append(position)
    return smoothed


def make_interpolator(times: list[float], values: list[float]) -> Callable[[float], float]:
    import numpy as np

    t_arr, v_arr = np.asarray(times, dtype=float), np.asarray(values, dtype=float)
    return lambda t: float(np.interp(t, t_arr, v_arr))


def detect_slide_boxes(gray) -> list[tuple[int, int, int, int]]:
    """Detect corner-anchored rectangular slide / PiP presentation overlays in a frame."""
    import cv2

    sh, sw = gray.shape[:2]
    edges = cv2.Canny(gray, 50, 150)
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, int(sw * 0.14)), 1))
    v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, int(sh * 0.14))))
    h_lines = cv2.morphologyEx(edges, cv2.MORPH_OPEN, h_kernel)
    v_lines = cv2.morphologyEx(edges, cv2.MORPH_OPEN, v_kernel)

    hs: list[tuple[int, int, int]] = []
    num_l, _, stats, _ = cv2.connectedComponentsWithStats(h_lines)
    for i in range(1, num_l):
        x, y, lw, lh, _ = stats[i]
        if lw >= sw * 0.22 and lh <= 6:
            hs.append((int(x), int(y), int(x + lw)))

    vs: list[tuple[int, int, int]] = []
    num_l, _, stats, _ = cv2.connectedComponentsWithStats(v_lines)
    for i in range(1, num_l):
        x, y, lw, lh, _ = stats[i]
        if lh >= sh * 0.18 and lw <= 6:
            vs.append((int(x), int(y), int(y + lh)))

    if not hs or not vs:
        return []

    tol = max(10, int(min(sw, sh) * 0.03))
    raw_boxes: list[tuple[int, int, int, int, float]] = []
    for hx0, hy, hx1 in hs:
        for vx, vy0, vy1 in vs:
            near_left = abs(vx - hx0) <= tol
            near_right = abs(vx - hx1) <= tol
            if not (near_left or near_right):
                continue
            if not (vy0 - tol <= hy <= vy1 + tol):
                continue

            if near_left:
                x0, x1 = min(vx, hx0), hx1
                if x1 > sw * 0.92:
                    x1 = sw
            else:
                x0, x1 = hx0, max(vx, hx1)
                if x0 < sw * 0.08:
                    x0 = 0

            below_len = max(0, vy1 - hy)
            above_len = max(0, hy - vy0)
            if below_len >= above_len:
                y0, y1 = hy, max(vy1, hy)
                if y1 > sh * 0.90:
                    y1 = sh
            else:
                y0, y1 = min(vy0, hy), hy
                if y0 < sh * 0.10:
                    y0 = 0

            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(sw, x1), min(sh, y1)
            bw, bh = x1 - x0, y1 - y0
            area_frac = (bw * bh) / float(max(1, sw * sh))
            if not (0.05 <= area_frac <= 0.48):
                continue
            if not (sw * 0.20 <= bw <= sw * 0.58 and sh * 0.20 <= bh <= sh * 0.72):
                continue
            touches_x = (x0 == 0) or (x1 == sw)
            touches_y = (y0 == 0) or (y1 == sh)
            if not (touches_x and touches_y):
                continue
            # Never mask the central horizontal band where the speaker normally stands.
            if x0 < sw * 0.42 and x1 > sw * 0.58:
                continue
            roi_edges = edges[y0:y1, x0:x1]
            edge_density = float((roi_edges > 0).mean())
            if edge_density < 0.05:
                continue
            raw_boxes.append((x0, y0, x1, y1, edge_density * area_frac))

    if not raw_boxes:
        return []
    raw_boxes.sort(key=lambda b: b[4], reverse=True)
    kept: list[tuple[int, int, int, int]] = []
    for x0, y0, x1, y1, _ in raw_boxes:
        merged = False
        for idx, (kx0, ky0, kx1, ky1) in enumerate(kept):
            ix0, iy0 = max(x0, kx0), max(y0, ky0)
            ix1, iy1 = min(x1, kx1), min(y1, ky1)
            if ix1 > ix0 and iy1 > iy0:
                inter = (ix1 - ix0) * (iy1 - iy0)
                min_area = min((x1 - x0) * (y1 - y0), (kx1 - kx0) * (ky1 - ky0))
                if inter / max(1, min_area) > 0.4:
                    kept[idx] = (min(x0, kx0), min(y0, ky0), max(x1, kx1), max(y1, ky1))
                    merged = True
                    break
        if not merged:
            kept.append((x0, y0, x1, y1))
    return kept


def detect_persistent_slide_boxes(grays: list) -> list[tuple[int, int, int, int]]:
    """Find slide overlays persisting across a clip (using temporal median + frame voting)."""
    import numpy as np

    if not grays:
        return []
    sh, sw = grays[0].shape[:2]
    if len(grays) == 1:
        return detect_slide_boxes(grays[0])

    # Median frame wipes out the moving speaker and keeps static overlay borders sharp.
    step = max(1, len(grays) // 9)
    sample_stack = np.stack(grays[::step], axis=0)
    median_frame = np.median(sample_stack, axis=0).astype(np.uint8)
    boxes = list(detect_slide_boxes(median_frame))

    # Also catch overlays that appear only during part of the clip (e.g. >= 30% of sampled frames).
    vote_step = max(1, len(grays) // 12)
    sampled = grays[::vote_step]
    candidates: list[tuple[int, int, int, int]] = []
    for g in sampled:
        candidates.extend(detect_slide_boxes(g))

    def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
        ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
        ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
        if ix1 <= ix0 or iy1 <= iy0:
            return 0.0
        inter = (ix1 - ix0) * (iy1 - iy0)
        area_a = (a[2] - a[0]) * (a[3] - a[1])
        area_b = (b[2] - b[0]) * (b[3] - b[1])
        return inter / max(1.0, float(area_a + area_b - inter))

    min_votes = max(2, int(round(len(sampled) * 0.30)))
    for cand in candidates:
        if any(_iou(cand, kb) > 0.45 for kb in boxes):
            continue
        votes = sum(1 for other in candidates if _iou(cand, other) > 0.45)
        if votes >= min_votes:
            # Clamp to frame bounds cleanly.
            x0, y0, x1, y1 = cand
            boxes.append((max(0, x0), max(0, y0), min(sw, x1), min(sh, y1)))
    return boxes


def mask_slide_boxes(arr, boxes: list[tuple[int, int, int, int]], fill: int = 0, pad: int = 6):
    """Cover detected slide regions in-place (on gray/skin/motion arrays) so detectors ignore them."""
    if arr is None or not boxes:
        return arr
    ah, aw = arr.shape[:2]
    for x0, y0, x1, y1 in boxes:
        px0 = max(0, x0 - pad)
        py0 = max(0, y0 - pad)
        px1 = min(aw, x1 + pad)
        py1 = min(ah, y1 + pad)
        arr[py0:py1, px0:px1] = fill
    return arr


def safe_crop_x_bounds(
    slide_boxes: list[tuple[int, int, int, int]],
    scaled_w: int,
    src_w: int,
    crop_w: int,
) -> tuple[int, int]:
    """Return ``(min_x0, max_x0)`` keeping the 9:16 window clear of corner/side slide overlays."""
    min_x = 0
    max_x = max(0, src_w - crop_w)
    if not slide_boxes or scaled_w <= 0 or crop_w >= src_w:
        return min_x, max_x

    scale_back = src_w / float(scaled_w)
    for bx0, _, bx1, _ in slide_boxes:
        sx0 = int(round(bx0 * scale_back))
        sx1 = int(round(bx1 * scale_back))
        # Slide anchored on the right side: keep crop window to its left when there's room.
        if bx1 >= scaled_w - 2 and sx0 >= crop_w:
            max_x = min(max_x, sx0 - crop_w)
        # Slide anchored on the left side: keep crop window to its right when there's room.
        elif bx0 <= 2 and src_w - sx1 >= crop_w:
            min_x = max(min_x, sx1)

    if min_x > max_x:
        return 0, max(0, src_w - crop_w)
    return min_x, max_x


def compute_skin_mask(frame, *, is_bgr: bool = True):
    """Return a binary skin-tone mask (uint8 0/255), or ``None`` for grayscale/desaturated frames."""
    import cv2
    import numpy as np

    conv = cv2.COLOR_BGR2YCrCb if is_bgr else cv2.COLOR_RGB2YCrCb
    ycrcb = cv2.cvtColor(frame, conv)
    # Skip skin filtering when the video has almost no color saturation (e.g. B&W footage).
    cr_std = float(np.std(ycrcb[:, :, 1]))
    cb_std = float(np.std(ycrcb[:, :, 2]))
    if cr_std < 3.0 and cb_std < 3.0:
        return None
    lower = np.array([35, 130, 72], dtype=np.uint8)
    upper = np.array([250, 180, 130], dtype=np.uint8)
    return cv2.inRange(ycrcb, lower, upper)


def skin_ratio(mask, x: int, y: int, w: int, h: int) -> float:
    """Fraction of pixels matching skin tone inside a bounding box."""
    if mask is None or w <= 0 or h <= 0:
        return 0.5
    mh, mw = mask.shape[:2]
    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(mw, x + w)
    y1 = min(mh, y + h)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    roi = mask[y0:y1, x0:x1]
    return float((roi > 0).mean())


def detect_subject_candidates(
    gray,
    skin,
    frontal_alt2,
    frontal_default,
    profile_cascade,
    hog,
    scale: float,
    min_face_px: int = 18,
    min_face_skin: float = 0.10,
    min_body_skin: float = 0.05,
    min_hog_weight: float = 0.6,
) -> list[Detection]:
    """Detect all plausible speaker candidates (face, profile, body) rejecting slide graphics."""

    sh, sw = gray.shape[:2]
    out: list[Detection] = []

    def _add_face_boxes(boxes, kind: str, bonus: float) -> None:
        for fx, fy, fw, fh in boxes:
            # Ignore absurdly huge detections (e.g. slide borders/panels).
            if fw > sw * 0.45 or fh > sh * 0.65:
                continue
            # Check skin tone in the inner region to drop icons, text boxes and whiteboards.
            pad_x = int(fw * 0.15)
            pad_y = int(fh * 0.15)
            sr = skin_ratio(skin, int(fx) + pad_x, int(fy) + pad_y, max(1, int(fw) - 2 * pad_x), max(1, int(fh) - 2 * pad_y))
            if skin is not None and sr < min_face_skin:
                continue
            # Mild area weighting so a slightly closer face wins ties without letting a giant false positive dominate.
            area_norm = min(4.0, (float(fw * fh) / max(1.0, (sw * sh) * 0.008)) ** 0.5)
            score = bonus * max(0.35, area_norm) * (0.5 + sr)
            out.append(Detection(x=(float(fx) + float(fw) / 2.0) / scale, kind=kind, score=score))

    # 1. Frontal face (alt2 has much lower false-positive rate on slides/icons).
    faces_alt2 = frontal_alt2.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(min_face_px, min_face_px))
    if len(faces_alt2):
        _add_face_boxes(faces_alt2, "face", 3.2)

    # Supplement with default frontal cascade if alt2 found nothing.
    if not any(d.kind == "face" for d in out):
        faces_def = frontal_default.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=6, minSize=(min_face_px, min_face_px)
        )
        if len(faces_def):
            _add_face_boxes(faces_def, "face", 2.6)

    # 2. Profile face (speaker turning toward congregation or screen).
    if not any(d.kind == "face" for d in out):
        import cv2

        p_left = profile_cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=6, minSize=(min_face_px, min_face_px)
        )
        if len(p_left):
            _add_face_boxes(p_left, "profile", 2.0)
        flipped = cv2.flip(gray, 1)
        p_right = profile_cascade.detectMultiScale(
            flipped, scaleFactor=1.1, minNeighbors=6, minSize=(min_face_px, min_face_px)
        )
        if len(p_right):
            mirrored = [(sw - int(fx) - int(fw), int(fy), int(fw), int(fh)) for fx, fy, fw, fh in p_right]
            _add_face_boxes(mirrored, "profile", 2.0)

    # 3. Standing person (only when no face/profile matched on this frame).
    if not out and hog is not None:
        out = detect_bodies(gray, skin, hog, scale, min_body_skin, min_hog_weight)
    return out


def detect_bodies(
    gray, skin, hog, scale: float, min_body_skin: float = 0.05, min_hog_weight: float = 0.6
) -> list[Detection]:
    """Standing people, for frames where no face is visible."""
    sw = gray.shape[1]
    out: list[Detection] = []
    rects, weights = hog.detectMultiScale(gray, winStride=(8, 8), padding=(8, 8), scale=1.06)
    for (rx, ry, rw, rh), w_val in zip(rects, weights, strict=False):
        if float(w_val) < min_hog_weight or rw > sw * 0.55:
            continue
        # Require skin pixels in the head region to reject vertical slide frames/columns.
        head = (int(rx + rw * 0.2), int(ry), max(1, int(rw * 0.6)), max(1, int(rh * 0.3)))
        sr = skin_ratio(skin, *head)
        has_head_skin = skin is None or sr >= min_body_skin
        # Allow high-confidence bodies without visible head skin (preacher facing away toward the
        # slide with dark hair); select_subject_positions validates them with motion activity /
        # speaker anchor so static slide panels are still rejected.
        if not has_head_skin and float(w_val) < 0.85:
            continue
        base = 0.8 if has_head_skin else 0.65
        out.append(
            Detection(
                x=(float(rx) + float(rw) / 2.0) / scale,
                kind="body",
                score=base * min(2.0, float(w_val)) * (0.5 + sr),
                has_skin=has_head_skin,
            )
        )
    return out


def motion_peak_x(
    mask,
    sw: int,
    scale: float,
    *,
    max_changed_fraction: float = 0.30,
    window_frac: float = 0.22,
    min_energy: float = 255.0 * 60.0,
) -> tuple[float | None, object | None]:
    """Find the most concentrated horizontal motion peak, ignoring full-slide transitions.

    Returns ``(peak_x_in_source_px | None, col_energy | None)``. ``col_energy`` is ``None``
    when the frame looks like a slide change/cut/flash so it doesn't pollute activity maps.
    """
    import numpy as np

    if mask is None or mask.size == 0:
        return None, None
    changed_frac = float((mask > 0).mean())
    # Large simultaneous change across the frame => slide transition, camera cut or lighting flash.
    if changed_frac > max_changed_fraction:
        return None, None

    col_energy = mask.sum(axis=0).astype(np.float64)
    win = max(12, min(sw, int(round(sw * window_frac))))
    kernel = np.ones(win, dtype=np.float64)
    smoothed = np.convolve(col_energy, kernel, mode="same")
    peak_idx = int(np.argmax(smoothed))
    peak_energy = float(smoothed[peak_idx])
    if peak_energy < min_energy:
        return None, col_energy

    half = win // 2
    x0 = max(0, peak_idx - half)
    x1 = min(sw, peak_idx + half + 1)
    local = col_energy[x0:x1]
    local_sum = float(local.sum())
    if local_sum <= 0:
        return None, col_energy
    xs_idx = np.arange(x0, x1, dtype=np.float64)
    peak_cx = float((local * xs_idx).sum() / local_sum) / scale
    return peak_cx, col_energy


def _activity_factor(x_src: float, col_activity: list[float] | None, src_w: float, peak_act: float) -> float:
    """Boost moving subjects (real preacher) and penalize frozen regions (photos/slides)."""
    if not col_activity or peak_act <= 0:
        return 1.0
    n = len(col_activity)
    center = int(round((x_src / max(1.0, src_w)) * (n - 1)))
    radius = max(2, int(round(n * 0.06)))
    lo = max(0, center - radius)
    hi = min(n, center + radius + 1)
    local_avg = sum(col_activity[lo:hi]) / max(1, hi - lo)
    ratio = local_avg / peak_act
    # Smoothly map activity ratio [0..1] to [0.25..1.6]: frozen posters lose to live speakers,
    # while a calm preacher isn't completely dropped when no competing cluster exists.
    return 0.25 + 1.35 * min(1.0, max(0.0, ratio * 1.4))


def _dominant_anchor(
    points: list[tuple[float, float]],
    radius: float,
) -> float | None:
    """Find the x-center maximizing total weighted detections within ``±radius``."""
    if not points:
        return None
    best_x = None
    best_weight = -1.0
    for cx, _ in points:
        total = sum(w for ox, w in points if abs(ox - cx) <= radius)
        if total > best_weight:
            best_weight = total
            best_x = cx
    if best_x is None:
        return None
    cluster = [(ox, w) for ox, w in points if abs(ox - best_x) <= radius]
    w_sum = sum(w for _, w in cluster)
    return sum(ox * w for ox, w in cluster) / w_sum if w_sum > 0 else best_x


def _has_local_support(
    idx: int,
    x: float,
    strong_per_frame: list[list[Detection]],
    support_radius: float,
    min_neighbors: int = 2,
) -> bool:
    """Return True if a distant face/profile is backed by nearby detections in adjacent frames."""
    hits = 0
    for j in range(max(0, idx - 3), min(len(strong_per_frame), idx + 4)):
        if j == idx:
            continue
        if any(abs(d.x - x) <= support_radius for d in strong_per_frame[j]):
            hits += 1
            if hits >= min_neighbors:
                return True
    return False


def select_subject_positions(
    frame_candidates: list[list[Detection]],
    motion_centers: list[float | None],
    col_activity: list[float] | None,
    src_w: float,
) -> tuple[list[float | None], dict[str, int]]:
    """Select one coherent speaker position per frame, resisting static slides and slide changes."""
    n = len(frame_candidates)
    counts = {"face": 0, "profile": 0, "body": 0, "motion": 0}
    if n == 0:
        return [], counts

    peak_act = 0.0
    if col_activity:
        # Use a slightly smoothed local activity peak so a single noisy column doesn't skew scaling.
        win = max(3, len(col_activity) // 25)
        for i in range(len(col_activity)):
            lo = max(0, i - win // 2)
            hi = min(len(col_activity), i + win // 2 + 1)
            avg = sum(col_activity[lo:hi]) / max(1, hi - lo)
            if avg > peak_act:
                peak_act = avg

    def _local_act_ratio(x_src: float) -> float:
        if not col_activity or peak_act <= 0:
            return 0.5
        n_cols = len(col_activity)
        center = int(round((x_src / max(1.0, src_w)) * (n_cols - 1)))
        radius = max(2, int(round(n_cols * 0.06)))
        lo = max(0, center - radius)
        hi = min(n_cols, center + radius + 1)
        return (sum(col_activity[lo:hi]) / max(1, hi - lo)) / peak_act

    def _eff_score(d: Detection) -> float:
        return d.score * _activity_factor(d.x, col_activity, src_w, peak_act)

    strong_per_frame = [[d for d in cands if d.kind in ("face", "profile")] for cands in frame_candidates]
    strong_frame_count = sum(1 for s in strong_per_frame if s)
    # Even a brief glimpse of the preacher's face (e.g. >= 6% of frames, at least 2) is enough
    # to anchor the speaker while they turn their back to point at a slide.
    use_strong_anchor = strong_frame_count >= max(2, int(n * 0.06))

    anchor_radius = src_w * 0.22
    lock_radius = src_w * 0.20
    walk_radius = src_w * 0.18

    if use_strong_anchor:
        weighted_strong = [(d.x, _eff_score(d)) for s in strong_per_frame for d in s]
        anchor_x = _dominant_anchor(weighted_strong, anchor_radius)
    else:
        weighted_all: list[tuple[float, float]] = []
        for cands in frame_candidates:
            for d in cands:
                # Reject back-facing bodies with zero movement from anchoring onto a static slide.
                if d.kind == "body" and not d.has_skin and _local_act_ratio(d.x) < 0.18:
                    continue
                weighted_all.append((d.x, _eff_score(d)))
        for mc in motion_centers:
            if mc is not None:
                weighted_all.append((mc, 0.5 * _activity_factor(mc, col_activity, src_w, peak_act)))
        anchor_x = _dominant_anchor(weighted_all, anchor_radius)

    selected: list[float | None] = []
    # Only confirmed face/profile detections advance `last_strong_x` so pointing/waving
    # toward a slide can never gradually drift the camera onto the projected screen.
    last_strong_x = anchor_x

    for i, (cands, mc) in enumerate(zip(frame_candidates, motion_centers, strict=False)):
        ref = last_strong_x if last_strong_x is not None else anchor_x
        strong = strong_per_frame[i]

        if strong:
            def _rank_strong(d: Detection, ref: float | None = ref) -> float:
                base = _eff_score(d)
                if ref is not None:
                    dist = abs(d.x - ref) / max(1.0, src_w)
                    # Favor candidates close to the tracked speaker over far-away slide false positives.
                    base *= 1.0 / (1.0 + 3.0 * dist * dist)
                return base

            best = max(strong, key=_rank_strong)
            if use_strong_anchor and ref is not None and abs(best.x - ref) > src_w * 0.30:
                # Only jump across the screen if adjacent frames consistently confirm a real move.
                if not _has_local_support(i, best.x, strong_per_frame, walk_radius, min_neighbors=2):
                    selected.append(None)
                    continue
            selected.append(best.x)
            counts[best.kind] += 1
            last_strong_x = best.x
            continue

        bodies = [d for d in cands if d.kind == "body"]
        if bodies:
            valid_bodies: list[Detection] = []
            for d in bodies:
                # When anchored by faces, reject far-away body hits (slide panels / borders).
                if use_strong_anchor and ref is not None and abs(d.x - ref) > lock_radius:
                    continue
                # Back-facing bodies (no visible head skin) must either stay near a confirmed
                # speaker anchor or sit in an actively moving region (never a frozen slide).
                if not d.has_skin:
                    near_anchor = use_strong_anchor and ref is not None and abs(d.x - ref) <= lock_radius
                    if not near_anchor and _local_act_ratio(d.x) < 0.18:
                        continue
                valid_bodies.append(d)
            if valid_bodies:
                best = max(
                    valid_bodies,
                    key=lambda d: _eff_score(d)
                    * (1.0 / (1.0 + 3.0 * ((abs(d.x - ref) / max(1.0, src_w)) ** 2)) if ref is not None else 1.0),
                )
                selected.append(best.x)
                counts["body"] += 1
                # Do NOT advance `last_strong_x` on body-only detections to prevent drift.
                continue

        if mc is not None:
            # Never let motion (e.g. pointing toward a slide or slide change) pull away or drift
            # from the confirmed speaker anchor.
            if use_strong_anchor and ref is not None and abs(mc - ref) > lock_radius:
                selected.append(None)
                continue
            if not use_strong_anchor and anchor_x is not None and abs(mc - anchor_x) > src_w * 0.24:
                selected.append(None)
                continue
            selected.append(mc)
            counts["motion"] += 1
            # Do NOT advance `last_strong_x` on motion-only detections to prevent drift.
            continue

        selected.append(None)

    return selected, counts


def face_track(clip, sample_every: float = 0.25, log=print) -> Callable[[float], float] | None:
    """Return ``x_center(t)`` in source pixels, or ``None`` if no speaker is found."""
    import cv2
    import numpy as np

    frontal_alt2 = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_alt2.xml")
    frontal_default = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    profile = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    w, h = clip.size
    scale = 480 / h if h > 480 else 1.0
    sw, sh = max(2, int(w * scale)), max(2, int(h * scale))
    times: list[float] = []
    grays: list = []
    skins: list = []

    t = 0.0
    while t < clip.duration:
        frame = clip.get_frame(t)
        small = cv2.resize(frame, (sw, sh))
        grays.append(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY))
        skins.append(compute_skin_mask(small, is_bgr=False))
        times.append(t)
        t += sample_every

    if not times:
        return None

    slide_boxes = detect_persistent_slide_boxes(grays)
    if slide_boxes:
        desc = ", ".join(
            f"x={int(round(b[0] * 100 / sw))}%-{int(round(b[2] * 100 / sw))}% "
            f"y={int(round(b[1] * 100 / sh))}%-{int(round(b[3] * 100 / sh))}%"
            for b in slide_boxes
        )
        log(f"Slide/apresentação detectado e isolado na análise: {desc}")

    frame_candidates: list[list[Detection]] = []
    motion_centers: list[float | None] = []
    col_activity = np.zeros(sw, dtype=np.float64)
    prev_masked_gray = None

    for gray, skin in zip(grays, skins, strict=False):
        masked_gray = mask_slide_boxes(gray.copy(), slide_boxes, fill=128)
        masked_skin = mask_slide_boxes(skin.copy(), slide_boxes, fill=0) if skin is not None else None
        cands = detect_subject_candidates(
            masked_gray, masked_skin, frontal_alt2, frontal_default, profile, hog=None, scale=scale
        )
        frame_candidates.append(cands)

        if prev_masked_gray is not None:
            diff = cv2.absdiff(masked_gray, prev_masked_gray)
            _, mask = cv2.threshold(diff, 18, 255, cv2.THRESH_BINARY)
            mask_slide_boxes(mask, slide_boxes, fill=0)
            roi = mask[int(sh * 0.08) : int(sh * 0.90), :]
            mc, col_e = motion_peak_x(roi, sw, scale)
            motion_centers.append(mc)
            if col_e is not None:
                col_activity += col_e
        else:
            motion_centers.append(None)
        prev_masked_gray = masked_gray

    selected, counts = select_subject_positions(
        frame_candidates, motion_centers, col_activity.tolist(), float(w)
    )
    found = counts["face"] + counts["profile"] + counts["body"] + counts["motion"]
    if found < max(2, int(len(times) * 0.15)):
        return None
    cleaned = reject_outliers(selected)
    log(
        f"Enquadramento inteligente: {found}/{len(times)} amostras "
        f"(rosto={counts['face']}, perfil={counts['profile']}, mov={counts['motion']})"
    )
    track = smooth_track(times, cleaned, default=w / 2, dead_zone=w * 0.06)
    return make_interpolator(times, track)
