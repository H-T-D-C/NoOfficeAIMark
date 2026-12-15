"""Rich console table reporters for inspect, clean, and verify output."""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from noofficeaimark.models import (
    CleanResult,
    FileStatus,
    InspectResult,
    Layer,
    Severity,
    VerifyResult,
)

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


def render_clean_results_console(
    results: list[CleanResult],
    *,
    console: Console | None = None,
) -> None:
    """Render cleaning results with before/after actions and verification status."""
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
                    title=f"[bold]{res.source_path}[/bold]",
                    border_style=style,
                )
            )
            continue

        mode_tag = "[bold yellow]DRY-RUN[/bold yellow] " if res.dry_run else ""
        if res.verified is True:
            ver_badge = "[bold green]VERIFIED CLEAN[/bold green]"
        elif res.verified is False:
            ver_badge = f"[bold red]VERIFY FAILED ({res.remaining_traces} remaining)[/bold red]"
        else:
            ver_badge = "[dim]NOT VERIFIED[/dim]"

        header = (
            f"{mode_tag}[bold]{res.source_path}[/bold] -> [cyan]{res.output_path}[/cyan] "
            f"([cyan]{res.profile.value}[/cyan]) — {len(res.actions)} action(s) | {ver_badge}"
        )
        if res.backup_path:
            header += f" | backup: {res.backup_path}"

        if not res.actions:
            out.print(
                Panel(
                    header + "\n[green]Already clean — no modifications required.[/green]",
                    border_style="green",
                )
            )
        else:
            table = Table(title=header, title_justify="left", show_lines=False, expand=True)
            table.add_column("Layer", style="cyan", no_wrap=True)
            table.add_column("Action", style="green", no_wrap=True)
            table.add_column("Location")
            table.add_column("Field", style="bold")
            table.add_column("Before", style="red")
            table.add_column("After", style="green")

            for a in res.actions:
                loc = f"{a.location} [nested: {a.nested_in}]" if a.nested_in else a.location
                table.add_row(
                    _LAYER_LABELS[a.layer],
                    a.action,
                    loc,
                    a.field,
                    a.before,
                    a.after or "(removed)",
                )
            out.print(table)

        for adv in res.advisories:
            out.print(
                f"  [bold magenta]ADVISORY[/bold magenta] ({adv.location}): "
                f"{adv.value} — {adv.reason}"
            )
        out.print()

    if len(results) > 1:
        total_actions = sum(len(r.actions) for r in results)
        ok_count = sum(1 for r in results if r.status == FileStatus.OK)
        out.print(
            f"[bold]Summary:[/bold] {len(results)} file(s) processed ({ok_count} OK), "
            f"{total_actions} total cleaning action(s)."
        )


def render_verify_results_console(
    results: list[VerifyResult],
    *,
    console: Console | None = None,
) -> None:
    """Render verification pass/fail status for each file."""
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

        if res.passed:
            msg = (
                f"[bold green]PASS[/bold green] ({res.office_type.value.upper()}, "
                f"profile={res.profile.value}) — 0 remaining traces."
            )
            if res.advisories:
                msg += f"\n[bold magenta]{len(res.advisories)} advisory(ies) require manual review.[/bold magenta]"
            out.print(Panel(msg, title=f"[bold]{res.path}[/bold]", border_style="green"))
            continue

        table = Table(
            title=(
                f"[bold]{res.path}[/bold] ([cyan]{res.office_type.value.upper()}[/cyan], "
                f"profile={res.profile.value}) — "
                f"[bold red]FAIL ({len(res.remaining_findings)} remaining)[/bold red]"
            ),
            title_justify="left",
            expand=True,
        )
        table.add_column("Layer", style="cyan", no_wrap=True)
        table.add_column("Location")
        table.add_column("Field", style="bold")
        table.add_column("Value")
        table.add_column("Reason", style="dim")

        for f in res.remaining_findings:
            loc = f"{f.location} [nested: {f.nested_in}]" if f.nested_in else f.location
            table.add_row(_LAYER_LABELS[f.layer], loc, f.field, f.value, f.reason)

        out.print(table)
        out.print()
