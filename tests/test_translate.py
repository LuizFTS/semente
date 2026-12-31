import json

import pytest

from engine.ai.llm import Task
from engine.ai.translate import Line, shorten_lines, translate_lines, translate_post


class FakeBackend:
    """Answers each call in order; the last answer repeats."""

    name = "fake"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts: list[tuple[Task, str]] = []

    def complete(self, prompt: str, task: Task) -> str:
        self.prompts.append((task, prompt))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, str):
            return answer
        return json.dumps({task.name: answer})


def _sample_lines() -> list[Line]:
    return [
        Line(source="God is good.", max_chars=20),
        Line(source="He never fails us.", max_chars=25),
        Line(source="Trust Him today.", max_chars=18),
    ]


def test_translate_lines_empty_does_not_call_backend():
    backend = FakeBackend([])
    assert translate_lines(backend, [], "pt-BR", log=lambda *_: None) == []
    assert backend.prompts == []


def test_translate_lines_out_of_order_and_prompt_contents():
    lines = _sample_lines()
    backend = FakeBackend(
        [
            {"id": 3, "text": "Confie Nele hoje."},
            {"id": 1, "text": "Deus é bom."},
            {"id": 2, "text": "Ele nunca falha."},
        ]
    )
    result = translate_lines(backend, lines, "pt-BR", log=lambda *_: None)
    assert result == ["Deus é bom.", "Ele nunca falha.", "Confie Nele hoje."]
    assert len(backend.prompts) == 1
    task, prompt = backend.prompts[0]
    assert task.name == "translations"
    assert task.temperature == 0.2
    assert "Português (BR)" in prompt
    for line in lines:
        assert line.source in prompt
        assert str(line.max_chars) in prompt


def test_translate_lines_retries_only_missing_and_includes_context():
    lines = _sample_lines()
    backend = FakeBackend(
        [
            {"id": 1, "text": "Deus é bom."},
            {"id": 3, "text": "Confie Nele hoje."},
        ],
        [
            {"id": 2, "text": "Ele nunca nos falha."},
        ],
    )
    result = translate_lines(backend, lines, "pt-BR", log=lambda *_: None)
    assert result == ["Deus é bom.", "Ele nunca nos falha.", "Confie Nele hoje."]
    assert len(backend.prompts) == 2
    retry_prompt = backend.prompts[1][1]
    assert "God is good." in retry_prompt
    assert "He never fails us." in retry_prompt
    assert "Trust Him today." in retry_prompt
    assert "não traduzir" in retry_prompt


def test_translate_lines_raises_when_still_missing():
    lines = _sample_lines()
    backend = FakeBackend(
        [
            {"id": 1, "text": "Deus é bom."},
            {"id": 3, "text": "Confie Nele hoje."},
        ],
        [],
    )
    with pytest.raises(
        RuntimeError,
        match=r"^A IA não traduziu todas as frases\. Tente de novo ou use outro modelo\.$",
    ):
        translate_lines(backend, lines, "pt-BR", log=lambda *_: None)


def test_translate_lines_handles_awkward_ids_duplicates_and_blanks():
    lines = _sample_lines()
    backend = FakeBackend(
        [
            {"id": "1", "text": "Primeiro."},
            {"id": 1, "text": "Duplicado."},
            {"id": "2", "text": "   "},
            {"id": 0, "text": "Zero."},
            {"id": 99, "text": "Fora."},
            {"id": 1.5, "text": "Decimal."},
            {"id": True, "text": "Booleano."},
            {"id": "3", "text": "Terceiro."},
        ],
        [
            {"id": "2", "text": "Segundo."},
        ],
    )
    result = translate_lines(backend, lines, "es", log=lambda *_: None)
    assert result == ["Primeiro.", "Segundo.", "Terceiro."]
    assert "Espanhol" in backend.prompts[0][1]


def test_shorten_lines_empty_does_not_call_backend():
    backend = FakeBackend([])
    assert shorten_lines(backend, [], "pt-BR", log=lambda *_: None) == []
    assert backend.prompts == []


def test_shorten_lines_returns_empty_when_not_shorter_after_collapsing_spaces():
    lines = [
        Line(source="God is always faithful.", max_chars=15, current="Deus  é   sempre  fiel."),
        Line(source="We trust in Him.", max_chars=12, current="Nós confiamos Nele."),
        Line(source="Pray every day.", max_chars=10, current="Ore todo dia."),
    ]
    backend = FakeBackend(
        [
            # Same length after collapsing spaces -> ""
            {"id": 1, "text": "Deus é sempre fiel."},
            # Strictly shorter -> kept
            {"id": 2, "text": "Confiamos Nele."},
            # Longer -> ""
            {"id": 3, "text": "Ore todos os dias."},
        ]
    )
    result = shorten_lines(backend, lines, "pt-BR", log=lambda *_: None)
    assert result == ["", "Confiamos Nele.", ""]
    task, prompt = backend.prompts[0]
    assert task.name == "translations"
    assert task.temperature == 0.2
    assert "Português (BR)" in prompt


def test_shorten_lines_missing_or_blank_returns_empty():
    lines = [
        Line(source="First sentence.", max_chars=10, current="Primeira frase longa."),
        Line(source="Second sentence.", max_chars=10, current="Segunda frase longa."),
    ]
    backend = FakeBackend([{"id": 1, "text": "   "}])
    assert shorten_lines(backend, lines, "pt-BR", log=lambda *_: None) == ["", ""]


def test_translate_post_translates_and_parses_hashtags():
    backend = FakeBackend(
        [{"title": "God's Grace", "description": "A short message.", "hashtags": ["grace", "#faith"]}]
    )
    title, description, hashtags = translate_post(
        backend,
        "A graça de Deus",
        "Uma mensagem curta.",
        ["#graca", "#fe"],
        "en",
        log=lambda *_: None,
    )
    assert (title, description, hashtags) == ("God's Grace", "A short message.", ["#grace", "#faith"])
    task, prompt = backend.prompts[0]
    assert task.name == "posts"
    assert task.temperature == 0.2
    assert "Inglês" in prompt


def test_translate_post_empty_answer_keeps_originals():
    backend = FakeBackend('{"posts": []}')
    assert translate_post(backend, "Título", "Descrição", ["#fe"], "en", log=lambda *_: None) == (
        "Título",
        "Descrição",
        ["#fe"],
    )


def test_translate_post_invalid_answer_keeps_originals():
    backend = FakeBackend("not json")
    assert translate_post(backend, "Título", "Descrição", ["#fe"], "fr", log=lambda *_: None) == (
        "Título",
        "Descrição",
        ["#fe"],
    )


def test_copied_placeholder_is_not_a_translation():
    backend = FakeBackend('{"translations": [{"id": 1, "text": "..."}]}')
    with pytest.raises(RuntimeError, match="não traduziu todas"):
        translate_lines(backend, [Line("God is love.", 20)], "pt-BR", log=lambda *_: None)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ('Deus é amor." (ou "Deus tem de odiar, porque é amor.', "Deus é amor."),
        ('Deus é amor. (ou "Deus é o amor.")', "Deus é amor."),
        ("Deus (o Pai) é amor.", "Deus é amor."),
        ("Deus é amor (literalmente).", "Deus é amor."),
        ('Ele disse: "Deus é amor."', 'Ele disse: "Deus é amor."'),
    ],
)
def test_alternatives_and_notes_are_cut_from_translations(answer, expected):
    backend = FakeBackend([{"id": 1, "text": answer}])
    lines = [Line("God is love.", 20, current="Uma frase atual bem mais comprida do que todas as outras.")]
    assert translate_lines(backend, lines, "pt-BR", log=lambda *_: None) == [expected]
    assert shorten_lines(backend, lines, "pt-BR", log=lambda *_: None) == [expected]


def test_parentheses_of_the_original_are_kept():
    backend = FakeBackend([{"id": 1, "text": "Deus (o Pai) é amor."}])
    lines = [Line("God (the Father) is love.", 20)]
    assert translate_lines(backend, lines, "pt-BR", log=lambda *_: None) == ["Deus (o Pai) é amor."]


def test_an_answer_that_is_only_a_note_is_asked_again():
    backend = FakeBackend([{"id": 1, "text": "(sem tradução)"}], [{"id": 1, "text": "Deus é amor."}])
    assert translate_lines(backend, [Line("God is love.", 20)], "pt-BR", log=lambda *_: None) == ["Deus é amor."]
