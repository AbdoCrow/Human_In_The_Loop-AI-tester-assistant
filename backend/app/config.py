import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "storage" / "web_testing_assistant.db"


@dataclass(frozen=True)
class Settings:
    database_path: Path


def _resolve_database_path(raw_value: str | None) -> Path:
    value = (raw_value or "").strip()

    if not value:
        return DEFAULT_DATABASE_PATH

    path = Path(value).expanduser()

    # Relative paths are anchored to the project root, not the working directory,
    # so the database is the same file however the backend is started.
    if not path.is_absolute():
        path = PROJECT_ROOT / path

    return path


def get_settings() -> Settings:
    return Settings(
        database_path=_resolve_database_path(os.environ.get("DATABASE_PATH")),
    )