"""Command-line interface for NoOfficeAIMark."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from noofficeaimark import __version__
from noofficeaimark.models import CleanOptions, FileStatus, NormalizeOptions, Profile
from noofficeaimark.pipeline import clean_target, inspect_target, verify_target
from noofficeaimark.reporters.console import (
    render_clean_results_console,
    render_results_console,
    render_verify_results_console,
)
from noofficeaimark.reporters.json_reporter import (
    format_clean_results_json,
    format_results_json,
    format_verify_results_json,
)

app = typer.Typer(
    name="noofficeaimark",
    help="Inspect, remove, and verify AI/program-generated metadata in Office (.docx, .xlsx, .pptx) files.",
    no_args_is_help=True,
)


class OutputFormat(StrEnum):
    TABLE = "table"
    JSON = "json"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"noofficeaimark {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool | None,
        typer.Option(
            "--version",
            "-V",
            help="Show version and exit.",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = None,
) -> None:
    """NoOfficeAIMark CLI."""


@app.command()
def inspect(
    target: Annotated[
        Path,
        typer.Argument(
            exists=True,
            readable=True,
            help="Path to an Office file (.docx, .xlsx, .pptx) or a directory.",
        ),
    ],
    recursive: Annotated[
        bool,
        typer.Option(
            "--recursive",
            "-r",
            help="Recursively scan directories for .docx, .xlsx, and .pptx files.",
        ),
    ] = False,
    output_format: Annotated[
        OutputFormat,
        typer.Option(
            "--format",
            "-f",
            case_sensitive=False,
            help="Output format: table or json.",
        ),
    ] = OutputFormat.TABLE,
    ai_only: Annotated[
        bool,
        typer.Option(
            "--ai-only",
            help="Show only AI/tool generator signals and advisories (table mode).",
        ),
    ] = False,
    allow_signed: Annotated[
        bool,
        typer.Option(
            "--allow-signed",
            help="Inspect digitally signed files instead of skipping them.",
        ),
    ] = False,
    fail_on_traces: Annotated[
        bool,
        typer.Option(
            "--fail-on-traces",
            help="Exit with code 1 if any removable AI/tool metadata signal is detected.",
        ),
    ] = False,
) -> None:
    """Inspect Office file(s) for AI and programmatic generation metadata across Layers 1-5."""
    results = inspect_target(target, recursive=recursive, allow_signed=allow_signed)

    if output_format == OutputFormat.JSON:
        typer.echo(format_results_json(results))
    else:
        render_results_console(results, console=Console(), ai_only=ai_only)

    has_error = any(r.status == FileStatus.ERROR for r in results)
    has_traces = any(r.ai_trace_count > 0 for r in results)
    if has_error:
        raise typer.Exit(code=2)
    if fail_on_traces and has_traces:
        raise typer.Exit(code=1)


@app.command()
def clean(
    target: Annotated[
        Path,
        typer.Argument(
            exists=True,
            readable=True,
            help="Path to an Office file (.docx, .xlsx, .pptx) or a directory.",
        ),
    ],
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            help="Output file path (single file) or directory (batch). Defaults to <name>_clean.<ext>.",
        ),
    ] = None,
    in_place: Annotated[
        bool,
        typer.Option(
            "--in-place",
            "-i",
            help="Overwrite input file(s) in place using atomic replacement.",
        ),
    ] = False,
    backup: Annotated[
        bool,
        typer.Option(
            "--backup",
            "-b",
            help="Create a .bak copy before overwriting an existing file.",
        ),
    ] = False,
    profile: Annotated[
        Profile,
        typer.Option(
            "--profile",
            "-p",
            case_sensitive=False,
            help="Cleaning strength: ai-traces (default), strict, or normalize.",
        ),
    ] = Profile.AI_TRACES,
    author: Annotated[
        str | None,
        typer.Option("--author", help="Replacement author name (used with --profile normalize)."),
    ] = None,
    last_modified_by: Annotated[
        str | None,
        typer.Option(
            "--last-modified-by",
            help="Replacement lastModifiedBy name (used with --profile normalize).",
        ),
    ] = None,
    created: Annotated[
        str | None,
        typer.Option(
            "--created",
            help="Replacement W3CDTF created timestamp, e.g. 2026-12-01T09:00:00Z (normalize).",
        ),
    ] = None,
    modified: Annotated[
        str | None,
        typer.Option(
            "--modified",
            help="Replacement W3CDTF modified timestamp, e.g. 2026-12-01T10:30:00Z (normalize).",
        ),
    ] = None,
    application: Annotated[
        str | None,
        typer.Option(
            "--app",
            help="Replacement Application name in docProps/app.xml (normalize).",
        ),
    ] = None,
    strip_comments: Annotated[
        bool,
        typer.Option(
            "--strip-comments",
            help="Remove all comments, comment author lists, and inline Word comment markers.",
        ),
    ] = False,
    accept_revisions: Annotated[
        bool,
        typer.Option(
            "--accept-revisions",
            help="Accept Word tracked changes (unwrap insertions, drop deletions & format history).",
        ),
    ] = False,
    strip_forensic_ids: Annotated[
        bool,
        typer.Option(
            "--strip-forensic-ids",
            help="Strip all editing session IDs (w:rsid*, w14:docId/paraId, calcId, xr:uid, p14:creationId).",
        ),
    ] = False,
    strip_all_custom_xml: Annotated[
        bool,
        typer.Option(
            "--strip-all-custom-xml",
            help="Remove all customXml parts including standard Office namespaces unless preserved.",
        ),
    ] = False,
    preserve_custom_xml_ns: Annotated[
        list[str] | None,
        typer.Option(
            "--preserve-custom-xml-ns",
            help="Namespace prefix to preserve in customXml/ (repeatable).",
        ),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Preview cleaning actions without writing any files.",
        ),
    ] = False,
    recursive: Annotated[
        bool,
        typer.Option(
            "--recursive",
            "-r",
            help="Recursively clean .docx, .xlsx, and .pptx files in a directory.",
        ),
    ] = False,
    do_verify: Annotated[
        bool,
        typer.Option(
            "--verify/--no-verify",
            help="Automatically re-verify cleaned output for zero remaining traces.",
        ),
    ] = True,
    output_format: Annotated[
        OutputFormat,
        typer.Option(
            "--format",
            "-f",
            case_sensitive=False,
            help="Output format: table or json.",
        ),
    ] = OutputFormat.TABLE,
) -> None:
    """Surgically remove AI/program-generated metadata from Office file(s)."""
    if in_place and output is not None:
        typer.echo("Error: --in-place and --output cannot be used together.", err=True)
        raise typer.Exit(code=2)

    norm_opts = (
        NormalizeOptions(
            author=author,
            last_modified_by=last_modified_by,
            created=created,
            modified=modified,
            application=application,
        )
        if profile == Profile.NORMALIZE
        else None
    )
    clean_opts = CleanOptions(
        strip_comments=strip_comments,
        accept_revisions=accept_revisions,
        strip_forensic_ids=strip_forensic_ids,
        strip_all_custom_xml=strip_all_custom_xml,
        preserve_custom_xml_namespaces=tuple(preserve_custom_xml_ns or ()),
    )

    results = clean_target(
        target,
        output=output,
        in_place=in_place,
        backup=backup,
        dry_run=dry_run,
        recursive=recursive,
        profile=profile,
        normalize_options=norm_opts,
        clean_options=clean_opts,
        verify=do_verify,
    )

    if output_format == OutputFormat.JSON:
        typer.echo(format_clean_results_json(results))
    else:
        render_clean_results_console(results, console=Console())

    has_error = any(r.status == FileStatus.ERROR for r in results)
    has_verify_failure = any(r.verified is False for r in results)
    if has_error:
        raise typer.Exit(code=2)
    if has_verify_failure:
        raise typer.Exit(code=1)


@app.command()
def verify(
    target: Annotated[
        Path,
        typer.Argument(
            exists=True,
            readable=True,
            help="Path to an Office file (.docx, .xlsx, .pptx) or a directory.",
        ),
    ],
    profile: Annotated[
        Profile,
        typer.Option(
            "--profile",
            "-p",
            case_sensitive=False,
            help="Profile to verify against: ai-traces (default) or strict.",
        ),
    ] = Profile.AI_TRACES,
    recursive: Annotated[
        bool,
        typer.Option(
            "--recursive",
            "-r",
            help="Recursively verify directories for .docx, .xlsx, and .pptx files.",
        ),
    ] = False,
    allow_signed: Annotated[
        bool,
        typer.Option(
            "--allow-signed",
            help="Verify digitally signed files instead of skipping them.",
        ),
    ] = False,
    output_format: Annotated[
        OutputFormat,
        typer.Option(
            "--format",
            "-f",
            case_sensitive=False,
            help="Output format: table or json.",
        ),
    ] = OutputFormat.TABLE,
) -> None:
    """Verify that Office file(s) contain zero remaining metadata traces for the selected profile."""
    results = verify_target(
        target,
        profile=profile,
        recursive=recursive,
        allow_signed=allow_signed,
    )

    if output_format == OutputFormat.JSON:
        typer.echo(format_verify_results_json(results))
    else:
        render_verify_results_console(results, console=Console())

    has_error = any(r.status == FileStatus.ERROR for r in results)
    all_passed = all(r.passed for r in results)
    if has_error:
        raise typer.Exit(code=2)
    if not all_passed:
        raise typer.Exit(code=1)


def _open_browser_when_ready(host: str, port: int, *, timeout: float = 10.0) -> None:
    """Wait until the local HTTP server accepts connections, then open the default browser."""
    import socket
    import time
    import webbrowser

    connect_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
    url = f"http://{connect_host}:{port}"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((connect_host, port), timeout=0.25):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.15)


@app.command()
def web(
    host: Annotated[
        str,
        typer.Option(
            "--host",
            help="Bind address (keep 127.0.0.1 for local-only operation).",
        ),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option(
            "--port",
            help="Port number to listen on.",
        ),
    ] = 8765,
    open_browser: Annotated[
        bool,
        typer.Option(
            "--open/--no-open",
            help="Automatically open the Web UI in the default browser once started.",
        ),
    ] = False,
) -> None:
    """Start the local browser Web UI (runs completely offline on your machine)."""
    import threading

    import uvicorn

    from noofficeaimark.web.app import create_app

    if host not in {"127.0.0.1", "localhost", "::1"}:
        typer.echo(
            f"Warning: binding to '{host}' exposes the local Web UI beyond loopback.",
            err=True,
        )
    typer.echo(f"Starting NoOfficeAIMark Web UI at http://{host}:{port}")
    if open_browser:
        threading.Thread(
            target=_open_browser_when_ready,
            args=(host, port),
            daemon=True,
        ).start()
    uvicorn.run(create_app(), host=host, port=port, log_level="warning")
