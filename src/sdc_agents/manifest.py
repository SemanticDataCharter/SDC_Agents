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
    "vocabulary": ("sdc_agents.toolsets.vocabulary", "VocabularyToolset"),
}


def _check(toolset: str) -> None:
    if toolset not in TOOLSETS:
        raise KeyError(f"Unknown toolset '{toolset}'. Valid: {', '.join(sorted(TOOLSETS))}")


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
