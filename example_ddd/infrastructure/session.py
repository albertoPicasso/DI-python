from itertools import count

from .database import Database


class Session:
    """Scoped: every repository of a request stages its changes here."""

    _numbers = count(1)

    def __init__(self, database: Database) -> None:
        self.number = next(self._numbers)
        self.database = database
        self._pending: list[tuple[str, object, object]] = []

    def add(self, table: str, key: object, value: object) -> None:
        self._pending.append((table, key, value))

    def find(self, table: str, key: object) -> object | None:
        for pending_table, pending_key, value in reversed(self._pending):
            if (pending_table, pending_key) == (table, key):
                return value
        return self.database.tables[table].get(key)

    def commit(self) -> None:
        for table, key, value in self._pending:
            self.database.tables[table][key] = value
        print(
            f"  session #{self.number} committed {len(self._pending)} change(s) "
            f"to database #{self.database.number}"
        )
        self._pending.clear()

    def close(self) -> None:
        print(f"  session #{self.number} closed, {len(self._pending)} change(s) discarded")
        self._pending.clear()
