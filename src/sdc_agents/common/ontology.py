"""The person's own ontology and column map, both exported from OntoDraft and read from disk.

The ontology (Turtle or N-Triples) gives the terms a new component may be linked to. The column
map (CSV) says which of them a database column means. Neither file is changed, and neither is
sent to SDCStudio: a term's address reaches it only on a component the person is shown.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from sdc_agents.common.config import OntologyConfig

MAX_BYTES = 10 * 1024 * 1024  # what SDCStudio accepts
MAP_FIELDS = ("database", "schema", "table", "column", "term")

#: What names and describes a term, as SDCStudio reads them; the first that is there wins.
_NAMES = (
    "http://www.w3.org/2000/01/rdf-schema#label",
    "http://www.w3.org/2004/02/skos/core#prefLabel",
    "https://schema.org/name",
    "http://purl.org/dc/elements/1.1/title",
    "http://purl.org/dc/terms/title",
    "http://xmlns.com/foaf/0.1/name",
)
_DEFINITIONS = (
    "http://www.w3.org/2004/02/skos/core#definition",
    "http://www.w3.org/2000/01/rdf-schema#comment",
    "https://schema.org/description",
    "http://purl.org/dc/elements/1.1/description",
    "http://purl.org/dc/terms/description",
    "http://purl.obolibrary.org/obo/IAO_0000115",
)
_REPLACED_BY = (
    "http://purl.org/dc/terms/isReplacedBy",
    "http://purl.obolibrary.org/obo/IAO_0100001",
)
#: Containers of terms, not terms.
_CONTAINERS = frozenset(
    {
        "http://www.w3.org/2002/07/owl#Ontology",
        "http://www.w3.org/2004/02/skos/core#ConceptScheme",
    }
)


@dataclass(frozen=True)
class Term:
    """One term of the ontology."""

    iri: str
    label: str
    synonyms: tuple[str, ...] = ()
    definition: str = ""
    types: tuple[str, ...] = ()
    deprecated: bool = False
    replaced_by: str = ""


@dataclass
class Lookup:
    """What the column map says of one column: a term, or why there is none."""

    term: Optional[Term] = None
    reason: str = ""
    choices: list[dict] = field(default_factory=list)


def _words(text: str) -> list[str]:
    """A name's words in lower case: ``orderDate``, ``order_date`` and ``Order Date`` are one."""
    split = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return re.findall(r"[^\W_]+", split.casefold())


def _same_word(a: str, b: str) -> bool:
    """Equal, or one is the other's plural."""
    return a == b or (min(len(a), len(b)) > 3 and (a + "s" == b or b + "s" == a))


def _share(wanted: list[str], text: str) -> float:
    """How many of the wanted words are in the text, from 0 to 1."""
    have = _words(text)
    return sum(any(_same_word(w, h) for h in have) for w in wanted) / len(wanted)


def _read(path: str, what: str) -> bytes:
    file = Path(path)
    if not file.is_file():
        raise FileNotFoundError(f"{what} is not a file: {path}")
    if file.stat().st_size > MAX_BYTES:
        raise ValueError(f"{what} is over {MAX_BYTES // 1024 // 1024} MB: {path}")
    return file.read_bytes()


def read_terms(path: str) -> dict[str, Term]:
    """Every named term of a Turtle or N-Triples file, by address."""
    import rdflib

    content = _read(path, "ontology.file")
    form, name = ("nt", "N-Triples") if path.lower().endswith(".nt") else ("turtle", "Turtle")
    graph = rdflib.Graph()
    try:
        graph.parse(data=content, format=form)
    except Exception as exc:  # rdflib's parsers raise several unrelated types
        raise ValueError(
            f"ontology.file cannot be read as {name}: {path} ({type(exc).__name__})"
        ) from exc

    def texts(subject, predicates) -> list[str]:
        """English first, then text with no language, then the rest; the same order every time."""
        found = []
        for rank, predicate in enumerate(predicates):
            for value in graph.objects(subject, rdflib.URIRef(predicate)):
                if isinstance(value, rdflib.Literal) and str(value).strip():
                    language = (value.language or "").lower()
                    order = 0 if language.split("-")[0] == "en" else 1 if not language else 2
                    found.append((order, rank, language, " ".join(str(value).split())))
        return list(dict.fromkeys(text for *_order, text in sorted(found)))

    terms = {}
    for subject in set(graph.subjects()):
        iri = str(subject)
        if not isinstance(subject, rdflib.URIRef) or not iri.startswith(("http://", "https://")):
            continue
        types = sorted(str(t) for t in graph.objects(subject, rdflib.RDF.type))
        names = texts(subject, _NAMES)
        if not names or _CONTAINERS & set(types):
            continue
        synonyms = [*names[1:], *texts(subject, (str(rdflib.SKOS.altLabel),))]
        replaced = sorted(
            str(o)
            for p in _REPLACED_BY
            for o in graph.objects(subject, rdflib.URIRef(p))
            if isinstance(o, rdflib.URIRef)
        )
        terms[iri] = Term(
            iri=iri,
            label=names[0],
            synonyms=tuple(s for s in dict.fromkeys(synonyms) if s != names[0]),
            definition=next(iter(texts(subject, _DEFINITIONS)), ""),
            types=tuple(re.split(r"[#/]", t)[-1] for t in types),
            deprecated=any(
                str(v).lower() in ("true", "1")
                for v in graph.objects(subject, rdflib.OWL.deprecated)
            ),
            replaced_by=replaced[0] if replaced else "",
        )
    if not terms:
        raise ValueError(f"ontology.file has no term with a name: {path}")
    return terms


def read_column_map(path: str) -> list[dict[str, str]]:
    """The rows of the column map OntoDraft exports."""
    try:
        text = _read(path, "ontology.column_map").decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"ontology.column_map is not UTF-8 text: {path}") from exc
    reader = csv.DictReader(io.StringIO(text))
    missing = [f for f in MAP_FIELDS if f not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(
            f"ontology.column_map has no column {', '.join(missing)}: {path}. It is the CSV file "
            "OntoDraft gives under Auto Ontology, Column map."
        )
    return [{f: (row.get(f) or "").strip() for f in MAP_FIELDS} for row in reader]


class Ontology:
    """The configured files, read once and again when either changes on disk."""

    def __init__(self, config: OntologyConfig):
        self._config = config
        self._cache: dict[str, tuple[tuple[int, int], object]] = {}

    def _current(self, path: str, read):
        stat = Path(path).stat() if Path(path).is_file() else None
        stamp = (stat.st_mtime_ns, stat.st_size) if stat else (0, 0)
        if path not in self._cache or self._cache[path][0] != stamp:
            self._cache[path] = (stamp, read(path))
        return self._cache[path][1]

    @property
    def configured(self) -> bool:
        return bool(self._config.file)

    @property
    def has_map(self) -> bool:
        return bool(self._config.file and self._config.column_map)

    def terms(self) -> dict[str, Term]:
        if not self._config.file:
            raise ValueError(
                "No ontology is configured. Set ontology.file to the Turtle file exported from "
                "OntoDraft, or ask SDCStudio with suggest_terms."
            )
        return self._current(self._config.file, read_terms)

    def why_not(self, iri: str) -> str:
        """Why a term of the file cannot be linked to, or "" when it can."""
        term = self.terms().get(iri)
        if term is None:
            return "It is not a term of the ontology file."
        if term.deprecated:
            instead = f" It is replaced by {term.replaced_by}." if term.replaced_by else ""
            return f"The ontology file marks it as deprecated.{instead}"
        return ""

    def find(self, query: str, limit: int) -> list[tuple[Term, str]]:
        """The terms that fit the words best, each with the text that matched."""
        wanted = _words(query)
        if not wanted:
            raise ValueError("query needs at least one word to look for.")
        found = []
        for term in self.terms().values():
            if term.deprecated:
                continue
            best = (0.0, "")
            for text, matched, whole, part in (
                (term.label, "label", 1.0, 0.8),
                *((s, "synonym", 0.95, 0.75) for s in term.synonyms),
                (term.definition, "definition", 0.5, 0.5),
            ):
                same = len(_words(text)) == len(wanted)
                share = _share(wanted, text)
                best = max(best, (share * (whole if same and share == 1 else part), matched))
            if best[0] >= 0.25:
                found.append((-best[0], term.label.casefold(), term.iri, term, best[1]))
        return [(term, matched) for *_order, term, matched in sorted(found)[:limit]]

    def lookup(self, datasource: str, table: str, column: str) -> Lookup:
        """The term the column map gives a column, or why it gives none."""
        rows = self._current(self._config.column_map, read_column_map)
        source = self._config.sources.get(datasource)
        if source:
            rows = [
                r
                for r in rows
                if (not source.database or r["database"] == source.database)
                and (not source.schema_name or r["schema"] == source.schema_name)
            ]
        fits = [r for r in rows if r["table"] == table and r["column"] == column]
        if not fits:  # some databases give names in capitals
            wanted = (table.casefold(), column.casefold())
            fits = [r for r in rows if (r["table"].casefold(), r["column"].casefold()) == wanted]
        addresses = list(dict.fromkeys(r["term"] for r in fits))
        if not addresses:
            return Lookup(reason="The column map has no term for it.")
        terms = self.terms()
        if len(addresses) > 1:
            return Lookup(
                reason=(
                    "The column map has a table and column of this name in more than one place, "
                    f"with different terms. Set ontology.sources.{datasource} (database, schema) "
                    "to say which, or let the person choose."
                ),
                choices=[
                    {
                        "iri": r["term"],
                        "label": terms[r["term"]].label if r["term"] in terms else "",
                        "database": r["database"],
                        "schema": r["schema"],
                    }
                    for r in fits
                ],
            )
        why_not = self.why_not(addresses[0])
        if why_not:
            return Lookup(
                reason=f"The column map gives it {addresses[0]}. {why_not} Export the ontology "
                "and the column map again from OntoDraft."
            )
        return Lookup(term=terms[addresses[0]])


class Suggestions:
    """The addresses SDCStudio suggested, kept on disk for ``ttl_hours``.

    A stated link is taken only from the ontology file or from here, so an address always comes
    from a search. On disk, because the server may be restarted between the search and the build.
    """

    def __init__(self, path: Path, base_url: str, ttl_hours: float):
        self._path = path
        self._base_url = base_url
        self._ttl = ttl_hours * 3600

    def _fresh(self) -> dict[str, float]:
        try:
            kept = json.loads(self._path.read_text(encoding="utf-8"))
            rows = kept[self._base_url].items()
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            return {}
        now = time.time()
        return {
            iri: at for iri, at in rows if isinstance(at, (int, float)) and now - at < self._ttl
        }

    def add(self, iris: list[str]) -> None:
        kept = {**self._fresh(), **dict.fromkeys(iris, time.time())}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        part = self._path.with_name(f"{self._path.name}.{os.getpid()}.part")
        part.write_text(json.dumps({self._base_url: kept}, indent=2), encoding="utf-8")
        part.replace(self._path)

    def __contains__(self, iri: str) -> bool:
        return iri in self._fresh()


def stated_links(tree: dict, path: str = "data") -> list[tuple[str, object]]:
    """Every ``semantic_links`` entry of an assembly tree, each with its path."""
    found: list[tuple[str, object]] = []

    def of(node: dict, at: str) -> None:
        if node.get("semantic_links") is None:
            return
        links = node["semantic_links"]
        if not isinstance(links, list):
            found.append((f"{at}.semantic_links", links))
            return
        found.extend((f"{at}.semantic_links[{i}]", link) for i, link in enumerate(links))

    of(tree, path)
    for i, component in enumerate(tree.get("components") or []):
        if isinstance(component, dict):
            of(component, f"{path}.components[{i}]")
    for i, cluster in enumerate(tree.get("clusters") or []):
        if isinstance(cluster, dict):
            found.extend(stated_links(cluster, f"{path}.clusters[{i}]"))
    return found
