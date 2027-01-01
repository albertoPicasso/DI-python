from itertools import count

from .settings import Settings


class Database:
    """Singleton: the data must outlive every request."""

    _numbers = count(1)

    def __init__(self, url: str) -> None:
        self.number = next(self._numbers)
        self.url = url
        self.tables: dict[str, dict[object, object]] = {"customers": {}, "orders": {}}

    def close(self) -> None:
        print(f"  database #{self.number} closed")


def open_database(settings: Settings) -> Database:
    database = Database(settings.database_url)
    print(f"  database #{database.number} opened at {database.url}")
    return database
