"""Terms on new components: the column map, the two searches and the check before sending."""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import pytest

from sdc_agents.common.config import SDCAgentsConfig
from sdc_agents.toolsets.assembly import AssemblyToolset
from tests.common.test_ontology import MAP, NS, TURTLE

BASE = "https://test.local"
SCHEMA_ORG = "https://schema.org/orderStatus"
LOINC = "https://loinc.org/8480-6/"
CANDIDATES = [
    {
        "iri": SCHEMA_ORG,
        "label": "orderStatus",
        "vocabulary": "schema",
        "predicate": "skos:exactMatch",
        "predicate_id": 3,
        "reason": "The status of an order.",
        "pred_obj_id": None,
    },
    {"iri": LOINC, "label": "Systolic", "vocabulary": "loinc", "predicate": "skos:closeMatch"},
    {"iri": "not an address", "label": "x", "vocabulary": "", "predicate": "skos:closeMatch"},
]


class Studio:
    """An SDCStudio with recorded answers that keeps what it was sent."""

    def __init__(self):
        self.sent: list[httpx.Request] = []
        self.links = {"clreused00001": [NS + "Invoice"]}
        self.candidates: object = CANDIDATES
        self.project = "clproject0001"
        self.estimate = (200, None)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        path = request.url.path
        if path.endswith("/auth/modeler/"):
            return httpx.Response(200, json={"project_ct_id": self.project})
        if path.endswith("/suggest-links/"):
            return httpx.Response(200, json={"ct_id": None, "candidates": self.candidates})
        if path.endswith("/assemble/estimate/"):
            status, body = self.estimate
            return httpx.Response(status, json=body or self._estimate(json.loads(request.content)))
        if path.endswith("/assemble/"):
            return httpx.Response(202, json={"job_ct_id": "cljob00000001"})
        ct_id = path.rstrip("/").split("/")[-1]
        if ct_id in self.links:
            rows = [{"object_uri": iri} for iri in self.links[ct_id]]
            return httpx.Response(200, json={"pred_obj_details_read_only": rows})
        return httpx.Response(404, json={"detail": "Not found."})

    @staticmethod
    def _estimate(body: dict) -> dict:
        """It holds schema.org, not LOINC."""
        part, where = (
            (body["data"]["components"][0], "data.components[0]")
            if body["data"]["components"]
            else (body["data"]["clusters"][0], "data.clusters[0]")
        )
        problems = [
            {"path": f"{where}.semantic_links[{i}].iri", "reason": "Not a term it holds."}
            for i, link in enumerate(part.get("semantic_links", []))
            if link["iri"] == LOINC
        ]
        problems.append({"path": "data", "reason": "Something about the title."})
        return {"estimate_id": "0" * 12, "total_credits": 700, "problems": problems}

    def posts(self) -> list[tuple[str, dict]]:
        return [
            (r.url.path, json.loads(r.content))
            for r in self.sent
            if r.method == "POST" and r.content
        ]


@pytest.fixture
def studio() -> Studio:
    return Studio()


@pytest.fixture
def config(tmp_path: Path) -> SDCAgentsConfig:
    (tmp_path / "shop.ttl").write_text(TURTLE)
    (tmp_path / "PRIVATE_map.csv").write_text(MAP.replace("shop,", "secretdb,"))
    config = _config(tmp_path)
    config.ontology.file = str(tmp_path / "shop.ttl")
    config.ontology.column_map = str(tmp_path / "PRIVATE_map.csv")
    return config


def _config(tmp_path: Path) -> SDCAgentsConfig:
    return SDCAgentsConfig(
        sdcstudio={"base_url": BASE, "api_key": "test-key"},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl"), "log_level": "verbose"},
    )


def _toolset(config, studio) -> AssemblyToolset:
    return AssemblyToolset(
        config=config,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(studio), base_url=BASE),
    )


def _new(table, name) -> dict:
    return {"table": table, "name": name, "data_type": "string"}


def _tree(*links, **more) -> dict:
    part = {"label": "Status", "data_type": "XdString", "semantic_links": list(links), **more}
    return {"label": "Order", "components": [part], "clusters": []}


# --- The column map ---


async def test_columns_of_one_name_get_their_own_tables_term(config, studio):
    proposal = await _toolset(config, studio).propose_cluster_hierarchy(
        "shop_db", [], [_new("invoices", "status"), _new("tickets", "status")]
    )
    assert [c["semantic_links"] for c in proposal["hierarchy"]["components"]] == [
        [{"predicate": "skos:closeMatch", "iri": NS + "InvoiceStatus"}],
        [{"predicate": "skos:closeMatch", "iri": NS + "TicketStatus"}],
    ]
    first = proposal["linked"][0]
    assert (first["table"], first["column"], first["iri"]) == (
        "invoices",
        "status",
        NS + "InvoiceStatus",
    )
    assert first["user_text"] == {
        "label": "Invoice Status",
        "definition": "Whether the invoice was paid.",
    }
    assert studio.sent == []


async def test_unclear_deprecated_and_unmapped_columns_are_listed_and_not_linked(config, studio):
    columns = [_new("invoices", "number"), _new("notes", "kind"), _new("x", "y")]
    columns.append({"name": "loose", "data_type": "string"})
    proposal = await _toolset(config, studio).propose_cluster_hierarchy("shop_db", [], columns)
    assert all("semantic_links" not in c for c in proposal["hierarchy"]["components"])
    unclear, old, unmapped, loose = proposal["not_linked"]
    assert len(unclear["choices"]) == 2 and "ontology.sources" in unclear["reason"]
    assert "deprecated" in old["reason"] and "no term" in unmapped["reason"]
    assert "table is not known" in loose["reason"]


async def test_the_table_is_taken_from_the_introspection_when_left_out(config, studio):
    path = Path(config.cache.root) / "introspections" / "shop_db.json"
    toolset = _toolset(config, studio)
    column = {"name": "status", "metadata": {"source_table": "tickets"}}
    path.write_text(json.dumps({"columns": [column]}))
    new = {"name": "status", "data_type": "string"}
    proposal = await toolset.propose_cluster_hierarchy("shop_db", [], [new])
    assert proposal["linked"][0]["iri"] == NS + "TicketStatus"
    both = [column, {"name": "status", "metadata": {"source_table": "invoices"}}]
    path.write_text(json.dumps({"columns": both}))
    proposal = await toolset.propose_cluster_hierarchy("shop_db", [], [new])
    assert proposal["linked"] == []


@pytest.mark.parametrize(
    "links,says",
    [
        ([NS + "InvoiceStatus"], None),
        ([NS + "Invoice"], "does not link"),
        ([], "does not link"),
        (None, "could not be read"),
    ],
)
async def test_a_reused_component_without_the_term_is_named(config, studio, links, says):
    studio.links = {} if links is None else {"clreused00001": links}
    match = {
        "table": "invoices",
        "column": "status",
        "ct_id": "clreused00001",
        "type": "XdToken",
        "data_type": "string",
    }
    proposal = await _toolset(config, studio).propose_cluster_hierarchy("shop_db", [match])
    assert proposal["hierarchy"]["components"] == [{"ct_id": "clreused00001"}]
    assert studio.sent[0].url.path == "/api/v1/dmgen/xd-tokens/clreused00001/"
    rows = proposal["reused_without_term"]
    assert [says in r["reason"] and r["iri"] == NS + "InvoiceStatus" for r in rows] == (
        [True] if says else []
    )


async def test_without_an_ontology_the_proposal_is_as_before(tmp_path, studio):
    proposal = await _toolset(_config(tmp_path), studio).propose_cluster_hierarchy(
        "shop_db", [{"column": "a", "ct_id": "clreused00001"}], [_new("invoices", "status")]
    )
    assert proposal == {
        "hierarchy": {
            "label": "shop-db",
            "components": [
                {"ct_id": "clreused00001"},
                {"label": "status", "data_type": "string"},
            ],
            "clusters": [],
        },
        "cluster_count": 1,
        "new_component_count": 1,
        "reuse_component_count": 1,
    }
    assert studio.sent == []


# --- find_terms ---


async def test_find_terms_reads_the_file_and_calls_nobody(config, studio):
    found = await _toolset(config, studio).find_terms("bill")
    (term,) = found["terms"]
    assert term["iri"] == NS + "Invoice" and term["matched"] == "synonym"
    assert term["user_text"]["label"] == "Invoice"
    assert term["user_text"]["synonyms"] == ["Rechnung", "Bill"]
    assert studio.sent == []


async def test_find_terms_needs_a_file_and_a_sensible_limit(config, tmp_path, studio):
    with pytest.raises(ValueError, match="suggest_terms"):
        await _toolset(_config(tmp_path), studio).find_terms("bill")
    for limit in (0, 11, True, "3"):
        with pytest.raises(ValueError, match="limit"):
            await _toolset(config, studio).find_terms("bill", limit)


# --- suggest_terms ---


async def test_suggestions_say_which_can_be_stated(tmp_path, studio):
    found = await _toolset(_config(tmp_path), studio).suggest_terms(
        "Order Status", "Where the order is", "token"
    )
    known, code = found["terms"]
    assert (known["iri"], known["predicate"], known["can_state"]) == (
        SCHEMA_ORG,
        "skos:exactMatch",
        True,
    )
    assert known["user_text"]["reason"] == "The status of an order."
    assert code["can_state"] is False and code["user_text"]["why_not"] == "Not a term it holds."
    (path, asked), (estimate_path, estimate) = studio.posts()
    assert path == "/api/v1/dmgen/xd-tokens/suggest-links/"
    assert asked == {
        "project": "clproject0001",
        "label": "Order Status",
        "description": "Where the order is",
    }
    assert estimate_path.endswith("/estimate/") and estimate["publish"] is False


async def test_a_group_can_be_asked_about(tmp_path, studio):
    found = await _toolset(_config(tmp_path), studio).suggest_terms("Order", data_type="Cluster")
    assert [t["can_state"] for t in found["terms"]] == [True, False]
    assert studio.posts()[0][0] == "/api/v1/dmgen/clusters/suggest-links/"


@pytest.mark.parametrize(
    "answer",
    [
        (400, {"error": "Invalid request"}),
        (200, {"total_credits": 1}),
        (
            200,
            {"problems": [{"path": "data.components[0].semantic_links", "reason": "Unread."}]},
        ),
    ],
)
async def test_can_state_is_null_when_it_cannot_be_found_out(tmp_path, studio, answer):
    studio.estimate = answer
    found = await _toolset(_config(tmp_path), studio).suggest_terms("Order Status")
    assert [t["can_state"] for t in found["terms"]] == [None, None]


async def test_no_suggestion_asks_for_no_estimate(tmp_path, studio):
    studio.candidates = []
    found = await _toolset(_config(tmp_path), studio).suggest_terms("Order Status")
    assert found["terms"] == [] and len(studio.posts()) == 1


async def test_suggestions_need_a_label_a_type_and_a_project(tmp_path, studio):
    toolset = _toolset(_config(tmp_path), studio)
    with pytest.raises(ValueError, match="label"):
        await toolset.suggest_terms(" ")
    with pytest.raises(ValueError, match="not a component type"):
        await toolset.suggest_terms("a", data_type="Widget")
    assert studio.sent == []
    studio.project = None
    with pytest.raises(ValueError, match="no current project"):
        await toolset.suggest_terms("a")


# --- The check before anything is sent ---


@pytest.mark.parametrize("call", ["estimate_assembly", "assemble_model"])
@pytest.mark.parametrize(
    "link,says",
    [
        ({"iri": SCHEMA_ORG}, "not a term of the ontology file"),
        ({"iri": NS + "DemandNote"}, f"replaced by {NS}Invoice"),
        ({"iri": "Invoice"}, "not a term of the ontology file"),
        ({"predicate": "skos:closeMatch"}, "a link is"),
        ("https://data.test/shop#Invoice", "a link is"),
    ],
)
async def test_an_address_from_nowhere_is_refused_and_nothing_sent(
    config, studio, call, link, says
):
    nested = {"label": "Top", "components": [], "clusters": [_tree(link)]}
    with pytest.raises(ValueError) as refused:
        await getattr(_toolset(config, studio), call)("T", "D", nested)
    assert says in str(refused.value)
    assert "data.clusters[0].components[0].semantic_links[0]" in str(refused.value)
    assert studio.sent == []


async def test_links_on_a_group_and_the_root_are_checked_too(config, studio):
    bad = [{"iri": "https://data.test/made-up"}]
    tree = {"label": "T", "components": [], "semantic_links": bad}
    tree["clusters"] = [{"label": "G", "components": [], "semantic_links": bad}]
    with pytest.raises(ValueError) as refused:
        await _toolset(config, studio).estimate_assembly("T", "D", tree)
    assert "data.semantic_links[0]" in str(refused.value)
    assert "data.clusters[0].semantic_links[0]" in str(refused.value)


async def test_a_term_of_the_file_is_sent_as_it_is(config, studio):
    tree = _tree({"predicate": "skos:closeMatch", "iri": NS + "InvoiceStatus"})
    await _toolset(config, studio).assemble_model("T", "D", tree)
    assert studio.posts() == [
        ("/api/v1/dmgen/assemble/", {"title": "T", "description": "D", "data": tree})
    ]


async def test_a_suggested_address_is_taken_also_after_a_restart(tmp_path, studio):
    config = _config(tmp_path)
    tree = _tree({"predicate": "skos:exactMatch", "iri": SCHEMA_ORG})
    with pytest.raises(ValueError, match="No ontology file is configured"):
        await _toolset(config, studio).estimate_assembly("T", "D", tree)
    await _toolset(config, studio).suggest_terms("Order Status")
    await _toolset(config, studio).estimate_assembly("T", "D", tree)
    config.sdcstudio.base_url = "https://another.local"  # another SDCStudio suggested nothing
    with pytest.raises(ValueError, match="did not suggest"):
        await _toolset(config, studio).estimate_assembly("T", "D", tree)


async def test_a_suggestion_ends_after_the_cache_time(tmp_path, studio, monkeypatch):
    toolset = _toolset(_config(tmp_path), studio)
    await toolset.suggest_terms("Order Status")
    later = time.time() + 25 * 3600
    monkeypatch.setattr("sdc_agents.common.ontology.time.time", lambda: later)
    with pytest.raises(ValueError, match="did not suggest"):
        await toolset.estimate_assembly("T", "D", _tree({"iri": SCHEMA_ORG}))


async def test_a_term_the_file_marks_deprecated_is_refused_though_suggested(config, studio):
    studio.candidates = [{**CANDIDATES[0], "iri": NS + "DemandNote"}]
    toolset = _toolset(config, studio)
    await toolset.suggest_terms("Demand Note")
    with pytest.raises(ValueError, match="deprecated"):
        await toolset.estimate_assembly("T", "D", _tree({"iri": NS + "DemandNote"}))


async def test_nothing_of_the_column_map_leaves(config, studio):
    """No database, schema or file name reaches SDCStudio or the audit log."""
    toolset = _toolset(config, studio)
    proposal = await toolset.propose_cluster_hierarchy(
        "shop_db", [], [_new("invoices", "status"), _new("invoices", "number")]
    )
    await toolset.estimate_assembly("T", "D", proposal["hierarchy"])
    await toolset.assemble_model("T", "D", proposal["hierarchy"])
    sent = " ".join(str(r.url) + r.content.decode() for r in studio.sent)
    logged = Path(config.audit.path).read_text()
    for private in ("secretdb", "archive", "PRIVATE_map", "shop.ttl"):
        assert private not in sent and private not in logged


async def test_the_estimate_shows_each_link_and_each_problem(config, studio):
    """The person confirms the links from this answer, so nothing of them may be lost."""
    iri = NS + "InvoiceStatus"
    link = {
        "predicate": "skos:closeMatch",
        "iri": iri,
        "label": "Invoice Status",
        "definition": "Whether the invoice was paid.",
    }
    problem = {
        "path": "data.components[1].semantic_links[0].iri",
        "reason": "The term is deprecated.",
        "replaced_by": iri,
    }
    answer = {
        "total_credits": 700,
        "mint": [{"label": "Status", "type": "XdString", "semantic_links": [link]}],
        "problems": [problem],
    }
    studio.estimate = (200, answer)
    result = await _toolset(config, studio).estimate_assembly("T", "D", _tree({"iri": iri}))
    assert result["mint"][0]["semantic_links"] == [{"user_text": link}]
    assert result["problems"] == [{"user_text": problem}]
