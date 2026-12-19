"""Distribution Toolset — load reference RDF into a dev triplestore.

``bootstrap_triplestore`` loads the cached SDC4 ontologies and a model's
schema RDF into a Fuseki or GraphDB destination, and ``list_destinations``
checks that configured destinations answer. All connectors use httpx — no
driver-specific dependencies.

4.9.0 removed the package tools (``inspect_package``, ``distribute_package``,
``distribute_batch``), deprecated since 4.6.0: they routed ``.pkg.zip``
packages that nothing produces since the validation service was retired.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

import httpx

from sdc_agents.common.audit import AuditLogger
from sdc_agents.common.cache import CacheManager, check_inside
from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.common.ids import check_ct_id
from sdc_agents.common.toolset import Toolset


class DistributionToolset(Toolset):
    """Scoped toolset for configured destinations.

    Bootstraps a triplestore with SDC4 ontologies and schema RDF, and checks
    destination connectivity.
    """

    TOOLS = (
        "list_destinations",
        "bootstrap_triplestore",
    )

    def __init__(
        self,
        config: SDCAgentsConfig,
        *,
        http_client: Optional[httpx.AsyncClient] = None,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._config = config
        self._cache = CacheManager(config.cache.root)
        self._cache.ensure_dirs()
        self._audit = AuditLogger(config.audit.path, config.audit.log_level)

        if http_client:
            self._http = http_client
        else:
            self._http = httpx.AsyncClient()

    async def close(self) -> None:
        """Close the HTTP client."""
        await self._http.aclose()

    # --- Connector helpers (private) ---

    async def _deliver_to_sparql(
        self,
        endpoint: str,
        auth: Optional[str],
        content: bytes,
        content_type: str,
        graph_uri: str,
    ) -> dict:
        """PUT content to a SPARQL Graph Store Protocol endpoint."""
        headers = {"Content-Type": content_type}
        if auth:
            headers["Authorization"] = auth
        resp = await self._http.put(
            endpoint,
            params={"graph": graph_uri},
            content=content,
            headers=headers,
        )
        resp.raise_for_status()
        return {"status": "delivered", "graph_uri": graph_uri, "http_status": resp.status_code}

    async def _check_named_graph_exists(
        self,
        endpoint: str,
        auth: Optional[str],
        graph_uri: str,
    ) -> bool:
        """Check if a named graph exists via SPARQL ASK query."""
        query = f"ASK WHERE {{ GRAPH <{graph_uri}> {{ ?s ?p ?o }} }}"
        headers = {
            "Content-Type": "application/sparql-query",
            "Accept": "application/sparql-results+json",
        }
        if auth:
            headers["Authorization"] = auth
        # SPARQL query endpoint is typically the dataset URL
        resp = await self._http.post(endpoint, content=query.encode(), headers=headers)
        resp.raise_for_status()
        data = resp.json()
        return data.get("boolean", False)

    # --- Tools ---

    async def list_destinations(self) -> list[dict]:
        """List configured destinations with connectivity status.

        Returns:
            List of dicts with name, type, endpoint, and status
            ('reachable' or 'unreachable').
        """
        start = time.monotonic()

        results = []
        for name, dest in self._config.destinations.items():
            entry = {
                "name": name,
                "type": dest.type,
                "endpoint": dest.endpoint or dest.path,
                "status": "unreachable",
            }
            try:
                if dest.type == "filesystem":
                    parent = Path(dest.path).parent if dest.path else Path(".")
                    if parent.exists():
                        entry["status"] = "reachable"
                elif dest.type in ("fuseki", "graphdb"):
                    headers = {}
                    if dest.auth:
                        headers["Authorization"] = dest.auth
                    resp = await self._http.get(dest.endpoint, headers=headers, timeout=5.0)
                    if resp.status_code < 500:
                        entry["status"] = "reachable"
                elif dest.type == "neo4j":
                    headers = {}
                    if dest.auth:
                        headers["Authorization"] = dest.auth
                    resp = await self._http.get(dest.endpoint, headers=headers, timeout=5.0)
                    if resp.status_code < 500:
                        entry["status"] = "reachable"
                elif dest.type == "rest_api":
                    headers = {}
                    if dest.headers:
                        headers.update(dest.headers)
                    resp = await self._http.head(dest.endpoint, headers=headers, timeout=5.0)
                    if resp.status_code < 500:
                        entry["status"] = "reachable"
            except Exception as exc:
                # Status stays "unreachable"; say why. The exception class
                # only: messages can echo the endpoint URL and its credentials.
                entry["error"] = type(exc).__name__

            results.append(entry)

        self._audit.log(
            agent="distribution",
            tool="list_destinations",
            inputs={},
            outputs=results,
            start_time=start,
        )
        return results

    async def bootstrap_triplestore(
        self,
        ct_id: Optional[str] = None,
        include_third_party: bool = True,
    ) -> dict:
        """Bootstrap a triplestore with SDC4 ontologies and schema RDF.

        Loads ontology files from the cache into named graphs. Checks for
        existing graphs before uploading (idempotent).

        Args:
            ct_id: Optional schema ct_id to load its RDF as a named graph.
            include_third_party: If True, load third-party ontologies (default True).

        Returns:
            Dict with graphs_loaded list showing each graph's status.
        """
        start = time.monotonic()
        if ct_id:
            # It names a cache file and goes into a graph URI: one plain identifier only.
            check_ct_id(ct_id)

        # Find triplestore destination
        ts_dest = None
        for name, dest in self._config.destinations.items():
            if dest.type in ("fuseki", "graphdb"):
                ts_dest = dest
                break

        if ts_dest is None:
            raise ValueError(
                "No triplestore destination configured. Add a 'fuseki' or "
                "'graphdb' entry to the destinations config."
            )

        endpoint = ts_dest.endpoint
        auth = ts_dest.auth
        graphs_loaded = []

        # Load ontology files from cache
        ontology_dir = self._cache.root / "ontologies"
        if ontology_dir.is_dir():
            for ont_file in sorted(ontology_dir.glob("*.rdf")):
                graph_uri = f"urn:sdc4:ontology:{ont_file.stem}"
                exists = await self._check_named_graph_exists(endpoint, auth, graph_uri)
                if exists:
                    graphs_loaded.append(
                        {
                            "name": ont_file.name,
                            "graph_uri": graph_uri,
                            "status": "already_exists",
                        }
                    )
                else:
                    content = ont_file.read_bytes()
                    await self._deliver_to_sparql(
                        endpoint,
                        auth,
                        content,
                        "application/rdf+xml",
                        graph_uri,
                    )
                    graphs_loaded.append(
                        {
                            "name": ont_file.name,
                            "graph_uri": graph_uri,
                            "status": "loaded",
                        }
                    )

            # Also load .ttl files
            for ttl_file in sorted(ontology_dir.glob("*.ttl")):
                graph_uri = f"urn:sdc4:ontology:{ttl_file.stem}"
                exists = await self._check_named_graph_exists(endpoint, auth, graph_uri)
                if exists:
                    graphs_loaded.append(
                        {
                            "name": ttl_file.name,
                            "graph_uri": graph_uri,
                            "status": "already_exists",
                        }
                    )
                else:
                    content = ttl_file.read_bytes()
                    await self._deliver_to_sparql(
                        endpoint,
                        auth,
                        content,
                        "text/turtle",
                        graph_uri,
                    )
                    graphs_loaded.append(
                        {
                            "name": ttl_file.name,
                            "graph_uri": graph_uri,
                            "status": "loaded",
                        }
                    )

        # Load schema RDF if ct_id provided
        if ct_id:
            schema_dir = self._cache.root / "schemas"
            schema_ttl = check_inside(schema_dir / f"dm-{ct_id}.ttl", schema_dir, "schema RDF")
            if schema_ttl.is_file():
                graph_uri = f"urn:sdc4:schema:{ct_id}"
                exists = await self._check_named_graph_exists(endpoint, auth, graph_uri)
                if exists:
                    graphs_loaded.append(
                        {
                            "name": schema_ttl.name,
                            "graph_uri": graph_uri,
                            "status": "already_exists",
                        }
                    )
                else:
                    content = schema_ttl.read_bytes()
                    await self._deliver_to_sparql(
                        endpoint,
                        auth,
                        content,
                        "text/turtle",
                        graph_uri,
                    )
                    graphs_loaded.append(
                        {
                            "name": schema_ttl.name,
                            "graph_uri": graph_uri,
                            "status": "loaded",
                        }
                    )

        result = {"graphs_loaded": graphs_loaded}

        self._audit.log(
            agent="distribution",
            tool="bootstrap_triplestore",
            inputs={"ct_id": ct_id, "include_third_party": include_third_party},
            outputs=result,
            start_time=start,
        )
        return result
