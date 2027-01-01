"""The edit plan: everything that defines a rendered Short, as plain JSON-friendly data.

Every time in a plan is expressed in seconds **of the source video**. Trimming the clip or
removing a pause therefore never shifts captions or framing; ``TimeMap`` converts to output time
only when rendering.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from engine.core.config import SubtitleStyle, VideoGrade, grade_from_dict, subtitles_from_dict
from engine.core.languages import LANGUAGES
from engine.render.captions import Caption, Word, group_words

PLAN_VERSION = 1
MIN_CUT = 0.04  # shorter leftovers, about one frame, are dropped
MIN_PAUSE_CUT = 0.1  # an automatic cut shorter than this is not worth it
MAX_ZOOM = 3.0


def new_id() -> str:
    return uuid.uuid4().hex[:10]


def _num(value: Any, default: float, lo: float = -math.inf, hi: float = math.inf) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return min(max(number, lo), hi)


@dataclass
class Cut:
    start: float
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class Keyframe:
    """Center of the crop window, as a fraction of the source frame."""

    t: float
    x: float
    y: float = 0.5
    origin: str = "auto"  # auto | manual


@dataclass
class Framing:
    mode: str = "follow"  # follow (keyframes) | fixed (x, y)
    x: float = 0.5
    y: float = 0.5
    zoom: float = 1.0
    dynamic_zoom: bool | None = None  # None = use the global setting
    keyframes: list[Keyframe] = field(default_factory=list)


@dataclass
class CaptionWord:
    t0: float
    t1: float
    text: str


@dataclass
class CaptionBlock:
    words: list[CaptionWord]
    id: str = field(default_factory=new_id)
    hidden: bool = False


@dataclass
class Sentence:
    id: str
    start: float
    end: float
    source: str
    text: str = ""
    translated_from: str = ""
    edited: bool = False
    shortened: int = 0
    audio: str = ""
    duration: float = 0.0  # natural length in seconds
    words: list[CaptionWord] = field(default_factory=list)  # relative to the start of the audio
    # Where the original words are. Differs from start/end when the user moved the sentence.
    spoken_start: float = 0.0
    spoken_end: float = 0.0  # 0 = saved before this existed: same as start/end


@dataclass
class SentenceBreak:
    """The user split or joined sentences at this moment of the video (start of the second one)."""

    at: float
    split: bool  # False = join


@dataclass
class SentenceTiming:
    """The user moved the sentence whose original words begin at ``at``."""

    at: float
    start: float
    end: float


@dataclass
class Translation:
    language: str = "pt-BR"
    captions: bool = False
    audio: bool = False
    engine: str = ""
    voice: str = ""
    original_db: float | None = None  # None = muted
    sentences: list[Sentence] = field(default_factory=list)
    breaks: list[SentenceBreak] = field(default_factory=list)  # the last one at a place wins
    timings: list[SentenceTiming] = field(default_factory=list)  # same
    title: str = ""
    description: str = ""
    hashtags: list[str] = field(default_factory=list)

    @property
    def active(self) -> bool:
        return self.captions or self.audio


@dataclass
class PlanWarning:
    type: str
    start: float
    end: float
    message: str = ""


@dataclass
class EditPlan:
    cuts: list[Cut]
    clip_id: str = ""
    framing: Framing = field(default_factory=Framing)
    captions: list[CaptionBlock] = field(default_factory=list)
    captions_on: bool = True
    captions_max_words: int = 3
    captions_edited: bool = False
    captions_fit: dict[str, Any] | None = None  # what the blocks were measured for; None = older rules
    style: SubtitleStyle | None = None  # None = use the global style
    grade: VideoGrade | None = None  # None = use the global grade
    volume_db: float = 0.0
    normalize_audio: bool = False
    warnings: list[PlanWarning] = field(default_factory=list)
    auto_start: float = 0.0  # what the automation proposed, for "restore automatic"
    auto_end: float = 0.0
    edited: bool = False
    translation: Translation | None = None
    version: int = PLAN_VERSION

    @property
    def start(self) -> float:
        return self.cuts[0].start

    @property
    def end(self) -> float:
        return self.cuts[-1].end

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> EditPlan:
        """Parse a plan coming from disk or from the UI, tolerating missing or odd values."""
        version = int(_num(raw.get("version"), PLAN_VERSION))
        if version > PLAN_VERSION:
            raise ValueError(f"Este corte foi salvo por uma versão mais nova do Semente (plano v{version}).")
        cuts = normalize_cuts(
            [Cut(_num(c.get("start"), 0.0, 0.0), _num(c.get("end"), 0.0, 0.0)) for c in raw.get("cuts") or []]
        )
        if not cuts:
            raise ValueError("O corte ficou vazio: ajuste o início e o fim.")

        fr = raw.get("framing") or {}
        dyn = fr.get("dynamic_zoom")
        framing = Framing(
            mode="fixed" if fr.get("mode") == "fixed" else "follow",
            x=_num(fr.get("x"), 0.5, 0.0, 1.0),
            y=_num(fr.get("y"), 0.5, 0.0, 1.0),
            zoom=_num(fr.get("zoom"), 1.0, 1.0, MAX_ZOOM),
            dynamic_zoom=None if dyn is None else bool(dyn),
            keyframes=sorted(
                (
                    Keyframe(
                        t=_num(k.get("t"), 0.0, 0.0),
                        x=_num(k.get("x"), 0.5, 0.0, 1.0),
                        y=_num(k.get("y"), 0.5, 0.0, 1.0),
                        origin="manual" if k.get("origin") == "manual" else "auto",
                    )
                    for k in fr.get("keyframes") or []
                ),
                key=lambda k: k.t,
            ),
        )

        blocks: list[CaptionBlock] = []
        for b in raw.get("captions") or []:
            words = [
                CaptionWord(_num(w.get("t0"), 0.0, 0.0), _num(w.get("t1"), 0.0, 0.0), str(w.get("text") or "").strip())
                for w in b.get("words") or []
            ]
            words = [w for w in words if w.text and w.t1 > w.t0]
            if words:
                blocks.append(CaptionBlock(words=words, id=str(b.get("id") or new_id()), hidden=bool(b.get("hidden"))))
        blocks.sort(key=lambda b: b.words[0].t0)

        return cls(
            cuts=cuts,
            clip_id=str(raw.get("clip_id") or ""),
            framing=framing,
            captions=blocks,
            captions_on=bool(raw.get("captions_on", True)),
            captions_max_words=max(1, int(_num(raw.get("captions_max_words"), 3))),
            captions_edited=bool(raw.get("captions_edited")),
            captions_fit=raw["captions_fit"] if isinstance(raw.get("captions_fit"), dict) else None,
            style=subtitles_from_dict(raw["style"]) if raw.get("style") else None,
            grade=grade_from_dict(raw["grade"]) if raw.get("grade") else None,
            volume_db=_num(raw.get("volume_db"), 0.0, -30.0, 20.0),
            normalize_audio=bool(raw.get("normalize_audio")),
            warnings=[
                PlanWarning(
                    str(w.get("type") or ""),
                    _num(w.get("start"), 0.0, 0.0),
                    _num(w.get("end"), 0.0, 0.0),
                    str(w.get("message") or ""),
                )
                for w in raw.get("warnings") or []
            ],
            auto_start=_num(raw.get("auto_start"), cuts[0].start, 0.0),
            auto_end=_num(raw.get("auto_end"), cuts[-1].end, 0.0),
            edited=bool(raw.get("edited")),
            translation=_translation_from_dict(raw.get("translation")),
        )


def _translation_from_dict(raw: Any) -> Translation | None:
    if not raw:
        return None
    language = str(raw.get("language") or "pt-BR")
    if language not in LANGUAGES:
        language = "pt-BR"
    raw_db = raw.get("original_db")
    sentences: list[Sentence] = []
    for s in raw.get("sentences") or []:
        words = [
            CaptionWord(_num(w.get("t0"), 0.0, 0.0), _num(w.get("t1"), 0.0, 0.0), str(w.get("text") or "").strip())
            for w in s.get("words") or []
        ]
        words = [w for w in words if w.text and w.t1 > w.t0]
        sentences.append(
            Sentence(
                id=str(s.get("id") or new_id()),
                start=_num(s.get("start"), 0.0, 0.0),
                end=_num(s.get("end"), 0.0, 0.0),
                source=str(s.get("source") or ""),
                text=str(s.get("text") or ""),
                translated_from=str(s.get("translated_from") or ""),
                edited=bool(s.get("edited")),
                shortened=max(0, int(_num(s.get("shortened"), 0))),
                audio=str(s.get("audio") or ""),
                duration=_num(s.get("duration"), 0.0, 0.0),
                words=words,
                spoken_start=_num(s.get("spoken_start"), 0.0, 0.0),
                spoken_end=_num(s.get("spoken_end"), 0.0, 0.0),
            )
        )
    return Translation(
        language=language,
        captions=bool(raw.get("captions")),
        audio=bool(raw.get("audio")),
        engine=str(raw.get("engine") or ""),
        voice=str(raw.get("voice") or ""),
        original_db=None if raw_db is None else _num(raw_db, 0.0, -40.0, 0.0),
        sentences=sentences,
        breaks=[
            SentenceBreak(_num(b.get("at"), 0.0, 0.0), bool(b.get("split"))) for b in raw.get("breaks") or []
        ],
        timings=[
            SentenceTiming(_num(t.get("at"), 0.0, 0.0), _num(t.get("start"), 0.0, 0.0), _num(t.get("end"), 0.0, 0.0))
            for t in raw.get("timings") or []
        ],
        title=str(raw.get("title") or ""),
        description=str(raw.get("description") or ""),
        hashtags=[str(h) for h in raw.get("hashtags") or []],
    )


def normalize_cuts(cuts: list[Cut], duration: float | None = None) -> list[Cut]:
    """Sort, clamp to the video, merge touching cuts and drop leftovers too short to show."""
    out: list[Cut] = []
    for cut in sorted(cuts, key=lambda c: c.start):
        start = max(0.0, cut.start)
        end = min(cut.end, duration) if duration else cut.end
        if end - start < MIN_CUT:
            continue
        if out and start - out[-1].end < 0.0005:
            out[-1].end = max(out[-1].end, end)
        else:
            out.append(Cut(start, end))
    return out


def remove_range(cuts: list[Cut], start: float, end: float) -> list[Cut]:
    """Take ``[start, end]`` out of the clip. Returns the cuts unchanged if nothing would remain."""
    out: list[Cut] = []
    for cut in cuts:
        if end <= cut.start or start >= cut.end:
            out.append(Cut(cut.start, cut.end))
            continue
        out.append(Cut(cut.start, min(cut.end, start)))
        out.append(Cut(max(cut.start, end), cut.end))
    out = [c for c in out if c.duration >= MIN_CUT]
    return out or [Cut(c.start, c.end) for c in cuts]


@dataclass
class Segment:
    start: float  # source time
    end: float
    out: float  # where it starts in the output

    @property
    def duration(self) -> float:
        return self.end - self.start


class TimeMap:
    """Source time -> output time for a list of cuts.

    Times are exact, so the sound is cut where the user asked to the millisecond. The picture can
    only change on whole frames: ``frames`` gives the piece of video that goes with each segment.
    """

    def __init__(self, cuts: list[Cut]):
        self.segments: list[Segment] = []
        out = 0.0
        for cut in cuts:
            self.segments.append(Segment(cut.start, cut.end, out))
            out += cut.end - cut.start
        self.duration = out

    def frames(self, fps: float) -> list[tuple[Segment, int]]:
        """Video of every segment and its number of frames, which may be 0 in a very short one.

        Joins go to the nearest output frame, counted from the start of the clip: picture and sound
        never drift apart, no matter how many pieces there are.
        """
        pieces = []
        for s in self.segments:
            first, last = round(s.out * fps), round((s.out + s.duration) * fps)
            start = max(0.0, round((s.start + first / fps - s.out) * fps) / fps)
            pieces.append((Segment(start, start + (last - first) / fps, first / fps), last - first))
        return pieces

    def to_output(self, t: float) -> float | None:
        """Output time of a source time, or ``None`` if that moment was removed."""
        for s in self.segments:
            if s.start <= t <= s.end:
                return s.out + (t - s.start)
        return None

    def to_source(self, out: float) -> float:
        """Source time of an output time, clamped to the ends. At a join, returns the next piece's start."""
        if out <= 0.0:
            return self.segments[0].start
        for s in self.segments:
            if out < s.out + s.duration:
                return s.start + (out - s.out)
        return self.segments[-1].end


def frame_position(framing: Framing, t: float) -> tuple[float, float]:
    """Crop center at source time ``t``: linear between keyframes, held outside them."""
    kfs = framing.keyframes
    if framing.mode == "fixed" or not kfs:
        return framing.x, framing.y
    if t <= kfs[0].t:
        return kfs[0].x, kfs[0].y
    for a, b in zip(kfs, kfs[1:], strict=False):
        if t <= b.t:
            p = (t - a.t) / max(1e-6, b.t - a.t)
            return a.x + (b.x - a.x) * p, a.y + (b.y - a.y) * p
    return kfs[-1].x, kfs[-1].y


Fits = Callable[[list[str]], bool]


def plan_captions(
    plan: EditPlan, tmap: TimeMap, source_time: bool = False, fits: Fits | None = None
) -> list[Caption]:
    """Captions that survive the cuts, in output time (or source time, for the live preview).

    A block crossing a removed range is split, and slivers of words at the edges are dropped.
    """
    if not plan.captions_on:
        return []
    if plan.translation and plan.translation.captions:
        from engine.edit.dubbing import translated_captions

        captions = translated_captions(plan, tmap, source_time=source_time, fits=fits)
    else:
        captions = []
        for seg in tmap.segments:
            shift = 0.0 if source_time else seg.out - seg.start
            for block in plan.captions:
                if block.hidden or block.words[-1].t1 <= seg.start or block.words[0].t0 >= seg.end:
                    continue
                words: list[Word] = []
                for w in block.words:
                    t0, t1 = max(w.t0, seg.start), min(w.t1, seg.end)
                    if t1 - t0 < min(0.06, (w.t1 - w.t0) / 2):
                        continue
                    words.append(Word(t0 + shift, t1 + shift, w.text))
                if words:
                    captions.append(Caption(words[0].start, words[-1].end, words))
    for a, b in zip(captions, captions[1:], strict=False):
        if a.end > b.start:
            a.end = b.start
        elif b.start - a.end <= 0.3:
            a.end = b.start  # close small gaps so captions don't flicker
    return [c for c in captions if c.end > c.start]


def regroup(plan: EditPlan, max_words: int, fits: Fits | None = None) -> None:
    """Regroup the visible captions into blocks of ``max_words``, keeping every text correction."""
    hidden = [b for b in plan.captions if b.hidden]
    words = [Word(w.t0, w.t1, w.text) for b in plan.captions if not b.hidden for w in b.words]
    plan.captions = sorted(blocks_from_words(words, max_words, fits) + hidden, key=lambda b: b.words[0].t0)
    plan.captions_max_words = max_words


def blocks_from_words(words: list[Word], max_words: int, fits: Fits | None = None) -> list[CaptionBlock]:
    return [
        CaptionBlock([CaptionWord(round(w.start, 3), round(w.end, 3), w.text) for w in group])
        for group in group_words(words, max_words, fits=fits)
    ]


def remove_pauses(plan: EditPlan, silences: list[tuple[float, float]], keep: float = 0.25, ending: float = 0.5) -> int:
    """Cut the ``silences`` out of the clip, leaving ``keep`` seconds of air in each one.

    A long silence at the end only shrinks to ``ending``: the clip still needs to breathe before
    it finishes. Returns how many pauses were removed.
    """
    removed = 0
    first, last = plan.start, plan.end
    for a, b in silences:
        # Leave more air after a word than before the next one: endings decay, attacks don't.
        lo = first if a <= first + 0.05 else a + keep * 0.6
        hi = b - keep * 0.4
        if b >= last - 0.05:
            lo, hi = a + ending, last
        if hi - lo < MIN_PAUSE_CUT:
            continue
        before = sum(c.duration for c in plan.cuts)
        plan.cuts = remove_range(plan.cuts, lo, hi)
        removed += sum(c.duration for c in plan.cuts) < before - 1e-3
    return removed
