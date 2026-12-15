"""JSON reporters for machine-readable inspect, clean, and verify output."""

from __future__ import annotations

import json

from noofficeaimark.models import CleanResult, FileStatus, InspectResult, VerifyResult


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


def format_clean_results_json(results: list[CleanResult], *, indent: int = 2) -> str:
    """Serialize cleaning results into a structured JSON report."""
    payload = {
        "summary": {
            "files_processed": len(results),
            "files_ok": sum(1 for r in results if r.status == FileStatus.OK),
            "files_modified": sum(1 for r in results if r.modified),
            "total_actions": sum(len(r.actions) for r in results),
            "total_advisories": sum(len(r.advisories) for r in results),
            "all_verified": all(
                r.verified is not False for r in results if r.status == FileStatus.OK
            ),
        },
        "files": [r.to_dict() for r in results],
    }
    return json.dumps(payload, ensure_ascii=False, indent=indent)


def format_verify_results_json(results: list[VerifyResult], *, indent: int = 2) -> str:
    """Serialize verification results into a structured JSON report."""
    payload = {
        "summary": {
            "files_checked": len(results),
            "files_passed": sum(1 for r in results if r.passed),
            "files_failed": sum(1 for r in results if not r.passed),
            "total_remaining_findings": sum(len(r.remaining_findings) for r in results),
            "total_advisories": sum(len(r.advisories) for r in results),
        },
        "files": [r.to_dict() for r in results],
    }
    return json.dumps(payload, ensure_ascii=False, indent=indent)
