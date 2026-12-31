"""Columns of several tables, coded values, and the reason for a refusal (4.12.0)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.toolsets.assembly import AssemblyToolset

BASE = "https://test.local"


@pytest.fixture
def config(tmp_path: Path) -> SDCAgentsConfig:
    return SDCAgentsConfig(
        sdcstudio={"base_url": BASE, "api_key": "test-key"},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl")},
    )


def _toolset(config, handler=None) -> AssemblyToolset:
    transport = httpx.MockTransport(
        handler or (lambda r: httpx.Response(200, json={"results": []}))
    )
    return AssemblyToolset(
        config=config, http_client=httpx.AsyncClient(transport=transport, base_url=BASE)
    )


def _column(name, table=None, **more) -> dict:
    metadata = {"source_table": table} if table else {}
    return {"name": name, "data_type": "string", "description": "", "metadata": metadata, **more}


def _introspected(config, name, columns, **more) -> None:
    path = Path(config.cache.root) / "introspections" / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"datasource": name, "columns": columns, **more}))


# --- Columns with one name in two tables ---


def _one_match(request: httpx.Request) -> httpx.Response:
    """The library has a component that matches the description of the order's status only."""
    if "/dmgen/components/" in request.url.path and "order" in request.url.params["search"]:
        component = {"ct_id": "clorderstatus1", "label": "Order Status", "type": "xdstring"}
        return httpx.Response(200, json={"results": [component]})
    return httpx.Response(200, json={"results": []})


async def test_a_match_in_one_table_does_not_take_the_other_tables_column(config):
    toolset = _toolset(config, _one_match)
    _introspected(
        config,
        "shop",
        [
            _column("status", "orders", description="Order Status"),
            _column("status", "tickets", description="Ticket progress"),
        ],
    )
    found = await toolset.discover_components("shop")
    assert [(m["table"], m["column"]) for m in found["matches"]] == [("orders", "status")]
    assert [(u["table"], u["name"]) for u in found["unmatched"]] == [("tickets", "status")]
    assert found["tables"] == ["orders", "tickets"]


async def test_one_table_can_be_asked_for(config):
    toolset = _toolset(config)
    _introspected(config, "shop", [_column("status", "orders"), _column("status", "tickets")])
    found = await toolset.discover_components("shop", table="tickets")
    assert [u["table"] for u in found["unmatched"]] == ["tickets"]
    assert found["tables"] == ["tickets"]


async def test_an_unknown_table_is_refused_with_the_tables_there_are(config):
    toolset = _toolset(config)
    _introspected(config, "shop", [_column("status", "orders"), _column("status", "tickets")])
    with pytest.raises(ValueError, match="orders, tickets"):
        await toolset.discover_components("shop", table="ticket")


async def test_a_single_bigquery_table_is_named_by_the_introspection(config):
    toolset = _toolset(config)
    _introspected(config, "bq", [_column("status")], table="orders")
    found = await toolset.discover_components("bq")
    assert found["unmatched"][0]["table"] == "orders"


async def test_a_file_has_no_tables(config):
    toolset = _toolset(config)
    _introspected(config, "csv", [_column("status")])
    found = await toolset.discover_components("csv")
    assert "tables" not in found and "table" not in found["unmatched"][0]


async def test_a_match_made_new_keeps_what_the_column_says(config):
    """A new component instead of the one found: the match, less its ct_id, is enough."""
    toolset = _toolset(config, _one_match)
    _introspected(config, "shop", [_column("status", "orders", description="Order Status")])
    (match,) = (await toolset.discover_components("shop"))["matches"]
    del match["ct_id"]
    proposal = await toolset.propose_cluster_hierarchy("shop", [match])
    assert proposal["hierarchy"]["components"] == [
        {"label": "status", "data_type": "string", "description": "Order Status"}
    ]


# --- Coded values ---


@pytest.mark.parametrize(
    "given,made",
    [
        ("integer", "XdToken"),
        ("decimal", "XdToken"),
        ("string", "XdToken"),
        ("XdCount", "XdToken"),
        ("XdString", "XdString"),
    ],
)
async def test_value_labels_become_allowed_values(config, given, made):
    column = {"name": "cond", "data_type": given, "enumeration": {"1": "Good\nor new", "2": ""}}
    proposal = await _toolset(config).propose_cluster_hierarchy("s", [], [column])
    assert proposal["hierarchy"]["components"] == [
        {
            "label": "cond",
            "data_type": made,
            "constraints": {
                "values": [{"value": "1", "description": "Good or new"}, {"value": "2"}]
            },
        }
    ]
    assert proposal["coded_columns"] == [{"column": "cond", "data_type": made, "values": 2}]


async def test_value_labels_on_a_measurement_do_not_limit_it(config):
    """A unit says the numbers are measurements; the labels then name special codes such as 777."""
    column = {
        "name": "BPXSY1",
        "data_type": "decimal",
        "units": "mmHg",
        "enumeration": {"777": "Refused"},
    }
    proposal = await _toolset(config).propose_cluster_hierarchy("s", [], [column])
    assert proposal["hierarchy"]["components"] == [
        {"label": "BPXSY1", "data_type": "decimal", "units": "mmHg"}
    ]
    (left_out,) = proposal["values_left_out"]
    assert left_out["column"] == "BPXSY1" and "unit" in left_out["reason"]


# --- Why SDCStudio refused ---

TREE = {"label": "m", "components": [{"label": "a", "data_type": "XdString"}], "clusters": []}


def _refuses(body):
    return lambda request: httpx.Response(400, json=body)


@pytest.mark.parametrize("call", ["estimate_assembly", "assemble_model"])
@pytest.mark.parametrize(
    "body,says",
    [
        (
            {
                "error": "Invalid component references",
                "errors": [
                    {
                        "path": "data.components[0].semantic_links[0].iri",
                        "reason": "It is deprecated.",
                        "replaced_by": "https://data.test/vocab#New",
                    }
                ],
            },
            ["data.components[0].semantic_links[0].iri", "deprecated", "vocab#New"],
        ),
        (
            {
                "error": "Invalid request",
                "details": {"data": {"components": [{}, {"colour": ["A component takes ct_id"]}]}},
            },
            ["data.components[1].colour", "A component takes ct_id"],
        ),
        ({"error": "Something else"}, ["Something else"]),
        (["odd"], ["odd"]),
    ],
)
async def test_a_refusal_says_why(config, call, body, says):
    toolset = _toolset(config, _refuses(body))
    with pytest.raises(ValueError) as refused:
        await getattr(toolset, call)("T", "D", TREE)
    for text in says:
        assert text in str(refused.value)
