"""One key for matching names, however they were typed (#635).

A name is displayed exactly as the person or the source gave it, and every
lookup, match and de-duplication goes through this key instead. The key
is deliberately loose (owner's choice, 2026-12-31): Unicode compatibility
forms are folded (NFKD), accents and other combining marks are dropped,
case is folded, and runs of whitespace collapse to one space. So "José
Núñez", "Jose Nunez", the decomposed "Jose\\u0301 Nu\\u0301n\\u0303ez" and
"JOSE  NUNEZ" all have one key.

The cost is the other direction: René and Rene share a key. Stored rows
that came to share one were never merged; the migration that introduced
this key records each such pair (`Storage.list_name_key_collisions`).
"""

from __future__ import annotations

import unicodedata


def name_key(name: str) -> str:
    """The match key for a person, company, persona or other named record."""
    decomposed = unicodedata.normalize("NFKD", name)
    unmarked = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(unicodedata.normalize("NFC", unmarked).casefold().split())
