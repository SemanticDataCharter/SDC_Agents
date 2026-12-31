"""Tests for configuration loading and validation."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from sdc_agents.common.config import SDCAgentsConfig, load_config


def test_load_sample_config(sample_config_path: Path):
    """Sample config loads and validates successfully."""
    config = load_config(sample_config_path)
    assert isinstance(config, SDCAgentsConfig)
    assert config.sdcstudio.base_url == "https://sdcstudio.test.local"
    assert config.cache.root == ".test-cache"
    assert config.cache.ttl_hours == 1
    assert config.audit.log_level == "verbose"


def test_datasources_parsed(sample_config_path: Path):
    """Datasource entries are parsed correctly."""
    config = load_config(sample_config_path)
    assert "test_db" in config.datasources
    assert config.datasources["test_db"].type == "sql"
    assert "test_csv" in config.datasources
    assert config.datasources["test_csv"].type == "csv"


def test_env_var_substitution(tmp_path: Path):
    """${VAR} placeholders are substituted from environment."""
    config_file = tmp_path / "test.yaml"
    config_file.write_text('sdcstudio:\n  base_url: "https://${TEST_SDC_HOST}"\n')
    os.environ["TEST_SDC_HOST"] = "my-server.example.com"
    try:
        config = load_config(config_file)
        assert config.sdcstudio.base_url == "https://my-server.example.com"
    finally:
        del os.environ["TEST_SDC_HOST"]


def test_missing_env_var_raises(tmp_path: Path):
    """Missing environment variable causes KeyError (fail closed)."""
    config_file = tmp_path / "test.yaml"
    config_file.write_text('sdcstudio:\n  base_url: "${NONEXISTENT_SDC_VAR}"\n')
    # Ensure it's not set
    os.environ.pop("NONEXISTENT_SDC_VAR", None)
    with pytest.raises(KeyError, match="variable NONEXISTENT_SDC_VAR is not set"):
        load_config(config_file)


def test_defaults_applied():
    """Default config values are set when YAML has empty sections."""
    config = SDCAgentsConfig()
    assert config.cache.ttl_hours == 24
    assert config.audit.log_level == "standard"
    assert config.output.directory == "./output"


def test_sdcstudio_api_key():
    """SDCStudio config supports optional api_key."""
    config = SDCAgentsConfig(sdcstudio={"base_url": "https://test.local", "api_key": "my-token"})
    assert config.sdcstudio.api_key == "my-token"


def test_sdcstudio_api_key_default_none():
    """api_key defaults to None."""
    config = SDCAgentsConfig()
    assert config.sdcstudio.api_key is None


def test_keys_of_removed_features_still_load():
    """A file written for an earlier release loads; the keys it no longer uses are ignored."""
    config = SDCAgentsConfig(
        sdcstudio={"base_url": "https://test.local", "toolbox_url": "http://localhost:5000"},
        vertex_ai_search={"enabled": True, "data_store_id": "projects/p/dataStores/d"},
    )
    assert config.sdcstudio.base_url == "https://test.local"
    assert not hasattr(config.sdcstudio, "toolbox_url")
    assert not hasattr(config, "vertex_ai_search")


def test_datasource_json_fields():
    """JSON datasource fields are parsed correctly."""
    config = SDCAgentsConfig(
        datasources={
            "records": {
                "type": "json",
                "path": "/data/records.json",
                "jsonpath": "$.results[*]",
            }
        }
    )
    ds = config.datasources["records"]
    assert ds.type == "json"
    assert ds.path == "/data/records.json"
    assert ds.jsonpath == "$.results[*]"


def test_datasource_mongodb_fields():
    """MongoDB datasource fields are parsed correctly."""
    config = SDCAgentsConfig(
        datasources={
            "clinical": {
                "type": "mongodb",
                "connection_string": "mongodb://localhost:27017",
                "database": "clinical",
                "collection": "lab_results",
            }
        }
    )
    ds = config.datasources["clinical"]
    assert ds.type == "mongodb"
    assert ds.database == "clinical"
    assert ds.collection == "lab_results"


# --- Destination config tests ---


def test_destinations_default_empty():
    """Destinations default to empty dict."""
    config = SDCAgentsConfig()
    assert config.destinations == {}


def test_destination_fuseki_config():
    """Fuseki destination config is parsed correctly."""
    config = SDCAgentsConfig(
        destinations={
            "triplestore": {
                "type": "fuseki",
                "endpoint": "http://localhost:3030/sdc4/data",
                "auth": "Basic dXNlcjpwYXNz",
                "upload_method": "named_graph",
            }
        }
    )
    dest = config.destinations["triplestore"]
    assert dest.type == "fuseki"
    assert dest.endpoint == "http://localhost:3030/sdc4/data"
    assert dest.auth == "Basic dXNlcjpwYXNz"
    assert dest.upload_method == "named_graph"


def test_destination_neo4j_config():
    """Neo4j destination config is parsed correctly."""
    config = SDCAgentsConfig(
        destinations={
            "graph_db": {
                "type": "neo4j",
                "endpoint": "http://localhost:7474",
                "database": "sdc4",
            }
        }
    )
    dest = config.destinations["graph_db"]
    assert dest.type == "neo4j"
    assert dest.endpoint == "http://localhost:7474"
    assert dest.database == "sdc4"


def test_destination_rest_api_config():
    """REST API destination config is parsed correctly."""
    config = SDCAgentsConfig(
        destinations={
            "api": {
                "type": "rest_api",
                "endpoint": "http://localhost:9200/sdc4",
                "method": "POST",
                "headers": {"Authorization": "Bearer tok"},
            }
        }
    )
    dest = config.destinations["api"]
    assert dest.type == "rest_api"
    assert dest.method == "POST"
    assert dest.headers == {"Authorization": "Bearer tok"}


def test_destination_filesystem_config():
    """Filesystem destination config is parsed correctly."""
    config = SDCAgentsConfig(
        destinations={
            "archive": {
                "type": "filesystem",
                "path": "./archive/{ct_id}/{instance_id}/",
                "create_directories": True,
            }
        }
    )
    dest = config.destinations["archive"]
    assert dest.type == "filesystem"
    assert dest.path == "./archive/{ct_id}/{instance_id}/"
    assert dest.create_directories is True


def test_a_leftover_setting_of_a_removed_feature_needs_no_variable(tmp_path, monkeypatch):
    """Its token may be long gone; that must not stop every toolset."""
    monkeypatch.delenv("GONE_TOKEN", raising=False)
    config = tmp_path / "sdc-agents.yaml"
    config.write_text(
        "vocabulary:\n  auto_ontology: {base_url: 'http://x', api_key: '${GONE_TOKEN}'}\n"
        "vertex_ai_search: {key: '${GONE_TOKEN}'}\n"
        "sdcstudio: {toolbox_url: '${GONE_TOKEN}', base_url: 'https://studio.test'}\n"
    )
    assert load_config(config).sdcstudio.base_url == "https://studio.test"
