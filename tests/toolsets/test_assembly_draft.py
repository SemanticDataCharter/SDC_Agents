"""Draft mode: the publish choice, what the result says the model is, the build's status, and the
drafts-only setting (SDCStudio 4.37.21 or later)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.toolsets.assembly import AssemblyToolset

BASE = "https://test.local"
TREE = {"label": "Root", "components": [{"ct_id": "clxdstr001"}], "clusters": []}
JOB = "cljob00assembly1"


def _config(tmp_path: Path, **sdcstudio) -> SDCAgentsConfig:
    return SDCAgentsConfig(
        sdcstudio={"base_url": BASE, "api_key": "k", **sdcstudio},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl")},
    )


def _toolset(tmp_path, body, status=200, **sdcstudio):
    calls: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, request.content))
        return httpx.Response(status, json=body)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE)
    return AssemblyToolset(config=_config(tmp_path, **sdcstudio), http_client=client), calls


def _estimate(**extra) -> dict:
    return {"estimate_id": "abcdef012345", "total_credits": 700, **extra}


def _model(**extra) -> dict:
    return {"ct_id": "cldm1", "title": "T", "artifacts": {}, **extra}


# --- The choice, in both requests ---


async def test_without_publish_the_requests_are_what_they_were(tmp_path):
    expected = {"title": "T", "description": "D", "data": TREE}
    toolset, calls = _toolset(tmp_path, _estimate())
    await toolset.estimate_assembly("T", "D", TREE)
    assert json.loads(calls[0][2]) == expected
    toolset, calls = _toolset(tmp_path, _model(published=True))
    await toolset.assemble_model("T", "D", TREE)
    assert json.loads(calls[0][2]) == expected


async def test_a_draft_is_asked_for_in_both_requests(tmp_path):
    toolset, calls = _toolset(tmp_path, _estimate())
    await toolset.estimate_assembly("T", "D", TREE, publish=False)
    assert json.loads(calls[0][2])["publish"] is False
    toolset, calls = _toolset(tmp_path, _model(published=False))
    await toolset.assemble_model("T", "D", TREE, publish=False)
    assert json.loads(calls[0][2])["publish"] is False


async def test_a_draft_estimate_does_not_say_the_run_publishes(tmp_path):
    parts = [{"type": "DM", "label": "T"}]
    toolset, _ = _toolset(tmp_path, _estimate(will_publish=parts))
    draft = await toolset.estimate_assembly("T", "D", TREE, publish=False)
    assert draft["publish"] is False
    assert "will_publish" not in draft
    assert draft["would_publish_later"] == [{"type": "DM", "user_text": {"label": "T"}}]
    published = await toolset.estimate_assembly("T", "D", TREE)
    assert published["publish"] is True and "will_publish" in published
    assert "would_publish_later" not in published


@pytest.mark.parametrize("bad", [None, "false", 0])
async def test_publish_must_be_true_or_false(tmp_path, bad):
    toolset, calls = _toolset(tmp_path, _model())
    with pytest.raises(ValueError, match="publish must be"):
        await toolset.assemble_model("T", "D", TREE, publish=bad)
    assert calls == []


@pytest.mark.parametrize(
    "error_type,said",
    [("stale_estimate", "publish choice"), ("title_taken", "another title")],
)
async def test_refusals_name_what_to_change(tmp_path, error_type, said):
    toolset, _ = _toolset(tmp_path, {"error": "x", "error_type": error_type}, status=409)
    with pytest.raises(ValueError, match=said) as refused:
        await toolset.assemble_model("T", "D", TREE)
    assert "retired" not in str(refused.value)


# --- What the model is now ---


@pytest.mark.parametrize("sent", [True, False])
@pytest.mark.parametrize(
    "server,status",
    [({"published": True}, "published"), ({"published": False}, "draft"), ({}, "unknown")],
)
async def test_status_is_the_servers_word_not_the_flag(tmp_path, sent, server, status):
    toolset, _ = _toolset(tmp_path, _model(**server))
    result = await toolset.assemble_model("T", "D", TREE, publish=sent)
    assert result["status"] == status


async def test_a_draft_links_to_the_page_that_opens_it(tmp_path):
    body = _model(published=False, generated=False, bench_url="/app/models/bench/cldm1")
    toolset, _ = _toolset(tmp_path, body)
    result = await toolset.assemble_model("T", "D", TREE, publish=False)
    assert result["bench_url"] == f"{BASE}/app/models/bench/cldm1"
    assert result["generated"] is False


@pytest.mark.parametrize("url", ["https://elsewhere.example/x", "//elsewhere.example/x"])
async def test_a_link_elsewhere_is_quoted(tmp_path, url):
    toolset, _ = _toolset(tmp_path, _model(published=False, bench_url=url))
    result = await toolset.assemble_model("T", "D", TREE, publish=False)
    assert "bench_url" not in result and result["user_text"]["bench_url"] == url
    toolset, _ = _toolset(
        tmp_path, _job("completed", publish=False, published=False, bench_url=url)
    )
    result = await toolset.assembly_status(JOB)
    assert "bench_url" not in result and result["user_text"]["bench_url"] == url


async def test_a_background_build_returns_its_job(tmp_path):
    body = {"status": "processing", "task_id": "t1", "job_ct_id": JOB}
    toolset, _ = _toolset(tmp_path, body, status=202)
    result = await toolset.assemble_model("T", "D", TREE)
    assert result["status"] == "processing" and result["job_ct_id"] == JOB


# --- assembly_status ---


def _job(status, *, dm="cldm1", error="", step="done", **result) -> dict:
    if dm:
        result = {"dm_ct_id": dm, "bench_url": f"/app/models/bench/{dm}", **result}
    return {
        "ct_id": JOB,
        "kind": "assemble",
        "status": status,
        "step": step,
        "error": error,
        "result": result,
        "cost_credits": 700,
        "dm_ct_id": dm,
    }


@pytest.mark.parametrize(
    "job,outcome,linked",
    [
        (_job("queued", dm=None), "running", False),
        (_job("running", step="publishing", publish=True, published=False), "running", False),
        (_job("completed", publish=True, published=True), "published", False),
        (_job("failed", published=True, finalize_error="Not generated: x"), "published", False),
        (_job("completed", publish=False, published=False), "draft", True),
        (_job("failed", publish=False, published=False, finalize_error="x"), "draft", True),
        (_job("failed", publish=True, published=False, finalize_error="x"), "not_published", True),
        (_job("failed", published=False, finalize_error="x"), "not_published", True),
        (_job("failed", dm=None, error="No model"), "no_model", False),
        (_job("completed", publish=False), "unknown", False),
    ],
)
async def test_each_outcome(tmp_path, job, outcome, linked):
    toolset, calls = _toolset(tmp_path, job)
    result = await toolset.assembly_status(JOB)
    assert [(m, p) for m, p, _ in calls] == [("GET", f"/api/v1/jobs/{JOB}/")]
    assert result["outcome"] == outcome
    assert result["cost_credits"] == 700
    assert ("bench_url" in result) is linked
    if linked:
        assert result["bench_url"] == f"{BASE}/app/models/bench/cldm1"
    assert ("dm_ct_id" in result) is (outcome not in ("running", "no_model"))


async def test_the_reason_is_whole_and_quoted(tmp_path):
    reason = "Not published: " + "x" * 1400 + " the end"
    job = _job("failed", error=reason, publish=True, published=False, finalize_error=reason)
    toolset, _ = _toolset(tmp_path, job)
    result = await toolset.assembly_status(JOB)
    assert result["user_text"]["finalize_error"] == reason
    assert "finalize_error" not in result and "error" not in result


async def test_each_new_part_comes_with_its_concepts(tmp_path):
    links = [
        {
            "ct_id": "clnew1",
            "type": "XdString",
            "label": "Status",
            "links": [
                {
                    "predicate": "skos:exactMatch",
                    "iri": "https://data.example.org/vocab/status",
                    "label": "Status",
                    "source": "stated",
                }
            ],
        },
        {"ct_id": "clnew2", "type": "XdCount", "label": "Items", "links": []},
    ]
    toolset, _ = _toolset(
        tmp_path, _job("completed", publish=False, published=False, concept_links=links)
    )
    first, second = (await toolset.assembly_status(JOB))["concept_links"]
    assert first["ct_id"] == "clnew1"
    assert first["links"][0]["user_text"]["iri"] == "https://data.example.org/vocab/status"
    assert first["links"][0]["user_text"]["source"] == "stated"
    assert second["user_text"] == {"label": "Items"} and second["links"] == []


async def test_the_contextual_parts_attached_are_named(tmp_path):
    attached = {"subject": {"ct_id": "clsubject0001"}}
    toolset, _ = _toolset(
        tmp_path, _job("completed", publish=False, published=False, contextual=attached)
    )
    assert (await toolset.assembly_status(JOB))["contextual"] == attached


@pytest.mark.parametrize("bad", ["", "../x", "a/b", "a?b", None])
async def test_a_malformed_job_id_makes_no_request(tmp_path, bad):
    toolset, calls = _toolset(tmp_path, _job("completed"))
    with pytest.raises(ValueError, match="job_ct_id"):
        await toolset.assembly_status(bad)
    assert calls == []


async def test_a_job_that_is_not_there_or_not_a_build(tmp_path):
    toolset, _ = _toolset(tmp_path, {"error": "No such job."}, status=404)
    with pytest.raises(ValueError, match="no job"):
        await toolset.assembly_status(JOB)
    toolset, _ = _toolset(tmp_path, {**_job("completed"), "kind": "generate_app"})
    with pytest.raises(ValueError, match="not a model build"):
        await toolset.assembly_status(JOB)


# --- Drafts only ---


@pytest.mark.parametrize("tool", ["estimate_assembly", "assemble_model"])
async def test_drafts_only_refuses_a_publishing_call_before_any_request(tmp_path, tool):
    body = _model(published=False, **_estimate())
    toolset, calls = _toolset(tmp_path, body, allow_publish=False)
    for choice in ({}, {"publish": True}):
        with pytest.raises(ValueError, match="publish: false"):
            await getattr(toolset, tool)("T", "D", TREE, **choice)
    assert calls == []
    await getattr(toolset, tool)("T", "D", TREE, publish=False)
    assert len(calls) == 1


async def test_a_refused_key_comes_with_the_servers_reason(tmp_path):
    body = {"detail": "Invalid, revoked or expired API token."}
    toolset, _ = _toolset(tmp_path, body, status=403)
    with pytest.raises(PermissionError, match="revoked or expired"):
        await toolset.estimate_assembly("T", "D", TREE)
    with pytest.raises(PermissionError, match="revoked or expired"):
        await toolset.assembly_status(JOB)


@pytest.mark.parametrize("failure", [httpx.ReadTimeout, httpx.RemoteProtocolError, 502, 504])
async def test_no_answer_to_a_build_warns_against_building_again(tmp_path, failure):
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(failure, int):
            return httpx.Response(failure)
        raise failure("gone", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE)
    toolset = AssemblyToolset(config=_config(tmp_path), http_client=client)
    with pytest.raises(RuntimeError, match="may have been built and charged"):
        await toolset.assemble_model("T", "D", TREE)


async def test_a_build_that_was_never_sent_says_only_that(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE)
    toolset = AssemblyToolset(config=_config(tmp_path), http_client=client)
    with pytest.raises(httpx.ConnectError):
        await toolset.assemble_model("T", "D", TREE)


async def test_a_build_is_given_time_to_answer(tmp_path):
    toolset = AssemblyToolset(config=_config(tmp_path))
    assert toolset._http.timeout.read == 120
    await toolset.close()
