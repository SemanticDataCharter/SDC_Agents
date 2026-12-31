"""What each SDC Agents MCP server says about itself: its tools and its instructions.

Each toolset has one manifest, ``manifests/<toolset>.json``: the server name, the server
instructions, and every tool's name, description and input schema. The stdio server
(``sdc-agents serve <toolset>``) serves exactly that file, so tool names, schemas and
descriptions cannot drift between releases unnoticed. ``manifest_hash()`` is the SHA-256 of a
manifest as canonical JSON; each release publishes the hashes (``sdc-agents manifest``), so a
host that pins tools can see when they change.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from importlib import resources
from typing import Any

#: Each toolset's server: the module and class that implement its tools.
TOOLSETS: dict[str, tuple[str, str]] = {
    "assembly": ("sdc_agents.toolsets.assembly", "AssemblyToolset"),
    "catalog": ("sdc_agents.toolsets.catalog", "CatalogToolset"),
    "distribution": ("sdc_agents.toolsets.distribution", "DistributionToolset"),
    "generator": ("sdc_agents.toolsets.generator", "GeneratorToolset"),
    "introspect": ("sdc_agents.toolsets.introspect", "IntrospectToolset"),
    "knowledge": ("sdc_agents.toolsets.knowledge", "KnowledgeToolset"),
    "mapping": ("sdc_agents.toolsets.mapping", "MappingToolset"),
    "validation": ("sdc_agents.toolsets.validation", "ValidationToolset"),
}

#: Toolsets that are gone, and what to tell someone who still asks for one.
REMOVED: dict[str, str] = {
    "vocabulary": (
        "The Vocabulary toolset was removed in 4.13.0. OntoDraft replaces it: it reads Auto "
        "Ontology itself and can keep the addresses you made here. Keep the file "
        "vocabulary/registry.json in your cache folder (.sdc-cache unless you changed it): it is "
        "the only record of them. How to move: "
        "https://github.com/SemanticDataCharter/OntoDraft/blob/main/docs/auto-ontology.md"
        "#if-you-made-a-vocabulary-with-sdc_agents"
    ),
}


def unknown_toolset(toolset: str) -> str:
    """Why there is no such toolset, for the person who named it."""
    if toolset in REMOVED:
        return REMOVED[toolset]
    return f"Unknown toolset '{toolset}'. Valid: {', '.join(sorted(TOOLSETS))}"


def _check(toolset: str) -> None:
    if toolset not in TOOLSETS:
        raise KeyError(unknown_toolset(toolset))


@lru_cache(maxsize=None)
def _text(toolset: str) -> str:
    _check(toolset)
    return resources.files("sdc_agents.manifests").joinpath(f"{toolset}.json").read_text("utf-8")


def manifest(toolset: str) -> dict[str, Any]:
    """The manifest of one toolset's server, as data (a fresh copy each call)."""
    return json.loads(_text(toolset))


def manifest_hash(toolset: str) -> str:
    """SHA-256 of the manifest as canonical JSON (sorted keys, no spaces, UTF-8)."""
    canonical = json.dumps(
        manifest(toolset), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def all_manifests() -> dict[str, dict[str, Any]]:
    """Every toolset's manifest and its hash, by toolset name."""
    return {
        name: {"manifest_hash": manifest_hash(name), "manifest": manifest(name)}
        for name in sorted(TOOLSETS)
    }
