from ..base import PaymentMethod
from .card import CardPayment  # imported here, must not be registered twice


class OnlineMethod(PaymentMethod):
    """Still abstract: it does not implement handles."""


class LooksLikeAPayment:
    def handles(self, kind: str) -> bool:
        return True


class AuditsByShape:
    def audit(self) -> None:
        pass
