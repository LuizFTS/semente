import random

import pytest

from engine.edit.dubbing import (
    GAP,
    MAX_SHORTENED,
    MAX_SPEED,
    Placement,
    max_chars,
    needs_shortening,
    place,
    slots,
    translated_captions,
)
from engine.edit.plan import (
    CaptionBlock,
    CaptionWord,
    Cut,
    EditPlan,
    Sentence,
    TimeMap,
    Translation,
    plan_captions,
)


def _sentence(
    sid: str,
    start: float,
    end: float,
    text: str = "Texto traduzido.",
    *,
    source: str = "Source text.",
    audio: str = "",
    duration: float = 0.0,
    words: list[CaptionWord] | None = None,
    edited: bool = False,
    shortened: int = 0,
) -> Sentence:
    return Sentence(
        id=sid,
        start=start,
        end=end,
        source=source,
        text=text,
        translated_from=source if text else "",
        edited=edited,
        shortened=shortened,
        audio=audio,
        duration=duration,
        words=words or [],
    )


def _plan_with_sentences(
    sentences: list[Sentence],
    cuts: list[Cut],
    *,
    captions: bool = True,
    audio: bool = False,
    captions_max_words: int = 3,
    captions_on: bool = True,
) -> EditPlan:
    # Build original caption blocks matching each sentence's span so sync_sentences keeps them.
    blocks = []
    for s in sentences:
        tokens = s.source.split() or ["word."]
        step = (s.end - s.start) / len(tokens)
        blocks.append(
            CaptionBlock(
                [CaptionWord(s.start + i * step, s.start + (i + 1) * step, tok) for i, tok in enumerate(tokens)]
            )
        )
    return EditPlan(
        cuts=cuts,
        captions=blocks,
        captions_on=captions_on,
        captions_max_words=captions_max_words,
        translation=Translation(
            captions=captions,
            audio=audio,
            sentences=sentences,
        ),
    )


def test_to_source_maps_across_joins_and_clamps():
    tmap = TimeMap([Cut(10, 12), Cut(15, 20)])
    assert tmap.to_source(-5) == pytest.approx(10)
    assert tmap.to_source(0) == pytest.approx(10)
    assert tmap.to_source(1) == pytest.approx(11)
    assert tmap.to_source(2) == pytest.approx(15)
    assert tmap.to_source(3) == pytest.approx(16)
    assert tmap.to_source(7) == pytest.approx(20)
    assert tmap.to_source(99) == pytest.approx(20)


def test_slots_cover_until_next_sentence_or_clip_end():
    tmap = TimeMap([Cut(0, 6)])
    s = [_sentence("a", 0, 2), _sentence("b", 3, 5)]
    result = slots(s, tmap)
    assert result == {
        "a": (pytest.approx(0.0), pytest.approx(3.0)),
        "b": (pytest.approx(3.0), pytest.approx(3.0)),
    }


def test_slots_skip_removed_sentences():
    tmap = TimeMap([Cut(0, 2), Cut(5, 8)])
    s = [_sentence("a", 0, 1.5), _sentence("gone", 2.5, 4.5), _sentence("b", 5.5, 7.0)]
    result = slots(s, tmap)
    assert list(result.keys()) == ["a", "b"]
    assert result["a"] == (pytest.approx(0.0), pytest.approx(2.5))
    assert result["b"] == (pytest.approx(2.5), pytest.approx(2.5))


def test_place_normal_speed_no_flags():
    tmap = TimeMap([Cut(0, 6)])
    s = [
        _sentence("a", 0, 2, audio="a.wav", duration=2.0),
        _sentence("b", 3, 5, audio="b.wav", duration=2.0),
    ]
    placed = place(s, tmap)
    assert len(placed) == 2
    assert placed[0] == Placement("a", pytest.approx(0.0), pytest.approx(1.0), pytest.approx(2.0), "")
    assert placed[1] == Placement("b", pytest.approx(3.0), pytest.approx(1.0), pytest.approx(2.0), "")


def test_place_fast_sentence_fits_before_gap():
    tmap = TimeMap([Cut(0, 6)])
    s = [
        _sentence("a", 0, 2, audio="a.wav", duration=3.2),
        _sentence("b", 3, 5, audio="b.wav", duration=2.0),
    ]
    placed = place(s, tmap)
    assert placed[0].speed == pytest.approx(3.2 / 2.95)
    assert placed[0].start + placed[0].length == pytest.approx(2.95)
    assert placed[0].flag == "fast"
    assert placed[1].start == pytest.approx(3.0)
    assert placed[1].speed == pytest.approx(1.0)
    assert placed[1].flag == ""


def test_place_late_pushes_next_sentence():
    tmap = TimeMap([Cut(0, 6)])
    s = [
        _sentence("a", 0, 2, audio="a.wav", duration=5.0),
        _sentence("b", 3, 5, audio="b.wav", duration=2.0),
    ]
    placed = place(s, tmap)
    assert placed[0].speed == pytest.approx(MAX_SPEED)
    assert placed[0].flag == "late"
    expected_second_start = 5.0 / MAX_SPEED + GAP
    assert placed[1].start == pytest.approx(expected_second_start)
    assert placed[1].speed == pytest.approx(1.0)
    assert placed[1].start + placed[1].length < 6.0


def test_place_overflow_past_clip_end():
    tmap = TimeMap([Cut(0, 6)])
    s = [_sentence("a", 0, 2, audio="a.wav", duration=10.0)]
    placed = place(s, tmap)
    assert len(placed) == 1
    assert placed[0].speed == pytest.approx(MAX_SPEED)
    assert placed[0].flag == "overflow"


def test_place_skips_sentences_without_audio_or_removed():
    tmap = TimeMap([Cut(0, 2), Cut(5, 8)])
    s = [
        _sentence("no_audio", 0, 1, audio="", duration=0.0),
        _sentence("gone", 3, 4, audio="gone.wav", duration=1.0),
        _sentence("ok", 5, 7, audio="ok.wav", duration=1.0),
    ]
    placed = place(s, tmap)
    assert [p.id for p in placed] == ["ok"]
    assert placed[0].start == pytest.approx(2.0)


def test_voices_never_overlap():
    rng = random.Random(42)
    for _ in range(200):
        clip_len = rng.uniform(3.0, 30.0)
        tmap = TimeMap([Cut(0.0, clip_len)])
        count = rng.randint(1, 12)
        starts = sorted(rng.uniform(0.0, clip_len - 0.1) for _ in range(count))
        sentences = [
            _sentence(f"s{i}", st, min(clip_len, st + rng.uniform(0.2, 3.0)), audio=f"s{i}.wav", duration=rng.uniform(0.2, 8.0))
            for i, st in enumerate(starts)
        ]
        placed = place(sentences, tmap)
        for prev, cur in zip(placed, placed[1:], strict=False):
            assert cur.start >= prev.start + prev.length - 1e-9
            assert cur.start >= prev.start + prev.length + GAP - 1e-9
            assert 1.0 <= cur.speed <= MAX_SPEED


def test_needs_shortening():
    assert needs_shortening(_sentence("a", 0, 3, audio="a.wav", duration=3.2), 3.0) is False
    assert needs_shortening(_sentence("a", 0, 3, audio="a.wav", duration=3.6), 3.0) is True
    assert needs_shortening(_sentence("a", 0, 3, audio="a.wav", duration=3.6, edited=True), 3.0) is False
    assert (
        needs_shortening(_sentence("a", 0, 3, audio="a.wav", duration=3.6, shortened=MAX_SHORTENED), 3.0) is False
    )


def test_max_chars():
    assert max_chars(_sentence("a", 0, 3, text="x" * 60), 3.0) == 45
    assert max_chars(_sentence("a", 0, 3, text="x" * 60, audio="a.wav", duration=4.0), 3.0) == 49


def test_translated_captions_with_dub_scales_word_times_and_groups():
    words = [
        CaptionWord(0.0, 0.5, "Um"),
        CaptionWord(0.5, 1.0, "dois"),
        CaptionWord(1.0, 1.5, "três"),
        CaptionWord(1.5, 2.0, "quatro"),
    ]
    s = _sentence(
        "a",
        0.0,
        2.0,
        source="One two three four.",
        text="Um dois três quatro",
        audio="a.wav",
        duration=2.0,
        words=words,
    )
    plan = _plan_with_sentences([s], [Cut(0.0, 1.6)], captions=True, audio=True, captions_max_words=2)
    tmap = TimeMap(plan.cuts)
    placed = place([s], tmap)[0]
    assert placed.speed == pytest.approx(2.0 / 1.6)

    caps = translated_captions(plan, tmap)
    assert [[w.text for w in c.words] for c in caps] == [["Um", "dois"], ["três", "quatro"]]
    assert caps[0].words[0].start == pytest.approx(placed.start + 0.0 / placed.speed)
    assert caps[0].words[1].end == pytest.approx(placed.start + 1.0 / placed.speed)
    assert caps[1].words[1].end == pytest.approx(placed.start + 2.0 / placed.speed)


def test_translated_captions_with_dub_without_words_spreads_over_placed_length():
    s = _sentence(
        "a",
        0.0,
        2.0,
        source="One two three.",
        text="Um dois três",
        audio="a.wav",
        duration=3.0,
        words=[],
    )
    plan = _plan_with_sentences([s], [Cut(0.0, 2.5)], captions=True, audio=True, captions_max_words=2)
    tmap = TimeMap(plan.cuts)
    placed = place([s], tmap)[0]

    caps = translated_captions(plan, tmap)
    all_words = [w for c in caps for w in c.words]
    assert [w.text for w in all_words] == ["Um", "dois", "três"]
    assert all_words[0].start == pytest.approx(placed.start)
    assert all_words[-1].end == pytest.approx(placed.start + placed.length)
    assert [[w.text for w in c.words] for c in caps] == [["Um", "dois"], ["três"]]


def test_translated_captions_without_dub_stays_within_sentence():
    s = _sentence(
        "a",
        1.0,
        4.0,
        source="God loves you very much.",
        text="Deus ama você muito",
        audio="",
        duration=0.0,
    )
    plan = _plan_with_sentences([s], [Cut(0.0, 6.0)], captions=True, audio=False, captions_max_words=2)
    tmap = TimeMap(plan.cuts)

    caps = translated_captions(plan, tmap)
    assert [[w.text for w in c.words] for c in caps] == [["Deus", "ama"], ["você", "muito"]]
    assert caps[0].start == pytest.approx(1.0)
    assert caps[-1].end == pytest.approx(4.0)
    # Longer words get more time than shorter words.
    w_ama, w_muito = caps[0].words[1], caps[1].words[1]
    assert (w_muito.end - w_muito.start) > (w_ama.end - w_ama.start)


def test_translated_captions_skips_sentences_without_text():
    s1 = _sentence("a", 0.0, 2.0, source="First sentence.", text="   ", audio="a.wav", duration=1.5)
    s2 = _sentence("b", 2.0, 4.0, source="Second sentence.", text="Segunda frase.", audio="b.wav", duration=1.5)
    plan = _plan_with_sentences([s1, s2], [Cut(0.0, 5.0)], captions=True, audio=True)
    caps = translated_captions(plan, TimeMap(plan.cuts))
    assert [w.text for c in caps for w in c.words] == ["Segunda", "frase."]


def test_translated_captions_source_time_stays_inside_kept_pieces():
    cuts = [Cut(0.0, 2.0), Cut(5.0, 8.0)]
    tmap = TimeMap(cuts)
    s = _sentence(
        "a",
        0.5,
        7.5,
        source="One two three four five six.",
        text="Um dois três quatro cinco seis",
        audio="a.wav",
        duration=4.0,
        words=[
            CaptionWord(0.0, 0.7, "Um"),
            CaptionWord(0.7, 1.4, "dois"),
            CaptionWord(1.4, 2.1, "três"),  # crosses join at output t=2.0
            CaptionWord(2.1, 2.8, "quatro"),
            CaptionWord(2.8, 3.4, "cinco"),
            CaptionWord(3.4, 4.0, "seis"),
        ],
    )
    plan = _plan_with_sentences([s], cuts, captions=True, audio=True, captions_max_words=3)
    caps = translated_captions(plan, tmap, source_time=True)
    assert caps
    for c in caps:
        assert c.end > c.start
        assert any(seg.start - 1e-9 <= c.start and c.end <= seg.end + 1e-9 for seg in tmap.segments)
        for w in c.words:
            assert w.end > w.start
            assert any(seg.start - 1e-9 <= w.start and w.end <= seg.end + 1e-9 for seg in tmap.segments)


def test_sentence_starting_on_frame_aligned_edge_is_not_dropped():
    cuts = [Cut(10.01, 13.0)]
    tmap = TimeMap(cuts, fps=30)
    s = _sentence(
        "edge",
        10.01,
        12.0,
        source="Edge sentence here.",
        text="Frase na borda.",
        audio="edge.wav",
        duration=1.5,
    )
    assert "edge" in slots([s], tmap)
    placed = place([s], tmap)
    assert [p.id for p in placed] == ["edge"]

    plan = _plan_with_sentences([s], cuts, captions=True, audio=True)
    caps = translated_captions(plan, tmap)
    assert [w.text for c in caps for w in c.words] == ["Frase", "na", "borda."]


def test_sentence_spanning_removed_part_uses_first_surviving_moment():
    cuts = [Cut(2.0, 5.0)]
    tmap = TimeMap(cuts)
    s = _sentence(
        "span",
        0.5,
        4.0,
        source="Before and after.",
        text="Antes e depois.",
        audio="span.wav",
        duration=2.0,
    )
    assert slots([s], tmap)["span"][0] == pytest.approx(0.0)
    placed = place([s], tmap)
    assert len(placed) == 1
    assert placed[0].start == pytest.approx(0.0)


def test_plan_captions_delegates_based_on_translation_flags():
    s = _sentence("a", 0.0, 2.0, source="Original text.", text="Texto traduzido.")
    plan = _plan_with_sentences([s], [Cut(0.0, 3.0)], captions=True, audio=False, captions_on=True)
    tmap = TimeMap(plan.cuts)

    translated = plan_captions(plan, tmap)
    assert [w.text for c in translated for w in c.words] == ["Texto", "traduzido."]

    assert plan.translation is not None
    plan.translation.captions = False
    original = plan_captions(plan, tmap)
    assert [w.text for c in original for w in c.words] == ["Original", "text."]

    plan.translation.captions = True
    plan.captions_on = False
    assert plan_captions(plan, tmap) == []
