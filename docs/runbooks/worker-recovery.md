# Worker and queue recovery

## Detection

Alert on stale worker heartbeats, oldest outbox age, queue age, retry growth,
dead-letter count, and Beat schedule drift. Correlate affected work using task
run, outbox, request, school, and provider event identifiers.

## Recovery

1. Stop only the unhealthy worker; keep the API and PostgreSQL outbox available.
2. Capture active/reserved tasks and queue depth before restarting.
3. Check Redis connectivity, memory policy, TLS, and authentication.
4. Check for poison messages and repeated provider failures.
5. Start one worker with normal late acknowledgements and a prefetch multiplier
   of one.
6. Verify heartbeat and process a bounded task sample.
7. Scale to normal concurrency while monitoring queue age and duplicate/no-op
   counters.
8. Requeue eligible dead-letter records through their supported management
   command after recording a reason.

Never purge a queue as a recovery step. A task retry must be idempotent, and
source work remains in PostgreSQL until its terminal state is recorded.
