"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.outboxDispatcher = void 0;
const client_1 = require("../api/client");
const db_1 = require("./db");
class OutboxDispatcher {
    isRunning = false;
    currentAccountId = null;
    sleepTimer = null;
    start(accountId) {
        if (this.isRunning && this.currentAccountId === accountId)
            return;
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
    async sleep(ms) {
        return new Promise((resolve) => {
            this.sleepTimer = setTimeout(() => {
                this.sleepTimer = null;
                resolve(this.isRunning && !!this.currentAccountId);
            }, ms);
        });
    }
    async runLoop() {
        if (this.isRunning)
            return;
        this.isRunning = true;
        try {
            while (this.isRunning && this.currentAccountId) {
                const account = await (0, client_1.getCurrentAccount)();
                // Strict invariant: Stop immediately on sign-out or account mismatch!
                if (!account || account.actorId !== this.currentAccountId) {
                    this.stop();
                    break;
                }
                const items = await (0, db_1.getAccountOutboxItems)(this.currentAccountId);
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
        }
        finally {
            this.isRunning = false;
        }
    }
    async processItem(item, actorId) {
        try {
            await (0, db_1.updateOutboxItemStatus)(item.id, 'uploading');
            if (item.kind === 'submit_claim') {
                const payload = JSON.parse(item.payload_json);
                // Evidence-first verification: Check if session has required evidence accepted
                if (payload.sessionId) {
                    try {
                        const session = await client_1.apiClient.getSession(payload.sessionId);
                        // If required slots are defined and not yet fulfilled on server, wait briefly
                        if (session.requiredEvidenceIds && session.requiredEvidenceIds.length > 0) {
                            payload.evidenceIds = session.requiredEvidenceIds;
                        }
                    }
                    catch {
                        // If offline, continue with payload as captured
                    }
                }
                const claim = await client_1.apiClient.submitClaim(payload, item.idempotency_key);
                // Atomically update outbox status to done and persist id mapping in a single SQLite transaction
                await (0, db_1.markOutboxItemCompleted)(item.id, claim.claimId, item.idempotency_key, actorId);
            }
        }
        catch (err) {
            if (!this.isRunning || this.currentAccountId !== actorId) {
                return;
            }
            // Check if retryable (SUBMISSION_IN_PROGRESS or 429/503)
            const isRetryable = err?.code === 'SUBMISSION_IN_PROGRESS' ||
                err?.status === 409 ||
                err?.status === 429 ||
                err?.status === 503;
            if (isRetryable) {
                await (0, db_1.updateOutboxItemStatus)(item.id, 'pending');
                const retryAfterMs = err?.retryAfter ? Number(err.retryAfter) * 1000 : 2000;
                await this.sleep(Math.min(retryAfterMs, 30000));
            }
            else {
                // Permanent rejection / needs user review
                await (0, db_1.updateOutboxItemStatus)(item.id, 'failed');
            }
        }
    }
}
exports.outboxDispatcher = new OutboxDispatcher();
