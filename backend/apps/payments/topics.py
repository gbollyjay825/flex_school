from __future__ import annotations

CHECKOUT_INITIALIZE_TOPIC = "payments.checkout.initialize"
CHECKOUT_VERIFY_TOPIC = "payments.checkout.verify"
RECEIPT_SCAN_TOPIC = "payments.receipt.scan"
RECEIPT_OCR_TOPIC = "payments.receipt.ocr"
REFUND_CREATE_TOPIC = "payments.refund.create"
REFUND_VERIFY_TOPIC = "payments.refund.verify"
SETTLEMENT_SYNC_TOPIC = "payments.settlement.sync"
TRANSACTION_RECONCILE_TOPIC = "payments.transactions.reconcile"
PAYMENT_RECEIPT_GENERATE_TOPIC = "payments.receipt.generate"

PAYSTACK_WEBHOOK_PREFIX = "webhooks.paystack."
PAYSTACK_CHARGE_SUCCESS_TOPIC = f"{PAYSTACK_WEBHOOK_PREFIX}charge.success"
PAYSTACK_REFUND_TOPICS = (
    f"{PAYSTACK_WEBHOOK_PREFIX}refund.pending",
    f"{PAYSTACK_WEBHOOK_PREFIX}refund.processing",
    f"{PAYSTACK_WEBHOOK_PREFIX}refund.needs-attention",
    f"{PAYSTACK_WEBHOOK_PREFIX}refund.failed",
    f"{PAYSTACK_WEBHOOK_PREFIX}refund.processed",
)
