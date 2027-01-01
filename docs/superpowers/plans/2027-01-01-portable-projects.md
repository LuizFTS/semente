# Portable Projects Implementation Plan

**Goal:** projects that hold everything, can be exported, and need less manual editing.
**Spec:** `docs/superpowers/specs/2027-01-01-portable-projects-design.md`
**Execution:** inline, test first. No commits until the user asks.

## Review Focus

- Video on another drive, or in use: copied, original left alone with a warning.
- Two projects (different periods) of the same video: deleting one keeps the other working.
- Cancelled at any stage: project listed with "Continuar"; previous finished work is never replaced by a partial one.
- Malicious or damaged `.semente`: nothing is written outside the project; no half-imported project is listed.
- Translated or hand-edited clips: words keep their times after the sync upgrade.

## Tasks

- [x] 1. Hashtags: `fit_hashtags(tags, limit=500)` and `join_hashtags` in `engine/ai/clips.py`; prompts, translation, CLI, metadata, UI fields.
- [x] 2. Captions: `group_words(..., max_gap=0.3, max_seconds=1.5, fits=None)`; `line_fits(style, size)` in `render/ass.py`; `engine/media/align.py` with `align_words(words, quiet)` and `ensure_aligned(transcript, video)`; `EditPlan.captions_fit`; `planner.regroup_if_needed(plan, settings)`.
- [x] 3. New plans have `normalize_audio=True`.
- [x] 4. Project folder: `engine/core/projects.py` (stages, `put_video`, `give_back`), `download.get_source(target_dir=...)`, bridge analyze/open/delete.
- [x] 5. Export/import: `engine/core/package.py`, bridge jobs `export_project` / `import_project`, Go dialogs.
- [x] 6. Frontend: Continue, export, import, sizes, batch pauses, regroup on style change, transcript autosave.
- [x] 7. README, full suites, real-data check on copies.
