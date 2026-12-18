from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import holidays
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static

from .app_filter import _parse_filter_values
from .backends.base import StorageBackend
from .widgets.common import _local_tz, fmt_duration


def _fmt_hm(secs: float) -> str:
    """Format seconds as hh:mm."""
    total_min = round(secs / 60)
    h, m = divmod(abs(total_min), 60)
    return f"{h:2d}:{m:02d}"


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("[", "\\[")


def _slug(value: str, *, max_len: int = 24) -> str:
    lowered = value.strip().lower()
    out: list[str] = []
    prev_dash = False
    for ch in lowered:
        if ch.isalnum():
            out.append(ch)
            prev_dash = False
        elif not prev_dash:
            out.append("-")
            prev_dash = True
    slug = "".join(out).strip("-")
    if not slug:
        return "value"
    return slug[:max_len].strip("-") or "value"


class ReportModal(ModalScreen[None]):
    """Report modal showing hours per customer and low-activity weekdays."""

    AUTO_FOCUS = ""

    BINDINGS = [
        Binding("escape", "close", "Close", show=False),
        Binding("m", "export_markdown", "Export markdown", show=False),
    ]

    def __init__(self, db: StorageBackend, active_filter: dict[str, str] | None = None) -> None:
        super().__init__()
        self._db = db
        self._last_markdown: str = ""
        self._last_suggested_export_path: str = ""
        self._active_filter = active_filter or {}

    def _active_text_terms(self) -> dict[str, list[str]]:
        return {
            "customer": [v.lower() for v in _parse_filter_values(self._active_filter.get("customer") or "")],
            "project": [v.lower() for v in _parse_filter_values(self._active_filter.get("project") or "")],
            "description": [v.lower() for v in _parse_filter_values(self._active_filter.get("description") or "")],
            "tag": [v.lower() for v in _parse_filter_values(self._active_filter.get("tag") or "")],
            "ticket": [v.lower() for v in _parse_filter_values(self._active_filter.get("ticket") or "")],
        }

    def _active_filter_slug_suffix(self) -> str:
        label_map = {
            "customer": "cust",
            "project": "proj",
            "description": "desc",
            "tag": "tag",
            "ticket": "ticket",
        }
        parts: list[str] = []
        for key in ("customer", "project", "description", "tag", "ticket"):
            raw = self._active_filter.get(key, "")
            values = _parse_filter_values(raw)
            if not values:
                continue
            first = _slug(values[0], max_len=18)
            if len(values) > 1:
                first = f"{first}-or{len(values)}"
            parts.append(f"{label_map[key]}-{first}")
        if not parts:
            return ""
        suffix = "-".join(parts)
        if len(suffix) > 72:
            suffix = suffix[:72].rstrip("-")
        return f"-{suffix}"

    @staticmethod
    def _matches_text_terms(entry, terms: dict[str, list[str]]) -> bool:
        cust_terms = terms["customer"]
        proj_terms = terms["project"]
        desc_terms = terms["description"]
        tag_terms = terms["tag"]
        tick_terms = terms["ticket"]
        if cust_terms and not any(t in (entry.customer or "").lower() for t in cust_terms):
            return False
        if proj_terms and not any(t in (entry.project or "").lower() for t in proj_terms):
            return False
        if desc_terms and not any(t in (entry.description or "").lower() for t in desc_terms):
            return False
        if tag_terms:
            tag_names = {t.name.lower() for t in entry.tags} if entry.tags else set()
            if not any(any(term in tn for tn in tag_names) for term in tag_terms):
                return False
        if tick_terms and not any(t in (entry.ticket or "").lower() for t in tick_terms):
            return False
        return True

    def compose(self) -> ComposeResult:
        today = date.today()
        # Before 15th: default to previous month; otherwise current month
        if today.day < 15:
            first_of_current = today.replace(day=1)
            end_of_month = first_of_current - timedelta(days=1)
            start_of_month = end_of_month.replace(day=1)
        else:
            start_of_month = today.replace(day=1)
            if today.month == 12:
                end_of_month = today.replace(year=today.year + 1, month=1, day=1) - timedelta(days=1)
            else:
                end_of_month = today.replace(month=today.month + 1, day=1) - timedelta(days=1)

        default_start = self._active_filter.get("from", "").strip()
        default_end = self._active_filter.get("to", "").strip()
        text_terms = self._active_text_terms()
        has_text_filters = any(text_terms.values())
        if has_text_filters and (not default_start or not default_end):
            entries = [
                e
                for e in self._db.dump_entries()
                if e.start and e.end and self._matches_text_terms(e, text_terms)
            ]
            if entries:
                local = _local_tz()
                if not default_start:
                    first = min((e.start for e in entries if e.start), default=None)
                    if first is not None:
                        default_start = first.astimezone(local).date().isoformat()
                if not default_end:
                    last = max((e.end for e in entries if e.end), default=None)
                    if last is not None:
                        default_end = last.astimezone(local).date().isoformat()

        if not default_start:
            default_start = start_of_month.isoformat()
        if not default_end:
            default_end = end_of_month.isoformat()

        with Vertical(id="report-dialog"):
            yield Label("Report & Notes", id="report-title")
            with Horizontal(id="report-inputs"):
                yield Label("Start:")
                yield Input(default_start, id="report-start")
                yield Label("End:")
                yield Input(default_end, id="report-end")
                yield Label("Nominal/day:")
                yield Input("7:30", id="report-nominal")
            with Horizontal(id="report-columns"):
                with VerticalScroll(id="report-output"):
                    yield Static("", id="report-content")
                with VerticalScroll(id="report-details"):
                    yield Static("", id="report-details-content")
            with Horizontal(id="report-actions"):
                yield Label("Export path:")
                yield Input("", id="report-export-path")
                yield Button("Export Markdown (m)", variant="primary", id="report-export")
                yield Button("Close", id="report-close")
            yield Static("", id="report-export-status")

    def on_mount(self) -> None:
        self._generate()

    @on(Input.Changed)
    def _on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "report-export-path":
            return
        self._generate()

    def _generate(self) -> None:
        start_input = self.query_one("#report-start", Input).value.strip()
        end_input = self.query_one("#report-end", Input).value.strip()
        nominal_input = self.query_one("#report-nominal", Input).value.strip()

        try:
            start_date = date.fromisoformat(start_input)
        except ValueError:
            self._last_markdown = ""
            self.query_one("#report-content", Static).update("[red]Invalid start date[/red]")
            return
        try:
            end_date = date.fromisoformat(end_input)
        except ValueError:
            self._last_markdown = ""
            self.query_one("#report-content", Static).update("[red]Invalid end date[/red]")
            return

        # Parse nominal hours (H:MM or decimal)
        try:
            if ":" in nominal_input:
                parts = nominal_input.split(":")
                nominal_secs = int(parts[0]) * 3600 + int(parts[1]) * 60
            else:
                nominal_secs = int(float(nominal_input) * 3600)
        except (ValueError, IndexError):
            self._last_markdown = ""
            self.query_one("#report-content", Static).update("[red]Invalid nominal hours[/red]")
            return

        if start_date > end_date:
            self._last_markdown = ""
            self.query_one("#report-content", Static).update("[red]Start must be before end[/red]")
            return

        local = _local_tz()
        start_dt = datetime(start_date.year, start_date.month, start_date.day, tzinfo=local)
        end_dt = datetime(end_date.year, end_date.month, end_date.day, 23, 59, 59, tzinfo=local)

        entries = list(self._db.dump_entries(since=start_dt.astimezone(UTC)))
        # Filter to the requested range
        entries = [
            e for e in entries
            if e.start and e.end
            and e.start <= end_dt.astimezone(UTC)
            and e.end >= start_dt.astimezone(UTC)
        ]
        terms = self._active_text_terms()
        filtered_entries = []
        for e in entries:
            if not self._matches_text_terms(e, terms):
                continue
            filtered_entries.append(e)
        entries = filtered_entries

        # Per-customer per-day seconds
        customer_day_seconds: defaultdict[str, defaultdict[date, int]] = defaultdict(lambda: defaultdict(int))
        # Total seconds per day
        day_seconds: defaultdict[date, int] = defaultdict(int)

        for entry in entries:
            # Clamp to report window
            e_start = max(entry.start, start_dt.astimezone(UTC))
            e_end = min(entry.end, end_dt.astimezone(UTC))
            secs = int((e_end - e_start).total_seconds())
            if secs <= 0:
                continue

            customer = entry.customer or "(no customer)"
            local_start = e_start.astimezone(local)
            d = local_start.date()
            customer_day_seconds[customer][d] += secs
            day_seconds[d] += secs

        # Determine qualifying days (weekdays with >= 4h tracked, excl. public holidays)
        se_holidays = holidays.Sweden(years=range(start_date.year, end_date.year + 1))
        holidays_in_range = [
            (d, name)
            for d, name in sorted(se_holidays.items())
            if start_date <= d <= end_date and d.weekday() < 5
        ]
        today = date.today()
        qualifying_days: set[date] = set()
        current = start_date
        while current <= end_date:
            if current.weekday() < 5 and current not in se_holidays:
                # Don't apply 4h threshold to today (still in progress)
                if current == today or day_seconds.get(current, 0) >= 14400:
                    qualifying_days.add(current)
            current += timedelta(days=1)

        # Future weekdays (after today, up to end_date) — estimate using past averages
        future_weekdays: list[date] = []
        current = max(start_date, today + timedelta(days=1))
        while current <= end_date:
            if current.weekday() < 5 and current not in se_holidays:
                future_weekdays.append(current)
            current += timedelta(days=1)

        # Compute customer proportions from past qualifying days
        customer_total_on_qualifying: defaultdict[str, int] = defaultdict(int)
        total_on_qualifying = 0
        for customer, days in customer_day_seconds.items():
            for d, secs in days.items():
                if d in qualifying_days:
                    customer_total_on_qualifying[customer] += secs
                    total_on_qualifying += secs

        # Compute real and nominal totals per customer
        customer_real: defaultdict[str, int] = defaultdict(int)
        customer_nominal: defaultdict[str, float] = defaultdict(float)
        customer_estimate: defaultdict[str, float] = defaultdict(float)

        for customer, days in customer_day_seconds.items():
            for d, secs in days.items():
                customer_real[customer] += secs
                if d in qualifying_days:
                    # Proportional share of nominal hours for this day
                    day_total = day_seconds[d]
                    if day_total > 0:
                        customer_nominal[customer] += nominal_secs * (secs / day_total)

        # Estimate = nominal so far + projected future days
        for customer in customer_nominal:
            customer_estimate[customer] = customer_nominal[customer]

        # Project future days using historical proportions
        n_future = len(future_weekdays)
        if n_future > 0 and total_on_qualifying > 0:
            for customer, cust_secs in customer_total_on_qualifying.items():
                proportion = cust_secs / total_on_qualifying
                customer_estimate[customer] += nominal_secs * proportion * n_future

        # Build report text
        lines: list[str] = []
        lines.append("[bold]Hours per customer[/bold]")
        if n_future > 0:
            lines.append(f"  {'Customer':<20} {'Real':>8} {'Nominal':>8} {'Est.Nom.':>9}")
            lines.append(f"[dim]  {'─' * 20} {'─' * 8} {'─' * 8} {'─' * 9}[/dim]")
        else:
            lines.append(f"  {'Customer':<20} {'Real':>8} {'Nominal':>8}")
            lines.append(f"[dim]  {'─' * 20} {'─' * 8} {'─' * 8}[/dim]")

        total_real = 0
        total_nominal = 0.0
        total_estimate = 0.0
        all_customers = sorted(
            set(customer_real) | set(customer_estimate),
            key=lambda c: -(customer_real.get(c, 0)),
        )
        for customer in all_customers:
            customer_escaped = _esc(customer)
            real = _fmt_hm(customer_real[customer])
            nom = _fmt_hm(customer_nominal[customer])
            est = _fmt_hm(customer_estimate[customer])
            if n_future > 0:
                lines.append(f"  {customer_escaped:<20} {real:>8} {nom:>8} {est:>9}")
            else:
                lines.append(f"  {customer_escaped:<20} {real:>8} {nom:>8}")
            total_real += customer_real[customer]
            total_nominal += customer_nominal[customer]
            total_estimate += customer_estimate[customer]

        if n_future > 0:
            lines.append(f"[dim]  {'─' * 20} {'─' * 8} {'─' * 8} {'─' * 9}[/dim]")
            lines.append(f"  {'Total':<20} {_fmt_hm(total_real):>8} {_fmt_hm(total_nominal):>8} {_fmt_hm(total_estimate):>9}")
        else:
            lines.append(f"[dim]  {'─' * 20} {'─' * 8} {'─' * 8}[/dim]")
            lines.append(f"  {'Total':<20} {_fmt_hm(total_real):>8} {_fmt_hm(total_nominal):>8}")
        lines.append("")

        # Weekdays with < 4h tracked (excluding public holidays)
        lines.append("[bold]Weekdays with < 4h tracked[/bold]")
        lines.append(f"[dim]{'─' * 40}[/dim]")

        low_days: list[date] = []
        future_set = set(future_weekdays)
        current = start_date
        while current <= end_date:
            if current.weekday() < 5 and current != today and current not in qualifying_days and current not in future_set and current not in se_holidays:
                low_days.append(current)
            current += timedelta(days=1)

        if low_days:
            for d in low_days:
                tracked = day_seconds.get(d, 0)
                day_name = d.strftime("%a")
                dur = fmt_duration(tracked) if tracked > 0 else "00:00"
                lines.append(f"  {d.isoformat()}  {day_name}  ({dur} tracked)")
        else:
            lines.append("  [dim]None — all weekdays have >= 4h[/dim]")

        # Development log from per-entry notes
        lines.append("")
        lines.append("[bold]Notes[/bold]")
        lines.append(f"[dim]{'─' * 40}[/dim]")
        note_entries = [
            e for e in entries
            if (e.notes or "").strip() and e.start is not None
        ]
        note_entries.sort(key=lambda e: e.start or datetime.min.replace(tzinfo=UTC))
        if note_entries:
            current_day: date | None = None
            for entry in note_entries:
                assert entry.start is not None
                start_local = entry.start.astimezone(local)
                day = start_local.date()
                if day != current_day:
                    current_day = day
                    lines.append(f"  [bold]{day.isoformat()} {day.strftime('%a')}[/bold]")
                time_span = start_local.strftime("%H:%M")
                if entry.end:
                    end_local = entry.end.astimezone(local)
                    time_span = f"{time_span}–{end_local.strftime('%H:%M')}"
                ctx = " / ".join(
                    part for part in [entry.customer, entry.project] if part
                )
                title = _esc(entry.description or "(no description)")
                notes = _esc((entry.notes or "").replace("\n", " ⏎ "))
                prefix = f"{time_span}  {ctx}  {title}" if ctx else f"{time_span}  {title}"
                lines.append(f"    • {prefix}")
                lines.append(f"      {notes}")
        else:
            lines.append("  [dim]No notes in selected range.[/dim]")

        self.query_one("#report-content", Static).update("\n".join(lines))

        # Right column: calculation details
        detail: list[str] = []

        n_holidays = len(holidays_in_range)
        n_qual = len(qualifying_days)
        # Count all non-holiday weekdays in range (past only, excl. future)
        n_past_weekdays = 0
        _cur = start_date
        _future_set = set(future_weekdays)
        while _cur <= end_date:
            if _cur.weekday() < 5 and _cur not in se_holidays and _cur not in _future_set:
                n_past_weekdays += 1
            _cur += timedelta(days=1)
        n_low = n_past_weekdays - n_qual

        # Nominal hours calculation table
        detail.append("[bold]Nominal hours calculation[/bold]")
        detail.append(f"[dim]{'─' * 34}[/dim]")
        detail.append(f"  Weekdays in range      {n_past_weekdays:>4}")
        if n_holidays:
            detail.append(f"  Public holidays      [dim]−[/dim] {n_holidays:>4}")
        if n_low:
            detail.append(f"  Days < 4h tracked    [dim]−[/dim] {n_low:>4}")
        detail.append(f"                         [dim]────[/dim]")
        detail.append(f"  Qualifying days        {n_qual:>4}")
        detail.append(f"  Hours per day        [dim]×[/dim] {_esc(nominal_input):>4}")
        detail.append(f"                         [dim]────[/dim]")
        detail.append(f"  [bold]Nominal total      {_fmt_hm(n_qual * nominal_secs):>9}[/bold]")
        if n_future:
            detail.append("")
            detail.append(f"  Projected future days[dim]+[/dim] {n_future:>4}")
            detail.append(f"  [bold]Estimated nominal  {_fmt_hm(total_estimate):>9}[/bold]")

        # Public holidays in range
        if holidays_in_range:
            detail.append("")
            detail.append("[bold]Public holidays (weekdays)[/bold]")
            detail.append(f"[dim]{'─' * 34}[/dim]")
            for d, name in holidays_in_range:
                day_name = d.strftime("%a")
                detail.append(f"  {d.isoformat()} {day_name} {_esc(name)}")

        self.query_one("#report-details-content", Static).update("\n".join(detail))

        # Markdown export content
        def _md_cell(value: str) -> str:
            return value.replace("|", r"\|")

        md_lines: list[str] = [
            "# Report",
            "",
            f"- Period: {start_date.isoformat()} to {end_date.isoformat()}",
            f"- Nominal hours/day: {nominal_input}",
            "",
            "## Hours per customer",
            "",
        ]
        if n_future > 0:
            md_lines.append("| Customer | Real | Nominal | Est. nominal |")
            md_lines.append("|---|---:|---:|---:|")
        else:
            md_lines.append("| Customer | Real | Nominal |")
            md_lines.append("|---|---:|---:|")
        for customer in all_customers:
            real = _fmt_hm(customer_real[customer]).strip()
            nom = _fmt_hm(customer_nominal[customer]).strip()
            est = _fmt_hm(customer_estimate[customer]).strip()
            name = _md_cell(customer)
            if n_future > 0:
                md_lines.append(f"| {name} | {real} | {nom} | {est} |")
            else:
                md_lines.append(f"| {name} | {real} | {nom} |")
        if n_future > 0:
            md_lines.append(
                f"| **Total** | **{_fmt_hm(total_real).strip()}** | **{_fmt_hm(total_nominal).strip()}** | "
                f"**{_fmt_hm(total_estimate).strip()}** |"
            )
        else:
            md_lines.append(
                f"| **Total** | **{_fmt_hm(total_real).strip()}** | **{_fmt_hm(total_nominal).strip()}** |"
            )
        md_lines.extend(["", "## Weekdays with < 4h tracked", ""])
        if low_days:
            for d in low_days:
                tracked = day_seconds.get(d, 0)
                dur = fmt_duration(tracked) if tracked > 0 else "00:00"
                md_lines.append(f"- {d.isoformat()} ({d.strftime('%a')}): {dur} tracked")
        else:
            md_lines.append("- None — all weekdays have >= 4h")

        md_lines.extend(["", "## Notes", ""])
        if note_entries:
            current_day_md: date | None = None
            for entry in note_entries:
                assert entry.start is not None
                start_local = entry.start.astimezone(local)
                day = start_local.date()
                if day != current_day_md:
                    current_day_md = day
                    md_lines.extend(["", f"### {day.isoformat()} ({day.strftime('%a')})"])
                time_span = start_local.strftime("%H:%M")
                if entry.end:
                    end_local = entry.end.astimezone(local)
                    time_span = f"{time_span}–{end_local.strftime('%H:%M')}"
                ctx = " / ".join(part for part in [entry.customer, entry.project] if part)
                title = (entry.description or "(no description)").replace("|", r"\|")
                notes = (entry.notes or "").strip()
                prefix = f"{time_span}  {ctx}  {title}" if ctx else f"{time_span}  {title}"
                md_lines.append(f"- **{prefix}**")
                for note_line in notes.splitlines():
                    md_lines.append(f"  - {note_line}")
        else:
            md_lines.append("- No notes in selected range.")

        md_lines.extend(["", "## Calculation details", ""])
        md_lines.append(f"- Weekdays in range: {n_past_weekdays}")
        if n_holidays:
            md_lines.append(f"- Public holidays (weekdays): {n_holidays}")
        if n_low:
            md_lines.append(f"- Days < 4h tracked: {n_low}")
        md_lines.append(f"- Qualifying days: {n_qual}")
        md_lines.append(f"- Nominal total: {_fmt_hm(n_qual * nominal_secs).strip()}")
        if n_future:
            md_lines.append(f"- Projected future days: {n_future}")
            md_lines.append(f"- Estimated nominal: {_fmt_hm(total_estimate).strip()}")
        if holidays_in_range:
            md_lines.extend(["", "### Public holidays (weekdays)"])
            for d, name in holidays_in_range:
                md_lines.append(f"- {d.isoformat()} ({d.strftime('%a')}): {name}")
        self._last_markdown = "\n".join(md_lines).rstrip() + "\n"

        # Suggested export path (editable by user)
        filter_suffix = self._active_filter_slug_suffix()
        default_name = f"report-{start_input}-to-{end_input}{filter_suffix}-notes.md"
        suggested_path = str((Path.cwd() / default_name).resolve())
        export_input = self.query_one("#report-export-path", Input)
        if not export_input.value.strip() or export_input.value.strip() == self._last_suggested_export_path:
            export_input.value = suggested_path
        self._last_suggested_export_path = suggested_path

    def action_close(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#report-close")
    def _on_close_pressed(self) -> None:
        self.action_close()

    @on(Button.Pressed, "#report-export")
    def _on_export_pressed(self) -> None:
        self.action_export_markdown()

    def action_export_markdown(self) -> None:
        if not self._last_markdown:
            self.query_one("#report-export-status", Static).update(
                "[red]Cannot export: fix report input errors first.[/red]"
            )
            return
        export_raw = self.query_one("#report-export-path", Input).value.strip()
        if not export_raw:
            self.query_one("#report-export-status", Static).update(
                "[red]Set an export path first.[/red]"
            )
            return
        out_path = Path(export_raw).expanduser()
        if not out_path.is_absolute():
            out_path = (Path.cwd() / out_path).resolve()
        base = out_path
        suffix = 1
        while out_path.exists():
            out_path = base.with_name(f"{base.stem}-{suffix}{base.suffix}")
            suffix += 1
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(self._last_markdown)
        except OSError as exc:
            self.query_one("#report-export-status", Static).update(
                f"[red]Could not save file:[/red] {_esc(str(exc))}"
            )
            self.notify("Could not save markdown export.", severity="error")
            return
        self.query_one("#report-export-status", Static).update(
            f"[green]Saved to:[/green]\n{_esc(str(out_path))}"
        )
        self.notify(f"Saved markdown to {out_path}")
