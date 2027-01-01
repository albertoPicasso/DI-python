class ConsoleNotifier:
    def notify(self, recipient: str, message: str) -> None:
        print(f"  [notice to {recipient}] {message}")
