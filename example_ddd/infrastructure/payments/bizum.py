from ...domain.order import Money
from ...domain.payment_method import PaymentMethod


class BizumPayment(PaymentMethod):
    def handles(self, kind: str) -> bool:
        return kind == "bizum"

    def pay(self, amount: Money) -> None:
        print(f"  charged {amount.amount} EUR by bizum")
