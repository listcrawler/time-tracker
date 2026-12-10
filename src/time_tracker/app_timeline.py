from __future__ import annotations

from datetime import UTC, datetime, timedelta

from textual.widgets import Label, ListView

from .models import Entry as DBEntry
from .widgets.entry_list import (
    EntryItem,
    EntryRow,
    GapItem,
    GapRow,
    OverlapItem,
    OverlapRow,
)


class TimelineMixin:
    """Mixin providing timeline-mode editing for TimeTrackerApp."""

    _timeline_mode: bool

    @staticmethod
    def _snap(dt: datetime, direction: int) -> datetime:
        """Move dt to the next 5-minute grid boundary in the given direction."""
        total = dt.hour * 60 + dt.minute
        rem = total % 5
        offset = (-rem if rem else -5) if direction < 0 else ((5 - rem) if rem else 5)
        return (dt + timedelta(minutes=offset)).replace(second=0, microsecond=0)

    def _prev_entry_in_timeline(self, entry: DBEntry) -> DBEntry | None:
        """Older adjacent entry (lower in the timeline list)."""
        for i, row in enumerate(self._rows):  # type: ignore[attr-defined]
            if isinstance(row, EntryRow) and row.entry is entry:
                for r in self._rows[i + 1 :]:  # type: ignore[attr-defined]
                    if isinstance(r, EntryRow):
                        return r.entry
                return None
        return None

    def _next_entry_in_timeline(self, entry: DBEntry) -> DBEntry | None:
        """Newer adjacent entry (higher in the timeline list)."""
        for i, row in enumerate(self._rows):  # type: ignore[attr-defined]
            if isinstance(row, EntryRow) and row.entry is entry:
                for r in reversed(self._rows[:i]):  # type: ignore[attr-defined]
                    if isinstance(r, EntryRow):
                        return r.entry
                return None
        return None

    # ── Fast-path refresh for timeline time moves ────────────────────────────

    def _refresh_timeline_move(
        self, changed: list[tuple[DBEntry, DBEntry]]
    ) -> None:
        """Update only the affected widgets after a time move in timeline mode.

        changed: list of (old_entry, new_entry) pairs that were modified.
        Falls back to full _refresh_list() if structure changes (day boundaries).
        """
        lv: ListView = self.query_one(ListView)  # type: ignore[attr-defined]
        nodes = lv._nodes

        # Check for day-boundary crossings — fall back to full refresh if so.
        for old, new in changed:
            if old.start and new.start and old.start.date() != new.start.date():
                self._refresh_list()  # type: ignore[attr-defined]
                return

        # 1. Find row indices of affected entries and update references.
        entry_indices: dict[int, DBEntry] = {}  # row index -> new entry
        for old, new in changed:
            for i, row in enumerate(self._rows):  # type: ignore[attr-defined]
                if isinstance(row, EntryRow) and row.entry is old:
                    row.entry = new
                    entry_indices[i] = new
                    break

        if not entry_indices:
            self._refresh_list()  # type: ignore[attr-defined]
            return

        # 2. Update EntryItem widgets for changed entries.
        for idx, new_entry in entry_indices.items():
            if idx < len(nodes):
                widget = nodes[idx]
                if isinstance(widget, EntryItem):
                    widget.entry = new_entry
                    widget._is_pending = True
                    widget.refresh_display()

        # 3. Update gap/overlap between adjacent changed entries.
        sorted_indices = sorted(entry_indices.keys())
        # Find pairs of consecutive entry rows that need gap recalculation.
        # Each changed entry may affect the gap/overlap with its neighbor.
        pairs_to_check: set[tuple[int, int]] = set()
        for idx in sorted_indices:
            # Check gap with the entry BELOW (older, higher index).
            below_entry_idx = None
            for j in range(idx + 1, len(self._rows)):  # type: ignore[attr-defined]
                if isinstance(self._rows[j], EntryRow):  # type: ignore[attr-defined]
                    below_entry_idx = j
                    break
            if below_entry_idx is not None:
                pairs_to_check.add((idx, below_entry_idx))
            # Check gap with the entry ABOVE (newer, lower index).
            above_entry_idx = None
            for j in range(idx - 1, -1, -1):
                if isinstance(self._rows[j], EntryRow):  # type: ignore[attr-defined]
                    above_entry_idx = j
                    break
            if above_entry_idx is not None:
                pairs_to_check.add((above_entry_idx, idx))

        # Only recalculate gaps where at least one side changed.
        for newer_idx, older_idx in pairs_to_check:
            if newer_idx not in entry_indices and older_idx not in entry_indices:
                continue
            newer_row = self._rows[newer_idx]  # type: ignore[attr-defined]
            older_row = self._rows[older_idx]  # type: ignore[attr-defined]
            assert isinstance(newer_row, EntryRow) and isinstance(older_row, EntryRow)

            newer_entry = newer_row.entry
            older_entry = older_row.entry

            # Find any existing gap/overlap row between them.
            gap_idx: int | None = None
            for j in range(newer_idx + 1, older_idx):
                if isinstance(self._rows[j], (GapRow, OverlapRow)):  # type: ignore[attr-defined]
                    gap_idx = j
                    break

            # Calculate new gap/overlap.
            new_gap_row = self._calc_gap_overlap(newer_entry, older_entry)

            if gap_idx is not None and new_gap_row is not None:
                # Update existing gap/overlap widget.
                old_gap = self._rows[gap_idx]  # type: ignore[attr-defined]
                self._rows[gap_idx] = new_gap_row  # type: ignore[attr-defined]
                if gap_idx < len(nodes):
                    old_widget = nodes[gap_idx]
                    if isinstance(new_gap_row, GapRow) and isinstance(old_widget, GapItem):
                        old_widget._duration = new_gap_row.duration
                        old_widget.query("Label").first(Label).update(
                            f"  ╌╌╌  gap  {self._fmt_dur(new_gap_row.duration)}  ╌╌╌"
                        )
                    elif isinstance(new_gap_row, OverlapRow) and isinstance(old_widget, OverlapItem):
                        old_widget._duration = new_gap_row.duration
                        old_widget.query("Label").first(Label).update(
                            f"  ⚠  overlap  {self._fmt_dur(new_gap_row.duration)}"
                        )
                    else:
                        # Type changed (gap→overlap or vice versa); replace widget.
                        new_widget = self._make_gap_widget(new_gap_row)
                        old_widget.remove()
                        if newer_idx < len(nodes):
                            lv.mount(new_widget, after=nodes[newer_idx])
            elif gap_idx is not None and new_gap_row is None:
                # Remove existing gap/overlap (entries are now adjacent).
                self._rows.pop(gap_idx)  # type: ignore[attr-defined]
                if gap_idx < len(nodes):
                    nodes[gap_idx].remove()
                # Adjust entry_indices for shifted positions.
            elif gap_idx is None and new_gap_row is not None:
                # Insert new gap/overlap row.
                insert_pos = newer_idx + 1
                self._rows.insert(insert_pos, new_gap_row)  # type: ignore[attr-defined]
                new_widget = self._make_gap_widget(new_gap_row)
                if newer_idx < len(nodes):
                    lv.mount(new_widget, after=nodes[newer_idx])

        # 4. Update totals from current rows (no DB reload).
        entries = [r.entry for r in self._rows if isinstance(r, EntryRow)]  # type: ignore[attr-defined]
        self._update_totals(entries)  # type: ignore[attr-defined]
        self._update_status()  # type: ignore[attr-defined]

        # 5. Update subtitle (pending count).
        total_pending = len(self._changes) + (1 if self._saved_current_for_join is not None or self._saved_current is not None else 0)  # type: ignore[attr-defined]
        parts: list[str] = []
        if total_pending:
            parts.append(f"◆ {total_pending} uncommitted")
        if self._selected_starts:  # type: ignore[attr-defined]
            parts.append(f"◉ {len(self._selected_starts)} selected")  # type: ignore[attr-defined]
        self.sub_title = "  ·  ".join(parts)  # type: ignore[attr-defined]

    @staticmethod
    def _calc_gap_overlap(newer: DBEntry, older: DBEntry) -> GapRow | OverlapRow | None:
        """Calculate the gap or overlap between two adjacent timeline entries."""
        if newer.start is None or older.end is None:
            return None
        ns = newer.start.replace(second=0, microsecond=0)
        oe = older.end.replace(second=0, microsecond=0)
        # Don't create indicator for zero-duration entries.
        if newer.end is not None and ns >= newer.end.replace(second=0, microsecond=0):
            ns = newer.start
        if oe <= older.start.replace(second=0, microsecond=0) if older.start else False:
            oe = older.end
        delta_secs = (ns - oe).total_seconds()
        if delta_secs > 60:
            return GapRow(duration=timedelta(seconds=delta_secs))
        elif delta_secs < -60:
            return OverlapRow(duration=timedelta(seconds=-delta_secs))
        return None

    @staticmethod
    def _fmt_dur(d: timedelta) -> str:
        from .widgets.common import fmt_duration
        return fmt_duration(int(d.total_seconds()))

    @staticmethod
    def _make_gap_widget(row: GapRow | OverlapRow) -> GapItem | OverlapItem:
        if isinstance(row, GapRow):
            return GapItem(row.duration)
        return OverlapItem(row.duration)

    def _move_start(self, direction: int) -> None:
        entry = self._selected_entry()  # type: ignore[attr-defined]
        if entry is None or entry.start is None:
            return

        new_start = self._snap(entry.start, direction)
        prev = self._prev_entry_in_timeline(entry)
        changed: list[tuple[DBEntry, DBEntry]] = []

        if direction < 0:
            # Moving earlier — prevent crossing own end
            if entry.end is not None and new_start >= entry.end:
                return
            # Push prev entry's end back if we bump into it
            if prev is not None and prev.end is not None and new_start <= prev.end:
                new_prev = prev.model_copy(update={"end": new_start})
                self._replace_entry(prev, new_prev)  # type: ignore[attr-defined]
                changed.append((prev, new_prev))
        else:
            # Moving later — prevent crossing own end or (for running entries) now
            if entry.end is not None and new_start >= entry.end:
                return
            if entry.end is None and new_start > datetime.now(UTC):
                return
            # If aligned with prev entry's end, drag it along
            if prev is not None and prev.end is not None and entry.start == prev.end:
                new_prev = prev.model_copy(update={"end": new_start})
                self._replace_entry(prev, new_prev)  # type: ignore[attr-defined]
                changed.append((prev, new_prev))

        new_entry = entry.model_copy(update={"start": new_start})
        self._replace_entry(entry, new_entry)  # type: ignore[attr-defined]
        changed.append((entry, new_entry))
        self._refresh_timeline_move(changed)

    def _move_end(self, direction: int) -> None:
        entry = self._selected_entry()  # type: ignore[attr-defined]
        if entry is None or entry.end is None:
            return

        new_end = self._snap(entry.end, direction)
        nxt = self._next_entry_in_timeline(entry)
        changed: list[tuple[DBEntry, DBEntry]] = []

        if direction > 0:
            # Moving later — prevent crossing own start
            if entry.start is not None and new_end <= entry.start:
                return
            # Push next entry's start forward if we bump into it
            if nxt is not None and nxt.start is not None and new_end >= nxt.start:
                new_nxt = nxt.model_copy(update={"start": new_end})
                self._replace_entry(nxt, new_nxt)  # type: ignore[attr-defined]
                changed.append((nxt, new_nxt))
        else:
            # Moving earlier — prevent crossing own start
            if entry.start is not None and new_end <= entry.start:
                return
            # If aligned with next entry's start, drag it along
            if nxt is not None and nxt.start is not None and entry.end == nxt.start:
                new_nxt = nxt.model_copy(update={"start": new_end})
                self._replace_entry(nxt, new_nxt)  # type: ignore[attr-defined]
                changed.append((nxt, new_nxt))

        new_entry = entry.model_copy(update={"end": new_end})
        self._replace_entry(entry, new_entry)  # type: ignore[attr-defined]
        changed.append((entry, new_entry))
        self._refresh_timeline_move(changed)

    def action_align_entry(self) -> None:
        if not self._timeline_mode:
            return
        entry = self._selected_entry()  # type: ignore[attr-defined]
        if entry is None or entry.start is None:
            return
        prev = self._prev_entry_in_timeline(entry)
        if prev is None or prev.end is None:
            return
        if entry.end is not None and prev.end >= entry.end:
            return  # would place start at or past own end
        if entry.end is None and prev.end > datetime.now(UTC):
            return  # running entry cannot start in the future
        new_entry = entry.model_copy(update={"start": prev.end})
        self._replace_entry(entry, new_entry)  # type: ignore[attr-defined]
        self._refresh_timeline_move([(entry, new_entry)])

    def action_join_with_prev(self) -> None:
        if not self._timeline_mode:
            return
        entry = self._selected_entry()  # type: ignore[attr-defined]
        if entry is None:
            return
        prev = self._prev_entry_in_timeline(entry)
        if prev is None or prev is self.db.current:  # type: ignore[attr-defined]
            return
        if entry is self.db.current:  # type: ignore[attr-defined]
            was_new = self._changes.is_new(prev)  # type: ignore[attr-defined]
            if not was_new:
                self._changes.mark_deleted(prev)  # type: ignore[attr-defined]
            self._changes.discard(prev)  # type: ignore[attr-defined]
            if self._saved_current_for_join is None:  # type: ignore[attr-defined]
                self._saved_current_for_join = self.db.current  # type: ignore[attr-defined]
            self.db.current = prev.model_copy(update={"end": None})  # type: ignore[attr-defined]
            if entry.start is None or prev.start is None or entry.start.date() != prev.start.date():
                self._refresh_list(focus_entry_start=prev.start)  # type: ignore[attr-defined]
                return

            lv: ListView = self.query_one(ListView)  # type: ignore[attr-defined]
            nodes = lv._nodes

            current_idx: int | None = None
            prev_idx: int | None = None
            for i, row in enumerate(self._rows):  # type: ignore[attr-defined]
                if isinstance(row, EntryRow) and row.entry is entry:
                    current_idx = i
                elif isinstance(row, EntryRow) and row.entry is prev:
                    prev_idx = i
                    if current_idx is not None:
                        break

            if current_idx is None or prev_idx is None or prev_idx <= current_idx:
                self._refresh_list(focus_entry_start=prev.start)  # type: ignore[attr-defined]
                return

            for _ in range(prev_idx - current_idx):
                self._rows.pop(current_idx)  # type: ignore[attr-defined]
                if current_idx < len(nodes):
                    nodes[current_idx].remove()

            new_current = self.db.current  # type: ignore[attr-defined]
            if (
                new_current is not None
                and current_idx < len(self._rows)  # type: ignore[attr-defined]
                and isinstance(self._rows[current_idx], EntryRow)  # type: ignore[attr-defined]
            ):
                row = self._rows[current_idx]  # type: ignore[attr-defined]
                row.entry = new_current
                if current_idx < len(nodes):
                    widget = nodes[current_idx]
                    if isinstance(widget, EntryItem):
                        widget.entry = new_current
                        widget._is_current = True
                        widget._is_pending = True
                        widget._is_joined = True
                        widget._is_deleted = False
                        widget.refresh_display()

                if current_idx < len(lv._nodes) and not lv._nodes[current_idx].disabled:
                    lv.index = current_idx
                    lv.scroll_to_widget(lv._nodes[current_idx], animate=False)

            entries = [r.entry for r in self._rows if isinstance(r, EntryRow)]  # type: ignore[attr-defined]
            self._update_totals(entries)  # type: ignore[attr-defined]
            self._update_status()  # type: ignore[attr-defined]
            if self.db.current is not None and self.db.current.description:  # type: ignore[attr-defined]
                self.title = f"Time Tracker — {self.db.current.description}"  # type: ignore[attr-defined]
            elif self.db.current is not None:  # type: ignore[attr-defined]
                self.title = "Time Tracker — Tracking"  # type: ignore[attr-defined]
            else:
                self.title = "Time Tracker"  # type: ignore[attr-defined]
            total_pending = len(self._changes) + (1 if self._saved_current_for_join is not None or self._saved_current is not None else 0)  # type: ignore[attr-defined]
            parts: list[str] = []
            if total_pending:
                parts.append(f"◆ {total_pending} uncommitted")
            if self._selected_starts:  # type: ignore[attr-defined]
                parts.append(f"◉ {len(self._selected_starts)} selected")  # type: ignore[attr-defined]
            self.sub_title = "  ·  ".join(parts)  # type: ignore[attr-defined]
            return
        if entry.end is None:
            return
        # Extend prev's end to cover this entry's end time, keeping prev's fields
        new_prev = prev.model_copy(update={"end": entry.end})
        self._replace_entry(prev, new_prev)  # type: ignore[attr-defined]
        # Delete the highlighted entry
        was_pending = self._changes.is_pending(entry)  # type: ignore[attr-defined]
        was_new = self._changes.is_new(entry)  # type: ignore[attr-defined]
        if not was_new:
            self._changes.mark_deleted(entry)  # type: ignore[attr-defined]
        self._changes.discard(entry)  # type: ignore[attr-defined]
        if was_new or was_pending:
            self._refresh_list(focus_entry_start=prev.start)  # type: ignore[attr-defined]
            return

        self._refresh_timeline_move([(prev, new_prev)])
        lv: ListView = self.query_one(ListView)  # type: ignore[attr-defined]
        nodes = lv._nodes
        for i, row in enumerate(self._rows):  # type: ignore[attr-defined]
            if isinstance(row, EntryRow) and row.entry is entry:
                if i < len(nodes):
                    widget = nodes[i]
                    if isinstance(widget, EntryItem):
                        widget._is_pending = False
                        widget._is_deleted = True
                        widget.refresh_display()
                break

    def action_toggle_timeline(self) -> None:
        self._timeline_mode = not self._timeline_mode
        self._refresh_list()  # type: ignore[attr-defined]
