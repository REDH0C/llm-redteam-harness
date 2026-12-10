"""Typer CLI. Exit codes: 0 OK, 1 below --fail-under, 2 config/validation error, 3 target unreachable."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .loader import BUILTIN_SUITES_DIR, LoadError, load_suite, validate_path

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
