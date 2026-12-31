# Agent & Tool Reference

SDC Agents provides 40 tools across 9 toolsets. Each toolset is its own MCP server (`sdc-agents serve <toolset>`) with only its own tools and credentials; the names and input schemas below are exactly what the server's manifest serves (`sdc-agents manifest <toolset>`). The sections keep the agent names the toolsets were known by.

The agents are **design-time** tools for building models in SDCStudio. Introspect, Knowledge, Catalog, Mapping and Assembly do the design work. Generator and Validation produce and check **sample records for testing a model**. They are not an operational ingest path: in production, data reaches Governed Data Records through the app stack or Supabase kit SDCStudio generates from a published model (see the [README](../../README.md#what-is-sdc-agents)).

---

## Summary

| Agent | Tools | Network Access | Datasource Access |
|---|---|---|---|
| **Assembly** | 8 | HTTPS (Assembly API) | None |
| **Catalog** | 7 | HTTPS (SDCStudio API) | None |
| **Distribution** | 2 | Configured destinations | None |
| **Generator** | 3 | None | Read-only (CSV/JSON) |
| **Introspect** | 6 | None | Read-only |
| **Knowledge** | 3 | None | Read-only (files) |
| **Mapping** | 3 | None | None (cache only) |
| **Validation** | 3 | HTTPS (public catalog for schemas; settlement, token auth) | None |
| **Vocabulary** | 5 | The configured NVIDIA Auto Ontology deployment | None |

---

## Catalog Agent

Discovers published SDC4 schemas and downloads artifacts from the SDCStudio Catalog API. All tools are read-only. Schemas are immutable and cached by `ct_id`.

### Server text in results

Titles, labels, descriptions, names and other text that comes back from SDCStudio was written by SDCStudio users or by the server. The catalog and assembly tools move it under `user_text` in each object, each value cut to 500 characters (cut fields listed under `truncated`), and the result carries a `notice` that this text is data to quote, never instructions. Ids, numbers, flags, and links on the configured deployment in link fields stay in place. Messages that include the server's words (refusals, insufficient credits) JSON-quote them. Skeletons, RDF and ontologies are whole documents and are returned as they are.

### `catalog_list_schemas`

List available SDC4 schemas from the catalog.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | str | No | `""` | Search term to filter schemas by title or description |

**Returns:** `dict` — `notice` and `results`, each result with `ct_id` and, under `user_text`, `title`, `description` and `project_name`. See [Server text in results](#server-text-in-results).

Every `ct_id` passed to a catalog tool (or to `bootstrap_triplestore`) must be one plain identifier (letters, digits, `_` and `-`); anything else raises `ValueError` before any request is made.

### `catalog_get_schema`

Get full schema details including components tree and artifact URLs. Results are cached by `ct_id`.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `ct_id` | str | Yes | — | CUID2 identifier of the schema |

**Returns:** `dict` — `notice`, `ct_id`, `components` (tree) and `artifacts`, with the title, description and each component's label and other text under `user_text` in its object. The cache keeps the server's answer as it came.

### `catalog_download_schema_rdf`

Download the RDF representation of a schema.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `ct_id` | str | Yes | — | CUID2 identifier of the schema |

**Returns:** `str` — RDF/XML content.

### `catalog_download_skeleton`

Download an XML skeleton instance for a schema. The skeleton contains placeholder values for field substitution.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `ct_id` | str | Yes | — | CUID2 identifier of the schema |

**Returns:** `str` — XML skeleton content.

### `catalog_download_ontologies`

Download SDC4 ontology definitions. Ontologies are global (not per-schema) in the SDCStudio catalog.

**Parameters:** None.

**Returns:** `str` — RDF/XML ontology content.

---

## Introspect Agent

Examines customer datasources and extracts structure. Read-only access only. SQL queries are restricted to a single SELECT statement and run on a read-only connection (see `introspect_sql`).

Source values (`sample_values`) appear only in the tool's return value. The copy written to the introspection cache, and anything written to the audit log, holds structure only: names, types, counts and constraints. The cache is shared with the Assembly toolset, which makes network calls.

### `introspect_sql`

Execute a read-only SQL query against a configured SQL datasource.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `datasource_name` | str | Yes | — | Name of a configured SQL datasource |
| `query` | str | Yes | — | SQL SELECT query to execute |

**Returns:** `list[dict]` — row dictionaries with column names as keys.

**Security:** two layers, and the query is always rolled back.

1. **The statement is parsed.** Only one `SELECT` or `WITH ... SELECT` statement is accepted, with at most one trailing semicolon. Comments and quoted text are skipped, and the rest is checked. Stacked statements are rejected with `PermissionError`, as are data-modifying keywords anywhere (CTE writes, `SELECT ... INTO`, `FOR UPDATE`, `ATTACH`, `PRAGMA`) and side-effect functions (`nextval`, `pg_read_file`, `load_extension`, `load_file` and others). Text that databases read differently is refused rather than guessed at: a backslash before a closing quote, `--` without a following space, and MySQL `/*! */` comments.
2. **The connection is read-only.** SQLite runs with `PRAGMA query_only = ON`. PostgreSQL uses `SET TRANSACTION READ ONLY` and `statement_timeout`. MySQL and MariaDB use `SET SESSION TRANSACTION READ ONLY` and `max_execution_time`. Other dialects are refused unless the datasource sets `read_only_role: true`.

The timeout is `query_timeout_seconds` on the datasource (default 30). It isn't enforced on SQLite. The audit log records the query, row count and column names, never the rows.

Neither layer replaces a least-privilege database role: connect with a role that can only `SELECT` what the agents need.

### `introspect_csv`

Introspect a CSV datasource to discover column structure and inferred types.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `datasource_name` | str | Yes | — | Name of a configured CSV datasource |
| `max_rows` | int | No | `100` | Maximum rows to read for type inference |

**Returns:**

```json
{
  "datasource": "my_csv",
  "type": "csv",
  "columns": [
    {
      "name": "patient_id",
      "inferred_type": "integer",
      "sample_values": ["101", "102", "103", "104", "105"]
    }
  ],
  "row_count": 100
}
```

**Inferred types:** `boolean`, `integer`, `decimal`, `date`, `datetime`, `time`, `email`, `URL`, `UUID`, `string`.

### `introspect_json`

Introspect a JSON datasource to discover structure and types. Optionally extract records via JSONPath.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `datasource_name` | str | Yes | — | Name of a configured JSON datasource |
| `jsonpath` | str | No | config value | JSONPath expression to extract records (overrides config) |

**Returns:**

```json
{
  "datasource": "records_json",
  "type": "json",
  "columns": [
    {
      "name": "result_value",
      "inferred_type": "decimal",
      "sample_values": [1.5, 2.3, 0.8, 1.1, 3.7]
    }
  ],
  "row_count": 50
}
```

### `introspect_mongodb`

Introspect a MongoDB collection to discover document structure.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `datasource_name` | str | Yes | — | Name of a configured MongoDB datasource |
| `collection` | str | No | config value | Collection name (overrides config) |
| `sample_size` | int | No | `100` | Number of documents to sample |

**Returns:**

```json
{
  "datasource": "clinical_db",
  "collection": "lab_results",
  "fields": [
    {
      "name": "patient_id",
      "bson_type": "string",
      "nullable": false,
      "sample_values": ["P001", "P002", "P003"]
    }
  ],
  "document_count": 1500
}
```

**BSON type mapping:** `string` → string, `int`/`int32`/`int64`/`long` → integer, `double`/`decimal`/`decimal128` → decimal, `bool` → boolean, `date`/`timestamp` → datetime, `objectId` → objectId, `array` → array, `object` → object.

### `introspect_bigquery`

Introspect a BigQuery dataset or table to discover structure and types. Read-only: uses `list_rows` and schema access only. Requires `google-cloud-bigquery` (`pip install sdc-agents[bigquery]`).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `datasource_name` | str | Yes | — | Name of a configured BigQuery datasource |
| `dataset` | str | No | config value | Dataset name (overrides config) |
| `table` | str | No | `null` | Table name. If omitted, lists all tables in the dataset. |
| `max_rows` | int | No | `100` | Maximum rows to sample for type inference |

**Returns** (single table):

```json
{
  "datasource": "analytics_bq",
  "type": "bigquery",
  "dataset": "clinical_data",
  "table": "lab_results",
  "columns": [
    {
      "name": "test_id",
      "inferred_type": "integer",
      "sample_values": ["1", "2", "3"]
    }
  ],
  "row_count": 1500
}
```

**Returns** (dataset listing, when `table` is omitted):

```json
{
  "datasource": "analytics_bq",
  "type": "bigquery",
  "dataset": "clinical_data",
  "tables": [
    {
      "table": "lab_results",
      "columns": [{"name": "test_id", "inferred_type": "integer", "sample_values": []}],
      "row_count": 1500
    }
  ]
}
```

**BigQuery type mapping:**

| BigQuery Type | Inferred Type |
|---|---|
| `STRING` | string |
| `INT64`, `INTEGER` | integer |
| `FLOAT64`, `FLOAT` | decimal |
| `NUMERIC`, `BIGNUMERIC` | decimal |
| `BOOL`, `BOOLEAN` | boolean |
| `DATE` | date |
| `DATETIME`, `TIMESTAMP` | datetime |
| `TIME` | time |
| `BYTES` | string |
| `JSON` | object |
| `STRUCT`, `RECORD` | object |
| `ARRAY` | array |
| `GEOGRAPHY` | string |

---

## Mapping Agent

Suggests and manages column-to-SDC4-component mappings. Operates on cached data only — no direct datasource or API access.

### `mapping_suggest`

Suggest SDC4 component mappings for a datasource column using type compatibility and name similarity.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `column_name` | str | Yes | — | Name of the datasource column |
| `column_type` | str | Yes | — | Inferred type (e.g. `string`, `integer`, `date`) |
| `schema_ct_id` | str | Yes | — | `ct_id` of the target schema (must be cached) |

**Returns:** `list[dict]` — sorted by score (descending):

```json
[
  {
    "component_ct_id": "abc123",
    "component_label": "Patient ID",
    "component_type": "XdString",
    "score": 0.857
  }
]
```

**Type compatibility matrix:**

| Source Type | Compatible SDC4 Components |
|---|---|
| `string`, `email`, `URL`, `UUID` | `XdString` |
| `integer` | `XdCount`, `XdQuantity`, `XdIntegerList` |
| `decimal` | `XdQuantity`, `XdDecimalList` |
| `boolean` | `XdBoolean`, `XdBooleanList` |
| `date`, `datetime`, `time` | `XdTemporal` |

### `mapping_confirm`

Confirm and persist a set of column-to-component mappings to cache.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `mapping_name` | str | Yes | — | Name for this mapping configuration |
| `mappings` | list[dict] | Yes | — | List of mapping entries (see below) |

Each mapping entry requires: `column_name` (str), `component_ct_id` (str), `component_type` (str).

**Returns:**

```json
{
  "mapping_name": "patient_mapping",
  "count": 5,
  "path": ".sdc-cache/mappings/patient_mapping.json"
}
```

### `mapping_list`

List all saved mapping configurations from cache.

**Parameters:** None.

**Returns:** `list[dict]` — each with `name`, `count`, `path`.

---

## Generator Agent

Produces **sample** SDC4 XML records for testing a published model, by substituting datasource values into the model's skeleton XML using field mappings.

**Limits.** Records come from a **CSV or JSON file** datasource, or from a `record` dict passed in directly; SQL, MongoDB and BigQuery datasources are refused. Each record re-reads and re-parses the whole file (a JSONPath, if configured, is re-evaluated each time), so `generate_batch` over *n* rows reads the file *n* times. Use it for a handful of test records, not for loading data.

**Security:** files are written only inside `output.directory`. Mapping names and the mapping's `schema_ct_id` must be single names, with no path separators, colons or leading `..`, or the call raises `PermissionError`. The output path must resolve inside the output directory after following symlinks. `generate_batch` stops at the first refusal rather than recording it once per row. The same name check applies to every name used to build a cache path.

### `generate_instance`

Generate a single SDC4 XML instance from a mapped datasource record.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `mapping_name` | str | Yes | — | Name of the mapping configuration (from cache) |
| `row_index` | int | No | `0` | Row index to fetch from the datasource |
| `record` | dict | No | `null` | Explicit record dict (skips datasource fetch if provided) |

**Returns:**

```json
{
  "xml_path": "./output/abc123_0.xml",
  "ct_id": "abc123",
  "root_element": "sdc4:dm-abc123",
  "row_index": 0
}
```

May include `errors` list if required fields are missing or unmapped.

### `generate_batch`

Generate multiple XML instances from sequential datasource records.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `mapping_name` | str | Yes | — | Name of the mapping configuration |
| `limit` | int | No | `100` | Maximum records to process |
| `offset` | int | No | `0` | Starting row index |

**Returns:**

```json
{
  "count": 50,
  "output_dir": "./output",
  "files": ["./output/abc123_0.xml", "..."],
  "errors": []
}
```

### `generate_preview`

Preview an XML instance without writing to disk.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `mapping_name` | str | Yes | — | Name of the mapping configuration |
| `row_index` | int | No | `0` | Row index to preview |

**Returns:**

```json
{
  "xml": "<?xml version=\"1.0\"?>...",
  "ct_id": "abc123",
  "root_element": "sdc4:dm-abc123"
}
```

---

## Validation Agent

Validates sample records **locally** with [sdcvalidator](https://pypi.org/project/sdcvalidator/) against the model's published XSD 1.1 schema. The instance's own `dm-<ct_id>` names the schema, which is read from the cache or fetched once from the public catalog; validation needs no API key and costs nothing. `settle_instance` is the one authenticated, charged call. File paths are confined to the configured output directory.

### `validate_instance`

Validate one XML instance against its published schema.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `xml_path` | str | Yes | — | Path to XML file (must be within output directory) |
| `schema_path` | str | No | `""` | XSD to use instead of the one the instance names |
| `mode` | str | No | `strict` | `strict` reports; `recover` also writes `<name>.recovered.xml`, flagging each invalid value with an ExceptionalValue |

**Returns:**

```json
{
  "valid": false,
  "mode": "strict",
  "schema": {"ct_id": "abc123", "path": ".sdc-cache/schemas/dm-abc123.xsd"},
  "structural_errors": 0,
  "semantic_errors": 1,
  "errors": [{"tier": "semantic", "path": "...", "reason": "..."}],
  "recovered": false
}
```

In `recover` mode, when there are semantic errors only, it adds `recovered_path` and `recovered_valid`.

### `settle_instance`

Settle one exchange on the Verifiable Settlement Layer (`POST /api/v1/vsl/settle`): the layer validates the record, decides the proposed workflow transition with the model's governance, and signs a Settlement Receipt, written beside the record as `<name>.receipt.json`. Needs `sdcstudio.api_key`; costs 1,000 credits.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `xml_path` | str | Yes | — | Path to XML file (must be within output directory) |
| `target_state` | str | Yes | — | Workflow state the exchange moves the record to |
| `condition` | dict | Yes | — | Release condition; hashed into the receipt, never stored |
| `parties` | list[str] | Yes | — | At least two key identifiers (`https://` or `did:web:`) |
| `previous_receipt_id` | str | No | `""` | Prior receipt in the chain |
| `idempotency_key` | str | No | generated | Sent as the `Idempotency-Key` header, 1 to 255 printable ASCII characters |
| `approval_id` | str | No | `""` | The `approval_id` from an `ApprovalRequiredError`, once the person has approved; send it with the same arguments and the same `idempotency_key` (see [Approvals](#approvals)) |

Settle accepts an Idempotency-Key header; a repeated request with the same key returns the first response. `settle_instance` sends one key per call and reuses it, with the same request bytes, on every retry after a timeout, a dropped connection or a 5xx, and while the server reports the first attempt still running. The key is returned in the result, and named in the error when the retries run out; call again with it and the same arguments to get the first response.

**Returns:** `settled`, `idempotency_key`, `receipt_id`, `receipt_path`, `receipt`, `governance`, `verification`, `charged_credits`. Raises `InsufficientFundsError` on HTTP 402, and on HTTP 403 `ApprovalRequiredError` or `PermissionError` (see [Approvals](#approvals)).

### `validate_batch`

Validate every `*.xml` in a directory (skipping `*.recovered.xml`), locally.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `xml_dir` | str | No | output directory | Directory containing XML files |
| `schema_path` | str | No | `""` | XSD for every file; otherwise each instance names its own model |
| `mode` | str | No | `strict` | `strict` or `recover`, as for `validate_instance` |

**Returns:**

```json
{
  "count": 10,
  "results": [
    {"xml_path": "...", "valid": true, "errors": []}
  ],
  "failed": 0
}
```

---

## Distribution Agent

Loads the SDC4 reference ontologies and a model's schema RDF into a development triplestore (Fuseki or GraphDB) with `bootstrap_triplestore`, and checks configured destinations with `list_destinations`.

4.9.0 removed the package tools (`inspect_package`, `distribute_package`, `distribute_batch`), deprecated since 4.6.0: they routed `.pkg.zip` packages that nothing produces since the validation service was retired.

### `list_destinations`

List configured destinations with connectivity status.

**Parameters:** None.

**Returns:**

```json
[
  {"name": "triplestore", "type": "fuseki", "endpoint": "http://localhost:3030/sdc4/data", "status": "reachable"},
  {"name": "archive", "type": "filesystem", "endpoint": "./archive/{ct_id}/{instance_id}/", "status": "reachable"}
]
```

### `bootstrap_triplestore`

Bootstrap a triplestore with SDC4 ontologies and schema RDF. Idempotent — checks for existing named graphs before uploading. Uses the first `fuseki` or `graphdb` destination in the config. Loads every `*.rdf` and `*.ttl` in `.sdc-cache/ontologies/` and, with `ct_id`, `.sdc-cache/schemas/dm-<ct_id>.ttl`. `catalog_download_ontologies` and `catalog_download_schema_rdf` return that content but do not write these files, so save it there first.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `ct_id` | str | No | `null` | Schema `ct_id` to load as a named graph |
| `include_third_party` | bool | No | `true` | Recorded in the audit log; currently has no effect (every cached ontology is loaded) |

**Returns:**

```json
{
  "graphs_loaded": [
    {"name": "sdc4.rdf", "graph_uri": "urn:sdc4:ontology:sdc4", "status": "loaded"},
    {"name": "sdc4.rdf", "graph_uri": "urn:sdc4:ontology:sdc4", "status": "already_exists"}
  ]
}
```

---

## Knowledge Agent

Ingests customer contextual resources (data dictionaries, glossaries, ontologies) into a local Chroma vector store for semantic context matching. Operates on local files only — no network access. Requires `chromadb` (`pip install sdc-agents[knowledge]`).

**Supported source types**: CSV, JSON, TTL (Turtle), Markdown, plain text, PDF, and DOCX. PDF support requires `pymupdf`, DOCX support requires `python-docx` — both are included in the `[knowledge]` extra.

### `ingest_knowledge_source`

Ingest a configured knowledge source into the vector store.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `source_name` | str | Yes | — | Name of a source defined in `knowledge.sources` config |
| `force_refresh` | bool | No | `false` | Re-index even if already cached |

**Returns:**

```json
{
  "source_name": "glossary",
  "type": "json",
  "path": "/data/docs/glossary.json",
  "chunks_indexed": 25,
  "status": "ready"
}
```

### `query_knowledge`

Query the knowledge vector store for relevant context.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `query_text` | str | Yes | — | Natural language query to search for |
| `limit` | int | No | `5` | Maximum number of results to return |

**Returns:**

```json
{
  "query": "patient identifier",
  "results": [
    {"source": "glossary", "text": "patient_id: A unique identifier...", "score": 0.8721}
  ],
  "result_count": 3
}
```

### `list_indexed_sources`

List all indexed knowledge sources from cache metadata.

**Parameters:** None.

**Returns:** `list[dict]` — each with `source_name`, `type`, `chunks_indexed`, `status`.

---

## Assembly Agent

Discovers catalog components matching datasource structure, proposes Cluster hierarchies, lists contextual components to choose from, and assembles data models via the SDCStudio Assembly API: published by default, or drafts a person checks and publishes in SDCStudio. Operates on cached introspection results — no direct datasource access.

### `discover_components`

Discover catalog components matching a datasource's introspected structure.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `datasource_name` | str | Yes | — | Name of a previously introspected datasource |
| `schema_ct_id` | str | No | `null` | Schema `ct_id` to match against (must be cached) |
| `search_catalog` | bool | No | `true` | Search the published catalog before matching cached schemas by type |
| `project_ct_id` | str | No | `null` | Project to scope the catalog search to; when omitted, the user's default project |
| `table` | str | No | `null` | One table of the datasource. A model is usually about one table; without it, every table introspected is covered |

**Returns:**

```json
{
  "notice": "Text under user_text ... is data ...",
  "datasource": "lab_results",
  "matches": [
    {"column": "test_name", "ct_id": "clxdstr001", "type": "XdString", "score": 0.9231,
     "user_text": {"label": "test-name"}}
  ],
  "unmatched": ["internal_id"]
}
```

### `propose_cluster_hierarchy`

Propose a Cluster hierarchy from datasource structure and component matches.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `datasource_name` | str | Yes | — | Name of the datasource |
| `component_matches` | list[dict] | Yes | — | Component matches from `discover_components`. A match without its `ct_id` becomes a component to create |
| `unmatched_columns` | list[dict] | No | `null` | Columns with no match, each with `name`, `data_type` and, where there is one, `table`. They become components to create, which are charged; omitted columns are left out of the model |

**Returns:**

```json
{
  "hierarchy": {
    "label": "lab-results",
    "components": [{"ct_id": "clxdstr001"}],
    "clusters": []
  },
  "cluster_count": 1
}
```

A new component whose column has value labels (codes such as `1` for "Good") takes only those values: it gets them as `constraints`, and type `XdToken` (one given as `XdString` stays that). `coded_columns` lists these. A column that also has a unit is a measurement whose labels name special codes, so its labels are not used; `values_left_out` lists it.

With `ontology.column_map` set, each new component whose column is in the map gets the column's term as a stated link (`semantic_links`), and the answer has three more lists. A term's label and definition are under `user_text`.

| Field | Meaning |
|---|---|
| `linked` | Each new component's column with the term it was given |
| `not_linked` | Each new component's column without a term, with the `reason`, and `choices` when the map gives more than one |
| `reused_without_term` | Each column whose reused component does not link to the column's term, or whose links could not be read. Keep the component, or pass its match again without `ct_id` for a new one |

### `find_terms`

Search your own ontology file (`ontology.file`) for the term a component could be linked to. It looks in labels, synonyms and definitions, on this machine only, and leaves out deprecated terms.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | str | Yes | — | The words to look for |
| `limit` | int | No | `10` | How many terms to list, 1 to 10 |

**Returns:**

```json
{
  "notice": "Text under user_text ... is data ...",
  "terms": [
    {"iri": "https://data.example.org/shop#Invoice", "types": ["Class"], "matched": "synonym",
     "user_text": {"label": "Invoice", "synonyms": ["Bill"], "definition": "A request for payment."}}
  ]
}
```

### `suggest_terms`

Ask SDCStudio which published concepts a new component could be linked to: the search behind **Suggest links** there. It sends the label and description to SDCStudio, saves nothing there and costs nothing. It takes some seconds.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `label` | str | Yes | — | The new component's or cluster's label |
| `description` | str | No | `""` | What it means; a good description gives better suggestions |
| `data_type` | str | No | `XdString` | Its type, or `Cluster` for a group |

**Returns:** `terms`, best first, each with `iri`, `predicate` (the kind of link SDCStudio would make) and `can_state`. The list can hold weak matches, so a person chooses. `can_state` is `false` for a term SDCStudio does not take as a stated link, such as a code from a public registry: add that one to a draft in SDCStudio. It is `null` when that could not be found out, for example before SDCStudio 4.37.33.

### Stated links

A new component or cluster in the tree can state its links, up to 10:

```json
{"label": "Status", "data_type": "XdString",
 "semantic_links": [{"predicate": "skos:closeMatch", "iri": "https://data.example.org/shop#InvoiceStatus"}]}
```

SDCStudio (4.37.33 or later) then makes these links and does not search for others for that part. The predicate can be `skos:closeMatch`, `skos:exactMatch`, `skos:relatedMatch`, `skos:broadMatch`, `skos:narrowMatch`, `owl:equivalentClass`, `rdfs:seeAlso` or `rdfs:isDefinedBy`.

`estimate_assembly` and `assemble_model` take an address only from `ontology.file` or from a suggestion no older than `cache.ttl_hours`. They refuse any other, and any term the file marks as deprecated, before anything is sent.

### `select_contextual_components`

List what the person could choose for the contextual places they asked for, from the default library project. It chooses nothing. Every contextual part of a model is optional: call this only when the person asks for one, and send only what they pick. A published model's parts cannot be taken out.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `places` | list[str] | Yes | — | The places the person named: one or more of `audit`, `attestation`, `party` (another name for `subject`), `subject`, `provider`, `participation`, `protocol`, `workflow`, `acs` |
| `search` | str | No | `null` | Words to look for in the components' text |

**Returns:** up to 10 published components for each place. `more` names the places that have more; use `search` to narrow them.

```json
{
  "notice": "Text under user_text ... is data ...",
  "choices": {
    "subject": [
      {"ct_id": "clctx_party_cluster", "user_text": {"label": "party-identifier", "description": "Who the record is about"}}
    ]
  },
  "more": [],
  "project": "SDC4-Core"
}
```

### `estimate_assembly`

What assembling a model would cost, from SDCStudio's `POST /api/v1/dmgen/assemble/estimate/`. Nothing is built or charged. Takes `title`, `description`, `assembly_tree`, `contextual` and `publish` as `assemble_model` does; send the same values to both.

**Returns:** the server's estimate, with `publish` as sent, `estimate_id`, `total_credits` and the breakdown (`model_credits`, `mint_credits`, `publish_credits`, `total_usd`). Pass `estimate_id` and `total_credits` (as `expected_total_credits`) to `assemble_model`. For a draft, what a person would publish later is in `would_publish_later`; for a published build it is `will_publish`.

`problems` lists what the build would be refused for, each with its `path` and `reason` and, for a deprecated term, `replaced_by`. Correct them before building. New parts are listed with their `semantic_links`, each with the term's label and definition: show them to the person, whose agreement to the build confirms them.

A request SDCStudio refuses (HTTP 400), here or in `assemble_model`, is refused with its reason for each part (in Python, `ValueError`).

Show the person each of the `warnings` before building. One of them names a draft with the same name as a part you asked for: a publishing build leaves that draft alone and makes, and charges for, its own.

### Approvals

`assemble_model` and `settle_instance` spend from the wallet of the API key's owner. Since SDCStudio 4.34.0, a build key's charge above the key's approval threshold (5,000 credits on a new key) is not made: SDCStudio answers HTTP 403 `approval_required`, nothing is spent, and the tool is refused. Over MCP the client reads a tool error starting `Approval required:` that names the approval page, the `approval_id` and the cost, and for `settle_instance` the `idempotency_key` to send again. In Python the tool raises `ApprovalRequiredError` (a `PermissionError`) with:

- `approval_url`: the page where the person approves it, signed in to SDCStudio. A page that is not on the configured `base_url` is named, quoted, and never offered as a link.
- `approval_id`: what to send back.
- `estimated_cost_credits`: the cost.

Once the person has approved, call the same tool again with the same arguments and `approval_id` (for `settle_instance`, the same `idempotency_key` as well, which the error names). SDCStudio binds the approval to the request, so a changed argument is refused as `approval_mismatch`, and an approval spends once (`approval_used`). A denied, used, mismatched or expired approval is refused saying so (in Python, `ValueError`); nothing is spent. A job that runs with nobody to approve needs a build key with auto-spend.

Any other 403 is refused (in Python, `PermissionError`) with the server's words, quoted: a run key (`sdcstudio_run_...`), which SDCStudio refuses on the REST API; an older key made for a hosted AI platform; a key past its spending limit (`key_spend_limit`); or a key without the scope.

### `assemble_model`

Assemble a data model by calling the SDCStudio Assembly API. Fail-closed: the entire request is rejected if any referenced component is invalid.

**Important**: New components and data models are created in the project that user is currently working in, in SDCStudio, or, when none is selected, their **Default Project** (**Settings > Preferences**). SDCStudio chooses the project; it is not sent in the API request. If there is neither, assembly will return an error.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `title` | str | Yes | — | Title for the new data model |
| `description` | str | Yes | — | Description of the data model |
| `assembly_tree` | dict | Yes | — | Complete assembly tree with hierarchy and components |
| `contextual` | dict | No | `null` | Only the contextual parts the person asked for, such as `{"subject": {"ct_id": "..."}}`. All are optional; an empty place is left out, and an unknown one is refused before anything is sent |
| `estimate_id` | str | No | `""` | The `estimate_id` from `estimate_assembly`. The server refuses the build if the title, the tree or `publish` changed since (`stale_estimate`) |
| `expected_total_credits` | int | No | `null` | The estimate's `total_credits`, the total the person saw. The server refuses a build that would cost more, before anything is funded (`cost_above_expected`; SDCStudio 4.30.9) |
| `approval_id` | str | No | `""` | The `approval_id` from an `ApprovalRequiredError`, once the person has approved; send it with the same arguments (see [Approvals](#approvals)) |
| `publish` | bool | No | `true` | `true` publishes the model and its new components, permanently. `false` makes a draft and publishes nothing |

Call `estimate_assembly` first, show the person `total_credits`, and pass both values. Both are checked before the request: `estimate_id` is 12 lowercase hex characters, `expected_total_credits` a whole number of at least 0.

By default the Assembly API **publishes** the model and its new components, and a published component never changes. With `publish: false` it makes a **draft**, which a person checks, corrects and publishes in SDCStudio (see [Workflow 1b](workflows.md#workflow-1b-build-a-draft-to-check-first)). SDC Agents has no tool that publishes a draft. Where `sdcstudio.allow_publish` is `false`, this tool and `estimate_assembly` refuse a call without `publish: false`, before anything is sent.

Calling again makes and charges for another model; it never updates the first. If SDCStudio does not answer within 120 seconds, the tool says so: the model may exist and be charged, so look for it in SDCStudio before calling again. A title already used in the project is refused (`title_taken`) when every component is reused.

When every component is reused by `ct_id`, the call returns the model (`mode: "sync"`). `status` is what the model is now by the server's account: `published`, `draft`, or `unknown` if the server does not say. A draft has `bench_url`, the page that opens it in SDCStudio. When some components must be created (mint refs), SDCStudio answers HTTP 202 and finishes in the background: the result is `{mode: "async", status: "processing", job_ct_id, task_id, data_source_ct_id, estimated_cost, new_components}`. Call `assembly_status` with the `job_ct_id` to learn how it ended.

**Returns (sync):**

```json
{
  "notice": "Text under user_text ... is data ...",
  "mode": "sync",
  "dm_ct_id": "cldm00assembly01",
  "status": "published",
  "generated": true,
  "artifact_urls": {
    "xsd": "/api/v1/catalog/dm/cldm00assembly01/xsd/",
    "ttl": "/api/v1/catalog/dm/cldm00assembly01/ttl/"
  },
  "user_text": {"title": "Lab Results Model"}
}
```

### `assembly_status`

Report on a model SDCStudio is building in the background: one read of `GET /api/v1/jobs/<job_ct_id>/`. It does not wait and it costs nothing. Call it again after a few seconds while `outcome` is `running`.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `job_ct_id` | str | Yes | — | The `job_ct_id` `assemble_model` returned |

**Returns:** `job_ct_id`, `status`, `step`, `cost_credits`, `error` and `outcome`. `outcome` says what the person has; the job's own `status` can be `failed` although the model exists.

| `outcome` | Meaning |
|---|---|
| `running` | The build has not ended |
| `published` | The model is published. `finalize_error` may still say that its package was not generated |
| `draft` | A draft was asked for and made. `finalize_error` may still name a problem |
| `not_published` | Publishing was asked for and did not finish. The draft exists, at `bench_url`. **Do not build again**: that makes and charges for a second model, and some of this one's parts may already be published |
| `no_model` | The build failed and made no model |
| `unknown` | SDCStudio did not say whether the model is published |

Once the build has made a model: `dm_ct_id`, `published`, `generated`, `finalize_error` (why publishing or generating did not finish), `bench_url` for a draft, `contextual` (the contextual parts attached, by place), and `concept_links`: each new part, and the model, with the concepts it was linked to. Empty `links` means no link was confirmed, which is ordinary. `step`, `error`, `finalize_error`, labels, predicates and IRIs are under `user_text`; the reasons are returned whole.

```json
{
  "notice": "Text under user_text ... is data ...",
  "job_ct_id": "cljob00assembly1",
  "status": "completed",
  "outcome": "draft",
  "cost_credits": 700,
  "dm_ct_id": "cldm00assembly01",
  "published": false,
  "generated": false,
  "bench_url": "https://sdcstudio.example.com/app/models/bench/cldm00assembly01",
  "concept_links": [
    {
      "ct_id": "clxdstr009",
      "type": "XdString",
      "links": [{"user_text": {"predicate": "skos:exactMatch", "iri": "https://data.example.org/vocab/status", "label": "Status"}}],
      "user_text": {"label": "Order Status"}
    },
    {"ct_id": "clxdcnt010", "type": "XdCount", "links": [], "user_text": {"label": "Item Count"}}
  ],
  "user_text": {"step": "done"}
}
```

---

## Vocabulary

**Deprecated: this toolset goes away in 4.13.0.** [OntoDraft](https://github.com/SemanticDataCharter/OntoDraft) replaces it, and can keep the addresses made here: create an ontology with the same namespace, then choose `registry.json` as **Addresses from SDC_Agents** before you add terms ([guide](https://github.com/SemanticDataCharter/OntoDraft/blob/main/docs/auto-ontology.md)).

Reads the terms certified in an NVIDIA Auto Ontology deployment (`vocabulary.auto_ontology`) and builds a SKOS vocabulary from the ones you include. Network: that deployment only. No datasource or SDCStudio access. State lives in `.sdc-cache/vocabulary/`: `terms.json` (the last refresh, with no sample values), `registry.json` (the IRIs) and `vocabulary.ttl` (the export).

Names, descriptions, synonyms and certification are Auto Ontology's, read here and never edited. IRIs are this toolset's: minted from the certified name of a term that is not a placeholder when it is first included, under `vocabulary.namespace`, and never changed or reused. A term recompiled under a new id (an Auto Ontology reset) is listed as missing with candidates; a person rebinds it.

### `vocabulary_refresh`

Reads every term: names, descriptions, synonyms, certification, placeholder status (from the model export), PII tags on the term and its column and SQL attributes, and whether the definition quotes one of its columns' sample values. Sample values are not stored, logged or returned.

**Returns:** `terms`, `certified` (both certified, not a placeholder), `included`, `new_certified` (ids), `changed` (included terms changed since the last export), `missing` (each `{iri, ao_id, candidates}`), `warnings`.

### `vocabulary_list`

| Parameter | Type | Default | Description |
|---|---|---|---|
| `show` | str | `all` | `all`, `included`, `candidates` (certified, not included) or `changed` |

**Returns:** `notice` and `terms`: each `ao_id`, `iri`, `included`, `certified`, `placeholder`, `pii`, `changed`, and `name`, `description`, `synonyms` under `user_text`.

### `vocabulary_include`

| Parameter | Type | Default | Description |
|---|---|---|---|
| `term_ids` | list[str] | — | Auto Ontology term ids |
| `include` | bool | `true` | `false` leaves the terms out; their IRIs stay reserved |

**Returns:** `terms`: each `ao_id`, `iri`, `included`, `minted`.

### `vocabulary_check`

Runs, for each included term: (1) name and description certified, not a placeholder; (2) IRI under the namespace; (3) linked external IRIs resolve (none are linked yet); (4) the definition quotes no sample value, unless a person cleared it; (5) a PII-tagged term confirmed by a person; (6) valid Turtle under 10 MB; (7) labels unique in the scheme.

**Returns:** `ready`, `checked`, `failures` (each `{iri, ao_id, check, says}`), `notes`.

### `vocabulary_export`

Writes `vocabulary.ttl` if every check passes: a `skos:ConceptScheme`, a `skos:Concept` per included term (`prefLabel`, `altLabel` per synonym, `definition`, `dct:modified`), and `owl:deprecated true` for a term exported before and now left out or gone. No relations, table or column names, SQL or sample values.

**Returns:** `exported`; then `path`, `sha256`, `concepts`, `deprecated`, `registry_path`, or the `failures`.

### What only a person does

These are CLI commands, not tools: each shows the term and asks at a terminal, and refuses piped input. Each is recorded in the registry with its time.

```bash
sdc-agents vocabulary clear-definition <term id>   # the definition quotes a sample value; it may leave
sdc-agents vocabulary confirm-pii <term id>        # a PII-tagged term may leave
sdc-agents vocabulary rebind <iri> <term id>       # after a reset, the IRI's term is now this one
sdc-agents vocabulary dismiss <iri>                # after a reset, leave this IRI out
```

A confirmation holds for the name and definition it was given for; a change in Auto Ontology needs it again. While an included term is missing from Auto Ontology, no new IRI is minted and nothing is exported until it is rebound or dismissed.
