from ..base import Auditable, Handler, PaymentMethod


class CardPayment(PaymentMethod, Auditable):
    def handles(self, kind: str) -> bool:
        return kind == "card"

    def audit(self) -> None:
        pass


class NumberHandler(Handler[int]):
    def handle(self, message: int) -> None:
        pass


class TextHandler(Handler[str]):
    def handle(self, message: str) -> None:
        pass
