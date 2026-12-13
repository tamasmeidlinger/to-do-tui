"""Helpers for updating a category to-do's priority in its JSON file."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path


def _priority_value(todo: dict) -> int:
    value = todo.get("priority", 1)
    if isinstance(value, bool) or not isinstance(value, int):
        return 1
    return value if value in range(1, 5) else 1


def update_todo_priority(
    category_id: str,
    path_to_json: Path,
    todo_id: str,
    priority: int,
    on_error: Callable[[str], None] | None = None,
) -> bool:
    """Set a to-do priority from 1 (lowest) through 4 (highest)."""
    if isinstance(priority, bool) or priority not in range(1, 5):
        if on_error:
            on_error("Priority must be between 1 and 4")
        return False

    try:
        with path_to_json.open(encoding="utf-8") as file:
            categories = json.load(file)
    except (OSError, json.JSONDecodeError) as exc:
        if on_error:
            on_error(str(exc))
        return False

    if not isinstance(categories, list):
        if on_error:
            on_error("Expected a list of categories")
        return False

    for category in categories:
        if not isinstance(category, dict):
            continue
        if category.get("id") != category_id:
            continue
        todos = category.get("toDos", [])
        if not isinstance(todos, list):
            if on_error:
                on_error("Category to-dos must be a list")
            return False
        for todo_index, todo in enumerate(todos):
            if not isinstance(todo, dict):
                continue
            if todo.get("id") == todo_id:
                todo["priority"] = priority
                matching_indexes = [
                    index
                    for index, other in enumerate(todos)
                    if index != todo_index
                    and isinstance(other, dict)
                    and _priority_value(other) == priority
                ]
                if matching_indexes:
                    moved_todo = todos.pop(todo_index)
                    last_peer = max(matching_indexes)
                    if todo_index < last_peer:
                        last_peer -= 1
                    todos.insert(last_peer + 1, moved_todo)
                try:
                    with path_to_json.open("w", encoding="utf-8") as file:
                        json.dump(categories, file, indent=2, ensure_ascii=False)
                        file.write("\n")
                    return True
                except OSError as exc:
                    if on_error:
                        on_error(str(exc))
                    return False
        if on_error:
            on_error("To-do not found")
        return False

    if on_error:
        on_error("Category not found")
    return False
