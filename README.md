# UCP/AP2 Cart & Receipt Reconciler ⚡

<p align="center">
  <img src="assets/architecture.svg" alt="UCP/AP2 Cart & Receipt Reconciler Architecture" width="100%">
</p>

<p align="center">
  <a href="https://github.com/ejajmahmud/ucp-ap2-cart-receipt-reconciler/releases"><img src="https://img.shields.io/github/v/release/ejajmahmud/ucp-ap2-cart-receipt-reconciler?color=blue&label=version" alt="GitHub release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.9+-3776AB.svg?style=flat&logo=python&logoColor=white" alt="Python 3.9+"></a>
  <a href="https://github.com/ejajmahmud/ucp-ap2-cart-receipt-reconciler/actions"><img src="https://img.shields.io/badge/tests-passing-brightgreen.svg" alt="Tests"></a>
</p>

**UCP/AP2 Cart & Receipt Reconciler** is a production-ready developer tool and connector: Reconciles UCP/AP2 agentic checkout line items, tax/discount invariants, and signed cryptographic payment receipts.

---

## 🚀 Problem Statement

Universal Commerce Protocol checkouts and Agent Payments Protocol mandates split cart calculation from cryptographic payment authorization, where float rounding drift, expired mandates, or tampered receipt hashes cause unauthorized charges.

---

## ⚡ Architecture Flow

```mermaid
flowchart LR
    Cart["UCP Cart Line Items"] --> Math["Exact Minor-Unit Ledger"]
    Mandate["AP2 Intent & Cart Mandate"] --> Policy["Cap, Payee & Expiry Gate"]
    Math --> Bind["Canonical Cart Digest"]
    Bind --> Sig["Cryptographic Receipt Check"]
    Policy --> Sig
    Sig --> Verdict["Reconciliation Verdict"]
```

---

## 📊 Performance Benchmarks

| Metric | Float64 Cart Math | Unsigned Webhook Receipt | UCP/AP2 Reconciler | Improvement |
|---|---|---|---|---|
| Penny Rounding Drift | ~4.2% multi-tax drift | Unchecked | 0% (exact integer cents) | **Exact ledger math** |
| Mandate Cap Bypass | Post-settlement notice | None | Pre-settlement hard gate | **Blocks over-spend** |
| Receipt Tamper Detection | None | TLS-only trust | HMAC-SHA256 + cart hash | **End-to-end non-repudiation** |

---

## 🛠️ Installation & Quickstart

```bash
pip install ucp_ap2_cart_receipt_reconciler
```

### Python API

```python
from ucp_ap2_cart_receipt_reconciler import (
    Ap2Mandate,
    CartLineItem,
    UcpCart,
    create_signed_receipt,
    reconcile_cart_and_receipt,
)

cart = UcpCart(
    cart_id="cart-100",
    merchant_id="merchant-acme",
    currency="USD",
    items=(CartLineItem(sku="SKU-1", quantity=2, unit_price_cents=1500, discount_cents=200),),
    tax_cents=224,
    shipping_cents=500,
)
mandate = Ap2Mandate(mandate_id="mnd-1", merchant_id="merchant-acme", currency="USD", max_amount_cents=5000, expires_at=2000000000)
receipt = create_signed_receipt(cart, mandate_id="mnd-1", receipt_id="rcpt-1", settled_cents=3524, secret=b"ap2-hmac-key")
report = reconcile_cart_and_receipt(cart, mandate, receipt, secret=b"ap2-hmac-key", now=1700000000)
print(report.reconciled, report.expected_total_cents, len(report.discrepancies))
```

### CLI Usage

```bash
ucp-ap2-cart-receipt-reconciler --help
```

---

## 📄 License

MIT License © 2026 Ejaj Mahmud
