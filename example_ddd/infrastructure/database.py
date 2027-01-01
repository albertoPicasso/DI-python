from itertools import count


class Database:
    """Singleton: the data must outlive every request."""

    _numbers = count(1)

    def __init__(self) -> None:
        self.number = next(self._numbers)
        self.tables: dict[str, dict[object, object]] = {"customers": {}, "orders": {}}

    def close(self) -> None:
        print(f"database #{self.number} closed")
