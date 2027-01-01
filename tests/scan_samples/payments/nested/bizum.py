from ..helpers import OnlineMethod


class BizumPayment(OnlineMethod):
    def handles(self, kind: str) -> bool:
        return kind == "bizum"
