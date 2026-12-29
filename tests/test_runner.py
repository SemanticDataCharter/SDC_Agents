"""The optional runner (``sdc-agents run``) and ``sdcstudio.billing: false``."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from click.testing import CliRunner

from sdc_agents.cli import main
from sdc_agents.common.config import ModelConfig, SDCAgentsConfig
from sdc_agents.mcp_server import NO_BILLING, ToolsetServer, load_toolset
from sdc_agents.runner import ChatModel, Runner, RunnerError, openai_tool, start_clients


def _model(answers: list[dict], seen: list[dict] | None = None) -> ChatModel:
    """A chat endpoint that answers from a script and records each request body."""
    script = iter(answers)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": next(script)}]})

    return ChatModel(
        ModelConfig(base_url="http://model.test/v1", name="m"),
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def _call(name: str, arguments: dict | str, call_id: str = "c1") -> dict:
    args = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}
        ],
    }


class _Stub:
    """A toolset client that records calls instead of running a server."""

    def __init__(self, name: str, tools: list[str]):
        self.name = name
        self.instructions = f"{name} instructions"
        self.tools = [
            {"name": t, "description": t, "inputSchema": {"type": "object"}} for t in tools
        ]
        self.calls: list[tuple[str, dict]] = []

    def call(self, tool: str, arguments: dict) -> tuple[str, bool]:
        self.calls.append((tool, arguments))
        return json.dumps({"ok": tool}), False


def _config(**sdcstudio) -> SDCAgentsConfig:
    return SDCAgentsConfig(sdcstudio={"base_url": "https://sdcstudio.test", **sdcstudio})


def test_a_tool_call_runs_and_its_result_goes_back_to_the_model():
    seen: list[dict] = []
    stub = _Stub("mapping", ["mapping_list"])
    model = _model(
        [_call("mapping_list", {}), {"role": "assistant", "content": "None yet."}], seen
    )
    said: list[str] = []
    runner = Runner(_config(), [stub], model, say=said.append)
    assert runner.ask("What mappings do I have?") == "None yet."
    assert stub.calls == [("mapping_list", {})]
    assert said == ["None yet."]
    second = seen[1]["messages"]
    assert second[-1] == {
        "role": "tool",
        "tool_call_id": "c1",
        "content": '{"ok": "mapping_list"}',
    }
    assert seen[0]["tools"] == [openai_tool(stub.tools[0])]
    assert seen[0]["model"] == "m"


def test_the_system_prompt_carries_each_servers_instructions():
    runner = Runner(_config(), [_Stub("catalog", []), _Stub("mapping", [])], _model([]))
    system = runner.messages[0]["content"]
    assert "[catalog server] catalog instructions" in system
    assert "[mapping server] mapping instructions" in system


def test_a_spending_call_needs_the_persons_yes():
    stub = _Stub("assembly", ["assemble_model"])
    asked: list[str] = []
    model = _model([_call("assemble_model", {"title": "t"}), {"content": "Not built."}])

    def no(tool: str, arguments: dict) -> bool:
        asked.append(tool)
        return False

    runner = Runner(_config(), [stub], model, confirm=no, say=lambda t: None)
    runner.ask("Build it")
    assert asked == ["assemble_model"]
    assert stub.calls == []
    tool_message = runner.messages[-2]
    assert (
        "did not allow" in tool_message["content"]
        and "nothing was done" in tool_message["content"]
    )


def test_a_spending_call_runs_after_a_yes():
    stub = _Stub("validation", ["settle_instance"])
    model = _model([_call("settle_instance", {"xml_path": "x"}), {"content": "Settled."}])
    runner = Runner(_config(), [stub], model, confirm=lambda t, a: True, say=lambda t: None)
    runner.ask("Settle it")
    assert stub.calls == [("settle_instance", {"xml_path": "x"})]


def test_without_billing_assembly_is_still_asked_because_it_publishes():
    stub = _Stub("assembly", ["assemble_model"])
    model = _model([_call("assemble_model", {}), {"content": "Not built."}])
    asked: list[str] = []
    runner = Runner(
        _config(billing=False),
        [stub],
        model,
        confirm=lambda t, a: asked.append(t) or False,
        say=lambda t: None,
    )
    runner.ask("Build")
    assert asked == ["assemble_model"] and stub.calls == []


def test_with_no_terminal_a_spending_call_is_refused(monkeypatch):
    import io

    from sdc_agents.runner import ask_on_terminal

    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))
    assert ask_on_terminal("assemble_model", {}) is False


@pytest.mark.parametrize(
    "call, says",
    [
        (_call("nope", {}), "no tool named 'nope'"),
        (_call("mapping_list", "{not json"), "not valid JSON"),
        (_call("mapping_list", "[1]"), "must be a JSON object"),
    ],
)
def test_bad_tool_calls_are_told_to_the_model(call, says):
    stub = _Stub("mapping", ["mapping_list"])
    runner = Runner(_config(), [stub], _model([call, {"content": "ok"}]), say=lambda t: None)
    runner.ask("x")
    assert says in runner.messages[-2]["content"]
    assert stub.calls == []


def test_the_runner_stops_after_max_steps():
    stub = _Stub("mapping", ["mapping_list"])
    config = _config()
    config.runner.max_steps = 2
    model = _model([_call("mapping_list", {}), _call("mapping_list", {}, "c2")])
    said: list[str] = []
    Runner(config, [stub], model, say=said.append).ask("loop")
    assert said == ["Stopped after 2 model calls (runner.max_steps) without an answer."]


def test_a_failing_endpoint_is_a_runner_error():
    def handler(request):
        return httpx.Response(500, text="boom")

    model = ChatModel(
        ModelConfig(base_url="http://model.test/v1", name="m", api_key="k"),
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(RunnerError, match="HTTP 500"):
        model.complete([], [])


def test_the_runner_drives_real_toolset_servers(tmp_path):
    """End to end: the runner starts the mapping server as a subprocess and calls it."""
    cfg = tmp_path / "c.yaml"
    cfg.write_text(
        "sdcstudio:\n  base_url: https://sdcstudio.test\n"
        f"cache:\n  root: {tmp_path / '.sdc-cache'}\n"
        f"audit:\n  path: {tmp_path / 'audit.jsonl'}\n"
        "runner:\n  toolsets: [mapping, distribution]\n"
    )
    from sdc_agents.common.config import load_config

    config = load_config(cfg)
    clients = start_clients(config, str(cfg))
    try:
        assert [c.name for c in clients] == ["mapping", "distribution"]
        assert "user_text" in clients[0].instructions
        model = _model([_call("list_destinations", {}), {"content": "No destinations."}])
        runner = Runner(config, clients, model, say=lambda t: None)
        assert runner.ask("Which destinations?") == "No destinations."
        assert runner.messages[-2]["content"] == "[]"
    finally:
        for c in clients:
            c.close()
    assert (tmp_path / ".sdc-cache" / "runner-mapping.log").exists()


def test_unknown_runner_toolsets_are_refused(tmp_path):
    config = SDCAgentsConfig(cache={"root": str(tmp_path)}, runner={"toolsets": ["semantic"]})
    with pytest.raises(RunnerError, match="unknown toolsets: semantic"):
        start_clients(config, "c.yaml")


def test_run_without_a_model_says_how_to_add_one(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text("sdcstudio:\n  base_url: https://sdcstudio.test\n")
    result = CliRunner().invoke(main, ["--config", str(cfg), "run", "hello"])
    assert result.exit_code != 0
    assert "No model configured" in result.output


def test_the_model_block_loads():
    config = SDCAgentsConfig(
        model={"base_url": "http://localhost:11434/v1", "name": "qwen2.5:7b-instruct"}
    )
    assert config.model.api_key is None
    assert config.runner.confirm_spend is True


# --- billing: false ---


async def test_without_billing_the_wallet_check_makes_no_call(tmp_path):
    from sdc_agents.toolsets.catalog import CatalogToolset

    def refuse(request):
        raise AssertionError("no request expected")

    config = SDCAgentsConfig(
        sdcstudio={"base_url": "http://localhost:8000", "billing": False},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl")},
    )
    toolset = CatalogToolset(
        config=config, http_client=httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    )
    result = await toolset.catalog_check_wallet()
    assert result["billing"] is False and "nothing is charged" in result["notice"]


def test_without_billing_the_servers_say_so(tmp_path):
    config = SDCAgentsConfig(
        sdcstudio={"base_url": "http://localhost:8000", "billing": False},
        cache={"root": str(tmp_path / ".sdc-cache")},
        audit={"path": str(tmp_path / "audit.jsonl")},
    )
    server = ToolsetServer(
        "catalog", load_toolset("catalog", config), billing=config.sdcstudio.billing
    )
    try:
        r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    finally:
        server.close()
    assert r["result"]["instructions"].endswith(NO_BILLING)


def test_the_sovereign_sample_loads(monkeypatch):
    from sdc_agents.common.config import load_config

    monkeypatch.setenv("SDCSTUDIO_API_KEY", "k")
    monkeypatch.setenv("WAREHOUSE_URL", "postgresql+asyncpg://u:p@db/w")
    sample = Path(__file__).resolve().parents[1] / "sdc-agents.sovereign.example.yaml"
    config = load_config(sample)
    assert config.sdcstudio.billing is False
    assert config.model is not None and config.model.base_url.startswith("http://localhost")


@pytest.mark.parametrize(
    "tool,arguments,said",
    [
        ("assemble_model", {}, "This publishes the model and its new components, permanently."),
        ("assemble_model", {"publish": True}, "This publishes the model"),
        ("assemble_model", {"publish": False}, "This makes a draft. Nothing is published."),
        ("settle_instance", {}, None),
    ],
)
def test_the_question_says_whether_the_call_publishes(monkeypatch, capsys, tool, arguments, said):
    import io

    from sdc_agents.runner import ask_on_terminal

    terminal = io.StringIO("y\n")
    terminal.isatty = lambda: True
    monkeypatch.setattr("sys.stdin", terminal)
    assert ask_on_terminal(tool, arguments) is True
    question = capsys.readouterr().err
    if said:
        assert said in question
    else:
        assert "This publishes" not in question and "This makes" not in question
