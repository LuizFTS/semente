"""Ask an LLM (Gemini or any OpenAI-compatible API) for the best Shorts in a transcript."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Protocol

from engine.ai.clips import Clip, parse_clips, select_best, validate_clip
from engine.ai.heuristic import pick_clips
from engine.core.cache import is_fresh, prune_expired
from engine.core.config import Settings

# The transcript goes first and the instructions last: if a local server's context is too small
# it drops the start of the prompt, and the instructions must survive.
PROMPT = """Atue como um editor de vídeo profissional especializado em cortes de pregações da Palavra (sermões, estudos bíblicos e mensagens cristãs) para YouTube Shorts, TikTok e Reels.
Esta é a transcrição de uma pregação, com marcações de tempo em segundos ([início-fim] texto):

<transcricao>
{transcript}
</transcricao>

Encontre os {count} melhores trechos da pregação para Shorts edificantes e de alto impacto, de {min_s:g} a {max_s:g} segundos.

Regras editoriais e técnicas:
- Unidade de sentido completa: cada trecho deve começar com um gancho forte (uma pergunta reflexiva, verdade bíblica, declaração de impacto ou início de uma ilustração/versículo) e TERMINAR com uma conclusão clara (fechamento do raciocínio, aplicação prática ou frase final marcante).
- Fidelidade ao contexto: nunca corte uma frase pela metade nem isole uma afirmação que perca ou distorça o sentido bíblico/teológico da mensagem.
- Priorize momentos de clareza, exortação edificante, consolo, sabedoria prática ou revelação da Palavra que falem diretamente ao coração do ouvinte.
- Bordas limpas: comece no início de uma frase completa (de preferência após uma pausa) e termine após uma frase completa encerrada com ponto final, exclamação ou interrogação — evitando cortes secos no meio de uma explicação.
- Cada trecho deve durar entre {min_s:g} e {max_s:g} segundos ("end" - "start").
- Os trechos não podem se sobrepor.
- "start" e "end" são números em segundos, dentro da transcrição.
- "score" é o potencial de impacto e engajamento de 1 a 10.
- "title" deve ser chamativo, claro e edificante (sem sensacionalismo desrespeitoso), no mesmo idioma da transcrição.
- "reason", "description" e "hashtags" (ex.: ["#pregacao", "#palavradedeus", "#fe", "#shorts"]) no mesmo idioma da transcrição.

Responda APENAS com JSON válido, sem texto adicional, neste formato:
{{"clips": [{{"title": "Título edificante e chamativo", "start": 120.5, "end": 155.0, "score": 9,
"reason": "Por que este trecho toca e faz sentido completo", "description": "Descrição inspiradora para YouTube/TikTok/Reels",
"hashtags": ["#pregacao", "#palavradedeus", "#shorts"]}}]}}
"""

RETRY = """
Sua resposta anterior não era válida:
{errors}
Responda novamente APENAS com o JSON, corrigindo esses problemas.
"""

_CLIP_FIELDS = {
    "title": {"type": "string"},
    "start": {"type": "number"},
    "end": {"type": "number"},
    "score": {"type": "number"},
    "reason": {"type": "string"},
    "description": {"type": "string"},
    "hashtags": {"type": "array", "items": {"type": "string"}},
}


def clips_schema(strict: bool = True) -> dict:
    """JSON Schema of the answer. ``strict`` adds ``additionalProperties: false`` (OpenAI strict mode)."""
    item = {"type": "object", "properties": _CLIP_FIELDS, "required": list(_CLIP_FIELDS)}
    root = {
        "type": "object",
        "properties": {"clips": {"type": "array", "items": item}},
        "required": ["clips"],
    }
    if strict:
        item["additionalProperties"] = False
        root["additionalProperties"] = False
    return root


class Backend(Protocol):
    name: str

    def complete(self, prompt: str) -> str: ...


class GeminiBackend:
    def __init__(self, settings: Settings):
        if not settings.gemini_api_key:
            raise RuntimeError(
                "Falta GEMINI_API_KEY. Defina-a no ambiente ou em um arquivo .env, "
                "ou use um modelo local com --backend openai."
            )
        from google import genai
        from google.genai import types

        self.name = settings.gemini_model
        # Explicit 120s HTTP timeout prevents hanging indefinitely on stalled API requests.
        self._client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(timeout=120_000),
        )
        self._config = types.GenerateContentConfig(
            temperature=settings.temperature,
            response_mime_type="application/json",
            response_json_schema=clips_schema(strict=False),
        )

    def complete(self, prompt: str) -> str:
        response = self._client.models.generate_content(model=self.name, contents=prompt, config=self._config)
        return response.text or ""


# Structured output, best first. Servers that reject one (HTTP 400) get the next one.
_RESPONSE_FORMATS = [
    {"type": "json_schema", "json_schema": {"name": "shorts", "schema": clips_schema(), "strict": True}},
    {"type": "json_object"},
    None,
]


class OpenAIBackend:
    def __init__(self, settings: Settings):
        from openai import OpenAI

        self.name = settings.openai_model
        self._temperature = settings.temperature
        # Local models on long transcripts can be slow, so allow a generous timeout.
        self._client = OpenAI(
            base_url=settings.openai_base_url,
            api_key=settings.openai_api_key,
            timeout=7200,
        )
        self._format = 0

    def complete(self, prompt: str) -> str:
        import openai

        kwargs = dict(
            model=self.name,
            messages=[{"role": "user", "content": prompt}],
            temperature=self._temperature,
        )
        while True:
            response_format = _RESPONSE_FORMATS[self._format]
            try:
                if response_format is None:
                    response = self._client.chat.completions.create(**kwargs)
                else:
                    response = self._client.chat.completions.create(**kwargs, response_format=response_format)
                return response.choices[0].message.content or ""
            except openai.BadRequestError:
                if response_format is None:
                    raise
                self._format += 1  # remembered for the next calls


def make_backend(settings: Settings) -> Backend:
    if settings.backend == "gemini":
        return GeminiBackend(settings)
    if settings.backend == "openai":
        return OpenAIBackend(settings)
    raise ValueError(f"Backend não suportado: {settings.backend!r} (use 'gemini' ou 'openai')")


def check_backend(settings: Settings) -> dict:
    """Try the configured AI for real and explain what is wrong in plain words.

    Returns ``{"ok", "message", "models", "seconds"}`` plus ``base_url`` when a working address
    different from the configured one was found (typically a missing ``/v1``).
    """
    if settings.backend == "none":
        return {"ok": True, "message": "Modo sem IA: nada para conectar.", "models": [], "seconds": 0.0}
    found: dict = {"ok": False, "message": "", "models": [], "seconds": 0.0}
    if settings.backend == "openai":
        import httpx

        base = settings.openai_base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {settings.openai_api_key}"}
        for url in dict.fromkeys([base, base if base.endswith("/v1") else f"{base}/v1"]):
            try:
                reply = httpx.get(f"{url}/models", headers=headers, timeout=8)
            except httpx.TransportError as exc:
                found["message"] = f"Nada respondeu em {url}. O servidor está ligado? ({type(exc).__name__})"
                return found
            if reply.status_code in (401, 403):
                found["message"] = f"O servidor em {url} recusou a chave de API."
                return found
            try:
                models = sorted(str(m["id"]) for m in reply.json()["data"])
            except (ValueError, KeyError, TypeError):
                continue
            found["models"] = models
            if url != base:
                found["base_url"] = url
                settings = replace(settings, openai_base_url=url)
            if models and settings.openai_model not in models:
                found["message"] = f"Conectado, mas o modelo “{settings.openai_model}” não está no servidor. Escolha um da lista."
                return found
            break
    started = time.monotonic()
    try:
        answer = make_backend(settings).complete(_CHECK_PROMPT)
        parse_clips(answer)
    except ValueError:
        found["message"] = "O modelo respondeu, mas não no formato JSON pedido. Tente outro modelo."
        return found
    except Exception as exc:
        found["message"] = f"A IA respondeu com erro: {str(exc)[:300]}"
        return found
    seconds = time.monotonic() - started
    found.update(ok=True, seconds=round(seconds, 1), message=f"Funcionando: {settings.llm_model} respondeu em {seconds:.1f}s.")
    return found


_CHECK_PROMPT = PROMPT.format(
    count=1,
    min_s=10,
    max_s=30,
    transcript="[0.0-9.0] Você já sentiu medo do futuro?\n[9.0-21.0] A fé não elimina o medo, ela caminha apesar dele.",
)


def format_transcript(segments: list[dict]) -> str:
    return "\n".join(f"[{seg['start']:.1f}-{seg['end']:.1f}] {seg['text'].strip()}" for seg in segments)


def chunk_segments(segments: list[dict], max_chars: int, overlap_seconds: float = 60) -> list[list[dict]]:
    """Split segments into chunks whose formatted text fits in ``max_chars``.

    Consecutive chunks overlap by about ``overlap_seconds`` so a good clip that crosses a
    boundary is still seen whole by one of them.
    """
    chunks: list[list[dict]] = []
    current: list[dict] = []
    size = 0
    for seg in segments:
        line = len(seg["text"]) + 20
        if current and size + line > max_chars:
            chunks.append(current)
            boundary = current[-1]["end"]
            current = [s for s in current if s["start"] >= boundary - overlap_seconds]
            # Never carry over so much that the next chunk can't make progress.
            while current and sum(len(s["text"]) + 20 for s in current) > max_chars // 2:
                current.pop(0)
            size = sum(len(s["text"]) + 20 for s in current)
        current.append(seg)
        size += line
    if current:
        chunks.append(current)
    return chunks


def _ask(
    backend: Backend,
    segments: list[dict],
    count: int,
    settings: Settings,
    duration: float | None,
    log,
) -> list[Clip]:
    prompt = PROMPT.format(
        count=count,
        min_s=settings.min_seconds,
        max_s=settings.max_seconds,
        transcript=format_transcript(segments),
    )
    errors: list[str] = []
    for attempt in range(2):
        answer = backend.complete(prompt if attempt == 0 else prompt + RETRY.format(errors="\n".join(errors)))
        try:
            proposed = parse_clips(answer)
        except ValueError as exc:
            errors = [f"- {exc}"]
            log(f"Resposta inválida, tentando novamente… ({exc})")
            continue
        valid, errors = [], []
        for clip in proposed:
            problems = validate_clip(clip, duration, settings.min_seconds, settings.max_seconds)
            if problems:
                errors.append(f"- {clip.start:g}-{clip.end:g}: " + "; ".join(problems))
            else:
                valid.append(clip)
        if valid:
            return valid
        log("Nenhum trecho válido, tentando novamente…\n" + "\n".join(errors))
    return []


def clips_cache_path(segments: list[dict], settings: Settings) -> Path:
    transcript_sig = hashlib.sha1(format_transcript(segments).encode("utf-8")).hexdigest()[:16]
    key = json.dumps(
        [
            settings.backend,
            settings.llm_model,
            settings.count,
            round(settings.min_seconds, 2),
            round(settings.max_seconds, 2),
            settings.effective_chunk_chars,
            transcript_sig,
        ],
        sort_keys=False,
    ).encode("utf-8")
    digest = hashlib.sha1(key).hexdigest()[:14]
    return settings.cache_dir / "clips" / f"{digest}.json"


def find_clips(
    segments: list[dict],
    settings: Settings,
    duration: float | None = None,
    backend: Backend | None = None,
    log=print,
) -> list[Clip]:
    """Return up to ``settings.count`` valid, non-overlapping clips, best first."""
    if backend is None and settings.backend == "none":
        log("Escolhendo trechos sem IA (frases completas, pausas e palavras-chave)...")
        return pick_clips(segments, settings.count, settings.min_seconds, settings.max_seconds)

    use_disk_cache = backend is None and settings.use_cache and settings.cache_ttl_days > 0
    cached_file = clips_cache_path(segments, settings) if use_disk_cache else None
    if cached_file is not None and is_fresh(cached_file, settings.cache_ttl_days):
        try:
            items = json.loads(cached_file.read_text(encoding="utf-8"))
            clips = [Clip(**item) for item in items]
            if clips:
                log(f"Propostas da IA em cache ({settings.llm_model}, válido por {settings.cache_ttl_days:g} dia(s))")
                return clips
        except (OSError, TypeError, ValueError):
            pass

    backend = backend or make_backend(settings)
    chunks = chunk_segments(segments, settings.effective_chunk_chars)
    log(f"Consultando {backend.name} ({len(chunks)} bloco{'s' if len(chunks) > 1 else ''})...")
    candidates: list[Clip] = []
    for i, chunk in enumerate(chunks, 1):
        if len(chunks) > 1:
            log(f"   bloco {i}/{len(chunks)}: {chunk[0]['start']:.0f}s-{chunk[-1]['end']:.0f}s")
        candidates += _ask(backend, chunk, settings.count, settings, duration, log)
    result = select_best(candidates, settings.count)

    if cached_file is not None and result:
        try:
            cached_file.parent.mkdir(parents=True, exist_ok=True)
            prune_expired(cached_file.parent, settings.cache_ttl_days)
            cached_file.write_text(
                json.dumps([c.to_dict() for c in result], ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass
    return result
