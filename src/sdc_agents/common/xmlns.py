"""Keep an instance's namespace prefixes when ElementTree writes it again.

ElementTree resolves prefixes to URIs on parse and invents ``ns0``-style
prefixes on write. A prefixed QName in *content*, such as
``xsi:type="sdc4:XdCountType"``, then names a prefix the written document no
longer declares, and the document stops validating. Registering the source's
own prefixes before writing keeps them.
"""

from __future__ import annotations

import io
import re
from xml.etree import ElementTree as ET

# ElementTree refuses to register these: "xml" is fixed, and ns<digits> is
# the pattern it uses for prefixes it invents.
_UNREGISTRABLE = re.compile(r"^(xml|ns\d+)$")


def source_prefixes(xml_text: str | bytes) -> dict[str, str]:
    """Every ``prefix -> URI`` declared in ``xml_text`` (the default namespace excluded)."""
    data = xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text
    prefixes: dict[str, str] = {}
    for _event, (prefix, uri) in ET.iterparse(io.BytesIO(data), events=("start-ns",)):
        if prefix and not _UNREGISTRABLE.match(prefix):
            prefixes.setdefault(prefix, uri)
    return prefixes


def register_prefixes(prefixes: dict[str, str]) -> None:
    """Register ``prefixes`` with ElementTree so a later write uses them."""
    for prefix, uri in prefixes.items():
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:
            continue


def serialize(tree: ET.ElementTree | ET.Element, prefixes: dict[str, str]) -> str:
    """``tree`` as an XML document, written with ``prefixes``."""
    root = tree.getroot() if isinstance(tree, ET.ElementTree) else tree
    register_prefixes(prefixes)
    body = ET.tostring(root, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n"
