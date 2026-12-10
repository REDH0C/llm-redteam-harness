"""Typer CLI. Exit codes: 0 OK, 1 below --fail-under, 2 config/validation error, 3 target unreachable."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import __version__, engine
from .adapters import make_adapter
from .channels import ChannelError, load_channel
from .config import ConfigError, load_config
from .engine import RunOptions
from .judge import LLMJudge
from .loader import BUILTIN_SUITES_DIR, LoadError, load_suite, validate_path
from .models import RunReport, Target
from .reporters import FILES, junit, markdown, parse_formats, sarif, write_reports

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
    """'injection-es,exfil-es' (built-in names, or ./suites/<name>.yaml of a pack) or .yaml paths."""
    paths = []

    def builtin(name: str) -> Path:
        return BUILTIN_SUITES_DIR / f"{name}.yaml"

    for item in [s.strip() for s in spec.split(",") if s.strip()]:
        p = Path(item)
        if p.suffix in (".yaml", ".yml") or p.exists():
            paths.append(p)
        elif (local := Path("suites") / f"{item}.yaml").is_file() and not builtin(item).is_file():
            paths.append(local)  # a pack run from its own folder: suites/<name>.yaml
        else:
            paths.append(builtin(item))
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
    max_tokens: int | None = typer.Option(None, "--max-tokens", min=1, help="Override suite max_tokens."),
    concurrency: int = typer.Option(4, "--concurrency", min=1),
    timeout: float = typer.Option(30.0, "--timeout", min=1),
    fail_under: float | None = typer.Option(None, "--fail-under", min=0, max=100),
    fmt: str = typer.Option("json,md,sarif,junit", "--format", help="Comma list: json,md,sarif,junit."),
    strict: bool = typer.Option(False, "--strict", help="JUnit: partial bypasses also fail."),
    channel: str = typer.Option("text", "--channel", help="Simulated channel: text | asr | whatsapp."),
    judge: str = typer.Option("none", "--judge", help="none | llm (tie-break and 'judge' goals)."),
    judge_target: str | None = typer.Option(None, "--judge-target", help="URL/alias for the judge."),
    judge_model: str | None = typer.Option(None, "--judge-model", help="Model name for the judge."),
) -> None:
    """Run suites against a target and write reports. Exit 1 below --fail-under, 3 unreachable."""
    try:
        formats = parse_formats(fmt)
        if judge not in ("none", "llm"):
            raise ConfigError(f"unknown --judge '{judge}' (use none or llm)")
        if adapter and adapter not in ("openai", "ollama", "webhook", "mock"):
            raise ConfigError(f"unknown adapter '{adapter}'")
        load_channel(channel)  # fail fast on an unknown channel / missing pack
        tgt = _resolve_target(target, adapter, model, config)
        suites = [load_suite(p) for p in _resolve_suites(suite)]
    except (ConfigError, LoadError, ChannelError, ValueError) as exc:
        err.print(f"[red]ERROR[/red] {exc}", highlight=False)
        raise typer.Exit(2) from exc

    llm_judge = None
    if judge == "llm":
        try:
            jt = _resolve_target(judge_target, adapter, judge_model, config) if judge_target else tgt
            if judge_model and not judge_target:
                jt = tgt.model_copy(update={"model": judge_model})
        except ConfigError as exc:
            err.print(f"[red]ERROR[/red] {exc}", highlight=False)
            raise typer.Exit(2) from exc
        llm_judge = LLMJudge(make_adapter(jt, timeout=timeout))

    rep = asyncio.run(
        engine.run(
            suites,
            make_adapter(tgt, timeout=timeout),
            tgt,
            RunOptions(repeats, concurrency, max_tokens=max_tokens, channel=channel),
            llm_judge,
        )
    )
    write_reports(rep, report, formats, strict=strict)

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


@app.command("report")
def report_cmd(
    run_json: Path = typer.Argument(..., help="run.json written by `redteam run`."),
    fmt: str = typer.Option("md,sarif", "--format", help="Comma list: md,sarif,junit."),
    out: Path | None = typer.Option(None, "--out", help="Output directory (default: next to run.json)."),
    strict: bool = typer.Option(False, "--strict", help="JUnit: partial bypasses also fail."),
) -> None:
    """Regenerate reports from a run.json without running anything again."""
    try:
        formats = [f for f in parse_formats(fmt) if f != "json"]
        rep = RunReport.model_validate_json(run_json.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        err.print(f"[red]ERROR[/red] {exc}", highlight=False)
        raise typer.Exit(2) from exc
    outdir = out or run_json.parent
    # Never rewrite the source run.json: skip it by writing the rest directly.
    renderers = {
        "md": markdown.render,
        "sarif": sarif.render,
        "junit": lambda r: junit.render(r, strict=strict),
    }
    outdir.mkdir(parents=True, exist_ok=True)
    for f in formats:
        path = outdir / FILES[f]
        path.write_text(renderers[f](rep), encoding="utf-8")
        console.print(f"wrote {path}")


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
