"""Captions that follow the voice: words aligned to the sound, short blocks, one line."""

import subprocess

import pytest

from engine.core.config import Settings, SubtitleStyle
from engine.edit.plan import CaptionBlock, CaptionWord, Cut, EditPlan
from engine.edit.planner import build_blocks, regroup_if_needed
from engine.media.align import align_words, ensure_aligned
from engine.render.ass import line_fits
from engine.render.captions import Word, group_words


def texts(groups):
    return [" ".join(w.text for w in g) for g in groups]


def spaced(step, *words):
    return [Word(i * step, (i + 1) * step, w) for i, w in enumerate(words)]


def test_a_block_never_lasts_longer_than_a_second_and_a_half():
    groups = group_words(spaced(0.5, "a", "b", "c", "d", "e"), max_words=5)
    assert texts(groups) == ["a b c", "d e"]


def test_a_single_long_word_still_gets_its_block():
    assert texts(group_words([Word(0, 3, "aleluia"), Word(3, 3.2, "irmãos")], 5)) == ["aleluia", "irmãos"]


def test_a_short_pause_starts_a_new_block():
    words = [Word(0, 0.3, "a"), Word(0.5, 0.8, "b"), Word(1.15, 1.4, "c")]
    assert texts(group_words(words, 5)) == ["a b", "c"]


def test_a_block_that_does_not_fit_in_one_line_is_split():
    fits = line_fits(SubtitleStyle(size=0.09, uppercase=True), (1080, 1920))
    assert fits(["a", "fé"]) and not fits(["misericórdia", "abundantemente"])
    words = spaced(0.4, "misericórdia", "abundantemente", "a", "fé")
    groups = group_words(words, 5, fits=fits)
    assert texts(groups)[0] == "misericórdia"
    assert all(len(g) == 1 or fits([w.text for w in g]) for g in groups)


def test_a_word_too_quick_to_read_alone_joins_a_neighbour():
    one_word = lambda words: len(words) == 1  # noqa: E731
    words = [Word(0, 0.5, "igreja"), Word(0.5, 0.62, "na"), Word(0.62, 1.1, "universidade")]
    assert texts(group_words(words, 5, fits=one_word)) == ["igreja", "na universidade"]
    end = [Word(0, 0.5, "igreja"), Word(0.5, 0.62, "é."), Word(0.62, 1.1, "Deus")]
    assert texts(group_words(end, 5, fits=one_word)) == ["igreja é.", "Deus"]  # never across sentences
    assert texts(group_words(words, 1)) == ["igreja", "na", "universidade"]  # the number of words is a limit


def test_a_word_marked_before_the_voice_moves_to_it():
    words = [Word(0, 1.0, "então"), Word(1.0, 2.2, "Jesus")]
    fixed = align_words(words, [(1.0, 1.9)])
    assert fixed[0] == words[0]
    assert fixed[1].start == pytest.approx(1.9, abs=0.06) and fixed[1].end == 2.2


def test_a_word_stretched_over_the_pause_after_it_shrinks():
    fixed = align_words([Word(0, 2.0, "amém"), Word(2.0, 2.4, "e")], [(0.6, 2.0)])
    assert fixed[0].start == 0 and fixed[0].end == pytest.approx(0.6, abs=0.12)
    assert fixed[1].start == 2.0


def test_words_with_sound_on_both_sides_or_fully_silent_are_left_alone():
    words = [Word(0, 2.0, "a-há"), Word(3, 3.4, "sussurro")]
    assert align_words(words, [(0.8, 1.2), (2.9, 3.6)]) == words


@pytest.fixture
def late_voice(tmp_path):
    path = tmp_path / "late.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=440:d=6:r=16000"]
        + ["-af", "volume=0:enable='between(t,2,3.2)'", str(path)],
        check=True,
    )
    return path


def test_the_whole_transcript_is_aligned_once(late_voice):
    words = [("um", 0.0, 2.0), ("dois", 2.0, 4.0)]
    transcript = {
        "segments": [{"start": 0.0, "end": 4.0, "text": "um dois", "words": [{"word": w, "start": a, "end": b} for w, a, b in words]}]
    }
    assert ensure_aligned(transcript, late_voice) is True
    first, second = transcript["segments"][0]["words"]
    assert first["end"] == 2.0 and second["start"] == pytest.approx(3.2, abs=0.08)
    assert ensure_aligned(transcript, late_voice) is False


def test_alignment_problems_never_lose_the_transcript(tmp_path):
    transcript = {"segments": [{"start": 0, "end": 1, "text": "oi", "words": [{"word": "oi", "start": 0, "end": 1}]}]}
    assert ensure_aligned(transcript, tmp_path / "missing.mp4") is False
    assert transcript["segments"][0]["words"][0]["end"] == 1


def plan_with(words, **extra):
    return EditPlan(cuts=[Cut(0, 9)], captions=[CaptionBlock([CaptionWord(w.start, w.end, w.text) for w in words])], **extra)


def test_old_plans_are_regrouped_once_and_hand_made_blocks_are_kept():
    settings = Settings()
    words = spaced(1.0, "um", "dois", "três")
    plan = plan_with(words)
    assert regroup_if_needed(plan, settings) is True and len(plan.captions) == 3
    assert regroup_if_needed(plan, settings) is False
    assert EditPlan.from_dict(plan.to_dict()).captions_fit == plan.captions_fit

    by_hand = plan_with(words, captions_edited=True)
    assert regroup_if_needed(by_hand, settings) is False and len(by_hand.captions) == 1
    settings.subtitles.max_words = 1
    assert regroup_if_needed(by_hand, settings) is True and len(by_hand.captions) == 3


def test_bigger_letters_regroup_untouched_captions():
    settings = Settings()
    settings.subtitles.size = 0.04
    plan = plan_with(spaced(0.4, "misericórdia", "abundante"))
    regroup_if_needed(plan, settings)
    assert len(plan.captions) == 1
    settings.subtitles.size = 0.1
    assert regroup_if_needed(plan, settings) and len(plan.captions) == 2


def test_build_blocks_respects_the_line(segments):
    blocks = build_blocks(segments, 0.5, 4.0, 5, fits=lambda words: len(words) < 2)
    assert all(len(b.words) == 1 for b in blocks)
