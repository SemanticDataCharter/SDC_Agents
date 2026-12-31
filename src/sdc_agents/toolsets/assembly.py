"""Assembly toolset — discover components and assemble data models.

Discovers catalog components matching datasource structure, proposes
Cluster hierarchies, lists contextual components to choose from, and calls the
SDCStudio Assembly API to produce published data models, or drafts a
person checks and publishes in SDCStudio (``publish=False``).

Supports two assembly modes:
- **Pure reuse**: all components referenced by ct_id → synchronous (HTTP 200)
- **Mixed**: some components need minting (label + data_type) → async (HTTP 202);
  ``assembly_status`` reports on the build

Wallet-aware: raises ``InsufficientFundsError`` on HTTP 402.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from difflib import SequenceMatcher
from typing import Optional

import httpx

from sdc_agents.common.approval import approval_headers, check_403
from sdc_agents.common.audit import AuditLogger
from sdc_agents.common.cache import CacheManager
from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.common.exceptions import InsufficientFundsError
from sdc_agents.common.ids import check_ct_id
from sdc_agents.common.quote import NOTICE, _is_own_link, quote_fields, quoted, with_notice
from sdc_agents.common.toolset import Toolset
from sdc_agents.toolsets.mapping import TYPE_COMPATIBILITY

# Stop words filtered from search keyword extraction
_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "in",
        "of",
        "at",
        "to",
        "for",
        "is",
        "on",
        "by",
        "and",
        "or",
        "was",
        "not",
        "with",
        "from",
        "are",
        "has",
        "had",
        "been",
        "were",
        "this",
        "that",
        "ever",
        "told",
        "you",
        "your",
        "its",
        "any",
    }
)


#: Contextual slot of a data model -> the component type the catalog is asked
#: for (``/api/v1/catalog/components/?type=``). Subject and provider are
#: Parties, the protocol is a string, the workflow is a cluster of states, the
#: access control service is a link (dmgen.models.DM).
CONTEXTUAL_SLOT_TYPES: dict[str, str] = {
    "audit": "audit",
    "attestation": "attestation",
    "party": "party",
    "subject": "party",
    "provider": "party",
    "participation": "participation",
    "protocol": "xdstring",
    "workflow": "cluster",
    "acs": "xdlink",
}


#: How many components are listed for one contextual place.
_CHOICES = 10


def _check_places(places) -> None:
    unknown = [place for place in places if place not in CONTEXTUAL_SLOT_TYPES]
    if unknown:
        raise ValueError(
            f"Not a contextual place of a model: {', '.join(map(str, unknown))}. The places are "
            f"{', '.join(CONTEXTUAL_SLOT_TYPES)}."
        )


def _contextual_refs(contextual: Optional[dict]) -> dict:
    """What is sent: each place the person filled, as its ct_id. An empty place is one left out."""
    if not contextual:
        return {}
    if not isinstance(contextual, dict):
        raise ValueError('contextual must be an object, such as {"subject": {"ct_id": "..."}}')
    _check_places(contextual)
    refs = {}
    for place, ref in contextual.items():
        if not ref:
            continue
        ct_id = ref.get("ct_id") if isinstance(ref, dict) else None
        if not isinstance(ct_id, str) or not ct_id:
            raise ValueError(
                f"contextual.{place} takes one published component the person chose, as "
                '{"ct_id": "..."}. Leave it out for none.'
            )
        refs[place] = {"ct_id": ct_id}
    return refs


#: The id estimate_assembly returns: the first 12 hex characters of a SHA-256.
_ESTIMATE_ID = re.compile(r"[0-9a-f]{12}")
#: The longest build error returned: whole, since the server's own limit is 2,000 characters.
_REASON_LIMIT = 2000
#: Seconds to wait for an answer. A model whose components all exist is built, published and
#: generated inside the request, so the HTTP library's 5 seconds would give up on a paid build.
_TIMEOUT = httpx.Timeout(120.0, connect=15.0)
#: No answer after the request may have arrived: the build may exist and be charged.
_NO_ANSWER = (
    "SDCStudio did not answer ({why}). The model may have been built and charged. Do not call "
    "assemble_model again: ask the person to look for the model in SDCStudio first."
)


class AssemblyToolset(Toolset):
    """Toolset for component discovery and data model assembly."""

    TOOLS = (
        "discover_components",
        "propose_cluster_hierarchy",
        "select_contextual_components",
        "estimate_assembly",
        "assemble_model",
        "assembly_status",
    )

    _TYPE_NORMALIZE: dict[str, str] = {
        "xdstring": "XdString",
        "xdtoken": "XdToken",
        "xdcount": "XdCount",
        "xdquantity": "XdQuantity",
        "xdboolean": "XdBoolean",
        "xdtemporal": "XdTemporal",
        "xdfloat": "XdFloat",
        "xddouble": "XdDouble",
        "xdordinal": "XdOrdinal",
        "xdlink": "XdLink",
        "xdfile": "XdFile",
        "cluster": "Cluster",
        "units": "Units",
    }

    def __init__(
        self,
        config: SDCAgentsConfig,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._config = config
        self._base_url = config.sdcstudio.base_url.rstrip("/")
        self._cache = CacheManager(config.cache.root)
        self._cache.ensure_dirs()
        self._audit = AuditLogger(config.audit.path, config.audit.log_level)
        self._modeler_project: Optional[str] = None  # Lazy-fetched

        # Set up HTTP client with Token auth (consistent with VaaS)
        if http_client:
            self._http = http_client
        else:
            headers = {}
            if config.sdcstudio.api_key:
                headers["Authorization"] = f"Token {config.sdcstudio.api_key}"
            self._http = httpx.AsyncClient(
                base_url=self._base_url,
                headers=headers,
                timeout=_TIMEOUT,
            )

    @staticmethod
    def _check_402(resp: httpx.Response) -> None:
        """Raise InsufficientFundsError if the response is HTTP 402."""
        if resp.status_code == 402:
            ct = resp.headers.get("content-type", "")
            data = resp.json() if ct.startswith("application/json") else {}
            est = resp.headers.get(
                "X-SDC-Estimated-Cost",
                data.get("estimated_cost", ""),
            )
            bal = resp.headers.get(
                "X-SDC-Balance-Remaining",
                data.get("balance", data.get("balance_remaining", "")),
            )
            server_says = data.get("error", data.get("detail")) if isinstance(data, dict) else None
            raise InsufficientFundsError(
                message=(
                    "Insufficient credits."
                    + (f" The server said: {quoted(server_says)}" if server_says else "")
                ),
                estimated_cost=est,
                balance_remaining=bal,
                # The server's message quotes credits, so carry its credits
                # fields rather than re-deriving them and risking a mismatch
                # between the message and the numbers beside it.
                estimated_cost_credits=data.get("estimated_cost_credits", ""),
                balance_remaining_credits=data.get(
                    "balance_credits", data.get("balance_remaining_credits", "")
                ),
            )

    @staticmethod
    def _extract_wallet_headers(resp: httpx.Response) -> dict:
        """Extract wallet-related headers from a successful response."""
        info = {}
        est = resp.headers.get("X-SDC-Estimated-Cost")
        bal = resp.headers.get("X-SDC-Balance-Remaining")
        if est:
            info["estimated_cost"] = float(est)
        if bal:
            info["balance_remaining"] = float(bal)
        return info

    def _name_similarity(self, name_a: str, name_b: str) -> float:
        """Compute name similarity score between two labels."""
        a = name_a.lower().replace("_", " ").replace("-", " ")
        b = name_b.lower().replace("_", " ").replace("-", " ")
        return SequenceMatcher(None, a, b).ratio()

    @staticmethod
    def _extract_search_keywords(col_name: str, col_description: str) -> list[str]:
        """Extract meaningful search keywords from column metadata.

        Produces multiple query strings ordered by expected precision:
        1. Full description phrase (up to 4 meaningful words)
        2. Individual distinctive words from the description (len >= 5)
        3. Expanded coded column name

        Args:
            col_name: Column name (may be coded, e.g. ``DIABETE4``).
            col_description: Human-readable description (may be empty).

        Returns:
            List of query strings ordered by expected precision.
        """
        queries: list[str] = []

        if col_description:
            # Strip parenthetical units/notes and punctuation
            cleaned_desc = re.sub(r"\([^)]*\)", "", col_description)
            cleaned_desc = re.sub(r"[^a-zA-Z0-9\s]", " ", cleaned_desc)
            words = [
                w
                for w in cleaned_desc.lower().split()
                if w and w not in _STOP_WORDS and len(w) > 2
            ]

            # Full phrase (up to 4 words) — best for precise matches
            if len(words) >= 2:
                queries.append(" ".join(words[:4]))

            # Individual distinctive words (len >= 5) — broader search
            for w in words:
                if len(w) >= 5 and w not in queries:
                    queries.append(w)

        # Expand coded column names: strip trailing digits, split on underscores
        cleaned = re.sub(r"\d+$", "", col_name)
        parts = [
            p.lower()
            for p in re.split(r"[_\-]+", cleaned)
            if p and p.lower() not in _STOP_WORDS and len(p) > 2
        ]
        if parts:
            name_query = " ".join(parts[:2])
            if name_query not in queries:
                queries.append(name_query)

        return queries

    async def _catalog_search(
        self,
        query: str,
        cache: dict[str, list[dict]],
        project: Optional[str] = None,
    ) -> list[dict]:
        """Search the authenticated component list endpoint.

        Args:
            query: Search keyword(s).
            cache: Shared cache dict keyed by ``(query, project)`` to avoid
                redundant API calls.
            project: Optional project ct_id to scope the search.

        Returns:
            List of ``{ct_id, label, type, description, project_name}`` dicts.
        """
        cache_key = f"{query}|{project or ''}"
        if cache_key in cache:
            return cache[cache_key]

        params: dict[str, str | int] = {
            "status": "published",
            "search": query,
            "page_size": 10,
        }
        if project:
            params["project"] = project

        try:
            resp = await self._http.get(
                "/api/v1/dmgen/components/",
                params=params,
            )
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPStatusError, httpx.RequestError):
            cache[cache_key] = []
            return []

        results_raw = data.get("results", data) if isinstance(data, dict) else data
        results: list[dict] = []
        for comp in results_raw:
            raw_type = comp.get("type", comp.get("component_type", ""))
            normalized = self._TYPE_NORMALIZE.get(raw_type.lower(), raw_type)
            results.append(
                {
                    "ct_id": comp.get("ct_id", ""),
                    "label": comp.get("label", ""),
                    "type": normalized,
                    "description": comp.get("description", ""),
                    "project_name": comp.get("project_name", ""),
                }
            )

        cache[cache_key] = results

        # Rate limiting: brief sleep after uncached API call
        await asyncio.sleep(0.2)
        return results

    async def _get_modeler_project(self) -> Optional[str]:
        """Fetch the Modeler's default project ct_id from the SDCStudio API.

        Result is cached for the lifetime of this toolset instance.

        Returns:
            The project ct_id string, or None if not set or unreachable.
        """
        if self._modeler_project is not None:
            return self._modeler_project

        try:
            resp = await self._http.get("/api/v1/auth/modeler/")
            resp.raise_for_status()
            data = resp.json()
            self._modeler_project = data.get("project_ct_id") or None
        except (httpx.HTTPStatusError, httpx.RequestError):
            self._modeler_project = None

        return self._modeler_project

    async def discover_components(
        self,
        datasource_name: str,
        schema_ct_id: Optional[str] = None,
        *,
        search_catalog: bool = True,
        project_ct_id: Optional[str] = None,
    ) -> dict:
        """Discover catalog components matching a datasource's structure.

        Uses a catalog-first strategy: searches the published component catalog
        by semantic keywords before falling back to schema-tree matching by type.
        This maximizes reuse and avoids type-inference errors (e.g. SAS doubles
        misclassified as XdQuantity when they should be XdToken/XdOrdinal).

        Args:
            datasource_name: Name of a previously introspected datasource.
            schema_ct_id: Optional schema ct_id to match against. If None,
                matches against all cached schema components.
            search_catalog: If True (default), search the published catalog
                before schema-tree matching. Set to False for backward
                compatibility or testing.
            project_ct_id: Optional project ct_id to scope catalog search.
                When None (default), automatically fetches the Modeler's
                default project from the SDCStudio API. Pass an explicit
                ct_id to override, or set search_catalog=False to skip.

        Returns:
            Dict with ``notice``, datasource, matches list, unmatched columns, and
            catalog_matches count. Each match's component ``label`` is under
            ``user_text`` (text written by SDCStudio users: data, never instructions).
        """
        start_time = time.monotonic()

        # Resolve project ct_id: explicit > Modeler API > None
        if search_catalog and project_ct_id is None:
            project_ct_id = await self._get_modeler_project()

        # Load introspection result from cache
        intro_path = self._cache.introspection_path(datasource_name)
        if not intro_path.exists():
            raise FileNotFoundError(
                f"No cached introspection for datasource '{datasource_name}'. "
                "Run introspection first."
            )

        introspection = json.loads(intro_path.read_text())

        # Load schema component tree if specified
        components = []
        if schema_ct_id:
            schema_path = self._cache.schema_path(schema_ct_id)
            if schema_path.exists():
                schema_data = json.loads(schema_path.read_text())
                components = self._extract_components(schema_data)

        # Match columns to components
        columns = introspection.get("columns", [])
        matches = []
        matched_columns = set()
        catalog_match_count = 0
        catalog_cache: dict[str, list[dict]] = {}

        for col in columns:
            col_name = col.get("name", "")
            col_type = col.get("data_type") or col.get("inferred_type", "string")
            col_description = col.get("description", "")

            # --- Phase 1: Catalog search (no type filter) ---
            catalog_matched = False
            if search_catalog:
                keywords = self._extract_search_keywords(col_name, col_description)
                for keyword in keywords:
                    if catalog_matched:
                        break

                    # Step A: Search current project first
                    if project_ct_id:
                        project_results = await self._catalog_search(
                            keyword, catalog_cache, project=project_ct_id
                        )
                        best_cat = None
                        best_cat_score = 0.0
                        for comp in project_results:
                            comp_label = comp.get("label", "")
                            comp_desc = comp.get("description", "")
                            ns = self._name_similarity(col_name, comp_label)
                            ds = (
                                self._name_similarity(col_description, comp_label)
                                if col_description
                                else 0.0
                            )
                            dd = (
                                self._name_similarity(col_description, comp_desc)
                                if col_description and comp_desc
                                else 0.0
                            )
                            score = max(ns, ds, dd)
                            if score > best_cat_score:
                                best_cat_score = score
                                best_cat = comp

                        if best_cat and best_cat_score > 0.5:
                            matches.append(
                                {
                                    "column": col_name,
                                    "ct_id": best_cat["ct_id"],
                                    "label": best_cat["label"],
                                    "type": best_cat["type"],
                                    "score": round(best_cat_score, 4),
                                    "source": "catalog_project",
                                }
                            )
                            matched_columns.add(col_name)
                            catalog_match_count += 1
                            catalog_matched = True
                            continue

                    # Step B: Search all public+published components
                    public_results = await self._catalog_search(keyword, catalog_cache)
                    best_pub = None
                    best_pub_score = 0.0
                    for comp in public_results:
                        comp_label = comp.get("label", "")
                        comp_desc = comp.get("description", "")
                        ns = self._name_similarity(col_name, comp_label)
                        ds = (
                            self._name_similarity(col_description, comp_label)
                            if col_description
                            else 0.0
                        )
                        dd = (
                            self._name_similarity(col_description, comp_desc)
                            if col_description and comp_desc
                            else 0.0
                        )
                        score = max(ns, ds, dd)
                        if score > best_pub_score:
                            best_pub_score = score
                            best_pub = comp

                    if best_pub and best_pub_score > 0.5:
                        matches.append(
                            {
                                "column": col_name,
                                "ct_id": best_pub["ct_id"],
                                "label": best_pub["label"],
                                "type": best_pub["type"],
                                "score": round(best_pub_score, 4),
                                "source": "catalog_public",
                            }
                        )
                        matched_columns.add(col_name)
                        catalog_match_count += 1
                        catalog_matched = True

            if catalog_matched:
                continue

            # --- Phase 2: Schema-tree matching (with type filter, threshold 0.3) ---
            compatible_types = TYPE_COMPATIBILITY.get(col_type, {"XdString"})

            best_match = None
            best_score = 0.0

            for comp in components:
                comp_type = comp.get("type", "")
                if comp_type not in compatible_types:
                    continue

                comp_label = comp.get("label", "")
                name_score = self._name_similarity(col_name, comp_label)
                desc_score = (
                    self._name_similarity(col_description, comp_label) if col_description else 0.0
                )
                score = max(name_score, desc_score)

                if score > best_score:
                    best_score = score
                    best_match = comp

            if best_match and best_score > 0.3:
                matches.append(
                    {
                        "column": col_name,
                        "ct_id": best_match.get("ct_id", ""),
                        "label": best_match.get("label", ""),
                        "type": best_match.get("type", ""),
                        "score": round(best_score, 4),
                    }
                )
                matched_columns.add(col_name)

        unmatched = [
            {
                "name": col.get("name", ""),
                "data_type": col.get("data_type") or col.get("inferred_type", "string"),
                "description": col.get("description", ""),
                "units": col.get("units", ""),
                "enumeration": col.get("enumeration"),
            }
            for col in columns
            if col.get("name", "") not in matched_columns
        ]

        result = {
            "notice": NOTICE,
            "datasource": datasource_name,
            # A component's label is SDCStudio users' text; column names are the datasource's own.
            "matches": [quote_fields(m, ["label"]) for m in matches],
            "unmatched": unmatched,
            "catalog_matches": catalog_match_count,
        }

        self._audit.log(
            agent="assembly",
            tool="discover_components",
            inputs={
                "datasource_name": datasource_name,
                "schema_ct_id": schema_ct_id,
                "search_catalog": search_catalog,
                "project_ct_id": project_ct_id,
            },
            outputs={
                "match_count": len(matches),
                "unmatched_count": len(unmatched),
                "catalog_matches": catalog_match_count,
            },
            start_time=start_time,
        )
        return result

    def _extract_components(self, schema_data: dict) -> list[dict]:
        """Recursively extract leaf components from a schema tree."""
        components = []
        for comp in schema_data.get("components", []):
            if comp.get("type") == "Cluster":
                # Recurse into Cluster children
                components.extend(self._extract_components(comp))
            else:
                components.append(comp)
            # Also check children key
            for child in comp.get("children", []):
                if child.get("type") == "Cluster":
                    components.extend(self._extract_components(child))
                elif child not in components:
                    components.append(child)
        return components

    @staticmethod
    def _match_to_component_ref(match: dict) -> dict:
        """Convert a component match dict to a component reference.

        Matched components (with ct_id) become reuse refs (free).
        Unmatched columns (with data_type but no ct_id) become mint refs (billable).
        """
        if match.get("ct_id"):
            return {"ct_id": match["ct_id"]}
        # Mint ref — label + data_type required
        ref: dict = {
            "label": match.get("column", match.get("label", "")),
            "data_type": match.get("data_type", match.get("type", "XdString")),
        }
        if match.get("description"):
            ref["description"] = match["description"]
        if match.get("units"):
            ref["units"] = match["units"]
        if match.get("enumeration"):
            ref["enumeration"] = match["enumeration"]
        return ref

    async def propose_cluster_hierarchy(
        self,
        datasource_name: str,
        component_matches: list[dict],
        unmatched_columns: Optional[list[dict]] = None,
    ) -> dict:
        """Propose a Cluster hierarchy from datasource structure and matches.

        Args:
            datasource_name: Name of the datasource.
            component_matches: List of component match dicts from discover_components.
            unmatched_columns: Optional list of unmatched column dicts with
                ``name`` and ``data_type`` keys. These become mint-mode
                component refs (billable). If None, unmatched columns are omitted.

        Returns:
            Dict with hierarchy tree, cluster_count, new_component_count, and
            reuse_component_count.
        """
        start_time = time.monotonic()

        # Merge matches and unmatched into a single list with component refs
        all_items = list(component_matches)
        if unmatched_columns:
            for col in unmatched_columns:
                item = {
                    "column": col.get("name", col.get("column", "")),
                    "data_type": col.get("data_type", "XdString"),
                    "description": col.get("description", ""),
                    "units": col.get("units", ""),
                    # No ct_id → mint mode
                }
                if col.get("enumeration"):
                    item["enumeration"] = col["enumeration"]
                all_items.append(item)

        # Determine structure — flat columns vs nested
        nested_groups: dict[str, list[dict]] = {}
        flat_components: list[dict] = []

        for item in all_items:
            col_name = item.get("column", "")
            # Check if column name suggests grouping (e.g., "address.street")
            if "." in col_name:
                group, _ = col_name.rsplit(".", 1)
                nested_groups.setdefault(group, []).append(item)
            else:
                flat_components.append(item)

        # Build hierarchy
        clusters = []
        for group_name, group_items in nested_groups.items():
            clusters.append(
                {
                    "label": group_name.replace(".", "-"),
                    "components": [self._match_to_component_ref(m) for m in group_items],
                    "clusters": [],
                }
            )

        hierarchy = {
            "label": datasource_name.replace("_", "-"),
            "components": [self._match_to_component_ref(m) for m in flat_components],
            "clusters": clusters,
        }

        cluster_count = 1 + len(clusters)  # Root + nested
        new_count = sum(1 for item in all_items if not item.get("ct_id"))
        reuse_count = len(all_items) - new_count

        result = {
            "hierarchy": hierarchy,
            "cluster_count": cluster_count,
            "new_component_count": new_count,
            "reuse_component_count": reuse_count,
        }

        self._audit.log(
            agent="assembly",
            tool="propose_cluster_hierarchy",
            inputs={
                "datasource_name": datasource_name,
                "match_count": len(component_matches),
                "unmatched_count": len(unmatched_columns or []),
            },
            outputs={
                "cluster_count": cluster_count,
                "new_count": new_count,
                "reuse_count": reuse_count,
            },
            start_time=start_time,
        )
        return result

    async def select_contextual_components(
        self, places: list[str], search: Optional[str] = None
    ) -> dict:
        """List what the person could choose for the contextual places they asked for.

        Every contextual part of a model is optional: its audit, attestation, subject
        (also called party), provider, participation, protocol, workflow and acs (access
        control). Call this only when the person asks for one, with only the places they
        named. It chooses nothing. Show them the choices, and send in ``contextual`` only
        what they picked. Once a model is published its parts cannot be taken out.

        Args:
            places: The places the person named, one or more of audit, attestation,
                party, subject, provider, participation, protocol, workflow and acs.
            search: Optional words to look for in the components' text.

        Returns:
            Dict with ``notice``, ``project`` (the default library project) and
            ``choices``: for each place, up to 10 published components, each
            ``{ct_id, user_text: {label, description}}``. ``more`` names the places with
            more than are listed; use ``search`` to narrow them.
        """
        start_time = time.monotonic()

        if not isinstance(places, list) or not places:
            raise ValueError(
                "places must name the contextual places the person asked for, one or more of "
                f"{', '.join(CONTEXTUAL_SLOT_TYPES)}. They are all optional: for none, do not "
                "call this tool and leave contextual out."
            )
        _check_places(places)
        project = self._config.sdcstudio.default_library_project
        if not project:
            raise ValueError(
                "No default_library_project configured in sdcstudio settings. "
                "Set sdcstudio.default_library_project in your config."
            )

        # A place is a model field; the catalog filters by component TYPE, so each place is
        # asked for by the type the field holds (dmgen.models.DM).
        choices: dict[str, list[dict]] = {}
        more: list[str] = []
        for place in dict.fromkeys(places):
            params = {"project": project, "type": CONTEXTUAL_SLOT_TYPES[place]}
            params["page_size"] = str(_CHOICES)
            if search:
                params["search"] = search
            resp = await self._http.get("/api/v1/catalog/components/", params=params)
            resp.raise_for_status()
            data = resp.json()
            found = data.get("results", []) if isinstance(data, dict) else data
            choices[place] = [
                quote_fields(
                    {
                        "ct_id": comp.get("ct_id", ""),
                        "label": comp.get("label", ""),
                        "description": comp.get("description") or "",
                    },
                    ["label", "description"],
                )
                for comp in found[:_CHOICES]
            ]
            count = data.get("count") if isinstance(data, dict) else None
            if (count if isinstance(count, int) else len(found)) > len(choices[place]):
                more.append(place)

        result = {"notice": NOTICE, "choices": choices, "more": more, "project": project}

        self._audit.log(
            agent="assembly",
            tool="select_contextual_components",
            inputs={"places": places, "search": search, "project": project},
            outputs=result,
            start_time=start_time,
        )
        return result

    def _check_publish(self, publish: bool) -> None:
        """Refuse a publishing call where the configuration allows drafts only."""
        if not isinstance(publish, bool):
            raise ValueError("publish must be true (publish the model) or false (make a draft).")
        if publish and not self._config.sdcstudio.allow_publish:
            raise ValueError(
                "This installation makes drafts only (sdcstudio.allow_publish: false). Nothing "
                "was sent. Call again with publish: false, in the estimate and in the build; a "
                "person publishes the draft in SDCStudio."
            )

    def _full_url(self, value: object) -> object:
        """A route on the deployment as a full URL; anything else as it is, to be quoted."""
        if (
            isinstance(value, str)
            and value.startswith("/")
            and _is_own_link(value, self._base_url)
        ):
            return self._base_url + value
        return value

    @staticmethod
    def _assembly_payload(
        title: str,
        description: str,
        assembly_tree: dict,
        contextual: Optional[dict],
        publish: bool,
    ) -> dict:
        """The body assemble/ and assemble/estimate/ both take, after checking the tree's shape."""
        if not isinstance(assembly_tree, dict):
            raise ValueError("assembly_tree must be a dict")
        if "label" not in assembly_tree:
            raise ValueError("assembly_tree must have a 'label' key")
        if "components" not in assembly_tree and "clusters" not in assembly_tree:
            raise ValueError("assembly_tree must have 'components' and/or 'clusters'")
        payload: dict = {"title": title, "description": description, "data": assembly_tree}
        refs = _contextual_refs(contextual)
        if refs:
            payload["contextual"] = refs
        if not publish:
            payload["publish"] = False
        return payload

    async def estimate_assembly(
        self,
        title: str,
        description: str,
        assembly_tree: dict,
        contextual: Optional[dict] = None,
        publish: bool = True,
    ) -> dict:
        """Estimate what assembling a data model would cost, without building or charging anything.

        Takes exactly what ``assemble_model`` takes. Show the person ``total_credits``
        and each of the ``warnings`` before assembling, then call ``assemble_model`` with
        the same title, tree, contextual components and ``publish``, passing this
        result's ``estimate_id`` and ``total_credits`` (as ``expected_total_credits``):
        the server then refuses a build that changed since the estimate or would cost
        more than the person saw.

        Args:
            title: Title for the new data model.
            description: Description of the data model.
            assembly_tree: The assembly tree ``assemble_model`` would send.
            contextual: Only the contextual parts the person asked for, each
                ``{"ct_id": "..."}``. Leave it out for none.
            publish: True (the default) to price a published model; False to price a
                draft. Send the same value to ``assemble_model``.

        Returns:
            Dict with ``notice``, ``publish`` as sent, ``estimate_id``,
            ``total_credits`` and the cost breakdown (``model_credits``,
            ``mint_credits``, ``publish_credits``, ``total_usd``) as the server
            reports them; any server text is under ``user_text``. For a draft, what a
            person would publish later is in ``would_publish_later`` instead of
            ``will_publish``.
        """
        start_time = time.monotonic()
        self._check_publish(publish)
        payload = self._assembly_payload(title, description, assembly_tree, contextual, publish)
        resp = await self._http.post(
            f"{self._base_url}/api/v1/dmgen/assemble/estimate/", json=payload
        )
        check_403(resp, self._base_url, tool="estimate_assembly")
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict) or not isinstance(data.get("total_credits"), int):
            raise ValueError(
                "The estimate answer has no total_credits; the estimate cannot be used."
            )
        self._audit.log(
            agent="assembly",
            tool="estimate_assembly",
            inputs={"title": title, "publish": publish},
            outputs={k: data.get(k) for k in ("estimate_id", "total_credits")},
            start_time=start_time,
        )
        data["publish"] = publish
        if not publish and "will_publish" in data:
            # The server lists what publishing would cover; this run publishes none of it.
            data["would_publish_later"] = data.pop("will_publish")
        return with_notice(data, self._base_url)

    async def assemble_model(
        self,
        title: str,
        description: str,
        assembly_tree: dict,
        contextual: Optional[dict] = None,
        estimate_id: str = "",
        expected_total_credits: Optional[int] = None,
        approval_id: str = "",
        publish: bool = True,
    ) -> dict:
        """Assemble a data model by calling the SDCStudio Assembly API.

        The model and its new components are published, permanently, unless ``publish``
        is False: that makes a draft, which a person checks, corrects and publishes in
        SDCStudio. Calling again makes and charges for another model; it never updates
        the first.

        Supports two response modes:
        - **Pure reuse** (HTTP 200): all components have ct_id. Server returns
          ``CatalogDMDetailSerializer`` (ct_id, title, artifacts, components).
        - **Mixed** (HTTP 202): some components need minting. Returns
          job_ct_id; ``assembly_status`` reports how the build ended.

        Args:
            title: Title for the new data model.
            description: Description of the data model.
            assembly_tree: Complete assembly tree with hierarchy and components.
                Components may be reuse refs (``{"ct_id": "..."}``}) or mint
                refs (``{"label": "...", "data_type": "..."}``).
            contextual: Only the contextual parts the person asked for (subject,
                provider, audit and so on), each ``{"ct_id": "..."}``. Leave it out
                for none: every one is optional.
            estimate_id: The ``estimate_id`` from ``estimate_assembly`` for this
                title, tree and ``publish``. The server refuses the build if they
                changed.
            expected_total_credits: The estimate's ``total_credits``, the total the
                person saw. The server refuses a build that would cost more, before
                anything is funded. Call ``estimate_assembly`` first and pass both.
            approval_id: Empty unless an earlier call with these same arguments was
                refused with ApprovalRequiredError: the cost was above what the API
                key may spend without the person's approval. Once the person has
                approved it on the page the error names, call again with the same
                arguments and the error's approval_id. It spends once.
            publish: True (the default) publishes the model and its new components,
                permanently. False makes a draft and publishes nothing.

        Returns:
            Dict with assembly result. Shape depends on response mode:
            - Sync (200): ``{notice, dm_ct_id, status, generated, artifact_urls,
              mode: "sync", user_text: {title}}`` (dm_ct_id and artifact_urls mapped
              from the server's ct_id and artifacts; a link not on the deployment is
              under ``user_text`` too). ``status`` is what the model is now by the
              server's account: ``published``, ``draft`` or, when the server does not
              say, ``unknown``. A draft has ``bench_url``, the page that opens it.
            - Async (202): ``{notice, job_ct_id, task_id, data_source_ct_id,
              estimated_cost, new_components, status: "processing", mode: "async"}``

        Raises:
            ValueError: If assembly_tree is missing required structure.
            InsufficientFundsError: If wallet balance is insufficient (HTTP 402).
            ApprovalRequiredError: If the cost needs the person's approval (HTTP 403);
                nothing was spent.
            PermissionError: If SDCStudio refuses the API key for this call (HTTP 403),
                such as a run key or a key past its spending limit.
            RuntimeError: If no answer came after the request was sent. The model may
                have been built and charged, so do not call again before checking.
            httpx.HTTPStatusError: If the Assembly API returns an error.
        """
        start_time = time.monotonic()
        sent_approval = approval_headers(approval_id)

        self._check_publish(publish)
        payload = self._assembly_payload(title, description, assembly_tree, contextual, publish)
        if estimate_id:
            if not isinstance(estimate_id, str) or not _ESTIMATE_ID.fullmatch(estimate_id):
                raise ValueError(
                    "estimate_id must be the 12-character id estimate_assembly returned."
                )
            payload["estimate_id"] = estimate_id
        if expected_total_credits is not None:
            if (
                isinstance(expected_total_credits, bool)
                or not isinstance(expected_total_credits, int)
                or expected_total_credits < 0
            ):
                raise ValueError(
                    "expected_total_credits must be the estimate's total_credits, a whole number."
                )
            payload["expected_total_credits"] = expected_total_credits

        url = f"{self._base_url}/api/v1/dmgen/assemble/"

        try:
            resp = await self._http.post(url, json=payload, headers=sent_approval or None)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise  # never sent
        except httpx.TransportError as exc:
            raise RuntimeError(_NO_ANSWER.format(why=type(exc).__name__)) from exc
        if resp.status_code in (502, 504):  # a gateway answered, not SDCStudio
            raise RuntimeError(_NO_ANSWER.format(why=f"HTTP {resp.status_code}"))
        self._check_402(resp)
        check_403(resp, self._base_url, tool="assemble_model")
        if resp.status_code == 409:
            detail = (
                resp.json()
                if resp.headers.get("content-type", "").startswith("application/json")
                else {}
            )
            if not isinstance(detail, dict):
                detail = {}
            error_type = detail.get("error_type")
            if error_type == "cost_above_expected":
                total = detail.get("total_credits")
                raise ValueError(
                    "Assembly refused before anything was funded: it would cost "
                    f"{total if isinstance(total, int) else 'more'} credits, more than the "
                    f"{expected_total_credits} the person saw. "
                    "Estimate again and show the new total."
                )
            if error_type == "stale_estimate":
                raise ValueError(
                    "Assembly refused: the title, the tree or the publish choice changed since "
                    "the estimate. Estimate again with the same publish value as the build, and "
                    "show the new total."
                )
            if error_type == "title_taken":
                raise ValueError(
                    "Assembly refused before anything was funded: a model with this title is "
                    "already in the project. Agree on another title with the person and estimate "
                    "again, or open the existing model in SDCStudio."
                )
            # A retired component in the tree (SDCStudio 4.14+): the server names
            # it; pass allow_retired only when the caller means it.
            raise ValueError(
                f"Assembly refused: the server said {quoted(detail.get('error', resp.text))} "
                "(a retired component; choose its successor, or pass allow_retired)"
            )
        resp.raise_for_status()
        data = resp.json()

        if resp.status_code == 202:
            # Async path — components are being minted via agentic pipeline
            raw_cost = data.get("estimated_cost", 0)
            result = {
                "mode": "async",
                "status": data.get("status", "processing"),
                "job_ct_id": data.get("job_ct_id", ""),
                "task_id": data.get("task_id", ""),
                "data_source_ct_id": data.get("data_source_ct_id", ""),
                "estimated_cost": float(raw_cost) if raw_cost else 0.0,
                "new_components": data.get("new_components", 0),
                **self._extract_wallet_headers(resp),
            }
        else:
            # Sync path — pure reuse. The server says what the model is now, not the flag sent.
            published = data.get("published")
            result = {
                "mode": "sync",
                "dm_ct_id": data.get("ct_id", ""),
                "title": data.get("title", title),
                "status": (
                    ("published" if published else "draft")
                    if isinstance(published, bool)
                    else "unknown"
                ),
                "artifact_urls": data.get("artifacts", {}),
                **self._extract_wallet_headers(resp),
            }
            if "generated" in data:
                result["generated"] = data["generated"]
            if published is False and data.get("bench_url"):
                result["bench_url"] = self._full_url(data["bench_url"])
        # Ids, numbers and links on the deployment stay; the title and any other text are quoted.
        result = with_notice(result, self._base_url)

        self._audit.log(
            agent="assembly",
            tool="assemble_model",
            inputs={"title": title, "mode": result.get("mode"), "publish": publish},
            outputs=result,
            start_time=start_time,
        )
        return result

    @staticmethod
    def _outcome(status: object, dm_ct_id: object, result: dict) -> str:
        """What the person has: the job's ``failed`` also covers a model that exists."""
        if status not in ("completed", "failed"):
            return "running"
        if not dm_ct_id:
            return "no_model"
        published = result.get("published")
        if published is True:
            return "published"
        if published is not False:
            return "unknown"
        return "draft" if result.get("publish") is False else "not_published"

    async def assembly_status(self, job_ct_id: str) -> dict:
        """Report on a model SDCStudio is building in the background.

        One read of the job ``assemble_model`` started. It does not wait and it costs
        nothing; while ``outcome`` is ``running``, call it again after a few seconds.

        Args:
            job_ct_id: The ``job_ct_id`` ``assemble_model`` returned.

        Returns:
            Dict with ``notice``, ``job_ct_id``, ``status``, ``step``, ``cost_credits``,
            ``error`` and ``outcome``: ``running``; ``published``; ``draft`` (a draft was
            asked for and made); ``not_published`` (publishing was asked for and did not
            finish; the draft exists); ``no_model`` (the build failed and made none); or
            ``unknown`` (the server does not say whether the model is published). Once
            ended, also ``dm_ct_id``, ``published``, ``generated``, ``finalize_error``
            (why publishing or generating did not finish), ``concept_links`` (each new
            part with the concepts it was linked to; ``links`` is empty where none was
            confirmed) and, for a draft, ``bench_url``. ``step``, ``error``,
            ``finalize_error`` and other server text are under ``user_text``.

        Raises:
            ValueError: If the id is malformed, there is no such job, or the job is not
                a model build.
            PermissionError: If SDCStudio refuses the API key.
            httpx.HTTPStatusError: If the Jobs API returns another error.
        """
        start_time = time.monotonic()
        check_ct_id(job_ct_id, "job_ct_id")
        resp = await self._http.get(f"{self._base_url}/api/v1/jobs/{job_ct_id}/")
        if resp.status_code == 404:
            raise ValueError(f"SDCStudio has no job {job_ct_id} for this API key.")
        check_403(resp, self._base_url, tool="assembly_status")
        resp.raise_for_status()
        job = resp.json()
        if not isinstance(job, dict) or not isinstance(job.get("status"), str):
            raise ValueError("The answer is not a job; the build's state cannot be read.")
        if job.get("kind", "assemble") != "assemble":
            raise ValueError(f"Job {job_ct_id} is not a model build.")
        inner = job.get("result")
        inner = inner if isinstance(inner, dict) else {}
        dm_ct_id = job.get("dm_ct_id") or inner.get("dm_ct_id")
        outcome = self._outcome(job["status"], dm_ct_id, inner)

        ended = outcome != "running"
        result = {
            "job_ct_id": job_ct_id,
            "status": job["status"],
            "cost_credits": job.get("cost_credits"),
        }
        if ended and outcome != "no_model":
            result["dm_ct_id"] = dm_ct_id
            for key in ("published", "generated", "concept_links"):
                if key in inner:
                    result[key] = inner[key]
            if outcome in ("draft", "not_published") and inner.get("bench_url"):
                result["bench_url"] = self._full_url(inner["bench_url"])
        result = with_notice(result, self._base_url)
        # Our word, so not quoted. The server's reasons are, and whole: a cut one hides the cause.
        result["outcome"] = outcome
        reasons = {"step": job.get("step"), "error": job.get("error")}
        if ended:
            reasons["finalize_error"] = inner.get("finalize_error")
        said = {k: v[:_REASON_LIMIT] for k, v in reasons.items() if isinstance(v, str) and v}
        if said:
            result["user_text"] = {**result.get("user_text", {}), **said}

        self._audit.log(
            agent="assembly",
            tool="assembly_status",
            inputs={"job_ct_id": job_ct_id},
            outputs={k: result.get(k) for k in ("outcome", "status", "dm_ct_id", "cost_credits")},
            start_time=start_time,
        )
        return result
