"""Orchestrate translation, voicing, shortening, and word timing across clips."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from engine.ai.llm import Backend, _closed_on_cancel, make_backend
from engine.ai.translate import Line, shorten_lines, translate_lines, translate_post
from engine.core.config import Settings
from engine.core.languages import LANGUAGES
from engine.edit.dubbing import MAX_SHORTENED, check_ready, max_chars, needs_shortening, slots
from engine.edit.plan import EditPlan, Sentence, TimeMap
from engine.edit.sentences import state, sync_sentences
from engine.media.dub import time_words, voice_sentence
from engine.media.tts import Speaker, default_voice, make_speaker

_CANCELLED = "Operação cancelada pelo usuário."
_NO_AI = "Traduzir precisa de uma IA. Escolha uma IA local ou externa em Configurações."
_SHORTEN_BATCH = 20

_T = TypeVar("_T")


@dataclass
class Job:
    plan: EditPlan
    title: str = ""
    description: str = ""
    hashtags: list[str] = field(default_factory=list)
    error: str = ""


def _pt_language_name(code: str) -> str:
    entry = LANGUAGES.get(code)
    if entry:
        return entry[1].split(" (")[0].lower()
    return code.lower()


def _needs_translation(s: Sentence) -> bool:
    st = state(s)
    return st == "pending" or (st == "outdated" and not s.edited)


def _needs_voice(s: Sentence, folder: Path) -> bool:
    return bool(s.text.strip()) and (not s.audio or not (folder / s.audio).is_file())


def _interruptible(fn: Callable[[], _T], cancel_event: threading.Event | None) -> _T:
    """Run a slow request, but stop waiting for it as soon as the user cancels.

    Loading a local voice model can take minutes. An abandoned request only leaves a finished
    audio file behind, which the next run reuses.
    """
    if cancel_event is None:
        return fn()
    box: dict = {}

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # re-raised below, in the caller's thread
            box["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    while thread.is_alive():
        thread.join(0.1)
        if cancel_event.is_set():
            raise RuntimeError(_CANCELLED)
    if "error" in box:
        raise box["error"]
    return box["value"]


def complete(
    jobs: list[Job],
    settings: Settings,
    folder: Path,
    spoken: str = "",
    log=print,
    progress=None,
    cancel_event=None,
    save: Callable[[Job], None] = lambda job: None,
) -> None:
    """Fill in missing translations, voices, shortened lines, and word times in place.

    Work is grouped by phase (translate -> voice -> shorten/re-voice -> align) so local
    8 GB GPUs swap between the text and voice models as rarely as possible.
    """
    active: list[tuple[Job, TimeMap, dict[str, tuple[float, float]]]] = []
    for job in jobs:
        tr = job.plan.translation
        if tr is None or not tr.active:
            continue
        tr.sentences = sync_sentences(job.plan)
        for s in tr.sentences:
            if s.edited and not s.text.strip():
                s.edited = False
        tmap = TimeMap(job.plan.cuts)
        active.append((job, tmap, slots(tr.sentences, tmap)))

    if not active:
        return

    text_work: list[tuple[Job, dict[str, tuple[float, float]], list[Sentence], bool]] = []
    for job, _tmap, job_slots in active:
        tr = job.plan.translation
        assert tr is not None
        to_translate = [s for s in tr.sentences if _needs_translation(s)]
        want_post = not tr.title.strip() and bool(job.title.strip())
        if to_translate or want_post:
            text_work.append((job, job_slots, to_translate, want_post))

    # The post text is a bonus: without it the clip still renders, so it never blocks one.
    missing_lines = [(job, sents) for job, _slots, sents, _post in text_work if sents]
    if settings.backend == "none":
        if missing_lines:
            raise RuntimeError(_NO_AI)
        text_work = []

    if missing_lines:
        spoken_code = (spoken or "").strip().lower()[:2]
        if spoken_code:
            for job, _sents in missing_lines:
                tr = job.plan.translation
                assert tr is not None
                if tr.language.lower()[:2] == spoken_code:
                    lang_name = _pt_language_name(tr.language)
                    raise RuntimeError(
                        f"A transcrição está marcada como {lang_name}, o mesmo idioma da tradução. "
                        "Se o vídeo está em outro idioma, escolha-o em Origem e analise de novo."
                    )

    last_pct = 0.0

    def report(pct: float, detail: str) -> None:
        nonlocal last_pct
        if progress is None:
            return
        pct = max(last_pct, min(100.0, pct))
        last_pct = pct
        progress(pct, detail)

    def check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError(_CANCELLED)

    backend: Backend | None = None
    speakers: dict[str, Speaker] = {}

    def get_backend() -> Backend:
        nonlocal backend
        if backend is None:
            backend = make_backend(settings)
        return backend

    def get_speaker(engine: str) -> Speaker:
        if engine not in speakers:
            speakers[engine] = make_speaker(settings, engine)
        return speakers[engine]

    def run_ai(fn: Callable[[Backend], _T]) -> _T:
        check_cancel()
        llm = get_backend()
        with _closed_on_cancel(llm, cancel_event):
            try:
                return _interruptible(lambda: fn(llm), cancel_event)
            except Exception as exc:
                if cancel_event is not None and cancel_event.is_set():
                    raise RuntimeError(_CANCELLED) from exc
                raise

    # 1. Translate each clip in its own request before loading any voice model.
    for idx, (job, job_slots, to_translate, want_post) in enumerate(text_work, 1):
        tr = job.plan.translation
        assert tr is not None
        report((idx - 1) / len(text_work) * 30.0, f"Traduzindo corte {idx}/{len(text_work)}")
        if to_translate:
            lines = [
                Line(source=s.source, max_chars=max_chars(s, job_slots.get(s.id, (0.0, 0.0))[1]))
                for s in to_translate
            ]
            translated = run_ai(lambda llm, ls=lines, lang=tr.language: translate_lines(llm, ls, lang, log=log))
            for s, new_text in zip(to_translate, translated, strict=True):
                s.text = new_text
                s.translated_from = s.source
                s.shortened = 0
                s.edited = False
                s.audio = ""
                s.duration = 0.0
                s.words = []
        if want_post:
            new_title, new_desc, new_tags = run_ai(
                lambda llm, j=job, lang=tr.language: translate_post(
                    llm, j.title, j.description, j.hashtags, lang, log=log
                )
            )
            tr.title = new_title
            tr.description = new_desc
            tr.hashtags = new_tags
        save(job)

    def voice_items(items: list[tuple[Job, Sentence]], base_pct: float, span_pct: float) -> None:
        total = len(items)
        for idx, (job, s) in enumerate(items, 1):
            check_cancel()
            report(base_pct + (idx - 1) / total * span_pct, f"Dublando frase {idx}/{total}")
            tr = job.plan.translation
            assert tr is not None
            if not tr.engine:
                tr.engine = settings.tts_backend
            if not tr.voice:
                tr.voice = default_voice(settings, tr.language, tr.engine)
            speaker = get_speaker(tr.engine)
            tr.engine = speaker.engine
            _interruptible(
                lambda s=s, tr=tr, sp=speaker: voice_sentence(s, tr.voice, sp, tr.language, folder), cancel_event
            )
            save(job)

    # 2. Voice every sentence that is missing audio (or whose file disappeared).
    pending_voice = [
        (job, s)
        for job, _tmap, _slots in active
        if job.plan.translation is not None and job.plan.translation.audio
        for s in job.plan.translation.sentences
        if _needs_voice(s, folder)
    ]
    if pending_voice:
        voice_items(pending_voice, 30.0, 45.0)

    # 3. Shorten sentences that exceed their slot across all clips, up to MAX_SHORTENED rounds.
    if settings.backend != "none":
        round_span = 15.0 / MAX_SHORTENED
        for round_idx in range(MAX_SHORTENED):
            by_lang: dict[str, list[tuple[Job, Sentence, float]]] = {}
            for job, _tmap, job_slots in active:
                tr = job.plan.translation
                if tr is None or not tr.audio:
                    continue
                for s in tr.sentences:
                    secs = job_slots.get(s.id, (0.0, 0.0))[1]
                    if needs_shortening(s, secs):
                        by_lang.setdefault(tr.language, []).append((job, s, secs))
            if not by_lang:
                break

            base_pct = 75.0 + round_idx * round_span
            touched_jobs: dict[int, Job] = {}
            revoice: list[tuple[Job, Sentence]] = []

            for lang, group in by_lang.items():
                for start in range(0, len(group), _SHORTEN_BATCH):
                    chunk = group[start : start + _SHORTEN_BATCH]
                    lines = [
                        Line(source=s.source, max_chars=max_chars(s, secs), current=s.text)
                        for _job, s, secs in chunk
                    ]
                    report(base_pct, f"Encurtando frases ({_pt_language_name(lang)})")
                    shorter_texts = run_ai(lambda llm, ls=lines, lg=lang: shorten_lines(llm, ls, lg, log=log))
                    for (job, s, _secs), shorter in zip(chunk, shorter_texts, strict=True):
                        s.shortened += 1
                        if shorter:
                            s.text = shorter
                            s.audio = ""
                            s.duration = 0.0
                            s.words = []
                            revoice.append((job, s))
                        touched_jobs[id(job)] = job

            for job in touched_jobs.values():
                save(job)
            if revoice:
                voice_items(revoice, base_pct + round_span * 0.3, round_span * 0.7)

    # 4. Align word times for sentences that have audio but no word timings yet.
    word_jobs = [
        (job, [s for s in job.plan.translation.sentences if s.audio and not s.words])
        for job, _tmap, _slots in active
        if job.plan.translation is not None and job.plan.translation.audio
    ]
    word_jobs = [(job, sents) for job, sents in word_jobs if sents]
    for idx, (job, sents) in enumerate(word_jobs, 1):
        check_cancel()
        tr = job.plan.translation
        assert tr is not None
        report(90.0 + (idx - 1) / len(word_jobs) * 9.0, f"Sincronizando legendas {idx}/{len(word_jobs)}")
        _interruptible(lambda ss=sents, lang=tr.language: time_words(ss, lang, folder, settings), cancel_event)
        save(job)

    # 5. Validate each active job independently so one overflow doesn't block the others.
    for job, tmap, _slots in active:
        try:
            check_ready(job.plan, tmap, folder)
            job.error = ""
        except RuntimeError as exc:
            job.error = str(exc)

    report(100.0, "Pronto")
