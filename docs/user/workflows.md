# Common Workflows

Step-by-step guides for the most common SDC Agents operations. SDC Agents are **design-time** tools: Workflow 1, building a model, is the primary use. They are not an operational ingest path; in production, data reaches Governed Data Records through the app stack or Supabase kit SDCStudio generates from a published model (see the [README](../../README.md#what-is-sdc-agents)).

The snippets call toolset methods directly to show the data flow; in practice an MCP client (or `sdc-agents run`) calls the same tools.

---

## Workflow 1: Build a Model from a Datasource

Introspect a customer datasource, find reusable published components, and assemble and publish a data model in SDCStudio.

**Prerequisites:** a datasource configured in `sdc-agents.yaml`; `sdcstudio.api_key` set (the Assembly API needs token auth); and a project for the Assembly API to create new components and the data model in: the project that user is currently working in, in SDCStudio, or, when none is selected, their **Default Project** (**Settings > Preferences**). `select_contextual_components` also needs `sdcstudio.default_library_project`.

### Step 1: Introspect the datasource

```python
structure = await introspect.introspect_csv(datasource_name="patient_csv")
# or introspect_sql_schema / introspect_json / introspect_mongodb / introspect_bigquery
# Returns columns with inferred types; the cached copy in
# .sdc-cache/introspections/patient_csv.json holds structure only.
```

### Step 2 (optional): Index customer context

```python
await knowledge.ingest_knowledge_source(source_name="data_dictionary")
hits = await knowledge.query_knowledge(query_text="what does result_flag mean?")
```

Knowledge results inform naming and component choices in the conversation; no tool passes them into assembly automatically.

### Step 3: Discover reusable components

```python
found = await assembly.discover_components(datasource_name="patient_csv")
# {"datasource": "patient_csv", "matches": [{"column", "ct_id", "label", "type", "score"}, ...],
#  "unmatched": [{"name", "data_type", ...}, ...], "catalog_matches": 7}
```

Searches the published catalog first (scoped to the user's default project unless you pass `project_ct_id`), then matches against cached schemas by type. To rank the components of one specific published model instead, cache it with `catalog_get_schema` and use `mapping_suggest`.

### Step 4: Propose a Cluster hierarchy

```python
proposal = await assembly.propose_cluster_hierarchy(
    datasource_name="patient_csv",
    component_matches=found["matches"],
    unmatched_columns=found["unmatched"],   # omit to leave them out
)
# {"hierarchy": {...}, "cluster_count": 3, "new_component_count": 2, "reuse_component_count": 7}
```

Matched columns become reuse refs (`{"ct_id": ...}`); unmatched columns become refs for components SDCStudio will create (`{"label", "data_type"}`), which are charged. Review and edit the hierarchy before assembling.

### Step 5: Assemble and publish

```python
request = dict(
    title="Patient Lab Results",
    description="Lab results from the patient export",
    assembly_tree=proposal["hierarchy"],
)
estimate = await assembly.estimate_assembly(**request)
# Show the person estimate["total_credits"]; assemble only once they agree.
model = await assembly.assemble_model(
    **request,
    estimate_id=estimate["estimate_id"],
    expected_total_credits=estimate["total_credits"],
)
```

A model's contextual parts (subject, provider, audit and so on) are all optional, and the build above has none. If the person asks for one, list the choices for that place, let them pick, and send only what they picked, to both calls:

```python
found = await assembly.select_contextual_components(["subject"])
# {"choices": {"subject": [{"ct_id": ..., "user_text": {"label": ..., "description": ...}}, ...]}, "more": [], ...}
request["contextual"] = {"subject": {"ct_id": "<the one they chose>"}}
```

Show the person each of the estimate's `warnings` too. If the title, the tree or the publish choice changed since the estimate, or the build would cost more than `total_credits`, SDCStudio refuses it before anything is funded and `assemble_model` raises `ValueError` saying to estimate again.

SDCStudio **publishes** the model, permanently; to check it first, see [Workflow 1b](#workflow-1b-build-a-draft-to-check-first). With only reused components the call returns it at once: `{"notice": ..., "mode": "sync", "status": "published", "dm_ct_id": ..., "artifact_urls": {...}, "user_text": {"title": ...}}`. When components must be created, SDCStudio answers HTTP 202 and finishes in the background: `{"mode": "async", "status": "processing", "job_ct_id": ..., "estimated_cost": ...}`; `assembly_status(job_ct_id)` says how it ended (see the [tool reference](tool-reference.md#assembly_status)). An insufficient wallet raises `InsufficientFundsError`.

---

## Workflow 1b: Build a Draft to Check First

A component's concept links, limits and unit are fixed when it is published: after that, a correction is a new component. Build a draft when someone should check them first, for example when the project has your own ontology attached and you want to see which of its concepts each part was linked to.

**Prerequisites:** as in Workflow 1, with SDCStudio 4.37.21 or later (4.37.25 to change the model's own links on its page). For a draft-only installation, set `sdcstudio.allow_publish: false`; both Assembly tools then refuse to publish.

### Step 1: Estimate and build, with `publish=False` in both

```python
import asyncio

estimate = await assembly.estimate_assembly(**request, publish=False)
# Show the person estimate["total_credits"] and each of the warnings.
build = await assembly.assemble_model(
    **request,
    estimate_id=estimate["estimate_id"],
    expected_total_credits=estimate["total_credits"],
    publish=False,
)
```

SDCStudio refuses the build if the estimate was made for the other choice.

### Step 2: See how it ended

```python
model = build  # every component was reused: the draft is here already
if build["mode"] == "async":
    model = await assembly.assembly_status(build["job_ct_id"])
    while model["outcome"] == "running":
        await asyncio.sleep(5)
        model = await assembly.assembly_status(build["job_ct_id"])
print(model["bench_url"])
for part in model.get("concept_links", []):
    print(part["user_text"]["label"], [link["user_text"]["iri"] for link in part["links"]])
```

`outcome` is `draft` when it worked; the [tool reference](tool-reference.md#assembly_status) lists the others. A part with no links is one where no link was confirmed.

### Step 3: Check, correct and publish in SDCStudio

A person does this; SDC Agents has no tool that publishes.

1. Open `bench_url`. The Bench shows the structure, and takes names, requirements, units and ranges.
2. Correct concept links and limits in each component's own form. The model has concept links of its own: check them on the model's page, under **Edit**. **Suggest links** is in each form, and editing a draft is free.
3. Publish from the bottom up: each new component (a new unit is published with its component, free), then each cluster, then the model. Then choose **Generate** for the package. The project's owner and admins can publish.

A large draft takes many separate publishes, one for each new part, so build a draft when you mean to check it.

**Cost.** The draft's estimate leaves out publishing, which is charged as each part is published. In the end a draft costs 100 credits more than a one-step build, because the model's root cluster is then published on its own.

**Correct the draft; do not build it again.** Another build makes and charges for another model. A second draft may also reuse the first one's new components, so a correction in one shows in the other. A publishing build leaves draft components alone and makes its own.

---

## Workflow 1c: Link New Components to Your Own Ontology

When your organization has an ontology of its own, each new component can be linked to the term that says what it means. The database's structure still comes from Introspect; the terms come from OntoDraft.

**Prerequisites:** as in Workflow 1, with SDCStudio 4.37.33 or later.

### Step 1: Set up the ontology once

1. In [OntoDraft](https://github.com/SemanticDataCharter/OntoDraft), make the ontology and export it as Turtle. If its terms came from NVIDIA Auto Ontology, download the column map too.
2. In SDCStudio, upload the Turtle file and attach the ontology to your project.
3. Name both files in the configuration:

```yaml
ontology:
  file: "./shop.ttl"
  column_map: "./shop-columns.csv"
```

When you change the ontology, export both files again and replace the one in SDCStudio too.

### Step 2: Propose one table at a time

```python
found = await assembly.discover_components("warehouse", table="invoices")
proposal = await assembly.propose_cluster_hierarchy(
    "warehouse", found["matches"], unmatched_columns=found["unmatched"]
)
for row in proposal["linked"]:
    print(row["column"], row["iri"], row["user_text"]["label"])
```

Look at `not_linked` and `reused_without_term` as well. A reused component keeps the links it was published with. To have your term instead, pass its match again without `ct_id`: that makes, and charges for, a new component.

### Step 3: Find terms for the rest

```python
own = await assembly.find_terms("invoice")
published = await assembly.suggest_terms("Invoice", "A request for payment", "Cluster")
```

Show the person what was found, and put the one they choose on the part:

```python
proposal["hierarchy"]["semantic_links"] = [
    {"predicate": "skos:closeMatch", "iri": own["terms"][0]["iri"]}
]
```

A part with no stated link is linked by SDCStudio's own search, as before.

### Step 4: Estimate, confirm and build

Go on as in Workflow 1 or [1b](#workflow-1b-build-a-draft-to-check-first). The estimate lists each new part's links with the term's label and definition. Show them to the person: publishing makes them permanent. If the estimate has `problems`, correct those first.

---

## Workflow 2: Test a Published Model with Sample Records

Generate a few XML records from sample rows and validate them against the published schema, to check that a model fits the data.

**Prerequisites:** a published model, and a **CSV or JSON** datasource holding sample rows. The generator does not read SQL, MongoDB or BigQuery, and it re-reads the whole file for every record, so keep the sample small.

### Step 1: Cache the model and its skeleton

```python
schema = await catalog.catalog_get_schema(ct_id="abc123")
skeleton = await catalog.catalog_download_skeleton(ct_id="abc123")
```

The schema is cached at `.sdc-cache/schemas/dm-abc123.json` and the skeleton at `.sdc-cache/skeletons/dm-abc123.xml`.

### Step 2: Map columns to the model's components

```python
for col in structure["columns"]:
    suggestions = await mapping.mapping_suggest(
        column_name=col["name"],
        column_type=col["inferred_type"],
        schema_ct_id="abc123",
    )

await mapping.mapping_confirm(
    mapping_name="patient_mapping",
    schema_ct_id="abc123",
    datasource="patient_csv",
    mappings=[
        {"column_name": "patient_id", "component_ct_id": "comp_1", "component_type": "XdString"},
        {"column_name": "result_value", "component_ct_id": "comp_2", "component_type": "XdQuantity"},
    ],
)
```

### Step 3: Generate sample records

```python
preview = await generator.generate_preview(mapping_name="patient_mapping", row_index=0)
batch = await generator.generate_batch(mapping_name="patient_mapping", limit=10)
# {"count": 10, "files": ["./output/abc123_0.xml", ...], "errors": []}
```

### Step 4: Validate them

```python
results = await validation.validate_batch()                 # strict
results = await validation.validate_batch(mode="recover")   # also writes *.recovered.xml
# {"count": 10, "failed": 0, "results": [...]}
```

Validation is local with `sdcvalidator` against the model's published XSD (fetched once from the public catalog) and costs nothing. Errors point at fields whose components or mappings need another look.

---

## Workflow 3: Audit and Troubleshooting

### Validate your configuration

```bash
sdc-agents validate-config
# Output: Config OK: sdc-agents.yaml

# Or with a specific config path
sdc-agents validate-config --config /path/to/config.yaml
```

If validation fails, the error message identifies the problem:

```
Error: missing environment variable: 'SDC_API_KEY'
Error: config validation failed:
  1 validation error for SDCAgentsConfig
  datasources -> my_db -> type
    Input should be 'sql', 'csv', 'json' or 'mongodb' [...]
```

### View configuration summary

```bash
sdc-agents info
```

Output:

```
Config      : sdc-agents.yaml
Cache root  : .sdc-cache
Output dir  : ./output
Audit path  : .sdc-cache/audit.jsonl

Toolsets (9), each served with 'sdc-agents serve <toolset>':
  assembly         8 tools
  catalog          7 tools
  distribution     2 tools
  generator        3 tools
  introspect       6 tools
  knowledge        3 tools
  mapping          3 tools
  validation       3 tools
  vocabulary       5 tools

Datasources (2):
  patient_csv          type=csv
  lab_db               type=sql

Destinations (1):
  dev_triplestore      type=fuseki  endpoint=http://localhost:3030/sdc4/data
```

### Inspect the audit log

```bash
# Show last 50 records
sdc-agents audit show

# Filter by agent
sdc-agents audit show --agent catalog

# Filter by tool
sdc-agents audit show --tool introspect_csv

# Show records from the last 2 hours
sdc-agents audit show --last 2h

# Combine filters
sdc-agents audit show --agent validation --last 24h --limit 10
```

Each audit record shows:

```
---
  timestamp : 2026-02-23T14:30:00+00:00
  agent     : catalog
  tool      : catalog_get_schema
  duration  : 142 ms
  inputs    : ct_id
```

### Check destination connectivity

```python
destinations = await distribution.list_destinations()
for d in destinations:
    print(f"{d['name']}: {d['status']}")
# dev_triplestore: reachable
```

---

## Workflow 4: Bootstrapping a Development Triplestore

Load SDC4 ontologies and a model's schema RDF into a Fuseki or GraphDB instance, to explore the model's semantics while you build it. (A generated Lightweight or Enterprise app stack loads these itself at startup.)

**Prerequisites:** a `fuseki` or `graphdb` destination configured in `sdc-agents.yaml`; `bootstrap_triplestore` uses the first one it finds.

### Step 1: Put the ontologies and schema RDF in the cache

`bootstrap_triplestore` loads every `*.rdf` and `*.ttl` in `.sdc-cache/ontologies/` and, given a `ct_id`, `.sdc-cache/schemas/dm-<ct_id>.ttl`. The catalog tools return this content but do not write those files, so save it:

```python
from pathlib import Path

ontologies = await catalog.catalog_download_ontologies()
Path(".sdc-cache/ontologies/sdc4.rdf").write_text(ontologies)

rdf = await catalog.catalog_download_schema_rdf(ct_id="abc123")   # Turtle
Path(".sdc-cache/schemas/dm-abc123.ttl").write_text(rdf)
```

### Step 2: Bootstrap the triplestore

```python
result = await distribution.bootstrap_triplestore(ct_id="abc123")
for graph in result["graphs_loaded"]:
    print(f"{graph['name']}: {graph['status']}")
```

Output:

```
sdc4.rdf: loaded
dm-abc123.ttl: loaded
```

The bootstrap operation is **idempotent** — graphs that already exist are skipped (verified via SPARQL ASK query). Safe to run repeatedly.

### Named graph URIs

| Content | Graph URI Pattern |
|---|---|
| Ontology files | `urn:sdc4:ontology:{filename_stem}` |
| Schema RDF | `urn:sdc4:schema:{ct_id}` |
