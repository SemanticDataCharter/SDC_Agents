# SDC Agents

**Purpose-scoped toolsets, each its own MCP server, that read your existing data sources and help you build SDC4 model components and models in SDCStudio. Drive them from any MCP client and any model.**

[![PyPI](https://img.shields.io/pypi/v/sdc-agents.svg)](https://pypi.org/project/sdc-agents/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![SDC4](https://img.shields.io/badge/SDC-Generation_4-green.svg)](https://github.com/SemanticDataCharter/SDCRM)

![SDC Agents — The key to SDCStudio's self-assembling semantic infrastructure](SDC_Agents_Key.png)

---

## Which one do I need?

Two open-source tools build data models in SDCStudio. Choose by what you are starting from:

| You are starting from | Use | What it does |
|---|---|---|
| **Data you already have**: a database, CSV or JSON files, a data dictionary | **SDC Agents** (this project) | Reads the structure of your data, suggests published components that match each column, and builds the model from them |
| **Something you are building**: an app, or a new feature in one | **[sdcmodeler](https://github.com/Axius-SDC/sdcmodeler)** | Searches the catalog for components to reuse, shows you the cost, builds the model, and delivers its package, an application or a Supabase kit |

Both work with any MCP client, such as Claude or Cursor, and both build from the same catalog of published components. You can use them together: model your existing data with SDC Agents, then use sdcmodeler to generate an application from that model.

## What is SDC Agents?

SDC Agents is an open-source suite of **nine purpose-scoped toolsets** for **design time**: building SDC4 data models in [SDCStudio](https://github.com/Axius-SDC/SDCStudio) from the data sources a customer already has. Each toolset is served as its own [MCP](https://modelcontextprotocol.io/) server over stdio, so the agent is whatever MCP client you run (Claude Desktop, Claude Code, Cursor, an IDE, your own code) with whatever model it uses, or the built-in runner (`sdc-agents run`) with a model you choose. No toolset calls a model. The toolsets:

1. **Introspect structure.** Read the structure of SQL databases, BigQuery, MongoDB collections, CSV and JSON files (read-only; sample values go back to the caller but are stripped from the cache and audit log).
2. **Gather context.** Index the customer's data dictionaries, glossaries and ontologies (Knowledge), and turn the terms the customer certified in [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology) into a SKOS vocabulary with permanent IRIs (Vocabulary, deprecated: [OntoDraft](https://github.com/SemanticDataCharter/OntoDraft) replaces it).
3. **Suggest mappings.** Rank published SDC4 components for each column by type compatibility and name similarity.
4. **Assemble models.** Find reusable catalog components, propose a Cluster hierarchy, and call SDCStudio's Assembly API, which creates any new components and **publishes** the data model, or makes a **draft** for someone to check and publish in SDCStudio.

The instance tools (Generator and Validation agents) produce **sample records for testing a model**: they fill the model's XML skeleton from a few rows of a CSV or JSON file and validate the result against the published schema.

> **Not for operational ingest.** SDC Agents are not the path for a customer's live data. In production, data reaches Governed Data Records through ETL you build into the application SDCStudio generates from a published model: a Django app stack (PostgreSQL; Lightweight adds Apache Fuseki, Enterprise adds GraphDB) or a Supabase kit (TypeScript, where every record goes through a `gate` Edge Function; no graph database yet). See SDCStudio's [App Generation guide](https://github.com/Axius-SDC/SDCStudio/blob/main/docs/user-guides/app-generation.md).

Each toolset is its own server process with a narrowly scoped set of tools, its own credentials, auditable activity, and enforced isolation boundaries. No server can reach across scope boundaries: a compromised or misbehaving one has a blast radius limited to its purpose.

> **No agent framework.** 4.10.0 removed the Google ADK agent factories, `Toolset.get_tools()` and the Semantic Discovery Agent, with the dependency on ADK (deprecated in 4.9.0). Serve the toolsets over MCP; an ADK agent connects to them with ADK's own MCP client (see [MCP Integration](docs/user/mcp-integration.md#google-adk)).

---

## Architecture: Nine Toolsets

| Toolset (`sdc-agents serve <name>`) | Purpose | Network | Datasource Access |
|---|---|---|---|
| **Catalog Agent** | Discover published SDC4 schemas and download artifacts from SDCStudio | HTTPS (optional token auth) | None |
| **Introspect Agent** | Examine customer datasources and extract structure (read-only) | None | Read-only |
| **Mapping Agent** | Suggest and manage column-to-component mappings | None | None |
| **Generator Agent** | Produce sample SDC4 XML records from a CSV or JSON file, for testing a model | None | Read-only |
| **Validation Agent** | Validate sample records locally against their published schemas; settle an exchange on the Verifiable Settlement Layer for a signed receipt | HTTPS (public catalog for schemas; token auth for settlement) | None |
| **Distribution Agent** | Load SDC4 ontologies and schema RDF into a development triplestore; check destination connectivity | Configured destinations only | None |
| **Knowledge Agent** | Index customer context (CSV, JSON, TTL, Markdown, PDF, DOCX) into a local vector store | None | Read-only (files) |
| **Assembly Agent** | Discover reusable components, propose Cluster hierarchies, link new components to terms of your own ontology, assemble models through the Assembly API, published or as drafts | HTTPS (Assembly API) | None |
| **Vocabulary** | Deprecated: goes away in 4.13.0. Read the terms certified in NVIDIA Auto Ontology, mint a permanent IRI for each included term, check them, and export a SKOS vocabulary | The configured Auto Ontology deployment only | None |

### Security Principles

1. **No agent has both datasource access and network access**
2. **Read-only datasource access** — no agent can write to customer data
3. **Tools are declared in a manifest** per toolset: names, input schemas, descriptions and server instructions, with a SHA-256 each release publishes (`sdc-agents manifest`)
4. **Structured audit log** — every tool call logged with agent, tool, inputs, outputs, timestamp
5. **No credential sharing** — each toolset's server receives only its own credential scope
6. **Fail closed** — errors are returned, never retried with escalated privileges

### IEEE 7000-2021 Alignment

SDC Agents is designed consistent with [IEEE 7000-2021](https://standards.ieee.org/ieee/7000/6781/) Value-based Engineering principles for ethical autonomous system design:

- **Transparency** — append-only structured audit log records every tool invocation with agent, tool, inputs, outputs, timestamp, and duration
- **Traceability** — all inter-agent handoffs are inspectable files on disk (`.sdc-cache/`), not opaque in-memory calls
- **Harm minimization** — purpose-scoped isolation ensures no single agent can access both customer datasources and external networks; blast radius is confined to each agent's scope
- **Stakeholder value preservation** — SDC4's curated, constraint-based semantic model (`xsd:restriction` only, immutable schemas) encodes data integrity and endurance as system-level guarantees, not optional features

### Data Flow

Agents communicate through **files on disk**, not direct calls. Every handoff is an inspectable, version-controllable artifact.

**Building a model (the primary path):**

```
Introspect Agent  → .sdc-cache/introspections/   (structure only)
Knowledge Agent   → .sdc-cache/knowledge/        (local vector index)
Catalog Agent     → .sdc-cache/schemas/          (published models to match against)
                          ▼
Mapping Agent     → .sdc-cache/mappings/         (column → component suggestions)
                          ▼
Assembly Agent    → SDCStudio Assembly API       (creates components, publishes the model or makes a draft)
```

**Testing a published model with sample records (optional):**

```
Catalog Agent     → .sdc-cache/skeletons/        (the model's XML skeleton)
Generator Agent   → ./output/*.xml               (a few rows of a CSV or JSON file)
Validation Agent  → pass/fail per record         (local, against the published XSD)
```

The generator reads **CSV or JSON files only** (not SQL, MongoDB or BigQuery), and it re-reads and re-parses the whole file for every record it writes, so a batch of *n* rows reads the file *n* times. That is fine for a handful of sample records and unsuited to bulk loading, which is not what it is for (see *Not for operational ingest* above).

---

## SDCStudio API Dependencies

SDC Agents consumes three sets of endpoints from [SDCStudio](https://github.com/Axius-SDC/SDCStudio):

- **Catalog API** (public, optional token auth) — schema discovery, component trees, skeleton templates, schema-level RDF and XSD, reference ontologies, wallet balance (token)
- **Assembly API** (token auth) — `POST /api/v1/dmgen/assemble/`: create any new components, build the data model and **publish** it, or leave it a draft with `publish: false`; `GET /api/v1/jobs/<ct_id>/`: how a background build ended
- **Verifiable Settlement Layer** (token auth) — `POST /api/v1/vsl/settle`: validate, govern and sign one exchange; returns a Settlement Receipt (1,000 credits). Validation itself is local, with [sdcvalidator](https://pypi.org/project/sdcvalidator/) against the schema from the catalog, and free.

> **Authenticated Catalog Lookups**: When an API key is provided, catalog search results are filtered according to the Modeler's project preferences configured in SDCStudio. If the Modeler's `prj_filter` setting is enabled (the default), results are scoped to their default project. Without an API key, the catalog returns all published public schemas. This means the same `catalog_list_schemas` tool returns personalized results for authenticated users and broad results for anonymous browsing, with no change to the tool interface.

See [docs/dev/SDC_AGENTS_PRD.md](docs/dev/SDC_AGENTS_PRD.md) for the full API contract and agent specifications.

---

## Quick Start

### Prerequisites

- Python 3.11+
- An MCP client to drive the servers

### Installation

```bash
pip install sdc-agents
```

To work on SDC Agents itself:

```bash
conda env create -f environment.yml
conda activate SDC_Agents
pip install -e ".[dev]"
```

Or without conda:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

The `dev` extra pulls BigQuery, because the BigQuery introspection tests are
part of the suite.

```bash
pytest -q          # 450 passed, 2 skipped
```

### Configuration

Copy `sdc-agents.example.yaml` to `sdc-agents.yaml` and fill in values. Make the SDCStudio API key in Settings, API Keys, and choose **Build key**. A run key (`sdcstudio_run_...`) does not work here: it is for an app you deploy, and SDCStudio refuses it on the REST API that SDC Agents calls. A charge above the key's approval threshold waits for your approval; see [Approvals](docs/user/tool-reference.md#approvals).

```yaml
sdcstudio:
  base_url: "https://sdcstudio.example.com"
  api_key: "${SDC_API_KEY}"          # SDCStudio API key (catalog preferences, assembly, settlement, wallet)

cache:
  root: ".sdc-cache"
  ttl_hours: 24

audit:
  path: ".sdc-cache/audit.jsonl"
  log_level: "standard"    # "standard" summarizes outputs; "verbose" logs full payloads

datasources:
  my_database:
    type: sql
    connection_string: "${DB_CONNECTION}"   # env var substitution
  my_csv:
    type: csv
    path: "/data/exports/records.csv"

output:
  directory: "./output"
  formats:
    - "xml"

# Optional: a development triplestore for bootstrap_triplestore
destinations:
  dev_triplestore:
    type: fuseki
    endpoint: "${FUSEKI_URL}"
    auth: "${FUSEKI_AUTH}"
```

Environment variables use `${VAR}` syntax. Missing variables cause an immediate `KeyError` (fail closed).

### Usage (MCP)

Each toolset is one MCP stdio server:

```bash
# assembly, catalog, distribution, generator, introspect, knowledge, mapping, validation or vocabulary
sdc-agents serve catalog
sdc-agents --config path/to/sdc-agents.yaml serve introspect
```

Configure one entry per toolset in your MCP client, for example in Claude Desktop's
`claude_desktop_config.json` or Cursor's `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "sdc-catalog": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "catalog"]
    },
    "sdc-introspect": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "introspect"]
    }
  }
}
```

Each server lists only its own tools and tells the client how to use them (its MCP
instructions). See [MCP Integration](docs/user/mcp-integration.md) for every
client, Docker, and running several servers at once.

### Your own model, with no MCP client (`sdc-agents run`)

For a site with no MCP client (an air-gapped install, or someone using a local model), the
runner is a small agent loop that starts the toolset servers and talks to them over MCP, as any
client would, so each keeps its own credentials. It drives them with one OpenAI-compatible
chat endpoint you configure; nothing is preconfigured to a provider:

```yaml
model:
  base_url: "http://localhost:11434/v1"   # Ollama; or vLLM, NVIDIA NIM, LM Studio, a hosted provider
  name: "qwen2.5:7b-instruct"
  api_key: "${MODEL_API_KEY}"             # optional for local servers
runner:
  toolsets: [catalog, introspect, mapping, assembly, validation]
```

```bash
sdc-agents run "Build a model for the orders table in warehouse"   # one request
sdc-agents run                                                     # requests from the terminal
```

The runner asks at the terminal before `assemble_model`, saying whether the call publishes (a
published component never changes) or makes a draft, and before `settle_instance`, billed or not, and refuses them when there is no terminal.
Tool results go to the model endpoint you configure, sample values from introspection among
them: point it at a model you trust with that data. Against an SDCStudio that does not bill,
set `sdcstudio.billing: false`: the wallet check makes no call and the servers say no credits
are spent. [`sdc-agents.sovereign.example.yaml`](sdc-agents.sovereign.example.yaml) puts both
together.

### Terms from your own ontology

New components can be linked to the terms of your own ontology. Make it in
[OntoDraft](https://github.com/SemanticDataCharter/OntoDraft), from documents, from NVIDIA Auto
Ontology, or from both; attach the Turtle file to your project in SDCStudio; and name the same
file here:

```yaml
ontology:
  file: "./shop.ttl"
  column_map: "./shop-columns.csv"   # which term each database column means; from OntoDraft
```

The Assembly toolset then puts each column's term on the new component it proposes, finds other
terms in the file (`find_terms`), and can ask SDCStudio for published ones (`suggest_terms`). An
address that came from none of these is refused before anything is sent. See
[Workflow 1c](docs/user/workflows.md#workflow-1c-link-new-components-to-your-own-ontology).

### A vocabulary from NVIDIA Auto Ontology (deprecated)

The Vocabulary toolset goes away in 4.13.0. OntoDraft replaces it: it reads Auto Ontology itself
and can keep the addresses made here. In OntoDraft, create an ontology with the same namespace,
then choose `.sdc-cache/vocabulary/registry.json` as **Addresses from SDC_Agents** before you add
terms ([guide](https://github.com/SemanticDataCharter/OntoDraft/blob/main/docs/auto-ontology.md)).

The Vocabulary toolset reads the terms a company's people certified in an
[NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology) deployment
and gives each term you include a permanent IRI under a namespace you control. It is written
against v1.4.0's REST API:

```yaml
vocabulary:
  auto_ontology:
    base_url: "http://localhost:3000"
    api_key: "${AUTO_ONTOLOGY_TOKEN}"      # an Auto Ontology API token
  namespace: "https://data.example.org/vocab/"
  language: "en"
```

```bash
sdc-agents vocabulary refresh                 # read the terms
sdc-agents vocabulary list --show candidates  # certified, not yet included
sdc-agents vocabulary include <term id> ...   # mints IRIs, which never change
sdc-agents vocabulary check
sdc-agents vocabulary export                  # .sdc-cache/vocabulary/vocabulary.ttl (SKOS)
```

IRIs are minted only from certified names of terms that are not placeholders. Names,
definitions and certification stay Auto Ontology's: edit them there. No table or column name,
SQL or sample value is exported, and sample values are never stored. A definition that quotes a
sample value, a PII-tagged term, and a term recompiled under a new id after an Auto Ontology
reset each wait for a person (`sdc-agents vocabulary clear-definition`, `confirm-pii`, `rebind`,
`dismiss`). Those are not MCP tools: each shows the term and asks at a terminal. The other steps
are the `vocabulary` MCP server's tools.

### Manifests

```bash
sdc-agents manifest --hash          # each server's SHA-256
sdc-agents manifest validation      # one server's tools and instructions, with its hash
```

The manifest is exactly what a server serves: tool names, input schemas, descriptions
and instructions. Each release attaches the manifests and their hashes to its GitHub
release, so a host that pins tools can see when they change.

### CLI Commands

```bash
# Show configuration summary and toolset inventory
sdc-agents info
sdc-agents info --config path/to/sdc-agents.yaml

# Validate a config file (useful in CI)
sdc-agents validate-config
sdc-agents validate-config --config path/to/sdc-agents.yaml

# Inspect the audit log
sdc-agents audit show                        # last 50 records
sdc-agents audit show --agent catalog        # filter by agent
sdc-agents audit show --last 24h --limit 20  # recent records
sdc-agents audit show --audit-path ./logs/audit.jsonl  # custom path
```

### Docker

A single image serves all nine toolsets. Select the toolset at runtime with `SDC_AGENT`:

```bash
# Serve one toolset as an MCP server
docker run -v ./sdc-agents.yaml:/home/sdc/sdc-agents.yaml:ro \
  -e SDC_AGENT=catalog \
  ghcr.io/semanticdatacharter/sdc-agents

# Run any CLI command
docker run -v ./sdc-agents.yaml:/home/sdc/sdc-agents.yaml:ro \
  ghcr.io/semanticdatacharter/sdc-agents info

docker run -v ./sdc-agents.yaml:/home/sdc/sdc-agents.yaml:ro \
  ghcr.io/semanticdatacharter/sdc-agents validate-config
```

Build locally:

```bash
docker build -t sdc-agents .
docker run sdc-agents  # prints usage hint
```

### CI/CD

- **CI** (`.github/workflows/ci.yml`): Runs on push to `dev` and PRs to `main`. Lints with ruff, checks formatting with black, runs pytest with coverage across Python 3.11/3.12/3.13.
- **Docker** (`.github/workflows/docker.yml`): Builds and pushes to GHCR on push to `main` and `v*` tags.
- **PyPI** (`.github/workflows/release.yml`): Publishes to PyPI on `v*` tags via OIDC trusted publisher (no API tokens).

**One-time setup** (maintainer):
1. Configure [PyPI trusted publisher](https://docs.pypi.org/trusted-publishers/) — owner: `SemanticDataCharter`, repo: `SDC_Agents`, workflow: `release.yml`, environment: `pypi`
2. Create a `pypi` environment in GitHub repo settings (Settings > Environments)

### Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=sdc_agents

# Run specific test modules
pytest tests/toolsets/test_catalog.py
pytest tests/security/
```

CI runs `ruff check`, then `black --check`, then `pytest`, across Python 3.11,
3.12 and 3.13. Run the formatters before pushing or the lint step fails on
whitespace.

### Releasing

**Two steps, and the second one is silent if you forget it.** Merging to `main`
publishes the Docker image, because `docker.yml` triggers on pushes to `main`.
It does **not** publish to PyPI. `release.yml` triggers on a **tag**:

```bash
# after the PR is merged and main carries the new version
git checkout main && git pull
git tag -a v4.4.1 -m "4.4.1"   # must match `version` in pyproject.toml
git push origin v4.4.1
```

The tag push builds and publishes to PyPI via trusted publishing. A merge with
no tag looks like a successful release and ships nothing, which is exactly what
happened with 4.4.1 before this note existed.

---

## Generated values and Exceptional Values

The Generator inserts each source value as text (XML-escaped) and parses every
instance before it is returned or written; an instance that does not parse, or
that carries a DOCTYPE, is refused and nothing is written.

When the model's XSD is in the cache (`.sdc-cache/schemas/dm-<ct_id>.xsd`, where
`catalog_download_schema_xsd` puts it), each generated instance is validated
with `sdcvalidator`. A value that does not conform to the model is **kept** and
tagged with an ExceptionalValue (ISO 21090 null flavor, for example `INV`
Invalid) beside it, as `sdcvalidator`'s recover mode does: at most one per
component, and a component that already carries one is left as it is.

Nothing is silent. `generate_instance` and `generate_preview` return:

- `conformance_status`: `valid`, `tagged` (every error is covered by an
  ExceptionalValue), `untagged_errors`, `structural_errors` (the shape is wrong,
  so there is no value to tag; reported with the errors), or `not_checked` (no
  cached XSD; the result says how to get one);
- `exceptional_values`: one entry per tagged value, with `path`, `code`, `name`,
  `reason` and `inserted`, and `exceptional_values_count`;
- `conformance`: the full report, including any errors left uncovered.

`generate_batch` reports the rows per status, every tagged row and the total.
The audit log records the status, the count and each tagged value's path and
code at every log level; the reason, which can quote the source value, only at
`verbose`. The Generator stays offline: it never fetches the schema itself.

## Documentation

- **[User Documentation](docs/user/index.md)** — configuration, tool reference, MCP integration, workflow guides
- **[Product Requirements](docs/dev/SDC_AGENTS_PRD.md)** — full agent specifications, tools, security model, type mapping tables
- **[Contributing](CONTRIBUTING.md)** — development setup, coding standards, PR workflow
- **[Security Policy](SECURITY.md)** — vulnerability reporting, agent isolation model
- **[Changelog](CHANGELOG.md)** — release history

---

## Implementation Phases

| Phase | Goal | Status |
|---|---|---|
| **Phase 1** | Catalog, Introspect, and Mapping agents with shared infra | **Complete** |
| **Phase 2** | Generator and Validation agents, Introspect extensions | **Complete** |
| **Phase 3** | Distribution Agent with multi-destination delivery | **Complete** (package delivery deprecated: nothing produces packages since VaaS was retired) |
| **Phase 4** | Production hardening: CLI, Docker, CI/CD, MCP export, documentation | **Complete** |
| **Phase 5** | Knowledge Agent + Component Assembly Agent | **Complete** |
| **Phase 5.5** | PDF/DOCX Knowledge Sources + Semantic Discovery Agent | **Complete** |
| **Phase 6** | ADK ecosystem contributions (`adk-sparql-tools`, Integration Page) | **Complete** |
| **Phase 7** | MCP-native servers, no agent framework (4.9.0, 4.10.0); the runner; the Vocabulary toolset | **Complete** |

### What's Implemented

**MCP servers**: `sdc-agents serve <toolset>` serves one toolset as JSON-RPC 2.0 over stdio, with no agent framework and no MCP SDK; its tools and instructions come from the toolset's manifest (`sdc_agents/manifests/`), and `sdc-agents manifest` prints them with their SHA-256

**Common infrastructure**:
- Pydantic config with `${VAR}` substitution (fail closed), append-only JSONL audit logger with credential redaction, cache manager with path helpers

**CatalogToolset** (7 tools): `catalog_list_schemas`, `catalog_get_schema`, `catalog_download_schema_rdf`, `catalog_download_schema_xsd`, `catalog_download_skeleton`, `catalog_download_ontologies`, `catalog_check_wallet` — httpx async, cache-first for immutable schemas, optional token auth for Modeler-scoped results

**IntrospectToolset** (6 tools): `introspect_sql` (read-only SELECT enforcement), `introspect_sql_schema` (catalog metadata via SQLAlchemy's inspector), `introspect_csv` (type inference for 10 types), `introspect_json` (JSONPath extraction), `introspect_mongodb` (BSON-to-SDC4 type mapping), `introspect_bigquery` (BigQuery schema extraction via `asyncio.to_thread`)

**MappingToolset** (3 tools): `mapping_suggest` (type compatibility + name similarity), `mapping_confirm`, `mapping_list`

**GeneratorToolset** (3 tools): `generate_instance`, `generate_batch`, `generate_preview` — sample records for testing a model: skeleton-based XML generation with placeholder substitution and optional element pruning. Reads CSV or JSON files only (or a record passed in directly), and re-reads the whole file for each row. When the model's XSD is cached, each instance is checked offline and values that do not conform are kept and tagged with an ExceptionalValue

**ValidationToolset** (3 tools): `validate_instance`, `settle_instance`, `validate_batch` — local validation with sdcvalidator (the instance's `dm-<ct_id>` names the schema, fetched once from the public catalog), recover mode, settlement on the Verifiable Settlement Layer with the receipt written beside the record, path confinement

**DistributionToolset** (2 tools): `bootstrap_triplestore` (load SDC4 ontologies and schema RDF into Fuseki or GraphDB, idempotent), `list_destinations` (connectivity check). 4.9.0 removed the package tools (`inspect_package`, `distribute_package`, `distribute_batch`), deprecated since 4.6.0

**KnowledgeToolset** (3 tools): `ingest_knowledge_source`, `query_knowledge`, `list_indexed_sources` — local Chroma vector store

**AssemblyToolset** (8 tools): `discover_components`, `propose_cluster_hierarchy`, `find_terms`, `suggest_terms`, `select_contextual_components`, `estimate_assembly`, `assemble_model`, `assembly_status` — `estimate_assembly` prices the build without charging, and `assemble_model` passes its `estimate_id` and `total_credits` so the server refuses a changed or dearer build; catalog-first component reuse; `assemble_model` posts to the Assembly API, which publishes the model, or makes a draft with `publish: false` (synchronously when every component is reused, as a background task when some must be created); `assembly_status` reports how a background build ended

**VocabularyToolset** (5 tools, deprecated): `vocabulary_refresh`, `vocabulary_list`, `vocabulary_include`, `vocabulary_check`, `vocabulary_export` — reads NVIDIA Auto Ontology's REST API only; an IRI registry in `.sdc-cache/vocabulary/`; SKOS Turtle export after seven checks

**Runner** (`sdc-agents run`): an MCP client of the toolset servers driven by one OpenAI-compatible chat endpoint

**9 toolsets with 38 disjoint tools** — security isolation tests (SQL write rejection, datasource name enforcement, path confinement, credential redaction, no cross-scope tool leakage)

**Consumer-first**: all tests use `httpx.MockTransport` — zero live SDCStudio, Fuseki, or Neo4j dependency

---

## Related Projects

- **[SDCStudio](https://github.com/Axius-SDC/SDCStudio)** — SDC4 data model creation and management platform (provides the Catalog and Assembly APIs and the Verifiable Settlement Layer; generates the app stacks and Supabase kits that carry operational data)
- **[sdcmodeler](https://github.com/Axius-SDC/sdcmodeler)** — the modeler's client for SDCStudio: start here when you are building an app or a feature rather than bringing existing data
- **[SDCRM](https://github.com/SemanticDataCharter/SDCRM)** — SDC4 Reference Model specification
- **[NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology)** — drafts what a company's data means from its databases; OntoDraft reads its certified terms
- **[OntoDraft](https://github.com/SemanticDataCharter/OntoDraft)**: makes the ontology the Assembly toolset links new components to, from documents and from Auto Ontology

---

## License & Ownership

Copyright 2025-2026 [Axius SDC, Inc.](https://axius-sdc.github.io)

Licensed under the Apache License 2.0 — see [LICENSE](LICENSE) for details.

SDC Agents is controlled and maintained by Axius SDC, Inc. The [SemanticDataCharter](https://github.com/SemanticDataCharter) GitHub organization hosts the open-source SDC4 ecosystem on behalf of Axius SDC, Inc.
