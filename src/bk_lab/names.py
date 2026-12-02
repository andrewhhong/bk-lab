"""Player-name normalisation shared by every source (injury report, ESPN, Pinnacle, exchanges, retail inbox)."""

from __future__ import annotations

import re
import unicodedata

SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def norm_player(name: str | None) -> str | None:
    """'Jaren Jackson Jr.' / 'jaren jackson' -> 'jaren jackson'; 'Nikola Jokić' -> 'nikola jokic'."""
    if name is None:
        return None
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.'’`]", "", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    parts = [p for p in s.split() if p not in SUFFIXES]
    return " ".join(parts)
