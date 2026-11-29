"""Contract for local data storage."""

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping

type Row = dict[str, object]


class LocalStorage[QueryT](ABC):
    """Read records and append batches to a local store."""

    @abstractmethod
    def load(self, query: QueryT, /) -> list[Row]:
        """Return matching records keyed by field name."""
        raise NotImplementedError

    @abstractmethod
    def save(self, table: str, rows: Iterable[Mapping[str, object]]) -> None:
        """Append a batch atomically. Existing keys cause the batch to fail."""
        raise NotImplementedError
