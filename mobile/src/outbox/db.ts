export type OutboxStatus =
  | 'pending'
  | 'uploading'
  | 'paused_auth'
  | 'needs_attention'
  | 'done'
  | 'failed';

export interface OutboxRow {
  id: number;
  account_id: string;
  tenant_id: string;
  idempotency_key: string;
  kind: 'evidence' | 'submit_claim';
  session_id: string;
  payload_json: string;
  status: OutboxStatus;
  attempts?: number;
  last_error_code?: string | null;
  server_claim_id?: string | null;
  created_at: string;
}

let dbInstance: any = null;

export function setOutboxDb(db: any): void {
  dbInstance = db;
}

export async function getOutboxDb(): Promise<any> {
  if (!dbInstance) {
    const SQLite = await import('expo-sqlite');
    const db = await SQLite.openDatabaseAsync('claims_outbox.db');
    await db.execAsync(`
      CREATE TABLE IF NOT EXISTS outbox_items (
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

      CREATE TABLE IF NOT EXISTS id_map (
        local_id TEXT PRIMARY KEY,
        server_id TEXT NOT NULL,
        account_id TEXT NOT NULL,
        created_at TEXT NOT NULL
      );
    `);
    dbInstance = db;
  }
  return dbInstance;
}

export async function enqueueClaimSubmission(
  accountId: string,
  tenantId: string,
  idempotencyKey: string,
  sessionId: string,
  payload: any
): Promise<number> {
  const db = await getOutboxDb();
  const res = await db.runAsync(
    `INSERT INTO outbox_items (account_id, tenant_id, idempotency_key, kind, session_id, payload_json, status, created_at)
     VALUES (?, ?, ?, 'submit_claim', ?, ?, 'pending', ?);`,
    [accountId, tenantId, idempotencyKey, sessionId, JSON.stringify(payload), new Date().toISOString()]
  );
  return res.lastInsertRowId;
}

export async function getAccountOutboxItems(accountId: string): Promise<OutboxRow[]> {
  const db = await getOutboxDb();
  const rows = (await db.getAllAsync(
    `SELECT * FROM outbox_items WHERE account_id = ? ORDER BY id ASC;`,
    [accountId]
  )) as OutboxRow[];
  return rows;
}

export async function getOutboxItem(id: number): Promise<OutboxRow | null> {
  const db = await getOutboxDb();
  const row = (await db.getFirstAsync(
    `SELECT * FROM outbox_items WHERE id = ?;`,
    [id]
  )) as OutboxRow | null;
  return row ?? null;
}

export async function updateOutboxItemStatus(
  id: number,
  status: OutboxStatus,
  serverClaimId?: string
): Promise<void> {
  const db = await getOutboxDb();
  await db.runAsync(
    `UPDATE outbox_items SET status = ?, server_claim_id = ? WHERE id = ?;`,
    [status, serverClaimId || null, id]
  );
}

export async function recordOutboxFailure(
  id: number,
  status: OutboxStatus,
  attempts: number,
  errorCode?: string
): Promise<void> {
  const db = await getOutboxDb();
  try {
    await db.runAsync(
      `UPDATE outbox_items SET status = ?, attempts = ?, last_error_code = ? WHERE id = ?;`,
      [status, attempts, errorCode || null, id]
    );
  } catch {
    // Backwards-compatible fallback for older test schemas without attempts column
    await updateOutboxItemStatus(id, status);
  }
}

export async function markOutboxItemCompleted(
  id: number,
  serverClaimId: string,
  localId: string,
  accountId: string
): Promise<void> {
  const db = await getOutboxDb();
  await db.withTransactionAsync(async () => {
    await db.runAsync(
      `UPDATE outbox_items SET status = 'done', server_claim_id = ? WHERE id = ?;`,
      [serverClaimId, id]
    );
    await db.runAsync(
      `INSERT OR REPLACE INTO id_map (local_id, server_id, account_id, created_at)
       VALUES (?, ?, ?, ?);`,
      [localId, serverClaimId, accountId, new Date().toISOString()]
    );
  });
}

export async function clearAccountOutbox(accountId: string): Promise<void> {
  const db = await getOutboxDb();
  await db.withTransactionAsync(async () => {
    await db.runAsync(`DELETE FROM outbox_items WHERE account_id = ?;`, [accountId]);
    await db.runAsync(`DELETE FROM id_map WHERE account_id = ?;`, [accountId]);
  });
}
