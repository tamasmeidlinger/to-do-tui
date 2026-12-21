"""SQLAlchemy storage for the Textual to-do app."""

import re
import uuid
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint, create_engine, event, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship


DEFAULT_PATH = Path(__file__).resolve().parents[1] / "data" / "todos.sqlite3"
ErrorCallback = Callable[[str], None] | None


class Base(DeclarativeBase):
    pass


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("position", name="uq_categories_position"),
        CheckConstraint("position > 0", name="ck_categories_position_positive"),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False)
    position: Mapped[int] = mapped_column(nullable=False)
    todos: Mapped[list["Todo"]] = relationship(
        back_populates="category", cascade="all, delete-orphan", order_by="Todo.position"
    )


class Todo(Base):
    __tablename__ = "todos"
    __table_args__ = (
        UniqueConstraint("category_id", "position", name="uq_todos_category_position"),
        CheckConstraint("priority BETWEEN 1 AND 4", name="ck_todos_priority"),
        CheckConstraint("position > 0", name="ck_todos_position_positive"),
        Index(
            "idx_todos_category_priority_position",
            "category_id",
            "priority",
            "position",
        ),
        Index("idx_todos_date", "date"),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    category_id: Mapped[str] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(nullable=False)
    details: Mapped[str | None]
    date: Mapped[str | None]
    priority: Mapped[int] = mapped_column(nullable=False, default=1)
    position: Mapped[int] = mapped_column(nullable=False)
    category: Mapped[Category] = relationship(back_populates="todos")


class AppSetting(Base):
    __tablename__ = "app_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_app_settings_singleton"),
        CheckConstraint("default_extra_weeks >= 0", name="ck_app_settings_extra_weeks"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    default_extra_weeks: Mapped[int] = mapped_column(nullable=False, default=0)


def _engine(path: str | Path | None = None) -> Engine:
    database_path = Path(path) if path is not None else DEFAULT_PATH
    database_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{database_path}")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def initialize_database(path: str | Path | None = None) -> None:
    engine = _engine(path)
    Base.metadata.create_all(engine)
    for index in Todo.__table__.indexes:
        index.create(engine, checkfirst=True)
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP INDEX IF EXISTS ix_todos_date")
    with Session(engine) as session, session.begin():
        if session.get(AppSetting, 1) is None:
            session.add(AppSetting(id=1, default_extra_weeks=0))
    engine.dispose()


def _report(on_error: ErrorCallback, error: Exception | str) -> None:
    if on_error:
        on_error(str(error))


def _open_session(path: str | Path | None) -> tuple[Engine, Session]:
    engine = _engine(path)
    return engine, Session(engine)


def _assign_category_order(session: Session, category_ids: list[str]) -> None:
    offset = (session.scalar(select(func.max(Category.position))) or 0) + len(category_ids) + 1
    for index, category_id in enumerate(category_ids, 1):
        session.get(Category, category_id).position = offset + index
    session.flush()
    for index, category_id in enumerate(category_ids, 1):
        session.get(Category, category_id).position = index


def _todos_in_category(session: Session, category_id: str) -> list[Todo]:
    return list(
        session.scalars(
            select(Todo).where(Todo.category_id == category_id).order_by(Todo.position, Todo.id)
        )
    )


def _assign_todo_order(session: Session, category_id: str, todos: list[Todo]) -> None:
    offset = (session.scalar(select(func.max(Todo.position)).where(Todo.category_id == category_id)) or 0) + len(todos) + 1
    for index, todo in enumerate(todos, 1):
        todo.position = offset + index
    session.flush()
    for index, todo in enumerate(todos, 1):
        todo.position = index


def _priority_order(todos: list[Todo]) -> list[Todo]:
    return sorted(todos, key=lambda todo: (-todo.priority, todo.position, todo.id))


def load_categories(path: str | Path | None = None) -> list[dict[str, Any]]:
    engine, session = _open_session(path)
    try:
        categories = session.scalars(
            select(Category).order_by(Category.position, Category.id)
        ).all()
        return [
            {
                "id": category.id,
                "categoryName": category.name,
                "toDos": [
                    {
                        "id": todo.id,
                        "title": todo.title,
                        "details": todo.details,
                        "date": todo.date,
                        "priority": todo.priority,
                        "position": todo.position,
                    }
                    for todo in category.todos
                ],
            }
            for category in categories
        ]
    finally:
        session.close()
        engine.dispose()


def add_category(name: str, path: str | Path | None = None, on_error: ErrorCallback = None) -> bool:
    clean_name = name.strip()
    category_id = re.sub(r"[^a-z0-9]+", "-", clean_name.casefold()).strip("-")
    engine, session = _open_session(path)
    try:
        if not clean_name:
            raise ValueError("Category name cannot be empty")
        if not category_id:
            raise ValueError("Category name must contain letters or numbers")
        position = (session.scalar(select(func.max(Category.position))) or 0) + 1
        session.add(Category(id=category_id, name=clean_name, position=position))
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def delete_category(category_id: str, path: str | Path | None = None, on_error: ErrorCallback = None) -> bool:
    engine, session = _open_session(path)
    try:
        category = session.get(Category, category_id)
        if category is None:
            raise ValueError("Category not found")
        session.delete(category)
        session.flush()
        remaining_ids = list(
            session.scalars(select(Category.id).order_by(Category.position, Category.id))
        )
        _assign_category_order(session, remaining_ids)
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def rename_category(category_id: str, name: str, path: str | Path | None = None, on_error: ErrorCallback = None) -> bool:
    engine, session = _open_session(path)
    try:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Category name cannot be empty")
        category = session.get(Category, category_id)
        if category is None:
            raise ValueError("Category not found")
        category.name = clean_name
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def rearrange_categories(path: str | Path, category_id: str, new_place: int, on_error: ErrorCallback = None) -> bool:
    engine, session = _open_session(path)
    try:
        categories = list(session.scalars(select(Category).order_by(Category.position, Category.id)))
        category_ids = [category.id for category in categories]
        if not 1 <= new_place <= len(category_ids):
            raise ValueError(f"Position must be between 1 and {len(category_ids)}")
        if category_id not in category_ids:
            raise ValueError("Category not found")
        category_ids.remove(category_id)
        category_ids.insert(new_place - 1, category_id)
        _assign_category_order(session, category_ids)
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def add_todo(category_id: str, path: str | Path, to_add: dict[str, Any], on_error: ErrorCallback = None) -> bool:
    engine, session = _open_session(path)
    try:
        category = session.get(Category, category_id)
        if category is None:
            raise ValueError("Category not found")
        position = (session.scalar(select(func.max(Todo.position)).where(Todo.category_id == category_id)) or 0) + 1
        session.add(
            Todo(
                id=to_add.get("id") or uuid.uuid4().hex[:8],
                category_id=category_id,
                title=to_add["title"],
                details=to_add.get("details"),
                date=to_add.get("date"),
                priority=to_add.get("priority", 1),
                position=position,
            )
        )
        session.commit()
        return True
    except (SQLAlchemyError, ValueError, KeyError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def delete_todo(category_id: str, path: str | Path, todo_id: str, on_error: ErrorCallback = None) -> bool:
    engine, session = _open_session(path)
    try:
        todo = session.scalar(select(Todo).where(Todo.category_id == category_id, Todo.id == todo_id))
        if todo is None:
            raise ValueError("To-do not found")
        session.delete(todo)
        session.flush()
        remaining = _todos_in_category(session, category_id)
        _assign_todo_order(session, category_id, _priority_order(remaining))
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def edit_todo(category_id: str, path: str | Path, todo_id: str, editTitle: str | None = None,
              editDetails: str | None = None, on_error: ErrorCallback = None,
              editDate: str | None = None) -> bool:
    engine, session = _open_session(path)
    try:
        todo = session.scalar(select(Todo).where(Todo.category_id == category_id, Todo.id == todo_id))
        if todo is None:
            raise ValueError("To-do not found")
        if editTitle:
            todo.title = editTitle
        if editDetails is not None:
            todo.details = editDetails or None
        if editDate is not None:
            if editDate:
                parsed_date = date.fromisoformat(editDate)
                if parsed_date.isoformat() != editDate:
                    raise ValueError("Date must use YYYY-MM-DD")
                todo.date = editDate
            else:
                todo.date = None
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def update_todo_priority(category_id: str, path: str | Path, todo_id: str, priority: int, on_error: ErrorCallback = None) -> bool:
    engine, session = _open_session(path)
    try:
        if isinstance(priority, bool) or priority not in range(1, 5):
            raise ValueError("Priority must be between 1 and 4")
        todo = session.scalar(select(Todo).where(Todo.category_id == category_id, Todo.id == todo_id))
        if todo is None:
            raise ValueError("To-do not found")
        todos = _todos_in_category(session, category_id)
        old_priority = todo.priority
        if old_priority == priority:
            return True
        target_group = [item for item in todos if item.priority == priority and item.id != todo_id]
        todo.priority = priority
        session.flush()
        target_group.append(todo)
        ordered = []
        for group_priority in sorted({item.priority for item in todos}, reverse=True):
            ordered.extend(
                target_group
                if group_priority == priority
                else [item for item in todos if item.priority == group_priority]
            )
        _assign_todo_order(session, category_id, ordered)
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def rearrange_todos(category_id: str, path: str | Path, todo_id: str, new_place: int, on_error: ErrorCallback = None) -> bool:
    engine, session = _open_session(path)
    try:
        todos = _todos_in_category(session, category_id)
        todo = next((item for item in todos if item.id == todo_id), None)
        if todo is None:
            raise ValueError("To-do not found")
        priority_group = [item for item in todos if item.priority == todo.priority]
        if not 1 <= new_place <= len(priority_group):
            raise ValueError(f"Position must be between 1 and {len(priority_group)}")
        priority_group.remove(todo)
        priority_group.insert(new_place - 1, todo)
        ordered = []
        for priority in sorted({item.priority for item in todos}, reverse=True):
            ordered.extend(priority_group if priority == todo.priority else [item for item in todos if item.priority == priority])
        _assign_todo_order(session, category_id, ordered)
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def move_todo(todo_id: str, source_category_id: str, target_category_id: str,
              path: str | Path, on_error: ErrorCallback = None) -> bool:
    engine, session = _open_session(path)
    try:
        todo = session.scalar(select(Todo).where(Todo.id == todo_id, Todo.category_id == source_category_id))
        target_category = session.get(Category, target_category_id)
        if todo is None:
            raise ValueError("To-do not found")
        if target_category is None:
            raise ValueError("Target category not found")
        source_todos = _todos_in_category(session, source_category_id)
        target_todos = _todos_in_category(session, target_category_id)
        source_todos.remove(todo)
        target_todos.append(todo)
        todo.position = max(
            (item.position for item in target_todos if item.id != todo.id),
            default=0,
        ) + 1
        todo.category_id = target_category_id
        _assign_todo_order(session, target_category_id, _priority_order(target_todos))
        _assign_todo_order(session, source_category_id, _priority_order(source_todos))
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()


def get_default_extra_weeks(path: str | Path | None = None) -> int:
    engine, session = _open_session(path)
    try:
        settings = session.get(AppSetting, 1)
        return settings.default_extra_weeks if settings else 0
    finally:
        session.close()
        engine.dispose()


def set_default_extra_weeks(value: int, path: str | Path | None = None,
                            on_error: ErrorCallback = None) -> bool:
    engine, session = _open_session(path)
    try:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("Default range must be a non-negative whole number")
        settings = session.get(AppSetting, 1)
        if settings is None:
            settings = AppSetting(id=1, default_extra_weeks=value)
            session.add(settings)
        else:
            settings.default_extra_weeks = value
        session.commit()
        return True
    except (SQLAlchemyError, ValueError) as exc:
        session.rollback()
        _report(on_error, exc)
        return False
    finally:
        session.close()
        engine.dispose()
