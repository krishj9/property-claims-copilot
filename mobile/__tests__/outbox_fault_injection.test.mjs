import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';

import {
  setOutboxDb,
  enqueueClaimSubmission,
  getOutboxItem,
} from '../dist-test/outbox/db.js';
import { OutboxDispatcher } from '../dist-test/outbox/dispatcher.js';
import { setCurrentAccount, clearAuthToken } from '../dist-test/api/client.js';

function createDb() {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE outbox_items (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      account_id TEXT NOT NULL,
      tenant_id TEXT NOT NULL,
      idempotency_key TEXT NOT NULL UNIQUE,
      kind TEXT NOT NULL,
      session_id TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'pending',
      attempts INTEGER NOT NULL DEFAULT 0,
      last_error_code TEXT,
      server_claim_id TEXT,
      created_at TEXT NOT NULL
    );
    CREATE TABLE id_map (
      local_id TEXT PRIMARY KEY,
      server_id TEXT NOT NULL,
      account_id TEXT NOT NULL,
      created_at TEXT NOT NULL
    );
  `);
  return {
    execAsync: async (sql) => db.exec(sql),
    runAsync: async (sql, params = []) => {
      const res = db.prepare(sql).run(...params);
      return { lastInsertRowId: Number(res.lastInsertRowid) };
    },
    getAllAsync: async (sql, params = []) => db.prepare(sql).all(...params),
    getFirstAsync: async (sql, params = []) => db.prepare(sql).get(...params) ?? null,
    withTransactionAsync: async (cb) => {
      db.exec('BEGIN TRANSACTION;');
      try {
        await cb();
        db.exec('COMMIT;');
      } catch (e) {
        db.exec('ROLLBACK;');
        throw e;
      }
    },
  };
}

test('Gate 4 Mobile Offline Outbox: 7-Mode Fault Injection Suite', async (t) => {
  const db = createDb();
  setOutboxDb(db);
  const dispatcher = new OutboxDispatcher();

  const accA = {
    tenantId: 'carrier_a',
    actorId: 'usr_a1_claimant',
    role: 'claimant',
    name: 'Alice',
    email: 'alice@example.com',
  };
  await setCurrentAccount(accA);

  await t.test('1. Lost ACK on submit reconciles via GET /claims?sessionId=... with 0 duplicates', async () => {
    const id = await enqueueClaimSubmission(
      accA.actorId,
      accA.tenantId,
      'idem_lost_ack_1',
      'sess_lost_ack',
      { sessionId: 'sess_lost_ack', confirmedRevision: 1, attested: true, evidenceIds: ['ev_1'] }
    );
    const item = await getOutboxItem(id);

    const mockClient = {
      getSession: async () => ({ requiredEvidenceIds: ['ev_1'] }),
      submitClaim: async () => {
        throw new Error('Network timeout after server commit');
      },
      listClaims: async (_c, _l, sessionId) => ({
        items: sessionId === 'sess_lost_ack' ? [{ claimId: 'clm_reconciled_123' }] : [],
        nextCursor: null,
      }),
    };

    const delay = await dispatcher.processItem(item, accA.actorId, mockClient);
    assert.equal(delay, 0);
    const updated = await getOutboxItem(id);
    assert.equal(updated.status, 'done');
    assert.equal(updated.server_claim_id, 'clm_reconciled_123');
  });

  await t.test('2. 409 SUBMISSION_IN_PROGRESS honors Retry-After and remains pending', async () => {
    const id = await enqueueClaimSubmission(
      accA.actorId,
      accA.tenantId,
      'idem_in_prog_1',
      'sess_in_prog',
      { sessionId: 'sess_in_prog', confirmedRevision: 1, attested: true, evidenceIds: ['ev_1'] }
    );
    const item = await getOutboxItem(id);

    const mockClient = {
      getSession: async () => ({ requiredEvidenceIds: ['ev_1'] }),
      submitClaim: async () => {
        throw { status: 409, code: 'SUBMISSION_IN_PROGRESS', retryAfter: 3 };
      },
      listClaims: async () => ({ items: [], nextCursor: null }),
    };

    const delay = await dispatcher.processItem(item, accA.actorId, mockClient);
    assert.equal(delay, 3000);
    const updated = await getOutboxItem(id);
    assert.equal(updated.status, 'pending');
    assert.equal(updated.attempts, 1);
  });

  await t.test('3. 409 IDEMPOTENCY_CONFLICT is terminal (failed, no retry loop)', async () => {
    const id = await enqueueClaimSubmission(
      accA.actorId,
      accA.tenantId,
      'idem_conflict_1',
      'sess_conflict',
      { sessionId: 'sess_conflict', confirmedRevision: 1, attested: true, evidenceIds: ['ev_1'] }
    );
    const item = await getOutboxItem(id);

    const mockClient = {
      getSession: async () => ({ requiredEvidenceIds: ['ev_1'] }),
      submitClaim: async () => {
        throw { status: 409, code: 'IDEMPOTENCY_CONFLICT' };
      },
      listClaims: async () => ({ items: [], nextCursor: null }),
    };

    const delay = await dispatcher.processItem(item, accA.actorId, mockClient);
    assert.equal(delay, 0);
    const updated = await getOutboxItem(id);
    assert.equal(updated.status, 'failed');
    assert.equal(updated.last_error_code, 'IDEMPOTENCY_CONFLICT');
  });

  await t.test('4. 401 UNAUTHORIZED pauses queue (paused_auth) without losing draft', async () => {
    const id = await enqueueClaimSubmission(
      accA.actorId,
      accA.tenantId,
      'idem_401_1',
      'sess_401',
      { sessionId: 'sess_401', confirmedRevision: 1, attested: true, evidenceIds: ['ev_1'] }
    );
    const item = await getOutboxItem(id);

    const mockClient = {
      getSession: async () => {
        throw { status: 401, code: 'UNAUTHORIZED' };
      },
      submitClaim: async () => {
        throw { status: 401, code: 'UNAUTHORIZED' };
      },
    };

    const delay = await dispatcher.processItem(item, accA.actorId, mockClient);
    assert.equal(delay, 0);
    const updated = await getOutboxItem(id);
    assert.equal(updated.status, 'paused_auth');
  });

  await t.test('5. Retry exhaustion (5x 503) transitions to needs_attention (never drops draft)', async () => {
    const id = await enqueueClaimSubmission(
      accA.actorId,
      accA.tenantId,
      'idem_503_exhaust',
      'sess_503',
      { sessionId: 'sess_503', confirmedRevision: 1, attested: true, evidenceIds: ['ev_1'] }
    );

    const mockClient = {
      getSession: async () => ({ requiredEvidenceIds: ['ev_1'] }),
      submitClaim: async () => {
        throw { status: 503, code: 'SERVICE_UNAVAILABLE' };
      },
      listClaims: async () => ({ items: [], nextCursor: null }),
    };

    for (let i = 0; i < 5; i++) {
      const current = await getOutboxItem(id);
      await dispatcher.processItem(current, accA.actorId, mockClient, 5);
    }

    const finalItem = await getOutboxItem(id);
    assert.equal(finalItem.status, 'needs_attention');
    assert.equal(finalItem.attempts, 5);
  });

  await t.test('6. Rejected required evidence (422) blocks submit and flags failed for repair', async () => {
    const id = await enqueueClaimSubmission(
      accA.actorId,
      accA.tenantId,
      'idem_422_ev',
      'sess_422',
      { sessionId: 'sess_422', confirmedRevision: 1, attested: true, evidenceIds: ['ev_bad'] }
    );
    const item = await getOutboxItem(id);

    const mockClient = {
      getSession: async () => ({ requiredEvidenceIds: ['ev_bad'] }),
      submitClaim: async () => {
        throw { status: 422, code: 'EVIDENCE_NOT_ACCEPTED' };
      },
    };

    const delay = await dispatcher.processItem(item, accA.actorId, mockClient);
    assert.equal(delay, 0);
    const updated = await getOutboxItem(id);
    assert.equal(updated.status, 'failed');
    assert.equal(updated.last_error_code, 'EVIDENCE_NOT_ACCEPTED');
  });

  await t.test('7. Mid-flight sign-out / account switch blocks dispatch of Account A draft', async () => {
    const id = await enqueueClaimSubmission(
      accA.actorId,
      accA.tenantId,
      'idem_signout_1',
      'sess_signout',
      { sessionId: 'sess_signout', confirmedRevision: 1, attested: true, evidenceIds: ['ev_1'] }
    );
    const item = await getOutboxItem(id);

    await clearAuthToken();
    let submitted = false;
    const mockClient = {
      getSession: async () => ({ requiredEvidenceIds: ['ev_1'] }),
      submitClaim: async () => {
        submitted = true;
        return { claimId: 'should_never_happen' };
      },
    };

    await dispatcher.processItem(item, accA.actorId, mockClient);
    assert.equal(submitted, false, 'Signed-out account must never dispatch queued drafts');
  });
});
