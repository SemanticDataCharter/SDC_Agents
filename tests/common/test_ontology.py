"""The person's ontology and column map, as OntoDraft exports them."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from sdc_agents.common.config import OntologyConfig
from sdc_agents.common.ontology import Ontology, read_column_map, read_terms

NS = "https://data.test/shop#"
TURTLE = """
@prefix onto: <https://data.test/shop#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix dcterms: <http://purl.org/dc/terms/> .

<https://data.test/shop> a owl:Ontology ; rdfs:label "Shop" .
onto:Scheme a skos:ConceptScheme ; skos:prefLabel "Scheme" .
onto:Invoice a owl:Class ; rdfs:label "Rechnung"@de, "Invoice"@en ;
    skos:altLabel "Bill" ; rdfs:comment "A request for payment." .
onto:InvoiceStatus a skos:Concept ; skos:prefLabel "Invoice Status" ;
    skos:definition "Whether the invoice was paid." .
onto:TicketStatus a skos:Concept ; skos:prefLabel "Ticket Status" .
onto:DueDate a skos:Concept ; skos:prefLabel "dueDate" .
onto:DemandNote a owl:Class ; rdfs:label "Demand Note" ; owl:deprecated true ;
    dcterms:isReplacedBy onto:Invoice .
onto:Unnamed a owl:Class .
"""
MAP = """database,schema,table,column,database_id,schema_id,table_id,column_id,term
shop,public,invoices,status,1,1,1,1,https://data.test/shop#InvoiceStatus
shop,public,tickets,status,1,1,2,2,https://data.test/shop#TicketStatus
shop,public,notes,kind,1,1,3,3,https://data.test/shop#DemandNote
shop,public,notes,gone,1,1,3,4,https://data.test/shop#NotThere
shop,archive,invoices,number,1,2,4,5,https://data.test/shop#Invoice
shop,public,invoices,number,1,1,1,6,https://data.test/shop#InvoiceStatus
"""


@pytest.fixture
def files(tmp_path):
    (tmp_path / "shop.ttl").write_text(TURTLE)
    (tmp_path / "map.csv").write_text(MAP)
    return {"file": str(tmp_path / "shop.ttl"), "column_map": str(tmp_path / "map.csv")}


def test_terms_are_read_with_their_words(files):
    terms = read_terms(files["file"])
    assert set(terms) == {
        NS + n for n in ("Invoice", "InvoiceStatus", "TicketStatus", "DueDate", "DemandNote")
    }
    invoice = terms[NS + "Invoice"]
    assert (invoice.label, invoice.synonyms) == ("Invoice", ("Rechnung", "Bill"))
    assert invoice.definition == "A request for payment." and invoice.types == ("Class",)
    old = terms[NS + "DemandNote"]
    assert old.deprecated and old.replaced_by == NS + "Invoice"


@pytest.mark.parametrize(
    "query,first,matched",
    [
        ("invoice", "Invoice", "label"),
        ("bills", "Invoice", "synonym"),
        ("invoice_status", "InvoiceStatus", "label"),
        ("due date", "DueDate", "label"),
        ("paid", "InvoiceStatus", "definition"),
    ],
)
def test_find_ranks_names_before_synonyms_before_definitions(files, query, first, matched):
    (term, how), *_rest = Ontology(OntologyConfig(**files)).find(query, 10)
    assert (term.iri, how) == (NS + first, matched)


def test_find_leaves_out_deprecated_terms_and_keeps_to_the_limit(files):
    ontology = Ontology(OntologyConfig(**files))
    assert ontology.find("demand", 10) == []
    assert ontology.find("wombat", 10) == []
    assert len(ontology.find("status", 1)) == 1
    with pytest.raises(ValueError, match="at least one word"):
        ontology.find(" - ", 10)


def test_each_table_gets_its_own_term(files):
    ontology = Ontology(OntologyConfig(**files))
    assert ontology.lookup("shop_db", "invoices", "status").term.iri == NS + "InvoiceStatus"
    assert ontology.lookup("shop_db", "tickets", "status").term.iri == NS + "TicketStatus"
    assert ontology.lookup("shop_db", "INVOICES", "STATUS").term.iri == NS + "InvoiceStatus"
    assert "no term" in ontology.lookup("shop_db", "customers", "status").reason


def test_an_unclear_column_gets_no_term_until_the_settings_say_which(files):
    unclear = Ontology(OntologyConfig(**files)).lookup("shop_db", "invoices", "number")
    assert unclear.term is None and "ontology.sources.shop_db" in unclear.reason
    assert {(c["schema"], c["iri"]) for c in unclear.choices} == {
        ("archive", NS + "Invoice"),
        ("public", NS + "InvoiceStatus"),
    }
    sources = {"shop_db": {"database": "shop", "schema": "archive"}}
    settled = Ontology(OntologyConfig(**files, sources=sources))
    assert settled.lookup("shop_db", "invoices", "number").term.iri == NS + "Invoice"


def test_a_deprecated_or_missing_term_is_not_given(files):
    ontology = Ontology(OntologyConfig(**files))
    old = ontology.lookup("shop_db", "notes", "kind")
    assert old.term is None and f"replaced by {NS}Invoice" in old.reason
    gone = ontology.lookup("shop_db", "notes", "gone")
    assert gone.term is None and "not a term of the ontology file" in gone.reason


def test_a_changed_file_is_read_again(files, tmp_path):
    ontology = Ontology(OntologyConfig(**files))
    assert NS + "New" not in ontology.terms()
    (tmp_path / "shop.ttl").write_text(TURTLE + 'onto:New a owl:Class ; rdfs:label "New" .')
    assert NS + "New" in ontology.terms()


def test_n_triples_are_read_too(tmp_path):
    file = tmp_path / "a.nt"
    file.write_text(
        '<https://data.test/a> <http://www.w3.org/2000/01/rdf-schema#label> "A thing" .\n'
    )
    assert read_terms(str(file))["https://data.test/a"].label == "A thing"


def test_a_wrong_file_is_named(tmp_path):
    bad = tmp_path / "bad.ttl"
    bad.write_text("this is not turtle")
    with pytest.raises(ValueError, match="cannot be read as Turtle"):
        read_terms(str(bad))
    with pytest.raises(FileNotFoundError, match="ontology.file"):
        read_terms(str(tmp_path / "none.ttl"))
    bad.write_text("a,b\n1,2\n")
    with pytest.raises(ValueError, match="no column database, schema, table, column, term"):
        read_column_map(str(bad))


def test_a_column_map_needs_the_ontology():
    with pytest.raises(ValidationError, match="needs ontology.file"):
        OntologyConfig(column_map="map.csv")
    with pytest.raises(ValueError, match="No ontology is configured"):
        Ontology(OntologyConfig()).terms()
