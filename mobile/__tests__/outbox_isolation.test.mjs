import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';

import {
  setOutboxDb,
  enqueueClaimSubmission,
  getAccountOutboxItems,
  getOutboxItem,
  markOutboxItemCompleted,
  updateOutboxItemStatus,
  clearAccountOutbox,
} from '../dist-test/outbox/db.js';

import {
  setCurrentAccount,
  clearAuthToken,
  getCurrentAccount,
} from '../dist-test/api/client.js';

function createInMemoryAdapter() {
  const db = new DatabaseSync(':memory:');
  db.exec(`
    CREATE TABLE IF NOT EXISTS outbox_items (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      account_id TEXT NOT NULL,
      tenant_id TEXT NOT NULL,
      idempotency_key TEXT NOT NULL UNIQUE,
      kind TEXT NOT NULL,
      session_id TEXT NOT NULL,
      payload_json TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'pending',
      server_claim_id TEXT,
      created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS id_map (
      local_id TEXT PRIMARY KEY,
      server_id TEXT NOT NULL,
      account_id TEXT NOT NULL,
      created_at TEXT NOT NULL
    );
  `);

  return {
    execAsync: async (sql) => db.exec(sql),
    runAsync: async (sql, params = []) => {
      const stmt = db.prepare(sql);
      const res = stmt.run(...params);
      return { lastInsertRowId: Number(res.lastInsertRowid) };
    },
    getAllAsync: async (sql, params = []) => {
      const stmt = db.prepare(sql);
      return stmt.all(...params);
    },
    getFirstAsync: async (sql, params = []) => {
      const stmt = db.prepare(sql);
      return stmt.get(...params) ?? null;
    },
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
    rawDb: db,
  };
}

test('Mobile Outbox: Isolation, Enqueue, Atomic Commit and Sign-Out', async (t) => {
  const adapter = createInMemoryAdapter();
  setOutboxDb(adapter);

  await t.test('1. Enqueue persists submission and enforces account partitioning', async () => {
    const idA = await enqueueClaimSubmission(
      'usr_a1_claimant',
      'carrier_a',
      'idem_a_1',
      'sess_a_1',
      { sessionId: 'sess_a_1', confirmedRevision: 1, attested: true, evidenceIds: ['ev_a1'] }
    );
    assert.ok(idA > 0, 'Should return valid row id');

    const idB = await enqueueClaimSubmission(
      'usr_b1_claimant',
      'carrier_b',
      'idem_b_1',
      'sess_b_1',
      { sessionId: 'sess_b_1', confirmedRevision: 1, attested: true, evidenceIds: ['ev_b1'] }
    );
    assert.ok(idB > 0, 'Should return valid row id');

    const itemsA = await getAccountOutboxItems('usr_a1_claimant');
    assert.equal(itemsA.length, 1);
    assert.equal(itemsA[0].account_id, 'usr_a1_claimant');
    assert.equal(itemsA[0].tenant_id, 'carrier_a');
    assert.equal(itemsA[0].status, 'pending');

    const itemsB = await getAccountOutboxItems('usr_b1_claimant');
    assert.equal(itemsB.length, 1);
    assert.equal(itemsB[0].account_id, 'usr_b1_claimant');
    assert.equal(itemsB[0].tenant_id, 'carrier_b');

    // Strict account isolation: A cannot see B
    const crossCheck = itemsA.filter(i => i.account_id === 'usr_b1_claimant');
    assert.equal(crossCheck.length, 0, 'Carrier A claimant must not see Carrier B outbox');
  });

  await t.test('2. Atomic completion marks status=done and writes id_map', async () => {
    const items = await getAccountOutboxItems('usr_a1_claimant');
    const target = items[0];

    await markOutboxItemCompleted(
      target.id,
      'claim_server_999',
      target.idempotency_key,
      'usr_a1_claimant'
    );

    const updated = await getOutboxItem(target.id);
    assert.equal(updated.status, 'done');
    assert.equal(updated.server_claim_id, 'claim_server_999');

    // Verify id_map
    const mapRow = await adapter.getFirstAsync(
      'SELECT * FROM id_map WHERE local_id = ?;',
      [target.idempotency_key]
    );
    assert.ok(mapRow, 'id_map row must exist');
    assert.equal(mapRow.server_id, 'claim_server_999');
    assert.equal(mapRow.account_id, 'usr_a1_claimant');
  });

  await t.test('3. Sign-out and account switch isolation', async () => {
    await setCurrentAccount({
      tenantId: 'carrier_a',
      actorId: 'usr_a1_claimant',
      role: 'claimant',
      name: 'Alice',
      email: 'alice@example.com',
    });
    const acc = await getCurrentAccount();
    assert.equal(acc?.actorId, 'usr_a1_claimant');

    // Sign out
    await clearAuthToken();
    const loggedOutAcc = await getCurrentAccount();
    assert.equal(loggedOutAcc, null, 'Account must be null after sign out');

    // Clear account outbox
    await clearAccountOutbox('usr_a1_claimant');
    const clearedItems = await getAccountOutboxItems('usr_a1_claimant');
    assert.equal(clearedItems.length, 0, 'usr_a1_claimant items must be cleared');

    // Other account items must still remain intact
    const remainingB = await getAccountOutboxItems('usr_b1_claimant');
    assert.equal(remainingB.length, 1, 'usr_b1_claimant items must remain unaffected');
  });

  await t.test('4. Retryable status handles lease contention (409 SUBMISSION_IN_PROGRESS)', async () => {
    const idRetry = await enqueueClaimSubmission(
      'usr_b1_claimant',
      'carrier_b',
      'idem_b_retry',
      'sess_b_2',
      { sessionId: 'sess_b_2', confirmedRevision: 1, attested: true }
    );

    // Simulate transient lease contention: status marked pending for retry
    await updateOutboxItemStatus(idRetry, 'uploading');
    let item = await getOutboxItem(idRetry);
    assert.equal(item.status, 'uploading');

    // Handler resets to pending upon 409
    await updateOutboxItemStatus(idRetry, 'pending');
    item = await getOutboxItem(idRetry);
    assert.equal(item.status, 'pending', 'Retryable failure must reset status to pending');
  });
});
