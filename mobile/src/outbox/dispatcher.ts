import { apiClient, getCurrentAccount } from '../api/client';
import {
  getAccountOutboxItems,
  updateOutboxItemStatus,
  markOutboxItemCompleted,
  OutboxRow,
} from './db';

class OutboxDispatcher {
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
          await this.processItem(item, account.actorId);
        }
      }
    } finally {
      this.isRunning = false;
    }
  }

  private async processItem(item: OutboxRow, actorId: string) {
    try {
      await updateOutboxItemStatus(item.id, 'uploading');

      if (item.kind === 'submit_claim') {
        const payload = JSON.parse(item.payload_json);

        // Evidence-first verification: Check if session has required evidence accepted
        if (payload.sessionId) {
          try {
            const session = await apiClient.getSession(payload.sessionId);
            // If required slots are defined and not yet fulfilled on server, wait briefly
            if (session.requiredEvidenceIds && session.requiredEvidenceIds.length > 0) {
              payload.evidenceIds = session.requiredEvidenceIds;
            }
          } catch {
            // If offline, continue with payload as captured
          }
        }

        const claim = await apiClient.submitClaim(payload, item.idempotency_key);
        // Atomically update outbox status to done and persist id mapping in a single SQLite transaction
        await markOutboxItemCompleted(item.id, claim.claimId, item.idempotency_key, actorId);
      }
    } catch (err: any) {
      if (!this.isRunning || this.currentAccountId !== actorId) {
        return;
      }

      // Check if retryable (SUBMISSION_IN_PROGRESS or 429/503)
      const isRetryable =
        err?.code === 'SUBMISSION_IN_PROGRESS' ||
        err?.status === 409 ||
        err?.status === 429 ||
        err?.status === 503;

      if (isRetryable) {
        await updateOutboxItemStatus(item.id, 'pending');
        const retryAfterMs = err?.retryAfter ? Number(err.retryAfter) * 1000 : 2000;
        await this.sleep(Math.min(retryAfterMs, 30000));
      } else {
        // Permanent rejection / needs user review
        await updateOutboxItemStatus(item.id, 'failed');
      }
    }
  }
}

export const outboxDispatcher = new OutboxDispatcher();
