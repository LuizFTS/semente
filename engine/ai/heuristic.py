"""Pick clips without any AI: complete sentences, scored by how well they open, flow and close.

Everything comes from the transcript (words, punctuation and pauses). It won't understand the
message like a language model does, but it runs offline, instantly, and never cuts a sentence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from engine.ai.clips import Clip, final_score, select_best
from engine.render.captions import Word, segment_words

_END = re.compile(r"[.!?…]+[\"'”’)]*$")
_PAUSE = 0.9

# Openings that depend on what was said before make weak hooks.
_WEAK_START = frozenset(
    "e mas então porque aí daí né pois portanto também ou nem que and but so because y pero entonces porque o".split()
)
_HOOK_START = frozenset(
    "você vocês sabe imagine imagina quantos quantas quem qual como quando nunca jamais ninguém todo toda "
    "se não existe deus jesus hoje olha preste you imagine who why how never tú imagina quién nunca".split()
)
_STRONG = frozenset(
    "deus jesus cristo senhor espírito fé amor graça vida morte perdão pecado cruz salvação esperança verdade "
    "palavra bíblia coração família filho filhos pai mãe medo dor paz alegria propósito milagre oração eterno "
    "nunca sempre impossível decisão mudança god faith love grace life hope truth heart dios fe vida verdad".split()
)


@dataclass
class Sentence:
    words: list[Word]

    @property
    def start(self) -> float:
        return self.words[0].start

    @property
    def end(self) -> float:
        return self.words[-1].end

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def closed(self) -> bool:
        return bool(_END.search(self.words[-1].text))


def split_sentences(segments: list[dict]) -> list[Sentence]:
    """Sentences by final punctuation, or by a long pause when the transcript has none."""
    out: list[Sentence] = []
    current: list[Word] = []
    for word in (w for seg in segments for w in segment_words(seg)):
        if current and word.start - current[-1].end > _PAUSE:
            out.append(Sentence(current))
            current = []
        current.append(word)
        if _END.search(word.text):
            out.append(Sentence(current))
            current = []
    if current:
        out.append(Sentence(current))
    return out


def _tokens(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+", text.lower())


def _grade(window: list[Sentence], before: float, after: float) -> tuple[dict[str, float], list[str]]:
    """Grades from 0 to 10 for what can be measured without understanding the text."""
    first, last = window[0], window[-1]
    duration = last.end - first.start
    opening = _tokens(first.text)
    words = [t for s in window for t in _tokens(s.text)]
    reasons = []

    hook = 4.0
    if first.text.rstrip().endswith("?") and opening[-1:] != ["né"]:
        hook += 3.5
        reasons.append("abre com uma pergunta")
    elif opening and opening[0] in _HOOK_START:
        hook += 2.0
        reasons.append("abertura direta")
    if opening and opening[0] in _WEAK_START:
        hook -= 3.0
    if 3 <= len(opening) <= 14:
        hook += 1.0
    if before >= 0.6:
        hook += 1.0

    complete = 7.0 if last.closed else 3.0
    if before >= 0.6:
        complete += 1.0
        reasons.append("começa depois de uma pausa")
    if last.closed:
        reasons.append("termina com a frase completa")
    if after >= 0.6:
        complete += 1.0
    if opening and opening[0] in _WEAK_START:
        complete -= 2.0

    strong = sum(1 for t in words if t in _STRONG) / max(1, len(words))
    if strong >= 0.05:
        reasons.append("palavras de peso")
    spoken = sum(w.end - w.start for s in window for w in s.words) / max(0.1, duration)
    if spoken >= 0.85:
        reasons.append("fala contínua")
    grades = {"hook": hook, "complete": complete, "message": 4.5 + strong * 50, "clarity": spoken * 9.5}
    return {k: round(min(10.0, max(0.0, v)), 1) for k, v in grades.items()}, reasons


def _rank(grades: dict[str, float], duration: float, target: float) -> float:
    return final_score(grades) - abs(duration - target) / max(1.0, target) * 0.8


def fit_duration(clip: Clip, sentences: list[Sentence], min_seconds: float, max_seconds: float) -> bool:
    """Move the end to the best sentence ending within the limits, keeping the opening.

    Small models pick good moments but miscount seconds. Returns False when no ending fits.
    """
    i = next((i for i, s in enumerate(sentences) if s.start >= clip.start - 0.5), None)
    if i is None or clip.end <= clip.start or sentences[i].start >= clip.end:
        return False
    best: tuple[float, float] | None = None
    for j in range(i, len(sentences)):
        duration = sentences[j].end - clip.start
        if duration > max_seconds:
            break
        if duration < min_seconds:
            continue
        after = sentences[j + 1].start - sentences[j].end if j + 1 < len(sentences) else 2.0
        score = _rank(_grade(sentences[i : j + 1], 0.0, after)[0], duration, (min_seconds + max_seconds) / 2)
        if best is None or score > best[0]:
            best = score, sentences[j].end
    if best is None:
        return False
    clip.end = best[1]
    return True


def pick_clips(segments: list[dict], count: int | None, min_seconds: float, max_seconds: float) -> list[Clip]:
    """Non-overlapping clips made of whole sentences, graded, best first. ``count``: only that many."""
    sentences = split_sentences(segments)
    target = (min_seconds + max_seconds) / 2
    found: list[Clip] = []
    for i, first in enumerate(sentences):
        best: Clip | None = None
        best_rank = 0.0
        before = first.start - sentences[i - 1].end if i else 2.0
        for j in range(i, len(sentences)):
            duration = sentences[j].end - first.start
            if duration > max_seconds:
                break
            if duration < min_seconds:
                continue
            after = sentences[j + 1].start - sentences[j].end if j + 1 < len(sentences) else 2.0
            grades, reasons = _grade(sentences[i : j + 1], before, after)
            rank = _rank(grades, duration, target)
            if best is None or rank > best_rank:
                best_rank = rank
                best = Clip(first.start, sentences[j].end, title=_title(first.text), score=final_score(grades), criteria=grades)
                best.reason = "Escolhido sem IA: " + ", ".join(reasons or ["frases completas"]) + "."
        if best is not None:
            found.append(best)
    return select_best(found, count)


def _title(text: str, limit: int = 60) -> str:
    text = text.strip().rstrip(".,;:")
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(".,;:") + "…"
    return text[:1].upper() + text[1:]
