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
exports.devSignIn = exports.apiClient = exports.setCurrentAccount = exports.getCurrentAccount = exports.clearAuthToken = exports.setAuthToken = exports.getAuthToken = exports.subscribeAuth = void 0;
const client_1 = require("./generated/client");
const TOKEN_KEY = 'claims_copilot_auth_token';
const ACCOUNT_KEY = 'claims_copilot_current_account';
const memoryStore = new Map();
let secureStoreModule = null;
async function getSecureStore() {
    if (secureStoreModule === undefined)
        return null;
    if (!secureStoreModule) {
        try {
            secureStoreModule = await Promise.resolve().then(() => __importStar(require('expo-secure-store')));
        }
        catch {
            secureStoreModule = null;
        }
    }
    return secureStoreModule;
}
const authListeners = new Set();
function subscribeAuth(listener) {
    authListeners.add(listener);
    return () => {
        authListeners.delete(listener);
    };
}
exports.subscribeAuth = subscribeAuth;
function notifyAuthChange(account) {
    for (const listener of authListeners) {
        try {
            listener(account);
        }
        catch {
            // ignore
        }
    }
}
async function getAuthToken() {
    const store = await getSecureStore();
    if (store) {
        try {
            return await store.getItemAsync(TOKEN_KEY);
        }
        catch {
            // fallback
        }
    }
    return memoryStore.get(TOKEN_KEY) ?? null;
}
exports.getAuthToken = getAuthToken;
async function setAuthToken(token) {
    const store = await getSecureStore();
    if (store) {
        try {
            await store.setItemAsync(TOKEN_KEY, token);
        }
        catch {
            // fallback
        }
    }
    memoryStore.set(TOKEN_KEY, token);
}
exports.setAuthToken = setAuthToken;
async function clearAuthToken() {
    const store = await getSecureStore();
    if (store) {
        try {
            await store.deleteItemAsync(TOKEN_KEY);
            await store.deleteItemAsync(ACCOUNT_KEY);
        }
        catch {
            // fallback
        }
    }
    memoryStore.delete(TOKEN_KEY);
    memoryStore.delete(ACCOUNT_KEY);
    notifyAuthChange(null);
}
exports.clearAuthToken = clearAuthToken;
async function getCurrentAccount() {
    const store = await getSecureStore();
    if (store) {
        try {
            const raw = await store.getItemAsync(ACCOUNT_KEY);
            if (raw)
                return JSON.parse(raw);
        }
        catch {
            // fallback
        }
    }
    const raw = memoryStore.get(ACCOUNT_KEY);
    return raw ? JSON.parse(raw) : null;
}
exports.getCurrentAccount = getCurrentAccount;
async function setCurrentAccount(account) {
    const store = await getSecureStore();
    if (store) {
        try {
            await store.setItemAsync(ACCOUNT_KEY, JSON.stringify(account));
        }
        catch {
            // fallback
        }
    }
    memoryStore.set(ACCOUNT_KEY, JSON.stringify(account));
}
exports.setCurrentAccount = setCurrentAccount;
exports.apiClient = new client_1.MobileApiClient(process.env.EXPO_PUBLIC_API_URL || 'http://localhost:8080/v1', getAuthToken);
const API_ORIGIN = process.env.EXPO_PUBLIC_API_ORIGIN || 'http://localhost:8080';
/**
 * Dev sign-in against the backend's mock OIDC (POST /dev/token, MOCK_OIDC=true only).
 * The backend validates the user against the carrier fixtures and mints a real signed JWT;
 * the app never chooses its own tenant or role.
 */
async function devSignIn(tenantId, actorId) {
    const res = await fetch(`${API_ORIGIN}/dev/token`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tenantId, actorId }),
    });
    if (!res.ok) {
        throw await res.json().catch(() => ({ code: 'HTTP_ERROR', title: res.statusText }));
    }
    const data = await res.json();
    await setAuthToken(data.accessToken);
    const account = {
        tenantId: data.tenantId,
        actorId: data.actorId,
        role: data.role,
        name: data.name,
        email: data.email,
    };
    await setCurrentAccount(account);
    notifyAuthChange(account);
    return account;
}
exports.devSignIn = devSignIn;
