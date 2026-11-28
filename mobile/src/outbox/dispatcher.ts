import { apiClient, getCurrentAccount } from '../api/client';
import {
  getAccountOutboxItems,
  updateOutboxItemStatus,
  recordOutboxFailure,
  markOutboxItemCompleted,
  OutboxRow,
} from './db';

export const MAX_OUTBOX_ATTEMPTS = 5;

export function computeBackoffMs(attempt: number, retryAfterSec?: number): number {
  if (retryAfterSec && retryAfterSec > 0) {
    return Math.min(retryAfterSec * 1000, 30000);
  }
  const base = Math.min(1000 * Math.pow(2, Math.max(0, attempt - 1)), 30000);
  const jitter = Math.floor(Math.random() * 250);
  return Math.min(base + jitter, 30000);
}

export class OutboxDispatcher {
  private isRunning: boolean = false;
  private currentAccountId: string | null = null;
  private sleepTimer: any = null;

  start(accountId: string) {
    if (this.isRunning && this.currentAccountId === accountId) return;
    this.currentAccountId = accountId;
    this.runLoop();
  }

  stop() {
    this.currentAccountId = null;
    this.isRunning = false;
    if (this.sleepTimer) {
      clearTimeout(this.sleepTimer);
      this.sleepTimer = null;
    }
  }

  private async sleep(ms: number): Promise<boolean> {
    return new Promise((resolve) => {
      this.sleepTimer = setTimeout(() => {
        this.sleepTimer = null;
        resolve(this.isRunning && !!this.currentAccountId);
      }, ms);
    });
  }

  private async runLoop() {
    if (this.isRunning) return;
    this.isRunning = true;

    try {
      while (this.isRunning && this.currentAccountId) {
        const account = await getCurrentAccount();
        // Strict invariant: Stop immediately on sign-out or account mismatch!
        if (!account || account.actorId !== this.currentAccountId) {
          this.stop();
          break;
        }

        const items = await getAccountOutboxItems(this.currentAccountId);
        const pending = items.filter((i) => i.status === 'pending');

        if (pending.length === 0) {
          break;
        }

        for (const item of pending) {
          if (!this.isRunning || this.currentAccountId !== account.actorId) {
            break;
          }
          const delayMs = await this.processItem(item, account.actorId);
          if (delayMs > 0) {
            const ok = await this.sleep(delayMs);
            if (!ok) break;
          }
        }
      }
    } finally {
      this.isRunning = false;
    }
  }

  /**
   * Process a single outbox item. Returns backoff delay in ms (>0 when retryable),
   * or 0 when terminal/completed/paused. Injectable `client` enables deterministic fault-injection tests.
   */
  async processItem(
    item: OutboxRow,
    actorId: string,
    client: typeof apiClient = apiClient,
    maxAttempts: number = MAX_OUTBOX_ATTEMPTS
  ): Promise<number> {
    const account = await getCurrentAccount();
    if (!account || account.actorId !== actorId || item.account_id !== actorId) {
      return 0;
    }

    const nextAttempt = (item.attempts ?? 0) + 1;

    try {
      await updateOutboxItemStatus(item.id, 'uploading');

      if (item.kind === 'submit_claim') {
        const payload = JSON.parse(item.payload_json);

        // Evidence-first verification: check required evidence acceptance before submit
        if (payload.sessionId) {
          try {
            const session = await client.getSession(payload.sessionId);
            if (session.requiredEvidenceIds && session.requiredEvidenceIds.length > 0) {
              payload.evidenceIds = session.requiredEvidenceIds;
            }
          } catch (sessErr: any) {
            if (sessErr?.status === 401) throw sessErr;
            // Offline: proceed with captured manifest
          }
        }

        const claim = await client.submitClaim(payload, item.idempotency_key);
        await markOutboxItemCompleted(item.id, claim.claimId, item.idempotency_key, actorId);
      }
      return 0;
    } catch (err: any) {
      // Re-check account isolation before mutating state after async network call
      const currentAfter = await getCurrentAccount();
      if (!currentAfter || currentAfter.actorId !== actorId) {
        return 0;
      }

      const status = err?.status;
      const code = err?.code || 'UNKNOWN_ERROR';

      // 1. 401 pauses queue for re-authentication (never loses drafts)
      if (status === 401) {
        await recordOutboxFailure(item.id, 'paused_auth', nextAttempt, 'UNAUTHORIZED');
        this.stop();
        return 0;
      }

      // 2. Lost-ACK reconciliation on network timeout / 5xx: check GET /v1/claims?sessionId=...
      if (!status || status >= 500) {
        try {
          const payload = JSON.parse(item.payload_json);
          if (payload.sessionId) {
            const found = await client.listClaims(undefined, 10, payload.sessionId);
            if (found?.items && found.items.length > 0) {
              await markOutboxItemCompleted(
                item.id,
                found.items[0].claimId,
                item.idempotency_key,
                actorId
              );
              return 0;
            }
          }
        } catch {
          // Reconciliation failed; fall through to bounded retry
        }
      }

      // 3. 409 IDEMPOTENCY_CONFLICT is terminal (requires repair)
      if (status === 409 && code === 'IDEMPOTENCY_CONFLICT') {
        await recordOutboxFailure(item.id, 'failed', nextAttempt, code);
        return 0;
      }

      // 4. Retryable: 409 SUBMISSION_IN_PROGRESS, 429, 5xx, or network error
      const isRetryable =
        code === 'SUBMISSION_IN_PROGRESS' ||
        status === 429 ||
        !status ||
        status >= 500;

      if (isRetryable) {
        if (nextAttempt >= maxAttempts) {
          // Retry exhaustion -> needs_attention (never irreversible loss)
          await recordOutboxFailure(item.id, 'needs_attention', nextAttempt, code);
          return 0;
        }
        await recordOutboxFailure(item.id, 'pending', nextAttempt, code);
        return computeBackoffMs(nextAttempt, err?.retryAfter ? Number(err.retryAfter) : undefined);
      }

      // 5. Validation / permission / rejected required evidence -> terminal failed (needs repair)
      await recordOutboxFailure(item.id, 'failed', nextAttempt, code);
      return 0;
    }
  }
}

export const outboxDispatcher = new OutboxDispatcher();
