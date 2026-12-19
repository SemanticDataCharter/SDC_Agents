"""One toolset served as an MCP server: JSON-RPC 2.0 over stdio, one message per line.

``sdc-agents serve <toolset>`` runs it. The tools, their schemas and the server instructions
come from the toolset's manifest (``sdc_agents.manifest``); each call runs the toolset's
method of the same name. No agent framework and no MCP SDK are involved, and no model is
called: the agent is whatever MCP client the person runs.

Standard output carries the protocol and nothing else. While the server runs, anything a
library prints goes to standard error instead.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from importlib import import_module
from typing import IO, Any

import httpx
import pymongo.errors
import sqlalchemy.exc

from sdc_agents import __version__
from sdc_agents.common.exceptions import ApprovalRequiredError, InsufficientFundsError
from sdc_agents.common.toolset import Toolset
from sdc_agents.manifest import TOOLSETS, manifest

JSONRPC_VERSION = "2.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-11-25")
MCP_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[-1]
ISSUES_URL = "https://github.com/SemanticDataCharter/SDC_Agents/issues"

#: Failures in the caller's input or in what the toolset reached (a file, a datasource, a
#: server): the model sees the message and can correct itself. Anything else is a defect in
#: this package, reported without its message.
_EXPECTED_ERRORS = (
    ValueError,
    LookupError,
    OSError,  # files, permissions, connections, timeouts
    SyntaxError,  # XML and other parse errors
    RuntimeError,
    ImportError,
    NotImplementedError,
    httpx.HTTPError,
    sqlalchemy.exc.SQLAlchemyError,
    pymongo.errors.PyMongoError,
)

_URL_CREDENTIALS = re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^/@\s'\"]+@", re.IGNORECASE)


def _error_text(exc: BaseException) -> str:
    """An expected failure's message, without credentials an endpoint URL may carry."""
    if isinstance(exc, httpx.HTTPStatusError):
        r = exc.response
        text = f"HTTP {r.status_code} {r.reason_phrase} from {r.request.url.host}"
    else:
        text = str(exc) or type(exc).__name__
    return _URL_CREDENTIALS.sub(r"\1***@", text)


_JSON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "array": (list,),
    "object": (dict,),
}


#: Added to the instructions when ``sdcstudio.billing`` is false. Not part of the manifest.
NO_BILLING = (
    " This SDCStudio does not bill (sdcstudio.billing: false): no credits are spent, and the "
    "costs named in tool descriptions do not apply here."
)


def load_toolset(name: str, config: Any) -> Toolset:
    """Import and build the toolset a server serves."""
    module_path, class_name = TOOLSETS[name]
    return getattr(import_module(module_path), class_name)(config=config)


def _check_arguments(schema: dict, arguments: dict) -> str | None:
    """What is wrong with the arguments, or None. Checks names, required fields and JSON types."""
    properties = schema.get("properties", {})
    unknown = sorted(set(arguments) - set(properties))
    if unknown:
        return f"unknown argument(s): {', '.join(unknown)}. Accepted: {', '.join(properties)}."
    missing = [p for p in schema.get("required", []) if p not in arguments]
    if missing:
        return f"missing required argument(s): {', '.join(missing)}."
    for name, value in arguments.items():
        expected = properties[name].get("type")
        if expected is None or value is None:
            continue
        kinds = _JSON_TYPES.get(expected)
        if kinds is None:
            continue
        bad = not isinstance(value, kinds) or (
            expected in ("integer", "number") and isinstance(value, bool)
        )
        if bad:
            return f"{name} must be a JSON {expected}."
    return None


class ToolsetServer:
    """The MCP server of one toolset."""

    def __init__(self, name: str, toolset: Toolset, *, base_url: str = "", billing: bool = True):
        self.name = name
        self.toolset = toolset
        self.base_url = base_url.rstrip("/")
        self.billing = billing
        self._manifest = manifest(name)
        methods = toolset.tool_methods()
        self.tools = [t for t in self._manifest["tools"] if t["name"] in methods]
        self._schemas = {t["name"]: t["inputSchema"] for t in self.tools}
        self._methods = methods
        self._loop = asyncio.new_event_loop()

    # --- JSON-RPC ---

    @staticmethod
    def _response(req_id: Any, result: Any) -> dict:
        return {"jsonrpc": JSONRPC_VERSION, "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict:
        return {
            "jsonrpc": JSONRPC_VERSION,
            "id": req_id,
            "error": {"code": code, "message": message},
        }

    def _tool_error(self, req_id: Any, text: str) -> dict:
        # Execution and input failures are tool results with isError, not protocol errors,
        # so the calling model sees them and can correct itself.
        return self._response(
            req_id, {"content": [{"type": "text", "text": text}], "isError": True}
        )

    def handle(self, request: Any) -> dict | None:
        """One JSON-RPC request; its response, or None for a notification."""
        if not isinstance(request, dict):
            return self._error(None, -32600, "Invalid Request: a JSON-RPC request is an object")
        req_id = request.get("id")
        if not isinstance(req_id, (str, int, type(None))) or isinstance(req_id, bool):
            return self._error(
                None, -32600, "Invalid Request: id must be a string, a number or null"
            )
        method = request.get("method", "")
        if not isinstance(method, str):
            return self._error(req_id, -32600, "Invalid Request: method must be a string")
        params = request.get("params") or {}
        if not isinstance(params, dict):
            return self._error(req_id, -32600, "Invalid Request: params must be an object")

        if method == "initialize":
            requested = params.get("protocolVersion")
            negotiated = (
                requested if requested in SUPPORTED_PROTOCOL_VERSIONS else MCP_PROTOCOL_VERSION
            )
            return self._response(
                req_id,
                {
                    "protocolVersion": negotiated,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": self._manifest["server"], "version": __version__},
                    "instructions": self._manifest["instructions"]
                    + ("" if self.billing else NO_BILLING),
                },
            )
        if method.startswith("notifications/"):
            return None
        if method == "ping":
            return self._response(req_id, {})
        if method == "tools/list":
            return self._response(req_id, {"tools": self.tools})
        if method == "tools/call":
            return self._call(req_id, params)
        if req_id is not None:
            return self._error(req_id, -32601, f"Method not found: {method}")
        return None

    def _call(self, req_id: Any, params: dict) -> dict:
        tool = params.get("name", "")
        arguments = params.get("arguments") or {}
        if not isinstance(tool, str) or not isinstance(arguments, dict):
            return self._error(
                req_id, -32602, "Invalid params: name must be a string and arguments an object"
            )
        if tool not in self._methods:
            return self._error(req_id, -32602, f"Unknown tool: {tool}")
        problem = _check_arguments(self._schemas[tool], arguments)
        if problem:
            return self._tool_error(req_id, f"Invalid arguments for {tool}: {problem}")
        try:
            result = self._loop.run_until_complete(self._methods[tool](**arguments))
        except ApprovalRequiredError as exc:
            return self._tool_error(req_id, f"Approval required: {exc}")
        except InsufficientFundsError as exc:
            where = f" at {self.base_url}/app/settings?tab=wallet" if self.base_url else ""
            figures = ""
            if exc.estimated_cost_credits or exc.balance_remaining_credits:
                figures = (
                    f" This needs {exc.estimated_cost_credits:,} credits and the wallet has "
                    f"{exc.balance_remaining_credits:,}."
                )
            return self._tool_error(
                req_id,
                f"{exc}{figures} Nothing was spent. The person funds the wallet{where}; stop "
                "here and never try to pay.",
            )
        except _EXPECTED_ERRORS as exc:
            return self._tool_error(
                req_id, f"Tool execution error ({type(exc).__name__}): {_error_text(exc)}"
            )
        except Exception as exc:  # a defect in this package, not in the caller's input
            return self._tool_error(
                req_id,
                f"Tool execution error: the server could not process this input "
                f"({type(exc).__name__}). This is a defect worth reporting at {ISSUES_URL}",
            )
        text = result if isinstance(result, str) else json.dumps(result, default=str)
        return self._response(req_id, {"content": [{"type": "text", "text": text}]})

    # --- stdio ---

    def run(self, stdin: IO[str], stdout: IO[str]) -> None:
        """Serve JSON-RPC messages from ``stdin`` until it closes."""
        try:
            for line in stdin:
                line = line.strip()
                if not line:
                    continue
                try:
                    request = json.loads(line)
                except json.JSONDecodeError as exc:
                    response = self._error(None, -32700, f"Parse error: {exc}")
                else:
                    response = self.handle(request)
                if response is not None:
                    stdout.write(json.dumps(response) + "\n")
                    stdout.flush()
        finally:
            self.close()

    def close(self) -> None:
        if self._loop.is_closed():
            return
        try:
            self._loop.run_until_complete(self.toolset.close())
        finally:
            self._loop.close()


def serve_stdio(name: str, config: Any) -> None:
    """Serve one toolset over stdio. Standard output carries only the protocol."""
    protocol_out = sys.stdout
    sys.stdout = sys.stderr  # stray prints from any library land on stderr
    try:
        toolset = load_toolset(name, config)
        server = ToolsetServer(
            name, toolset, base_url=config.sdcstudio.base_url, billing=config.sdcstudio.billing
        )
        sys.stderr.write(
            f"sdc-agents serve {name}: MCP over stdio, {len(server.tools)} tools "
            "(Ctrl-D to stop)\n"
        )
        sys.stderr.flush()
        server.run(sys.stdin, protocol_out)
    finally:
        sys.stdout = protocol_out
