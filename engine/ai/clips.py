"""Clips: how they are graded, checked and chosen, and how to read JSON out of an LLM answer."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

_THINK = re.compile(r"<(think|thinking|reasoning)>.*?</\1>", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


# What a clip is graded on (0 to 10 each) and how much each one counts for the final score.
CRITERIA: dict[str, float] = {
    "hook": 0.25,  # the first seconds make people stay
    "complete": 0.25,  # understood without the rest of the message, and it concludes
    "message": 0.20,  # a clear biblical truth, faithful to the context
    "impact": 0.20,  # touches or helps whoever is listening
    "clarity": 0.10,  # direct speech, without detours
}
# A high average can't hide a serious flaw, like a clip that ends in the middle of the idea.
CRITERION_FLOOR = 7.0


def final_score(criteria: dict[str, float]) -> float:
    """Weighted average of the criteria that were graded."""
    weights = {k: w for k, w in CRITERIA.items() if k in criteria}
    if not weights:
        return 0.0
    return round(sum(criteria[k] * w for k, w in weights.items()) / sum(weights.values()), 1)


@dataclass
class Clip:
    start: float
    end: float
    title: str = ""
    reason: str = ""
    score: float = 0.0
    description: str = ""
    hashtags: list[str] = field(default_factory=list)
    criteria: dict[str, float] = field(default_factory=dict)

    @property
    def duration(self) -> float:
        return self.end - self.start

    def to_dict(self) -> dict:
        return asdict(self)


def strip_thinking(text: str) -> str:
    """Remove ``<think>…</think>`` blocks (and an unclosed leading one) from reasoning models."""
    text = _THINK.sub("", text or "")
    # Some servers cut the opening tag and only leave "...</think>".
    if "</think>" in text.lower():
        text = re.split(r"</think>", text, flags=re.IGNORECASE)[-1]
    return text.strip()


def extract_json(text: str):
    candidates = [m.group(1) for m in _FENCE.finditer(text)] + [text]
    for candidate in candidates:
        candidate = candidate.strip()
        try:
            return json.loads(candidate)
        except ValueError:
            pass
        # First balanced-looking object or array in the text.
        for opener, closer in (("{", "}"), ("[", "]")):
            start, end = candidate.find(opener), candidate.rfind(closer)
            if start != -1 and end > start:
                try:
                    return json.loads(candidate[start : end + 1])
                except ValueError:
                    continue
    return None


def parse_hashtags(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        value = re.split(r"[\s,]+", value)
    tags = []
    for tag in value:
        tag = str(tag).strip()
        if tag:
            tags.append(tag if tag.startswith("#") else f"#{tag}")
    return tags


HASHTAGS_LIMIT = 500  # characters, the size of the tags field on YouTube


def join_hashtags(tags: list[str]) -> str:
    return ", ".join(tags)


def fit_hashtags(tags: list[str], limit: int = HASHTAGS_LIMIT) -> list[str]:
    """As many hashtags as fit in ``limit`` characters once joined, in order and without repeating."""
    out: list[str] = []
    seen: set[str] = set()
    size = 0
    for tag in tags:
        tag = "#" + re.sub(r"[\s,]+", "", tag).lstrip("#")
        extra = len(tag) + (2 if out else 0)
        if len(tag) < 2 or tag.lower() in seen or size + extra > limit:
            continue
        seen.add(tag.lower())
        out.append(tag)
        size += extra
    return out


def read_hashtags(value) -> list[str]:
    """Hashtags from an AI answer: a text with commas, or the list some models insist on."""
    if isinstance(value, str) and "," in value:
        value = value.split(",")
    return fit_hashtags(parse_hashtags(value))


def validate_clip(clip: Clip, duration: float | None, min_seconds: float, max_seconds: float) -> list[str]:
    """Return a list of problems (empty if the clip is usable). May clamp ``end`` to the duration."""
    errors = []
    if clip.start < 0:
        errors.append(f"início {clip.start:.1f}s é negativo")
    if clip.end <= clip.start:
        errors.append(f"fim {clip.end:.1f}s não é posterior ao início {clip.start:.1f}s")
    if duration is not None:
        if clip.start >= duration:
            errors.append(f"início {clip.start:.1f}s está após o fim do vídeo ({duration:.1f}s)")
        elif clip.end > duration:
            if clip.end - duration <= 2:
                clip.end = duration  # rounding at the very end of the video
            else:
                errors.append(f"fim {clip.end:.1f}s está após o fim do vídeo ({duration:.1f}s)")
    if not errors:
        low, high = min_seconds * 0.75, max_seconds * 1.25
        if not low <= clip.duration <= high:
            errors.append(f"dura {clip.duration:.1f}s, esperado cerca de {min_seconds:g}-{max_seconds:g}s")
    return errors


def overlaps(a: Clip, b: Clip) -> bool:
    return a.start < b.end and b.start < a.end


def is_approved(clip: Clip, min_score: float) -> bool:
    return clip.score >= min_score and all(v >= min(CRITERION_FLOOR, min_score) for v in clip.criteria.values())


def split_approved(clips: list[Clip], min_score: float) -> tuple[list[Clip], list[Clip]]:
    """``(approved, others)``, best first and without any overlap between them."""
    approved = select_best([c for c in clips if is_approved(c, min_score)])
    rest = [c for c in clips if not any(overlaps(c, a) for a in approved)]
    return approved, select_best(rest)


def select_best(clips: list[Clip], count: int | None = None) -> list[Clip]:
    """Best ``count`` clips (all by default) by score (stable for ties), without overlaps, in score order."""
    ranked = sorted(enumerate(clips), key=lambda ic: (-ic[1].score, ic[0]))
    chosen: list[Clip] = []
    for _, clip in ranked:
        if count is not None and len(chosen) >= count:
            break
        if not any(overlaps(clip, other) for other in chosen):
            chosen.append(clip)
    return chosen
