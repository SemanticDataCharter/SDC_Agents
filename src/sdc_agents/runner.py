"""The optional runner: an agent loop for people with no MCP client.

``sdc-agents run`` starts the toolset servers named in ``runner.toolsets`` as subprocesses and
talks to each over MCP, exactly as any other MCP client would, so each toolset keeps its own
credentials and its own isolation. It offers their tools to one OpenAI-compatible chat endpoint
(``model:`` in the configuration: Ollama, vLLM, NVIDIA NIM, LM Studio, a hosted provider) and runs
the tool calls the model asks for. The toolsets themselves never call a model.

Before any call that spends credits or publishes, the runner asks the person at the terminal;
with no terminal, it refuses the call and tells the model so. Tool results, sample values from
introspection among them, go to the configured model endpoint. Nothing is preconfigured to a
provider.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import IO, Any, Callable, Optional

import httpx

from sdc_agents import __version__
from sdc_agents.common.config import ModelConfig, SDCAgentsConfig
from sdc_agents.manifest import REMOVED, TOOLSETS
from sdc_agents.mcp_server import MCP_PROTOCOL_VERSION

#: Tools that spend credits or publish (a published component never changes): the runner asks
#: the person before each call, whether or not the SDCStudio bills.
CONFIRMED_TOOLS = frozenset({"assemble_model", "settle_instance"})

SYSTEM_PROMPT = (
    "You help a person build SDC4 data models in SDCStudio from the data sources they already "
    "have, using the tools offered here. Each group of tools comes from its own server; follow "
    "each server's instructions below. Never invent identifiers, codes or IRIs: use what the "
    "tools return. Before anything that spends credits, show the person the estimate and wait "
    "for their agreement."
)


class RunnerError(Exception):
    """The runner cannot go on: a server or the model endpoint failed."""


class ToolsetClient:
    """One toolset server, run as a subprocess and spoken to over MCP stdio."""

    def __init__(self, name: str, command: list[str], *, log: Optional[IO[bytes]] = None):
        self.name = name
        self._proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log if log is not None else subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._next_id = 0
        self.instructions = ""
        self.tools: list[dict] = []

    def _send(self, message: dict) -> None:
        assert self._proc.stdin is not None
        self._proc.stdin.write(json.dumps(message) + "\n")
        self._proc.stdin.flush()

    def request(self, method: str, params: Optional[dict] = None) -> dict:
        self._next_id += 1
        req_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}})
        assert self._proc.stdout is not None
        while True:
            line = self._proc.stdout.readline()
            if not line:
                raise RunnerError(f"The {self.name} server stopped (exit {self._proc.poll()}).")
            answer = json.loads(line)
            if answer.get("id") != req_id:
                continue
            if "error" in answer:
                raise RunnerError(f"The {self.name} server refused {method}: {answer['error']}")
            return answer["result"]

    def start(self) -> None:
        result = self.request(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "sdc-agents-runner", "version": __version__},
            },
        )
        self.instructions = result.get("instructions", "")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.tools = self.request("tools/list")["tools"]

    def call(self, tool: str, arguments: dict) -> tuple[str, bool]:
        """The tool's text and whether it is an error."""
        result = self.request("tools/call", {"name": tool, "arguments": arguments})
        text = "\n".join(c.get("text", "") for c in result.get("content", []))
        return text, bool(result.get("isError"))

    def close(self) -> None:
        if self._proc.poll() is None:
            try:
                assert self._proc.stdin is not None
                self._proc.stdin.close()
                self._proc.wait(timeout=10)
            except Exception:
                self._proc.kill()


class ChatModel:
    """One OpenAI-compatible chat completions endpoint."""

    def __init__(self, config: ModelConfig, *, http: Optional[httpx.Client] = None):
        self.config = config
        headers = {"Authorization": f"Bearer {config.api_key}"} if config.api_key else {}
        self._http = http or httpx.Client(timeout=config.timeout_seconds, headers=headers)

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        body: dict[str, Any] = {"model": self.config.name, "messages": messages}
        if tools:
            body["tools"] = tools
        if self.config.temperature is not None:
            body["temperature"] = self.config.temperature
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        try:
            resp = self._http.post(url, json=body)
        except httpx.HTTPError as exc:
            raise RunnerError(f"The model endpoint could not be reached ({type(exc).__name__}).")
        if resp.status_code != 200:
            raise RunnerError(
                f"The model endpoint answered HTTP {resp.status_code}: {resp.text[:500]}"
            )
        try:
            return resp.json()["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise RunnerError("The model endpoint's answer is not a chat completion.")

    def close(self) -> None:
        self._http.close()


def openai_tool(tool: dict) -> dict:
    """An MCP tool as an OpenAI-compatible function tool."""
    return {
        "type": "function",
        "function": {
            "name": tool["name"],
            "description": tool.get("description", ""),
            "parameters": tool.get("inputSchema") or {"type": "object", "properties": {}},
        },
    }


def effect(tool: str, arguments: dict) -> str:
    """What allowing the call makes, in one line, where the arguments alone may not say it."""
    if tool != "assemble_model":
        return ""
    if arguments.get("publish") is False:
        return "This makes a draft. Nothing is published."
    return "This publishes the model and its new components, permanently."


def ask_on_terminal(tool: str, arguments: dict) -> bool:
    """Ask the person whether a spending call may go ahead. No terminal means no."""
    if not sys.stdin.isatty():
        return False
    what = effect(tool, arguments)
    sys.stderr.write(
        f"\nThe model asks to call {tool}, which spends credits or publishes, with:\n"
        f"{json.dumps(arguments, indent=2)}\n{what + chr(10) if what else ''}Allow it? [y/N] "
    )
    sys.stderr.flush()
    return sys.stdin.readline().strip().lower() in ("y", "yes")


class Runner:
    """The agent loop over the toolset servers and one model."""

    def __init__(
        self,
        config: SDCAgentsConfig,
        clients: list[ToolsetClient],
        model: ChatModel,
        *,
        confirm: Callable[[str, dict], bool] = ask_on_terminal,
        say: Callable[[str], None] = lambda text: print(text, flush=True),
    ):
        self.config = config
        self.clients = clients
        self.model = model
        self.confirm = confirm
        self.say = say
        self._by_tool: dict[str, ToolsetClient] = {}
        for client in clients:
            for tool in client.tools:
                self._by_tool[tool["name"]] = client
        self.tools = [openai_tool(t) for c in clients for t in c.tools]
        parts = [SYSTEM_PROMPT]
        for c in clients:
            parts.append(f"\n\n[{c.name} server] {c.instructions}")
        self.messages: list[dict] = [{"role": "system", "content": "".join(parts)}]

    def _run_tool(self, call: dict) -> str:
        fn = call.get("function") or {}
        name = fn.get("name", "")
        client = self._by_tool.get(name)
        if client is None:
            return f"ERROR: there is no tool named {name!r}."
        try:
            arguments = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            return f"ERROR: the arguments for {name} are not valid JSON."
        if not isinstance(arguments, dict):
            return f"ERROR: the arguments for {name} must be a JSON object."
        if name in CONFIRMED_TOOLS and self.config.runner.confirm_spend:
            if not self.confirm(name, arguments):
                return (
                    f"ERROR: the person did not allow this call to {name}; nothing was done. "
                    "Do not call it again unless they ask."
                )
        text, is_error = client.call(name, arguments)
        return f"ERROR: {text}" if is_error else text

    def ask(self, request: str) -> str:
        """Run one request to its answer; the answer is also said."""
        self.messages.append({"role": "user", "content": request})
        for _ in range(self.config.runner.max_steps):
            message = self.model.complete(self.messages, self.tools)
            calls = message.get("tool_calls") or []
            entry: dict[str, Any] = {"role": "assistant", "content": message.get("content") or ""}
            if calls:
                entry["tool_calls"] = calls
            self.messages.append(entry)
            if not calls:
                answer = message.get("content") or ""
                self.say(answer)
                return answer
            for call in calls:
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", ""),
                        "content": self._run_tool(call),
                    }
                )
        stop = (
            f"Stopped after {self.config.runner.max_steps} model calls (runner.max_steps) "
            "without an answer."
        )
        self.say(stop)
        return stop


def server_command(config_path: str, toolset: str) -> list[str]:
    """How the runner starts one toolset server: this package's own command, as MCP stdio."""
    return [sys.executable, "-m", "sdc_agents", "--config", config_path, "serve", toolset]


def start_clients(config: SDCAgentsConfig, config_path: str) -> list[ToolsetClient]:
    """Start the configured toolset servers; their stderr goes to a log in the cache."""
    unknown = [t for t in config.runner.toolsets if t not in TOOLSETS]
    for name in unknown:
        if name in REMOVED:
            raise RunnerError(f"runner.toolsets names '{name}'. {REMOVED[name]}")
    if unknown:
        raise RunnerError(
            f"runner.toolsets names unknown toolsets: {', '.join(unknown)}. "
            f"Valid: {', '.join(sorted(TOOLSETS))}"
        )
    log_dir = Path(config.cache.root)
    log_dir.mkdir(parents=True, exist_ok=True)
    clients: list[ToolsetClient] = []
    try:
        for name in config.runner.toolsets:
            log = open(log_dir / f"runner-{name}.log", "ab")
            client = ToolsetClient(name, server_command(config_path, name), log=log)
            clients.append(client)
            client.start()
    except Exception:
        for c in clients:
            c.close()
        raise
    return clients
