class ConsoleNotifier:
    def notify(self, recipient: str, message: str) -> None:
        print(f"  [aviso a {recipient}] {message}")
