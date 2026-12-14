from pathlib import Path

from app import start

if __name__ == "__main__":
    DATABASE_PATH = Path(__file__).resolve().parents[1] / "data" / "todos.sqlite3"
    start(DATABASE_PATH)
