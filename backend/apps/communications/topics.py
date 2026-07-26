from __future__ import annotations

MESSAGE_JOB_DISPATCH_TOPIC = "communications.message_job.dispatch"
DELIVERY_SEND_TOPIC = "communications.delivery.send"
RESEND_WEBHOOK_TOPIC = "webhooks.resend.delivery"
META_WEBHOOK_TOPIC = "webhooks.meta.delivery"

# Billing owns the source outbox event. Communications owns its provider delivery.
INVOICE_DELIVERY_TOPIC = "billing.invoice.delivery.requested"
