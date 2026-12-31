# Translated Captions and Dubbed Audio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let each clip be rendered with translated captions and/or a dubbed voice, from Gemini TTS or a local TTS server.

**Architecture:** The edit plan gains an optional `translation` holding sentences in source time. Pure functions derive sentence state, voice placement and captions from the plan, so preview and render agree. One idempotent function, `complete()`, fills in whatever is missing (text, voice, word times); the editor job and the render both call it. The engine mixes the sentences into one WAV in output time, which the editor plays and the render mixes.

**Tech Stack:** Python 3.10+, FFmpeg, faster-whisper, google-genai, httpx; Go/Wails; Angular 22 signals; pytest and `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-31-translated-shorts-design.md`

## Global Constraints

- No new packages in the installer. Raise `google-genai` in `pyproject.toml` to `>=2.25` (already 3.12.0 in the lock file).
- Interface text and error messages in Portuguese; code, comments and commits in English.
- Every time stored in a plan is in seconds of the source video. Existing plans open unchanged.
- Target languages: Portuguese (BR, default), Spanish, English, French, Italian, German.
- Fitting: ask for shorter text above 1.15x, at most twice; speed up to at most 1.3x; never cut or overlap speech.
- Text edited by hand is never rewritten.
- A clip never renders the original voice, or an incomplete dub, when "Dublado" is chosen.
- MoviePy, CLI and Tkinter get no translation. MoviePy refuses a translated clip.
- Tests never use the network or the user's cache, projects or settings (`tests/conftest.py`).
- Commits end with the `Co-Authored-By` line configured for the session. Never push.

**Setup (once):** the project's `.venv` has no pytest. Run `.venv/Scripts/python -m pip install "pytest>=8" "ruff>=0.6"`, then `.venv/Scripts/python -m pytest -q`; note any failure that exists before Task 1. `pytest` and `ruff` below mean `.venv/Scripts/python -m pytest` and `-m ruff`.

## Review Focus

1. English video transcribed with the language forced to Portuguese: explain it and point to the Origem selector, don't translate garbage (Task 7).
2. Transcript with no punctuation: sentences still come out at a speakable length (Task 1).
3. TTS server answers with an error page, JSON or empty audio: readable message, no broken file kept (Task 4).
4. User edits a sentence while a job runs: the edit survives the job's result (Task 9).
5. User opens another project during a job: the result is saved in the original project only (Task 8).

## File Structure

| File | Responsibility |
|---|---|
| `engine/core/languages.py` (new) | Target languages and their names |
| `engine/edit/plan.py` | `Translation` and `Sentence` data, `TimeMap.to_source` |
| `engine/edit/sentences.py` (new) | Sentences of a clip, matched to those already translated |
| `engine/edit/dubbing.py` (new) | Pure: fit voices in time, build translated captions |
| `engine/ai/translate.py` (new) | Translate, shorten and translate post texts with the AI |
| `engine/media/tts.py` (new) | Speak a text and list voices: local server and Gemini |
| `engine/media/dub.py` (new) | Audio files, word times, the mixed dub track |
| `engine/edit/localize.py` (new) | `complete()`: orders the work across clips |
| `engine/render/ffmpeg_render.py`, `engine/interfaces/bridge.py`, `desktop/app.go` | Integration |
| `desktop/frontend/.../editor/language-panel.ts` (new) | "Idioma" tab |

---

### Task 1: Translation in the plan, and its sentences

**Files:** Create `engine/core/languages.py`, `engine/edit/sentences.py`, `tests/test_sentences.py`. Modify `engine/edit/plan.py`, `tests/test_plan.py`.

**Interfaces — Produces:**
```python
# languages.py: code -> (name in English, name in Portuguese)
LANGUAGES: dict[str, tuple[str, str]]  # pt-BR, es, en, fr, it, de
# plan.py
@dataclass class Sentence:
    id: str; start: float; end: float; source: str
    text: str = ""; translated_from: str = ""; edited: bool = False; shortened: int = 0
    audio: str = ""; duration: float = 0.0   # file name; natural length in seconds
    words: list[CaptionWord] = []            # relative to the start of the audio
@dataclass class Translation:
    language: str = "pt-BR"; captions: bool = False; audio: bool = False
    engine: str = ""; voice: str = ""; original_db: float | None = None  # None = muted
    sentences: list[Sentence] = []
    title: str = ""; description: str = ""; hashtags: list[str] = []
    @property active -> bool  # captions or audio
EditPlan.translation: Translation | None = None
# sentences.py
def sync_sentences(plan: EditPlan) -> list[Sentence]   # does not change the plan
def state(s: Sentence) -> str                           # "pending" | "outdated" | "ready"
```

- [ ] **Step 1: Failing tests.** In `test_plan.py`: a plan with a full `Translation` survives `from_dict(to_dict())`; a dict without `translation` gives `None`; unknown language becomes `pt-BR`; `original_db` is clamped to -40..0. In `test_sentences.py`, with `plan_of(*words, cuts=...)` building one-word blocks:
  - `test_sentences_follow_punctuation`: "God is love. He saves you." with words of 0.5 s gives two sentences whose `source`, `start` and `end` match the words.
  - `test_short_sentences_join_a_neighbour`: "Amen." (0.5 s) right before a 3 s sentence gives one sentence.
  - `test_speech_without_punctuation_is_split`: 60 words of 0.5 s, no punctuation or pauses: every sentence is at most 12 s and no word is lost.
  - `test_removed_words_leave_the_sentence`: cutting out the last two words changes `source`, keeps `id`, `text` and `audio`, and `state` is `"outdated"`.
  - `test_removed_sentences_disappear_and_new_ones_are_pending`.
  - `test_sentences_are_stable`: calling twice returns equal lists, ids included.
- [ ] **Step 2:** `pytest tests/test_plan.py tests/test_sentences.py -q` fails on the missing names.
- [ ] **Step 3: Implement.** Keep `PLAN_VERSION` at 1, the field is optional. `sync_sentences` takes the words of all blocks (hidden ones are still spoken) that survive the cuts, with the same sliver rule as `plan_captions`, and splits them with `heuristic.split_sentences`. Join a sentence under 1.5 s to the neighbour with the smaller gap when the gap is under 0.6 s and the result is at most 12 s. Split one over 12 s at its longest inner pause, leaving at least 3 words per side, choosing the most central on ties; repeat. New ids are `f"s{round(start * 1000)}"`. An old sentence matches the new one it overlaps most, if that covers over half of the shorter; each is used once.
- [ ] **Step 4:** Same command passes; `ruff check engine tests` is clean.
- [ ] **Step 5:** Commit `feat(plan): store translated sentences in the edit plan`.

### Task 2: Fitting voices and building translated captions

**Files:** Create `engine/edit/dubbing.py`, `tests/test_dubbing.py`. Modify `engine/edit/plan.py`.

**Interfaces — Consumes:** Task 1. **Produces:**
```python
TimeMap.to_source(out: float) -> float   # at a join, the start of the next piece; clamped to the ends
# dubbing.py
GAP = 0.05; SHORTEN_ABOVE = 1.15; MAX_SPEED = 1.3; MAX_SHORTENED = 2; CHARS_PER_SECOND = 15
@dataclass class Placement: id: str; start: float; speed: float; length: float; flag: str
    # start and length in output time; flag: "" | "fast" | "late" | "overflow"
def slots(sentences: list[Sentence], tmap: TimeMap) -> dict[str, tuple[float, float]]  # id -> (start, seconds)
def place(sentences: list[Sentence], tmap: TimeMap) -> list[Placement]                  # those with audio
def needs_shortening(s: Sentence, seconds: float) -> bool
def max_chars(s: Sentence, seconds: float) -> int
def translated_captions(plan: EditPlan, tmap: TimeMap, source_time: bool = False) -> list[Caption]
```

- [ ] **Step 1: Failing tests** (times are source = output unless cuts are given):
  - `to_source` with cuts 10-12 and 15-20: `1→11`, `2→15`, `3→16`, `99→20`.
  - Sentences at 0 and 3, clip of 6 s. Durations 2, 2: speeds 1, flags empty.
  - Durations 3.2, 2: first speed ≈ 1.085, ends by 2.95, flag `"fast"`; second starts at 3.
  - Durations 5, 2: first speed 1.3, flag `"late"`; second starts ≈ 3.896 with speed 1 and ends before 6.
  - One sentence of 10 s in a 6 s clip: `"overflow"`.
  - `test_voices_never_overlap`: 200 seeded random layouts; each start is at or after the previous end.
  - `needs_shortening` with a 3 s slot: false for 3.2, true for 3.6, false if `edited`, false if `shortened == 2`.
  - `max_chars`: 45 for a 3 s slot without audio; with 60 characters lasting 4 s, `int(60 * 3 * 1.1 / 4)` = 49.
  - Captions with dub: word times are `start + t / speed`. Without dub (`audio=False`): words stay within the sentence and are spread by length. Both respect `captions_max_words`.
  - With a removed part in the middle, `source_time=True` gives times inside the kept pieces.
  - `plan_captions` returns the translated captions when `translation.captions` is on, the original ones when off, and none when `captions_on` is false.
- [ ] **Step 2:** `pytest tests/test_dubbing.py -q` fails.
- [ ] **Step 3: Implement.** `slots`: from the output time of a sentence to that of the next, or the clip's end. `place` walks in order: `start = max(own, previous end + GAP)`, room is up to the next sentence's own start minus `GAP` (the clip's end for the last), speed is `duration / room` kept within 1..`MAX_SPEED`. Flags: `overflow` past the clip's end by over 0.02 s, else `late` past the next start, else `fast` above 1.01. All functions work on `sync_sentences(plan)`. Group with `group_words`; `plan_captions` delegates through a local import and keeps its gap-closing step for both.
- [ ] **Step 4:** `pytest tests/test_dubbing.py tests/test_plan.py -q` passes; ruff is clean.
- [ ] **Step 5:** Commit `feat(edit): fit dubbed sentences and caption them`.

### Task 3: Translating with the AI

**Files:** Create `engine/ai/translate.py`, `tests/test_translate.py`.

**Interfaces — Consumes:** `Task`, `Backend`, `_ask`, `_number`, `make_backend` from `engine/ai/llm.py`. **Produces:**
```python
@dataclass class Line: source: str; max_chars: int; current: str = ""
def translate_lines(backend, lines: list[Line], language: str, log=print) -> list[str]
def shorten_lines(backend, lines: list[Line], language: str, log=print) -> list[str]  # "" = no shorter version
def translate_post(backend, title: str, description: str, hashtags: list[str], language: str, log=print) -> tuple[str, str, list[str]]
```

- [ ] **Step 1: Failing tests** with a fake backend like the one in `test_llm.py`:
  - Answers in a different order land on the right lines; the prompt contains every line and its `max_chars`.
  - If number 2 is missing, only line 2 is asked again; still missing raises `RuntimeError("A IA não traduziu todas as frases. Tente de novo ou use outro modelo.")`.
  - `shorten_lines` returns `""` when the answer isn't shorter than `current`.
  - `translate_post` with an empty answer keeps the original texts; hashtags go through `parse_hashtags`.
- [ ] **Step 2:** `pytest tests/test_translate.py -q` fails.
- [ ] **Step 3: Implement.** Tasks `translations` (`id`, `text`) and `posts`, temperature 0.2. Prompts in Portuguese, text first and instructions last like the existing ones. They must ask for: speech that sounds natural aloud, faithful meaning with nothing added, the language's usual wording for Bible quotes and names, numbers written as they are spoken, the character limit as a target, one item per number. Send the whole clip together.
- [ ] **Step 4:** Tests pass; ruff is clean.
- [ ] **Step 5:** Commit `feat(ai): translate and shorten clip sentences`.

### Task 4: Settings and voices

**Files:** Create `engine/media/tts.py`, `tests/test_tts.py`. Modify `engine/core/config.py`, `engine/interfaces/bridge.py` (`settings_from_dict`), `tests/conftest.py` (add `"TTS_"`, `"TRANSLATE_"`), `.env.example`, `pyproject.toml`.

**Interfaces — Produces:**
```python
# Settings field = default (environment variable)
target_language = "pt-BR" (TRANSLATE_LANGUAGE); tts_backend = "gemini" (TTS_BACKEND: gemini | server)
tts_base_url = "http://127.0.0.1:8085/v1" (TTS_BASE_URL); tts_model = "" (TTS_MODEL)
tts_api_key = "none" (TTS_API_KEY); tts_voice = "" (TTS_VOICE)
gemini_tts_model = "gemini-3.8-flash-tts" (GEMINI_TTS_MODEL); gemini_tts_voice = "Charon" (GEMINI_TTS_VOICE)
# tts.py
class Speaker(Protocol):
    engine: str; model: str
    def speak(self, text: str, voice: str, language: str) -> bytes: ...  # audio file contents
def make_speaker(settings: Settings, engine: str = "") -> Speaker       # "" = settings.tts_backend
def list_voices(settings: Settings, language: str, engine: str = "") -> list[dict]  # {"id", "label"}
def default_voice(settings: Settings, language: str, engine: str = "") -> str
```

- [ ] **Step 1: Failing tests**, with `httpx.MockTransport` for the server and a fake `genai.Client`:
  - All new settings survive `settings_from_dict(settings_to_dict(s))`.
  - `speak` posts `input`, `voice`, `response_format: "wav"` and `language: "Portuguese"` to `/audio/speech`; `model` only when set.
  - A 400 or 422 with `language` retries once without it, and later calls leave it out.
  - Nothing listening, a 500 with `{"detail": "..."}`, a JSON body with status 200 and an empty body each raise `RuntimeError` in Portuguese, including `detail` when there is one.
  - Voices for `pt-BR` from the documented payload: `pf_dora`, `pm_alex`, `pm_santa`, the presets and the cloned `gemini_1`, but not `af_alloy`. A 404 on `/voices` gives `[]`.
  - `default_voice`: the configured one, else the first listed, else `RuntimeError("Escolha uma voz em Configurações.")`.
  - Gemini: the client is created with `api_version="v1beta"`, returns the decoded bytes, and a missing key raises the message `GeminiBackend` uses.
  - Gemini 429 asking for 20 s waits (patched `sleep`) and retries; asking for 3600 s raises a message about the usage limit.
- [ ] **Step 2:** `pytest tests/test_tts.py -q` fails.
- [ ] **Step 3: Implement.** Server timeout 900 s; `api_base` cleans the address. Gemini uses the Interactions API, not `generate_content`:
```python
interaction = client.interactions.create(
    model=self.model, input=[{"type": "user_input", "content": [{"type": "text", "text": text}]}],
    response_format={"type": "audio"}, generation_config={"speech_config": [{"voice": voice}]},
)
base64.b64decode(interaction.output_audio.data)  # WAV
```
  Without `v1beta`, SDK 3.x answers 404. Copy the 30 prebuilt voices from https://ai.google.dev/gemini-api/docs/speech-generation#voices, label "Name (style)". Retry a limit at most 3 times, only for waits up to 60 s.
- [ ] **Step 4:** `pytest tests/test_tts.py tests/test_bridge.py -q` passes; ruff is clean.
- [ ] **Step 5:** Commit `feat(tts): speak with Gemini or a local server`.

### Task 5: Dub audio files, word times and the mixed track

**Files:** Create `engine/media/dub.py`, `tests/test_dub.py`.

**Interfaces — Consumes:** Tasks 1, 2, 4; `transcribe()`; `retime_words`, `approximate_words`. **Produces:**
```python
def audio_name(text: str, voice: str, speaker: Speaker, language: str) -> str     # "<16 hex>.wav"
def voice_sentence(s: Sentence, voice: str, speaker: Speaker, language: str, folder: Path) -> None  # sets audio, duration, clears words
def time_words(sentences: list[Sentence], language: str, folder: Path, settings: Settings) -> None  # sets words
def dub_track(plan: EditPlan, tmap: TimeMap, folder: Path, out_dir: Path) -> Path | None
```

- [ ] **Step 1: Failing tests** with a fake speaker returning a generated tone (reuse the `_wav` idea from `test_ffmpeg_render.py`):
  - The file is 48 kHz mono 16-bit, `duration` is within 0.05 s of the tone even with 0.5 s of silence on each side, and a second call doesn't speak again.
  - Bytes that aren't audio raise `RuntimeError` and leave nothing in the folder.
  - `time_words` with `transcribe` patched: matching words get the recognised times relative to their own sentence, for two sentences; unrelated words, or `transcribe` raising, spread them over the whole audio.
  - `dub_track`: length equals `tmap.duration` within 0.02 s; sound where the sentences are and silence between them; a sentence at speed 1.3 lasts `duration / 1.3`; the same plan reuses the file; no audio gives `None`.
- [ ] **Step 2:** `pytest tests/test_dub.py -q` fails.
- [ ] **Step 3: Implement.** Convert every reply with FFmpeg to that format, trimming silence below -50 dB on both ends, writing to a temporary name first. `time_words` joins the files with 0.5 s between them and calls `transcribe` once with `replace(settings, use_cache=False, language=language[:2])`, then `retime_words` per sentence; below half of the words recognised, use `approximate_words`. `dub_track` uses `place()`, `atempo`, `adelay`, `amix=normalize=0`, then pads and trims to the total; its name is a hash of files, placements and total.
- [ ] **Step 4:** Tests pass; ruff is clean.
- [ ] **Step 5:** Commit `feat(dub): build the dubbed track of a clip`.

### Task 6: Rendering with the dub

**Files:** Modify `engine/render/ffmpeg_render.py`, `tests/test_ffmpeg_render.py`.

**Interfaces — Consumes:** `dub_track`, `sync_sentences`, `state`, `place`. **Produces:** `render_plan(..., dub_folder: Path | None = None)`; `dubbing.check_ready(plan: EditPlan, tmap: TimeMap, folder: Path | None) -> None`.

- [ ] **Step 1: Failing tests** (the sample's original tone is 440 Hz; dub with 1000 Hz and compare energy per frequency with numpy):
  - Muted original: only 1000 Hz, at the sentence's position; audio and video lengths differ by less than 0.05 s.
  - `original_db=-10`: both frequencies are present.
  - `translation.audio=False`: only 440 Hz.
  - A video without audio still gets the dub.
  - With a removed part and `proof=True`: it works, and the dub is in place.
  - Pending text, a missing audio file, or `overflow` raise `RuntimeError`, and no output file exists. The overflow message is `A frase “{first 40 characters}…” não cabe no corte. Encurte o texto ou estenda o fim do corte.`
- [ ] **Step 2:** `pytest tests/test_ffmpeg_render.py -q`: the new tests fail.
- [ ] **Step 3: Implement.** With a dub, add the track as one more input after the video pieces. The original either gets `volume` and is mixed (`amix=inputs=2:duration=first:normalize=0`) or isn't used at all. Volume, normalization and fades then run on the mix as today. `check_ready` runs before FFmpeg whenever the translation is active: texts are always required, audio only when `audio` is on. An edited sentence that is `outdated` is accepted.
- [ ] **Step 4:** The whole file passes, old tests included; ruff is clean.
- [ ] **Step 5:** Commit `feat(render): mix the dubbed voice into the video`.

### Task 7: Completing what is missing

**Files:** Create `engine/edit/localize.py`, `tests/test_localize.py`.

**Interfaces — Consumes:** Tasks 1-5. **Produces:**
```python
@dataclass class Job: plan: EditPlan; title: str = ""; description: str = ""; hashtags: list[str] = []; error: str = ""
def complete(jobs: list[Job], settings: Settings, folder: Path, spoken: str = "", log=print,
             progress=None, cancel_event=None, save: Callable[[Job], None] = lambda job: None) -> None
```

- [ ] **Step 1: Failing tests** with a fake AI and speaker that record the order of calls:
  - Two clips: every translation comes before any voice; shortening comes after all voices; then only shortened sentences are voiced again.
  - A second run makes no calls. After changing one sentence's text and clearing its audio, one voice call and no translation.
  - A sentence that never fits is shortened twice, not more. An `edited` one is never shortened or retranslated, even when outdated.
  - The speaker failing on sentence 3 raises; sentences 1 and 2 were saved; running again voices only the rest.
  - `audio=False`: no voice calls. Engine and voice are stored in the translation on the first run and don't follow later changes in settings.
  - `overflow` sets that job's `error` and the other job finishes.
  - AI set to `none`: `RuntimeError("Traduzir precisa de uma IA. Escolha Gemini ou um servidor em Configurações.")`. It isn't raised when every text already exists.
  - `test_forced_language_is_explained`: `spoken="pt"` with target `pt-BR` raises `A transcrição está marcada como português, o mesmo idioma da tradução. Se o vídeo está em outro idioma, escolha-o em Origem e analise de novo.`
  - A cancelled event stops before the next call.
- [ ] **Step 2:** `pytest tests/test_localize.py -q` fails.
- [ ] **Step 3: Implement.** Order: `plan.translation.sentences = sync_sentences(plan)`; translate pending and automatic outdated ones, plus the post when `title` is empty; voice; up to `MAX_SHORTENED` rounds of shorten and voice; `time_words` for sentences without words; `check_ready`. A new text clears `audio`, `duration` and `words`; a new translation also resets `shortened`. Close the AI on cancel with `_closed_on_cancel`. Call `save(job)` after each clip's texts and each voice. Progress counts sentences, with details like `Dublando frase 3/12`.
- [ ] **Step 4:** Tests pass; ruff is clean.
- [ ] **Step 5:** Commit `feat(edit): translate and dub clips in one resumable step`.

### Task 8: Bridge commands

**Files:** Modify `engine/interfaces/bridge.py`, `engine/core/projects.py`, `desktop/app.go`, `desktop/frontend/wailsjs/go/main/App.js` and `App.d.ts`, `tests/test_bridge.py`.

**Interfaces — Produces:**
- `ProjectStore.dub_dir(pid: str) -> Path` (`<project>/dub`).
- Job `translate` `{items: [{clip, plan}], settings}`: emits `translated` with `{"clip_id", "translation"}` on each save, progress stage `translate`. Go: `func (a *App) Translate(req map[string]any) error`, like `Render`.
- Request `plan_dub` `{plan, settings}` returns `{"sentences": [...], "states": {id: {"state", "speed", "flag"}}, "file": name or ""}`; the file is in the preview folder.
- Request `list_voices` `{settings, language, engine}` returns `{"voices": [...]}`.
- Request `test_voice` `{settings, language, engine, voice}` returns `{"ok", "message", "file"}`, saying `Esta é a voz dos seus vídeos.` in the target language.

- [ ] **Step 1: Failing tests** with the `client` fixture, patching the AI and the speaker:
  - `translate`, then `plan_dub`, `plan_ass` (contains the translated words) and `plan_proof` all work; reopening the project keeps the translation.
  - Rendering a clip whose translation is on but empty completes it first. The file name and the JSON use the translated title, description and hashtags.
  - Two clips, one with overflow: the other is rendered, then an `error` event names the failing clip.
  - `render_engine: "moviepy"` with an active translation gives `O motor MoviePy não faz tradução nem dublagem. Use o FFmpeg em Configurações.`
  - `test_result_goes_to_its_own_project`: with the speaker blocked, `open_project` of another project is refused as busy; if `_project` is replaced anyway, the second project isn't changed.
  - Opening a project deletes audio files no plan mentions and keeps the rest.
  - `test_voice` with nothing listening returns `ok: false` and a readable message.
- [ ] **Step 2:** `pytest tests/test_bridge.py -q`: the new tests fail.
- [ ] **Step 3: Implement.** `_handle_render` completes all active items together before the first render, passes `dub_folder`, and collects failures to raise after the rest. Take the project id when the job starts and save only to it. `plan_dub`, `list_voices` and `test_voice` run in `_quick`. `plan_frame` and `plan_proof` pass the project's dub folder.
- [ ] **Step 4:** `pytest -q` passes in full; `go vet ./... && go test ./...` in `desktop` passes (it needs a built frontend: run `npm run build` in `desktop/frontend` first).
- [ ] **Step 5:** Commit `feat(bridge): translate, dub and preview from the app`.

### Task 9: Editor state

**Files:** Modify `desktop/frontend/src/app/core/models/plan.models.ts`, `studio.models.ts`, `core/services/bridge.service.ts`, `features/editor/editor.service.ts`, `plan-ops.ts`, `plan-ops.test.ts`.

**Interfaces — Consumes:** Task 8. **Produces:**
```ts
// plan.models.ts: Sentence and Translation, same fields as Python; EditPlan.translation?: Translation | null
// plan-ops.ts
export function mergeTranslation(current: Translation, done: Translation): Translation
export function editSentence(list: Sentence[], id: string, text: string): Sentence[]  // edited, clears audio/duration/words
export function withVoice(t: Translation, engine: string, voice: string): Translation // clears every audio
export function dubDrift(playedFrom: number, startedAt: number, now: number, expected: number): number
// editor.service.ts
readonly dub: Signal<DubInfo | null>   // answer of plan_dub
setTranslation(patch: Partial<Translation>, key?: string): void
setSentence(id: string, text: string): void         // then translates this clip again
translate(ids: string[]): Promise<void>
applyTranslationToSelected(): void
// bridge.service.ts
translate(items: RenderItem[]): Promise<void>; listVoices(...); testVoice(...)
```

- [ ] **Step 1: Failing tests** in `plan-ops.test.ts`:
  - `mergeTranslation` keeps the current `captions`, `audio`, `engine`, `voice` and `original_db` when they are set, and a current `edited` sentence whose text differs from the finished one; it takes everything else from `done`.
  - `editSentence` marks only that sentence and clears its audio; the same text returns the same list.
  - `withVoice` clears all audio; the same engine and voice returns the same object.
  - `dubDrift(2, 10, 11.5, 3.6)` is 0.1 within 1e-9.
- [ ] **Step 2:** `npm test` in `desktop/frontend` fails.
- [ ] **Step 3: Implement.** Ask `plan_dub` from an effect like the captions script one, debounced 150 ms, keyed by cuts, captions and translation; add `translation` to the captions script key too. `setTranslation` starts from `{language: settings.target_language, ...}` when there is none. `applyTranslationToSelected` copies language, engine, voice, `original_db`, `captions` and `audio`, never sentences; changing language clears sentences and post texts. The `translated` event updates the plan without an undo step.
- [ ] **Step 4:** `npm test` and `npm run build` pass.
- [ ] **Step 5:** Commit `feat(editor): keep translations in the editor state`.

### Task 10: Hearing the dub in the preview

**Files:** Modify `desktop/frontend/src/app/features/editor/preview-stage.ts`.

**Interfaces — Consumes:** `editor.dub()`, `dubDrift`, `toOutput`.

- [ ] **Step 1: Implement.** Split the audio graph: players → `original` gain → `master` gain → output, and the dub → `master`. `master` takes today's volume and mute; `original` is 1 without a dub, 0 when `original_db` is null, else `10^(db/20)`. Load `/cache/<file>` with `fetch` and `decodeAudioData` whenever the file changes, ignoring late answers. While playing, start an `AudioBufferSourceNode` at `toOutput(cuts, t)` and restart it when the drift passes 0.08 s; stop it on pause, seek and destroy. A failed load goes to the log as a warning.
- [ ] **Step 2:** `npm run build` passes.
- [ ] **Step 3: Check in the app** (`wails dev` in `desktop`, with `SEMENTE_CACHE_DIR` and `SEMENTE_DATA_DIR` set to temporary folders): play, pause, seek, play across a removed part, switch clips, and turn the dub off. The dub starts within a frame or two of its sentence and is never heard twice.
- [ ] **Step 4:** Commit `feat(editor): play the dub in the live preview`.

### Task 11: The "Idioma" tab

**Files:** Create `desktop/frontend/src/app/features/editor/language-panel.ts`. Modify `inspector.ts`, `desktop/frontend/src/editor.css`.

**Interfaces — Consumes:** Task 9. **Produces:** `LanguagePanelComponent`, selector `app-language-panel`; section id `language`, between Visual and Publicação.

- [ ] **Step 1: Implement**, reusing the existing segmented buttons, slider, `cap-row` and `insp-warning`:
  - Controls in the spec's order: "Traduzir para", "Legendas" (Original | Traduzidas), "Áudio" (Original | Dublado), "Voz" with "Ouvir", "Som original" (-40 to 0 dB, with "Mudo" at the lowest end), "Traduzir e dublar", "Usar nos cortes marcados". The main button reads "Traduzir" when audio is Original. Voz and Som original only show with Dublado. When no voices can be listed, Voz is a text field.
  - Each sentence: output time (click to seek), original text, editable translation, and one status: "aguardando", "ok", "acelerada 1,12x", "atrasa a próxima", "não cabe: encurte", "o original mudou".
  - With the AI off, the button is disabled and shows "Traduzir precisa de uma IA. Escolha uma em Configurações." While a job runs, controls that start work are disabled.
  - Legendas with translation on: "Este corte usa legendas traduzidas. Edite o texto na aba Idioma." with a button to go there.
  - Publicação edits the translated title, description and hashtags when the translation is active, saying so.
  - Every control has a visible label; status isn't shown by colour alone.
- [ ] **Step 2:** `npm run build` passes.
- [ ] **Step 3: Check in the app** at the smallest window size: five tabs fit, long sentences wrap, every status reads clearly, undo works for text and choices.
- [ ] **Step 4:** Commit `feat(editor): add the language tab`.

### Task 12: Voice settings and video language

**Files:** Modify `settings-view.ts`, `source-view.ts`, `studio.models.ts` (defaults).

- [ ] **Step 1: Implement.** "Voz e tradução" panel after "Transcrição": target language, engine (Gemini | Servidor local), then address, model, key and voice for the server, or model and voice for Gemini (which uses the key from the AI panel), and "Testar voz", which plays the sample or shows the message. In Origem: "Idioma do vídeo" with Automático, Português, Inglês, Espanhol, Francês, Italiano and Alemão, bound to `settings().language` (Automático is `null`) and keeping any other code already set as an extra option.
- [ ] **Step 2:** `npm test && npm run build` pass.
- [ ] **Step 3: Check in the app:** test with the local API on, then with a wrong address; restart and see the settings kept.
- [ ] **Step 4:** Commit `feat(settings): choose voices and the video language`.

### Task 13: Real check and documentation

**Files:** Modify `README.md`, `README.en.md`, `docs/ROADMAP.md`.

- [ ] **Step 1:** With temporary cache and data folders and the local API, take one English clip of 30-60 s from analysis to video: translate with `qwen3.5-9b`, voice with `pm_alex`. Listen to the result and check pace, sync, captions and mix. Record the time each stage took. Tune the numbers in `dubbing.py` only if something sounds wrong, updating tests and spec.
- [ ] **Step 2:** Ask the user before running the same clip with Gemini, since it uses their quota.
- [ ] **Step 3:** Document the feature, the new variables and both voice engines in the READMEs. In the roadmap, add the item as done and record the exception to decision 3.
- [ ] **Step 4:** `pytest -q`, `ruff check engine tests installer`, `npm test`, `npm run build`, `go vet ./...` and `go test ./...` all pass.
- [ ] **Step 5:** Commit `docs: explain translated captions and dubbing`.
