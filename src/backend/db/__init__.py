"""Local database interfaces."""

from .duckdb import DuckDBStorage
from .local import LocalStorage

__all__ = ["DuckDBStorage", "LocalStorage"]
