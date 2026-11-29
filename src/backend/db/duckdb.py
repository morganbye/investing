"""DuckDB implementation of local storage."""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

import duckdb

from .local import LocalStorage, Row

DEFAULT_DATABASE_PATH = Path(__file__).resolve().parents[3] / "data" / "investing.duckdb"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


class DuckDBStorage(LocalStorage[str]):
    """Store records in a local DuckDB file."""

    def __init__(self, path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.path = Path(path).resolve()
        self._initialize_lock = Lock()
        self._initialized = False

    def initialize(self) -> None:
        """Create the database directory and apply the initial schema."""
        with self._initialize_lock:
            if self._initialized:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with duckdb.connect(str(self.path)) as connection:
                connection.begin()
                columns = {row[0] for row in connection.execute("""
                    SELECT column_name FROM information_schema.columns
                    WHERE table_schema = 'main' AND table_name = 'daily_prices'
                """).fetchall()}
                legacy_prices = bool(columns and "fetch_date" not in columns)
                if legacy_prices:
                    connection.execute("ALTER TABLE daily_prices RENAME TO legacy_daily_prices")
                connection.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
                if legacy_prices:
                    connection.execute("""
                        INSERT INTO daily_prices BY NAME
                        SELECT *, CAST(fetched_at AT TIME ZONE 'UTC' AS DATE) AS fetch_date
                        FROM legacy_daily_prices
                    """)
                    connection.execute("DROP TABLE legacy_daily_prices")
                connection.commit()
            self._initialized = True

    @contextmanager
    def transaction(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """Commit a set of writes together, or roll back if an operation fails."""
        self.initialize()
        with duckdb.connect(str(self.path)) as connection:
            connection.begin()
            yield connection
            connection.commit()

    def load(
        self, query: str, /, parameters: Sequence[object] = ()
    ) -> list[Row]:
        """Run a SQL read query with optional positional parameters."""
        self.initialize()
        with duckdb.connect(str(self.path)) as connection:
            statements = connection.extract_statements(query)
            if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                raise ValueError("load requires a single SELECT statement")
            result = connection.execute(statements[0], parameters)
            columns = [column[0] for column in result.description]
            if len(set(columns)) != len(columns):
                raise ValueError("Alias duplicate result column names before loading")
            return [dict(zip(columns, values, strict=True)) for values in result.fetchall()]

    def save(self, table: str, rows: Iterable[Mapping[str, object]]) -> None:
        """Insert a batch of records into a table in the default schema."""
        records = iter(rows)
        first = next(records, None)
        if first is None:
            return
        if not first:
            raise ValueError("Rows must contain at least one column")

        columns = tuple(first)
        column_names = set(columns)
        values = [tuple(first[column] for column in columns)]
        for row in records:
            if row.keys() != column_names:
                raise ValueError("All rows must contain the same columns")
            values.append(tuple(row[column] for column in columns))

        identifiers = ", ".join(_quote_identifier(column) for column in columns)
        placeholders = ", ".join("?" for _ in columns)
        query = f"INSERT INTO {_quote_identifier(table)} ({identifiers}) VALUES ({placeholders})"

        with self.transaction() as connection:
            connection.executemany(query, values)
