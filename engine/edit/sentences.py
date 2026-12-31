"""Derive speakable sentences from an edit plan and match them to existing translations."""

from __future__ import annotations

from engine.ai import heuristic
from engine.edit.plan import CaptionWord, EditPlan, Sentence, TimeMap
from engine.render.captions import Word

MIN_DURATION = 1.5
MAX_DURATION = 12.0
MAX_JOIN_GAP = 0.6
MIN_SPLIT_WORDS = 3


def state(s: Sentence) -> str:
    """Return 'pending', 'outdated', or 'ready' for a translated sentence."""
    if not s.text.strip():
        return "pending"
    if s.translated_from != s.source:
        return "outdated"
    return "ready"


def _surviving_words(plan: EditPlan) -> list[Word]:
    """Words from all blocks (including hidden ones) that survive the cuts, in source time.

    Each caption word appears at most once, spanning from its first surviving piece to its last,
    so a cut inside a stretched word (e.g. from removing a pause) never duplicates it.
    """
    tmap = TimeMap(plan.cuts)
    words: list[Word] = []
    for block in plan.captions:
        for w in block.words:
            min_piece = min(0.06, (w.t1 - w.t0) / 2)
            pieces = [
                (max(w.t0, seg.start), min(w.t1, seg.end))
                for seg in tmap.segments
                if w.t1 > seg.start and w.t0 < seg.end
            ]
            pieces = [(t0, t1) for t0, t1 in pieces if t1 - t0 >= min_piece]
            if pieces:
                words.append(Word(pieces[0][0], pieces[-1][1], w.text))
    words.sort(key=lambda w: (w.start, w.end))
    return words


def _join_short(groups: list[list[Word]]) -> list[list[Word]]:
    """Join sentences shorter than MIN_DURATION to the closer neighbour when gap and length allow."""
    groups = [list(g) for g in groups if g]
    while True:
        changed = False
        for i, group in enumerate(groups):
            if group[-1].end - group[0].start >= MIN_DURATION:
                continue
            candidates: list[tuple[float, int]] = []
            if i > 0:
                gap = group[0].start - groups[i - 1][-1].end
                merged = group[-1].end - groups[i - 1][0].start
                if gap < MAX_JOIN_GAP and merged <= MAX_DURATION:
                    candidates.append((gap, i - 1))
            if i + 1 < len(groups):
                gap = groups[i + 1][0].start - group[-1].end
                merged = groups[i + 1][-1].end - group[0].start
                if gap < MAX_JOIN_GAP and merged <= MAX_DURATION:
                    candidates.append((gap, i + 1))
            if not candidates:
                continue
            _, target = min(candidates, key=lambda c: c[0])
            lo, hi = (target, i) if target < i else (i, target)
            groups[lo] = groups[lo] + groups[hi]
            del groups[hi]
            changed = True
            break
        if not changed:
            return groups


def _split_long(words: list[Word]) -> list[list[Word]]:
    """Repeatedly split a sentence over MAX_DURATION at its longest inner pause."""
    if words[-1].end - words[0].start <= MAX_DURATION or len(words) < MIN_SPLIT_WORDS * 2:
        return [words]
    cut = max(
        range(MIN_SPLIT_WORDS, len(words) - MIN_SPLIT_WORDS + 1),
        key=lambda k: (round(words[k].start - words[k - 1].end, 3), -abs(k - len(words) / 2)),
    )
    return _split_long(words[:cut]) + _split_long(words[cut:])


def _match(old: list[Sentence], new: list[Sentence]) -> dict[int, Sentence]:
    """Match each old sentence to the new one with the largest overlap (> half of the shorter)."""
    pairs: list[tuple[float, int, int]] = []
    for oi, prev in enumerate(old):
        for ni, cur in enumerate(new):
            overlap = min(prev.end, cur.end) - max(prev.start, cur.start)
            shorter = min(prev.end - prev.start, cur.end - cur.start)
            if shorter > 0 and overlap > shorter / 2:
                pairs.append((overlap, oi, ni))
    pairs.sort(key=lambda p: p[0], reverse=True)
    matched: dict[int, Sentence] = {}
    used_old: set[int] = set()
    for _, oi, ni in pairs:
        if oi in used_old or ni in matched:
            continue
        used_old.add(oi)
        matched[ni] = old[oi]
    return matched


def sync_sentences(plan: EditPlan) -> list[Sentence]:
    """Return the clip's current sentences merged with existing translation data, without mutating plan."""
    words = _surviving_words(plan)
    if not words:
        return []
    segment = {
        "start": words[0].start,
        "end": words[-1].end,
        "words": [{"word": w.text, "start": w.start, "end": w.end} for w in words],
    }
    raw_groups = [s.words for s in heuristic.split_sentences([segment])]
    joined = _join_short(raw_groups)
    groups = [part for group in joined for part in _split_long(group)]

    fresh = [
        Sentence(
            id=f"s{round(group[0].start * 1000)}",
            start=group[0].start,
            end=group[-1].end,
            source=" ".join(w.text for w in group),
        )
        for group in groups
    ]
    old = plan.translation.sentences if plan.translation else []
    matched = _match(old, fresh)
    used_ids = {prev.id for prev in matched.values()}
    out: list[Sentence] = []
    for ni, cur in enumerate(fresh):
        prev = matched.get(ni)
        if prev is None:
            sid = cur.id
            suffix = 2
            while sid in used_ids:
                sid = f"{cur.id}-{suffix}"
                suffix += 1
            used_ids.add(sid)
            out.append(Sentence(id=sid, start=cur.start, end=cur.end, source=cur.source))
        else:
            out.append(
                Sentence(
                    id=prev.id,
                    start=cur.start,
                    end=cur.end,
                    source=cur.source,
                    text=prev.text,
                    translated_from=prev.translated_from,
                    edited=prev.edited,
                    shortened=prev.shortened,
                    audio=prev.audio,
                    duration=prev.duration,
                    words=[CaptionWord(w.t0, w.t1, w.text) for w in prev.words],
                )
            )
    return out
