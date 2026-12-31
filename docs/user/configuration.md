# Configuration Reference

SDC Agents uses a single YAML configuration file. For a quick overview, see the [README configuration section](../../README.md#configuration).

---

## Full Annotated Example

```yaml
# SDCStudio API connection
sdcstudio:
  base_url: "https://sdcstudio.example.com"   # Required. SDCStudio base URL (catalog, assembly, settlement).
  api_key: "${SDC_API_KEY}"                    # Optional. A build key, for assembly, settlement, wallet, and Modeler-scoped catalog results.
  default_library_project: "SDC4-Core"         # Optional. Default project for contextual components.

# Local cache settings
cache:
  root: ".sdc-cache"    # Cache directory path (default: .sdc-cache)
  ttl_hours: 24          # Cache TTL in hours (default: 24). Schemas are immutable — TTL applies to introspections.

# Audit logging
audit:
  path: ".sdc-cache/audit.jsonl"   # Audit log file path
  log_level: "standard"            # "standard" summarizes outputs; "verbose" logs full payloads

# Datasources — named datasource definitions
datasources:
  lab_db:
    type: "sql"
    connection_string: "${LAB_DB_CONNECTION}"   # SQLAlchemy async connection string
  patient_csv:
    type: "csv"
    path: "/data/exports/patients.csv"          # Absolute or relative file path
  records_json:
    type: "json"
    path: "/data/exports/records.json"
    jsonpath: "$.results[*]"                    # Optional JSONPath to extract records
  clinical_db:
    type: "mongodb"
    connection_string: "${MONGO_CONNECTION}"     # MongoDB connection URI
    database: "clinical"                        # MongoDB database name
    collection: "lab_results"                   # MongoDB collection name

  # BigQuery — dedicated type (no async SQLAlchemy support); uses ADC for auth
  analytics_bq:
    type: "bigquery"
    project: "my-gcp-project"                    # GCP project ID
    dataset: "clinical_data"                      # BigQuery dataset name

  # Cloud data platforms — use type: sql with the platform's SQLAlchemy driver

# Knowledge sources — customer contextual resources (pip install sdc-agents[knowledge])
knowledge:
  vector_store: "chroma"
  vector_store_path: ".sdc-cache/knowledge/"
  sources:
    data_dictionary:
      type: "markdown"
      path: "/data/docs/data_dictionary.md"
    glossary:
      type: "json"
      path: "/data/docs/glossary.json"
  snowflake_warehouse:
    type: "sql"
    connection_string: "snowflake://${SNOWFLAKE_USER}:${SNOWFLAKE_PASSWORD}@${SNOWFLAKE_ACCOUNT}/${SNOWFLAKE_DATABASE}/${SNOWFLAKE_SCHEMA}?warehouse=${SNOWFLAKE_WAREHOUSE}"
  databricks_warehouse:
    type: "sql"
    connection_string: "databricks://token:${DATABRICKS_TOKEN}@${DATABRICKS_HOST}:443/${DATABRICKS_CATALOG}.${DATABRICKS_SCHEMA}?http_path=${DATABRICKS_HTTP_PATH}"

# Output settings
output:
  directory: "./output"    # Directory for generated XML instances and packages
  formats:
    - "xml"                # Output formats list

# Destinations — a development triplestore for bootstrap_triplestore.
# list_destinations checks every entry; bootstrap_triplestore loads only fuseki or graphdb.
# 4.9.0 removed the package tools that delivered to neo4j, rest_api and filesystem.
destinations:
  triplestore:
    type: "fuseki"
    endpoint: "${FUSEKI_URL}"               # SPARQL Graph Store Protocol endpoint
    auth: "${FUSEKI_AUTH}"                  # Authorization header value
    upload_method: "named_graph"            # Upload method (default: named_graph)
    graph_uri_from: "manifest"              # Graph URI source (default: manifest)
  graph_database:
    type: "neo4j"
    endpoint: "${NEO4J_URL}"               # Neo4j HTTP transactional endpoint
    auth: "${NEO4J_AUTH}"
    database: "sdc4"                       # Neo4j database name
  document_store:
    type: "rest_api"
    endpoint: "${DATA_API_URL}"
    method: "POST"                          # HTTP method: POST or PUT
    headers:                                # Custom request headers
      Authorization: "Bearer ${DATA_API_TOKEN}"
      Content-Type: "application/json"
  archive:
    type: "filesystem"
    path: "./archive/{ct_id}/{instance_id}/"   # Path pattern with {ct_id}, {instance_id} substitution
    create_directories: true                    # Create directories if missing (default: false)
```

---

## Section Reference

### `sdcstudio`

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `base_url` | str | Yes | `https://sdcstudio.example.com` | SDCStudio base URL: Catalog API, Assembly API, Verifiable Settlement Layer |
| `api_key` | str | No | `null` | SDCStudio API key: a build key (`sdcstudio_build_...`) from Settings, API Keys; a run key is refused on the REST API. An older `sdcs_` key made for your own tools works too. Needed by the Assembly Agent, by `settle_instance` and `catalog_check_wallet`; optional for the catalog (scopes results to the Modeler's project). |
| `billing` | bool | No | `true` | `false` for an SDCStudio that does not bill: `catalog_check_wallet` makes no call, and the servers say no credits are spent |
| `allow_publish` | bool | No | `true` | `false` allows drafts only: `estimate_assembly` and `assemble_model` refuse a call without `publish: false`, before anything is sent. It limits SDC Agents, not the API key: the same key can still publish elsewhere |
| `default_library_project` | str | No | `null` | Default project for contextual component discovery (Assembly Agent) |

### `cache`

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `root` | str | No | `.sdc-cache` | Root directory for all cached data |
| `ttl_hours` | int | No | `24` | Cache time-to-live in hours |

### `audit`

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `path` | str | No | `.sdc-cache/audit.jsonl` | Path to the append-only JSONL audit log |
| `log_level` | str | No | `standard` | `standard` summarizes outputs; `verbose` logs full payloads |

### `knowledge`

Knowledge index settings for the Knowledge Agent. Requires `chromadb` (`pip install sdc-agents[knowledge]`).

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `vector_store` | str | No | `chroma` | Vector store backend (currently only `chroma`) |
| `vector_store_path` | str | No | `.sdc-cache/knowledge/` | Path for Chroma persistent storage |
| `sources` | dict | No | `{}` | Named knowledge source definitions |

Each source entry:

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `type` | str | Yes | — | Source type: `csv`, `json`, `ttl`, `markdown`, `txt`, `pdf`, or `docx` |
| `path` | str | Yes | — | File path to the knowledge source |

**Example:**

```yaml
knowledge:
  vector_store: "chroma"
  vector_store_path: ".sdc-cache/knowledge/"
  sources:
    data_dictionary:
      type: "markdown"
      path: "/data/docs/data_dictionary.md"
    glossary:
      type: "json"
      path: "/data/docs/glossary.json"
    domain_ontology:
      type: "ttl"
      path: "/data/ontologies/domain.ttl"
```

### `ontology`

Your own ontology, for the links of new components (see [Workflow 1c](workflows.md#workflow-1c-link-new-components-to-your-own-ontology)). Only the Assembly toolset reads the files. It never changes them, and never sends them to SDCStudio, which gets only the address of a term, on the component it is put on. When a column's term is unclear, your assistant is shown the database and schema names it could be in.

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `file` | str | For `find_terms` and the column map | `null` | The ontology, Turtle (`.ttl`) or N-Triples (`.nt`), up to 10 MB. Attach the same ontology to the project in SDCStudio, which refuses a link to a term it does not hold |
| `column_map` | str | No | `null` | The CSV file from OntoDraft that says which term each database column means. It names your databases, schemas and tables, so keep it out of shared folders. Needs `file` |
| `sources` | dict | No | `{}` | By datasource name, the `database` and `schema` it is in the column map. Needed only when two of them have a table and column of the same name with different terms |

```yaml
ontology:
  file: "./shop.ttl"
  column_map: "./shop-columns.csv"
  sources:
    warehouse:
      database: "shop"
      schema: "public"
```

A changed file is read again at the next call; there is no need to restart the server.

### `vocabulary`

**Deprecated: goes away in 4.13.0.** [OntoDraft](https://github.com/SemanticDataCharter/OntoDraft) replaces it. The Vocabulary toolset: which NVIDIA Auto Ontology deployment it reads, and the namespace its IRIs are minted under.

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `auto_ontology.base_url` | str | For the toolset | — | The Auto Ontology deployment's web address; the API is under `/api` |
| `auto_ontology.api_key` | str | For the toolset | — | An Auto Ontology API token (`auto_ontology_...`, made under the user menu, API Tokens), sent as `x-api-key`. Its owner needs catalog read, and model export to tell placeholder terms apart |
| `auto_ontology.timeout_seconds` | float | No | `30` | Per request |
| `namespace` | str | To include terms | `null` | An absolute `http(s)` IRI you control, ending in `/` or `#`, not under `semanticdatacharter.com` or `axius-sdc.com`. Fixed once an IRI is minted |
| `language` | str | No | `en` | Language tag of labels and definitions |
| `title` | str | No | `Vocabulary` | The concept scheme's title |

```yaml
vocabulary:
  auto_ontology:
    base_url: "http://localhost:3000"
    api_key: "${AUTO_ONTOLOGY_TOKEN}"
  namespace: "https://data.example.org/vocab/"
```

### `model` and `runner`

The optional runner, `sdc-agents run`, for a site with no MCP client. No toolset reads these. Tool results, sample values from introspection among them, go to the model endpoint: use one you trust with that data.

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `model.base_url` | str | For the runner | — | An OpenAI-compatible endpoint; the runner posts to `<base_url>/chat/completions` (Ollama `http://localhost:11434/v1`, vLLM, NVIDIA NIM, LM Studio, a hosted provider) |
| `model.name` | str | For the runner | — | The model name the endpoint knows |
| `model.api_key` | str | No | `null` | Sent as a Bearer token; optional for local servers |
| `model.timeout_seconds` | float | No | `300` | Per model call |
| `model.temperature` | float | No | `null` | Sent when set |
| `runner.toolsets` | list | No | `[catalog, introspect, mapping, assembly, validation]` | The servers the runner starts |
| `runner.max_steps` | int | No | `30` | Model calls per request before the runner stops |
| `runner.confirm_spend` | bool | No | `true` | Ask at the terminal before `assemble_model` (the question says whether it publishes or makes a draft) or `settle_instance`, billed or not; with no terminal the call is refused |

Keys of removed features still load and are ignored: `vertex_ai_search` (removed in 4.10.0) and `sdcstudio.toolbox_url` (4.9.0).

### `datasources`

A named dictionary. Each entry defines a datasource the Introspect Agent can read.

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `type` | str | Yes | — | Datasource type: `sql`, `csv`, `json`, `mongodb`, or `bigquery` |
| `connection_string` | str | No | `null` | SQLAlchemy async URI (for `sql`) or MongoDB URI (for `mongodb`) |
| `path` | str | No | `null` | File path (for `csv` or `json` types) |
| `jsonpath` | str | No | `null` | JSONPath expression to extract records from JSON files |
| `database` | str | No | `null` | MongoDB database name |
| `collection` | str | No | `null` | MongoDB collection name |
| `project` | str | No | `null` | GCP project ID (for `bigquery` type) |
| `dataset` | str | No | `null` | BigQuery dataset name |
| `query_timeout_seconds` | int | No | `30` | SQL statement timeout (PostgreSQL, MySQL) |
| `read_only_role` | bool | No | `false` | SQL only. States that the connection's role can only read. Required for dialects with no session read-only setting (SQL Server, Snowflake, Databricks and others) |

**Required fields by type:**

| Type | Required Fields |
|---|---|
| `sql` | `connection_string` |
| `csv` | `path` |
| `json` | `path` |
| `mongodb` | `connection_string`, `database`, `collection` |
| `bigquery` | `project` |

### `output`

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `directory` | str | No | `./output` | Directory for generated sample XML records, recovered files and settlement receipts |
| `formats` | list[str] | No | `["xml"]` | Output format list |

### `destinations`

A named dictionary of targets for the Distribution Agent. `bootstrap_triplestore` uses the first `fuseki` or `graphdb` entry, typically a development triplestore; `list_destinations` checks every entry. The `neo4j`, `rest_api` and `filesystem` types, and `graph_uri_from`, were used by the package tools that 4.9.0 removed; such entries still load, and `list_destinations` still checks them.

**Common fields:**

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `type` | str | Yes | — | Destination type: `fuseki`, `graphdb`, `neo4j`, `rest_api`, or `filesystem` |
| `endpoint` | str | No | `null` | HTTP endpoint URL (all types except `filesystem`) |
| `auth` | str | No | `null` | Authorization header value |

**Type-specific fields:**

| Type | Field | Default | Description |
|---|---|---|---|
| `fuseki` / `graphdb` | `upload_method` | `named_graph` | Upload method for SPARQL Graph Store Protocol |
| `fuseki` / `graphdb` | `graph_uri_from` | `manifest` | Source of graph URI |
| `neo4j` | `database` | `null` | Neo4j database name |
| `rest_api` | `method` | `null` | HTTP method (`POST` or `PUT`) |
| `rest_api` | `headers` | `null` | Custom request headers (dict) |
| `filesystem` | `path` | `null` | Path pattern. Supports `{ct_id}` and `{instance_id}` substitution. |
| `filesystem` | `create_directories` | `false` | Create parent directories if they don't exist |

---

## Environment Variable Substitution

Use `${VAR_NAME}` syntax anywhere in the YAML file:

```yaml
sdcstudio:
  api_key: "${SDC_API_KEY}"
datasources:
  my_db:
    type: sql
    connection_string: "${DB_CONNECTION}"
```

**Behavior:** Fail-closed. If a referenced environment variable is not set, configuration loading raises a `KeyError` immediately. No silent fallback to empty strings.

---

## Minimal Examples

### CSV-only (no network destinations)

```yaml
sdcstudio:
  base_url: "https://sdcstudio.example.com"

datasources:
  my_csv:
    type: csv
    path: "./data/records.csv"
```

This is enough to run the Introspect Agent (CSV introspection), Mapping Agent (suggestions from cached schemas), and Generator Agent (XML output to `./output/`).

### Model Design with Sample Testing

```yaml
sdcstudio:
  base_url: "https://sdcstudio.example.com"
  api_key: "${SDC_API_KEY}"

datasources:
  lab_results:            # introspected for model design
    type: sql
    connection_string: "${LAB_DB_URL}"
  lab_sample:             # a few exported rows, for sample records
    type: csv
    path: "./data/lab_sample.csv"

output:
  directory: "./output"

destinations:
  dev_triplestore:
    type: fuseki
    endpoint: "http://localhost:3030/sdc4/data"
```

This enables Catalog discovery, Introspect from SQL and CSV, Mapping, sample-record Generation (from the CSV; the generator does not read SQL), local Validation (settlement uses the API key), and a development triplestore for `bootstrap_triplestore`. Add `knowledge:` and `sdcstudio.default_library_project` to enable the Knowledge and Assembly agents.

---

## Cloud Data Platforms

The `sql` datasource type uses SQLAlchemy, so any platform with a SQLAlchemy-compatible driver works with `introspect_sql` out of the box. Install the driver, set the connection string, and the Introspect Agent can read your data.

### BigQuery

BigQuery uses a dedicated `bigquery` datasource type (not `sql`) because `sqlalchemy-bigquery` does not support async engines. Authentication uses [Application Default Credentials (ADC)](https://cloud.google.com/docs/authentication/application-default-credentials).

```bash
pip install sdc-agents[bigquery]
```

```yaml
datasources:
  analytics_bq:
    type: "bigquery"
    project: "my-gcp-project"
    dataset: "clinical_data"
```

Set up ADC for authentication:

```bash
gcloud auth application-default login
# or set GOOGLE_APPLICATION_CREDENTIALS to a service account key file
```

### Snowflake

```bash
pip install snowflake-sqlalchemy
```

```yaml
datasources:
  snowflake_warehouse:
    type: sql
    connection_string: "snowflake://${SNOWFLAKE_USER}:${SNOWFLAKE_PASSWORD}@${SNOWFLAKE_ACCOUNT}/${SNOWFLAKE_DATABASE}/${SNOWFLAKE_SCHEMA}?warehouse=${SNOWFLAKE_WAREHOUSE}"
```

**Connection string format:** `snowflake://<user>:<password>@<account>/<database>/<schema>?warehouse=<warehouse>`

Set the environment variables:

```bash
export SNOWFLAKE_USER="my_user"
export SNOWFLAKE_PASSWORD="my_password"
export SNOWFLAKE_ACCOUNT="xy12345.us-east-1"    # Account identifier
export SNOWFLAKE_DATABASE="ANALYTICS"
export SNOWFLAKE_SCHEMA="PUBLIC"
export SNOWFLAKE_WAREHOUSE="COMPUTE_WH"
```

### Databricks

```bash
pip install databricks-sql-connector sqlalchemy-databricks
```

```yaml
datasources:
  databricks_warehouse:
    type: sql
    connection_string: "databricks://token:${DATABRICKS_TOKEN}@${DATABRICKS_HOST}:443/${DATABRICKS_CATALOG}.${DATABRICKS_SCHEMA}?http_path=${DATABRICKS_HTTP_PATH}"
```

**Connection string format:** `databricks://token:<token>@<host>:443/<catalog>.<schema>?http_path=<http_path>`

Set the environment variables:

```bash
export DATABRICKS_TOKEN="dapi..."                              # Personal access token
export DATABRICKS_HOST="adb-1234567890.12.azuredatabricks.net" # Workspace URL (no https://)
export DATABRICKS_CATALOG="main"
export DATABRICKS_SCHEMA="default"
export DATABRICKS_HTTP_PATH="/sql/1.0/warehouses/abc123"       # SQL warehouse HTTP path
```

### Driver Reference

| Platform | Driver Package | Connection Prefix |
|---|---|---|
| PostgreSQL | `asyncpg` (included) | `postgresql+asyncpg://` |
| MySQL | `aiomysql` | `mysql+aiomysql://` |
| SQL Server | `aioodbc` | `mssql+aioodbc://` |
| SQLite | `aiosqlite` (included) | `sqlite+aiosqlite://` |
| Snowflake | `snowflake-sqlalchemy` | `snowflake://` |
| Databricks | `databricks-sql-connector`, `sqlalchemy-databricks` | `databricks://` |

Every platform gets the statement check: one `SELECT` only. SQLite, PostgreSQL, MySQL and MariaDB also get a read-only connection. SQL Server, Snowflake, Databricks and other dialects have no session read-only setting, so they are refused unless the datasource sets `read_only_role: true`. That setting is your statement that the connection's role can only read; make sure it's true. Use a read-only role on every platform anyway.

---

## Config File Location

By default, `sdc-agents` looks for `sdc-agents.yaml` in the current directory. Override with:

```bash
# CLI flag
sdc-agents --config /path/to/config.yaml info

# Environment variable
export SDC_AGENTS_CONFIG=/path/to/config.yaml
sdc-agents info
```

To validate your config before running agents:

```bash
sdc-agents validate-config
```
