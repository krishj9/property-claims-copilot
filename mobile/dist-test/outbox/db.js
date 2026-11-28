"use strict";
var __createBinding = (this && this.__createBinding) || (Object.create ? (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    var desc = Object.getOwnPropertyDescriptor(m, k);
    if (!desc || ("get" in desc ? !m.__esModule : desc.writable || desc.configurable)) {
      desc = { enumerable: true, get: function() { return m[k]; } };
    }
    Object.defineProperty(o, k2, desc);
}) : (function(o, m, k, k2) {
    if (k2 === undefined) k2 = k;
    o[k2] = m[k];
}));
var __setModuleDefault = (this && this.__setModuleDefault) || (Object.create ? (function(o, v) {
    Object.defineProperty(o, "default", { enumerable: true, value: v });
}) : function(o, v) {
    o["default"] = v;
});
var __importStar = (this && this.__importStar) || function (mod) {
    if (mod && mod.__esModule) return mod;
    var result = {};
    if (mod != null) for (var k in mod) if (k !== "default" && Object.prototype.hasOwnProperty.call(mod, k)) __createBinding(result, mod, k);
    __setModuleDefault(result, mod);
    return result;
};
Object.defineProperty(exports, "__esModule", { value: true });
exports.clearAccountOutbox = exports.markOutboxItemCompleted = exports.recordOutboxFailure = exports.updateOutboxItemStatus = exports.getOutboxItem = exports.getAccountOutboxItems = exports.enqueueClaimSubmission = exports.getOutboxDb = exports.setOutboxDb = void 0;
let dbInstance = null;
function setOutboxDb(db) {
    dbInstance = db;
}
exports.setOutboxDb = setOutboxDb;
async function getOutboxDb() {
    if (!dbInstance) {
        const SQLite = await Promise.resolve().then(() => __importStar(require('expo-sqlite')));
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
exports.getOutboxDb = getOutboxDb;
async function enqueueClaimSubmission(accountId, tenantId, idempotencyKey, sessionId, payload) {
    const db = await getOutboxDb();
    const res = await db.runAsync(`INSERT INTO outbox_items (account_id, tenant_id, idempotency_key, kind, session_id, payload_json, status, created_at)
     VALUES (?, ?, ?, 'submit_claim', ?, ?, 'pending', ?);`, [accountId, tenantId, idempotencyKey, sessionId, JSON.stringify(payload), new Date().toISOString()]);
    return res.lastInsertRowId;
}
exports.enqueueClaimSubmission = enqueueClaimSubmission;
async function getAccountOutboxItems(accountId) {
    const db = await getOutboxDb();
    const rows = (await db.getAllAsync(`SELECT * FROM outbox_items WHERE account_id = ? ORDER BY id ASC;`, [accountId]));
    return rows;
}
exports.getAccountOutboxItems = getAccountOutboxItems;
async function getOutboxItem(id) {
    const db = await getOutboxDb();
    const row = (await db.getFirstAsync(`SELECT * FROM outbox_items WHERE id = ?;`, [id]));
    return row ?? null;
}
exports.getOutboxItem = getOutboxItem;
async function updateOutboxItemStatus(id, status, serverClaimId) {
    const db = await getOutboxDb();
    await db.runAsync(`UPDATE outbox_items SET status = ?, server_claim_id = ? WHERE id = ?;`, [status, serverClaimId || null, id]);
}
exports.updateOutboxItemStatus = updateOutboxItemStatus;
async function recordOutboxFailure(id, status, attempts, errorCode) {
    const db = await getOutboxDb();
    try {
        await db.runAsync(`UPDATE outbox_items SET status = ?, attempts = ?, last_error_code = ? WHERE id = ?;`, [status, attempts, errorCode || null, id]);
    }
    catch {
        // Backwards-compatible fallback for older test schemas without attempts column
        await updateOutboxItemStatus(id, status);
    }
}
exports.recordOutboxFailure = recordOutboxFailure;
async function markOutboxItemCompleted(id, serverClaimId, localId, accountId) {
    const db = await getOutboxDb();
    await db.withTransactionAsync(async () => {
        await db.runAsync(`UPDATE outbox_items SET status = 'done', server_claim_id = ? WHERE id = ?;`, [serverClaimId, id]);
        await db.runAsync(`INSERT OR REPLACE INTO id_map (local_id, server_id, account_id, created_at)
       VALUES (?, ?, ?, ?);`, [localId, serverClaimId, accountId, new Date().toISOString()]);
    });
}
exports.markOutboxItemCompleted = markOutboxItemCompleted;
async function clearAccountOutbox(accountId) {
    const db = await getOutboxDb();
    await db.withTransactionAsync(async () => {
        await db.runAsync(`DELETE FROM outbox_items WHERE account_id = ?;`, [accountId]);
        await db.runAsync(`DELETE FROM id_map WHERE account_id = ?;`, [accountId]);
    });
}
exports.clearAccountOutbox = clearAccountOutbox;
