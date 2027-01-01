from io import TextIOBase


class ConsoleNotifier:
    def __init__(self, output: TextIOBase) -> None:
        self._output = output

    def notify(self, recipient: str, message: str) -> None:
        print(f"  [notice to {recipient}] {message}", file=self._output)
