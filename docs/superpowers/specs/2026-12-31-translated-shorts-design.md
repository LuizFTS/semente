# Translated captions and dubbed audio

Status: waiting for approval. Items marked **(call)** were proposed by Claude, not requested.

## Intent

From a video in English, produce Shorts that a Portuguese-speaking audience can follow: captions in
their language and, optionally, a dubbed voice. The voice comes from Gemini TTS or from a TTS server
running on the user's computer. (The audience is our reading of the request.)

## Goals

- Per clip, choose original or translated captions, and original or dubbed audio, independently.
- Review and correct the translation in the editor before rendering.
- What plays in the editor is what the render produces, for captions and dub alike.
- Work fully offline with the user's local API (text and voice), or with Gemini.

## Non-goals

- Lip sync, several speakers with different voices, separating the voice from the music.
- Cloning a voice inside Semente. Voices already saved in the local API can be selected.
- Bundling a TTS engine in the installer.
- The CLI, the MoviePy engine and the Tkinter interface. **(call)** MoviePy refuses a translated clip
  with a clear message instead of ignoring the translation.

## Anti-goals

- Rendering the original voice, or an incomplete dub, without saying so.
- Losing corrections made by hand, to the original captions or to the translation.
- Cutting a dubbed word or letting two sentences overlap.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Each sentence is dubbed separately, starting with the original one | In sync, cheap to correct. Tone can vary; more requests |
| B | Whole clip in one take | Natural flow, fewer requests. Drifts from the picture; any fix redoes the clip |
| C | Video slowed or frozen to follow the voice | Speech never rushed. Odd movement, largest change to editor and render |

Luiz chose A: gestures, slides and captions stay aligned, and a fix redoes one sentence.

## What the user sees

**Origem.** A video language selector (automatic, Portuguese, English, Spanish...), starting from the
current setting. The sample configuration forces Portuguese, which ruins English transcripts. **(call)**

**Edição, new "Idioma" tab** in the panel on the right, using the existing controls:

```text
 Legendas | Quadro | Visual | Idioma | Publicação

 Traduzir para   [ Português (BR)  v ]
 Legendas        ( Original | Traduzidas )
 Áudio           ( Original | Dublado )
 Voz             [ pm_alex         v ]  [Ouvir]
 Som original    [----o-----------]  mudo
 [ Traduzir e dublar ]  [ Usar nos cortes marcados ]

 0:00  For God so loved the world
       [ Porque Deus amou o mundo de tal maneira ]   ok
 0:04  and this is what we forget
       [ e é disso que nós esquecemos            ]   acelerada 1,12x
 0:07  ...
       [ ...                                     ]   ! não cabe: encurte
```

- Changing a sentence's text redoes only that sentence's voice.
- With translated captions on, the Legendas tab points to this list, where the text is edited.
  Original captions and their corrections stay stored and return when switching back. **(call)**
- "Usar nos cortes marcados" applies the language, voice and choices to every selected clip.
- Publicação shows and edits the translated title, description and hashtags when captions or audio
  are translated. They also name the file and go into the metadata JSON.

**Configurações, new "Voz" group.** Engine (Gemini or local server), server address, model, default
voice, target language, and a test button that plays a short sentence or explains what is wrong.

## Rules

### Translation

- Uses the AI already configured for choosing clips (Gemini or any OpenAI-compatible server). In "no
  AI" mode the action is disabled and says why. This is a deliberate exception to roadmap decision 3.
- The source is the clip's current captions, so transcription fixes count. Sentences that are very
  short are joined to a neighbour; very long ones are split at a pause.
- All sentences of a clip go together, for context, and come back by number. Each one carries a
  length target from the time available. The prompt asks for natural speech, faithful to what was
  said, with nothing added.
- Target languages: Portuguese (BR, default), Spanish, English, French, Italian and German. The
  caption font only covers the Latin alphabet. **(call)**

### Fitting the voice

The time available runs from the start of a sentence to the start of the next (or the clip's end),
measured in the final video, after removed parts.

1. If the voice fits, it plays at its natural pace.
2. If it needs more than 1.15x, ask for a shorter translation, at most twice. Text edited by hand is
   never rewritten.
3. Speed it up, keeping the pitch, to at most 1.3x.
4. If it still runs over, the next sentence starts late and recovers in the next pauses. The sentence
   is flagged.
5. If the voice would pass the end of the clip, that clip doesn't render. The message names the
   sentence and suggests shortening it or extending the clip.

The numbers are starting points to tune by ear. **(call)**

### Captions

- With a dub, words are timed from the dubbed audio using the installed Whisper. If recognition
  doesn't match the text, words are spread over the spoken stretch by length.
- Without a dub, words are spread by length over the original sentence.
- Style, words per caption and animation work as they do today.

### Original sound

Muted by default under the dub, with a slider to bring it back. Music and audience go with it.
Volume, normalization and fades apply to the final mix. A video with no sound can still be dubbed.

### Changing the clip afterwards

- A sentence removed from the clip is skipped. One partly removed, or whose original text changed, is
  marked outdated; new sentences are marked pending.
- Rendering first completes pending and outdated automatic sentences, showing progress.
- Text edited by hand is kept when it becomes outdated, with a warning.

### Failures

- An error stops that clip and says why. Sentences already done are kept, so trying again continues
  from there.
- When Gemini reports a limit, wait the time it asks if short; otherwise stop with an explanation.
- Everything can be cancelled.

## Constraints for the builder

- **Plan** (`engine/edit/plan.py`): the translation is a new optional part of the plan: language,
  choices, voice, original volume, sentences and post texts. Sentence times are source times, like
  everything else. Existing plans must open unchanged.
- **One dub track:** the engine lays the sentences out on a single WAV in output time. The editor
  plays that file and the render mixes the same file, so they can't differ. The preview plays in
  source time, so dubbed captions need the inverse of `TimeMap.to_output`.
- **Audio files** live in the project's folder, named by a hash of text, voice, engine, model and
  language. They are reused, don't expire with the cache, and go away with the project. The preview
  gets copies through the existing `/cache/` route.
- **Local server:** `POST {base}/audio/speech`, OpenAI format, WAV back. `language` is an extension:
  if a server rejects it, retry without it. Voices come from `GET {base}/voices` when it exists,
  otherwise the name is typed. Use generous timeouts (the first voice can take 2 minutes).
- **Model swaps:** the user's 8 GB GPU holds text or voice, not both. For several clips: translate
  everything, voice everything, shorten all the long sentences together, then voice those.
- **Gemini:** `google-genai` is already a dependency. Default to `gemini-3.8-flash-tts`, editable.
  Daily limits depend on the account and weren't confirmed; assume they can be hit.
- No new packages in the installer.
- Interface text in Portuguese, code and comments in English, as today.

## Testing

- Automated, with fake AI and voice servers: sentence splitting, fitting rules, late starts, removed
  parts, outdated marks, hand edits kept, old plans, retries, resume after failure, caption timing.
- A real FFmpeg render checks that the dub is present, positioned and as long as the video.
- Tests use an isolated cache and data folder, never the user's.
- Manual: one real English clip with the local API and, with Luiz's go-ahead, one with Gemini.

## Left to the builder

Module layout, names, prompt wording, how short and long sentences are joined or split, and how the
preview keeps the dub in step with the video. Update both READMEs and the roadmap at the end.
