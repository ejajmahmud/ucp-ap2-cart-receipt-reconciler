"""Core integer-cent UCP checkout ledger, AP2 mandate gate, and HMAC-SHA256 receipt verifier."""
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


class ReconciliationError(ValueError):
    """Raised when cart, mandate, or receipt data is structurally invalid."""


@dataclass(frozen=True)
class CartLineItem:
    """Single UCP checkout line item priced in integer minor units (e.g., cents)."""

    sku: str
    quantity: int
    unit_price_cents: int
    discount_cents: int = 0

    def net_cents(self) -> int:
        if self.quantity <= 0 or self.unit_price_cents < 0 or self.discount_cents < 0:
            raise ReconciliationError(f"Invalid negative/zero quantity or price on SKU '{self.sku}'")
        gross = self.quantity * self.unit_price_cents
        if self.discount_cents > gross:
            raise ReconciliationError(f"Discount {self.discount_cents} exceeds gross {gross} on SKU '{self.sku}'")
        return gross - self.discount_cents

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sku": self.sku,
            "quantity": self.quantity,
            "unit_price_cents": self.unit_price_cents,
            "discount_cents": self.discount_cents,
        }


@dataclass(frozen=True)
class UcpCart:
    """UCP checkout cart with line items, cart discount, tax, and shipping."""

    cart_id: str
    merchant_id: str
    currency: str
    items: Tuple[CartLineItem, ...]
    cart_discount_cents: int = 0
    tax_cents: int = 0
    shipping_cents: int = 0
    claimed_total_cents: Optional[int] = None

    def expected_subtotal_cents(self) -> int:
        if not self.items:
            raise ReconciliationError("UcpCart must contain at least one item")
        return sum(item.net_cents() for item in self.items)

    def expected_total_cents(self) -> int:
        subtotal = self.expected_subtotal_cents()
        if self.cart_discount_cents < 0 or self.tax_cents < 0 or self.shipping_cents < 0:
            raise ReconciliationError("Cart discount, tax, and shipping must be non-negative")
        if self.cart_discount_cents > subtotal:
            raise ReconciliationError("Cart-level discount exceeds line-item subtotal")
        return subtotal - self.cart_discount_cents + self.tax_cents + self.shipping_cents

    def to_canonical_dict(self) -> Dict[str, Any]:
        return {
            "cart_id": self.cart_id,
            "merchant_id": self.merchant_id,
            "currency": self.currency.upper(),
            "items": [i.to_dict() for i in self.items],
            "cart_discount_cents": self.cart_discount_cents,
            "tax_cents": self.tax_cents,
            "shipping_cents": self.shipping_cents,
            "expected_total_cents": self.expected_total_cents(),
        }


@dataclass(frozen=True)
class Ap2Mandate:
    """AP2 Intent/Cart authorization mandate constraints."""

    mandate_id: str
    merchant_id: str
    currency: str
    max_amount_cents: int
    expires_at: int


@dataclass(frozen=True)
class PaymentReceipt:
    """Signed AP2 payment settlement receipt."""

    receipt_id: str
    mandate_id: str
    cart_id: str
    currency: str
    settled_cents: int
    cart_digest: str
    signature_hex: str


@dataclass(frozen=True)
class Discrepancy:
    """Single reconciliation mismatch or security violation."""

    code: str
    severity: str
    message: str

    def to_dict(self) -> Dict[str, str]:
        return {"code": self.code, "severity": self.severity, "message": self.message}


@dataclass(frozen=True)
class ReconciliationReport:
    """Full audit report for UCP cart, AP2 mandate, and cryptographic receipt."""

    reconciled: bool
    cart_id: str
    mandate_id: str
    receipt_id: str
    expected_total_cents: int
    settled_cents: int
    cart_digest: str
    discrepancies: Tuple[Discrepancy, ...]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "reconciled": self.reconciled,
            "cart_id": self.cart_id,
            "mandate_id": self.mandate_id,
            "receipt_id": self.receipt_id,
            "expected_total_cents": self.expected_total_cents,
            "settled_cents": self.settled_cents,
            "cart_digest": self.cart_digest,
            "discrepancies": [d.to_dict() for d in self.discrepancies],
        }


def compute_cart_digest(cart: UcpCart) -> str:
    """Compute canonical SHA-256 hex digest over normalized UCP cart contents."""
    canonical = json.dumps(cart.to_canonical_dict(), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _receipt_signing_payload(
    receipt_id: str,
    mandate_id: str,
    cart_id: str,
    currency: str,
    settled_cents: int,
    cart_digest: str,
) -> bytes:
    body = f"{receipt_id}|{mandate_id}|{cart_id}|{currency.upper()}|{settled_cents}|{cart_digest}"
    return body.encode("utf-8")


def create_signed_receipt(
    cart: UcpCart,
    mandate_id: str,
    receipt_id: str,
    settled_cents: int,
    secret: bytes,
) -> PaymentReceipt:
    """Create a cryptographically signed AP2 payment receipt bound to the cart digest."""
    digest = compute_cart_digest(cart)
    payload = _receipt_signing_payload(receipt_id, mandate_id, cart.cart_id, cart.currency, settled_cents, digest)
    sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return PaymentReceipt(
        receipt_id=receipt_id,
        mandate_id=mandate_id,
        cart_id=cart.cart_id,
        currency=cart.currency.upper(),
        settled_cents=settled_cents,
        cart_digest=digest,
        signature_hex=sig,
    )


def reconcile_cart_and_receipt(
    cart: UcpCart,
    mandate: Ap2Mandate,
    receipt: PaymentReceipt,
    secret: bytes,
    now: Optional[int] = None,
) -> ReconciliationReport:
    """Verify UCP arithmetic invariants, AP2 mandate bounds, and signed payment receipt."""
    expected_total = cart.expected_total_cents()
    digest = compute_cart_digest(cart)
    current_ts = int(time.time()) if now is None else int(now)
    issues: List[Discrepancy] = []

    if cart.claimed_total_cents is not None and cart.claimed_total_cents != expected_total:
        issues.append(
            Discrepancy(
                "CLAIMED_TOTAL_MISMATCH",
                "high",
                f"Cart claimed_total_cents={cart.claimed_total_cents} != expected {expected_total}",
            )
        )

    if cart.merchant_id != mandate.merchant_id:
        issues.append(
            Discrepancy("MERCHANT_MISMATCH", "critical", f"Cart merchant '{cart.merchant_id}' != mandate '{mandate.merchant_id}'")
        )

    if cart.currency.upper() != mandate.currency.upper() or receipt.currency.upper() != cart.currency.upper():
        issues.append(
            Discrepancy("CURRENCY_MISMATCH", "critical", f"Currency mismatch among cart/mandate/receipt")
        )

    if current_ts > mandate.expires_at:
        issues.append(
            Discrepancy("MANDATE_EXPIRED", "critical", f"Mandate '{mandate.mandate_id}' expired at {mandate.expires_at}")
        )

    if expected_total > mandate.max_amount_cents:
        issues.append(
            Discrepancy(
                "MANDATE_CAP_EXCEEDED",
                "critical",
                f"Cart total {expected_total} exceeds mandate max_amount_cents={mandate.max_amount_cents}",
            )
        )

    if receipt.mandate_id != mandate.mandate_id or receipt.cart_id != cart.cart_id:
        issues.append(Discrepancy("RECEIPT_BINDING_MISMATCH", "critical", "Receipt cart_id or mandate_id does not match"))

    if receipt.cart_digest != digest:
        issues.append(Discrepancy("CART_DIGEST_TAMPERED", "critical", "Receipt cart_digest does not match canonical UCP cart"))

    if receipt.settled_cents != expected_total:
        issues.append(
            Discrepancy(
                "SETTLED_AMOUNT_MISMATCH",
                "critical",
                f"Receipt settled_cents={receipt.settled_cents} != expected {expected_total}",
            )
        )

    sig_payload = _receipt_signing_payload(
        receipt.receipt_id,
        receipt.mandate_id,
        receipt.cart_id,
        receipt.currency,
        receipt.settled_cents,
        receipt.cart_digest,
    )
    expected_sig = hmac.new(secret, sig_payload, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, receipt.signature_hex):
        issues.append(Discrepancy("INVALID_RECEIPT_SIGNATURE", "critical", "Receipt HMAC-SHA256 signature verification failed"))

    return ReconciliationReport(
        reconciled=not issues,
        cart_id=cart.cart_id,
        mandate_id=mandate.mandate_id,
        receipt_id=receipt.receipt_id,
        expected_total_cents=expected_total,
        settled_cents=receipt.settled_cents,
        cart_digest=digest,
        discrepancies=tuple(issues),
    )
