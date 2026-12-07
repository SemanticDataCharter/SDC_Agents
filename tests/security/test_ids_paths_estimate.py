"""Ids are checked before they go into a route or a file name; files land only where they are sent;
assembly can hold to the estimate the person saw (SDCStudio 4.30.9, as sdcmodeler 4.9.1)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.common.ids import check_ct_id
from sdc_agents.toolsets.assembly import AssemblyToolset
from sdc_agents.toolsets.catalog import CatalogToolset
from sdc_agents.toolsets.distribution import DistributionToolset

BAD_IDS = ["../../x", "a/b", "a?b", "a#b", "..", "", " clxyz", "clx\nyz", "x" * 129]


def _config(tmp_path: Path) -> SDCAgentsConfig:
    output = tmp_path / "output"
    output.mkdir(exist_ok=True)
    return SDCAgentsConfig(
        sdcstudio={"base_url": "https://test.local", "api_key": "k"},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl"), "log_level": "verbose"},
        output={"directory": str(output)},
    )


def _recording_client(calls: list, status: int = 200, body=None) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content))
        if body is not None:
            return httpx.Response(status, json=body)
        return httpx.Response(status, content=b"<xs:schema/>")

    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://test.local")


@pytest.mark.parametrize("bad", BAD_IDS)
def test_check_ct_id_refuses_anything_but_one_segment(bad):
    with pytest.raises(ValueError):
        check_ct_id(bad)


@pytest.mark.parametrize("good", ["clxyz123abc", "cq1fjrvyn0fxl1kyk9y3kr1w", "A-b_9"])
def test_check_ct_id_accepts_identifiers(good):
    assert check_ct_id(good) == good


@pytest.mark.parametrize(
    "tool",
    [
        "catalog_get_schema",
        "catalog_download_schema_rdf",
        "catalog_download_schema_xsd",
        "catalog_download_skeleton",
    ],
)
@pytest.mark.parametrize("bad", ["../../x", "a/b", "a?b"])
async def test_catalog_refuses_a_bad_ct_id_before_any_request(tmp_path, tool, bad):
    calls: list = []
    toolset = CatalogToolset(config=_config(tmp_path), http_client=_recording_client(calls))
    before = sorted(p for p in tmp_path.rglob("*") if p.is_file())
    with pytest.raises(ValueError):
        await getattr(toolset, tool)(bad)
    assert calls == []
    after = sorted(p for p in tmp_path.rglob("*") if p.is_file())
    assert after == before


def _distribution(tmp_path: Path) -> DistributionToolset:
    return DistributionToolset(config=_config(tmp_path), http_client=_recording_client([]))


@pytest.mark.parametrize("bad", ["../x.xml", "sub/x.xml", "..", ""])
async def test_a_manifest_filename_must_be_one_name(tmp_path, bad):
    dest = tmp_path / "archive"
    with pytest.raises(PermissionError):
        _distribution(tmp_path)._deliver_to_filesystem(
            str(dest), "clxyz123abc", "inst001", bad, b"data", True
        )
    assert not (tmp_path / "x.xml").exists()
    assert not dest.exists() or not any(dest.iterdir())


async def test_manifest_ids_in_the_path_must_be_one_name(tmp_path):
    pattern = str(tmp_path / "archive" / "{ct_id}" / "{instance_id}")
    with pytest.raises(PermissionError):
        _distribution(tmp_path)._deliver_to_filesystem(
            pattern, "../../escape", "inst001", "instance.xml", b"data", True
        )
    with pytest.raises(PermissionError):
        _distribution(tmp_path)._deliver_to_filesystem(
            pattern, "clxyz123abc", "../..", "instance.xml", b"data", True
        )
    assert not (tmp_path / "escape").exists()


async def test_a_plain_manifest_entry_is_still_delivered(tmp_path):
    pattern = str(tmp_path / "archive" / "{ct_id}" / "{instance_id}")
    result = _distribution(tmp_path)._deliver_to_filesystem(
        pattern, "clxyz123abc", "inst001", "instance.xml", b"data", True
    )
    assert Path(result["path"]).read_bytes() == b"data"


TREE = {"label": "t", "components": [{"ct_id": "clxdstr001"}], "clusters": []}
ESTIMATE = {
    "estimate_id": "7f3a9c1e2b4d",
    "model_credits": 500,
    "mint_credits": 0,
    "publish_credits": 0,
    "total_credits": 500,
    "total_usd": "0.50",
}


async def test_estimate_posts_the_assembly_body_to_the_estimate_route(tmp_path):
    calls: list = []
    toolset = AssemblyToolset(
        config=_config(tmp_path), http_client=_recording_client(calls, body=ESTIMATE)
    )
    result = await toolset.estimate_assembly(title="T", description="D", assembly_tree=TREE)
    assert result["total_credits"] == 500 and result["estimate_id"] == "7f3a9c1e2b4d"
    method, path, content = calls[0]
    assert (method, path) == ("POST", "/api/v1/dmgen/assemble/estimate/")
    assert json.loads(content) == {"title": "T", "description": "D", "data": TREE}


async def test_assemble_sends_the_estimate_it_was_given(tmp_path):
    calls: list = []
    toolset = AssemblyToolset(
        config=_config(tmp_path),
        http_client=_recording_client(calls, body={"ct_id": "dm1", "title": "T", "artifacts": {}}),
    )
    await toolset.assemble_model(
        title="T",
        description="D",
        assembly_tree=TREE,
        estimate_id="7f3a9c1e2b4d",
        expected_total_credits=500,
    )
    sent = json.loads(calls[0][2])
    assert sent["estimate_id"] == "7f3a9c1e2b4d" and sent["expected_total_credits"] == 500


@pytest.mark.parametrize(
    "kwargs",
    [
        {"estimate_id": "../x"},
        {"estimate_id": "7F3A9C1E2B4D"},
        {"expected_total_credits": -1},
        {"expected_total_credits": True},
        {"expected_total_credits": "500"},
        {"expected_total_credits": 500.5},
    ],
)
async def test_assemble_refuses_a_malformed_estimate_before_any_request(tmp_path, kwargs):
    calls: list = []
    toolset = AssemblyToolset(
        config=_config(tmp_path), http_client=_recording_client(calls, body={})
    )
    with pytest.raises(ValueError):
        await toolset.assemble_model(title="T", description="D", assembly_tree=TREE, **kwargs)
    assert calls == []


async def test_a_build_costing_more_than_the_person_saw_is_refused(tmp_path):
    body = {
        "error": "x",
        "error_type": "cost_above_expected",
        "total_credits": 700,
        "expected_total_credits": 500,
    }
    toolset = AssemblyToolset(
        config=_config(tmp_path), http_client=_recording_client([], 409, body)
    )
    with pytest.raises(ValueError, match="700 credits, more than the 500"):
        await toolset.assemble_model(
            title="T", description="D", assembly_tree=TREE, expected_total_credits=500
        )


async def test_a_stale_estimate_is_refused(tmp_path):
    body = {"error": "x", "error_type": "stale_estimate"}
    toolset = AssemblyToolset(
        config=_config(tmp_path), http_client=_recording_client([], 409, body)
    )
    with pytest.raises(ValueError, match="changed since the estimate"):
        await toolset.assemble_model(
            title="T", description="D", assembly_tree=TREE, estimate_id="7f3a9c1e2b4d"
        )


@pytest.mark.parametrize("bad", ["../../x", "a/b", "a>b", "x y"])
async def test_bootstrap_triplestore_refuses_a_bad_ct_id_before_any_request(tmp_path, bad):
    calls: list = []
    config = _config(tmp_path)
    config.destinations = {}
    toolset = DistributionToolset(config=config, http_client=_recording_client(calls))
    with pytest.raises(ValueError, match="Invalid ct_id"):
        await toolset.bootstrap_triplestore(ct_id=bad)
    assert calls == []
