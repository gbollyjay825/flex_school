# Webhook replay

Only replay a webhook that was received through a signature-verifying endpoint
and stored with its provider event ID, raw-body checksum, receipt timestamp,
signature verification result, and processing history.

1. Find the event by provider event ID or transaction reference. Avoid broad
   queries containing personal data.
2. Confirm the stored signature result is valid and the event is not currently
   processing.
3. Compare current provider state and existing FlexSchools payment/delivery
   projections.
4. Record the replay reason, operator, incident/change reference, and expected
   outcome.
5. Enqueue the stored event ID through the supported replay management command.
   Never resubmit a hand-edited payload directly to a public webhook.
6. Verify that duplicate processing is a no-op or creates only the missing
   append-only projection.
7. Confirm invoice balance, payment allocations, settlement data, delivery
   state, audit event, and task-run result as applicable.

If replay produces a conflict, leave the event observable and open a
reconciliation case. Do not delete the event or modify its provider identity.
