"""Identifier checks for values that go into an SDCStudio route or a file name.

A ``ct_id`` reaches the tools from an agent, which may have read it in a server
answer or a document. Before it is placed in a request path or a cache file name
it must be one plain segment: a letter or digit, then letters, digits, ``_`` or
``-``, at most 128 characters (the shape sdcmodeler 4.9.1 checks). Anything else
is refused before any request is made or any file is written.
"""

from __future__ import annotations

import re

_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


def check_ct_id(value: object, what: str = "ct_id") -> str:
    """Return ``value`` if it is one plain identifier segment; raise ValueError otherwise."""
    if not isinstance(value, str) or not _SEGMENT.fullmatch(value):
        raise ValueError(
            f"Invalid {what}: {value!r:.80} is not an identifier "
            "(letters, digits, '_' and '-', starting with a letter or digit)."
        )
    return value
