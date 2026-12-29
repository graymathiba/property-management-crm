"""Payment gateway adapters.

A thin abstraction so Stripe / PayPal / EcoCash (or local mobile money) can be
swapped in without touching the payment service. The default adapter is a
deterministic mock suitable for development and tests.
"""
import uuid
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any, Dict


class PaymentGateway(ABC):
    name: str = "base"

    @abstractmethod
    def initialize(self, *, invoice_id: str, amount: Decimal, currency: str, reference: str) -> Dict[str, Any]:
        """Create a gateway payment intent; return client-facing payload."""

    @abstractmethod
    def verify(self, payload: Dict[str, Any]) -> bool:
        """Confirm a gateway callback/webhook is authentic."""


class MockStripeGateway(PaymentGateway):
    name = "stripe"

    def initialize(self, *, invoice_id, amount, currency, reference):
        intent_id = f"pi_{uuid.uuid4().hex}"
        return {
            "gateway": self.name,
            "intent_id": intent_id,
            "client_secret": f"{intent_id}_secret_{uuid.uuid4().hex[:24]}",
            "amount": str(amount),
            "currency": currency,
            "reference": reference,
            "publishable_key": "pk_test_mock",
        }

    def verify(self, payload):
        return payload.get("status") in {"succeeded", "success", "paid"}


class ManualGateway(PaymentGateway):
    """Cash / bank transfer / mobile money recorded by staff."""

    name = "manual"

    def initialize(self, *, invoice_id, amount, currency, reference):
        return {"gateway": self.name, "reference": reference, "amount": str(amount)}

    def verify(self, payload):
        return True


_GATEWAYS: Dict[str, PaymentGateway] = {
    "stripe": MockStripeGateway(),
    "manual": ManualGateway(),
    "paypal": MockStripeGateway(),
    "ecocash": ManualGateway(),
}


def get_gateway(name: str) -> PaymentGateway:
    return _GATEWAYS.get(name, _GATEWAYS["stripe"])