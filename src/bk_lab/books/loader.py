"""Load sportsbook adapters by name from config/lab.toml:

    [books.retail_inbox]
    adapter = "file_inbox"              # built-in generic adapter, or "module.path:ClassName" for a plugin
    book = "retail"                     # remaining keys are passed to the adapter's constructor
    inbox = "data/inbox/retail"

Plugins are imported by module path at runtime; the repo root is on the import path so a gitignored
`private/` package (private/<module>.py) works without packaging. Core code never imports a plugin directly.
"""

from __future__ import annotations

import importlib
import sys

from bk_lab import config
from bk_lab.books.base import SportsbookAdapter

BUILTIN = {"file_inbox": "bk_lab.books.file_inbox:FileInboxBook", "sample": "bk_lab.books.sample:SampleBook"}
# Used only when config has no [books.*] tables. Book names are data, not code.
DEFAULT_BOOKS = {"retail_inbox": {"adapter": "file_inbox", "book": "retail", "inbox": "data/inbox/retail",
                                  "source": "file_inbox"}}


def resolve(spec: str) -> type:
    target = BUILTIN.get(spec, spec)
    if ":" not in target:
        raise ValueError(f"book adapter {spec!r}: use a built-in name {sorted(BUILTIN)} or 'module.path:ClassName'")
    mod_name, cls_name = target.split(":", 1)
    root = str(config.ROOT)
    if root not in sys.path:
        sys.path.append(root)  # lets private/<module>.py load as "private.<module>:Class"
    return getattr(importlib.import_module(mod_name), cls_name)


def load_book(name: str, opts: dict) -> SportsbookAdapter:
    opts = dict(opts)
    if opts.pop("enabled", True) is False:
        raise ValueError(f"book {name!r} is disabled")
    cls = resolve(opts.pop("adapter"))
    inst = cls(name=name, **opts)
    if not isinstance(inst, SportsbookAdapter):
        raise TypeError(f"{cls.__name__} does not implement SportsbookAdapter (name, book, fetch_board)")
    return inst


def load_books(cfg: config.Config | None = None) -> dict[str, SportsbookAdapter]:
    cfg = cfg or config.load()
    specs = cfg.books or DEFAULT_BOOKS
    return {n: load_book(n, o) for n, o in specs.items() if o.get("enabled", True) is not False}
