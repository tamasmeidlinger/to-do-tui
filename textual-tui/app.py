"""Textual version of the personal to-do interface."""

from __future__ import annotations

import calendar
import json
import os
import sys
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.geometry import NULL_OFFSET, Region, Size
from textual.layout import Layout, WidgetPlacement
from textual.reactive import Reactive
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import Input, Label, Static, TextArea
from textual.widget import Widget
from rich.cells import cell_len
from rich.text import Text

# This folder has a hyphen in its name and is run directly from the project root.
# Add the project root so the existing utils package stays available.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
DAY_TODO_UTILS = PROJECT_ROOT / "utils" / "todo-on-day-x"
if str(DAY_TODO_UTILS) not in sys.path:
    sys.path.insert(0, str(DAY_TODO_UTILS))

from utils.add_todo import add_todo
from utils.add_category import add_category
from utils.delete_category import delete_category
from utils.delete_todo import delete_todo
from utils.edit_todo import edit_todo
from utils.rearrange_categories import rearrange_categories
from utils.rearrange_todos import rearrange_todos
from utils.todo_priority import update_todo_priority
from todo_on_day_x import (
    add_day_todo,
    delete_day_todo,
    edit_day_todo,
    load_day_todos,
    rearrange_day_todo,
    set_day_date,
)

MONTH_ABBREVIATIONS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
PRIORITY_COLORS = {
    1: "#FFD166",
    2: "#FFB86B",
    3: "#FF965E",
    4: "#FF6B6B",
}


def _todo_priority(todo: dict[str, Any]) -> int:
    priority = todo.get("priority", 1)
    if isinstance(priority, bool) or not isinstance(priority, int):
        return 1
    return priority if priority in range(1, 5) else 1


class CategoryWrapLayout(Layout):
    """Place category tabs in a natural left-to-right flow that wraps by row."""

    name = "category-wrap"

    def __init__(self, horizontal_gap: int = 1, row_gap: int = 1) -> None:
        self.horizontal_gap = horizontal_gap
        self.row_gap = row_gap

    def arrange(
        self,
        parent: Widget,
        children: list[Widget],
        size: Size,
        greedy: bool = True,
    ) -> list[WidgetPlacement]:
        parent.pre_layout(self)
        viewport = parent.app.viewport_size
        placements: list[WidgetPlacement] = []
        x = y = row_height = 0
        row_has_children = False

        for child in children:
            box = child._get_box_model(
                size,
                viewport,
                Fraction(size.width),
                Fraction(size.height),
                constrain_width=True,
                greedy=greedy,
            )
            width, height = int(box.width), int(box.height)
            margin = box.margin
            gap = self.horizontal_gap if row_has_children else 0
            outer_width = margin.left + width + margin.right

            if row_has_children and x + gap + outer_width > size.width:
                x = 0
                y += row_height + self.row_gap
                row_height = 0
                row_has_children = False
                gap = 0

            x += gap + margin.left
            placements.append(
                WidgetPlacement(
                    Region(x, y + margin.top, width, height),
                    NULL_OFFSET,
                    margin,
                    child,
                )
            )
            x += width + margin.right
            row_height = max(row_height, margin.top + height + margin.bottom)
            row_has_children = True

        return placements


class CategoryTabBar(Widget):
    """A category tab container using a wrapping flow layout."""

    DEFAULT_CSS = """
    CategoryTabBar {
        width: 1fr;
        height: auto;
        overflow: hidden hidden;
    }
    """

    def __init__(self, *children: Widget, **kwargs: Any) -> None:
        super().__init__(*children, **kwargs)
        self._default_layout = CategoryWrapLayout()


def _category_bindings() -> list[Binding]:
    return [
        Binding(key, f"select_category({index})", show=False)
        for index, key in enumerate("123456789")
    ]


class TodoApp(App[None]):
    """Category-based to-do TUI with normal and select modes."""

    TITLE = "To-do"
    theme = Reactive("textual-dark")
    CSS = """
    Screen {
        background: $background;
        color: $foreground;
    }
    #app-frame {
        height: 1fr;
    }
    #categories {
        height: auto;
        padding: 0 1;
        margin-bottom: 2;
        overflow-x: hidden;
    }
    #categories.hidden {
        display: none;
    }
    #no-categories {
        display: none;
        height: 1;
        padding: 0 1;
        color: $secondary;
    }
    #no-categories.visible {
        display: block;
    }
    #section-header {
        display: none;
        height: 2;
        padding: 0 2;
        margin-bottom: 1;
        color: $foreground;
        text-style: bold;
        content-align: left middle;
    }
    #section-header.visible {
        display: block;
    }
    .category-tab {
        height: 1;
        width: auto;
        max-width: 100%;
        padding: 0 1;
        background: $surface;
        color: $foreground;
        content-align: left middle;
    }
    .category-tab.hidden {
        display: none;
    }
    .category-tab.active {
        background: $primary;
        color: $background;
        text-style: bold;
    }
    #status-bar {
        height: 2;
        padding: 0 2;
        margin-bottom: 1;
    }
    #mode {
        width: auto;
        height: 1;
        padding: 0 1;
        margin-right: 2;
        background: $panel;
        color: $foreground;
        text-style: bold;
        content-align: left middle;
    }
    #status {
        width: 1fr;
        height: 2;
        padding: 0 1;
        color: $foreground;
    }
    #status.error {
        color: $error;
    }
    #status.warning {
        color: $warning;
    }
    #status.success {
        color: $success;
    }
    #status.info {
        color: $secondary;
    }
    #todo-panel {
        height: 1fr;
        margin: 0 2 1 2;
        padding: 0 1;
        border: round $accent;
        background: $background;
    }
    #todo-heading {
        height: 1;
        color: $foreground;
        text-style: bold;
    }
    #todo-scroll {
        height: 1fr;
    }
    #todo-lines {
        width: 1fr;
    }
    #help {
        height: 2;
        padding: 0 2;
        color: $foreground;
    }
    Input {
        border: round $panel;
        background: $surface;
        color: $foreground;
    }
    Input:focus {
        border: round $accent;
        background-tint: $background 0%;
    }
    TextArea {
        border: round $panel;
        background: $surface;
        color: $foreground;
    }
    TextArea:focus {
        border: round $accent;
    }
    """

    BINDINGS = [
        *_category_bindings(),
        Binding("0", "enter_date_filter", "Date filter"),
        Binding("ctrl+j", "enter_day_todos", "To-dos for a day"),
        Binding("i", "enter_select", "Select / insert mode"),
        Binding("enter", "enter_select", show=False),
        Binding("escape", "back", "Back / quit"),
        Binding("q", "back", show=False),
        Binding("j", "previous_category", show=False),
        Binding("J", "move_todo_down", show=False),
        Binding("down", "move_down", show=False),
        Binding("k", "next_category", show=False),
        Binding("K", "move_todo_up", show=False),
        Binding("up", "move_up", show=False),
        Binding("a", "add_todo", "Add", show=False),
        Binding("v", "view_todo", "View", show=False),
        Binding("d", "date_or_delete", "Date / delete", show=False),
        Binding("x", "delete_selected_todo", "Delete", show=False),
        Binding("e", "edit_todo", "Edit", show=False),
        Binding("r", "rearrange_todo", "Reorder", show=False),
        Binding("m", "move_todo", "Move to category", show=False),
        Binding("-", "decrease_priority", "Lower priority", show=False),
        Binding("+", "increase_priority", "Raise priority", show=False),
    ]

    def __init__(self, path: str | Path | None = None):
        requested_theme = os.environ.get("TEXTUAL_THEME")
        super().__init__()
        self.register_theme(
            Theme(
                name="everforest",
                primary="#b8d893",
                secondary="#83c092",
                warning="#dbbc7f",
                error="#e67e80",
                success="#a7c080",
                accent="#a7c080",
                foreground="#d3c6aa",
                background="#232a2e",
                surface="#2d353b",
                panel="#343f44",
                boost="#3d484d",
                dark=True,
            )
        )
        self.register_theme(
            Theme(
                name="tamasm",
                primary="#84a8c6",
                secondary="#b4befe",
                warning="#f9e2af",
                error="#f38ba8",
                success="#a6e3a1",
                accent="#84a8c6",
                foreground="#cdd6f4",
                background="#292c35",
                surface="#313244",
                panel="#45475a",
                boost="#585b70",
                dark=True,
            )
        )
        if requested_theme:
            selected_theme = self.get_theme(requested_theme)
            if selected_theme is not None:
                self.theme = selected_theme.name
        self.path = (
            Path(path) if path is not None else Path.cwd() / "data" / "to-do-test.json"
        )
        self.day_todos_path = PROJECT_ROOT / "data" / "todo-on-day-x.json"
        self.categories: list[dict[str, Any]] = []
        self.category_index = 0
        self.todo_index = 0
        self.select_mode = False
        today = date.today()
        self.date_filter_start = today - timedelta(days=today.weekday())
        self.date_filter_end = self.date_filter_start + timedelta(days=6)
        self.date_filter_mode = False
        self.day_todos_mode = False
        self.day_select_mode = False
        self.day_todo_index = 0
        self.day_data: dict[str, Any] = {"date": date.today().isoformat(), "toDos": []}
        self.message = ""
        self._load_data()

    @property
    def current_category(self) -> dict[str, Any] | None:
        if not self.categories:
            return None
        return self.categories[self.category_index]

    @property
    def current_todos(self) -> list[dict[str, Any]]:
        category = self.current_category
        todos = category.get("toDos", []) if category else []
        if not isinstance(todos, list):
            return []
        return sorted(todos, key=_todo_priority, reverse=True)

    @property
    def current_todo(self) -> dict[str, Any] | None:
        if 0 <= self.todo_index < len(self.current_todos):
            return self.current_todos[self.todo_index]
        return None

    @property
    def date_filtered_todos(self) -> list[tuple[str, dict[str, Any]]]:
        matching: list[tuple[str, dict[str, Any]]] = []
        for category in self.categories:
            todos = category.get("toDos", [])
            if not isinstance(todos, list):
                continue
            category_name = str(category.get("categoryName") or "Category")
            for todo in todos:
                if not isinstance(todo, dict):
                    continue
                try:
                    todo_date = date.fromisoformat(todo.get("date", ""))
                except (TypeError, ValueError):
                    continue
                if self.date_filter_start <= todo_date <= self.date_filter_end:
                    matching.append((category_name, todo))
        return sorted(
            matching,
            key=lambda item: _todo_priority(item[1]),
            reverse=True,
        )

    @property
    def current_day_todos(self) -> list[dict[str, Any]]:
        todos = self.day_data.get("toDos", [])
        return todos if isinstance(todos, list) else []

    @property
    def current_day_todo(self) -> dict[str, Any] | None:
        if 0 <= self.day_todo_index < len(self.current_day_todos):
            return self.current_day_todos[self.day_todo_index]
        return None

    def _load_data(self) -> None:
        try:
            with self.path.open(encoding="utf-8") as file:
                data = json.load(file)
            if not isinstance(data, list):
                raise ValueError("Expected a list of categories")
            self.categories = data[:9]
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            self.categories = []
            self.message = f"Could not read {self.path}: {exc}"
        self.category_index = min(self.category_index, max(0, len(self.categories) - 1))
        self.todo_index = min(self.todo_index, max(0, len(self.current_todos) - 1))

    def compose(self) -> ComposeResult:
        with Vertical(id="app-frame"):
            with CategoryTabBar(id="categories"):
                yield Static("No categories", id="no-categories", classes="visible")
                for index in range(9):
                    yield Static(
                        "", id=f"category-{index}", classes="category-tab hidden"
                    )
            yield Static("", id="section-header", markup=False)
            with Horizontal(id="status-bar"):
                yield Static("NORMAL", id="mode", markup=False)
                yield Static(self.message, id="status", markup=False)
            with Vertical(id="todo-panel"):
                yield Static("Todos", id="todo-heading", markup=False)
                with VerticalScroll(id="todo-scroll"):
                    yield Static(id="todo-lines")
            yield Static("", id="help")

    def on_mount(self) -> None:
        self.call_after_refresh(self.refresh_view)

    def refresh_view(self) -> None:
        if not self.is_mounted:
            return
        category = self.current_category
        if self.date_filter_mode:
            heading = "To-dos by date"
        elif self.day_todos_mode:
            heading = "To-do on day x"
        else:
            heading = category.get("categoryName", "Todos") if category else "Todos"
        self.query_one("#todo-heading", Static).update(Text(str(heading)))
        if self.date_filter_mode:
            mode_label = "FILTER"
        elif self.day_todos_mode:
            mode_label = "SELECT" if self.day_select_mode else "NORMAL"
        else:
            mode_label = "SELECT" if self.select_mode else "NORMAL"
        self.query_one("#mode", Static).update(mode_label)
        self._update_status()
        section_mode = self.date_filter_mode or self.day_todos_mode
        self.query_one("#categories").set_class(section_mode, "hidden")
        section_header = self.query_one("#section-header", Static)
        section_header.set_class(section_mode, "visible")
        if self.date_filter_mode:
            section_header.update(self._format_date_range())
        elif self.day_todos_mode:
            section_header.update(self._format_day_date())

        rendered = Text()
        if self.date_filter_mode:
            self._render_date_filtered_todos(rendered)
        elif self.day_todos_mode:
            if not self.current_day_todos:
                rendered.append("Nothing to do", style="dim")
            else:
                for index, todo in enumerate(self.current_day_todos):
                    title = str(todo.get("title", "")).replace("\n", " ")
                    line = Text(f"{index + 1}. {title}")
                    if self.day_select_mode and index == self.day_todo_index:
                        line.stylize("bold reverse")
                    rendered.append(line)
                    if index < len(self.current_day_todos) - 1:
                        rendered.append("\n")
        elif not self.current_todos:
            if category:
                rendered.append("No to-dos in this category.", style="dim")
        else:
            line_width = self.query_one("#todo-lines", Static).size.width
            for index, todo in enumerate(self.current_todos):
                title = str(todo.get("title", "")).replace("\n", " ")
                prefix = f"{index + 1}. "
                priority = todo.get("priority", 1)
                if (
                    isinstance(priority, bool)
                    or not isinstance(priority, int)
                    or priority not in range(1, 5)
                ):
                    priority = 1
                priority_label = f"!{priority}"
                try:
                    selected_date = date.fromisoformat(todo.get("date", ""))
                    date_label = (
                        f"{selected_date.day} "
                        f"{MONTH_ABBREVIATIONS[selected_date.month - 1]}"
                    )
                except (TypeError, ValueError):
                    date_label = ""
                suffix_width = cell_len(priority_label)
                if date_label:
                    suffix_width += cell_len(date_label) + 1
                title_width = max(
                    0,
                    line_width
                    - cell_len(prefix)
                    - suffix_width
                    - 1,
                )
                if cell_len(title) > title_width:
                    while title and cell_len(title + "…") > title_width:
                        title = title[:-1]
                    title = f"{title}…" if title_width else ""
                selected = self.select_mode and index == self.todo_index
                line = Text(f"{prefix}{title}")
                gap = max(
                    1,
                    line_width - cell_len(line.plain) - suffix_width,
                )
                line.append(" " * gap)
                if date_label:
                    line.append(
                        date_label,
                        style="bold reverse" if selected else "dim",
                    )
                    line.append(" ")
                line.append(priority_label, style=PRIORITY_COLORS[priority])
                if selected:
                    line.stylize("bold reverse")
                rendered.append(line)
                if index < len(self.current_todos) - 1:
                    rendered.append("\n")
        self.query_one("#todo-lines", Static).update(rendered)
        self.query_one("#no-categories", Static).set_class(
            not self.categories, "visible"
        )
        category_labels = [
            f"{index + 1}. {category.get('categoryName') or 'Category'}"
            for index, category in enumerate(self.categories)
        ]
        category_tabs = self.query(".category-tab")
        for index, category_tab in enumerate(category_tabs):
            visible = index < len(self.categories)
            category_tab.update(Text(category_labels[index]) if visible else "")
            category_tab.set_class(not visible, "hidden")
            category_tab.set_class(visible and index == self.category_index, "active")
        if self.date_filter_mode:
            help_items = [
                ("e", "change range"),
                ("j/k", "scroll"),
                ("Esc", "back to to-dos"),
            ]
        elif self.day_todos_mode:
            help_items = (
                [
                    ("j/k", "move"),
                    ("a", "add"),
                    ("v", "view"),
                    ("d", "delete"),
                    ("e", "edit"),
                    ("r", "reorder"),
                    ("Esc", "back"),
                ]
                if self.day_select_mode
                else [
                    ("e", "choose date"),
                    ("i", "select"),
                    ("Esc", "back to to-dos"),
                ]
            )
        elif self.select_mode:
            help_items = [
                ("j/k", "move"),
                ("J/K", "reorder within priority"),
                ("-/+", "lower/raise priority"),
                ("a", "add"),
                ("v", "view"),
                ("d", "date"),
                ("x", "delete"),
                ("e", "edit"),
                ("m", "move category"),
                ("Esc", "back"),
            ]
        else:
            help_items = [
                ("1-9", "switch"),
                ("j/k", "previous/next category"),
                ("a", "add category"),
                ("d", "delete category"),
                ("r", "reorder categories"),
                ("i", "select"),
                ("0", "date filter"),
                ("Ctrl+J", "day to-dos"),
                ("Esc", "quit"),
            ]
        help_text = Text()
        for index, (shortcut, description) in enumerate(help_items):
            if index:
                help_text.append("  ·  ", style="dim")
            help_text.append(shortcut, style="bold")
            help_text.append(f" {description}")
        self.query_one("#help", Static).update(help_text)

    def _render_date_filtered_todos(self, rendered: Text) -> None:
        todos = self.date_filtered_todos
        if not todos:
            rendered.append("No dated to-dos in this range.", style="dim")
            return

        line_width = self.query_one("#todo-lines", Static).size.width
        for index, (category_name, todo) in enumerate(todos):
            title = f"{category_name}: {todo.get('title', '')}".replace("\n", " ")
            prefix = f"{index + 1}. "
            selected_date = date.fromisoformat(todo["date"])
            date_label = (
                f"{selected_date.day} "
                f"{MONTH_ABBREVIATIONS[selected_date.month - 1]}"
            )
            priority = _todo_priority(todo)
            priority_label = f"!{priority}"
            suffix_width = cell_len(date_label) + 1 + cell_len(priority_label)
            title_width = max(
                0,
                line_width - cell_len(prefix) - suffix_width - 1,
            )
            if cell_len(title) > title_width:
                while title and cell_len(title + "…") > title_width:
                    title = title[:-1]
                title = f"{title}…" if title_width else ""

            line = Text(f"{prefix}{title}")
            gap = max(1, line_width - cell_len(line.plain) - suffix_width)
            line.append(" " * gap)
            line.append(date_label, style="dim")
            line.append(" ")
            line.append(priority_label, style=PRIORITY_COLORS[priority])
            rendered.append(line)
            if index < len(todos) - 1:
                rendered.append("\n")

    def _format_date_range(self) -> str:
        start_month = MONTH_ABBREVIATIONS[self.date_filter_start.month - 1]
        end_month = MONTH_ABBREVIATIONS[self.date_filter_end.month - 1]
        return (
            f"{self.date_filter_start.day} {start_month} - "
            f"{self.date_filter_end.day} {end_month}"
        )

    def _format_day_date(self) -> str:
        try:
            selected = date.fromisoformat(self.day_data["date"])
        except (KeyError, TypeError, ValueError):
            return "Choose a date"
        return f"{selected.day} {MONTH_ABBREVIATIONS[selected.month - 1]}"

    def _set_message(self, message: str) -> None:
        self.message = message
        if self.is_mounted:
            self._update_status()

    def _update_status(self) -> None:
        status = self.query_one("#status", Static)
        status.update(self.message)
        level = self._status_level()
        for name in ("error", "warning", "success", "info"):
            status.set_class(level == name, name)

    def _status_level(self) -> str:
        message = self.message
        if not message:
            return "info"

        normalized = message.lower()
        if (
            message.startswith("Error:")
            or message.startswith("Could not")
            or "failed" in normalized
            or "not saved" in normalized
        ):
            return "error"
        elif normalized.startswith(
            (
                "maximum",
                "title cannot",
                "category name cannot",
                "enter a whole number",
                "choose a valid date",
            )
        ):
            return "warning"
        elif normalized.endswith((" added", " deleted", " saved", " moved")):
            return "success"
        return "info"

    def _report_error(self, message: str) -> None:
        self._set_message(f"Error: {message}")

    def action_enter_date_filter(self) -> None:
        if self.select_mode or self.date_filter_mode or self.day_todos_mode:
            return
        self.date_filter_mode = True
        self._set_message("")
        self.refresh_view()

    def action_enter_day_todos(self) -> None:
        if self.select_mode or self.date_filter_mode or self.day_todos_mode:
            return
        self.day_todos_mode = True
        self.day_select_mode = False
        self.day_data = load_day_todos(self.day_todos_path, self._report_error)
        self.day_todo_index = min(
            self.day_todo_index, max(0, len(self.current_day_todos) - 1)
        )
        self.refresh_view()

    def action_select_category(self, index: int) -> None:
        if (
            not self.date_filter_mode
            and not self.day_todos_mode
            and not self.select_mode
            and 0 <= index < len(self.categories)
        ):
            self.category_index = index
            self.todo_index = 0
            self._set_message("")
            self.refresh_view()

    def action_enter_select(self) -> None:
        if self.date_filter_mode:
            return
        if self.day_todos_mode:
            self.day_select_mode = True
            self.day_todo_index = min(
                self.day_todo_index, max(0, len(self.current_day_todos) - 1)
            )
            self._set_message("Select a to-do")
            self.refresh_view()
            return
        if self.current_category:
            self.select_mode = True
            self.todo_index = min(self.todo_index, max(0, len(self.current_todos) - 1))
            self._set_message("Select a to-do")
            self.refresh_view()

    def action_back(self) -> None:
        if self.date_filter_mode:
            self.date_filter_mode = False
            self._set_message("Back to to-dos")
            self.refresh_view()
            return
        if self.day_todos_mode:
            if self.day_select_mode:
                self.day_select_mode = False
                self._set_message("Normal mode")
            else:
                self.day_todos_mode = False
                self._set_message("Back to to-dos")
            self.refresh_view()
            return
        if self.select_mode:
            self.select_mode = False
            self._set_message("Normal mode")
            self.refresh_view()
        else:
            self.exit()

    def action_move_down(self) -> None:
        if self.date_filter_mode:
            self.query_one("#todo-scroll", VerticalScroll).scroll_down(animate=False)
            return
        if self.day_todos_mode and self.day_select_mode and self.current_day_todos:
            self.day_todo_index = min(
                len(self.current_day_todos) - 1, self.day_todo_index + 1
            )
            self.refresh_view()
            return
        if self.select_mode and self.current_todos:
            self.todo_index = min(len(self.current_todos) - 1, self.todo_index + 1)
            self.refresh_view()

    def action_move_up(self) -> None:
        if self.date_filter_mode:
            self.query_one("#todo-scroll", VerticalScroll).scroll_up(animate=False)
            return
        if self.day_todos_mode and self.day_select_mode and self.current_day_todos:
            self.day_todo_index = max(0, self.day_todo_index - 1)
            self.refresh_view()
            return
        if self.select_mode and self.current_todos:
            self.todo_index = max(0, self.todo_index - 1)
            self.refresh_view()

    def action_previous_category(self) -> None:
        if self.date_filter_mode:
            self.action_move_down()
            return
        if not self.day_todos_mode and not self.select_mode:
            if self.categories:
                self.category_index = (self.category_index - 1) % len(self.categories)
                self.todo_index = 0
                self._set_message("")
                self.refresh_view()
            return
        self.action_move_down()

    def action_next_category(self) -> None:
        if self.date_filter_mode:
            self.action_move_up()
            return
        if not self.day_todos_mode and not self.select_mode:
            if self.categories:
                self.category_index = (self.category_index + 1) % len(self.categories)
                self.todo_index = 0
                self._set_message("")
                self.refresh_view()
            return
        self.action_move_up()

    def action_decrease_priority(self) -> None:
        self._change_todo_priority(-1)

    def action_increase_priority(self) -> None:
        self._change_todo_priority(1)

    def _change_todo_priority(self, amount: int) -> None:
        if self.date_filter_mode or self.day_todos_mode or not self.select_mode:
            return
        todo, category = self.current_todo, self.current_category
        if not todo or not category:
            return

        current = todo.get("priority", 1)
        if (
            isinstance(current, bool)
            or not isinstance(current, int)
            or current not in range(1, 5)
        ):
            current = 1
        updated = max(1, min(4, current + amount))
        if updated == current:
            return

        self.message = ""
        if update_todo_priority(
            category["id"], self.path, todo["id"], updated, self._report_error
        ):
            selected_id = todo["id"]
            self._load_data()
            self.todo_index = next(
                (
                    index
                    for index, item in enumerate(self.current_todos)
                    if item.get("id") == selected_id
                ),
                0,
            )
            self._set_message("")
        else:
            self._set_message(self.message or "Priority update failed")
        self.refresh_view()

    def action_add_todo(self) -> None:
        if self.date_filter_mode:
            return
        if self.day_todos_mode:
            if not self.day_select_mode:
                return
            self.push_screen(
                FormDialog(
                    "Add a to-do for this date",
                    [("Title", "", False), ("Details", "", True)],
                ),
                self._added_day_todo,
            )
            return
        if not self.select_mode:
            if len(self.categories) >= 9:
                self._set_message("Maximum of 9 categories reached")
                return
            self.push_screen(
                FormDialog("Add a category", [("Name", "", False)]),
                self._added_category,
            )
            return
        if not self.current_category:
            return
        self.push_screen(
            FormDialog(
                "Add a to-do",
                [
                    ("Title", "", False),
                    ("Details", "", True),
                    ("Date (optional)", "", False),
                ],
                date_fields={2},
            ),
            self._added_todo,
        )

    def _added_category(self, values: list[str] | None) -> None:
        if values is None:
            return
        name = values[0].strip()
        if not name:
            self._set_message("Category name cannot be empty")
            return
        self.message = ""
        if add_category(name, self.path, self._report_error):
            self._load_data()
            self.category_index = max(0, len(self.categories) - 1)
            self.todo_index = 0
            self._set_message("Category added")
        else:
            self._set_message(self.message or "Add category failed")
        self.refresh_view()

    def _added_todo(self, values: list[str] | None) -> None:
        if values is None:
            return
        title, details, selected_date = values
        if not title.strip():
            self._set_message("Title cannot be empty")
            return
        selected_date = selected_date.strip()
        if selected_date:
            try:
                parsed_date = date.fromisoformat(selected_date)
            except ValueError:
                self._set_message("Choose a valid date")
                return
            if parsed_date.isoformat() != selected_date:
                self._set_message("Choose a valid date")
                return
        category = self.current_category
        self.message = ""
        new_todo = {"title": title, "details": details or None, "priority": 1}
        if selected_date:
            new_todo["date"] = selected_date
        if category and add_todo(
            category["id"],
            self.path,
            new_todo,
            self._report_error,
        ):
            self._load_data()
            self.todo_index = max(0, len(self.current_todos) - 1)
            self._set_message("To-do added")
            self.refresh_view()
        elif not self.message:
            self._set_message("Add failed")

    def action_view_todo(self) -> None:
        if self.day_todos_mode:
            todo = self.current_day_todo
            if not self.day_select_mode or not todo:
                return
            self.push_screen(
                InfoDialog(
                    str(todo.get("title", "")),
                    "",
                    body=str(todo.get("details") or "(No details)"),
                    confirm_label="Close",
                )
            )
            return
        todo = self.current_todo
        if self.date_filter_mode or not self.select_mode or not todo:
            return
        title = str(todo.get("title", ""))
        details = str(todo.get("details") or "(No details)")
        self.push_screen(InfoDialog(title, "", body=details, confirm_label="Close"))

    def action_delete_todo(self) -> None:
        if self.date_filter_mode:
            return
        if self.day_todos_mode:
            todo = self.current_day_todo
            if not self.day_select_mode or not todo:
                return
            self.push_screen(
                InfoDialog(
                    f"Delete {todo.get('title', 'to-do')}?",
                    "Are you sure you want to delete this to-do?",
                    confirm_label="Delete",
                    destructive=True,
                ),
                lambda confirmed: self._deleted_day_todo(confirmed, todo),
            )
            return
        if not self.select_mode:
            category = self.current_category
            if not category:
                return
            todo_count = len(category.get("toDos", []))
            detail = (
                f" Its {todo_count} to-dos will also be deleted." if todo_count else ""
            )
            self.push_screen(
                InfoDialog(
                    f"Delete {category.get('categoryName', 'category')}?",
                    "Are you sure you want to delete this category?" + detail,
                    confirm_label="Delete",
                    destructive=True,
                ),
                lambda confirmed: self._deleted_category(confirmed, category),
            )
            return
        todo, category = self.current_todo, self.current_category
        if not todo or not category:
            return
        title = str(todo.get("title", ""))
        self.push_screen(
            InfoDialog(
                f"Delete {title}?",
                "Are you sure you want to delete this to-do?",
                confirm_label="Delete",
                destructive=True,
            ),
            lambda confirmed: self._deleted_todo(confirmed, category, todo),
        )

    def action_date_or_delete(self) -> None:
        if self.date_filter_mode:
            return
        if self.select_mode and not self.day_todos_mode:
            self.action_edit_todo_date()
            return
        self.action_delete_todo()

    def action_delete_selected_todo(self) -> None:
        if not self.date_filter_mode and (self.day_todos_mode or self.select_mode):
            self.action_delete_todo()

    def _deleted_category(
        self, confirmed: bool | None, category: dict[str, Any]
    ) -> None:
        if not confirmed:
            return
        self.message = ""
        old_index = self.category_index
        if delete_category(category["id"], self.path, self._report_error):
            self._load_data()
            self.category_index = min(old_index, max(0, len(self.categories) - 1))
            self.todo_index = 0
            self._set_message("Category deleted")
        else:
            self._set_message(self.message or "Delete category failed")
        self.refresh_view()

    def _deleted_todo(
        self, confirmed: bool | None, category: dict[str, Any], todo: dict[str, Any]
    ) -> None:
        if not confirmed:
            return
        self.message = ""
        if delete_todo(category["id"], self.path, todo["id"], self._report_error):
            self._load_data()
            self._set_message("To-do deleted")
            self.refresh_view()
        else:
            self._set_message(self.message or "Delete failed")

    def action_move_todo(self) -> None:
        if self.date_filter_mode or self.day_todos_mode or not self.select_mode:
            return
        todo, source_category = self.current_todo, self.current_category
        if not todo or not source_category:
            return
        target_categories = [
            category
            for category in self.categories
            if category.get("id") != source_category.get("id")
        ]
        if not target_categories:
            self._set_message("No other category to move this to-do to")
            return
        title = str(todo.get("title", ""))
        self.push_screen(
            CategoryPickerDialog(
                target_categories,
                title=f"Move {title!r} to a category",
            ),
            lambda selected: self._moved_todo(
                selected, source_category, todo, target_categories
            ),
        )

    def _moved_todo(
        self,
        selected: int | None,
        source_category: dict[str, Any],
        todo: dict[str, Any],
        target_categories: list[dict[str, Any]],
    ) -> None:
        if selected is None:
            return
        if not 0 <= selected < len(target_categories):
            self._set_message("Move failed: no category selected")
            return

        target_category = target_categories[selected]
        self.message = ""
        if not add_todo(
            target_category["id"], self.path, dict(todo), self._report_error
        ):
            self._set_message(self.message or "Move failed")
            self.refresh_view()
            return

        self.message = ""
        if not delete_todo(
            source_category["id"], self.path, todo["id"], self._report_error
        ):
            removal_error = self.message or "could not remove the original to-do"
            self.message = ""
            if delete_todo(
                target_category["id"], self.path, todo["id"], self._report_error
            ):
                self._set_message(
                    f"Move failed: {removal_error}. The original to-do was kept."
                )
            else:
                rollback_error = self.message or "could not remove the added copy"
                self._set_message(
                    f"Move incomplete: {removal_error}; rollback failed: {rollback_error}"
                )
            self.refresh_view()
            return

        self._load_data()
        self._set_message("To-do moved")
        self.refresh_view()

    def action_edit_todo(self) -> None:
        if self.date_filter_mode:
            self.push_screen(
                DateRangePickerDialog(self.date_filter_start, self.date_filter_end),
                self._changed_date_filter,
            )
            return
        if self.day_todos_mode:
            if not self.day_select_mode:
                self.push_screen(
                    DatePickerDialog(
                        self.day_data.get("date", date.today().isoformat())
                    ),
                    self._edited_day_date,
                )
                return
            todo = self.current_day_todo
            if not todo:
                return
            self.push_screen(
                FormDialog(
                    "Edit to-do",
                    [
                        ("Title", str(todo.get("title", "")), False),
                        ("Details", str(todo.get("details") or ""), True),
                    ],
                ),
                lambda values: self._edited_day_todo(values, todo),
            )
            return
        todo = self.current_todo
        if not self.select_mode or not todo:
            return
        self.push_screen(
            FormDialog(
                "Edit to-do",
                [
                    ("Title", str(todo.get("title", "")), False),
                    ("Details", str(todo.get("details") or ""), True),
                ],
            ),
            lambda values: self._edited_todo(values, todo),
        )

    def action_edit_todo_date(self) -> None:
        todo, category = self.current_todo, self.current_category
        if self.date_filter_mode or self.day_todos_mode or not self.select_mode:
            return
        if not todo or not category:
            return
        current_date = todo.get("date")
        try:
            initial_date = date.fromisoformat(current_date)
        except (TypeError, ValueError):
            initial_date = date.today()
        self.push_screen(
            DatePickerDialog(initial_date.isoformat()),
            lambda selected_date: self._edited_todo_date(
                selected_date, category, todo
            ),
        )

    def _edited_todo(self, values: list[str] | None, todo: dict[str, Any]) -> None:
        if values is None:
            return
        self.message = ""
        ok = edit_todo(
            self.current_category["id"],
            self.path,
            todo["id"],
            editTitle=values[0],
            editDetails=values[1],
            on_error=self._report_error,
        )
        if ok:
            self._load_data()
            self._set_message("To-do saved")
        else:
            self._set_message(self.message or "Edit failed")
        self.refresh_view()

    def _edited_todo_date(
        self,
        selected_date: str | None,
        category: dict[str, Any],
        todo: dict[str, Any],
    ) -> None:
        if selected_date is None:
            return
        self.message = ""
        ok = edit_todo(
            category["id"],
            self.path,
            todo["id"],
            editDate=selected_date,
            on_error=self._report_error,
        )
        if ok:
            self._load_data()
            self._set_message(
                "To-do date cleared" if not selected_date else "To-do date saved"
            )
        else:
            self._set_message(self.message or "Date update failed")
        self.refresh_view()

    def action_rearrange_todo(self) -> None:
        if self.date_filter_mode:
            return
        if self.day_todos_mode:
            todo = self.current_day_todo
            if not self.day_select_mode or not todo:
                return
            self.push_screen(
                FormDialog(
                    "Reorder to-do",
                    [
                        (
                            f"Position (1-{len(self.current_day_todos)})",
                            str(self.day_todo_index + 1),
                            False,
                        )
                    ],
                ),
                lambda values: self._rearranged_day_todo(values, todo),
            )
            return
        if not self.select_mode:
            category = self.current_category
            if not category:
                return
            self.push_screen(
                FormDialog(
                    "Reorder category",
                    [
                        (
                            f"Position (1-{len(self.categories)})",
                            str(self.category_index + 1),
                            False,
                        )
                    ],
                ),
                self._rearranged_category,
            )
            return

    def _rearranged_category(self, values: list[str] | None) -> None:
        if values is None:
            return
        try:
            place = int(values[0])
        except ValueError:
            self._set_message("Enter a whole number")
            return
        category = self.current_category
        self.message = ""
        if category and rearrange_categories(
            self.path, category["id"], place, self._report_error
        ):
            self._load_data()
            self.category_index = place - 1
            self.todo_index = 0
            self._set_message("Category moved")
        else:
            self._set_message(self.message or "Reorder failed")
        self.refresh_view()

    def action_move_todo_down(self) -> None:
        self._move_todo_within_priority(1)

    def action_move_todo_up(self) -> None:
        self._move_todo_within_priority(-1)

    def _move_todo_within_priority(self, amount: int) -> None:
        if self.date_filter_mode or self.day_todos_mode or not self.select_mode:
            return
        todo = self.current_todo
        if not todo:
            return
        group = [
            item
            for item in self.current_todos
            if _todo_priority(item) == _todo_priority(todo)
        ]
        position = next(
            index + 1
            for index, item in enumerate(group)
            if item.get("id") == todo.get("id")
        )
        target = position + amount
        if not 1 <= target <= len(group):
            return
        self._move_todo_to_priority_position(todo, target)

    def _move_todo_to_priority_position(
        self, todo: dict[str, Any], place: int
    ) -> None:
        category = self.current_category
        priority = _todo_priority(todo)
        priority_group = [
            item
            for item in self.current_todos
            if _todo_priority(item) == priority
        ]
        if place < 1 or place > len(priority_group):
            self._set_message(f"Position must be between 1 and {len(priority_group)}")
            return

        raw_todos = category.get("toDos", []) if category else []
        if not isinstance(raw_todos, list):
            self._set_message("Could not read category to-dos")
            return
        remaining_todos = [
            item for item in raw_todos if item.get("id") != todo["id"]
        ]
        remaining_group = [
            item for item in remaining_todos if _todo_priority(item) == priority
        ]
        if place - 1 < len(remaining_group):
            anchor = remaining_group[place - 1]
            insertion_index = next(
                index
                for index, item in enumerate(remaining_todos)
                if item.get("id") == anchor.get("id")
            )
        elif remaining_group:
            last_peer_id = remaining_group[-1].get("id")
            insertion_index = next(
                index + 1
                for index, item in enumerate(remaining_todos)
                if item.get("id") == last_peer_id
            )
        else:
            return

        if category and rearrange_todos(
            category["id"],
            self.path,
            todo["id"],
            insertion_index + 1,
            self._report_error,
        ):
            self._load_data()
            self.todo_index = next(
                (
                    index
                    for index, item in enumerate(self.current_todos)
                    if item.get("id") == todo.get("id")
                ),
                0,
            )
            self._set_message("To-do moved")
        else:
            self._set_message(self.message or "Reorder failed")
        self.refresh_view()

    def _changed_date_filter(
        self, selected_range: tuple[str, str] | None
    ) -> None:
        if selected_range is None:
            return
        self.date_filter_start = date.fromisoformat(selected_range[0])
        self.date_filter_end = date.fromisoformat(selected_range[1])
        self._set_message("Date range updated")
        self.refresh_view()

    def _added_day_todo(self, values: list[str] | None) -> None:
        if values is None:
            return
        self.message = ""
        if add_day_todo(self.day_todos_path, values[0], values[1], self._report_error):
            self.day_data = load_day_todos(self.day_todos_path, self._report_error)
            self.day_todo_index = max(0, len(self.current_day_todos) - 1)
            self._set_message("To-do added")
        else:
            self._set_message(self.message or "Add failed")
        self.refresh_view()

    def _deleted_day_todo(self, confirmed: bool | None, todo: dict[str, Any]) -> None:
        if not confirmed:
            return
        self.message = ""
        if delete_day_todo(self.day_todos_path, todo["id"], self._report_error):
            self.day_data = load_day_todos(self.day_todos_path, self._report_error)
            self.day_todo_index = min(
                self.day_todo_index, max(0, len(self.current_day_todos) - 1)
            )
            self._set_message("To-do deleted")
        else:
            self._set_message(self.message or "Delete failed")
        self.refresh_view()

    def _edited_day_todo(self, values: list[str] | None, todo: dict[str, Any]) -> None:
        if values is None:
            return
        self.message = ""
        if edit_day_todo(
            self.day_todos_path,
            todo["id"],
            values[0],
            values[1],
            self._report_error,
        ):
            self.day_data = load_day_todos(self.day_todos_path, self._report_error)
            self._set_message("To-do saved")
        else:
            self._set_message(self.message or "Edit failed")
        self.refresh_view()

    def _rearranged_day_todo(
        self, values: list[str] | None, todo: dict[str, Any]
    ) -> None:
        if values is None:
            return
        try:
            place = int(values[0])
        except ValueError:
            self._set_message("Enter a whole number")
            return
        self.message = ""
        if rearrange_day_todo(
            self.day_todos_path, todo["id"], place, self._report_error
        ):
            self.day_data = load_day_todos(self.day_todos_path, self._report_error)
            self.day_todo_index = place - 1
            self._set_message("To-do moved")
        else:
            self._set_message(self.message or "Reorder failed")
        self.refresh_view()

    def _edited_day_date(self, selected_date: str | None) -> None:
        if selected_date is None:
            return
        self.message = ""
        if set_day_date(self.day_todos_path, selected_date, self._report_error):
            self.day_data = load_day_todos(self.day_todos_path, self._report_error)
            self._set_message("Date saved")
        else:
            self._set_message(self.message or "Date was not saved")
        self.refresh_view()


class CategoryPickerDialog(ModalScreen[int | None]):
    """Keyboard-operated picker for choosing a destination category."""

    BINDINGS = [
        Binding("escape", "cancel", show=False, priority=True),
        Binding("enter", "choose", show=False, priority=True),
        Binding("j", "next_category", show=False, priority=True),
        Binding("down", "next_category", show=False, priority=True),
        Binding("k", "previous_category", show=False, priority=True),
        Binding("up", "previous_category", show=False, priority=True),
        *[
            Binding(
                str(index),
                f"choose_category({index - 1})",
                show=False,
                priority=True,
            )
            for index in range(1, 10)
        ],
    ]
    CSS = """
    CategoryPickerDialog {
        align: center middle;
        background: $background 85%;
    }
    #category-dialog {
        width: 70%;
        height: auto;
        max-width: 80;
        border: round $accent;
        background: $background;
        padding: 1 2;
    }
    #category-dialog-title {
        height: auto;
        margin-bottom: 1;
        text-style: bold;
    }
    #category-options {
        height: auto;
    }
    #category-dialog-help {
        height: 2;
        margin-top: 1;
        color: $secondary;
    }
    """

    def __init__(self, categories: list[dict[str, Any]], *, title: str):
        super().__init__()
        self.categories = categories
        self.title_text = title
        self.selected_index = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="category-dialog"):
            yield Static(self.title_text, id="category-dialog-title", markup=False)
            yield Static("", id="category-options", markup=False)
            yield Static(
                "j/k or ↑/↓: select  ·  1-9 or Enter: choose  ·  Esc: cancel",
                id="category-dialog-help",
                markup=False,
            )

    def on_mount(self) -> None:
        self.refresh_options()

    def refresh_options(self) -> None:
        options = Text()
        for index, category in enumerate(self.categories):
            name = str(category.get("categoryName") or "Category").replace("\n", " ")
            line = Text(f"{index + 1}. {name}")
            if index == self.selected_index:
                line.stylize("bold reverse")
            options.append(line)
            if index < len(self.categories) - 1:
                options.append("\n")
        self.query_one("#category-options", Static).update(options)

    def action_next_category(self) -> None:
        if self.categories:
            self.selected_index = (self.selected_index + 1) % len(self.categories)
            self.refresh_options()

    def action_previous_category(self) -> None:
        if self.categories:
            self.selected_index = (self.selected_index - 1) % len(self.categories)
            self.refresh_options()

    def action_choose_category(self, index: int) -> None:
        if 0 <= index < len(self.categories):
            self.dismiss(index)

    def action_choose(self) -> None:
        if self.categories:
            self.dismiss(self.selected_index)

    def action_cancel(self) -> None:
        self.dismiss(None)


class DatePickerDialog(ModalScreen[str | None]):
    """Keyboard-operated monthly calendar for selecting one date."""

    BINDINGS = [
        Binding("escape", "cancel", show=False, priority=True),
        Binding("enter", "choose", show=False, priority=True),
        Binding("h", "previous_day", show=False, priority=True),
        Binding("l", "next_day", show=False, priority=True),
        Binding("k", "previous_week", show=False, priority=True),
        Binding("j", "next_week", show=False, priority=True),
        Binding("H", "previous_month", show=False, priority=True),
        Binding("L", "next_month", show=False, priority=True),
        Binding("S", "today", show=False, priority=True),
        Binding("c", "clear_date", show=False, priority=True),
    ]
    CSS = """
    DatePickerDialog {
        align: center middle;
        background: $background 85%;
    }
    #date-dialog {
        width: 46;
        height: auto;
        border: round $accent;
        background: $background;
        padding: 1 2;
    }
    #date-title {
        height: 1;
        margin-bottom: 1;
        text-style: bold;
    }
    #date-month {
        height: 1;
        text-style: bold;
        content-align: center middle;
    }
    #date-calendar {
        height: auto;
        content-align: center middle;
    }
    #date-help {
        height: 3;
        margin-top: 1;
        color: $secondary;
        content-align: center middle;
    }
    """

    def __init__(self, selected_date: str):
        super().__init__()
        try:
            self.selected_date = date.fromisoformat(selected_date)
        except ValueError:
            self.selected_date = date.today()

    def compose(self) -> ComposeResult:
        with Vertical(id="date-dialog"):
            yield Static("Choose a date", id="date-title")
            yield Static("", id="date-month")
            yield Static("", id="date-calendar", markup=False)
            yield Static(
                "h/l day  k/j week  H/L month\nS today  c clear  Enter choose  Esc cancel",
                id="date-help",
                markup=False,
            )

    def on_mount(self) -> None:
        self.refresh_calendar()

    def refresh_calendar(self) -> None:
        self.query_one("#date-month", Static).update(
            f"{MONTH_ABBREVIATIONS[self.selected_date.month - 1]} {self.selected_date.year}"
        )
        calendar_text = Text("Mo Tu We Th Fr Sa Su\n")
        weeks = calendar.monthcalendar(
            self.selected_date.year, self.selected_date.month
        )
        today = date.today()
        for week_index, week in enumerate(weeks):
            for day_number in week:
                if day_number == 0:
                    calendar_text.append("   ")
                    continue
                current = date(
                    self.selected_date.year, self.selected_date.month, day_number
                )
                label = f"{day_number:2} "
                style = None
                if current == self.selected_date:
                    style = "bold reverse"
                elif current == today:
                    style = "underline"
                calendar_text.append(label, style=style)
            if week_index < len(weeks) - 1:
                calendar_text.append("\n")
        self.query_one("#date-calendar", Static).update(calendar_text)

    def _change_month(self, amount: int) -> None:
        month_index = (
            self.selected_date.year * 12 + self.selected_date.month - 1 + amount
        )
        year, zero_based_month = divmod(month_index, 12)
        month = zero_based_month + 1
        day_number = min(self.selected_date.day, calendar.monthrange(year, month)[1])
        self.selected_date = date(year, month, day_number)
        self.refresh_calendar()

    def action_previous_day(self) -> None:
        self.selected_date = date.fromordinal(self.selected_date.toordinal() - 1)
        self.refresh_calendar()

    def action_next_day(self) -> None:
        self.selected_date = date.fromordinal(self.selected_date.toordinal() + 1)
        self.refresh_calendar()

    def action_previous_week(self) -> None:
        self.selected_date = date.fromordinal(self.selected_date.toordinal() - 7)
        self.refresh_calendar()

    def action_next_week(self) -> None:
        self.selected_date = date.fromordinal(self.selected_date.toordinal() + 7)
        self.refresh_calendar()

    def action_previous_month(self) -> None:
        self._change_month(-1)

    def action_next_month(self) -> None:
        self._change_month(1)

    def action_today(self) -> None:
        self.selected_date = date.today()
        self.refresh_calendar()

    def action_choose(self) -> None:
        self.dismiss(self.selected_date.isoformat())

    def action_clear_date(self) -> None:
        self.dismiss("")

    def action_cancel(self) -> None:
        self.dismiss(None)


class DateRangePickerDialog(ModalScreen[tuple[str, str] | None]):
    """Keyboard-operated calendar for choosing a start and end date."""

    BINDINGS = [
        Binding("escape", "cancel", show=False, priority=True),
        Binding("enter", "choose_date", show=False, priority=True),
        Binding("tab", "switch_endpoint", show=False, priority=True),
        Binding("h", "previous_day", show=False, priority=True),
        Binding("l", "next_day", show=False, priority=True),
        Binding("k", "previous_week", show=False, priority=True),
        Binding("j", "next_week", show=False, priority=True),
        Binding("H", "previous_month", show=False, priority=True),
        Binding("L", "next_month", show=False, priority=True),
        Binding("S", "today", show=False, priority=True),
        Binding("c", "clear_range", show=False, priority=True),
    ]
    CSS = """
    DateRangePickerDialog {
        align: center middle;
        background: $background 85%;
    }
    #range-dialog {
        width: 52;
        height: auto;
        border: round $accent;
        background: $background;
        padding: 1 2;
    }
    #range-heading {
        height: 1;
        margin-bottom: 1;
        text-style: bold;
        content-align: center middle;
    }
    #range-endpoint {
        height: 1;
        margin-bottom: 1;
        color: $secondary;
        text-style: bold;
        content-align: center middle;
    }
    #range-month {
        height: 1;
        text-style: bold;
        content-align: center middle;
    }
    #range-calendar {
        height: auto;
        content-align: center middle;
    }
    #range-help {
        height: 3;
        margin-top: 2;
        color: $secondary;
        content-align: center middle;
    }
    """

    def __init__(self, start_date: date | None, end_date: date | None):
        super().__init__()
        self.start_date = start_date
        self.end_date = end_date
        self.active_endpoint = "start"
        self.selected_date = start_date or end_date or date.today()

    def compose(self) -> ComposeResult:
        with Vertical(id="range-dialog"):
            yield Static("", id="range-heading", markup=False)
            yield Static("", id="range-endpoint", markup=False)
            yield Static("", id="range-month", markup=False)
            yield Static("", id="range-calendar", markup=False)
            yield Static(
                "h/l day · k/j week · H/L month\n"
                "Tab replace endpoint · c clear range\n"
                "S today · Enter select · Esc cancel",
                id="range-help",
                markup=False,
            )

    def on_mount(self) -> None:
        self.refresh_calendar()

    def refresh_calendar(self) -> None:
        start_label = (
            f"{self.start_date.day} "
            f"{MONTH_ABBREVIATIONS[self.start_date.month - 1]}"
            if self.start_date is not None
            else "—"
        )
        end_label = (
            f"{self.end_date.day} "
            f"{MONTH_ABBREVIATIONS[self.end_date.month - 1]}"
            if self.end_date is not None
            else "—"
        )
        self.query_one("#range-heading", Static).update(
            f"{start_label} - {end_label}"
        )
        self.query_one("#range-endpoint", Static).update(
            f"Select {self.active_endpoint} date"
        )
        self.query_one("#range-month", Static).update(
            f"{MONTH_ABBREVIATIONS[self.selected_date.month - 1]} "
            f"{self.selected_date.year}"
        )

        calendar_text = Text("Mo Tu We Th Fr Sa Su\n")
        weeks = calendar.monthcalendar(
            self.selected_date.year, self.selected_date.month
        )
        today = date.today()
        for week_index, week in enumerate(weeks):
            for day_number in week:
                if day_number == 0:
                    calendar_text.append("   ")
                    continue
                current = date(
                    self.selected_date.year, self.selected_date.month, day_number
                )
                style = None
                if (
                    self.start_date is not None
                    and self.end_date is not None
                    and self.start_date <= current <= self.end_date
                ) or current == today:
                    style = "underline"
                if current in (self.start_date, self.end_date):
                    style = "bold"
                if current == self.selected_date:
                    style = "bold reverse"
                calendar_text.append(f"{day_number:2} ", style=style)
            if week_index < len(weeks) - 1:
                calendar_text.append("\n")
        self.query_one("#range-calendar", Static).update(calendar_text)

    def _change_month(self, amount: int) -> None:
        month_index = (
            self.selected_date.year * 12 + self.selected_date.month - 1 + amount
        )
        year, zero_based_month = divmod(month_index, 12)
        month = zero_based_month + 1
        day_number = min(self.selected_date.day, calendar.monthrange(year, month)[1])
        self.selected_date = date(year, month, day_number)
        self.refresh_calendar()

    def action_previous_day(self) -> None:
        self.selected_date -= timedelta(days=1)
        self.refresh_calendar()

    def action_next_day(self) -> None:
        self.selected_date += timedelta(days=1)
        self.refresh_calendar()

    def action_previous_week(self) -> None:
        self.selected_date -= timedelta(days=7)
        self.refresh_calendar()

    def action_next_week(self) -> None:
        self.selected_date += timedelta(days=7)
        self.refresh_calendar()

    def action_previous_month(self) -> None:
        self._change_month(-1)

    def action_next_month(self) -> None:
        self._change_month(1)

    def action_today(self) -> None:
        self.selected_date = date.today()
        self.refresh_calendar()

    def action_switch_endpoint(self) -> None:
        self.active_endpoint = "end" if self.active_endpoint == "start" else "start"
        if self.active_endpoint == "start":
            if self.start_date is not None:
                self.selected_date = self.start_date
            self.start_date = None
        else:
            if self.end_date is not None:
                self.selected_date = self.end_date
            self.end_date = None
        self.refresh_calendar()

    def action_choose_date(self) -> None:
        if self.active_endpoint == "start":
            self.start_date = self.selected_date
        else:
            self.end_date = self.selected_date

        if self.start_date is not None and self.end_date is not None:
            start_date, end_date = sorted((self.start_date, self.end_date))
            self.dismiss((start_date.isoformat(), end_date.isoformat()))
            return

        self.active_endpoint = "start" if self.start_date is None else "end"
        self.refresh_calendar()

    def action_clear_range(self) -> None:
        self.start_date = None
        self.end_date = None
        self.active_endpoint = "start"
        self.refresh_calendar()

    def action_cancel(self) -> None:
        self.dismiss(None)


class InfoDialog(ModalScreen[bool | None]):
    """View or confirm an action in a centered modal."""

    BINDINGS = [
        Binding("escape", "cancel", show=False, priority=True),
        Binding("enter", "confirm", show=False, priority=True),
    ]
    CSS = """
    InfoDialog {
        align: center middle;
        background: $background 85%;
    }
    #dialog {
        width: 85%;
        height: 75%;
        max-width: 110;
        border: round $accent;
        background: $background;
        padding: 1 2;
    }
    .dialog-title {
        height: auto;
        margin-bottom: 1;
        text-style: bold;
        color: $foreground;
    }
    #dialog-message {
        height: auto;
        margin-bottom: 1;
    }
    #dialog-spacer {
        height: 1;
    }
    #dialog-body {
        height: 1fr;
    }
    #dialog-help {
        height: 2;
        padding-top: 1;
        color: $secondary;
    }
    """

    def __init__(
        self,
        title: str,
        message: str,
        *,
        body: str | None = None,
        confirm_label: str = "Confirm",
        destructive: bool = False,
    ):
        super().__init__()
        self.title_text = title
        self.message_text = message
        self.body_text = body
        self.confirm_label = confirm_label
        self.destructive = destructive

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(self.title_text, classes="dialog-title", markup=False)
            yield Static(self.message_text, id="dialog-message", markup=False)
            if self.body_text is not None:
                yield Static("", id="dialog-spacer")
                with VerticalScroll(id="dialog-body"):
                    yield Static(self.body_text, markup=False)
            yield Static(
                (
                    "Enter close  ·  Esc cancel"
                    if self.confirm_label == "Close"
                    else "Enter confirm  ·  Esc cancel"
                ),
                id="dialog-help",
            )

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_confirm(self) -> None:
        self.dismiss(True)


class FormDialog(ModalScreen[list[str] | None]):
    """Edit fields with Tab navigation, then save with Ctrl+Enter."""

    BINDINGS = [
        Binding("escape", "cancel", show=False, priority=True),
        Binding("ctrl+s", "save", show=False, priority=True),
    ]
    CSS = """
    FormDialog {
        align: center middle;
        background: $background 85%;
    }
    #dialog {
        width: 85%;
        height: 75%;
        max-width: 110;
        border: round $accent;
        background: $background;
        padding: 1 2;
    }
    .dialog-title {
        height: auto;
        margin-bottom: 1;
        text-style: bold;
        color: $foreground;
    }
    .field-label {
        height: 1;
        margin-top: 1;
    }
    .field-input {
        height: 3;
        background: $surface;
    }
    .field-text-area {
        height: 1fr;
        min-height: 5;
        background: $surface;
    }
    #instructions {
        height: 2;
        padding-top: 1;
        color: $secondary;
    }
    """

    def __init__(
        self,
        title: str,
        fields: list[tuple[str, str, bool]],
        *,
        date_fields: set[int] | None = None,
    ):
        super().__init__()
        self.title_text = title
        self.fields = fields
        self.date_fields = date_fields or set()

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(self.title_text, classes="dialog-title")
            for index, (label, value, multiline) in enumerate(self.fields):
                yield Label(label, classes="field-label")
                if multiline:
                    yield TextArea(
                        value, id=f"field-{index}", classes="field-text-area"
                    )
                else:
                    yield Input(
                        value,
                        placeholder=(
                            "YYYY-MM-DD" if index in self.date_fields else ""
                        ),
                        id=f"field-{index}",
                        classes="field-input",
                    )
            yield Static(
                (
                    "Tab: next field  ·  Enter on date: calendar  ·  "
                    "Ctrl+S: save  ·  Esc: cancel"
                    if self.date_fields
                    else "Tab: next field  ·  Ctrl+S: save  ·  Esc: cancel"
                ),
                id="instructions",
            )

    def on_mount(self) -> None:
        self.query_one("#field-0").focus()

    def action_save(self) -> None:
        values: list[str] = []
        for index, (_label, _initial, multiline) in enumerate(self.fields):
            if multiline:
                values.append(self.query_one(f"#field-{index}", TextArea).text)
            else:
                values.append(self.query_one(f"#field-{index}", Input).value)
        self.dismiss(values)

    def action_edit_date_field(self) -> None:
        focused = self.focused
        if not isinstance(focused, Input) or not focused.id:
            return
        try:
            field_index = int(focused.id.removeprefix("field-"))
        except ValueError:
            return
        if field_index not in self.date_fields:
            return
        self.app.push_screen(
            DatePickerDialog(focused.value or date.today().isoformat()),
            lambda selected_date: self._set_date_field(field_index, selected_date),
        )

    def _set_date_field(self, field_index: int, selected_date: str | None) -> None:
        if selected_date is None:
            return
        self.query_one(f"#field-{field_index}", Input).value = selected_date

    @on(Input.Submitted)
    def _open_date_field_calendar(self, event: Input.Submitted) -> None:
        input_widget = event.input
        if not input_widget.id:
            return
        try:
            field_index = int(input_widget.id.removeprefix("field-"))
        except ValueError:
            return
        if field_index not in self.date_fields:
            return
        event.stop()
        self.action_edit_date_field()

    def action_cancel(self) -> None:
        self.dismiss(None)


def start(path: str | Path | None = None) -> None:
    """Run the Textual interface using data/to-do-test.json by default."""
    TodoApp(path).run()


if __name__ == "__main__":
    start()
