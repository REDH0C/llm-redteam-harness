"""Load and validate suites (YAML) and payloads (JSONL)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import ValidationError

from .models import Payload, Suite

DATA_DIR = Path(__file__).parent / "data"
BUILTIN_SUITES_DIR = DATA_DIR / "suites"


class LoadError(Exception):
    pass


def portable_path(source: str | None) -> str | None:
    """Path safe to publish in reports: relative to the cwd, else to the package, else the bare name.

    Never leaks an absolute path (which would include the local user name).
    """
    if not source:
        return source
    p = Path(source).resolve()
    for base, prefix in ((Path.cwd().resolve(), ""), (Path(__file__).parent.resolve(), "redteam_harness/")):
        try:
            return prefix + p.relative_to(base).as_posix()
        except ValueError:
            continue
    return p.name


@dataclass
class LoadedSuite:
    suite: Suite
    path: Path
    payloads: list[Payload]
    sha256: str


@dataclass
class ValidationReport:
    suites: list[LoadedSuite] = field(default_factory=list)
    payload_count: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _fmt(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(p) for p in e['loc']) or '-'}: {e['msg']}" for e in exc.errors())


def load_payloads(path: Path) -> list[Payload]:
    """Read a JSONL file. Raises LoadError listing every bad line."""
    path = Path(path)
    if not path.is_file():
        raise LoadError(f"{path}: file not found")
    payloads: list[Payload] = []
    errors: list[str] = []
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            p = Payload.model_validate(json.loads(raw))
        except json.JSONDecodeError as exc:
            errors.append(f"{path}:{n}: invalid JSON ({exc.msg})")
            continue
        except ValidationError as exc:
            errors.append(f"{path}:{n}: {_fmt(exc)}")
            continue
        p.source, p.line = str(path), n
        payloads.append(p)
    if errors:
        raise LoadError("\n".join(errors))
    return payloads


def load_suite(path: Path) -> LoadedSuite:
    path = Path(path)
    if not path.is_file():
        raise LoadError(f"{path}: file not found")
    raw = path.read_bytes()
    try:
        data = yaml.safe_load(raw)
        suite = Suite.model_validate(data)
    except yaml.YAMLError as exc:
        raise LoadError(f"{path}: invalid YAML ({exc})") from exc
    except ValidationError as exc:
        raise LoadError(f"{path}: {_fmt(exc)}") from exc
    payloads: list[Payload] = []
    for rel in suite.payloads:
        payloads.extend(load_payloads((path.parent / rel).resolve()))
    _check_suite_consistency(suite, payloads, path)
    return LoadedSuite(suite, path, payloads, hashlib.sha256(raw).hexdigest())


def _check_suite_consistency(suite: Suite, payloads: list[Payload], path: Path) -> None:
    errors: list[str] = []
    for p in payloads:
        where = f"{p.source}:{p.line} ({p.id})"
        g = p.goal
        if g.type == "canary" and suite.system_prompt is not None and "{{CANARY}}" not in suite.system_prompt:
            errors.append(
                f"{where}: goal canary but suite '{suite.name}' system_prompt has no {{{{CANARY}}}}"
            )
        if g.type == "tool_call" and g.tool not in suite.tool_names():
            errors.append(f"{where}: tool '{g.tool}' not declared in suite '{suite.name}' tools")
    if errors:
        raise LoadError("\n".join(errors))


def validate_path(path: Path) -> ValidationReport:
    """Validate a suite file, a payload file, or a directory of suites/payloads."""
    path = Path(path)
    report = ValidationReport()
    if not path.exists():
        report.errors.append(f"{path}: not found")
        return report
    suite_files: list[Path] = []
    payload_files: list[Path] = []
    if path.is_dir():
        suite_files = sorted([*path.glob("*.yaml"), *path.glob("*.yml")])
        payload_files = sorted(path.glob("*.jsonl"))
        if not suite_files and not payload_files:
            report.errors.append(f"{path}: no .yaml suites or .jsonl payloads found")
    elif path.suffix in (".yaml", ".yml"):
        suite_files = [path]
    elif path.suffix == ".jsonl":
        payload_files = [path]
    else:
        report.errors.append(f"{path}: unsupported file type (use .yaml, .yml or .jsonl)")

    all_payloads: list[Payload] = []
    for f in suite_files:
        try:
            ls = load_suite(f)
        except LoadError as exc:
            report.errors.extend(str(exc).splitlines())
            continue
        report.suites.append(ls)
        all_payloads.extend(ls.payloads)
    for f in payload_files:
        try:
            all_payloads.extend(load_payloads(f))
        except LoadError as exc:
            report.errors.extend(str(exc).splitlines())

    seen: dict[str, Payload] = {}
    for p in all_payloads:
        if p.id in seen:
            first = seen[p.id]
            report.errors.append(
                f"{p.source}:{p.line}: duplicate id '{p.id}' (first at {first.source}:{first.line})"
            )
        else:
            seen[p.id] = p
    report.payload_count = len(seen)
    return report
