"""Command-line interface for NoOfficeAIMark."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from noofficeaimark import __version__
from noofficeaimark.models import FileStatus
from noofficeaimark.pipeline import inspect_target
from noofficeaimark.reporters.console import render_results_console
from noofficeaimark.reporters.json_reporter import format_results_json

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
