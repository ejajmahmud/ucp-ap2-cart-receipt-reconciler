"""CLI entrypoint for ucp-ap2-cart-receipt-reconciler."""
import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core import (
    Ap2Mandate,
    CartLineItem,
    PaymentReceipt,
    ReconciliationError,
    UcpCart,
    create_signed_receipt,
    reconcile_cart_and_receipt,
)


def _run_demo() -> Dict[str, Any]:
    now = int(time.time())
    secret = b"demo-ap2-secret"
    cart = UcpCart(
        cart_id="cart-demo-1",
        merchant_id="merchant-cloud",
        currency="USD",
        items=(
            CartLineItem("GPU-HOUR", 4, 250, discount_cents=100),
            CartLineItem("STORAGE-GB", 10, 20),
        ),
        cart_discount_cents=50,
        tax_cents=92,
        shipping_cents=0,
    )
    mandate = Ap2Mandate("mnd-demo", "merchant-cloud", "USD", max_amount_cents=2000, expires_at=now + 3600)
    valid_rcpt = create_signed_receipt(cart, "mnd-demo", "rcpt-ok", cart.expected_total_cents(), secret)
    bad_rcpt = PaymentReceipt("rcpt-bad", "mnd-demo", "cart-demo-1", "USD", 9999, valid_rcpt.cart_digest, valid_rcpt.signature_hex)

    ok = reconcile_cart_and_receipt(cart, mandate, valid_rcpt, secret, now=now)
    bad = reconcile_cart_and_receipt(cart, mandate, bad_rcpt, secret, now=now)
    return {"demo": True, "results": [{"case": "valid", "report": ok.to_dict()}, {"case": "tampered_receipt", "report": bad.to_dict()}]}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="ucp-ap2-cart-receipt-reconciler", description="Reconcile UCP carts and AP2 signed receipts.")
    parser.add_argument("--demo", action="store_true", help="Run built-in UCP/AP2 reconciliation demo")
    parser.add_argument("--input", type=str, help="Path to JSON bundle {cart, mandate, receipt, secret}")
    args = parser.parse_args(argv)

    if args.demo:
        print(json.dumps(_run_demo(), indent=2))
        return 0

    if not args.input:
        parser.error("Provide --input <file.json> or --demo")

    try:
        raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
        c_raw = raw["cart"]
        cart = UcpCart(
            cart_id=c_raw["cart_id"],
            merchant_id=c_raw["merchant_id"],
            currency=c_raw["currency"],
            items=tuple(CartLineItem(**i) for i in c_raw["items"]),
            cart_discount_cents=int(c_raw.get("cart_discount_cents", 0)),
            tax_cents=int(c_raw.get("tax_cents", 0)),
            shipping_cents=int(c_raw.get("shipping_cents", 0)),
            claimed_total_cents=c_raw.get("claimed_total_cents"),
        )
        mandate = Ap2Mandate(**raw["mandate"])
        receipt = PaymentReceipt(**raw["receipt"])
        secret = str(raw["secret"]).encode("utf-8")
        rep = reconcile_cart_and_receipt(cart, mandate, receipt, secret)
    except (OSError, KeyError, TypeError, json.JSONDecodeError, ReconciliationError) as exc:
        print(json.dumps({"error": str(exc)}, indent=2), file=sys.stderr)
        return 1

    print(json.dumps(rep.to_dict(), indent=2))
    return 0 if rep.reconciled else 1


if __name__ == "__main__":
    raise SystemExit(main())
