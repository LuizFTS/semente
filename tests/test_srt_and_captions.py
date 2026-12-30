import pytest

from engine.media.srt import parse_srt
from engine.render.captions import approximate_words, build_captions

SRT = (
    "1\r\n00:00:00,000 --> 00:00:03,600\r\nHola mundo\r\n\r\n"
    "2\n00:01:02,500 --> 00:01:05,000\nlinea uno\nlinea dos\n\n"
    "3\nbad block\n\n"
    "4\n00:01:06.000 --> 00:01:07.000\n\n"
)


def test_parse_srt():
    assert parse_srt(SRT) == [
        {"start": 0.0, "end": 3.6, "text": "Hola mundo"},
        {"start": 62.5, "end": 65.0, "text": "linea uno linea dos"},
    ]


def test_parse_srt_empty():
    assert parse_srt("") == []
    assert parse_srt(None) == []


def test_approximate_words_cover_the_segment():
    words = approximate_words({"start": 10, "end": 12, "text": "a bbb"})
    assert [w.text for w in words] == ["a", "bbb"]
    assert words[0].start == 10 and words[-1].end == 12
    assert words[0].end == pytest.approx(10 + 2 * 2 / 6)  # "a " is 2 of 6 characters of 2 s


def _seg(start, end, *words):
    step = (end - start) / len(words)
    return {
        "start": start,
        "end": end,
        "text": " ".join(words),
        "words": [
            {"word": w, "start": start + i * step, "end": start + (i + 1) * step} for i, w in enumerate(words)
        ],
    }


def test_build_captions_groups_and_offsets():
    segments = [_seg(100, 104, "uno", "dos", "tres", "cuatro"), _seg(104, 106, "cinco.", "seis")]
    caps = build_captions(segments, clip_start=100, clip_end=106, max_words=3)
    assert [[w.text for w in c.words] for c in caps] == [
        ["uno", "dos", "tres"],
        ["cuatro", "cinco."],
        ["seis"],
    ]
    assert caps[0].start == 0 and caps[-1].end == pytest.approx(6)


def test_build_captions_breaks_on_pauses_and_clips_to_range():
    segments = [_seg(0, 2, "a", "b"), _seg(5, 7, "c", "d"), _seg(50, 52, "fuera")]
    caps = build_captions(segments, clip_start=1, clip_end=7, max_words=5)
    assert [[w.text for w in c.words] for c in caps] == [["b"], ["c", "d"]]
    assert caps[0].start == 0  # "b" starts at 1s in the source = 0s in the clip


def test_build_captions_without_word_timestamps():
    caps = build_captions([{"start": 0, "end": 3, "text": "una frase sin palabras"}], 0, 3, max_words=2)
    assert [len(c.words) for c in caps] == [2, 2]


def test_build_ass_disables_dynamic_rewrap_and_keeps_layout_stable():
    from engine.core.config import SubtitleStyle
    from engine.render.ass import build_ass

    # Exact phrase from the reported bug frame ("MANDAMENTOS, ENTREGAR PARA").
    segments = [_seg(0, 1.5, "mandamentos,", "entregar", "para")]
    caps = build_captions(segments, clip_start=0, clip_end=1.5, max_words=3)
    ass_text, _ = build_ass(caps, (1080, 1920), SubtitleStyle(animate=True, size=0.06))

    assert "WrapStyle: 2" in ass_text
    dialogues = [line for line in ass_text.splitlines() if line.startswith("Dialogue:")]
    assert len(dialogues) == 3
    # Every frame of the same caption must share the exact same line break count (`\N`).
    assert len({d.count("\\N") for d in dialogues}) == 1
    # Very long words must split explicitly and consistently across all frames.
    long_seg = [_seg(0, 2.0, "extraordinariamente", "incompreensível", "responsabilidade")]
    long_caps = build_captions(long_seg, clip_start=0, clip_end=2.0, max_words=3)
    long_ass, _ = build_ass(long_caps, (1080, 1920), SubtitleStyle(animate=True, size=0.06))
    long_dialogues = [line for line in long_ass.splitlines() if line.startswith("Dialogue:")]
    assert len(long_dialogues) == 3
    assert all("\\N" in d for d in long_dialogues)
    assert len({d.count("\\N") for d in long_dialogues}) == 1


def test_pop_animation_follows_strength_and_duration():
    from engine.core.config import SubtitleStyle, subtitles_from_dict
    from engine.render.ass import build_ass

    caps = build_captions([_seg(0, 2.0, "uma", "palavra")], clip_start=0, clip_end=2.0, max_words=2)

    default, _ = build_ass(caps, (1080, 1920), subtitles_from_dict({}))
    assert r"\fscx112\fscy112\t(0,59,\fscx106\fscy106)\t(59,130,\fscx100\fscy100)" in default

    strong, _ = build_ass(caps, (1080, 1920), subtitles_from_dict({"pop_scale": 1.4, "pop_ms": 300}))
    assert r"\fscx140\fscy140\t(0,138,\fscx120\fscy120)\t(138,300,\fscx100\fscy100)" in strong

    off, _ = build_ass(caps, (1080, 1920), SubtitleStyle(animate=False, pop_scale=1.4))
    assert r"\t(" not in off

    # A word shorter than the animation still settles before the next one.
    quick = build_captions([_seg(0, 0.4, "uma", "palavra")], clip_start=0, clip_end=0.4, max_words=2)
    fast, _ = build_ass(quick, (1080, 1920), SubtitleStyle(pop_ms=600))
    assert ",180," in fast and ",600," not in fast

    wild = subtitles_from_dict({"pop_scale": 9, "pop_ms": 1})
    assert (wild.pop_scale, wild.pop_ms) == (1.5, 40)
