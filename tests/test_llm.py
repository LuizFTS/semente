import json

import pytest

from engine.ai.clips import CRITERIA, Clip, final_score, split_approved
from engine.ai.llm import (
    EDGES,
    GRADE,
    PUBLISH,
    SPLIT,
    chunk_segments,
    find_clips,
    format_transcript,
    grade_clips,
)
from engine.core.config import Settings


def segments(n, length=10, text="palabra " * 10):
    return [{"start": i * length, "end": (i + 1) * length, "text": text.strip()} for i in range(n)]


def sermon(n):
    """One 10-second sentence per segment."""
    return segments(n, text="uma frase completa da mensagem.")


def answers(default="sim", **by_criterion):
    """An answer to every question; a criterion can have its own three."""
    return {f"{k}{n}": by_criterion.get(k, [default] * 3)[n - 1] for k in CRITERIA for n in (1, 2, 3)}


class FakeBackend:
    """Answers each kind of question from its own list; the last answer repeats."""

    name = "fake"

    def __init__(self, split, grades=(), posts=(), edges=()):
        self.answers = {SPLIT: list(split), GRADE: list(grades)}
        self.answers[EDGES] = list(edges) or ['{"edges": []}']
        self.answers[PUBLISH] = list(posts) or ['{"posts": []}']
        self.prompts = []

    def complete(self, prompt, task):
        self.prompts.append((task, prompt))
        left = self.answers[task]
        answer = left.pop(0) if len(left) > 1 else left[0]
        return answer if isinstance(answer, str) else json.dumps({task.name: answer})

    def asked(self, task):
        return [p for t, p in self.prompts if t is task]


def choose(backend, segs, **settings):
    return grade_clips(segs, Settings(backend="openai", use_cache=False, **settings), duration=segs[-1]["end"], backend=backend, log=lambda *_: None)


def test_format_transcript():
    assert format_transcript([{"start": 1, "end": 2.25, "text": " hola "}]) == "[1.0-2.2] hola"


def test_chunk_segments_fits_and_overlaps():
    segs = segments(60)
    chunks = chunk_segments(segs, max_chars=1000, overlap_seconds=30)
    assert len(chunks) > 1
    for chunk in chunks:
        assert sum(len(s["text"]) + 20 for s in chunk) <= 1000
    assert chunks[0][-1] is segs[len(chunks[0]) - 1]
    # The next chunk starts within the overlap window and everything is covered.
    assert chunks[1][0]["start"] >= chunks[0][-1]["end"] - 30
    assert chunks[1][0]["start"] < chunks[0][-1]["end"]
    assert chunks[-1][-1] is segs[-1]


def test_chunk_segments_single_chunk():
    segs = segments(5)
    assert chunk_segments(segs, max_chars=10_000) == [segs]


def test_only_clips_that_reach_the_minimum_score_are_suggested():
    backend = FakeBackend(
        [[{"first": 1, "last": 4, "title": "a"}, {"first": 6, "last": 9, "title": "b"}, {"first": 11, "last": 14, "title": "c"}]],
        [
            [{"id": 1, "strong": "gancho", "weak": "nada", **answers(clarity=["sim", "sim", "quase"])}],
            [{"id": 1, "strong": "", "weak": "", **answers("quase")}],
            [{"id": 1, "strong": "", "weak": "não conclui", **answers(complete=["sim", "sim", "nao"])}],
        ],
        [[{"id": 1, "title": "Título", "description": "Descrição", "hashtags": ["fe"]}]],
    )
    chosen, others = choose(backend, sermon(20))
    assert [(c.start, c.end, c.title, c.score, c.hashtags) for c in chosen] == [(0, 40, "Título", 9.9, ["#fe"])]
    # "c" has a high average but doesn't conclude.
    assert [(c.title, c.score) for c in others] == [("c", 9.2), ("b", 7.5)]
    assert chosen[0].criteria["clarity"] == 9.2 and chosen[0].reason == "Forte: gancho. Fraco: nada."
    # Titles and descriptions are only written for what is suggested.
    assert backend.asked(PUBLISH)[0].count("<trecho ") == 1


def test_almost_good_clips_are_graded_again_with_better_edges():
    backend = FakeBackend(
        [[{"first": 5, "last": 9, "title": "a"}]],
        [[{"id": 1, "weak": "começo", **answers(hook=["nao", "quase", "sim"])}], [{"id": 1, **answers()}]],
        edges=[[{"id": 1, "first": 4, "last": 9}]],
    )
    chosen, others = choose(backend, sermon(20))
    assert [(c.start, c.end, c.score, c.title) for c in chosen] == [(30, 90, 10, "a")] and others == []
    asked = backend.asked(EDGES)[0]
    assert "* [5 | 0:40]" in asked and "  [4 | 0:30]" in asked and "Fraco: começo" in asked


def test_minimum_score_and_count_change_what_is_suggested():
    split = [[{"first": 1, "last": 4}, {"first": 6, "last": 9}]]
    grades = [[{"id": 1, **answers("pouco")}], [{"id": 1, **answers("quase")}]]
    assert choose(FakeBackend(split, grades), sermon(20))[0] == []
    assert [c.score for c in choose(FakeBackend(split, grades), sermon(20), min_score=3)[0]] == [7.5, 3.5]
    assert [c.score for c in choose(FakeBackend(split, grades), sermon(20), count=1)[0]] == [7.5]


def test_durations_are_fixed_without_cutting_sentences():
    backend = FakeBackend([[{"first": 1, "last": 1}, {"first": 5, "last": 16}]], [[{"id": 1, **answers()}]])
    chosen, others = choose(backend, sermon(20), min_seconds=30, max_seconds=60)
    found = chosen + others
    assert len(found) == 3  # the long one is graded by its opening and by its conclusion
    assert all(30 <= c.duration <= 60 and c.start % 10 == 0 and c.end % 10 == 0 for c in found)
    assert {40, 100} <= {c.start for c in found} and 160 in {c.end for c in found}


def test_invalid_answers_are_asked_again():
    grades = [[{"id": 1, **answers()}]]
    backend = FakeBackend(["no sé", [{"first": 1, "last": 4}]], grades)
    assert len(choose(backend, sermon(10))[0]) == 1
    assert "não era válida" in backend.asked(SPLIT)[1]
    assert choose(FakeBackend(["nada"]), sermon(10)) == ([], [])


def test_clips_without_every_grade_do_not_get_a_made_up_score():
    split = [[{"first": 1, "last": 4}, {"first": 99, "last": 120}, {"first": "x", "last": 2}]]
    with pytest.raises(RuntimeError, match="notas"):
        choose(FakeBackend(split, [[{"id": 1, "hook1": "sim"}, {"id": 7, **answers()}]]), sermon(10))


def test_long_transcripts_report_progress_and_are_read_to_the_end():
    steps = []
    backend = FakeBackend([[]])
    segs = sermon(100)
    find_clips(segs, Settings(chunk_chars=1000, use_cache=False), backend=backend, log=lambda *_: None, progress=lambda pct, text: steps.append((pct, text)))
    total = int(steps[0][1].split()[-1])
    assert total > 3 and len(steps) == total and steps[0][0] == 0 and steps[-1][0] < 40
    assert "[1 | 0:00]" in backend.prompts[0][1] and "[100 | 16:30]" in backend.prompts[-1][1]


def test_grades_come_from_the_cache_when_only_the_minimum_changes(tmp_path, monkeypatch):
    import engine.ai.llm as llm

    grades = [[{"id": 1, **answers("quase")}]]
    backend = FakeBackend([[{"first": 1, "last": 4}]], grades, [[{"id": 1, "title": "t", "description": "d", "hashtags": []}]])
    monkeypatch.setattr(llm, "make_backend", lambda _s: backend)
    for minimum, expected in ((8.5, 0), (7, 1), (7, 1)):
        chosen = find_clips(sermon(10), Settings(backend="openai", cache_dir=tmp_path, min_score=minimum), log=lambda *_: None)
        assert len(chosen) == expected
    assert [t.name for t, _ in backend.prompts] == ["clips", "grades", "edges", "posts"]


def test_final_score_ignores_what_was_not_graded():
    assert final_score(dict.fromkeys(CRITERIA, 9)) == 9 and final_score({"hook": 10, "complete": 8}) == 9 and final_score({}) == 0


def test_others_never_repeat_what_was_suggested():
    clips = [Clip(0, 40, score=9), Clip(20, 60, score=8), Clip(60, 90, score=7), Clip(70, 100, score=6)]
    approved, others = split_approved(clips, 8.5)
    assert [c.start for c in approved] == [0] and [c.start for c in others] == [60]
