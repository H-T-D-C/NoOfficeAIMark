"""Rich console table reporter for human-readable inspection output."""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from noofficeaimark.models import FileStatus, InspectResult, Layer, Severity

_SEVERITY_STYLES: dict[Severity, str] = {
    Severity.HIGH: "bold red",
    Severity.MEDIUM: "yellow",
    Severity.LOW: "dim cyan",
    Severity.ADVISORY: "bold magenta",
}

_LAYER_LABELS: dict[Layer, str] = {
    Layer.LAYER1_DOC_PROPS: "L1 docProps",
    Layer.LAYER2_PROVENANCE: "L2 Provenance",
    Layer.LAYER3_INTERNAL_XML: "L3 Internal XML",
    Layer.LAYER4_EMBEDDED_MEDIA: "L4 Media",
    Layer.LAYER4_EMBEDDED_OFFICE: "L4 Embedded",
    Layer.LAYER5_ZIP_CONTAINER: "L5 ZIP",
}


def render_results_console(
    results: list[InspectResult],
    *,
    console: Console | None = None,
    ai_only: bool = False,
) -> None:
    """Render inspection results as formatted Rich tables."""
    out = console or Console()

    if not results:
        out.print("[yellow]No supported Office files (.docx, .xlsx, .pptx) found.[/yellow]")
        return

    for res in results:
        if res.status != FileStatus.OK:
            style = "red" if res.status == FileStatus.ERROR else "yellow"
            out.print(
                Panel(
                    f"[{style}]{res.status.value}[/{style}]: {res.message or ''}",
                    title=f"[bold]{res.path}[/bold]",
                    border_style=style,
                )
            )
            continue

        visible_findings = (
            [f for f in res.findings if f.ai_tool_signal or f.severity == Severity.ADVISORY]
            if ai_only
            else res.findings
        )

        status_badge = (
            "[bold green]CLEAN (0 AI/tool signals)[/bold green]"
            if res.is_clean_ai_traces
            else f"[bold red]{res.ai_trace_count} AI/tool signal(s)[/bold red]"
        )
        header = (
            f"[bold]{res.path}[/bold] "
            f"([cyan]{res.office_type.value.upper()}[/cyan]) — {status_badge}"
        )
        if res.advisory_count:
            header += f" | [bold magenta]{res.advisory_count} advisory(ies)[/bold magenta]"

        if not visible_findings:
            out.print(
                Panel(header + "\n[green]No findings to report.[/green]", border_style="green")
            )
            continue

        table = Table(
            title=header,
            title_justify="left",
            show_lines=False,
            expand=True,
        )
        table.add_column("Layer", style="cyan", no_wrap=True)
        table.add_column("Severity", no_wrap=True)
        table.add_column("Signal", no_wrap=True)
        table.add_column("Location", style="white")
        table.add_column("Field", style="bold")
        table.add_column("Value")
        table.add_column("Reason", style="dim")

        for f in visible_findings:
            sev_text = Text(f.severity.value.upper(), style=_SEVERITY_STYLES[f.severity])
            if not f.removable:
                sig_text = Text("ADVISORY", style="magenta")
            elif f.ai_tool_signal:
                sig_text = Text("AI/TOOL", style="bold red")
            else:
                sig_text = Text("META", style="dim")

            loc = f"{f.location} [nested: {f.nested_in}]" if f.nested_in else f.location
            table.add_row(
                _LAYER_LABELS[f.layer],
                sev_text,
                sig_text,
                loc,
                f.field,
                f.value,
                f.reason,
            )

        out.print(table)
        out.print()

    if len(results) > 1:
        total_ai = sum(r.ai_trace_count for r in results)
        files_flagged = sum(1 for r in results if r.ai_trace_count > 0)
        out.print(
            f"[bold]Summary:[/bold] {len(results)} file(s) scanned, "
            f"{files_flagged} file(s) with AI/tool signals, "
            f"{total_ai} total removable AI/tool signal(s)."
        )
