"""Separate a transcript into clips and grade them with an LLM (Gemini, OpenAI, Anthropic or a compatible server)."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from engine.ai.clips import (
    Clip,
    extract_json,
    final_score,
    overlaps,
    read_hashtags,
    select_best,
    split_approved,
    strip_thinking,
)
from engine.ai.heuristic import Sentence, fit_duration, pick_clips, split_sentences
from engine.core.cache import is_fresh, prune_expired
from engine.core.config import Settings

# Prompts put the text first and the instructions last: if a local server's context is too small
# it drops the start of the prompt, and the instructions must survive.
SPLIT_PROMPT = """Atue como um editor de vídeo especializado em cortes de pregações (sermões, estudos bíblicos e mensagens cristãs) para YouTube Shorts, TikTok e Reels.
Esta é a transcrição de uma pregação. Cada linha é uma frase: [número | minuto:segundo] texto

<transcricao>
{text}
</transcricao>

Percorra a transcrição do começo ao fim e separe TODOS os trechos que funcionariam como um vídeo curto independente. Não escolha os melhores: eles serão avaliados depois. Liste todos, na ordem em que aparecem.

Regras:
- Cada trecho desenvolve UMA ideia completa: um ensino, uma ilustração, uma exortação, uma aplicação prática ou a explicação de um versículo.
- "first" é o número da primeira frase: a que abre a ideia e se entende sem o que foi dito antes.
- "last" é o número da última frase: a que conclui a ideia.
- Cada trecho dura entre {min_s:g} e {max_s:g} segundos. Confira pelos tempos das frases.
- Os trechos não se sobrepõem.
- Deixe de fora saudações, avisos, conversas com a plateia e partes sem conteúdo.
- "title": título curto e fiel ao conteúdo, no idioma da transcrição.

Responda APENAS com JSON válido, neste formato:
{{"clips": [{{"first": 12, "last": 19, "title": "Título do trecho"}}]}}
"""

# Asked for a number, small models copy the example or change their mind with the neighbours. They
# are far more reliable with objective questions, so the grades are computed from these answers.
QUESTIONS: dict[str, tuple[str, str, str]] = {
    "hook": (
        "A primeira frase se entende sozinha, sem depender do que foi dito antes?",
        "As primeiras frases trazem uma pergunta, uma afirmação forte, um conflito ou uma história?",
        "O assunto fica claro logo no começo?",
    ),
    "complete": (
        "A ideia principal é desenvolvida com explicação, exemplo ou argumento?",
        "O trecho chega a uma conclusão ou aplicação?",
        "A última frase encerra o assunto, sem parar no meio nem abrir outro?",
    ),
    "message": (
        "O trecho ensina uma verdade bíblica ou cristã de forma explícita?",
        "Dá para resumir a mensagem em uma única frase clara?",
        "A mensagem é aplicada à vida de quem ouve?",
    ),
    "impact": (
        "Fala de uma situação que muita gente vive?",
        "Confronta, consola ou encoraja diretamente quem ouve?",
        "Tem uma frase marcante, que alguém repetiria ou compartilharia?",
    ),
    "clarity": (
        "A fala segue uma linha só, sem se perder em desvios?",
        "Está livre de repetições que cansam?",
        "Quem não frequenta igreja entenderia?",
    ),
}
ANSWERS = {"sim": 10.0, "quase": 7.5, "pouco": 3.5, "nao": 0.0}

GRADE_PROMPT = """Você avalia trechos de pregações para virar vídeo curto (Shorts, TikTok, Reels). Quem assiste vê SOMENTE o trecho, sem conhecer o resto da mensagem. É fala transcrita automaticamente: ignore erros de transcrição.

{text}

Para cada trecho, primeiro aponte, no idioma do trecho e com até 15 palavras cada, o ponto mais forte ("strong") e o mais fraco ("weak"). Depois responda cada pergunta com "sim", "quase", "pouco" ou "nao". Seja exigente: "sim" só quando for claramente verdade.
{questions}

Responda APENAS com JSON válido, com um item para cada trecho, neste formato: {{"grades": [{{"id": 1, "strong": "...", "weak": "...", "hook1": "...", "hook2": "...", (e assim por diante, até "clarity3")}}]}}
"""

EDGES_PROMPT = """Estes trechos de uma pregação são candidatos a vídeo curto (Shorts, TikTok, Reels), mas podem começar ou terminar na frase errada. Cada linha é uma frase: [número | minuto:segundo] texto. As frases marcadas com * formam o trecho atual; as outras são o que vem antes e depois.

{text}

Para cada trecho, escolha o melhor começo e o melhor fim:
- "first": a frase que mais prende e se entende sozinha: uma pergunta, uma afirmação forte ou o início de uma história. Evite começar com "e", "então", "isso" ou no meio de uma explicação.
- "last": a frase que conclui a ideia com força. Não termine no meio do raciocínio nem depois que o assunto mudou.
- Pode encurtar, estender ou deslocar o trecho, usando só as frases mostradas. A duração deve ficar entre {min_s:g} e {max_s:g} segundos.
- Se o trecho atual já for o melhor, repita os números dele.

Responda APENAS com JSON válido, com um item para cada trecho:
{{"edges": [{{"id": 1, "first": 12, "last": 19}}]}}
"""

PUBLISH_PROMPT = """Estes trechos de uma pregação vão ser publicados como vídeos curtos (Shorts, TikTok, Reels).

{text}

Para cada trecho escreva, no idioma do trecho:
- "title": título chamativo, claro e edificante, fiel ao que é dito, sem sensacionalismo, com até 70 caracteres.
- "description": descrição inspiradora de uma ou duas frases.
- "hashtags": um texto só, com 35 a 45 hashtags separadas por vírgula, sem "#", sem repetir e sem espaços dentro delas, como "pregacao,palavradedeus,fe". Comece pelas mais específicas do trecho (assunto, livro e personagens da Bíblia, sentimento, necessidade de quem ouve) e termine com as mais gerais. Só as que têm relação com o que é dito.

Responda APENAS com JSON válido, com um item para cada trecho:
{{"posts": [{{"id": 1, "title": "Título", "description": "Descrição", "hashtags": "pregacao,fe"}}]}}
"""

RETRY = """
Sua resposta anterior não era válida: {error}
Responda novamente APENAS com o JSON, corrigindo esse problema.
"""


@dataclass(frozen=True, eq=False)
class Task:
    """One kind of question: the list the answer brings, its fields, and how creative to be."""

    name: str
    fields: dict[str, dict]
    temperature: float | None = None  # None: the configured one

    def schema(self, strict: bool = True) -> dict:
        """JSON Schema of the answer. ``strict`` adds ``additionalProperties: false`` (OpenAI strict mode)."""
        item: dict = {"type": "object", "properties": self.fields, "required": list(self.fields)}
        root: dict = {
            "type": "object",
            "properties": {self.name: {"type": "array", "items": item}},
            "required": [self.name],
        }
        if strict:
            item["additionalProperties"] = root["additionalProperties"] = False
        return root


_INT, _TEXT = {"type": "integer"}, {"type": "string"}
SPLIT = Task("clips", {"first": _INT, "last": _INT, "title": _TEXT}, temperature=0.2)
# Grades must not change from one run to the next.
_ANSWER = {"type": "string", "enum": list(ANSWERS)}
_ASKED = {f"{key}{n}": question for key, asked in QUESTIONS.items() for n, question in enumerate(asked, 1)}
GRADE = Task("grades", {"id": _INT, "strong": _TEXT, "weak": _TEXT, **dict.fromkeys(_ASKED, _ANSWER)}, temperature=0.0)
EDGES = Task("edges", {"id": _INT, "first": _INT, "last": _INT}, temperature=0.2)
PUBLISH = Task("posts", {"id": _INT, "title": _TEXT, "description": _TEXT, "hashtags": _TEXT})


class Backend(Protocol):
    name: str

    def complete(self, prompt: str, task: Task) -> str: ...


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
        self._temperature = settings.temperature

    def complete(self, prompt: str, task: Task) -> str:
        from google.genai import types

        config = types.GenerateContentConfig(
            temperature=self._temperature if task.temperature is None else task.temperature,
            response_mime_type="application/json",
            response_json_schema=task.schema(strict=False),
        )
        response = self._client.models.generate_content(model=self.name, contents=prompt, config=config)
        return response.text or ""


def _response_formats(task: Task) -> list[dict | None]:
    """Structured output, best first. Servers that reject one (HTTP 400) get the next one."""
    schema = {"name": task.name, "schema": task.schema(), "strict": True}
    return [{"type": "json_schema", "json_schema": schema}, {"type": "json_object"}, None]


# Used when a server cuts an answer at its own, lower default. Leaves room for models that think first.
_LONG_ANSWER = 8192


def api_base(url: str) -> str:
    """Base URL for the client, also accepting the full endpoint copied from a server's docs."""
    return url.strip().rstrip("/").removesuffix("/chat/completions").rstrip("/")


class OpenAIBackend:
    def __init__(self, settings: Settings):
        from openai import OpenAI

        self.name = settings.openai_model
        self._temperature: float | None = settings.temperature
        # Local models on long transcripts can be slow, so allow a generous timeout.
        self._client = OpenAI(
            base_url=api_base(settings.openai_base_url),
            api_key=settings.openai_api_key,
            timeout=7200,
        )
        self._format = 0
        self._max_tokens: int | None = None
        self._raise_limit = True

    def close(self) -> None:
        """Drop the connection: local servers stop generating when the client goes away."""
        self._client.close()

    def complete(self, prompt: str, task: Task) -> str:
        import openai

        kwargs = dict(model=self.name, messages=[{"role": "user", "content": prompt}])
        if self._temperature is not None:
            kwargs["temperature"] = self._temperature if task.temperature is None else task.temperature
        formats = _response_formats(task)
        # What the server turns out to need is remembered for the next calls.
        while True:
            response_format = formats[self._format]
            if response_format is not None:
                kwargs["response_format"] = response_format
            if self._max_tokens is not None:
                kwargs["max_tokens"] = self._max_tokens
            try:
                choice = self._client.chat.completions.create(**kwargs).choices[0]
            except openai.BadRequestError as exc:
                if self._temperature is not None and "temperature" in str(exc):
                    self._temperature = None  # models that think first only accept their own
                    kwargs.pop("temperature")
                    continue
                if re.search(r"context (size|length|window)", str(exc), re.IGNORECASE):
                    raise RuntimeError(
                        "O texto não cabe no contexto do modelo. Diminua as letras da transcrição por pedido "
                        f"(MAX_TRANSCRIPT_CHARS). Resposta do servidor: {exc}"
                    ) from exc
                if response_format is None:
                    raise
                self._format += 1
                kwargs.pop("response_format")
                continue
            if getattr(choice, "finish_reason", None) == "length" and self._raise_limit and self._max_tokens is None:
                self._max_tokens = _LONG_ANSWER
                continue
            return choice.message.content or ""


# Always given to the clients: otherwise they would follow OPENAI_BASE_URL, which here is the local server.
OPENAI_URL = "https://api.openai.com/v1"
ANTHROPIC_URL = "https://api.anthropic.com"


class AIError(RuntimeError):
    """A problem with the AI already explained in plain words."""


def _require_key(key: str | None, provider: str, variable: str) -> str:
    if not key:
        raise AIError(f"Falta a chave de API da {provider}. Informe-a em Configurações ou em {variable} no .env.")
    return key


@contextmanager
def _explained(sdk, provider: str, model: str) -> Iterator[None]:
    """Turn the errors of a provider's SDK (both share the same classes) into plain words."""
    try:
        yield
    except sdk.APITimeoutError as exc:
        raise AIError(f"A {provider} demorou demais para responder. Tente de novo.") from exc
    except sdk.APIConnectionError as exc:
        raise AIError(f"Não foi possível conectar à {provider}. Confira a internet.") from exc
    except sdk.APIStatusError as exc:
        code, text = exc.status_code, str(exc)
        if code == 402 or re.search(r"insufficient_quota|credit balance", text):
            message = f"A conta da {provider} está sem crédito. Adicione saldo no site da {provider}."
        elif code == 401:
            message = f"A {provider} recusou a chave de API. Confira se ela foi copiada inteira."
        elif code == 403:
            message = f"A chave da {provider} não tem permissão para usar o modelo “{model}”."
        elif code == 404:
            message = f"O modelo “{model}” não existe na {provider} ou não está liberado para a sua conta."
        elif code == 429:
            message = f"A {provider} atingiu o limite de uso da sua conta. Espere um pouco e tente de novo."
        elif code >= 500:
            message = f"A {provider} está instável agora (erro {code}). Tente de novo em alguns minutos."
        else:
            message = f"A {provider} respondeu com erro: {text[:300]}"
        raise AIError(message) from exc


class OpenAICloudBackend(OpenAIBackend):
    """OpenAI's own API."""

    def __init__(self, settings: Settings):
        from openai import OpenAI

        key = _require_key(settings.openai_cloud_api_key, "OpenAI", "OPENAI_CLOUD_API_KEY")
        self.name = settings.openai_cloud_model
        self._temperature = settings.temperature
        self._client = OpenAI(base_url=OPENAI_URL, api_key=key, timeout=1800)
        self._format = 0
        self._max_tokens = None
        self._raise_limit = False  # with no limit sent, an answer is only cut at the model's own maximum

    def complete(self, prompt: str, task: Task) -> str:
        import openai

        with _explained(openai, "OpenAI", self.name):
            return super().complete(prompt, task)

    def models(self) -> list[str]:
        """Models that answer text: the account also lists the ones for audio, images and so on."""
        import openai

        with _explained(openai, "OpenAI", self.name):
            names = [m.id for m in self._client.models.list()]
        other = re.compile(r"audio|realtime|image|transcribe|tts|search|instruct|live")
        return sorted(n for n in names if re.match(r"gpt-|o\d", n) and not other.search(n))


class AnthropicBackend:
    # Includes what the model thinks before answering.
    _MAX_TOKENS = 64_000

    def __init__(self, settings: Settings):
        key = _require_key(settings.anthropic_api_key, "Anthropic", "ANTHROPIC_API_KEY")
        from anthropic import Anthropic

        self.name = settings.anthropic_model
        self._client = Anthropic(base_url=ANTHROPIC_URL, api_key=key)

    def close(self) -> None:
        self._client.close()

    def complete(self, prompt: str, task: Task) -> str:
        import anthropic

        # No temperature: the API refuses it. Streaming keeps long answers from timing out.
        with _explained(anthropic, "Anthropic", self.name):
            with self._client.messages.stream(
                model=self.name,
                max_tokens=self._MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
                output_config={"format": {"type": "json_schema", "schema": task.schema()}},
            ) as stream:
                reply = stream.get_final_message()
        if reply.stop_reason == "refusal":
            raise AIError(f"O modelo “{self.name}” recusou este texto. Tente outro modelo.")
        if reply.stop_reason != "end_turn":
            raise ValueError(f"resposta incompleta ({reply.stop_reason})")
        return next((block.text for block in reversed(reply.content) if block.type == "text"), "")

    def models(self) -> list[str]:
        import anthropic

        with _explained(anthropic, "Anthropic", self.name):
            return sorted(m.id for m in self._client.models.list())


_BACKENDS = {
    "gemini": GeminiBackend,
    "openai": OpenAIBackend,
    "openai-cloud": OpenAICloudBackend,
    "anthropic": AnthropicBackend,
}


def make_backend(settings: Settings) -> Backend:
    if settings.backend not in _BACKENDS:
        raise ValueError(f"Backend não suportado: {settings.backend!r} (use {', '.join(_BACKENDS)})")
    return _BACKENDS[settings.backend](settings)


def check_backend(settings: Settings) -> dict:
    """Try the configured AI for real and explain what is wrong in plain words.

    Returns ``{"ok", "message", "models", "seconds"}`` plus ``base_url`` when a working address
    different from the configured one was found (typically a missing ``/v1``).
    """
    if settings.backend == "none":
        return {"ok": True, "message": "Modo sem IA: nada para conectar.", "models": [], "seconds": 0.0}
    found: dict = {"ok": False, "message": "", "models": [], "seconds": 0.0}
    original = settings.openai_base_url
    urls = [""]  # addresses to try; cloud APIs have a single one
    if settings.backend in ("openai-cloud", "anthropic"):
        try:
            found["models"] = make_backend(settings).models()
        except AIError as exc:
            # A restricted key may not list models and still answer: only the question below decides.
            if getattr(exc.__cause__, "status_code", None) != 403:
                found["message"] = str(exc)
                return found
    if settings.backend == "openai":
        import httpx

        base = api_base(settings.openai_base_url)
        headers = {"Authorization": f"Bearer {settings.openai_api_key}"}
        urls = [base] if base.endswith("/v1") else [base, f"{base}/v1"]
        for url in urls:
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
            urls = [url]
            if url != original:
                found["base_url"] = url
            if models and settings.openai_model not in models:
                found["message"] = f"Conectado, mas o modelo “{settings.openai_model}” não está no servidor. Escolha um da lista."
                return found
            break
    # Not every server lists its models, so the address is only certain once one of them answers.
    for url in urls:
        if url:
            settings = replace(settings, openai_base_url=url)
        started = time.monotonic()
        try:
            _items(make_backend(settings).complete(_CHECK_PROMPT, SPLIT), SPLIT)
            break
        except ValueError:
            found["message"] = "O modelo respondeu, mas não no formato JSON pedido. Tente outro modelo."
            return found
        except Exception as exc:
            if getattr(exc, "status_code", None) == 404 and url != urls[-1]:
                continue
            found["message"] = str(exc) if isinstance(exc, AIError) else f"A IA respondeu com erro: {str(exc)[:300]}"
            return found
    if url and url != original:
        found["base_url"] = url
    seconds = time.monotonic() - started
    found.update(ok=True, seconds=round(seconds, 1), message=f"Funcionando: {settings.llm_model} respondeu em {seconds:.1f}s.")
    return found


_CHECK_PROMPT = SPLIT_PROMPT.format(
    min_s=10,
    max_s=30,
    text="[1 | 0:00] Você já sentiu medo do futuro?\n[2 | 0:09] A fé não elimina o medo, ela caminha apesar dele.",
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


def _items(answer: str, task: Task) -> list[dict]:
    """The list of objects in an answer. Raises ``ValueError`` when there is none."""
    data = extract_json(strip_thinking(answer))
    if isinstance(data, dict):
        data = data.get(task.name, [data] if set(task.fields) & set(data) else None)
    if not isinstance(data, list):
        raise ValueError(f"não veio o JSON pedido: {answer[:200]!r}")
    return [item for item in data if isinstance(item, dict)]


def _ask(backend: Backend, prompt: str, task: Task, log) -> list[dict]:
    """Ask, and once more explaining the problem if the answer is not valid."""
    error = ""
    for _ in range(2):
        try:
            return _items(backend.complete(prompt + (RETRY.format(error=error) if error else ""), task), task)
        except ValueError as exc:
            error = str(exc)
            log(f"Resposta inválida da IA ({error[:120]})")
    return []


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _candidates(items: list[dict], sentences: list[Sentence], settings: Settings) -> list[Clip]:
    """Clips from sentence numbers, brought to the allowed duration without cutting a sentence."""
    low, high = settings.min_seconds, settings.max_seconds
    found: list[Clip] = []
    for item in items:
        first, last = _number(item.get("first")), _number(item.get("last"))
        if first is None or last is None or not 1 <= first <= last or first > len(sentences):
            continue
        a, b = int(first) - 1, min(int(last), len(sentences)) - 1
        clip = Clip(sentences[a].start, sentences[b].end, title=str(item.get("title") or "").strip())
        if low <= clip.duration <= high:
            found.append(clip)
            continue
        options = [clip] if fit_duration(clip, sentences, low, high) else []
        if sentences[b].end - sentences[a].start > high:
            # Too long: its opening and its conclusion are both worth grading.
            start = next((s.start for s in sentences[a : b + 1] if sentences[b].end - s.start <= high), None)
            if start is not None and sentences[b].end - start >= low:
                options.append(Clip(start, sentences[b].end, title=clip.title))
        found += options
    # Blocks of the transcript overlap, so the same passage can come twice.
    unique: list[Clip] = []
    for clip in found:
        if not any(_same(clip, other) for other in unique):
            unique.append(clip)
    return unique


def _same(a: Clip, b: Clip) -> bool:
    """Practically the same passage: at least 80% in common."""
    common = min(a.end, b.end) - max(a.start, b.start)
    return common >= 0.8 * (max(a.end, b.end) - min(a.start, b.start))


def _line(number: int, s: Sentence) -> str:
    return f"[{number} | {int(s.start) // 60}:{int(s.start) % 60:02d}] {s.text}"


def _spoken(clip: Clip, sentences: list[Sentence]) -> str:
    return " ".join(s.text for s in sentences if s.start >= clip.start - 0.01 and s.end <= clip.end + 0.01)


def _batches(clips: list[Clip], sentences: list[Sentence], max_chars: int, max_items: int) -> list[list[Clip]]:
    out: list[list[Clip]] = []
    size = 0
    for clip in clips:
        length = len(_spoken(clip, sentences))
        if not out or len(out[-1]) >= max_items or size + length > max_chars:
            out.append([])
            size = 0
        out[-1].append(clip)
        size += length
    return out


def _numbered(batch: list[Clip], sentences: list[Sentence]) -> str:
    return "\n\n".join(
        f'<trecho id="{i}" segundos="{clip.duration:.0f}">\n{_spoken(clip, sentences)}\n</trecho>'
        for i, clip in enumerate(batch, 1)
    )


def _by_id(items: list[dict], batch: list[Clip]) -> Iterator[tuple[dict, Clip]]:
    for item in items:
        number = _number(item.get("id"))
        if number is not None and 1 <= number <= len(batch):
            yield item, batch[int(number) - 1]


def _criteria(item: dict) -> dict[str, float] | None:
    """Grades from the answers, or None if any is missing: without all of them the average would lie."""
    out = {}
    for key, asked in QUESTIONS.items():
        answers = [str(item.get(f"{key}{n}")).strip().lower().replace("ã", "a") for n in range(1, len(asked) + 1)]
        if any(a not in ANSWERS for a in answers):
            return None
        out[key] = round(sum(ANSWERS[a] for a in answers) / len(answers), 1)
    return out


def _grade(backend: Backend, batch: list[Clip], sentences: list[Sentence], log) -> list[Clip]:
    questions = "\n".join(f"- {name}: {question}" for name, question in _ASKED.items())
    prompt = GRADE_PROMPT.format(text=_numbered(batch, sentences), questions=questions)
    graded = []
    for item, clip in _by_id(_ask(backend, prompt, GRADE, log), batch):
        criteria = _criteria(item)
        if criteria is None:
            continue
        clip.criteria, clip.score = criteria, final_score(criteria)
        strong, weak = (str(item.get(k) or "").strip().rstrip(".") for k in ("strong", "weak"))
        clip.reason = " ".join(f"{label}: {text}." for label, text in (("Forte", strong), ("Fraco", weak)) if text)
        graded.append(clip)
    return graded


def _improve_edges(
    backend: Backend, clips: list[Clip], sentences: list[Sentence], settings: Settings, log
) -> list[Clip]:
    """The same ideas with a better opening or conclusion, chosen among the sentences around them."""
    around = 25.0
    improved: list[Clip] = []
    for batch in _batches(clips, sentences, settings.effective_chunk_chars // 2, 3):
        blocks = []
        for n, clip in enumerate(batch, 1):
            lines = [
                ("* " if s.start >= clip.start - 0.01 and s.end <= clip.end + 0.01 else "  ") + _line(i, s)
                for i, s in enumerate(sentences, 1)
                if s.end > clip.start - around and s.start < clip.end + around
            ]
            blocks.append(f'<trecho id="{n}">\nAvaliação atual: {clip.reason}\n' + "\n".join(lines) + "\n</trecho>")
        prompt = EDGES_PROMPT.format(text="\n\n".join(blocks), min_s=settings.min_seconds, max_s=settings.max_seconds)
        for item, clip in _by_id(_ask(backend, prompt, EDGES, log), batch):
            for new in _candidates([{**item, "title": clip.title}], sentences, settings):
                if overlaps(new, clip) and (new.start, new.end) != (clip.start, clip.end):
                    improved.append(new)
    return improved


def _write_posts(backend: Backend, clips: list[Clip], sentences: list[Sentence], settings: Settings, log) -> None:
    """Title, description and hashtags, only for the clips that will be suggested."""
    for batch in _batches(clips, sentences, settings.effective_chunk_chars, 6):
        prompt = PUBLISH_PROMPT.format(text=_numbered(batch, sentences))
        for item, clip in _by_id(_ask(backend, prompt, PUBLISH, log), batch):
            clip.title = str(item.get("title") or "").strip() or clip.title
            clip.description = str(item.get("description") or "").strip()
            clip.hashtags = read_hashtags(item.get("hashtags"))


def clips_cache_path(segments: list[dict], settings: Settings) -> Path:
    transcript_sig = hashlib.sha1(format_transcript(segments).encode("utf-8")).hexdigest()[:16]
    key = json.dumps(
        [
            settings.backend,
            settings.llm_model,
            "graded-3",  # raise it when the answers must be asked again
            round(settings.min_seconds, 2),
            round(settings.max_seconds, 2),
            settings.effective_chunk_chars,
            transcript_sig,
        ],
        sort_keys=False,
    ).encode("utf-8")
    digest = hashlib.sha1(key).hexdigest()[:14]
    return settings.cache_dir / "clips" / f"{digest}.json"


@contextmanager
def _closed_on_cancel(backend: Backend, cancel_event: threading.Event | None) -> Iterator[None]:
    """Interrupt the request in progress as soon as the user cancels."""
    close = getattr(backend, "close", None)
    if cancel_event is None or close is None:
        yield
        return
    done = threading.Event()

    def watch() -> None:
        while not done.wait(0.2):
            if cancel_event.is_set():
                close()
                return

    threading.Thread(target=watch, daemon=True).start()
    try:
        yield
    finally:
        done.set()


# Clips this close to the minimum score get a second chance with better edges.
_NEAR = 2.5
_MAX_IMPROVED = 12


def _load_cache(path: Path | None, settings: Settings) -> list[Clip]:
    if path is None or not is_fresh(path, settings.cache_ttl_days):
        return []
    try:
        return [Clip(**item) for item in json.loads(path.read_text(encoding="utf-8"))]
    except (OSError, TypeError, ValueError):
        return []


def _save_cache(path: Path | None, clips: list[Clip], settings: Settings) -> None:
    if path is None or not clips:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        prune_expired(path.parent, settings.cache_ttl_days)
        path.write_text(json.dumps([c.to_dict() for c in clips], ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _choose(clips: list[Clip], settings: Settings) -> tuple[list[Clip], list[Clip]]:
    if settings.count:
        ranked = select_best(clips)
        return ranked[: settings.count], ranked[settings.count :]
    return split_approved(clips, settings.min_score)


def grade_clips(
    segments: list[dict],
    settings: Settings,
    duration: float | None = None,
    backend: Backend | None = None,
    log=print,
    progress: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[list[Clip], list[Clip]]:
    """Separate the whole message into clips and grade each one.

    Returns ``(suggested, others)``, both best first. Suggested are the ones that reach
    ``settings.min_score`` (or the best ``settings.count``, when that is set).
    """
    if backend is None and settings.backend == "none":
        log("Separando e avaliando trechos sem IA (frases completas, pausas e palavras-chave)...")
        return _choose(pick_clips(segments, None, settings.min_seconds, settings.max_seconds), settings)

    use_disk_cache = backend is None and settings.use_cache and settings.cache_ttl_days > 0
    cached_file = clips_cache_path(segments, settings) if use_disk_cache else None
    sentences = [s for s in split_sentences(segments) if duration is None or s.end <= duration + 2]
    graded = _load_cache(cached_file, settings)
    if graded:
        log(f"Avaliação da IA em cache ({settings.llm_model}, válida por {settings.cache_ttl_days:g} dia(s))")
        chosen, others = _choose(graded, settings)
        if all(c.description for c in chosen):
            return chosen, others

    backend = backend or make_backend(settings)

    def step(pct: float, detail: str) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Operação cancelada pelo usuário.")
        if progress is not None:
            progress(pct, detail)

    with _closed_on_cancel(backend, cancel_event):
        if not graded:
            lines = [
                {"start": s.start, "end": s.end, "text": _line(i, s)}
                for i, s in enumerate(sentences, 1)
            ]
            chunks = chunk_segments(lines, settings.effective_chunk_chars)
            log(f"Separando os trechos com {backend.name} ({len(chunks)} bloco{'s' if len(chunks) > 1 else ''})...")
            items: list[dict] = []
            for i, chunk in enumerate(chunks, 1):
                step((i - 1) / len(chunks) * 35, f"Separando os trechos: bloco {i} de {len(chunks)}")
                text = "\n".join(line["text"] for line in chunk)
                items += _ask(
                    backend,
                    SPLIT_PROMPT.format(text=text, min_s=settings.min_seconds, max_s=settings.max_seconds),
                    SPLIT,
                    log,
                )
            candidates = _candidates(items, sentences, settings)
            log(f"{len(candidates)} trecho(s) separado(s). Avaliando cada um...")

            def grade_all(clips: list[Clip], start: float, end: float, what: str) -> None:
                done = 0
                # One at a time, small models don't mix up the clips. Cloud models don't, and limit calls per minute.
                size = 10 if settings.cloud_ai else 1
                for batch in _batches(clips, sentences, settings.effective_chunk_chars, size):
                    step(start + done / len(clips) * (end - start), f"{what}: {done} de {len(clips)}")
                    graded.extend(_grade(backend, batch, sentences, log))
                    done += len(batch)

            grade_all(candidates, 35, 75, "Avaliando os trechos")
            if candidates and not graded:
                raise RuntimeError("a IA não devolveu notas válidas para os trechos")
            promising = [
                c for c in split_approved(graded, settings.min_score)[1] if c.score >= settings.min_score - _NEAR
            ][:_MAX_IMPROVED]
            if promising:
                log(f"Ajustando o começo e o fim de {len(promising)} trecho(s) promissor(es)...")
                step(75, "Ajustando o começo e o fim dos trechos promissores")
                grade_all(_improve_edges(backend, promising, sentences, settings, log), 80, 92, "Reavaliando")
        chosen, others = _choose(graded, settings)
        _save_cache(cached_file, graded, settings)
        if chosen:
            step(92, "Escrevendo títulos e descrições")
            _write_posts(backend, [c for c in chosen if not c.description], sentences, settings, log)
            _save_cache(cached_file, graded, settings)
    return chosen, others


def find_clips(segments: list[dict], settings: Settings, **options) -> list[Clip]:
    """Only the suggested clips of ``grade_clips``."""
    return grade_clips(segments, settings, **options)[0]
