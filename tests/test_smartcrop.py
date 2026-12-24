from engine.media.smartcrop import (
    Detection,
    detect_persistent_slide_boxes,
    detect_slide_boxes,
    mask_slide_boxes,
    motion_peak_x,
    safe_crop_x_bounds,
    select_subject_positions,
    smooth_track,
)


def test_smooth_track_fills_gaps_and_ignores_jitter():
    times = [0, 1, 2, 3, 4, 5]
    centers = [None, 500, 505, None, 495, 500]
    track = smooth_track(times, centers, default=960, dead_zone=50)
    assert all(abs(x - 500) < 1e-6 for x in track)  # first face backfills the start


def test_smooth_track_follows_big_moves():
    track = smooth_track(list(range(20)), [500] * 5 + [1200] * 15, default=960, dead_zone=50, alpha=0.5)
    assert track[4] == 500
    assert 500 < track[5] < 1200
    assert abs(track[-1] - 1200) < 1


def test_smooth_track_without_faces_uses_default():
    assert smooth_track([0, 1], [None, None], default=960, dead_zone=50) == [960, 960]


def test_select_subject_ignores_slide_motion_and_body_false_positives():
    # Preacher on the left (x=360) with a slide panel on the right (x=1450).
    src_w = 1920.0
    cands = [
        [Detection(360.0, "face", 3.5)],
        [Detection(365.0, "face", 3.5)],
        [Detection(1450.0, "body", 1.2)],  # false-positive HOG on slide panel
        [],  # speaker looking down
        [Detection(355.0, "profile", 2.2)],
        [Detection(1500.0, "face", 3.5)],  # isolated stray false positive on slide
        [Detection(360.0, "face", 3.5)],
    ]
    motion = [360.0, 365.0, 1480.0, 1520.0, 360.0, 1490.0, 360.0]
    activity = [100.0 if i < 40 else 2.0 for i in range(100)]

    selected, counts = select_subject_positions(cands, motion, activity, src_w)
    # Every valid selection stays firmly on the preacher (left side), never on the slide.
    valid = [x for x in selected if x is not None]
    assert valid
    assert all(x < 600.0 for x in valid)
    assert counts["body"] == 0
    assert counts["motion"] == 0


def test_select_subject_prefers_live_speaker_over_static_slide_face():
    # Two faces detected in every frame: live preacher at x=350 (moving) and static photo at x=1450 (frozen).
    src_w = 1920.0
    cands = [[Detection(350.0, "face", 3.0), Detection(1450.0, "face", 4.0)] for _ in range(8)]
    motion = [350.0] * 8
    activity = [80.0 if 10 <= i <= 30 else 0.0 for i in range(100)]

    selected, counts = select_subject_positions(cands, motion, activity, src_w)
    assert all(x is not None and abs(x - 350.0) < 1e-6 for x in selected)
    assert counts["face"] == 8


def test_select_subject_follows_real_preacher_walking_across_stage():
    # Consistent adjacent face detections should let the camera follow a real walk across the stage.
    src_w = 1920.0
    xs = [400.0, 420.0, 620.0, 820.0, 1020.0, 1220.0, 1300.0, 1310.0, 1320.0]
    cands = [[Detection(x, "face", 3.5)] for x in xs]
    motion = list(xs)
    activity = [50.0] * 100

    selected, counts = select_subject_positions(cands, motion, activity, src_w)
    assert counts["face"] == len(xs)
    assert abs(selected[0] - 400.0) < 1e-6
    assert abs(selected[-1] - 1320.0) < 1e-6


def test_motion_peak_ignores_full_slide_transition():
    import numpy as np

    # 60% of frame changes simultaneously (slide change/cut) -> ignored.
    slide_change = np.zeros((100, 200), dtype=np.uint8)
    slide_change[:, 60:] = 255
    peak, col_e = motion_peak_x(slide_change, sw=200, scale=1.0)
    assert peak is None
    assert col_e is None

    # Localized speaker movement on the left (even with small flicker on the right).
    localized = np.zeros((100, 200), dtype=np.uint8)
    localized[20:70, 25:45] = 255  # 1000 moving px (preacher)
    localized[40:45, 160:170] = 255  # 50 px flicker on slide
    peak2, col_e2 = motion_peak_x(localized, sw=200, scale=0.5)
    assert col_e2 is not None
    assert peak2 is not None
    assert 50.0 <= peak2 <= 90.0  # centered around x=35 / 0.5 = 70 in source px


def test_select_subject_stays_on_preacher_when_back_turned_and_pointing_at_slide():
    # Preacher shows face briefly at x=360 (only 2/25 = 8% of frames), then turns around
    # and points progressively toward the slide (motion drifting right: 500 -> 1400).
    src_w = 1920.0
    cands = [[Detection(360.0, "face", 3.5)], [Detection(365.0, "face", 3.5)]]
    cands.extend([[] for _ in range(23)])
    motion = [360.0, 365.0] + [min(1450.0, 500.0 + i * 70.0) for i in range(23)]
    activity = [90.0 if 10 <= i <= 30 else 5.0 for i in range(100)]

    selected, counts = select_subject_positions(cands, motion, activity, src_w)
    valid = [x for x in selected if x is not None]
    assert counts["face"] == 2
    assert valid
    # No drift onto the projected slide on the right.
    assert max(valid) <= 365.0 + src_w * 0.20


def test_select_subject_tracks_back_facing_body_over_static_slide_without_faces():
    # Entire clip has no faces: preacher seen from behind at x=380 (moving, no visible head skin)
    # while a false-positive HOG rectangle sits on a static slide at x=1450.
    src_w = 1920.0
    cands = [
        [Detection(380.0, "body", 0.9, has_skin=False), Detection(1450.0, "body", 1.5, has_skin=False)]
        for _ in range(12)
    ]
    motion = [None] * 12
    activity = [80.0 if 12 <= i <= 30 else 0.0 for i in range(100)]

    selected, counts = select_subject_positions(cands, motion, activity, src_w)
    assert counts["body"] == 12
    assert all(x is not None and abs(x - 380.0) < 1e-6 for x in selected)


def test_detect_mask_and_bounds_for_corner_slide_overlay():
    import cv2
    import numpy as np

    # Synthetic 854x480 frame with a plain wall on the left and a sharp PiP slide card bottom-right.
    sw, sh = 854, 480
    gray = np.full((sh, sw), 200, dtype=np.uint8)
    # Draw crisp rectangular slide overlay at x=[550..854], y=[305..480] with internal text-like bars.
    gray[305:480, 550:854] = 55
    cv2.rectangle(gray, (550, 305), (853, 479), 180, 2)
    for row in range(325, 465, 18):
        cv2.rectangle(gray, (570, row), (830, row + 8), 235, -1)

    boxes = detect_persistent_slide_boxes([gray.copy(), gray.copy(), gray.copy()])
    assert boxes, "expected corner slide overlay to be detected"
    bx0, by0, bx1, by1 = boxes[0]
    assert 520 <= bx0 <= 575
    assert bx1 >= 840
    assert 290 <= by0 <= 325

    # Masking wipes out all edges/activity inside the slide region.
    masked = mask_slide_boxes(gray.copy(), boxes, fill=128)
    assert int(masked[350:450, 600:800].std()) == 0

    # Safe crop x bounds keep a 608px-wide 9:16 window completely clear of the right-side slide.
    min_x, max_x = safe_crop_x_bounds(boxes, scaled_w=sw, src_w=1920, crop_w=608)
    assert min_x == 0
    assert max_x <= 1920 - 608 - 600  # pushed left of the slide boundary


def test_detect_slide_boxes_ignores_plain_wall():
    import numpy as np

    gray = np.full((480, 854), 190, dtype=np.uint8)
    gray[:, 550:] = 40  # single vertical wall divider, no corner card with graphic edges
    assert detect_slide_boxes(gray) == []
