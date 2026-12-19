"""Tests for Distribution Toolset: destinations and triplestore bootstrap."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from sdc_agents.common.config import SDCAgentsConfig
from tests.fixtures.distribution_fixtures import (
    make_destination_configs,
)


@pytest.fixture
def dist_config(tmp_path: Path) -> SDCAgentsConfig:
    """Config with destinations and tmpdir-based output."""
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    destinations = make_destination_configs()
    # Override archive path to use tmp dir
    destinations["archive"]["path"] = str(tmp_path / "archive" / "{ct_id}" / "{instance_id}")
    return SDCAgentsConfig(
        sdcstudio={"base_url": "https://test.local"},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl"), "log_level": "verbose"},
        output={"directory": str(output_dir)},
        destinations=destinations,
    )


def _mock_transport() -> httpx.MockTransport:
    """Transport that returns 200 OK for all requests."""

    def handler(request: httpx.Request) -> httpx.Response:
        # SPARQL ASK query response — graph does not exist
        if b"ASK WHERE" in (request.content or b""):
            return httpx.Response(200, json={"boolean": False})
        # Neo4j transactional endpoint
        if "/tx/commit" in str(request.url):
            return httpx.Response(200, json={"results": [], "errors": []})
        # Default: 200 OK
        return httpx.Response(200, json={"status": "ok"})

    return httpx.MockTransport(handler)


def _unreachable_transport() -> httpx.MockTransport:
    """Transport that simulates unreachable destinations."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Service Unavailable")

    return httpx.MockTransport(handler)


# --- list_destinations ---


async def test_list_destinations_reachable(dist_config):
    """list_destinations reports reachable status for mock endpoints."""
    from sdc_agents.toolsets.distribution import DistributionToolset

    client = httpx.AsyncClient(transport=_mock_transport())
    toolset = DistributionToolset(config=dist_config, http_client=client)

    result = await toolset.list_destinations()
    assert len(result) == 5
    names = {d["name"] for d in result}
    assert names == {"triplestore", "graph_database", "document_store", "archive", "linked_data"}

    # HTTP destinations are reachable
    for d in result:
        if d["type"] != "filesystem":
            assert d["status"] == "reachable", f"{d['name']} should be reachable"


async def test_list_destinations_unreachable(dist_config):
    """list_destinations reports unreachable status for failing endpoints."""
    from sdc_agents.toolsets.distribution import DistributionToolset

    client = httpx.AsyncClient(transport=_unreachable_transport())
    toolset = DistributionToolset(config=dist_config, http_client=client)

    result = await toolset.list_destinations()
    for d in result:
        if d["type"] != "filesystem":
            assert d["status"] == "unreachable", f"{d['name']} should be unreachable"


# --- bootstrap_triplestore ---


async def test_bootstrap_loads_ontologies(dist_config):
    """bootstrap_triplestore loads ontology files into named graphs."""
    from sdc_agents.toolsets.distribution import DistributionToolset

    # Create ontology files in cache
    cache_root = Path(dist_config.cache.root)
    ont_dir = cache_root / "ontologies"
    ont_dir.mkdir(parents=True, exist_ok=True)
    (ont_dir / "sdc4-core.rdf").write_text("<rdf>core ontology</rdf>")
    (ont_dir / "sdc4-types.ttl").write_text("@prefix sdc4: <urn:sdc4:> .")

    client = httpx.AsyncClient(transport=_mock_transport())
    toolset = DistributionToolset(config=dist_config, http_client=client)

    result = await toolset.bootstrap_triplestore()
    assert len(result["graphs_loaded"]) == 2
    names = {g["name"] for g in result["graphs_loaded"]}
    assert names == {"sdc4-core.rdf", "sdc4-types.ttl"}
    for g in result["graphs_loaded"]:
        assert g["status"] == "loaded"


async def test_bootstrap_skips_existing_graphs(dist_config):
    """bootstrap_triplestore skips graphs that already exist."""
    from sdc_agents.toolsets.distribution import DistributionToolset

    cache_root = Path(dist_config.cache.root)
    ont_dir = cache_root / "ontologies"
    ont_dir.mkdir(parents=True, exist_ok=True)
    (ont_dir / "sdc4-core.rdf").write_text("<rdf>core</rdf>")

    def existing_graph_handler(request: httpx.Request) -> httpx.Response:
        if b"ASK WHERE" in (request.content or b""):
            return httpx.Response(200, json={"boolean": True})  # Exists
        return httpx.Response(200, json={})

    client = httpx.AsyncClient(transport=httpx.MockTransport(existing_graph_handler))
    toolset = DistributionToolset(config=dist_config, http_client=client)

    result = await toolset.bootstrap_triplestore()
    assert result["graphs_loaded"][0]["status"] == "already_exists"


async def test_bootstrap_loads_schema_rdf(dist_config):
    """bootstrap_triplestore loads schema RDF when ct_id provided."""
    from sdc_agents.toolsets.distribution import DistributionToolset

    cache_root = Path(dist_config.cache.root)
    schemas_dir = cache_root / "schemas"
    schemas_dir.mkdir(parents=True, exist_ok=True)
    (schemas_dir / "dm-clxyz123abc.ttl").write_text("@prefix sdc4: <urn:sdc4:> .")

    client = httpx.AsyncClient(transport=_mock_transport())
    toolset = DistributionToolset(config=dist_config, http_client=client)

    result = await toolset.bootstrap_triplestore(ct_id="clxyz123abc")
    schema_graphs = [g for g in result["graphs_loaded"] if "schema" in g["graph_uri"]]
    assert len(schema_graphs) == 1
    assert schema_graphs[0]["graph_uri"] == "urn:sdc4:schema:clxyz123abc"
    assert schema_graphs[0]["status"] == "loaded"


async def test_bootstrap_requires_triplestore_config(dist_config):
    """bootstrap_triplestore raises ValueError when no triplestore configured."""
    from sdc_agents.toolsets.distribution import DistributionToolset

    # Remove triplestore destinations
    dist_config.destinations = {
        k: v for k, v in dist_config.destinations.items() if v.type not in ("fuseki", "graphdb")
    }

    client = httpx.AsyncClient(transport=_mock_transport())
    toolset = DistributionToolset(config=dist_config, http_client=client)

    with pytest.raises(ValueError, match="No triplestore destination configured"):
        await toolset.bootstrap_triplestore()


# --- Audit logging ---


async def test_audit_logging_records_tool_calls(dist_config):
    """All tool calls write audit log entries."""
    from sdc_agents.toolsets.distribution import DistributionToolset

    client = httpx.AsyncClient(transport=_mock_transport())
    toolset = DistributionToolset(config=dist_config, http_client=client)

    await toolset.list_destinations()

    audit_path = Path(dist_config.audit.path)
    records = [json.loads(line) for line in audit_path.read_text().strip().split("\n")]
    tools = {r["tool"] for r in records}
    assert "list_destinations" in tools
    assert all(r["agent"] == "distribution" for r in records)


async def test_destination_credentials_redacted_in_audit(dist_config):
    """Destination auth credentials are redacted in audit log."""
    from sdc_agents.toolsets.distribution import DistributionToolset

    client = httpx.AsyncClient(transport=_mock_transport())
    toolset = DistributionToolset(config=dist_config, http_client=client)

    await toolset.list_destinations()

    audit_content = Path(dist_config.audit.path).read_text()
    # Auth tokens should not appear in the log
    assert "Basic dXNlcjpwYXNz" not in audit_content
    assert "Basic bmVvNGo6dGVzdA==" not in audit_content
    assert "Bearer test-token" not in audit_content


# --- Tool count ---


async def test_distribution_exposes_exactly_2_tools(dist_config):
    """Distribution serves list_destinations and bootstrap_triplestore; 4.9.0 removed the
    package tools."""
    from sdc_agents.toolsets.distribution import DistributionToolset

    client = httpx.AsyncClient(transport=_mock_transport())
    toolset = DistributionToolset(config=dist_config, http_client=client)

    assert set(toolset.tool_methods()) == {"list_destinations", "bootstrap_triplestore"}
    for removed in ("inspect_package", "distribute_package", "distribute_batch"):
        assert not hasattr(toolset, removed)


async def test_supported_tools_do_not_warn(dist_config):
    """bootstrap_triplestore and list_destinations are not deprecated."""
    import warnings

    from sdc_agents.toolsets.distribution import DistributionToolset

    ont_dir = Path(dist_config.cache.root) / "ontologies"
    ont_dir.mkdir(parents=True, exist_ok=True)
    (ont_dir / "sdc4.ttl").write_text("@prefix sdc4: <https://semanticdatacharter.com/ns/sdc4/> .")
    client = httpx.AsyncClient(transport=_mock_transport())
    toolset = DistributionToolset(config=dist_config, http_client=client)

    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        destinations = await toolset.list_destinations()
        boot = await toolset.bootstrap_triplestore()

    assert all("deprecated" not in d for d in destinations)
    assert "deprecated" not in boot
    assert boot["graphs_loaded"][0]["status"] == "loaded"
