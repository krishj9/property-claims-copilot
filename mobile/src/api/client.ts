import { MobileApiClient } from './generated/client';

const TOKEN_KEY = 'claims_copilot_auth_token';
const ACCOUNT_KEY = 'claims_copilot_current_account';
const memoryStore = new Map<string, string>();

let secureStoreModule: any = null;
async function getSecureStore() {
  if (secureStoreModule === undefined) return null;
  if (!secureStoreModule) {
    try {
      secureStoreModule = await import('expo-secure-store');
    } catch {
      secureStoreModule = null;
    }
  }
  return secureStoreModule;
}

export interface CurrentAccount {
  tenantId: string;
  actorId: string;
  role: string;
  name: string;
  email: string;
}

type AuthListener = (account: CurrentAccount | null) => void;
const authListeners = new Set<AuthListener>();

export function subscribeAuth(listener: AuthListener): () => void {
  authListeners.add(listener);
  return () => {
    authListeners.delete(listener);
  };
}

function notifyAuthChange(account: CurrentAccount | null): void {
  for (const listener of authListeners) {
    try {
      listener(account);
    } catch {
      // ignore
    }
  }
}

export async function getAuthToken(): Promise<string | null> {
  const store = await getSecureStore();
  if (store) {
    try {
      return await store.getItemAsync(TOKEN_KEY);
    } catch {
      // fallback
    }
  }
  return memoryStore.get(TOKEN_KEY) ?? null;
}

export async function setAuthToken(token: string): Promise<void> {
  const store = await getSecureStore();
  if (store) {
    try {
      await store.setItemAsync(TOKEN_KEY, token);
    } catch {
      // fallback
    }
  }
  memoryStore.set(TOKEN_KEY, token);
}

export async function clearAuthToken(): Promise<void> {
  const store = await getSecureStore();
  if (store) {
    try {
      await store.deleteItemAsync(TOKEN_KEY);
      await store.deleteItemAsync(ACCOUNT_KEY);
    } catch {
      // fallback
    }
  }
  memoryStore.delete(TOKEN_KEY);
  memoryStore.delete(ACCOUNT_KEY);
  notifyAuthChange(null);
}

export async function getCurrentAccount(): Promise<CurrentAccount | null> {
  const store = await getSecureStore();
  if (store) {
    try {
      const raw = await store.getItemAsync(ACCOUNT_KEY);
      if (raw) return JSON.parse(raw);
    } catch {
      // fallback
    }
  }
  const raw = memoryStore.get(ACCOUNT_KEY);
  return raw ? JSON.parse(raw) : null;
}

export async function setCurrentAccount(account: CurrentAccount): Promise<void> {
  const store = await getSecureStore();
  if (store) {
    try {
      await store.setItemAsync(ACCOUNT_KEY, JSON.stringify(account));
    } catch {
      // fallback
    }
  }
  memoryStore.set(ACCOUNT_KEY, JSON.stringify(account));
}

export const apiClient = new MobileApiClient(
  process.env.EXPO_PUBLIC_API_URL || 'http://localhost:8080/v1',
  getAuthToken
);

const API_ORIGIN = process.env.EXPO_PUBLIC_API_ORIGIN || 'http://localhost:8080';

/**
 * Dev sign-in against the backend's mock OIDC (POST /dev/token, MOCK_OIDC=true only).
 * The backend validates the user against the carrier fixtures and mints a real signed JWT;
 * the app never chooses its own tenant or role.
 */
export async function devSignIn(tenantId: string, actorId: string): Promise<CurrentAccount> {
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
  const account: CurrentAccount = {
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
