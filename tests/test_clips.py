import pytest

from engine.ai.clips import Clip, extract_json, parse_hashtags, select_best, strip_thinking, validate_clip


@pytest.mark.parametrize(
    "text",
    [
        '{"clips": [{"first": 1}]}',
        'Aquí va:\n```json\n{"clips": [{"first": 1}]}\n```',
        'Claro, aquí tienes: {"clips": [{"first": 1}]} ¡Suerte!',
    ],
)
def test_json_is_found_in_any_answer(text):
    assert extract_json(text) == {"clips": [{"first": 1}]}


def test_answers_without_json():
    assert extract_json("no idea") is None and extract_json("") is None


def test_hashtags_as_text_or_list():
    assert parse_hashtags("fe, #vida") == parse_hashtags(["fe", "#vida"]) == ["#fe", "#vida"] and parse_hashtags(None) == []


def test_strip_thinking_variants():
    assert strip_thinking("<think>a</think>ok") == "ok"
    assert strip_thinking("<THINKING>\nx\n</THINKING>\nok") == "ok"
    assert strip_thinking("reasoning without opener</think>ok") == "ok"
    assert strip_thinking(None) == ""


def test_validate_ok():
    assert validate_clip(Clip(10, 45), 600, 30, 60) == []


@pytest.mark.parametrize(
    ("clip", "fragment"),
    [
        (Clip(50, 40), "não é posterior ao início"),
        (Clip(-1, 40), "negativo"),
        (Clip(700, 740), "após o fim"),
        (Clip(580, 640), "após o fim"),
        (Clip(10, 15), "dura 5.0s"),
        (Clip(10, 200), "dura 190.0s"),
    ],
)
def test_validate_problems(clip, fragment):
    problems = validate_clip(clip, 600, 30, 60)
    assert any(fragment in p for p in problems), problems


def test_validate_clamps_end_rounding():
    clip = Clip(560, 601.5)
    assert validate_clip(clip, 600, 30, 60) == []
    assert clip.end == 600


def test_select_best_by_score_without_overlaps():
    a, b, c, d = Clip(0, 40, score=5), Clip(30, 70, score=9), Clip(100, 140, score=7), Clip(200, 240)
    assert select_best([a, b, c, d], 3) == [b, c, d]
    assert select_best([a, b, c, d], 1) == [b]


def test_select_best_keeps_order_without_scores():
    a, b = Clip(100, 140), Clip(0, 40)
    assert select_best([a, b], 2) == [a, b]


def test_hashtags_fill_up_to_500_characters_without_repeating():
    from engine.ai.clips import fit_hashtags, join_hashtags

    many = ["#Fé", "#fé", "#fe"] + [f"#palavra{i}" for i in range(80)]
    fitted = fit_hashtags(many)
    text = join_hashtags(fitted)
    assert text.startswith("#Fé, #fe, #palavra0, ") and 480 < len(text) <= 500
    assert fit_hashtags(["#" + "x" * 499 + "y", "#fe"]) == ["#fe"]  # one that is too long doesn't block the rest
    assert fit_hashtags(["graça de Deus"]) == ["#graçadeDeus"]


def test_hashtags_from_the_ai_come_as_text_or_as_a_list():
    from engine.ai.clips import read_hashtags

    assert read_hashtags("graça de Deus,fe, #Fe") == ["#graçadeDeus", "#fe"]
    assert read_hashtags(["#a1", "b2"]) == ["#a1", "#b2"] and read_hashtags("fe vida") == ["#fe", "#vida"]
    assert read_hashtags(None) == []


def test_hashtags_separated_by_commas_are_read_back():
    from engine.ai.clips import join_hashtags

    assert parse_hashtags("#fe, #vida eterna,,graça") == ["#fe", "#vida", "#eterna", "#graça"]
    assert join_hashtags(["#fe", "#vida"]) == "#fe, #vida"
