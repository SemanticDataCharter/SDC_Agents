"""CLI entry point for sdc-agents.

Provides subcommands for serving toolsets as MCP servers, printing their
manifests, inspecting audit logs, displaying configuration info, and
validating config files.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import click

from sdc_agents.manifest import TOOLSETS

#: Kept for code that imported it; the toolset servers are ``sdc_agents.manifest.TOOLSETS``.
AGENT_REGISTRY = TOOLSETS

_VALID_TOOLSETS = ", ".join(sorted(TOOLSETS))


def _load_toolset(name: str, config):
    """Import and instantiate a toolset."""
    from sdc_agents.mcp_server import load_toolset

    return load_toolset(name, config)


def _parse_duration(duration: str) -> timedelta:
    """Parse a duration string like '24h', '7d', '30m' into a timedelta."""
    match = re.fullmatch(r"(\d+)([hdm])", duration.strip().lower())
    if not match:
        raise click.BadParameter(
            f"Invalid duration '{duration}'. Use format like '24h', '7d', or '30m'."
        )
    value, unit = int(match.group(1)), match.group(2)
    if unit == "h":
        return timedelta(hours=value)
    if unit == "d":
        return timedelta(days=value)
    return timedelta(minutes=value)


@click.group()
@click.option(
    "--config",
    default=None,
    envvar="SDC_AGENTS_CONFIG",
    type=click.Path(),
    help="Path to sdc-agents.yaml config file.  [default: sdc-agents.yaml]",
)
@click.pass_context
def main(ctx: click.Context, config: str | None) -> None:
    """SDC Agents: purpose-scoped toolsets for SDC4 data operations, served over MCP."""
    ctx.ensure_object(dict)
    ctx.obj["config_path"] = config or "sdc-agents.yaml"


# ---------------------------------------------------------------------------
# serve
# ---------------------------------------------------------------------------


@main.command()
@click.argument("toolset", required=False, metavar="TOOLSET")
@click.pass_context
def serve(ctx: click.Context, toolset: str | None) -> None:
    """Serve one toolset as an MCP server over stdio.

    TOOLSET is one of: assembly, catalog, distribution, generator,
    introspect, knowledge, mapping, validation, vocabulary.
    """
    if toolset is None:
        raise click.ClickException(f"Name the toolset to serve. Valid: {_VALID_TOOLSETS}")
    if toolset not in TOOLSETS:
        raise click.ClickException(f"Unknown toolset '{toolset}'. Valid: {_VALID_TOOLSETS}")

    from sdc_agents.common.config import load_config

    try:
        config = load_config(ctx.obj["config_path"])
    except (FileNotFoundError, KeyError) as exc:
        raise click.ClickException(str(exc)) from exc

    from sdc_agents.mcp_server import serve_stdio

    if toolset == "vocabulary":
        from sdc_agents.toolsets.vocabulary import DEPRECATED

        click.echo(DEPRECATED, err=True)
    serve_stdio(toolset, config)


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


@main.command()
@click.argument("request", required=False)
@click.pass_context
def run(ctx: click.Context, request: str | None) -> None:
    """Drive the toolsets with your own model, without an MCP client.

    Talks to the OpenAI-compatible endpoint under ``model:`` in the config
    (Ollama, vLLM, NVIDIA NIM, LM Studio, a hosted provider). With REQUEST,
    answers it and exits; without, reads requests from the terminal until
    end of input. Asks before any call that spends credits or publishes.
    """
    from sdc_agents.common.config import load_config
    from sdc_agents.runner import ChatModel, Runner, RunnerError, start_clients

    config_path = ctx.obj["config_path"]
    try:
        config = load_config(config_path)
    except (FileNotFoundError, KeyError) as exc:
        raise click.ClickException(str(exc)) from exc
    if config.model is None:
        raise click.ClickException(
            "No model configured. Add a model: block (base_url, name, optional api_key) "
            "pointing at an OpenAI-compatible endpoint, or use your own MCP client instead."
        )
    try:
        clients = start_clients(config, str(Path(config_path).resolve()))
    except RunnerError as exc:
        raise click.ClickException(str(exc)) from exc
    model = ChatModel(config.model)
    runner = Runner(config, clients, model)
    try:
        if request is not None:
            runner.ask(request)
            return
        click.echo(
            f"sdc-agents run: {config.model.name} with {', '.join(c.name for c in clients)}. "
            "Ctrl-D to stop.",
            err=True,
        )
        while True:
            click.echo("> ", nl=False, err=True)
            line = sys.stdin.readline()
            if not line:
                break
            if line.strip():
                runner.ask(line.strip())
    except RunnerError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        for c in clients:
            c.close()
        model.close()


# ---------------------------------------------------------------------------
# vocabulary
# ---------------------------------------------------------------------------


def _vocabulary_config(ctx: click.Context):
    from sdc_agents.common.config import load_config

    try:
        return load_config(ctx.obj["config_path"])
    except (FileNotFoundError, KeyError) as exc:
        raise click.ClickException(str(exc)) from exc


def _vocabulary_tool(ctx: click.Context, tool: str, **arguments) -> None:
    from sdc_agents.toolsets.vocabulary import VocabularyToolset

    async def go():
        toolset = VocabularyToolset(config=_vocabulary_config(ctx))
        try:
            return await getattr(toolset, tool)(**arguments)
        finally:
            await toolset.close()

    try:
        result = asyncio.run(go())
    except (ValueError, LookupError, PermissionError, FileNotFoundError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, indent=2, ensure_ascii=False))


@main.group()
def vocabulary() -> None:
    """Deprecated: build a SKOS vocabulary from terms certified in NVIDIA Auto Ontology.

    Goes away in 4.13.0. OntoDraft replaces it.
    """
    from sdc_agents.toolsets.vocabulary import DEPRECATED

    click.echo(DEPRECATED, err=True)


@vocabulary.command("refresh")
@click.pass_context
def vocabulary_refresh(ctx: click.Context) -> None:
    """Read every term from Auto Ontology."""
    _vocabulary_tool(ctx, "vocabulary_refresh")


@vocabulary.command("list")
@click.option(
    "--show",
    type=click.Choice(["all", "included", "candidates", "changed"]),
    default="all",
    show_default=True,
)
@click.pass_context
def vocabulary_list(ctx: click.Context, show: str) -> None:
    """List the terms from the last refresh."""
    _vocabulary_tool(ctx, "vocabulary_list", show=show)


@vocabulary.command("include")
@click.argument("term_ids", nargs=-1, required=True)
@click.pass_context
def vocabulary_include(ctx: click.Context, term_ids: tuple[str, ...]) -> None:
    """Include terms (minting their IRIs the first time)."""
    _vocabulary_tool(ctx, "vocabulary_include", term_ids=list(term_ids), include=True)


@vocabulary.command("exclude")
@click.argument("term_ids", nargs=-1, required=True)
@click.pass_context
def vocabulary_exclude(ctx: click.Context, term_ids: tuple[str, ...]) -> None:
    """Leave terms out (their IRIs stay reserved)."""
    _vocabulary_tool(ctx, "vocabulary_include", term_ids=list(term_ids), include=False)


@vocabulary.command("check")
@click.pass_context
def vocabulary_check(ctx: click.Context) -> None:
    """Run the checks the export needs."""
    _vocabulary_tool(ctx, "vocabulary_check")


@vocabulary.command("export")
@click.pass_context
def vocabulary_export(ctx: click.Context) -> None:
    """Write .sdc-cache/vocabulary/vocabulary.ttl if every check passes."""
    _vocabulary_tool(ctx, "vocabulary_export")


def _at_a_terminal() -> bool:
    """A person's confirmation is asked at a terminal; piped input is not a person."""
    return sys.stdin.isatty()


def _person_confirms(ctx: click.Context, shown: dict, question: str, action) -> None:
    if not _at_a_terminal():
        raise click.ClickException(
            "This is a person's decision: run it at a terminal. Nothing recorded."
        )
    for label, value in shown.items():
        click.echo(f"{label + ':':<12}{value}")
    if not click.confirm(question, default=False):
        raise click.ClickException("Nothing recorded.")
    try:
        result = action()
    except (ValueError, LookupError, FileNotFoundError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(result, indent=2))


def _tables(source: dict) -> str:
    """The tables a term came from, for the person at the terminal."""
    schemas, tables = source.get("schemas") or [], source.get("tables") or []
    if len(schemas) == 1:
        tables = [f"{schemas[0]}.{table}" for table in tables]
    return ", ".join(tables) or "(not known)"


def _term(config, ao_id: str) -> dict:
    from sdc_agents.toolsets.vocabulary import VocabularyState

    try:
        term = VocabularyState(config).snapshot()["terms"].get(ao_id)
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc
    if term is None:
        raise click.ClickException(f"Term {ao_id} is not in the last refresh.")
    return term


@vocabulary.command("clear-definition")
@click.argument("term_id")
@click.pass_context
def vocabulary_clear_definition(ctx: click.Context, term_id: str) -> None:
    """You have read this definition, which contains a sample value, and it may leave."""
    from sdc_agents.toolsets.vocabulary import clear_definition

    config = _vocabulary_config(ctx)
    term = _term(config, term_id)
    _person_confirms(
        ctx,
        {"Name": term["name"], "Definition": term["description"]},
        "This definition contains a sample value of one of its columns. May it leave?",
        lambda: clear_definition(config, term_id),
    )


@vocabulary.command("confirm-pii")
@click.argument("term_id")
@click.pass_context
def vocabulary_confirm_pii(ctx: click.Context, term_id: str) -> None:
    """This PII-tagged term's label and definition may leave."""
    from sdc_agents.toolsets.vocabulary import confirm_pii

    config = _vocabulary_config(ctx)
    term = _term(config, term_id)
    _person_confirms(
        ctx,
        {"Name": term["name"], "Definition": term["description"]},
        "This term or one of its attributes is tagged PII. May its label and definition leave?",
        lambda: confirm_pii(config, term_id),
    )


@vocabulary.command("rebind")
@click.argument("iri")
@click.argument("term_id")
@click.pass_context
def vocabulary_rebind(ctx: click.Context, iri: str, term_id: str) -> None:
    """Bind an IRI whose term left Auto Ontology to the term that replaced it."""
    from sdc_agents.toolsets.vocabulary import VocabularyState, rebind

    config = _vocabulary_config(ctx)
    term = _term(config, term_id)
    entry = VocabularyState(config).registry()["entries"].get(iri) or {}
    _person_confirms(
        ctx,
        {
            "IRI": iri,
            "Was": entry.get("exported_label") or "(never exported)",
            "From": _tables(entry),
            "Now": f"{term['name']}: {term['description'] or '(no definition)'}",
            "Now from": _tables(term),
        },
        "Is the new term the same meaning, so the IRI moves to it?",
        lambda: rebind(config, iri, term_id),
    )


@vocabulary.command("dismiss")
@click.argument("iri")
@click.pass_context
def vocabulary_dismiss(ctx: click.Context, iri: str) -> None:
    """Leave out an IRI whose term left Auto Ontology (exported deprecated if exported before)."""
    from sdc_agents.toolsets.vocabulary import VocabularyState, dismiss

    config = _vocabulary_config(ctx)
    entry = VocabularyState(config).registry()["entries"].get(iri) or {}
    _person_confirms(
        ctx,
        {"IRI": iri, "Was": entry.get("exported_label") or "(never exported)"},
        "Leave this IRI out? It stays reserved, and is exported deprecated if it was exported.",
        lambda: dismiss(config, iri),
    )


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------


@main.command("manifest")
@click.argument("toolset", required=False, metavar="TOOLSET")
@click.option("--hash", "hash_only", is_flag=True, help="Print only the SHA-256.")
def manifest_cmd(toolset: str | None, hash_only: bool) -> None:
    """Print the MCP tools and instructions each server serves, with their SHA-256.

    With TOOLSET, only that server's; no network call and no config needed.
    """
    from sdc_agents import __version__
    from sdc_agents.manifest import all_manifests, manifest, manifest_hash

    if toolset is not None and toolset not in TOOLSETS:
        raise click.ClickException(f"Unknown toolset '{toolset}'. Valid: {_VALID_TOOLSETS}")
    if toolset is not None:
        if hash_only:
            click.echo(manifest_hash(toolset))
            return
        data = {
            "version": __version__,
            "toolset": toolset,
            "manifest_hash": manifest_hash(toolset),
            "manifest": manifest(toolset),
        }
    elif hash_only:
        for name in sorted(TOOLSETS):
            click.echo(f"{manifest_hash(name)}  {name}")
        return
    else:
        data = {"version": __version__, "manifests": all_manifests()}
    click.echo(json.dumps(data, indent=2, ensure_ascii=False))


# ---------------------------------------------------------------------------
# audit
# ---------------------------------------------------------------------------


@main.group()
def audit() -> None:
    """Inspect the structured audit log."""


@audit.command("show")
@click.option("--agent", default=None, help="Filter by agent name.")
@click.option("--tool", default=None, help="Filter by tool name.")
@click.option(
    "--last", default=None, metavar="DURATION", help="Show records within duration (e.g. 24h, 7d)."
)
@click.option("--limit", default=50, show_default=True, help="Maximum records to display.")
@click.option(
    "--audit-path", default=None, type=click.Path(), help="Audit log path (overrides config)."
)
@click.pass_context
def audit_show(
    ctx: click.Context,
    agent: str | None,
    tool: str | None,
    last: str | None,
    limit: int,
    audit_path: str | None,
) -> None:
    """Display audit log records with optional filters."""
    # Resolve audit path
    log_path: str | None = audit_path
    if log_path is None:
        from sdc_agents.common.config import load_config

        try:
            config = load_config(ctx.obj["config_path"])
            log_path = config.audit.path
        except (FileNotFoundError, KeyError):
            log_path = ".sdc-cache/audit.jsonl"

    path = Path(log_path)
    if not path.exists():
        click.echo(f"No audit log found at {path}")
        return

    # Parse time filter
    cutoff: datetime | None = None
    if last is not None:
        try:
            delta = _parse_duration(last)
        except click.BadParameter as exc:
            raise click.ClickException(str(exc)) from exc
        cutoff = datetime.now(timezone.utc) - delta

    # Read and filter records
    records: list[dict] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue

        if agent and record.get("agent") != agent:
            continue
        if tool and record.get("tool") != tool:
            continue
        if cutoff:
            ts_str = record.get("timestamp", "")
            try:
                ts = datetime.fromisoformat(ts_str)
                if ts < cutoff:
                    continue
            except (ValueError, TypeError):
                continue

        records.append(record)

    if not records:
        click.echo("No matching audit records.")
        return

    # Display last N records
    for rec in records[-limit:]:
        click.echo("---")
        click.echo(f"  timestamp : {rec.get('timestamp', '?')}")
        click.echo(f"  agent     : {rec.get('agent', '?')}")
        click.echo(f"  tool      : {rec.get('tool', '?')}")
        click.echo(f"  duration  : {rec.get('duration_ms', '?')} ms")
        inputs = rec.get("inputs", {})
        if isinstance(inputs, dict):
            click.echo(f"  inputs    : {', '.join(inputs.keys()) or '(none)'}")
        else:
            click.echo(f"  inputs    : {inputs}")


# ---------------------------------------------------------------------------
# info
# ---------------------------------------------------------------------------


@main.command()
@click.pass_context
def info(ctx: click.Context) -> None:
    """Display configuration summary and toolset inventory."""
    from sdc_agents.common.config import load_config

    config_path = ctx.obj["config_path"]
    try:
        config = load_config(config_path)
    except (FileNotFoundError, KeyError) as exc:
        raise click.ClickException(f"Cannot load config: {exc}") from exc

    click.echo(f"Config      : {config_path}")
    click.echo(f"Cache root  : {config.cache.root}")
    click.echo(f"Output dir  : {config.output.directory}")
    click.echo(f"Audit path  : {config.audit.path}")
    click.echo()

    from sdc_agents.manifest import manifest

    click.echo(f"Toolsets ({len(TOOLSETS)}), each served with 'sdc-agents serve <toolset>':")
    for name in sorted(TOOLSETS):
        count = len(manifest(name)["tools"])
        click.echo(f"  {name:16s} {count} tools")
    click.echo()

    # Datasources
    if config.datasources:
        click.echo(f"Datasources ({len(config.datasources)}):")
        for name, ds in config.datasources.items():
            click.echo(f"  {name:20s} type={ds.type}")
    else:
        click.echo("Datasources: (none)")
    click.echo()

    # Destinations
    if config.destinations:
        click.echo(f"Destinations ({len(config.destinations)}):")
        for name, dest in config.destinations.items():
            endpoint = dest.endpoint or dest.path or ""
            click.echo(f"  {name:20s} type={dest.type}  endpoint={endpoint}")
    else:
        click.echo("Destinations: (none)")


# ---------------------------------------------------------------------------
# validate-config
# ---------------------------------------------------------------------------


@main.command("validate-config")
@click.pass_context
def validate_config(ctx: click.Context) -> None:
    """Validate the configuration file and report errors."""
    from pydantic import ValidationError

    from sdc_agents.common.config import load_config

    config_path = ctx.obj["config_path"]
    try:
        load_config(config_path)
    except FileNotFoundError:
        click.echo(f"Error: config file not found: {config_path}", err=True)
        sys.exit(1)
    except KeyError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    except ValidationError as exc:
        click.echo(f"Error: config validation failed:\n{exc}", err=True)
        sys.exit(1)
    except Exception as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    click.echo(f"Config OK: {config_path}")
