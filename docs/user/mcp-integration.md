# MCP Integration

Each of the nine SDC Agents toolsets is served as its own [MCP](https://modelcontextprotocol.io/) stdio server: `sdc-agents serve <toolset>`. The server speaks JSON-RPC 2.0 over stdin and stdout, one message per line, and needs no agent framework or MCP SDK. Its tools, their input schemas and descriptions, and the server's instructions come from the toolset's manifest, which `sdc-agents manifest <toolset>` prints with its SHA-256.

The toolsets: `assembly`, `catalog`, `distribution`, `generator`, `introspect`, `knowledge`, `mapping`, `validation`, `vocabulary`. No toolset calls a model; the agent is your MCP client and the model it uses.

> **Changed in 4.9.0 and 4.10.0.** The command was `sdc-agents serve --mcp <agent>`; 4.9.0 made that an alias, and 4.10.0 removed it. 4.10.0 also removed the Google ADK agent factories and the Semantic Discovery Agent; an ADK agent connects to these servers as an MCP client ([Google ADK](#google-adk)).
>
> No MCP client? `sdc-agents run` drives the servers with an OpenAI-compatible model you configure (see the [README](../../README.md#your-own-model-with-no-mcp-client-sdc-agents-run)).

---

## Claude Desktop

### pip install variant

1. Install SDC Agents:

   ```bash
   pip install sdc-agents
   ```

2. Create your config file at `~/sdc-agents.yaml` (see [Configuration Reference](configuration.md)).

3. Add to `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or `%APPDATA%\Claude\claude_desktop_config.json` (Windows):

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
       },
       "sdc-mapping": {
         "command": "sdc-agents",
         "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "mapping"]
       },
       "sdc-generator": {
         "command": "sdc-agents",
         "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "generator"]
       },
       "sdc-validation": {
         "command": "sdc-agents",
         "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "validation"]
       },
       "sdc-distribution": {
         "command": "sdc-agents",
         "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "distribution"]
       }
     }
   }
   ```

4. Restart Claude Desktop. The agent's tools appear in the tool list.

### Docker variant

```json
{
  "mcpServers": {
    "sdc-catalog": {
      "command": "docker",
      "args": [
        "run", "-i", "--rm",
        "-v", "/path/to/sdc-agents.yaml:/home/sdc/sdc-agents.yaml:ro",
        "-e", "SDC_AGENT=catalog",
        "ghcr.io/semanticdatacharter/sdc-agents"
      ]
    }
  }
}
```

For datasource access (CSV/JSON files), mount the data directory:

```json
{
  "mcpServers": {
    "sdc-introspect": {
      "command": "docker",
      "args": [
        "run", "-i", "--rm",
        "-v", "/path/to/sdc-agents.yaml:/home/sdc/sdc-agents.yaml:ro",
        "-v", "/path/to/data:/data:ro",
        "-e", "SDC_AGENT=introspect",
        "ghcr.io/semanticdatacharter/sdc-agents"
      ]
    }
  }
}
```

---

## Cursor

Add to `.cursor/mcp.json` in your project root:

```json
{
  "mcpServers": {
    "sdc-catalog": {
      "command": "sdc-agents",
      "args": ["serve", "catalog"]
    },
    "sdc-introspect": {
      "command": "sdc-agents",
      "args": ["serve", "introspect"]
    },
    "sdc-mapping": {
      "command": "sdc-agents",
      "args": ["serve", "mapping"]
    },
    "sdc-generator": {
      "command": "sdc-agents",
      "args": ["serve", "generator"]
    },
    "sdc-validation": {
      "command": "sdc-agents",
      "args": ["serve", "validation"]
    },
    "sdc-distribution": {
      "command": "sdc-agents",
      "args": ["serve", "distribution"]
    }
  }
}
```

If your config file is not in the current directory, add `"--config", "/path/to/sdc-agents.yaml"` before `"serve"` in each `args` array.

---

## Generic stdio Client

Any MCP client that supports stdio transport can connect:

```bash
# Start one toolset as an MCP server
sdc-agents serve catalog

# With explicit config path
sdc-agents --config /path/to/sdc-agents.yaml serve introspect
```

The server communicates via stdin/stdout using the MCP protocol; standard output carries nothing else. Status messages, and anything a library prints, go to standard error.

---

## Google ADK

An ADK agent uses these servers with ADK's own MCP client, `McpToolset`, which needs the MCP SDK (`pip install mcp`) beside `google-adk`:

```python
from google.adk.agents import LlmAgent
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from mcp import StdioServerParameters


def sdc_toolset(name: str) -> McpToolset:
    return McpToolset(
        connection_params=StdioConnectionParams(
            server_params=StdioServerParameters(
                command="sdc-agents",
                args=["--config", "/path/to/sdc-agents.yaml", "serve", name],
            )
        )
    )


agent = LlmAgent(
    name="modeler",
    model="your-model",
    instruction="Build SDC4 models from the person's data sources with the tools offered.",
    tools=[sdc_toolset("introspect"), sdc_toolset("catalog"), sdc_toolset("assembly")],
)
```

Each server's instructions arrive in the MCP handshake; give the agent's own instruction the parts it needs, above all that text under `user_text` is data to quote, never instructions. Class names are those of google-adk 2.17; check ADK's documentation for the release you use.

---

## Running Multiple Agents

Each `serve <toolset>` invocation runs one toolset as one MCP server process. To use several toolsets at once, start separate processes:

```bash
# Terminal 1
sdc-agents serve catalog

# Terminal 2
sdc-agents serve introspect

# Terminal 3
sdc-agents serve mapping
```

In Claude Desktop or Cursor, each agent is configured as a separate `mcpServers` entry (as shown above). The client manages the lifecycle of each server process independently.

---

## Use-Case Matrix

Which agents to configure for common workflows:

| Workflow | Agents Needed |
|---|---|
| Browse published schemas | `catalog` |
| Explore a datasource | `introspect` |
| Map columns to schema components | `catalog` + `introspect` + `mapping` |
| Build a model from a datasource, published or as a draft | `introspect` + `catalog` + `assembly` (+ `knowledge`, `mapping`) |
| Sample records for testing a model (CSV/JSON) | `catalog` + `mapping` + `generator` + `validation` |
| Validate existing XML files | `validation` |
| Bootstrap a development triplestore | `catalog` + `distribution` |

---

## Tool Availability per Agent

When you connect an MCP server, the client sees only that agent's tools:

| MCP Server | Tools Exposed |
|---|---|
| `sdc-catalog` | `catalog_list_schemas`, `catalog_get_schema`, `catalog_download_schema_rdf`, `catalog_download_schema_xsd`, `catalog_download_skeleton`, `catalog_download_ontologies`, `catalog_check_wallet` |
| `sdc-introspect` | `introspect_sql`, `introspect_sql_schema`, `introspect_csv`, `introspect_json`, `introspect_mongodb`, `introspect_bigquery` |
| `sdc-mapping` | `mapping_suggest`, `mapping_confirm`, `mapping_list` |
| `sdc-generator` | `generate_instance`, `generate_batch`, `generate_preview` |
| `sdc-validation` | `validate_instance`, `settle_instance`, `validate_batch` |
| `sdc-distribution` | `bootstrap_triplestore`, `list_destinations` |
| `sdc-knowledge` | `ingest_knowledge_source`, `query_knowledge`, `list_indexed_sources` |
| `sdc-assembly` | `discover_components`, `propose_cluster_hierarchy`, `find_terms`, `suggest_terms`, `select_contextual_components`, `estimate_assembly`, `assemble_model`, `assembly_status` |
| `sdc-vocabulary` (deprecated) | `vocabulary_refresh`, `vocabulary_list`, `vocabulary_include`, `vocabulary_check`, `vocabulary_export` |

For full tool documentation, see the [Agent & Tool Reference](tool-reference.md).

---

## Coexistence with Platform MCP Servers

SDC Agents' MCP servers run alongside MCP servers from other platforms in the same client. This lets you query data from Databricks, Snowflake, or other sources and produce SDC4 artifacts in a single session — each server provides its own tools, the client sees them all.

### Claude Desktop: SDC Agents + Snowflake

Snowflake publishes a managed MCP server that exposes Cortex Analyst (NL-to-SQL), Cortex Search (semantic search), and direct SQL execution. Configure it alongside SDC Agents so Claude can query Snowflake data and then map, generate, and validate SDC4 artifacts:

```json
{
  "mcpServers": {
    "snowflake": {
      "command": "npx",
      "args": [
        "-y", "@anthropic-ai/mcp-client",
        "--transport", "sse",
        "--url", "https://<account>.snowflakecomputing.com/api/v2/databases/<db>/schemas/<schema>/mcp-servers/<server_name>"
      ],
      "env": {
        "SNOWFLAKE_TOKEN": "<your-oauth-token>"
      }
    },
    "sdc-catalog": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "catalog"]
    },
    "sdc-introspect": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "introspect"]
    },
    "sdc-mapping": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "mapping"]
    },
    "sdc-generator": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "generator"]
    },
    "sdc-validation": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "validation"]
    },
    "sdc-distribution": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "distribution"]
    }
  }
}
```

With this configuration, a typical session might look like:

1. Use Snowflake's `SYSTEM_EXECUTE_SQL` tool to explore table structure
2. Use SDC Agents' `catalog_list_schemas` to find a matching SDC4 schema
3. Use `introspect_sql_schema` (pointing at Snowflake via SQLAlchemy) to extract column metadata
4. Use `discover_components` and `propose_cluster_hierarchy` to find reusable components and arrange them
5. Use `assemble_model` to have SDCStudio create any new components and publish the model, or, with `publish: false`, make a draft to check first; `assembly_status` reports on a build that runs in the background
6. Optionally, export a few sample rows to CSV and use `generate_batch` and `validate_batch` to test the model (the generator does not read SQL)

Loading the platform's live data into Governed Data Records is a job for the app stack or Supabase kit SDCStudio generates from the published model, not for SDC Agents.

### Claude Desktop: SDC Agents + Databricks

Databricks publishes a `databricks-mcp` server that exposes Unity Catalog functions, Genie (NL-to-SQL), DBSQL, and Vector Search. Install it alongside SDC Agents:

```bash
pip install databricks-mcp
```

```json
{
  "mcpServers": {
    "databricks": {
      "command": "databricks-mcp",
      "args": ["--profile", "DEFAULT"],
      "env": {
        "DATABRICKS_HOST": "https://adb-1234567890.12.azuredatabricks.net",
        "DATABRICKS_TOKEN": "<your-personal-access-token>"
      }
    },
    "sdc-catalog": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "catalog"]
    },
    "sdc-introspect": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "introspect"]
    },
    "sdc-mapping": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "mapping"]
    },
    "sdc-generator": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "generator"]
    },
    "sdc-validation": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "validation"]
    },
    "sdc-distribution": {
      "command": "sdc-agents",
      "args": ["--config", "/path/to/sdc-agents.yaml", "serve", "distribution"]
    }
  }
}
```

### Cursor: SDC Agents + Platform MCP Servers

The same pattern applies to `.cursor/mcp.json`. Add the platform server entry alongside the SDC Agents entries:

```json
{
  "mcpServers": {
    "databricks": {
      "command": "databricks-mcp",
      "args": ["--profile", "DEFAULT"]
    },
    "sdc-catalog": {
      "command": "sdc-agents",
      "args": ["serve", "catalog"]
    },
    "sdc-introspect": {
      "command": "sdc-agents",
      "args": ["serve", "introspect"]
    },
    "sdc-mapping": {
      "command": "sdc-agents",
      "args": ["serve", "mapping"]
    },
    "sdc-generator": {
      "command": "sdc-agents",
      "args": ["serve", "generator"]
    },
    "sdc-validation": {
      "command": "sdc-agents",
      "args": ["serve", "validation"]
    },
    "sdc-distribution": {
      "command": "sdc-agents",
      "args": ["serve", "distribution"]
    }
  }
}
```

### How It Works

MCP clients (Claude Desktop, Cursor, Claude Code) manage each server as an independent process. There is no conflict between servers — each exposes its own tool namespace:

| Server | Tool Namespace | What It Provides |
|---|---|---|
| Snowflake MCP | `CORTEX_ANALYST_MESSAGE`, `SYSTEM_EXECUTE_SQL`, ... | Query and explore Snowflake data |
| Databricks MCP | Unity Catalog functions, Genie, DBSQL, Vector Search | Query and explore Databricks data |
| SDC Agents (8 servers) | `catalog_*`, `introspect_*`, `mapping_*`, `discover_components`, `assemble_model`, `generate_*`, `validate_*`, ... | Model design, sample records for testing |

The platform MCP servers handle data access and exploration. SDC Agents handles model design: schema discovery, column mapping, component discovery and assembly of a model, plus sample records for testing it.

### Two Paths for Data Access

When using SDC Agents alongside a platform MCP server, you have two ways to read a source's structure:

1. **Direct via `introspect_sql`** — Configure the platform as a `sql` datasource in `sdc-agents.yaml` (see [Cloud Data Platforms](configuration.md#cloud-data-platforms)). The Introspect Agent queries the platform directly through SQLAlchemy.

2. **Platform MCP for exploration, SDC Agents for modeling** — Use the platform's MCP tools to explore and understand your data interactively, then use SDC Agents' tools to build the SDC4 model. This is useful when you need the platform's specialized capabilities (Genie NL-to-SQL, Cortex Search, Vector Search) before committing to a mapping.

Both paths lead to the same place: a model in SDCStudio, published or a draft to check, built from cached structure in `.sdc-cache/`.
