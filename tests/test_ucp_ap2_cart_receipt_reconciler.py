"""Unit tests for ucp-ap2-cart-receipt-reconciler."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from ucp_ap2_cart_receipt_reconciler import (
    Ap2Mandate,
    CartLineItem,
    PaymentReceipt,
    ReconciliationError,
    UcpCart,
    create_signed_receipt,
    reconcile_cart_and_receipt,
)
from ucp_ap2_cart_receipt_reconciler.cli import main as cli_main


class TestUcpAp2CartReceiptReconciler(unittest.TestCase):
    def _sample_cart(self, claimed=None) -> UcpCart:
        return UcpCart(
            cart_id="c-1",
            merchant_id="m-acme",
            currency="USD",
            items=(CartLineItem("ITEM-A", 2, 1000, discount_cents=100), CartLineItem("ITEM-B", 1, 500)),
            cart_discount_cents=100,
            tax_cents=184,
            shipping_cents=300,
            claimed_total_cents=claimed,
        )

    def test_valid_reconciliation_exact_cents(self) -> None:
        cart = self._sample_cart(claimed=2784)
        mandate = Ap2Mandate("mnd-1", "m-acme", "USD", max_amount_cents=3000, expires_at=2000000000)
        rcpt = create_signed_receipt(cart, "mnd-1", "r-1", 2784, b"key-1")
        rep = reconcile_cart_and_receipt(cart, mandate, rcpt, b"key-1", now=1700000000)
        self.assertTrue(rep.reconciled)
        self.assertEqual(rep.expected_total_cents, 2784)

    def test_detects_claimed_total_and_mandate_cap_and_expiry(self) -> None:
        cart = self._sample_cart(claimed=2500)
        mandate = Ap2Mandate("mnd-1", "m-acme", "USD", max_amount_cents=2000, expires_at=1600000000)
        rcpt = create_signed_receipt(cart, "mnd-1", "r-1", 2784, b"key-1")
        rep = reconcile_cart_and_receipt(cart, mandate, rcpt, b"key-1", now=1700000000)
        self.assertFalse(rep.reconciled)
        codes = {d.code for d in rep.discrepancies}
        self.assertIn("CLAIMED_TOTAL_MISMATCH", codes)
        self.assertIn("MANDATE_CAP_EXCEEDED", codes)
        self.assertIn("MANDATE_EXPIRED", codes)

    def test_detects_tampered_receipt_signature_and_digest(self) -> None:
        cart = self._sample_cart()
        mandate = Ap2Mandate("mnd-1", "m-acme", "USD", max_amount_cents=5000, expires_at=2000000000)
        rcpt = PaymentReceipt("r-1", "mnd-1", "c-1", "USD", 2784, "0" * 64, "f" * 64)
        rep = reconcile_cart_and_receipt(cart, mandate, rcpt, b"key-1", now=1700000000)
        self.assertFalse(rep.reconciled)
        codes = {d.code for d in rep.discrepancies}
        self.assertIn("CART_DIGEST_TAMPERED", codes)
        self.assertIn("INVALID_RECEIPT_SIGNATURE", codes)

    def test_invalid_negative_discount_raises(self) -> None:
        bad_cart = UcpCart("c-2", "m", "USD", items=(CartLineItem("X", 1, 100, discount_cents=200),))
        with self.assertRaises(ReconciliationError):
            bad_cart.expected_total_cents()

    def test_merchant_and_currency_mismatch(self) -> None:
        cart = self._sample_cart()
        mandate = Ap2Mandate("mnd-1", "other-merchant", "EUR", max_amount_cents=5000, expires_at=2000000000)
        rcpt = create_signed_receipt(cart, "mnd-1", "r-1", 2784, b"key-1")
        rep = reconcile_cart_and_receipt(cart, mandate, rcpt, b"key-1", now=1700000000)
        codes = {d.code for d in rep.discrepancies}
        self.assertIn("MERCHANT_MISMATCH", codes)
        self.assertIn("CURRENCY_MISMATCH", codes)

    def test_cli_demo_and_input(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main(["--demo"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertTrue(data["results"][0]["report"]["reconciled"])
        self.assertFalse(data["results"][1]["report"]["reconciled"])

        with tempfile.TemporaryDirectory() as tmp:
            cart = self._sample_cart()
            mandate = Ap2Mandate("mnd-1", "m-acme", "USD", max_amount_cents=5000, expires_at=2000000000)
            rcpt = create_signed_receipt(cart, "mnd-1", "r-1", 2784, b"cli-sec")
            p = Path(tmp) / "checkout.json"
            p.write_text(json.dumps({
                "cart": {
                    "cart_id": cart.cart_id,
                    "merchant_id": cart.merchant_id,
                    "currency": cart.currency,
                    "items": [i.to_dict() for i in cart.items],
                    "cart_discount_cents": cart.cart_discount_cents,
                    "tax_cents": cart.tax_cents,
                    "shipping_cents": cart.shipping_cents,
                },
                "mandate": mandate.__dict__,
                "receipt": rcpt.__dict__,
                "secret": "cli-sec",
            }), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                rc2 = cli_main(["--input", str(p)])
            self.assertEqual(rc2, 0)
            self.assertTrue(json.loads(out.getvalue())["reconciled"])
