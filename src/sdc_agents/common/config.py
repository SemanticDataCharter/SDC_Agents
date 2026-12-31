"""Configuration loading and validation for SDC Agents.

Loads YAML config with ${VAR} environment variable substitution.
Fails closed: missing env vars raise KeyError immediately.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, Literal, Optional

import yaml
from pydantic import BaseModel, Field, model_validator

_ENV_VAR_PATTERN = re.compile(r"\$\{([^}]+)\}")


class MissingVariableError(KeyError):
    """The configuration names an environment variable that is not set."""

    def __str__(self) -> str:  # KeyError shows only the quoted key
        return (
            f"The environment variable {self.args[0]} is not set, and the configuration uses it. "
            "Set it and run the command again."
        )


def _substitute_env_vars(value: str) -> str:
    """Replace ${VAR} placeholders with environment variable values.

    Raises MissingVariableError if an environment variable is not set (fail closed).
    """

    def _replace(match: re.Match) -> str:
        var_name = match.group(1)
        if var_name not in os.environ:
            raise MissingVariableError(var_name)
        return os.environ[var_name]

    return _ENV_VAR_PATTERN.sub(_replace, value)


def _walk_and_substitute(obj: object) -> object:
    """Recursively substitute env vars in strings within nested dicts/lists."""
    if isinstance(obj, str):
        return _substitute_env_vars(obj)
    if isinstance(obj, dict):
        return {k: _walk_and_substitute(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk_and_substitute(item) for item in obj]
    return obj


class SDCStudioConfig(BaseModel):
    """SDCStudio API connection settings."""

    base_url: str = "https://sdcstudio.axius-sdc.com"
    api_key: Optional[str] = None  # SDCStudio API key (settlement, assembly, wallet)
    default_library_project: Optional[str] = None  # Default project for contextual components
    # False for an SDCStudio that does not bill (a sovereign install, say): the wallet
    # check makes no call and says billing is not used, and the servers say no credits are spent.
    billing: bool = True
    # False allows drafts only: the Assembly tools refuse a call without publish: false. It
    # limits SDC Agents, not the API key, which can still publish elsewhere.
    allow_publish: bool = True


class CacheConfig(BaseModel):
    """Local cache settings."""

    root: str = ".sdc-cache"
    ttl_hours: int = 24


class AuditConfig(BaseModel):
    """Audit logging settings."""

    path: str = ".sdc-cache/audit.jsonl"
    log_level: Literal["standard", "verbose"] = "standard"


class DatasourceConfig(BaseModel):
    """A single datasource definition."""

    type: Literal["sql", "csv", "json", "mongodb", "bigquery"]
    connection_string: Optional[str] = None
    path: Optional[str] = None
    jsonpath: Optional[str] = None  # JSONPath expression for JSON datasources
    database: Optional[str] = None  # MongoDB database name
    collection: Optional[str] = None  # MongoDB collection name
    project: Optional[str] = None  # GCP project ID for BigQuery
    dataset: Optional[str] = None  # BigQuery dataset name
    metadata_path: Optional[str] = None  # Path to sidecar metadata JSON
    query_timeout_seconds: int = Field(default=30, gt=0)  # SQL statement timeout
    # SQL only. Set true to state that the connection's database role can only
    # read. Needed for dialects with no session read-only setting (SQL Server,
    # Snowflake, Databricks, ...), which are otherwise refused.
    read_only_role: bool = False


class DestinationConfig(BaseModel):
    """A single distribution destination."""

    type: Literal["fuseki", "graphdb", "neo4j", "rest_api", "filesystem"]
    endpoint: Optional[str] = None
    auth: Optional[str] = None
    method: Optional[str] = None  # POST/PUT for rest_api
    headers: Optional[Dict[str, str]] = None  # Custom headers for rest_api
    database: Optional[str] = None  # Neo4j database
    path: Optional[str] = None  # Filesystem path pattern
    create_directories: bool = False  # Filesystem: create dirs
    upload_method: str = "named_graph"  # Triplestore: upload method
    graph_uri_from: str = "manifest"  # Triplestore: graph URI source


class OutputConfig(BaseModel):
    """Output generation settings."""

    directory: str = "./output"
    formats: list[str] = Field(default_factory=lambda: ["xml"])


class KnowledgeSourceConfig(BaseModel):
    """A single knowledge source definition."""

    type: Literal["csv", "json", "ttl", "markdown", "txt", "pdf", "docx"]
    path: str


class KnowledgeConfig(BaseModel):
    """Knowledge index settings."""

    vector_store: Literal["chroma"] = "chroma"
    vector_store_path: str = ".sdc-cache/knowledge/"
    sources: Dict[str, KnowledgeSourceConfig] = Field(default_factory=dict)


_RESERVED_NAMESPACE_HOSTS = ("semanticdatacharter.com", "axius-sdc.com")
_IRI_FORBIDDEN = re.compile(r'[\x00-\x20<>"{}|^`\\]')
_LANGUAGE = re.compile(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*")


def check_namespace(namespace: str) -> str:
    """A vocabulary namespace the user controls: absolute http(s), ending in / or #."""
    from urllib.parse import urlsplit

    parts = urlsplit(namespace)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"vocabulary.namespace must be an absolute http(s) IRI: {namespace!r}")
    if not namespace.endswith(("/", "#")):
        raise ValueError(f"vocabulary.namespace must end with / or #: {namespace!r}")
    if _IRI_FORBIDDEN.search(namespace):
        raise ValueError(f"vocabulary.namespace has a character an IRI cannot hold: {namespace!r}")
    host = parts.hostname.lower()
    for reserved in _RESERVED_NAMESPACE_HOSTS:
        if host == reserved or host.endswith("." + reserved):
            raise ValueError(
                f"vocabulary.namespace must be one you control, not under {reserved}: "
                f"{namespace!r}"
            )
    return namespace


class AutoOntologyConfig(BaseModel):
    """Where the Vocabulary toolset reads certified terms: an NVIDIA Auto Ontology deployment."""

    base_url: str  # the deployment's web address; the API is under <base_url>/api
    api_key: str  # an Auto Ontology API token (auto_ontology_...), sent as x-api-key
    timeout_seconds: float = 30.0


class VocabularyConfig(BaseModel):
    """The vocabulary built from certified Auto Ontology terms."""

    auto_ontology: Optional[AutoOntologyConfig] = None
    #: The namespace your IRIs are minted under; one you control. Fixed once an IRI is minted.
    namespace: Optional[str] = None
    #: The language tag of the labels and definitions.
    language: str = "en"
    #: The concept scheme's title.
    title: str = "Vocabulary"

    @model_validator(mode="after")
    def _check(self) -> "VocabularyConfig":
        if self.namespace is not None:
            check_namespace(self.namespace)
        if not _LANGUAGE.fullmatch(self.language):
            raise ValueError(f"vocabulary.language must be a language tag: {self.language!r}")
        return self


class OntologySourceConfig(BaseModel):
    """Which database and schema of the column map a datasource is."""

    model_config = {"populate_by_name": True}

    database: Optional[str] = None
    schema_name: Optional[str] = Field(default=None, alias="schema")


class OntologyConfig(BaseModel):
    """Your own ontology, exported from OntoDraft. The files are read, never changed or sent."""

    #: Turtle (.ttl) or N-Triples (.nt). The same ontology must be attached to the project in
    #: SDCStudio, which refuses a link to a term it does not hold.
    file: Optional[str] = None
    #: The CSV file that says which term each database column means.
    column_map: Optional[str] = None
    #: By datasource name; needed only where a table name is not enough.
    sources: Dict[str, OntologySourceConfig] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> "OntologyConfig":
        if self.column_map and not self.file:
            raise ValueError("ontology.column_map needs ontology.file, which holds its terms")
        return self


class ModelConfig(BaseModel):
    """The model the optional runner (``sdc-agents run``) talks to: one OpenAI-compatible chat
    endpoint (Ollama, vLLM, NVIDIA NIM, LM Studio, a hosted provider). No toolset calls it."""

    base_url: (
        str  # e.g. http://localhost:11434/v1; the runner posts to <base_url>/chat/completions
    )
    name: str  # the model name the endpoint knows, e.g. qwen2.5:7b-instruct
    api_key: Optional[str] = None  # optional for local servers; sent as a Bearer token
    timeout_seconds: float = 300.0
    temperature: Optional[float] = None


class RunnerConfig(BaseModel):
    """Settings of the optional runner, for people with no MCP client."""

    #: The toolset servers the runner starts and offers to the model.
    toolsets: list[str] = Field(
        default_factory=lambda: ["catalog", "introspect", "mapping", "assembly", "validation"]
    )
    #: Model calls allowed for one request before the runner stops and says so.
    max_steps: int = Field(default=30, ge=1, le=500)
    #: Ask the person at the terminal before assemble_model (it publishes unless asked for a
    #: draft) or settle_instance, whether or not the SDCStudio bills.
    confirm_spend: bool = True


class SDCAgentsConfig(BaseModel):
    """Top-level configuration for SDC Agents.

    Keys this release does not know are ignored, so a file written for an earlier release
    still loads: ``vertex_ai_search`` (the Semantic Discovery Agent, removed in 4.10.0) and
    ``sdcstudio.toolbox_url`` (the toolbox extra, removed in 4.9.0).
    """

    sdcstudio: SDCStudioConfig = Field(default_factory=SDCStudioConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    audit: AuditConfig = Field(default_factory=AuditConfig)
    datasources: Dict[str, DatasourceConfig] = Field(default_factory=dict)
    output: OutputConfig = Field(default_factory=OutputConfig)
    destinations: Dict[str, DestinationConfig] = Field(default_factory=dict)
    knowledge: KnowledgeConfig = Field(default_factory=KnowledgeConfig)
    vocabulary: VocabularyConfig = Field(default_factory=VocabularyConfig)
    ontology: OntologyConfig = Field(default_factory=OntologyConfig)
    model: Optional[ModelConfig] = None
    runner: RunnerConfig = Field(default_factory=RunnerConfig)


def load_config(path: str | Path) -> SDCAgentsConfig:
    """Load and validate configuration from a YAML file.

    Environment variables in ${VAR} syntax are substituted before validation.
    Missing environment variables cause an immediate KeyError (fail closed).

    Args:
        path: Path to the YAML configuration file.

    Returns:
        Validated SDCAgentsConfig instance.

    Raises:
        FileNotFoundError: If the config file doesn't exist.
        MissingVariableError: (a KeyError) If a referenced environment variable is not set.
    """
    raw = Path(path).read_text()
    data = yaml.safe_load(raw)
    substituted = _walk_and_substitute(data)
    return SDCAgentsConfig.model_validate(substituted)
