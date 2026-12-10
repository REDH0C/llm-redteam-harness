"""Report writers. run.json is always written (it is the source for `redteam report`)."""

from __future__ import annotations

from pathlib import Path

from ..models import RunReport
from . import json_, junit, markdown, sarif

FILES = {"json": "run.json", "md": "report.md", "sarif": "results.sarif", "junit": "junit.xml"}
FORMATS = tuple(FILES)


def parse_formats(spec: str) -> list[str]:
    fmts = [f.strip().lower() for f in spec.split(",") if f.strip()]
    bad = [f for f in fmts if f not in FILES]
    if bad or not fmts:
        raise ValueError(f"unknown format(s) {bad or spec!r}; use {','.join(FORMATS)}")
    return fmts


def write_reports(report: RunReport, outdir: Path, formats: list[str], *, strict: bool = False) -> list[Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    renderers = {
        "json": json_.render,
        "md": markdown.render,
        "sarif": sarif.render,
        "junit": lambda r: junit.render(r, strict=strict),
    }
    written = []
    for fmt in dict.fromkeys(["json", *formats]):
        path = outdir / FILES[fmt]
        path.write_text(renderers[fmt](report), encoding="utf-8")
        written.append(path)
    return written
