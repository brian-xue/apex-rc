"""Like ``functools.lru_cache``, for what takes a second to work out, and with a way to put in what another process has worked out."""

from __future__ import annotations

import functools
import inspect
from collections import OrderedDict


def remembered(most: int):
    """The last ``most`` answers are kept. ``f.give(answer, *arguments)`` adds one, ``f.knows(*arguments)`` tells whether it is there."""

    def around(f):
        form, kept = inspect.signature(f), OrderedDict()

        def key(a, k) -> tuple:
            b = form.bind(*a, **k)
            b.apply_defaults()
            return tuple(b.arguments.values())

        @functools.wraps(f)
        def asked(*a, **k):
            x = key(a, k)
            if x not in kept:
                asked.give(f(*a, **k), *a, **k)
            kept.move_to_end(x)
            return kept[x]

        def give(answer, *a, **k):
            kept[key(a, k)] = answer
            while len(kept) > most:
                kept.popitem(last=False)

        asked.give, asked.knows = give, lambda *a, **k: key(a, k) in kept
        return asked

    return around
