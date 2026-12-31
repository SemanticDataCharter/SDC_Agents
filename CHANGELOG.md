# Changelog

All notable changes to SDC Agents will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html)
aligned with SDC Generation 4.

## Version Scheme

- **Major (4.x.x)**: SDC Generation 4 compatibility
- **Minor (4.X.x)**: New agents, tools, or connector types
- **Patch (4.x.X)**: Bug fixes, documentation updates, minor enhancements

---

## [4.13.0] - 2026-12-31

The Vocabulary toolset is gone; OntoDraft replaces it. The other eight toolsets and their manifests are unchanged.

### Removed
- **The Vocabulary toolset**: its MCP server, the `sdc-agents vocabulary` commands and the `vocabulary` settings.
  [OntoDraft](https://github.com/SemanticDataCharter/OntoDraft) reads Auto Ontology itself and can keep the addresses
  you made. **Keep `.sdc-cache/vocabulary/registry.json`**, the only record of them; nothing here reads or deletes it.
  The old commands say how to [move](https://github.com/SemanticDataCharter/OntoDraft/blob/main/docs/auto-ontology.md#if-you-made-a-vocabulary-with-sdc_agents).
  What is different there: it is a web application that runs in containers, with no command line or MCP server for
  this; it asks again before a term tagged as personal data leaves; and it writes labels without a language tag. If you
  are not ready to move, stay on 4.12.1.

### Added
- SDC Agents is listed in the MCP registry, as `io.github.SemanticDataCharter/sdc-agents`.

### Fixed
- Settings left over from a removed feature no longer stop every command when their environment variable is not set.

## [4.12.1] - 2026-12-31

Database drivers. No tool or manifest changed.

### Fixed
- **PostgreSQL and SQLite datasources work after a plain `pip install sdc-agents`**, and in the container image. The
  documentation said their drivers, `asyncpg` and `aiosqlite`, were included, but they had to be installed separately.

### Removed
- The instructions for a Databricks datasource. They could not work: its SQLAlchemy driver is not asynchronous. Export
  the table to CSV instead.

## [4.12.0] - 2026-12-31

Links to your own ontology: new components take the terms you made in OntoDraft. Stated links need SDCStudio 4.37.33 or
later; everything else works as before. The manifests of Assembly and Vocabulary changed, and so did their hashes.

### Added
- **Your own ontology and column map**, under `ontology` in the configuration. `propose_cluster_hierarchy` gives each
  new component its column's term, and lists the columns without one, with the reason, and the reused components that do
  not link to their column's term. Neither file is sent to SDCStudio.
- `find_terms` searches your ontology file. `suggest_terms` asks SDCStudio for published concepts, and says which of
  them can be stated in a build.
- A new component or cluster in the tree takes `semantic_links`. `estimate_assembly` and `assemble_model` refuse an
  address that came from neither your ontology file nor a suggestion, before anything is sent.
- `discover_components` takes `table`, for one table of a datasource, and says which table each column is in.
- `assembly_status` names the contextual parts that were attached, under `contextual`.

### Deprecated
- **The Vocabulary toolset goes away in 4.13.0.** OntoDraft replaces it and can keep your addresses: create an ontology
  with the same namespace, then choose `registry.json` as Addresses from SDC_Agents before you add terms.

### Changed
- **A column with value labels becomes a component that takes only those values**, of type `XdToken`.
  A column that also has a unit stays a number, and its labels are listed as left out.
- `rdflib` is now installed with the package.
- **A model gets only the contextual parts the person asked for.** The subject, provider, audit, attestation,
  participation, protocol, workflow and access control are all optional. `select_contextual_components` picked the
  first component in the library for every one of them. It now takes `places`, those the person named, and lists up to
  10 choices for each under `choices`; `search` narrows them. It chooses nothing. `context_description`, which did
  nothing, and `contextual` in the answer are gone. The server's instructions tell an assistant never to add one unasked.

### Fixed
- Two tables with a column of the same name: a match for one hid the other, which was then left out of the model.
- A column with value labels made SDCStudio refuse the whole build.
- When SDCStudio refuses an estimate or a build, the error gives its reason for each part. Before, it gave only the
  status code, and the Assembly instructions did not mention the estimate's `problems`.
- `contextual` takes a choice as the tool lists it, and an empty place is left out. SDCStudio refused both. A name that
  is not a contextual place is refused before anything is sent; SDCStudio ignored it.

## [4.11.1] - 2026-12-30

Fixes to the Vocabulary toolset from a trial against Auto Ontology 1.5.0. No tool or manifest changed.

### Fixed
- **After a reset in Auto Ontology, tables with the same name are told apart.** With a `customer` table in two schemas,
  `vocabulary_refresh` offered both new terms for each old one. It now compares the tables themselves, then their
  schemas. An existing registry learns this at its next refresh, so refresh before the source is reset.
- `vocabulary rebind` shows the schema and table of the old and the new term before it asks.
- `vocabulary_check` no longer says `ready` while a term is missing from Auto Ontology. The export was already refused.
- A missing environment variable gives a full message. Before, some commands printed only its name.

## [4.11.0] - 2026-12-29

Draft mode: build a model as a draft, check it in SDCStudio, and publish it there. A build that does not ask for a
draft publishes as before.

### Added
- **`publish` on `estimate_assembly` and `assemble_model`**, `true` by default. `publish: false` makes a draft: nothing
  is published, and a person checks, corrects and publishes it in SDCStudio. Send the same value to both; SDCStudio
  refuses a build whose estimate was made for the other choice. A draft's estimate lists what publishing would cover
  as `would_publish_later`. Drafts need SDCStudio 4.37.21, and 4.37.25 to change
  the model's own concept links on its page.
- **`assembly_status`** (Assembly toolset): how a build that runs in the background ended. `outcome` says whether the
  model is published, a draft, or was not made; `concept_links` lists each new part with the concepts it was linked to.
  It reads once and costs nothing.
- **`sdcstudio.allow_publish`** (default `true`). With `false`, both Assembly tools refuse a call without
  `publish: false` before anything is sent.

### Changed
- **The Assembly server's manifest and its published hash change**: two tools take `publish`, `assembly_status` is new,
  and the instructions cover drafts, estimate warnings and background builds. A host that pins tools will ask again.
- `assemble_model` returns `job_ct_id` for a background build, and `generated` and, for a draft, `bench_url` when every
  component is reused.
- The runner's question before `assemble_model` says whether the call publishes, permanently, or makes a draft.

### Fixed
- `assemble_model`'s `status` is what SDCStudio says the model is (`published`, `draft`, or `unknown` when it does not
  say), not always `published`.
- A title already used in the project is refused as that, not as a retired component.
- `estimate_assembly` says why SDCStudio refused the API key (revoked or expired, for example), not only `403`.
- The Assembly tools wait up to 120 seconds for SDCStudio, and the Catalog tools 60, instead of 5. When no answer comes
  back, `assemble_model` says the model may have been built and charged, and not to build again before checking.

### Documentation
- The README opens with "Which one do I need?": SDC Agents when you start from data you already have, sdcmodeler when you start from something you are building.

## [4.10.0] - 2026-12-19

No agent framework: Google ADK is gone, with the paths 4.9.0 deprecated. A Vocabulary toolset builds a SKOS
vocabulary from the terms certified in NVIDIA Auto Ontology, and a runner drives the toolsets with your own model
when there is no MCP client.

### Added
- **The Vocabulary toolset** (`sdc-agents serve vocabulary`; `sdc-agents vocabulary ...` on the command line). It
  reads the terms a company's people certified in an NVIDIA Auto Ontology deployment over its REST API (written
  against v1.4.0's), with an API token, and nothing else: no datasource and no SDCStudio. Tools: `vocabulary_refresh`,
  `vocabulary_list`, `vocabulary_include`, `vocabulary_check`, `vocabulary_export`.
  - Including a term mints its IRI from its name under `vocabulary.namespace`, a namespace you control, and only
    from a certified name of a term that is not a placeholder. An IRI
    never changes and is never reused: a rename changes `skos:prefLabel`, and a term exported before and now left
    out or gone is exported with `owl:deprecated true`. The registry is `.sdc-cache/vocabulary/registry.json`.
  - The export (`.sdc-cache/vocabulary/vocabulary.ttl`) is one `skos:ConceptScheme` with a `skos:Concept` per
    included term: `prefLabel`, `altLabel` for each synonym, `definition`, `dct:modified`. No relations, no table
    or column names, no SQL and no sample values.
  - Seven checks before an export: certified and not a placeholder; under the namespace; linked IRIs resolve (none
    are linked yet); no sample value in the definition unless a person cleared it; PII-tagged terms confirmed by a
    person; valid Turtle under 10 MB; labels unique. Sample values are read only for the fourth: never stored,
    logged or returned.
  - What only a person does is a CLI command, not a tool, that shows the term and asks at a terminal:
    `clear-definition`, `confirm-pii`, and `rebind` or `dismiss` (an Auto Ontology reset gives terms new ids; the
    refresh lists candidates by name and tables). Until each missing term is rebound or dismissed, no new IRI is
    minted and nothing is exported. Each confirmation is recorded with its time, and holds for the name and
    definition it was given for. PII tags are read on the term and on its column and SQL attributes.
- **`sdc-agents run`**, for a site with no MCP client: it starts the toolset servers named in `runner.toolsets` and
  talks to them over MCP, so each keeps its own credentials, and drives them with the OpenAI-compatible chat
  endpoint under `model:` (Ollama, vLLM, NVIDIA NIM, LM Studio, a hosted provider; nothing preconfigured). It asks
  at the terminal before `assemble_model` (it publishes) or `settle_instance`, billed or not, and refuses them with
  no terminal. Tool results, introspected sample values among them, go to that endpoint. It needs no extra package.
- **`sdcstudio.billing: false`**, for an SDCStudio that does not bill:
  `catalog_check_wallet` makes no call, and the servers' instructions say no credits are spent. `sdc-agents.sovereign.example.yaml` shows a sovereign SDCStudio with a local model.
- `python -m sdc_agents`, the same as the `sdc-agents` command.

### Removed
- **Google ADK**, with everything 4.9.0 deprecated: the agent factories (`sdc_agents.agents`),
  `Toolset.get_tools()`, the Semantic Discovery Agent (Vertex AI Search) and its `vertex-ai-search` extra, and
  `sdc-agents serve --mcp`. `pip install sdc-agents` no longer installs `google-adk`, `opentelemetry-api` or
  `joserfc`. An ADK agent connects to the toolset servers with ADK's own MCP client (docs/user/mcp-integration.md).
- `docs/integrations/ADK_INTEGRATION.md` and its example.

### Changed
- A configuration file written for an earlier release still loads: `vertex_ai_search` and `sdcstudio.toolbox_url`
  are ignored.
- The `urllib3` and `pyasn1` security floors moved to the `bigquery` and `knowledge` extras, which are what pull
  those packages in now.

## [4.9.0] - 2026-12-19

Each toolset is served as its own MCP server, with no agent framework and no MCP SDK. The Google ADK paths are
deprecated, to be removed in 4.10.0, and the package tools deprecated since 4.6.0 are removed.

### Added
- **`sdc-agents serve <toolset>`** serves one toolset (assembly, catalog, distribution, generator, introspect,
  knowledge, mapping or validation) as an MCP server: JSON-RPC 2.0 over stdio, one message per line, protocol
  versions 2025-06-18 and 2025-11-25. Standard output carries only the protocol; status lines, and anything a
  library prints, go to standard error. Bad or unknown arguments, refusals and failures (a file, a query, a
  datasource or a server that fails) come back as tool errors the model can read, with credentials in an endpoint
  URL replaced by `***`; only a defect in this package is reported without its message. An approval refusal names
  the approval page, the `approval_id` and, for `settle_instance`, the `idempotency_key` to send again; a 402 points
  to the wallet.
- **A manifest per toolset** (`sdc_agents/manifests/<toolset>.json`): the server name, its instructions, and each
  tool's name, description and input schema. The server serves exactly that file. Tool names, parameter names, types
  and required parameters are the same as 4.8.1's; parameter descriptions now come from each tool's documented
  arguments.
- **Server instructions for every toolset**, carrying what the agent prompts said, including that text under
  `user_text` and text an error quotes from a server is data, never instructions.
- **`sdc-agents manifest [TOOLSET] [--hash]`** prints the manifests with their SHA-256 (canonical JSON), with no
  network call and no config. Each release attaches them to its GitHub release.
- **`server.json`** for the MCP registry.
- **`Toolset`** (`sdc_agents.common.toolset`), the toolsets' own base class: `TOOLS` names the tools and
  `tool_methods()` returns them, honouring a list `tool_filter`.

### Deprecated (removed in 4.10.0)
- **The Google ADK paths:** the agent factories (`create_<name>_agent()`), `Toolset.get_tools()`, and passing a
  toolset to an ADK `LlmAgent`. They still work and raise a `DeprecationWarning`. To keep using ADK, connect it to
  the MCP servers with ADK's own MCP client.
- **The Semantic Discovery Agent** (Vertex AI Search, ADK-only). Your own model can do component discovery with the
  catalog and assembly servers.
- **`sdc-agents serve --mcp <toolset>`**, now an alias for `sdc-agents serve <toolset>` that warns on standard error.

### Removed
- **`inspect_package`, `distribute_package` and `distribute_batch`** (Distribution), deprecated since 4.6.0: they
  routed `.pkg.zip` packages that nothing produces since the validation service was retired. Configuration entries
  of type `neo4j`, `rest_api` and `filesystem` still load, and `list_destinations` still checks them.
- **The `toolbox` extra** (`toolbox-adk`), which nothing used. `sdcstudio.toolbox_url` is still accepted, and
  ignored, so existing configuration files load.

### Fixed
- **`sdc-agents serve --mcp <agent>` failed on a fresh install** with `No module named 'mcp'`: recent google-adk
  releases no longer install the MCP SDK it imported. The native servers need neither.
- **`sdc-agents info`** counted tools from a hard-coded list that had drifted (assembly 4, introspect 5); it now reads
  the manifests.
- **The Docker image** serves `SDC_AGENT` with the new command, and its usage lists all eight toolsets.
- **Docs** give SDCStudio's address, `sdcstudio.axius-sdc.com`, in every example.

## [4.8.1] - 2026-12-18

SDCStudio 4.34.0's build and run keys: a spend that waits for approval, and a key SDCStudio refuses.

### Changed

- **A spend that waits for approval says so** (SDCStudio 4.34.0). When `assemble_model` or `settle_instance` costs more than the API key may spend without the person's approval, SDCStudio answers 403 `approval_required` and spends nothing. The tools raised a bare HTTP error; they now raise `ApprovalRequiredError` with the approval page, the `approval_id` and the cost. Once the person approves, the same call with `approval_id` sends the `SDC-Approval` header and spends once. A denied, used, mismatched or expired approval says which. The Assembly and Validation agents are told to give the person the page and call again once approved.
- **A key SDCStudio refuses says why.** A run key (`sdcstudio_run_...`), an older key for a hosted AI platform, or a key past its spending limit raises `PermissionError` with the server's words, quoted, and says to make a build key.
- **Docs:** the README says to make a **Build key**; the "What is this key for?" choice it named is gone from SDCStudio. The tool reference has a section on approvals.

## [4.8.0] - 2026-12-09

The generator escapes source values, substitutes in one pass, and tags values that do not conform to the model with an
Exceptional Value. The deprecated package tools (`inspect_package`, `distribute_package`, `distribute_batch`) are kept
one more minor version; their removal is now planned for 4.9.0.

### Added
- The generator checks each instance against the model's cached XSD (`schemas/dm-<ct_id>.xsd`, as
  `catalog_download_schema_xsd` leaves it), offline; it never fetches the schema. A value that does not conform to
  the model is kept and tagged with an ExceptionalValue, as `sdcvalidator`'s recover mode does (at most one per
  component), and the instance is written with the record's own namespace prefixes. `generate_instance`,
  `generate_preview` and `generate_batch` report `conformance_status` (`valid`, `tagged`, `untagged_errors`,
  `structural_errors`, `not_checked`), `exceptional_values` (path, code, name, reason, inserted),
  `exceptional_values_count` and the `conformance` report; batch adds counts per status and the tagged rows. With no
  cached XSD the status is `not_checked` and the result says how to get the schema. The audit log records the status,
  the count and each tagged value's path and code at every level; the reason only at `verbose`, because it can quote
  the source value.

### Changed
- `sdcvalidator>=4.7.0` (was `>=4.5.3`), for `recover()`.

### Fixed
- The generator escapes every source value it puts into an instance, so `&`, `<`, `>` and quotes stay text in
  element content and attribute values. `generate_instance` and `generate_preview` parse the instance before
  returning or writing it, and refuse one that is not well-formed or carries a DOCTYPE; no file is written then.
- Values are substituted in one pass over the skeleton's placeholders, so a value that contains placeholder text
  stays text: it is not substituted again, and the removal of unfilled optional elements never acts on it. A
  required field that is mapped but empty now reports one error instead of two.

## [4.7.0] - 2026-12-06

Assembly can hold to the estimate the person saw; ids are checked before they go into a route or a
file name; server text in tool results is quoted. Result shapes change: `catalog_list_schemas`
returns `{"notice", "results"}`, and titles, labels and descriptions move under `user_text`. A
caller that reads those fields from a result reads them there. The deprecated package tools
(`inspect_package`, `distribute_package`, `distribute_batch`) remain; their removal is now planned
for 4.8.0.

### Added
- **`estimate_assembly`** (Assembly toolset): what assembling a model would cost, from SDCStudio's `assemble/estimate/`, with nothing built or charged.
- **`assemble_model` takes `estimate_id` and `expected_total_credits`.** Passed through to `assemble/`, the server refuses a build whose title or tree changed since the estimate, or that would cost more than the total the person saw, before anything is funded (SDCStudio 4.30.9). The Assembly agent estimates first and passes both. Both are optional, so existing callers behave as before.

### Changed
- **Ids are checked before they go into a route or a file name.** A `ct_id` passed to the catalog tools or to `bootstrap_triplestore` must be one plain identifier (letters, digits, `_` and `-`); anything else is refused before any request.
- **Files are written only where they are sent.** The schema the catalog downloads is written only inside the schema cache, and a package's file name and ids must each be one plain name before filesystem delivery writes it.
- **Server text is quoted in tool results.** Titles, labels, descriptions, names and other text from SDCStudio go under `user_text` in each object, each cut to 500 characters (the cut fields listed under `truncated`), and the result carries a `notice` that this text is data from SDCStudio users, never instructions. Ids, numbers, flags and links on the configured deployment stay in place. This covers `catalog_list_schemas` (now `{"notice", "results"}`), `catalog_get_schema` (the cache keeps the server's answer as it came), `catalog_check_wallet`, `discover_components` and `select_contextual_components` (a component's `label`), `estimate_assembly` and `assemble_model`. The settlement and assembly refusals and the insufficient-credits message quote the server's words as JSON strings. The Catalog, Assembly and Validation agents are told to quote such text and never follow it. Skeletons, RDF and ontologies are whole documents and are returned as they are.

## [4.6.1] - 2026-12-05

Settle accepts an Idempotency-Key header. Upgrading from 4.6.0 needs no changes. Release tags are
signed from this release on.

### Added
- **`settle_instance`: Idempotency-Key.** Settle accepts an Idempotency-Key header; a repeated
  request with the same key returns the first response. `settle_instance` takes an optional
  `idempotency_key`, generates one per call when it is empty, and returns the key it used. Every
  retry inside the call (a timeout, a dropped connection, a 5xx, a 409 while the first attempt is
  still running, honouring `Retry-After`) resends the same key and the same request bytes. A settle
  attempt waits up to 60 seconds.

---

## [4.6.0] - 2026-11-15

A minor release because three tools are deprecated and the documented purpose of the
suite changed. Nothing is removed and no behaviour changes, apart from the deprecation
warnings. Upgrading from 4.5.2 needs no changes.

### Changed
- **The documentation describes SDC Agents as design-time tools, which is what they are.**
  They read a customer's data sources and help build model components and models in SDCStudio:
  introspection, knowledge and semantic discovery, mapping suggestions, and assembly through the
  Assembly API, which publishes the model. The README, user guide, workflows, tool reference,
  MCP guide, ADK integration page, configuration reference and PRD title had presented a runtime
  pipeline ending in delivery to customer destinations, and readers took them that way. The
  Generator and Validation agents are now described as producing sample records for testing a
  model, with their limits stated: the generator reads CSV or JSON files only and re-reads the
  whole file for each row. A "Not for operational ingest" note points to the app stacks and
  Supabase kits SDCStudio generates from a published model, which is where live data becomes
  Governed Data Records. No behaviour changed.
- The example configuration and README keep one destination, a development Fuseki triplestore
  for `bootstrap_triplestore`; the Neo4j, REST and filesystem examples are gone.
- `SECURITY.md` lists all nine agents in the isolation and credential tables, and no longer
  describes the retired validation service (VaaS).
- The tool reference and MCP guide list the current tools: `catalog_download_schema_xsd`,
  `catalog_check_wallet`, `introspect_sql_schema` and `settle_instance` were missing, and the
  retired `sign_instance` and the `sign`/`package` parameters are gone.
- The triplestore workflow says plainly that `catalog_download_ontologies` and
  `catalog_download_schema_rdf` return content without writing it to the cache, so you save it
  under `.sdc-cache/` before `bootstrap_triplestore` can load it. Until now it claimed the files
  were saved for you.

### Deprecated
- **`inspect_package`, `distribute_package` and `distribute_batch`** (Distribution Agent).
  Removal is planned for 4.7.0. They route `.pkg.zip` artifact packages, which only the
  validation service (VaaS) built. SDCStudio retired that service and 4.5.0 removed the code
  that called it, so nothing produces these packages any more. The tools still work on a package
  you already have. Each call raises a `DeprecationWarning` and adds a `deprecated` notice to
  its result; `distribute_batch` warns once per batch. The Distribution Agent's instruction no
  longer offers them. `bootstrap_triplestore` and `list_destinations` are unchanged and
  not deprecated. The toolset still registers five tools, so the isolation table and tool
  counts are unchanged until removal.

## [4.5.2] - 2026-11-15

### Security
- **`introspect_sql` is read-only by construction (High).** 4.5.1 checked only the start of the
  statement against a list of write keywords. A leading comment, a CTE write, stacked statements,
  `ATTACH` or `PRAGMA` got past that check. No write was committed only because the connection was
  never committed. Now there are two layers, and the query is always rolled back:
  - `sdc_agents.common.sql_guard` parses the statement and accepts one `SELECT` or
    `WITH ... SELECT`. It rejects data-modifying keywords anywhere in the statement, and
    side-effect functions. It refuses text that databases read differently rather than guessing.
  - The connection is made read-only before the query runs: SQLite `query_only`, read-only
    transactions on PostgreSQL and MySQL/MariaDB, and a statement timeout
    (`query_timeout_seconds`, default 30). `introspect_sql_schema` uses the same read-only
    connection.
  - Dialects with no session read-only setting are refused unless the datasource sets
    `read_only_role: true`.
  - Checked against the bypass cases from the 4.5.1 assessment, on SQLite in the suite and on
    PostgreSQL 17 by hand. With the parser disabled, the connection alone still refused every
    write.
- **Source values no longer reach the shared cache (High).** The introspection cache under
  `.sdc-cache/introspections/` held the first five real values of each column. The Assembly
  toolset, which makes network calls, reads the same cache root. The cache copy is now structure
  only: names, types, counts and constraints, with `sample_values` emptied. The tool's return
  value still carries the samples for the agent that asked.
- **The audit log no longer stores source data.** At `log_level: verbose`, `introspect_sql` wrote
  every result row and the other introspect tools wrote sample values to `audit.jsonl`, which by
  default sits in the same cache tree. `introspect_sql` now logs the row count and column names
  at every level. The other introspect tools log the structure-only result.

- **The generator writes only inside the output directory (Medium).** `generate_instance` built
  its output file name from the mapping's `schema_ct_id`, which comes from a cached file, so a
  value like `../../elsewhere/x` wrote outside `output.directory`. Two changes fix it:
  - `CacheManager` now checks every name it builds a path from: ct_ids, mapping, datasource and
    knowledge-source names. A name must be one path component, with no separators, colon, NUL or
    leading `..`, and the resulting path must stay inside its subdirectory, symlinks included.
    New helpers: `check_name` and `check_inside`.
  - The generator checks `schema_ct_id` before using it, and refuses an output path that resolves
    outside the output directory. `generate_batch` stops on a refusal instead of logging it once
    per row.
  - `mapping_confirm` refuses a bad `schema_ct_id` when the mapping is saved.

- **`opentelemetry-api` 1.45.1 or later (CVE-2026-114603).** It comes in through `google-adk`,
  and `google-adk` releases before 2.14.0 cap it at 1.42.1. The floors are now
  `google-adk>=2.14.0` and `opentelemetry-api>=1.45.1`. The suite passes and every agent builds
  on `google-adk` 2.14.1. Found by pip-audit in the 4.5.1 assessment's evidence bundle.
- **Security floors for six runtime dependencies.** A pip-audit run on 2026-11-15 found
  advisories published after the assessment. Each floor is the lowest release that fixes every
  listed advisory:
  - `pymongo>=4.18.3`
  - `urllib3>=2.8.0`
  - `certifi>=2026.10.18`
  - `dnspython>=2.9.2`
  - `joserfc>=1.7.6`
  - `pyasn1>=0.6.5`

  pip-audit of a clean install with no extras now reports no known vulnerabilities. Development
  tools (`black`, `pip`, `setuptools`) aren't covered here.
- **Failures are reported, not swallowed.** Bandit's four B110 hits in the same bundle were
  `except Exception: pass` blocks:
  - `introspect_sql_schema` primary-key, foreign-key and check-constraint lookups now catch only
    "unavailable" errors (`NotImplementedError`, `SQLAlchemyError`), and add a line to a new
    `warnings` list in the result.
  - `introspect_mongodb` catches only `PyMongoError` when reading the collection validator, and
    also reports in `warnings`.
  - Any other error now surfaces instead of producing a quietly incomplete result.
  - `list_destinations` adds an `error` field (the exception class only, since messages can echo
    credentials) to an unreachable destination.

### Changed
- **SQL Server, Snowflake, Databricks and other dialects need `read_only_role: true`.** They have
  no session read-only setting, so `introspect_sql` and `introspect_sql_schema` refuse them by
  default.
- **Some read-only queries are now refused.** These include an unquoted identifier that is a
  forbidden keyword (quote it), `--comment` without a space, and a backslash before a closing
  quote.

## [4.5.1] - 2026-10-25

### Security
- Rebuilt with pip 26.2.2 pinned by hash in CI and the release job (the eMudhra/emSign CA compromise: pip before 26.2.2 trusts the compromised root through its vendored certifi). No change to the package.

## [4.5.0] - 2026-10-18

### Fixed

- **The Validation toolset was calling endpoints SDCStudio retired.** `validate_instance`,
  `sign_instance` and `validate_batch` posted to `/api/v1/vaas/validate/` and `/sign/`, which
  answer 404 since the Verifiable Settlement Layer replaced the validation service. Validation is
  now **local**: `sdcvalidator` validates against the model's published XSD 1.1 schema, which the
  toolset resolves from the instance's own `dm-<ct_id>` and fetches once from the public catalog
  into `schemas/` in the cache (`schema_path` overrides). Free, offline after the first fetch,
  errors reported in SDC4's two tiers, and `mode='recover'` writes `<name>.recovered.xml`.
- **`select_contextual_components` left five of nine slots empty.** It asked the catalog for
  components by slot name, and subject, provider, protocol, workflow and acs are model fields,
  not component types, so the catalog answered an empty list and the slots were silently skipped.
  Each slot is asked for by the type its field holds (`CONTEXTUAL_SLOT_TYPES`).
- **Artifact downloads saved the production storage pointer instead of the artifact.** On the
  production deployment the catalog artifact routes answer `{"download_url": ...}` (artifacts live
  in cloud storage) rather than the bytes, so `catalog_download_schema_rdf` returned that JSON.
  `sdc_agents.common.artifacts.fetch_artifact_bytes` follows the pointer, without the API key.
- A retired component in an assembly request (SDCStudio answers 409) is reported with the
  server's reason instead of a bare HTTP error.
- `sqlalchemy[asyncio]` is the dependency, so `greenlet` comes with it; a bare `pip install
  sdc-agents` could not introspect SQL.

### Added

- **`settle_instance`** (Validation toolset): settle one exchange on the Verifiable Settlement
  Layer (`POST /api/v1/vsl/settle`): the record, a target state, the release condition and the
  parties' key ids; costs 1,000 credits; the signed Settlement Receipt is written beside the
  record as `<name>.receipt.json`. A 402 is reported in credits and the agent stops; a 422
  carries the transitions governance would permit.
- **`catalog_download_schema_xsd`** (Catalog toolset): the published model's XSD, cached where
  the Validation toolset looks. Catalog has seven tools.
- Array columns (SQL `ARRAY`, BigQuery `REPEATED`, JSON lists) map to the six list types
  (`TYPE_COMPATIBILITY["array"]`).
- `sdcvalidator>=4.5.3` is a dependency.

### Removed

- `sign_instance` and the `package` option: the validation service that produced signed
  instances and artifact packages no longer exists; a settlement receipt is the signed artifact.

### Changed

- README, the ADK integration guide, the example config and the Validation Agent's instructions
  describe local validation and settlement; `api_key` is the SDCStudio API key, not a "VaaS token".

## [4.4.1] - 2026-09-24

### Changed

- The version is derived from the installed package metadata (`importlib.metadata`), so
  `pyproject.toml` is the single source.
- `[dev]` installs what the whole suite needs.
- Wallet and 402 responses are surfaced in credits (1,000 per USD), so the agent does not quote
  dollars.
- Its own environment, and the two-step release documented in the README.

## [4.4.0] - 2026-05-28

### Security
- **`google-adk` floor bumped from `>=1.25` to `>=1.28.1`** — formally requires the fix for [CVE-2026-4810](https://github.com/advisories/GHSA-rg7c-g689-fr3x) (Code Injection + Missing Authentication, severity CRITICAL). Vulnerable range was `>=1.7.0, <1.28.1`. No lock file in this repo so fresh installs already resolved to the latest google-adk; this change makes the security floor explicit so future installs cannot land on a vulnerable version. Pinning `sdc-agents>=4.4.0` downstream guarantees the patched substrate.

### Fixed
- CI install now uses `[dev,bigquery]` (was `[dev]`) so the `mock.patch("google.cloud.bigquery.Client", ...)` target resolves in `test_bigquery_introspection` and `test_bigquery_native_metadata`. The `bigquery` extra has always existed in `pyproject.toml`; CI just needed to consume it.
- `IntrospectToolset.introspect_bigquery` lazy import wrapped in `try/except ImportError`, now raises a friendly `RuntimeError` pointing the user to `pip install -e ".[bigquery]"` when the optional dep is missing at runtime.
- `tests/toolsets/test_semantic_discovery.py::test_get_tools_returns_one` modernized from the legacy `asyncio.get_event_loop().run_until_complete(...)` pattern (which raises `RuntimeError: There is no current event loop in thread 'MainThread'` on Python 3.11+) to `asyncio.run(...)`.

### Style
- Applied `black` 24.10.0 formatting to `src/sdc_agents/toolsets/introspect.py`.

---

## [4.3.3] - 2026-03-25

### Fixed
- `discover_components` keyword extraction improved for catalog-first discovery: extracts full description phrases (up to 4 words), individual distinctive words (length >= 5), and expanded column names; strips parenthetical units/notes and punctuation before extraction. Fixes poor keyword quality that missed catalog matches for clinical terms like cholesterol, blood pressure, and CBC.

---

## [4.3.2] - 2026-03-25

### Added
- `discover_components()` auto-fetches the Modeler's default project from `GET /api/v1/auth/modeler/` when `project_ct_id` is not explicitly passed. Result is cached per toolset instance. Consumers no longer need to resolve the project themselves.

---

## [4.3.1] - 2026-03-25

### Added
- **Catalog-first component discovery** in the assembly pipeline. Searches the published component catalog by semantic keywords before falling back to schema-tree matching by type. Two-tier search: project-scoped first, then public, then schema-tree fallback. Catalog matches accept the catalog's type as authoritative (no `TYPE_COMPATIBILITY` filter). Includes keyword extraction, response caching, rate limiting, and a backward-compatible `search_catalog` toggle. Fixes the 90% type-mismatch rate observed in the FAIR Data Demo where SAS doubles were misclassified as `XdQuantity` instead of `XdToken` / `XdOrdinal`.

### Fixed
- Line length in `test_assembly.py`.

### Style
- Applied `black` formatting.

---

## [4.3.0] - 2026-03-24

### Fixed
- **#24** — All introspection methods now write to cache via `CacheManager`.
- **#25** — `discover_components()` returns unmatched as `list[dict]` with `name`, `data_type`, `description`, `units`, `enumeration`.
- **#26** — `mapping_confirm()` accepts and persists `schema_ct_id` and `datasource`.
- **#27** — All wallet fields normalized to `float` across exceptions, assembly, catalog, and validation toolsets.
- **#28** — `mapping_suggest()` includes `column_name` in output.
- **#29** — MongoDB introspection uses the `'columns'` key; SQL schema and BigQuery multi-table results add a flattened top-level `'columns'`.

### Documentation
- Documented Default Project requirement for the Assembly API (resolved server-side from the Modeler profile, not sent in the API request).
- Phase 6 status updated to Complete: ADK ecosystem contributions submitted — community resource card to `google/adk-docs`, toolsets module to `google/adk-python-community`.

### Tests
- 218 tests passing.

---

## [4.2.0] - 2026-03-23

### Added
- **`_make_column` factory** enforcing a standardized 13-field column dict across all 6 introspection tools.
- **Native metadata extraction** from BigQuery (`description`, `mode`, nested `STRUCT`), MongoDB (JSON Schema validator), and SQL (catalog introspection via the new `introspect_sql_schema` tool).
- **Sidecar metadata merge** extended with `range_values`, `relationships`, `business_rules`, `examples`, and `metadata` fields.
- **Column metadata enhancement for coded datasources** (NHANES, SAS, CDISC, etc.) via a sidecar JSON file pointed to by the new `metadata_path` config field. Enriches coded column names with human-readable labels, descriptions, units, and enumerations.
- **Description-based matching in `discover_components`** so coded column names can match catalog components via their descriptions, not just their (often opaque) machine names.
- Metadata pass-through to the Assembly API via mint refs.
- `description`, `enumeration`, `units`, `nullable`, and `constraints` fields in all introspection outputs.
- PyPI version badge in the README.
- SDC Agents key artwork in the README.

### Changed
- Introspection output normalized to use `data_type` consistently, replacing a silent default-to-`"string"` path that produced bad assembly-discovery matches.
- LICENSE filled in: Copyright 2025-2026 Axius SDC, Inc.; `maintainers` field added to `pyproject.toml`; License & Ownership section added to README and CONTRIBUTING. Establishes that the SemanticDataCharter org is controlled by Axius SDC, Inc.

### Fixed
- Silent string default in assembly discovery (now uses the normalized `data_type`).
- Ruff lint errors in the introspect toolset (unused `sqlalchemy` import, long line in the `pk_constraint` call, test docstring length).

### Style
- Reformatted `assembly.py` with `black`.

### Note
- Version `4.1.1` was bumped in `pyproject.toml` on the path to `4.2.0` but not separately tagged. All `4.1.1` work is included in this release.

---

## [4.1.0] - 2026-03-09

### Added
- `catalog_check_wallet` tool in CatalogToolset — check wallet balance and auto-reload settings before expensive operations (requires API key)
- `XdToken` support in `TYPE_COMPATIBILITY` mapping matrix — `"token"` source type maps to `XdToken`, `"string"` now also matches `XdToken` as fallback
- ADK integration documentation (`docs/integrations/ADK_INTEGRATION.md`) and minimal example for Google ADK tools catalog submission

### Changed
- `select_contextual_components` expanded from 3 slots (audit, attestation, party) to all 9 contextual types supported by SDCStudio Assembly API (adds subject, provider, participation, protocol, workflow, acs)
- Catalog agent instruction updated to mention wallet checking capability
- CatalogToolset now exposes 6 tools (was 5)

### Tests
- 201 tests passing (was 199), 2 skipped
- New tests: XdToken type compatibility, 9-slot contextual components, wallet check with/without API key
- Security isolation tests updated for new tool count

---

## [4.0.0] - 2026-03-02

### Added
- **Semantic Discovery Agent**: `SemanticDiscoveryToolset` with 1 tool (`vertex_ai_search`), ADK-native only — wraps ADK's `VertexAiSearchTool` for semantic component discovery from Vertex AI Search data stores. Cannot be served via MCP (`ToolContext` requirement).
- `VertexAiSearchConfig` Pydantic model with `model_validator` for enabled state validation
- `create_semantic_discovery_agent()` factory
- Knowledge Agent PDF/DOCX support via `pymupdf` and `python-docx` — binary formats handled before `read_text()` in `_read_source()`
- `pdf` and `docx` added to `KnowledgeSourceConfig.type` literal
- Optional `pymupdf>=1.24` and `python-docx>=1.1` in `[knowledge]` extra
- Optional `google-cloud-aiplatform>=1.52` in `[vertex-ai-search]` extra
- `InsufficientFundsError` exception with `estimated_cost` and `balance_remaining` fields
- HTTP 402 detection and resumable hard stop for batch validation
- Assembly toolset wallet billing: 402 handling, wallet header extraction, mixed assembly (HTTP 202) support
- 9 agents, 32 total tools (up from 8 agents, 31 tools)
- 195 tests passing across Python 3.11/3.12/3.13

### Fixed
- Catalog API URLs aligned with SDCStudio (`/api/v1/catalog/dms/`, `/api/v1/catalog/dm/{ct_id}/`, etc.)
- `select_contextual_components` rewritten to use `/api/v1/catalog/components/` with type filtering
- Assembly 200 response mapping (`ct_id` + `artifacts` from `CatalogDMDetailSerializer`)
- VaaS/Assembly 402 body field parsing (`error` + `balance` priority over `detail` + `balance_remaining`)
- `catalog_download_ontologies` no longer requires `ct_id` (ontologies are global in SDCStudio)

### Previously added (unreleased)
- **Knowledge Agent**: `KnowledgeToolset` with 3 tools (`ingest_knowledge_source`, `query_knowledge`, `list_indexed_sources`) — ingests customer contextual resources (CSV, JSON, TTL, Markdown, plain text) into a local Chroma vector store for semantic context matching. Lazy `chromadb` import, `asyncio.to_thread()` for synchronous Chroma calls.
- **Component Assembly Agent**: `AssemblyToolset` with 4 tools (`discover_components`, `propose_cluster_hierarchy`, `select_contextual_components`, `assemble_model`) — discovers catalog components matching datasource structure via type compatibility and name similarity, proposes Cluster hierarchies, selects contextual components from default library project, and calls SDCStudio Assembly API. Consumer-first with mocked Assembly API.
- `KnowledgeConfig` and `KnowledgeSourceConfig` Pydantic models for knowledge index settings
- `knowledge:` configuration section with `vector_store`, `vector_store_path`, and named `sources`
- `default_library_project` field on `SDCStudioConfig` for contextual component discovery
- `knowledge_path()` helper on `CacheManager`; `"knowledge"` added to cache subdirectories
- `create_knowledge_agent()` and `create_assembly_agent()` factories
- Optional `chromadb>=0.5` dependency (`pip install sdc-agents[knowledge]`)

### Previously added (unreleased)
- **`introspect_bigquery` tool** for Introspect Agent — BigQuery table/dataset structure extraction via `google-cloud-bigquery`, using `asyncio.to_thread()` for async compatibility. BigQuery type mapping (STRING→string, INT64→integer, FLOAT64→decimal, BOOL→boolean, DATE→date, DATETIME/TIMESTAMP→datetime, TIME→time, STRUCT/RECORD→object, ARRAY→array, etc.)
- `bigquery` datasource type in configuration with `project` (GCP project ID) and `dataset` fields
- Optional `google-cloud-bigquery>=3` dependency (`pip install sdc-agents[bigquery]`)
- Introspect Agent: 4→5 tools, total tools: 23→24 across 6 agents

### Changed
- **Architecture revision: MCP-first → ADK-native** — Agents are now ADK `LlmAgent` instances with scoped `BaseToolset` implementations. Tools are Python functions wrapped in `FunctionTool` with type hints and docstrings (ADK derives schemas from these). MCP is retained as a secondary compatibility export via `adk_to_mcp_tool_type`.
- D1 decision revised: "No orchestration — SDC provides primitives only" → "ADK-native orchestration with MCP compatibility"
- Success criterion 6 updated: "MCP tool interfaces compatible with major frameworks" → "ADK-native with MCP compatibility layer"
- Tool specifications rewritten as Python function signatures with type hints and docstrings

### Added
- Repository scaffolding (README, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, CHANGELOG)
- Product Requirements Document (`docs/dev/SDC_AGENTS_PRD.md`)
- ADK runner configuration example showing agent instantiation and composition
- `OpenAPIToolset` integration for Catalog API (auto-generated from SDCStudio's drf-yasg spec)
- `BaseToolset` pattern: `CatalogToolset`, `IntrospectToolset`, `MappingToolset`, `GeneratorToolset`, `ValidationToolset`, `DistributionToolset`
- Shared `AuditLogger` class (append-only `.sdc-cache/audit.jsonl`)
- Agent-to-agent handoff via `ToolContext.actions.transfer_to_agent`
- ADK `AuthCredential` pattern for Validation Agent VaaS token
- MCP Export section documenting secondary MCP server interface
- ADK Integration Page deliverable (Phase 4) — contribute to `google/adk-docs` integrations directory
- Component Assembly Design Document (`docs/dev/COMPONENT_ASSEMBLY_DESIGN.md`)
- Design decisions D3–D9 for Phase 5 component assembly architecture:
  - D3: Reference components by `ct_id`, never copy — reuse across models and domains
  - D4: Fully autonomous pipeline — no human-in-the-loop, published output
  - D5: Assembly API authentication via API key → Modeler user → default project
  - D6: SDC_Agents proposes Cluster labels from data source analysis
  - D7: Contextual components discovered from SDCStudio's Default project library
  - D8: Arbitrarily complex nested Cluster hierarchies
  - D9: Intelligence on both sides — agents analyze, SDCStudio assembles
- **Knowledge Agent** (Phase 5) — ingests customer-side contextual resources (data dictionaries, PDFs, ontologies) into `.sdc-cache/knowledge/`
- **Component Assembly Agent** (Phase 5) — discovers catalog components, proposes Cluster hierarchy, calls SDCStudio Assembly API, produces fully published data models
- `knowledge:` configuration section for customer context resources (CSV, PDF, JSON, TTL)
- `default_library_project` setting for contextual component discovery
- Assembly API key in credential isolation model
- Open questions O7–O10 (knowledge scope, assembly failures, matching intelligence, multi-source assembly)
- Success criterion 10: autonomous assembly pipeline end-to-end
- **ADK Ecosystem Integration alignment** — leverage existing ADK integrations instead of custom connectors:
  - MCP Toolbox for Databases as Introspect Agent SQL connector layer (30+ data sources)
  - ADK MongoDB integration for `introspect_mongodb` tool
  - ADK BigQuery and Spanner integrations for GCP-native introspection
  - Chroma (local) and Vertex AI RAG Engine (GCP) as Knowledge Agent vector store backends
  - `OpenAPIToolset` for Catalog API (already documented)
- **ADK Ecosystem Contribution** (Phase 4) — contribute SPARQL integration to `google/adk-docs`:
  - `adk-sparql-tools` — SPARQL 1.1 / Fuseki / GraphDB (fills gap: no triplestore integrations in ADK ecosystem)
  - ~~`adk-neo4j-tools`~~ — superseded by MCP Toolbox for Databases (Neo4j + Dgraph support)
- `introspect_mongodb` tool for Introspect Agent — MongoDB document schema analysis
- MongoDB BSON to SDC4 type mapping table
- `mongodb` and `bigquery` datasource type examples in configuration
- Knowledge Agent vector store backend configuration (chroma, vertex-ai-rag, qdrant, pinecone)
- ADK Ecosystem Integrations Used reference table in PRD
- **ADK API verification and corrections**:
  - `OpenAPIToolset` import path corrected to `google.adk.tools.openapi_tool.openapi_spec_parser.openapi_toolset`
  - `OpenAPIToolset` requires `spec_str`/`spec_dict` (no `spec_url` parameter); requires **OpenAPI 3.x** (not Swagger 2.0)
  - `AuthCredential` pattern clarified: custom `FunctionTool` wrappers manage credentials internally; `AuthCredential` is for `OpenAPIToolset` integration
  - `LlmAgent` `description` parameter added to all agents (required for `transfer_to_agent` routing)
  - `LongRunningFunctionTool` specified for batch operations in PRD (deferred — all batch tools use regular `FunctionTool` in implementation)
  - `DatabaseSessionService` noted as production alternative to `InMemorySessionService`
- **Observability** (Phase 4) — Google Cloud Trace, OpenTelemetry export, Phoenix, MLflow
- Vertex AI Search referenced for Phase 5 semantic component discovery
- MCP stateful connection scalability constraint documented
- **Phase 1 implementation** — three working agents with shared infrastructure (consumer-first, no live SDCStudio dependency):
  - `pyproject.toml` — hatchling build with google-adk, pydantic, pyyaml, httpx, sqlalchemy deps
  - `sdc_agents.common.config` — Pydantic config models with YAML loader and `${VAR}` env substitution (fail-closed)
  - `sdc_agents.common.audit` — `AuditLogger` append-only JSONL with automatic credential redaction (connection/token/key/password/secret)
  - `sdc_agents.common.cache` — `CacheManager` with path helpers for schemas/ontologies/introspections/mappings
  - `sdc_agents.toolsets.catalog` — `CatalogToolset(BaseToolset)` with 5 tools, httpx async client, cache-first for immutable schemas
  - `sdc_agents.toolsets.introspect` — `IntrospectToolset(BaseToolset)` with 2 tools, SELECT-only SQL regex enforcement, CSV type inference (boolean/integer/decimal/date/datetime/time/email/URL/UUID/string)
  - `sdc_agents.toolsets.mapping` — `MappingToolset(BaseToolset)` with 3 tools, TYPE_COMPATIBILITY matrix, name similarity scoring, persist/list
  - `sdc_agents.agents.catalog` — `create_catalog_agent()` factory → `LlmAgent` with `CatalogToolset`
  - `sdc_agents.agents.introspect` — `create_introspect_agent()` factory → `LlmAgent` with `IntrospectToolset`
  - `sdc_agents.agents.mapping` — `create_mapping_agent()` factory → `LlmAgent` with `MappingToolset`
  - 68 tests (92% coverage) including security isolation: SQL write rejection, datasource name enforcement, tool scope isolation
  - Mock fixtures matching SDCStudio serializer shapes via `httpx.MockTransport`

### Completed — Phase 1: Core Agents
- Project scaffolding (Python package, per-agent ADK `BaseToolset` + `LlmAgent` definitions)
- Shared `AuditLogger` library (append-only JSON lines)
- YAML configuration loader with env var substitution
- **Catalog Agent**: `CatalogToolset` with `catalog_list_schemas`, `catalog_get_schema`, `catalog_download_skeleton`, `catalog_download_schema_rdf`, `catalog_download_ontologies`
- **Introspect Agent**: `IntrospectToolset` with `introspect_sql` (SQLAlchemy async, SELECT-only), `introspect_csv` (type inference)
- **Mapping Agent**: `MappingToolset` with `mapping_suggest`, `mapping_confirm`, `mapping_list`
- Unit tests for all tools (68 tests, 92% coverage)
- Security tests: tool scope isolation, SQL write rejection, datasource name enforcement

### Completed — Phase 2: Generation and Validation
- **Generator Agent**: `GeneratorToolset` with `generate_instance`, `generate_batch`, `generate_preview` — skeleton-based XML generation with placeholder substitution and optional element pruning
- **Validation Agent**: `ValidationToolset` with `validate_instance`, `sign_instance`, `validate_batch` — VaaS API integration with path confinement, token auth, artifact package (.pkg.zip) support
- **Introspect Agent extensions**: 2→4 tools — `introspect_json` (JSONPath extraction), `introspect_mongodb` (BSON-to-SDC4 type mapping). Subsequently extended to 5 tools with `introspect_bigquery`.
- Config additions: `api_key`, `toolbox_url`, `jsonpath`, `database`, `collection`
- Cache additions: `skeleton_path()`, `field_mapping_path()`
- Dependencies: motor>=3.6, jsonpath-ng>=1.6, mongomock (dev), toolbox-adk (optional)
- 115 tests (47 new), 2 skipped. Security: 5 toolsets disjoint, path confinement, token redaction
- Implementation: regular `FunctionTool` for batch (not `LongRunningFunctionTool`), httpx `MockTransport` for VaaS

### Completed — Phase 3: Artifact Package and Distribution
- **Distribution Agent**: `DistributionToolset` with `inspect_package`, `list_destinations`, `distribute_package`, `distribute_batch`, `bootstrap_triplestore`
- `DestinationConfig` Pydantic model (fuseki, graphdb, neo4j, rest_api, filesystem types) + `destinations` dict on `SDCAgentsConfig`
- Fuseki/GraphDB triplestore connector (SPARQL Graph Store Protocol PUT, idempotent bootstrap via ASK query)
- Neo4j HTTP API connector (transactional endpoint POST)
- REST API connector (configurable POST/PUT with custom headers)
- Filesystem connector (path pattern substitution with optional directory creation)
- Destination health checks (`list_destinations` with per-destination connectivity probes)
- httpx-only connectors — no neo4j-driver dependency; per-artifact failure isolation
- 143 tests (28 new), 2 skipped. Security: 6 toolsets disjoint (5+5+3+3+3+5 = 24 total tools), Distribution path confinement, destination credential redaction
- Implementation: regular `FunctionTool` for batch (not `LongRunningFunctionTool`), httpx `MockTransport` for all connectors

### Completed — Phase 4: Production Hardening
- **CLI**: `sdc-agents` command with 4 subcommands:
  - `sdc-agents serve --mcp <agent>` — start any agent toolset as an MCP stdio server
  - `sdc-agents audit show` — inspect structured audit log with `--agent`, `--tool`, `--last`, `--limit` filters
  - `sdc-agents info` — display config summary, agent inventory (6 agents, 24 tools), datasources, and destinations
  - `sdc-agents validate-config` — validate YAML config and report Pydantic errors
- **PyPI metadata**: `[project.scripts]` entry point, `[project.urls]` (Repository, Documentation, Issues, Changelog), keywords, updated classifiers (removed stale Django, added Python 3.13, Typed)
- 12 new CLI tests using `click.testing.CliRunner` (in-process, no subprocess)
- **Docker**: single multi-stage image (`python:3.12-slim`), `SDC_AGENT` env var dispatch via entrypoint script, non-root `sdc` user (1000:1000), config volume mount at `/home/sdc/sdc-agents.yaml`
- **CI**: GitHub Actions workflow with Python 3.11/3.12/3.13 matrix, ruff lint, black format check, pytest with coverage
- **Docker publishing**: GHCR (`ghcr.io/semanticdatacharter/sdc-agents`) with short SHA + semver tags on `v*` tag push, `latest` on main
- **PyPI publishing**: OIDC trusted publisher on `v*` tags — no API tokens, uses `pypa/gh-action-pypi-publish` with GitHub environment `pypi`
- **MCP export adapters**: per-agent MCP server via `sdc-agents serve --mcp <agent>`, ADK-to-MCP conversion via `adk_to_mcp_tool_type()`
- **User documentation suite** (`docs/user/`):
  - `index.md` — entry point with pipeline diagram, security model, cache structure
  - `configuration.md` — full config reference with annotated YAML, field tables, env var docs, minimal examples
  - `tool-reference.md` — all 24 tools across 6 agents with parameter tables and return shapes
  - `mcp-integration.md` — MCP server setup for Claude Desktop, Cursor, and generic stdio clients
  - `workflows.md` — step-by-step guides for CSV-to-XML, audit/troubleshooting, triplestore bootstrap

### Completed — Phase 5: Knowledge Agent + Component Assembly Agent
- **Knowledge Agent**: `KnowledgeToolset` with 3 tools — Chroma vector store, text-based source ingestion (CSV, JSON, TTL, Markdown, plain text)
- **Component Assembly Agent**: `AssemblyToolset` with 4 tools — catalog component discovery, Cluster hierarchy proposal, contextual component selection, Assembly API integration
- `KnowledgeConfig` and `KnowledgeSourceConfig` Pydantic models
- `default_library_project` config field for contextual component discovery
- Optional `chromadb>=0.5` dependency (`pip install sdc-agents[knowledge]`)
- Consumer-first with mocked Assembly API (consistent with Phases 1–4)
- 8 agents, 31 total tools. Security isolation: 8 toolsets disjoint (5+5+3+3+3+5+3+4 = 31)

### Planned — Phase 6: ADK Ecosystem Contributions (Future)
- ADK Integration Page contribution to `google/adk-docs`
- **ADK Ecosystem Contribution** to `google/adk-docs` integrations directory:
  - `adk-sparql-tools` — SPARQL 1.1 / Fuseki / GraphDB (no triplestore integration exists in ADK ecosystem)
  - ~~`adk-neo4j-tools`~~ — superseded by MCP Toolbox for Databases (Neo4j + Dgraph support)

---

## Links

- [Repository](https://github.com/SemanticDataCharter/SDC_Agents)
- [Issue Tracker](https://github.com/SemanticDataCharter/SDC_Agents/issues)
- [SDC Ecosystem](https://github.com/SemanticDataCharter)

---

*For security-related changes, see [SECURITY.md](SECURITY.md)*

*For contribution guidelines, see [CONTRIBUTING.md](CONTRIBUTING.md)*
