"""Test fixtures for the Distribution toolset: sample destination configs."""

from __future__ import annotations


def make_destination_configs() -> dict:
    """Return sample destination config dicts for testing."""
    return {
        "triplestore": {
            "type": "fuseki",
            "endpoint": "http://localhost:3030/sdc4/data",
            "auth": "Basic dXNlcjpwYXNz",
            "upload_method": "named_graph",
        },
        "graph_database": {
            "type": "neo4j",
            "endpoint": "http://localhost:7474",
            "auth": "Basic bmVvNGo6dGVzdA==",
            "database": "sdc4",
        },
        "document_store": {
            "type": "rest_api",
            "endpoint": "http://localhost:9200/sdc4/_doc",
            "method": "POST",
            "headers": {"Authorization": "Bearer test-token"},
        },
        "archive": {
            "type": "filesystem",
            "path": "./archive/{ct_id}/{instance_id}/",
            "create_directories": True,
        },
        "linked_data": {
            "type": "rest_api",
            "endpoint": "http://localhost:8080/jsonld",
            "method": "POST",
        },
    }
