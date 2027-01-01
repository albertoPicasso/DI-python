from ...domain.order import Money
from ...domain.payment_method import PaymentMethod


class CardPayment(PaymentMethod):
    def handles(self, kind: str) -> bool:
        return kind == "card"

    def pay(self, amount: Money) -> None:
        print(f"  charged {amount.amount} EUR by card")
