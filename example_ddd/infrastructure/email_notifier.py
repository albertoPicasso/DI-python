from io import TextIOBase


class EmailNotifier:
    """Pretends to send an email by writing it to the output."""

    def __init__(self, output: TextIOBase, sender: str) -> None:
        self._output = output
        self._sender = sender

    def notify(self, recipient: str, message: str) -> None:
        print(f"  [email from {self._sender} to {recipient}] {message}", file=self._output)
