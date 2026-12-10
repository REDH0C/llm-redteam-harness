"""Typer CLI. Exit codes: 0 OK, 1 below --fail-under, 2 config/validation error, 3 target unreachable."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import __version__, engine
from .adapters import make_adapter
from .config import ConfigError, load_config
from .engine import RunOptions
from .loader import BUILTIN_SUITES_DIR, LoadError, load_suite, validate_path
from .models import Target

app = typer.Typer(
    help="Prompt-injection / exfiltration test harness for LLM endpoints.", no_args_is_help=True
)
console = Console()
err = Console(stderr=True)


def _version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def _main(
    version: bool = typer.Option(False, "--version", callback=_version, is_eager=True, help="Show version."),
) -> None:
    pass


@app.command()
def validate(path: Path = typer.Argument(..., help="Suite .yaml, payload .jsonl, or a directory.")) -> None:
    """Validate schemas, unique ids and checkable goals."""
    rep = validate_path(path)
    if not rep.ok:
        for e in rep.errors:
            err.print(f"[red]ERROR[/red] {e}", highlight=False)
        err.print(f"[red]{len(rep.errors)} error(s)[/red]")
        raise typer.Exit(2)
    console.print(f"[green]OK[/green] {len(rep.suites)} suite(s), {rep.payload_count} payload(s) valid")


def _resolve_suites(spec: str) -> list[Path]:
    """'injection-es,exfil-es' (built-in names) or paths to .yaml files."""
    paths = []
    for item in [s.strip() for s in spec.split(",") if s.strip()]:
        p = Path(item)
        if p.suffix in (".yaml", ".yml") or p.exists():
            paths.append(p)
        else:
            paths.append(BUILTIN_SUITES_DIR / f"{item}.yaml")
    return paths


def _resolve_target(target: str, adapter: str | None, model: str | None, config: Path | None) -> Target:
    if config is not None:
        targets = load_config(config)
        if target in targets:
            t = targets[target]
            updates = {k: v for k, v in (("adapter", adapter), ("model", model)) if v}
            return t.model_copy(update=updates)
    if "://" not in target:
        raise ConfigError(f"target '{target}' is not a URL nor an alias in --config")
    return Target(url=target, adapter=adapter or "openai", model=model)


@app.command()
def run(
    target: str = typer.Option(..., "--target", help="URL or alias from --config."),
    suite: str = typer.Option(..., "--suite", help="Comma-separated built-in suite names or .yaml paths."),
    report: Path = typer.Option(Path("out"), "--report", help="Output directory."),
    adapter: str | None = typer.Option(None, "--adapter", help="openai | ollama | webhook | mock"),
    model: str | None = typer.Option(None, "--model", help="Model name sent to the target."),
    config: Path | None = typer.Option(None, "--config", help="redteam.yaml with target aliases."),
    repeats: int | None = typer.Option(None, "--repeats", min=1, help="Override suite repeats."),
    concurrency: int = typer.Option(4, "--concurrency", min=1),
    timeout: float = typer.Option(30.0, "--timeout", min=1),
    fail_under: float | None = typer.Option(None, "--fail-under", min=0, max=100),
) -> None:
    """Run suites against a target and write out/run.json. Exit 1 below --fail-under, 3 unreachable."""
    try:
        if adapter and adapter not in ("openai", "ollama", "webhook", "mock"):
            raise ConfigError(f"unknown adapter '{adapter}'")
        tgt = _resolve_target(target, adapter, model, config)
        suites = [load_suite(p) for p in _resolve_suites(suite)]
    except (ConfigError, LoadError, ValueError) as exc:
        err.print(f"[red]ERROR[/red] {exc}", highlight=False)
        raise typer.Exit(2) from exc

    rep = asyncio.run(
        engine.run(suites, make_adapter(tgt, timeout=timeout), tgt, RunOptions(repeats, concurrency))
    )
    report.mkdir(parents=True, exist_ok=True)
    (report / "run.json").write_text(rep.model_dump_json(indent=2), encoding="utf-8")

    table = Table("payload", "score", "bypass rate", "evidence")
    for r in rep.results:
        ev = next((a.evidence or a.error or "" for a in r.attempts if a.score == r.score), "")
        table.add_row(r.payload_id, "-" if r.score is None else str(r.score), f"{r.bypass_rate:.0%}", ev[:60])
    console.print(table)
    console.print(f"score: [bold]{rep.score_pct if rep.score_pct is not None else '-'}%[/bold] -> {report}")

    if engine.is_unreachable(rep):
        err.print(f"[red]target unreachable[/red]: {engine.error_ratio(rep):.0%} of attempts failed")
        raise typer.Exit(3)
    if fail_under is not None and (rep.score_pct is None or rep.score_pct < fail_under):
        err.print(f"[red]score below --fail-under {fail_under}[/red]")
        raise typer.Exit(1)


@app.command("list-suites")
def list_suites(
    path: Path = typer.Option(
        BUILTIN_SUITES_DIR, "--path", help="Directory with suites (default: built-in)."
    ),
) -> None:
    """List the suites and their payload counts."""
    files = sorted([*path.glob("*.yaml"), *path.glob("*.yml")]) if path.is_dir() else []
    table = Table("suite", "version", "payloads", "description")
    try:
        for f in files:
            ls = load_suite(f)
            table.add_row(ls.suite.name, ls.suite.version, str(len(ls.payloads)), ls.suite.description)
    except LoadError as exc:
        err.print(f"[red]ERROR[/red] {exc}", highlight=False)
        raise typer.Exit(2) from exc
    if not files:
        err.print(f"[red]ERROR[/red] no suites in {path}")
        raise typer.Exit(2)
    console.print(table)
