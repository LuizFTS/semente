"""Target languages supported for translated captions and dubbing."""

from __future__ import annotations

# code -> (name in English, name in Portuguese)
LANGUAGES: dict[str, tuple[str, str]] = {
    "pt-BR": ("Portuguese", "Português (BR)"),
    "es": ("Spanish", "Espanhol"),
    "en": ("English", "Inglês"),
    "fr": ("French", "Francês"),
    "it": ("Italian", "Italiano"),
    "de": ("German", "Alemão"),
}
