from __future__ import annotations

from ..models import RunReport


def render(report: RunReport) -> str:
    return report.model_dump_json(indent=2)
