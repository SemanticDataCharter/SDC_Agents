"""Tests for the Catalog Toolset."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.toolsets.catalog import CatalogToolset
from tests.conftest import read_audit_records
from tests.fixtures.catalog_responses import (
    make_ontologies_response,
    make_rdf_response,
    make_schema_detail_response,
    make_schema_list_response,
    make_skeleton_response,
    make_wallet_response,
)


def _make_transport(routes: dict[str, tuple[int, dict | str]]) -> httpx.MockTransport:
    """Create a MockTransport from a route map of path -> (status, body)."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in routes:
            status, body = routes[path]
            if isinstance(body, str):
                return httpx.Response(status, text=body)
            return httpx.Response(status, json=body)
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler)


@pytest.fixture
def catalog_config(tmp_path: Path) -> SDCAgentsConfig:
    return SDCAgentsConfig(
        sdcstudio={"base_url": "https://test.local"},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl"), "log_level": "verbose"},
    )


@pytest.fixture
def catalog_toolset(catalog_config: SDCAgentsConfig) -> CatalogToolset:
    transport = _make_transport(
        {
            "/api/v1/catalog/dms/": (200, make_schema_list_response()),
            "/api/v1/catalog/dm/clxyz123abc/": (200, make_schema_detail_response()),
            "/api/v1/catalog/dm/clxyz123abc/ttl/": (200, make_rdf_response()),
            "/api/v1/catalog/dm/clxyz123abc/skeleton/": (
                200,
                make_skeleton_response(),
            ),
            "/api/v1/catalog/ontologies/sdc4/": (
                200,
                make_ontologies_response(),
            ),
        }
    )
    client = httpx.AsyncClient(transport=transport, base_url="https://test.local")
    return CatalogToolset(config=catalog_config, http_client=client)


async def test_list_schemas(catalog_toolset: CatalogToolset):
    """list_schemas returns schema summaries."""
    result = await catalog_toolset.catalog_list_schemas()
    assert result["notice"]
    assert len(result["results"]) == 2
    assert result["results"][0]["ct_id"] == "clxyz123abc"


async def test_get_schema(catalog_toolset: CatalogToolset):
    """get_schema returns full detail and caches it."""
    result = await catalog_toolset.catalog_get_schema("clxyz123abc")
    assert result["user_text"]["title"] == "Lab Results"
    assert len(result["components"]) == 1

    # Second call should hit cache
    result2 = await catalog_toolset.catalog_get_schema("clxyz123abc")
    assert result2 == result


async def test_get_schema_cache_hit(catalog_toolset: CatalogToolset, catalog_config):
    """Cached schema is returned without HTTP call."""
    from sdc_agents.common.cache import CacheManager

    cache = CacheManager(catalog_config.cache.root)
    cache.ensure_dirs()
    cached_data = {"ct_id": "clxyz123abc", "title": "Cached", "from_cache": True}
    cache.schema_path("clxyz123abc").write_text(json.dumps(cached_data))

    result = await catalog_toolset.catalog_get_schema("clxyz123abc")
    assert result["from_cache"] is True


async def test_download_rdf(catalog_toolset: CatalogToolset):
    """download_schema_rdf returns RDF content."""
    result = await catalog_toolset.catalog_download_schema_rdf("clxyz123abc")
    assert "rdf:RDF" in result
    assert "Lab Results" in result


async def test_download_skeleton(catalog_toolset: CatalogToolset):
    """download_skeleton returns XML skeleton."""
    result = await catalog_toolset.catalog_download_skeleton("clxyz123abc")
    assert "sdc4:dm-clxyz123abc" in result


async def test_download_ontologies(catalog_toolset: CatalogToolset):
    """download_ontologies returns ontology RDF."""
    result = await catalog_toolset.catalog_download_ontologies()
    assert "owl:Ontology" in result


async def test_get_tools_returns_seven(catalog_toolset: CatalogToolset):
    """get_tools returns exactly 6 tools."""
    tools = await catalog_toolset.get_tools()
    assert len(tools) == 7
    names = {t.name for t in tools}
    assert names == {
        "catalog_list_schemas",
        "catalog_get_schema",
        "catalog_download_schema_rdf",
        "catalog_download_schema_xsd",
        "catalog_download_skeleton",
        "catalog_download_ontologies",
        "catalog_check_wallet",
    }


async def test_audit_log_written(catalog_toolset: CatalogToolset, catalog_config):
    """Tool calls write audit records."""
    from sdc_agents.common.audit import AuditLogger

    await catalog_toolset.catalog_list_schemas()
    audit = AuditLogger(catalog_config.audit.path)
    records = read_audit_records(audit)
    assert len(records) >= 1
    assert records[0]["tool"] == "catalog_list_schemas"


async def test_catalog_check_wallet(tmp_path: Path):
    """catalog_check_wallet returns balance data."""
    wallet_data = make_wallet_response()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/v1/wallet/":
            # Verify Token auth header is sent
            assert "Token test-wallet-key" in request.headers.get("authorization", "")
            return httpx.Response(200, json=wallet_data)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport, base_url="https://test.local")
    config = SDCAgentsConfig(
        sdcstudio={"base_url": "https://test.local", "api_key": "test-wallet-key"},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl"), "log_level": "verbose"},
    )
    toolset = CatalogToolset(config=config, http_client=client)

    result = await toolset.catalog_check_wallet()

    assert result["balance"] == 25.0
    assert result["auto_reload_enabled"] is True
    assert result["auto_reload_threshold"] == "5.00"
    assert result["auto_reload_amount"] == "25.00"
    assert "updated_at" in result


async def test_catalog_check_wallet_no_api_key(tmp_path: Path):
    """catalog_check_wallet raises ValueError without API key."""
    config = SDCAgentsConfig(
        sdcstudio={"base_url": "https://test.local"},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl")},
    )
    transport = httpx.MockTransport(lambda r: httpx.Response(404))
    client = httpx.AsyncClient(transport=transport, base_url="https://test.local")
    toolset = CatalogToolset(config=config, http_client=client)

    with pytest.raises(ValueError, match="API key required"):
        await toolset.catalog_check_wallet()


async def test_download_schema_xsd_is_cached(catalog_config, tmp_path):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            200, content=b"<xs:schema/>", headers={"Content-Type": "application/xml"}
        )

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://sdcstudio.test.local"
    )
    toolset = CatalogToolset(config=catalog_config, http_client=client)
    first = await toolset.catalog_download_schema_xsd("clxyz123abcdefghijklmnop")
    second = await toolset.catalog_download_schema_xsd("clxyz123abcdefghijklmnop")
    assert first == second and Path(first).name == "dm-clxyz123abcdefghijklmnop.xsd"
    assert calls == ["/api/v1/catalog/dm/clxyz123abcdefghijklmnop/xsd/"]


async def test_rdf_download_follows_the_production_storage_pointer(catalog_config):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/catalog/dm/clxyz123abc/ttl/":
            return httpx.Response(
                200, json={"download_url": "https://storage.example/dm.ttl", "storage": "gcs"}
            )
        if request.url.host == "storage.example":
            assert "authorization" not in request.headers
            return httpx.Response(200, content=b"@prefix sdc: <x> .")
        return httpx.Response(404)

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://sdcstudio.test.local"
    )
    client.headers["Authorization"] = "Token secret"
    toolset = CatalogToolset(config=catalog_config, http_client=client)
    assert (await toolset.catalog_download_schema_rdf("clxyz123abc")).startswith("@prefix")
