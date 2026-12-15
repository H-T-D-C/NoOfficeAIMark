"""JSON reporter for machine-readable inspection output."""

from __future__ import annotations

import json

from noofficeaimark.models import FileStatus, InspectResult


def format_results_json(results: list[InspectResult], *, indent: int = 2) -> str:
    """Serialize inspection results into a structured JSON report."""
    payload = {
        "summary": {
            "files_scanned": len(results),
            "files_ok": sum(1 for r in results if r.status == FileStatus.OK),
            "files_with_ai_traces": sum(1 for r in results if r.ai_trace_count > 0),
            "total_findings": sum(len(r.findings) for r in results),
            "total_ai_tool_signals": sum(r.ai_trace_count for r in results),
            "total_advisories": sum(r.advisory_count for r in results),
        },
        "files": [r.to_dict() for r in results],
    }
    return json.dumps(payload, ensure_ascii=False, indent=indent)
