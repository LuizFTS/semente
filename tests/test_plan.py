import json

import pytest

from engine.edit.plan import (
    CaptionBlock,
    CaptionWord,
    Cut,
    EditPlan,
    Framing,
    Keyframe,
    Sentence,
    TimeMap,
    Translation,
    frame_position,
    normalize_cuts,
    plan_captions,
    regroup,
    remove_pauses,
    remove_range,
)
from engine.edit.planner import build_blocks


def pairs(cuts):
    return [(c.start, c.end) for c in cuts]


def block(*words):
    return CaptionBlock([CaptionWord(a, b, t) for t, a, b in words])


def test_plan_survives_json_round_trip():
    plan = EditPlan(
        cuts=[Cut(1, 2), Cut(3, 4)],
        framing=Framing(keyframes=[Keyframe(1.0, 0.4), Keyframe(2.0, 0.6, origin="manual")]),
        captions=[block(("oi", 1.0, 1.4))],
    )
    assert EditPlan.from_dict(json.loads(json.dumps(plan.to_dict()))).to_dict() == plan.to_dict()


def test_plan_tolerates_bad_values_but_not_an_empty_clip():
    plan = EditPlan.from_dict(
        {
            "cuts": [{"start": 1, "end": 5}, {"start": 4, "end": 6}, {"start": 9, "end": 8}],
            "framing": {"zoom": 99, "x": "nan", "keyframes": [{"t": 3, "x": 2}, {"t": 1, "x": None}]},
            "captions": [{"words": [{"t0": 2, "t1": 1, "text": "x"}]}, {"words": [{"t0": 1, "t1": 2, "text": "ok"}]}],
        }
    )
    assert pairs(plan.cuts) == [(1, 6)]
    assert plan.framing.zoom == 3.0 and plan.framing.x == 0.5
    assert [(k.t, k.x) for k in plan.framing.keyframes] == [(1, 0.5), (3, 1.0)]
    assert [b.words[0].text for b in plan.captions] == ["ok"]
    with pytest.raises(ValueError, match="vazio"):
        EditPlan.from_dict({"cuts": []})
    with pytest.raises(ValueError, match="mais nova"):
        EditPlan.from_dict({"version": 99, "cuts": [{"start": 0, "end": 1}]})


def test_normalize_and_remove_range():
    assert pairs(normalize_cuts([Cut(5, 9), Cut(0, 3), Cut(3.0002, 4)], duration=8)) == [(0, 4), (5, 8)]
    assert pairs(remove_range([Cut(0, 10)], 4, 6)) == [(0, 4), (6, 10)]
    assert pairs(remove_range([Cut(0, 4), Cut(6, 10)], 3, 7)) == [(0, 3), (7, 10)]
    assert pairs(remove_range([Cut(0, 10)], -1, 11)) == [(0, 10)]  # never leaves an empty clip


def test_a_few_milliseconds_can_be_removed():
    cuts = normalize_cuts(remove_range([Cut(0, 10)], 4.0, 4.005))
    assert pairs(cuts) == [(0, 4.0), (4.005, 10)]
    assert TimeMap(cuts).duration == pytest.approx(9.995)


def test_frames_follow_the_exact_times_without_drifting():
    cuts = [Cut(i + 0.003, i + 0.514) for i in range(40)] + [Cut(50.0, 50.01)]
    tmap = TimeMap(cuts)
    pieces = tmap.frames(30)
    shown = 0
    for seg, (video, count) in zip(tmap.segments, pieces, strict=True):
        assert abs(shown / 30 - seg.out) <= 0.5 / 30 + 1e-9  # the join is the nearest frame
        assert abs((video.start - seg.start) - (video.out - seg.out)) <= 0.5 / 30 + 1e-9  # in sync with the sound
        shown += count
    assert shown == round(tmap.duration * 30)


def test_time_map_skips_removed_parts():
    tmap = TimeMap([Cut(1.003, 2.009), Cut(5.0, 6.0)])
    assert tmap.duration == pytest.approx(2.006)
    assert tmap.to_output(3.0) is None
    assert tmap.to_output(5.5) == pytest.approx(tmap.segments[1].out + 0.5)


def test_frame_position_interpolates_and_holds():
    follow = Framing(keyframes=[Keyframe(1, 0.2), Keyframe(3, 0.6)])
    assert [round(frame_position(follow, t)[0], 3) for t in (0, 1, 2, 3, 9)] == [0.2, 0.2, 0.4, 0.6, 0.6]
    assert frame_position(Framing(mode="fixed", x=0.7, keyframes=follow.keyframes), 2)[0] == 0.7


def test_captions_follow_the_cuts():
    blocks = [block(("um", 1.0, 1.4), ("dois", 1.4, 1.8)), block(("três", 3.0, 3.5)), block(("fim", 5.0, 5.5))]
    plan = EditPlan(cuts=[Cut(1, 2), Cut(4, 6)], captions=blocks)
    out = plan_captions(plan, TimeMap(plan.cuts))
    assert [[w.text for w in c.words] for c in out] == [["um", "dois"], ["fim"]]
    assert out[1].start == pytest.approx(2.0)  # 1 s of the first cut + 1 s inside the second
    in_source = plan_captions(plan, TimeMap(plan.cuts), source_time=True)
    assert in_source[1].start == pytest.approx(5.0)
    blocks[0].hidden = True
    assert len(plan_captions(plan, TimeMap(plan.cuts))) == 1
    plan.captions_on = False
    assert plan_captions(plan, TimeMap(plan.cuts)) == []


def test_word_slivers_at_the_edges_are_dropped():
    plan = EditPlan(cuts=[Cut(1.38, 3)], captions=[block(("resto", 1.0, 1.4), ("bom", 1.4, 1.8))])
    assert [w.text for c in plan_captions(plan, TimeMap(plan.cuts)) for w in c.words] == ["bom"]


def test_regroup_keeps_text_corrections_and_hidden_blocks():
    plan = EditPlan(
        cuts=[Cut(0, 9)],
        captions=[block(("Corrigido", 0, 1), ("à", 1, 2)), block(("mão", 2, 3)), block(("oculto", 4, 5))],
    )
    plan.captions[2].hidden = True
    regroup(plan, 1)
    assert [[w.text for w in b.words] for b in plan.captions] == [["Corrigido"], ["à"], ["mão"], ["oculto"]]
    assert plan.captions[-1].hidden and plan.captions_max_words == 1


def test_remove_pauses_leaves_some_air():
    plan = EditPlan(cuts=[Cut(0, 10)])
    # The first is at the very start, the last at the very end: neither leaves a sliver behind.
    assert remove_pauses(plan, [(0, 0.8), (2, 4), (8, 10)]) == 3
    assert pairs(plan.cuts) == [
        (pytest.approx(0.7), pytest.approx(2.15)),
        (pytest.approx(3.9), pytest.approx(8.5)),
    ]


def test_the_air_left_on_purpose_at_the_end_stays():
    plan = EditPlan(cuts=[Cut(0, 6)])
    assert remove_pauses(plan, [(5.45, 6)]) == 0
    assert pairs(plan.cuts) == [(0, 6)]


def test_build_blocks_restarts_grouping_at_the_clip_start(segments):
    blocks = build_blocks(segments, 0.9, 4.0, max_words=2)
    assert [[w.text for w in b.words] for b in blocks] == [["Você"], ["tem", "fé?"], ["Então", "ande."]]


def test_translation_survives_json_round_trip():
    translation = Translation(
        language="es",
        captions=True,
        audio=True,
        engine="gemini",
        voice="Kore",
        original_db=-12.0,
        sentences=[
            Sentence(
                id="s1000",
                start=1.0,
                end=2.5,
                source="God is love.",
                text="Dios es amor.",
                translated_from="God is love.",
                edited=True,
                shortened=1,
                audio="s1000.wav",
                duration=1.4,
                words=[CaptionWord(0.0, 0.4, "Dios"), CaptionWord(0.4, 0.7, "es"), CaptionWord(0.7, 1.4, "amor.")],
            )
        ],
        title="Dios es amor",
        description="Un mensaje corto.",
        hashtags=["#fe", "#amor"],
    )
    plan = EditPlan(cuts=[Cut(1, 3)], translation=translation)
    restored = EditPlan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert restored.to_dict() == plan.to_dict()
    assert restored.translation is not None
    assert restored.translation.active is True


def test_plan_without_translation_loads_as_none():
    plan = EditPlan.from_dict({"cuts": [{"start": 0, "end": 2}]})
    assert plan.translation is None


def test_translation_sanitizes_language_and_original_db():
    low = EditPlan.from_dict(
        {
            "cuts": [{"start": 0, "end": 2}],
            "translation": {"language": "zz", "original_db": -80},
        }
    )
    assert low.translation is not None
    assert low.translation.language == "pt-BR"
    assert low.translation.original_db == -40.0
    assert low.translation.active is False

    high = EditPlan.from_dict(
        {
            "cuts": [{"start": 0, "end": 2}],
            "translation": {"language": "fr", "original_db": 10},
        }
    )
    assert high.translation is not None
    assert high.translation.language == "fr"
    assert high.translation.original_db == 0.0

    muted = EditPlan.from_dict(
        {
            "cuts": [{"start": 0, "end": 2}],
            "translation": {"original_db": None},
        }
    )
    assert muted.translation is not None
    assert muted.translation.original_db is None
