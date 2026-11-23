"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.useSubmitClaimMutation = exports.usePostMessageMutation = exports.useCreateSessionMutation = exports.useNotifications = exports.useClaimRequests = exports.useOutcome = exports.useClaim = exports.useClaims = exports.useSession = exports.usePolicies = exports.queryKeys = exports.MobileApiClient = void 0;
/* Auto-generated from specs/mobile.openapi.yaml - DO NOT EDIT MANUALLY */
const react_query_1 = require("@tanstack/react-query");
// Typed API Client Implementation with All 17 OpenAPI Operations
class MobileApiClient {
    baseUrl;
    getAuthToken;
    constructor(baseUrl = 'http://localhost:8080/v1', getAuthToken = async () => null) {
        this.baseUrl = baseUrl;
        this.getAuthToken = getAuthToken;
    }
    async request(path, options = {}, idempotencyKey) {
        const token = await this.getAuthToken();
        const headers = {
            'Accept': 'application/json',
            ...(options.headers || {}),
        };
        if (token) {
            headers['Authorization'] = `Bearer ${token}`;
        }
        if (idempotencyKey) {
            headers['Idempotency-Key'] = idempotencyKey;
        }
        const res = await fetch(`${this.baseUrl}${path}`, { ...options, headers });
        if (!res.ok) {
            const errorBody = await res.json().catch(() => ({
                type: 'about:blank',
                title: res.statusText,
                status: res.status,
                code: 'HTTP_ERROR',
            }));
            throw errorBody;
        }
        return res.json();
    }
    async listPolicies() {
        return this.request('/policies');
    }
    async createSession(payload, idempotencyKey) {
        return this.request('/sessions', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }, idempotencyKey);
    }
    async getSession(sessionId) {
        return this.request(`/sessions/${sessionId}`);
    }
    async postMessage(sessionId, payload, idempotencyKey) {
        return this.request(`/sessions/${sessionId}/messages`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }, idempotencyKey);
    }
    async submitClaim(payload, idempotencyKey) {
        return this.request('/claims', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }, idempotencyKey);
    }
    async listClaims(cursor, limit = 20, sessionId) {
        const params = new URLSearchParams();
        if (cursor)
            params.append('cursor', cursor);
        params.append('limit', limit.toString());
        if (sessionId)
            params.append('sessionId', sessionId);
        return this.request(`/claims?${params.toString()}`);
    }
    async getClaim(claimId) {
        return this.request(`/claims/${claimId}`);
    }
    async getOutcome(claimId) {
        return this.request(`/claims/${claimId}/outcome`);
    }
    async uploadSessionEvidence(sessionId, file, metadata, idempotencyKey) {
        const form = new FormData();
        form.append('file', file);
        form.append('metadata', JSON.stringify(metadata));
        return this.request(`/sessions/${sessionId}/evidence`, { method: 'POST', body: form }, idempotencyKey);
    }
    async getSessionEvidence(sessionId, evidenceId) {
        return this.request(`/sessions/${sessionId}/evidence/${evidenceId}`);
    }
    async uploadClaimEvidence(claimId, file, metadata, idempotencyKey) {
        const form = new FormData();
        form.append('file', file);
        form.append('metadata', JSON.stringify(metadata));
        return this.request(`/claims/${claimId}/evidence`, { method: 'POST', body: form }, idempotencyKey);
    }
    async getClaimEvidence(claimId, evidenceId) {
        return this.request(`/claims/${claimId}/evidence/${evidenceId}`);
    }
    async listClaimRequests(claimId) {
        return this.request(`/claims/${claimId}/requests`);
    }
    async fulfillClaimRequest(claimId, requestId, payload, idempotencyKey) {
        return this.request(`/claims/${claimId}/requests/${requestId}/fulfill`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }, idempotencyKey);
    }
    async registerDevice(installationId, payload, idempotencyKey) {
        return this.request(`/devices/${installationId}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        }, idempotencyKey);
    }
    async listNotifications() {
        return this.request('/notifications');
    }
    async markNotificationRead(notificationId, idempotencyKey) {
        return this.request(`/notifications/${notificationId}/read`, {
            method: 'PUT',
        }, idempotencyKey);
    }
}
exports.MobileApiClient = MobileApiClient;
// Canonical TanStack Query Keys
exports.queryKeys = {
    policies: ['policies'],
    session: (sessionId) => ['session', sessionId],
    claims: (actorId) => ['claims', actorId],
    claim: (claimId) => ['claim', claimId],
    outcome: (claimId) => ['outcome', claimId],
    requests: (claimId) => ['requests', claimId],
    notifications: ['notifications'],
};
// Generated TanStack Query Hooks
function usePolicies(client, options) {
    return (0, react_query_1.useQuery)({
        queryKey: exports.queryKeys.policies,
        queryFn: () => client.listPolicies(),
        ...options,
    });
}
exports.usePolicies = usePolicies;
function useSession(client, sessionId, options) {
    return (0, react_query_1.useQuery)({
        queryKey: exports.queryKeys.session(sessionId),
        queryFn: () => client.getSession(sessionId),
        enabled: !!sessionId,
        ...options,
    });
}
exports.useSession = useSession;
function useClaims(client, actorId, cursor, limit, options) {
    return (0, react_query_1.useQuery)({
        queryKey: exports.queryKeys.claims(actorId),
        queryFn: () => client.listClaims(cursor, limit),
        ...options,
    });
}
exports.useClaims = useClaims;
function useClaim(client, claimId, options) {
    return (0, react_query_1.useQuery)({
        queryKey: exports.queryKeys.claim(claimId),
        queryFn: () => client.getClaim(claimId),
        enabled: !!claimId,
        ...options,
    });
}
exports.useClaim = useClaim;
function useOutcome(client, claimId, options) {
    return (0, react_query_1.useQuery)({
        queryKey: exports.queryKeys.outcome(claimId),
        queryFn: () => client.getOutcome(claimId),
        enabled: !!claimId,
        ...options,
    });
}
exports.useOutcome = useOutcome;
function useClaimRequests(client, claimId, options) {
    return (0, react_query_1.useQuery)({
        queryKey: exports.queryKeys.requests(claimId),
        queryFn: () => client.listClaimRequests(claimId),
        enabled: !!claimId,
        ...options,
    });
}
exports.useClaimRequests = useClaimRequests;
function useNotifications(client, options) {
    return (0, react_query_1.useQuery)({
        queryKey: exports.queryKeys.notifications,
        queryFn: () => client.listNotifications(),
        ...options,
    });
}
exports.useNotifications = useNotifications;
function useCreateSessionMutation(client, options) {
    return (0, react_query_1.useMutation)({
        mutationFn: ({ payload, idempotencyKey }) => client.createSession(payload, idempotencyKey),
        ...options,
    });
}
exports.useCreateSessionMutation = useCreateSessionMutation;
function usePostMessageMutation(client, options) {
    return (0, react_query_1.useMutation)({
        mutationFn: ({ sessionId, payload, idempotencyKey }) => client.postMessage(sessionId, payload, idempotencyKey),
        ...options,
    });
}
exports.usePostMessageMutation = usePostMessageMutation;
function useSubmitClaimMutation(client, options) {
    return (0, react_query_1.useMutation)({
        mutationFn: ({ payload, idempotencyKey }) => client.submitClaim(payload, idempotencyKey),
        ...options,
    });
}
exports.useSubmitClaimMutation = useSubmitClaimMutation;
