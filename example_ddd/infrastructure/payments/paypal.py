from ...domain.order import Money
from ...domain.payment_method import PaymentMethod


class PaypalPayment(PaymentMethod):
    def handles(self, kind: str) -> bool:
        return kind == "paypal"

    def pay(self, amount: Money) -> None:
        print(f"  charged {amount.amount} EUR by paypal")
