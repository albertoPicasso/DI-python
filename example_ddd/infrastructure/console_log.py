from itertools import count


class ConsoleLog:
    """Transient: each consumer gets its own."""

    _numbers = count(1)

    def __init__(self) -> None:
        self.number = next(self._numbers)

    def write(self, message: str) -> None:
        print(f"  [log #{self.number}] {message}")
