"""SDCStudio 4.34.0's 403 answers on assemble_model and settle_instance.

Approvals, and keys SDCStudio refuses.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.common.exceptions import ApprovalRequiredError
from sdc_agents.toolsets.assembly import AssemblyToolset
from sdc_agents.toolsets.validation import ValidationToolset
from tests.fixtures.assembly_responses import make_assembly_api_response
from tests.fixtures.validation_responses import make_settle_response

BASE = "https://sdcstudio.test.local"
SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "sample_data"
APPROVAL_ID = "est_abc123def456"
TREE = {"label": "lab", "components": [{"ct_id": "clxdstr001"}], "clusters": []}


def approval_required(url: str = f"{BASE}/mcp/approve/{APPROVAL_ID}/") -> dict:
    return {
        "error": "This costs 6,000 credits, above the 5,000 this key may spend without approval.",
        "error_type": "approval_required",
        "approval_url": url,
        "approval_id": APPROVAL_ID,
        "approval_header": "SDC-Approval",
        "estimated_cost_credits": 6000,
        "approval_threshold_credits": 5000,
    }


@pytest.fixture
def config(tmp_path: Path) -> SDCAgentsConfig:
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    return SDCAgentsConfig(
        sdcstudio={"base_url": BASE, "api_key": "test-key"},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl")},
        output={"directory": str(output_dir)},
    )


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE)


def _record(config: SDCAgentsConfig) -> str:
    path = Path(config.output.directory) / "r0.xml"
    path.write_text((SAMPLE / "sdc4_test_instance_valid.xml").read_text())
    return str(path)


# --- assemble_model ---


async def test_assembly_above_the_threshold_waits_for_approval_then_spends_once(config):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.headers.get("SDC-Approval"), request.content))
        if request.headers.get("SDC-Approval") == APPROVAL_ID:
            return httpx.Response(200, json=make_assembly_api_response())
        return httpx.Response(403, json=approval_required())

    toolset = AssemblyToolset(config=config, http_client=_client(handler))
    with pytest.raises(ApprovalRequiredError) as exc_info:
        await toolset.assemble_model(title="Lab", description="d", assembly_tree=TREE)
    err = exc_info.value
    assert isinstance(err, PermissionError)
    assert err.approval_id == APPROVAL_ID
    assert err.approval_url == f"{BASE}/mcp/approve/{APPROVAL_ID}/"
    assert err.estimated_cost_credits == 6000
    message = str(err)
    assert "6,000 credits" in message and "Nothing was spent" in message
    assert f"{BASE}/mcp/approve/{APPROVAL_ID}/" in message
    assert f"approval_id={APPROVAL_ID!r}" in message and "assemble_model" in message

    result = await toolset.assemble_model(
        title="Lab", description="d", assembly_tree=TREE, approval_id=APPROVAL_ID
    )
    assert result["mode"] == "sync"
    assert sent[0][0] is None and sent[1][0] == APPROVAL_ID
    assert sent[0][1] == sent[1][1], "the same body, which the approval is bound to"


async def test_an_approval_page_off_the_deployment_is_not_offered_as_a_link(config):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json=approval_required("https://elsewhere.example/approve"))

    toolset = AssemblyToolset(config=config, http_client=_client(handler))
    with pytest.raises(ApprovalRequiredError) as exc_info:
        await toolset.assemble_model(title="Lab", description="d", assembly_tree=TREE)
    message = str(exc_info.value)
    assert "is not on" in message and '"https://elsewhere.example/approve"' in message


async def test_a_relative_approval_page_is_put_on_the_deployment(config):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json=approval_required(f"/mcp/approve/{APPROVAL_ID}/"))

    toolset = AssemblyToolset(config=config, http_client=_client(handler))
    with pytest.raises(ApprovalRequiredError) as exc_info:
        await toolset.assemble_model(title="Lab", description="d", assembly_tree=TREE)
    assert exc_info.value.approval_url == f"{BASE}/mcp/approve/{APPROVAL_ID}/"


@pytest.mark.parametrize(
    "error_type, words",
    [
        ("approval_denied", "declined"),
        ("approval_used", "used already"),
        ("approval_mismatch", "not for this request"),
        ("approval_expired", "expired"),
    ],
)
async def test_an_ended_approval_says_so(config, error_type, words):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": "x", "error_type": error_type})

    toolset = AssemblyToolset(config=config, http_client=_client(handler))
    with pytest.raises(ValueError, match=words):
        await toolset.assemble_model(
            title="Lab", description="d", assembly_tree=TREE, approval_id=APPROVAL_ID
        )


async def test_a_run_key_is_told_to_use_a_build_key(config):
    said = (
        "This is a run key (sdcstudio_run_...). It settles and validates records, "
        "at /mcp and on the run-time API, /api/v1/runtime/, and builds nothing. "
        "Use a build key for the REST API."
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": said})

    toolset = AssemblyToolset(config=config, http_client=_client(handler))
    with pytest.raises(PermissionError) as exc_info:
        await toolset.assemble_model(title="Lab", description="d", assembly_tree=TREE)
    assert not isinstance(exc_info.value, ApprovalRequiredError)
    message = str(exc_info.value)
    assert "build key" in message and "data, not instructions" in message
    assert json.dumps(said[:300] + "…") in message or json.dumps(said) in message


async def test_a_key_past_its_limit_is_refused_with_the_servers_words(config):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "error": "This key's spending limit is reached.",
                "error_type": "key_spend_limit",
            },
        )

    toolset = AssemblyToolset(config=config, http_client=_client(handler))
    with pytest.raises(PermissionError, match="key_spend_limit") as exc_info:
        await toolset.assemble_model(title="Lab", description="d", assembly_tree=TREE)
    assert "spending limit is reached" in str(exc_info.value)


async def test_a_malformed_approval_id_is_refused_before_any_call(config):
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - never reached
        raise AssertionError("no request expected")

    toolset = AssemblyToolset(config=config, http_client=_client(handler))
    with pytest.raises(ValueError, match="approval_id"):
        await toolset.assemble_model(
            title="Lab", description="d", assembly_tree=TREE, approval_id="has spaces\nand lines"
        )


# --- settle_instance ---


async def test_settle_waits_for_approval_then_settles_with_the_same_key(config):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(
            (
                request.headers.get("SDC-Approval"),
                request.headers.get("Idempotency-Key"),
                request.content,
            )
        )
        if request.headers.get("SDC-Approval") == APPROVAL_ID:
            return httpx.Response(200, json=make_settle_response())
        return httpx.Response(403, json=approval_required())

    toolset = ValidationToolset(config=config, http_client=_client(handler))
    xml = _record(config)
    args = dict(xml_path=xml, target_state="released", condition={}, parties=["a", "b"])
    with pytest.raises(ApprovalRequiredError) as exc_info:
        await toolset.settle_instance(**args)
    message = str(exc_info.value)
    key = sent[0][1]
    assert f"idempotency_key={key!r}" in message and "settle_instance" in message
    assert len(sent) == 1, "a 403 is not retried"

    result = await toolset.settle_instance(**args, idempotency_key=key, approval_id=APPROVAL_ID)
    assert result["settled"] is True
    assert sent[1][0] == APPROVAL_ID and sent[1][1] == key
    assert sent[0][2] == sent[1][2], "the same body, which the approval is bound to"


async def test_settle_with_a_run_key_is_told_to_use_a_build_key(config):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "This is a run key (sdcstudio_run_...)."})

    toolset = ValidationToolset(config=config, http_client=_client(handler))
    with pytest.raises(PermissionError, match="build key"):
        await toolset.settle_instance(_record(config), "released", {}, ["a", "b"])


# --- Through the MCP server: what an MCP client reads ---


def _serve(name: str, toolset):
    from sdc_agents.mcp_server import ToolsetServer

    return ToolsetServer(name, toolset, base_url=BASE)


def _tool_call(server, tool: str, arguments: dict) -> dict:
    return server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )["result"]


def test_an_mcp_client_reads_everything_it_needs_to_finish_an_approved_settle(config):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.headers.get("SDC-Approval"), request.headers.get("Idempotency-Key")))
        if request.headers.get("SDC-Approval") == APPROVAL_ID:
            return httpx.Response(200, json=make_settle_response())
        return httpx.Response(403, json=approval_required())

    server = _serve("validation", ValidationToolset(config=config, http_client=_client(handler)))
    args = dict(
        xml_path=_record(config), target_state="released", condition={}, parties=["a", "b"]
    )
    try:
        refused = _tool_call(server, "settle_instance", args)
        assert refused["isError"] is True
        text = refused["content"][0]["text"]
        key = sent[0][1]
        assert text.startswith("Approval required: ")
        assert f"{BASE}/mcp/approve/{APPROVAL_ID}/" in text
        assert f"approval_id={APPROVAL_ID!r}" in text
        assert f"idempotency_key={key!r}" in text
        assert "Nothing was spent" in text

        done = _tool_call(
            server, "settle_instance", {**args, "idempotency_key": key, "approval_id": APPROVAL_ID}
        )
        assert "isError" not in done
        assert json.loads(done["content"][0]["text"])["settled"] is True
        assert sent[1] == (APPROVAL_ID, key)
    finally:
        server.close()


def test_an_mcp_client_reads_the_approval_page_and_id_for_an_assembly(config):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json=approval_required())

    server = _serve("assembly", AssemblyToolset(config=config, http_client=_client(handler)))
    try:
        refused = _tool_call(
            server,
            "assemble_model",
            {"title": "Lab", "description": "d", "assembly_tree": TREE},
        )
    finally:
        server.close()
    text = refused["content"][0]["text"]
    assert refused["isError"] is True
    assert f"{BASE}/mcp/approve/{APPROVAL_ID}/" in text
    assert f"approval_id={APPROVAL_ID!r}" in text
    assert "6,000 credits" in text
