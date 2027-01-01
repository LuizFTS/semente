"""Translate and shorten clip sentences and post texts with the configured LLM."""

from __future__ import annotations

import re
from dataclasses import dataclass

from engine.ai.clips import read_hashtags
from engine.ai.llm import Backend, Task, _ask, _number
from engine.core.languages import LANGUAGES

# Prompts put the text first and the instructions last so truncated local contexts keep the rules.
TRANSLATE_PROMPT = """Frases de um trecho de pregação para dublagem e legenda.

{text}

Traduza para {language} somente as frases marcadas com "max". As marcadas com "contexto, não traduzir" servem apenas para manter o sentido.
Regras:
- Fala que soa natural em voz alta.
- Sentido fiel ao original, sem acrescentar nada.
- Forma usual do idioma para nomes e citações bíblicas.
- Números escritos como se fala.
- Use o valor de "max" como meta de caracteres (quanto mais perto ou abaixo, melhor).
- Um item por número, com uma única versão: sem alternativas, parênteses ou observações.

Responda APENAS com JSON válido, neste formato:
{{"translations": [{{"id": 1, "text": "..."}}]}}
"""

SHORTEN_PROMPT = """Frases já traduzidas para {language}, mas longas demais para caber no tempo de fala.

{text}

Encurte cada frase "atual" em {language} usando o "original" apenas como referência de sentido.
Regras:
- Fala que soa natural em voz alta.
- Sentido fiel ao original, sem acrescentar nada.
- Forma usual do idioma para nomes e citações bíblicas.
- Números escritos como se fala.
- Use o valor de "max" como meta de caracteres, ficando mais curto que "atual".
- Um item por número, com uma única versão: sem alternativas, parênteses ou observações.

Responda APENAS com JSON válido, neste formato:
{{"translations": [{{"id": 1, "text": "..."}}]}}
"""

POST_PROMPT = """Textos de publicação de um vídeo curto de pregação.

Título: {title}
Descrição: {description}
Hashtags: {hashtags}

Traduza para {language}.
Regras:
- Soe natural para quem lê em {language}.
- Sentido fiel ao original, sem acrescentar nada.
- Forma usual do idioma para nomes e citações bíblicas.
- Números escritos como se fala.
- Traduza também todas as hashtags, em um texto só, separadas por vírgula, sem "#" e sem espaços dentro delas.

Responda APENAS com JSON válido, neste formato:
{{"posts": [{{"title": "...", "description": "...", "hashtags": "...,..."}}]}}
"""

_INT, _TEXT = {"type": "integer"}, {"type": "string"}
TRANSLATIONS = Task("translations", {"id": _INT, "text": _TEXT}, temperature=0.2)
POSTS = Task(
    "posts",
    {"title": _TEXT, "description": _TEXT, "hashtags": _TEXT},
    temperature=0.2,
)


@dataclass
class Line:
    source: str
    max_chars: int
    current: str = ""


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _single_version(text: str, source: str) -> str:
    """Cut alternatives and notes a model adds in parentheses: everything here is captioned and spoken."""
    if "(" in source:
        return text
    cut = re.sub(r"\s*\([^()]*(?:\)|$)", "", text).strip()
    if cut != text and cut.count('"') % 2:  # the quote that closed the first alternative
        cut = cut.strip('"').strip()
    return cut


def _collect(items: list[dict], wanted: dict[int, str]) -> dict[int, str]:
    """Map valid 1-based line numbers to non-blank texts, ignoring duplicates and bad ids.

    ``wanted`` holds the original sentence of each line number.
    """
    found: dict[int, str] = {}
    for item in items:
        raw_id = item.get("id")
        if isinstance(raw_id, bool):
            continue
        number = _number(raw_id)
        if number is None or not number.is_integer():
            continue
        idx = int(number)
        if idx not in wanted or idx in found:
            continue
        raw_text = item.get("text")
        text = _single_version(_collapse(raw_text), wanted[idx]) if isinstance(raw_text, str) else ""
        if any(c.isalnum() for c in text):  # small models sometimes copy the "..." of the example
            found[idx] = text
    return found


def translate_lines(backend: Backend, lines: list[Line], language: str, log=print) -> list[str]:
    """Translate all lines of a clip together, asking once more for any missing ones."""
    if not lines:
        return []
    target = LANGUAGES[language][1]
    found: dict[int, str] = {}
    for _ in range(2):
        missing = {i: line.source for i, line in enumerate(lines, 1) if i not in found}
        if not missing:
            break
        block = "\n".join(
            f"[{i} | max {line.max_chars}] {line.source}"
            if i in missing
            else f"[{i} | contexto, não traduzir] {line.source}"
            for i, line in enumerate(lines, 1)
        )
        prompt = TRANSLATE_PROMPT.format(text=block, language=target)
        found.update(_collect(_ask(backend, prompt, TRANSLATIONS, log), missing))
    if len(found) < len(lines):
        raise RuntimeError("A IA não traduziu todas as frases. Tente de novo ou use outro modelo.")
    return [found[i] for i in range(1, len(lines) + 1)]


def shorten_lines(backend: Backend, lines: list[Line], language: str, log=print) -> list[str]:
    """Ask for shorter versions of lines; empty string means no shorter version was returned."""
    if not lines:
        return []
    target = LANGUAGES[language][1]
    block = "\n".join(
        f"[{i} | max {line.max_chars}]\noriginal: {line.source}\natual: {line.current}"
        for i, line in enumerate(lines, 1)
    )
    prompt = SHORTEN_PROMPT.format(text=block, language=target)
    sources = {i: line.source for i, line in enumerate(lines, 1)}
    found = _collect(_ask(backend, prompt, TRANSLATIONS, log), sources)
    out: list[str] = []
    for i, line in enumerate(lines, 1):
        candidate = found.get(i, "")
        out.append(candidate if candidate and len(candidate) < len(_collapse(line.current)) else "")
    return out


def translate_post(
    backend: Backend,
    title: str,
    description: str,
    hashtags: list[str],
    language: str,
    log=print,
) -> tuple[str, str, list[str]]:
    """Translate a clip's post metadata, keeping the originals when the answer is empty."""
    target = LANGUAGES[language][1]
    prompt = POST_PROMPT.format(
        title=title,
        description=description,
        hashtags=",".join(t.lstrip("#") for t in hashtags),
        language=target,
    )
    items = _ask(backend, prompt, POSTS, log)
    if not items:
        return title, description, list(hashtags)
    item = items[0]
    new_title = _collapse(item["title"]) if isinstance(item.get("title"), str) else ""
    new_desc = _collapse(item["description"]) if isinstance(item.get("description"), str) else ""
    new_tags = read_hashtags(item.get("hashtags"))
    return new_title or title, new_desc or description, new_tags or list(hashtags)
