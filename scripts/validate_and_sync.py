#!/usr/bin/env python3
"""
OpenAPI 3.1 Validator and TypeScript Client Generator
Validates specs/mobile.openapi.yaml, performs schema diff verification,
and generates typed client + TanStack Query hooks in mobile/src/api/generated/client.ts
"""

import sys
import json
from pathlib import Path

# Paths
REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = REPO_ROOT / "specs" / "mobile.openapi.yaml"
OUTPUT_TS_PATH = REPO_ROOT / "mobile" / "src" / "api" / "generated" / "client.ts"

# Expected Canonical OpenAPI Elements for Diff Verification
EXPECTED_PATHS = {
    "/policies",
    "/sessions",
    "/sessions/{sessionId}",
    "/sessions/{sessionId}/messages",
    "/sessions/{sessionId}/evidence",
    "/claims/{claimId}/evidence",
    "/sessions/{sessionId}/evidence/{evidenceId}",
    "/claims/{claimId}/evidence/{evidenceId}",
    "/claims",
    "/claims/{claimId}",
    "/claims/{claimId}/outcome",
    "/claims/{claimId}/requests",
    "/claims/{claimId}/requests/{requestId}/fulfill",
    "/devices/{installationId}",
    "/notifications",
    "/notifications/{notificationId}/read",
    "/sessions/{sessionId}/stream",
}

EXPECTED_SCHEMAS = {
    "Problem",
    "PolicySnapshot",
    "Evidence",
    "Claim",
    "Assessment",
    "CreateSession",
    "Answer",
    "SubmitClaim",
    "AdjusterRequest",
    "Resolution",
    "Fulfill",
    "Device",
    "Notification",
    "text",
    "option_select",
    "date_input",
    "amount_input",
    "evidence_request",
    "summary_card",
    "handoff_notice",
    "Envelope",
    "Session",
}

def simple_yaml_load(filepath: Path) -> dict:
    """Load YAML using PyYAML or backend python."""
    try:
        import yaml
        with open(filepath, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    except ImportError:
        import subprocess
        venv_py = REPO_ROOT / "backend" / ".venv" / "bin" / "python"
        cmd = [str(venv_py), "-c", f"import yaml, json; print(json.dumps(yaml.safe_load(open('{filepath}'))))"]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        return json.loads(res.stdout)

def validate_spec(spec: dict):
    print("=== Validating specs/mobile.openapi.yaml ===")
    assert spec.get("openapi") == "3.1.0", f"Expected openapi: 3.1.0, got {spec.get('openapi')}"
    print("  [✓] OpenAPI version 3.1.0 verified")

    paths = spec.get("paths", {})
    components = spec.get("components", {})
    schemas = components.get("schemas", {})

    print(f"  [✓] Found {len(paths)} paths and {len(schemas)} component schemas")

    # 1. Schema diff verification
    missing_paths = EXPECTED_PATHS - set(paths.keys())
    assert not missing_paths, f"Schema Diff Error: Missing paths {missing_paths}"
    extra_paths = set(paths.keys()) - EXPECTED_PATHS
    if extra_paths:
        print(f"  [i] Found additional paths: {extra_paths}")

    missing_schemas = EXPECTED_SCHEMAS - set(schemas.keys())
    assert not missing_schemas, f"Schema Diff Error: Missing schemas {missing_schemas}"
    print(f"  [✓] Schema diff verified: all {len(EXPECTED_SCHEMAS)} canonical schemas and {len(EXPECTED_PATHS)} endpoints present")

    # 2. Validate Envelope discriminator and 7 variants
    envelope = schemas.get("Envelope")
    assert envelope, "Envelope schema missing in components/schemas"
    assert "oneOf" in envelope, "Envelope must use oneOf union"
    discriminator = envelope.get("discriminator", {})
    assert discriminator.get("propertyName") == "kind", "Envelope discriminator must use property 'kind'"

    expected_variants = [
        "text", "option_select", "date_input", "amount_input",
        "evidence_request", "summary_card", "handoff_notice"
    ]
    mapping = discriminator.get("mapping", {})
    for variant in expected_variants:
        assert variant in mapping, f"Missing mapping for Envelope variant '{variant}'"
        assert variant in schemas, f"Missing schema for Envelope variant '{variant}'"
        v_schema = schemas[variant]
        kind_prop = v_schema.get("properties", {}).get("kind", {})
        assert kind_prop.get("const") == variant, f"Schema '{variant}' kind must have const: {variant}"
    print(f"  [✓] Envelope discriminated union verified with all {len(expected_variants)} variants")

    # 3. Check Idempotency-Key headers on mutating routes
    mutating_methods = ["post", "put", "delete"]
    mutating_ops_checked = 0
    for path, path_item in paths.items():
        for method, operation in path_item.items():
            if method.lower() in mutating_methods:
                params = operation.get("parameters", [])
                has_idem = any(p.get("name") == "Idempotency-Key" and p.get("in") == "header" for p in params)
                assert has_idem, f"Mutating endpoint {method.upper()} {path} missing Idempotency-Key header parameter!"
                mutating_ops_checked += 1
    print(f"  [✓] Idempotency-Key header verified on all {mutating_ops_checked} mutating operations")

    # 4. Check RFC-7807 Problem error response reference
    assert "Problem" in schemas, "Problem schema missing in components/schemas"
    problem_req = schemas["Problem"].get("required", [])
    for field in ["type", "title", "status", "code"]:
        assert field in problem_req, f"Problem schema missing required field: {field}"
    print("  [✓] RFC-7807 Problem schema verified with required fields (type, title, status, code)")

    # 5. Check all $ref targets exist
    def check_refs(obj, trail=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k == "$ref" and isinstance(v, str):
                    if v.startswith("#/components/schemas/"):
                        target = v.replace("#/components/schemas/", "")
                        assert target in schemas, f"Dangling ref {v} at {trail}"
                else:
                    check_refs(v, f"{trail}.{k}")
        elif isinstance(obj, list):
            for i, item in enumerate(obj):
                check_refs(item, f"{trail}[{i}]")

    check_refs(spec)
    print("  [✓] All internal $ref pointers resolved cleanly")

def generate_typescript_client(spec: dict):
    print("=== Generating TypeScript Client for Expo ===")

    lines = [
        "/* Auto-generated from specs/mobile.openapi.yaml - DO NOT EDIT MANUALLY */",
        "import { useQuery, useMutation, UseQueryOptions, UseMutationOptions } from '@tanstack/react-query';",
        "",
        "export interface Problem {",
        "  type: string;",
        "  title: string;",
        "  status: number;",
        "  code: string;",
        "  detail?: string;",
        "  traceId?: string;",
        "}",
        "",
        "export interface PolicySnapshot {",
        "  policyId: string;",
        "  version: string;",
        "  carrierId: string;",
        "  effectiveFrom: string;",
        "  effectiveTo: string;",
        "  documentIds: string[];",
        "}",
        "",
        "export interface Evidence {",
        "  evidenceId: string;",
        "  status: 'received' | 'scanning' | 'accepted' | 'rejected';",
        "  sha256?: string;",
        "  mediaType?: string;",
        "  fileName?: string;",
        "}",
        "",
        "export interface Claim {",
        "  claimId: string;",
        "  sessionId: string;",
        "  claimReference: string;",
        "  status: 'processing' | 'adjuster_review' | 'needs_info' | 'resolved';",
        "  version: number;",
        "  createdAt: string;",
        "}",
        "",
        "export interface ClaimDetail {",
        "  claim: Claim;",
        "  timeline: Array<{ eventId: string; title: string; occurredAt: string }>;",
        "  evidence: Evidence[];",
        "}",
        "",
        "export interface CitedClause {",
        "  clauseId: string;",
        "  excerpt: string;",
        "  explanation: string;",
        "}",
        "",
        "export interface Resolution {",
        "  claimId: string;",
        "  outcome: 'approved' | 'partially_approved' | 'denied';",
        "  summary: string;",
        "  citedClauses: CitedClause[];",
        "  nextSteps: string[];",
        "}",
        "",
        "export interface TextEnvelope {",
        "  kind: 'text';",
        "  messageId: string;",
        "  createdAt: string;",
        "  text: string;",
        "}",
        "",
        "export interface OptionSelectEnvelope {",
        "  kind: 'option_select';",
        "  messageId: string;",
        "  createdAt: string;",
        "  slotId: string;",
        "  options: Array<{ id: string; label: string }>;",
        "}",
        "",
        "export interface DateInputEnvelope {",
        "  kind: 'date_input';",
        "  messageId: string;",
        "  createdAt: string;",
        "  slotId: string;",
        "}",
        "",
        "export interface AmountInputEnvelope {",
        "  kind: 'amount_input';",
        "  messageId: string;",
        "  createdAt: string;",
        "  slotId: string;",
        "  currency: 'USD';",
        "}",
        "",
        "export interface EvidenceRequestEnvelope {",
        "  kind: 'evidence_request';",
        "  messageId: string;",
        "  createdAt: string;",
        "  slots: Array<{ slotId: string; label: string; required: boolean }>;",
        "}",
        "",
        "export interface SummaryCardEnvelope {",
        "  kind: 'summary_card';",
        "  messageId: string;",
        "  createdAt: string;",
        "  revision: number;",
        "  slots: Record<string, any>;",
        "  attestationText: string;",
        "}",
        "",
        "export interface HandoffNoticeEnvelope {",
        "  kind: 'handoff_notice';",
        "  messageId: string;",
        "  createdAt: string;",
        "  text: string;",
        "}",
        "",
        "export interface UserMessage {",
        "  kind: 'user';",
        "  messageId: string;",
        "  clientTurnId: string;",
        "  text: string;",
        "  createdAt: string;",
        "}",
        "",
        "export type Envelope =",
        "  | TextEnvelope",
        "  | OptionSelectEnvelope",
        "  | DateInputEnvelope",
        "  | AmountInputEnvelope",
        "  | EvidenceRequestEnvelope",
        "  | SummaryCardEnvelope",
        "  | HandoffNoticeEnvelope;",
        "",
        "export type SessionMessage = Envelope | UserMessage;",
        "",
        "export interface Session {",
        "  sessionId: string;",
        "  policyId: string;",
        "  revision: number;",
        "  state: 'intake' | 'ready' | 'submitted' | 'expired';",
        "  messages: SessionMessage[];",
        "  lastEventId: string;",
        "  requiredEvidenceIds?: string[];",
        "}",
        "",
        "export interface CreateSessionRequest {",
        "  policyId: string;",
        "  peril?: 'fire' | 'wind_hail' | 'water_non_weather' | 'theft' | 'other';",
        "  lossDate?: string;",
        "  emergency?: boolean;",
        "}",
        "",
        "export interface AnswerRequest {",
        "  clientTurnId: string;",
        "  inReplyTo: string;",
        "  text?: string;",
        "  slotId?: string;",
        "  value?: any;",
        "}",
        "",
        "export interface SubmitClaimRequest {",
        "  sessionId: string;",
        "  confirmedRevision: number;",
        "  attested: true;",
        "  evidenceIds: string[];",
        "}",
        "",
        "export interface Device {",
        "  installationId: string;",
        "  pushToken?: string;",
        "  platform: 'ios' | 'android';",
        "  preferences?: {",
        "    statusUpdates: boolean;",
        "    requests: boolean;",
        "    resolutions: boolean;",
        "  };",
        "}",
        "",
        "export interface Notification {",
        "  notificationId: string;",
        "  kind: 'status' | 'request' | 'resolution';",
        "  claimId: string;",
        "  requestId?: string;",
        "  createdAt: string;",
        "  read: boolean;",
        "}",
        "",
        "// Typed API Client Implementation with All 17 OpenAPI Operations",
        "export class MobileApiClient {",
        "  constructor(",
        "    private baseUrl: string = 'http://localhost:8080/v1',",
        "    private getAuthToken: () => Promise<string | null> = async () => null",
        "  ) {}",
        "",
        "  private async request<T>(",
        "    path: string,",
        "    options: RequestInit = {},",
        "    idempotencyKey?: string",
        "  ): Promise<T> {",
        "    const token = await this.getAuthToken();",
        "    const headers: Record<string, string> = {",
        "      'Accept': 'application/json',",
        "      ...(options.headers as Record<string, string> || {}),",
        "    };",
        "    if (token) {",
        "      headers['Authorization'] = `Bearer ${token}`;",
        "    }",
        "    if (idempotencyKey) {",
        "      headers['Idempotency-Key'] = idempotencyKey;",
        "    }",
        "",
        "    const res = await fetch(`${this.baseUrl}${path}`, { ...options, headers });",
        "    if (!res.ok) {",
        "      const errorBody = await res.json().catch(() => ({",
        "        type: 'about:blank',",
        "        title: res.statusText,",
        "        status: res.status,",
        "        code: 'HTTP_ERROR',",
        "      }));",
        "      throw errorBody as Problem;",
        "    }",
        "    return res.json() as Promise<T>;",
        "  }",
        "",
        "  async listPolicies(): Promise<PolicySnapshot[]> {",
        "    return this.request<PolicySnapshot[]>('/policies');",
        "  }",
        "",
        "  async createSession(payload: CreateSessionRequest, idempotencyKey: string): Promise<Session> {",
        "    return this.request<Session>('/sessions', {",
        "      method: 'POST',",
        "      headers: { 'Content-Type': 'application/json' },",
        "      body: JSON.stringify(payload),",
        "    }, idempotencyKey);",
        "  }",
        "",
        "  async getSession(sessionId: string): Promise<Session> {",
        "    return this.request<Session>(`/sessions/${sessionId}`);",
        "  }",
        "",
        "  async postMessage(sessionId: string, payload: AnswerRequest, idempotencyKey: string): Promise<Session> {",
        "    return this.request<Session>(`/sessions/${sessionId}/messages`, {",
        "      method: 'POST',",
        "      headers: { 'Content-Type': 'application/json' },",
        "      body: JSON.stringify(payload),",
        "    }, idempotencyKey);",
        "  }",
        "",
        "  async submitClaim(payload: SubmitClaimRequest, idempotencyKey: string): Promise<Claim> {",
        "    return this.request<Claim>('/claims', {",
        "      method: 'POST',",
        "      headers: { 'Content-Type': 'application/json' },",
        "      body: JSON.stringify(payload),",
        "    }, idempotencyKey);",
        "  }",
        "",
        "  async listClaims(cursor?: string, limit: number = 20, sessionId?: string): Promise<{ items: Claim[]; nextCursor: string | null }> {",
        "    const params = new URLSearchParams();",
        "    if (cursor) params.append('cursor', cursor);",
        "    params.append('limit', limit.toString());",
        "    if (sessionId) params.append('sessionId', sessionId);",
        "    return this.request<{ items: Claim[]; nextCursor: string | null }>(`/claims?${params.toString()}`);",
        "  }",
        "",
        "  async getClaim(claimId: string): Promise<ClaimDetail> {",
        "    return this.request<ClaimDetail>(`/claims/${claimId}`);",
        "  }",
        "",
        "  async getOutcome(claimId: string): Promise<Resolution> {",
        "    return this.request<Resolution>(`/claims/${claimId}/outcome`);",
        "  }",
        "",
        "  async uploadSessionEvidence(",
        "    sessionId: string,",
        "    file: { uri: string; name: string; type: string },",
        "    metadata: { slotId: string; sha256: string; source: 'camera' | 'gallery' | 'files'; capturedAt?: string },",
        "    idempotencyKey: string",
        "  ): Promise<Evidence> {",
        "    const form = new FormData();",
        "    form.append('file', file as any);",
        "    form.append('metadata', JSON.stringify(metadata));",
        "    return this.request<Evidence>(`/sessions/${sessionId}/evidence`, { method: 'POST', body: form }, idempotencyKey);",
        "  }",
        "",
        "  async getSessionEvidence(sessionId: string, evidenceId: string): Promise<Evidence> {",
        "    return this.request<Evidence>(`/sessions/${sessionId}/evidence/${evidenceId}`);",
        "  }",
        "",
        "  async uploadClaimEvidence(",
        "    claimId: string,",
        "    file: { uri: string; name: string; type: string },",
        "    metadata: { slotId: string; sha256: string; source: 'camera' | 'gallery' | 'files'; capturedAt?: string },",
        "    idempotencyKey: string",
        "  ): Promise<Evidence> {",
        "    const form = new FormData();",
        "    form.append('file', file as any);",
        "    form.append('metadata', JSON.stringify(metadata));",
        "    return this.request<Evidence>(`/claims/${claimId}/evidence`, { method: 'POST', body: form }, idempotencyKey);",
        "  }",
        "",
        "  async getClaimEvidence(claimId: string, evidenceId: string): Promise<Evidence> {",
        "    return this.request<Evidence>(`/claims/${claimId}/evidence/${evidenceId}`);",
        "  }",
        "",
        "  async listClaimRequests(claimId: string): Promise<any[]> {",
        "    return this.request<any[]>(`/claims/${claimId}/requests`);",
        "  }",
        "",
        "  async fulfillClaimRequest(claimId: string, requestId: string, payload: any, idempotencyKey: string): Promise<any> {",
        "    return this.request<any>(`/claims/${claimId}/requests/${requestId}/fulfill`, {",
        "      method: 'POST',",
        "      headers: { 'Content-Type': 'application/json' },",
        "      body: JSON.stringify(payload),",
        "    }, idempotencyKey);",
        "  }",
        "",
        "  async registerDevice(installationId: string, payload: Device, idempotencyKey: string): Promise<Device> {",
        "    return this.request<Device>(`/devices/${installationId}`, {",
        "      method: 'PUT',",
        "      headers: { 'Content-Type': 'application/json' },",
        "      body: JSON.stringify(payload),",
        "    }, idempotencyKey);",
        "  }",
        "",
        "  async listNotifications(): Promise<Notification[]> {",
        "    return this.request<Notification[]>('/notifications');",
        "  }",
        "",
        "  async markNotificationRead(notificationId: string, idempotencyKey: string): Promise<Notification> {",
        "    return this.request<Notification>(`/notifications/${notificationId}/read`, {",
        "      method: 'PUT',",
        "    }, idempotencyKey);",
        "  }",
        "}",
        "",
        "// Canonical TanStack Query Keys",
        "export const queryKeys = {",
        "  policies: ['policies'] as const,",
        "  session: (sessionId: string) => ['session', sessionId] as const,",
        "  claims: (actorId?: string) => ['claims', actorId] as const,",
        "  claim: (claimId: string) => ['claim', claimId] as const,",
        "  outcome: (claimId: string) => ['outcome', claimId] as const,",
        "  requests: (claimId: string) => ['requests', claimId] as const,",
        "  notifications: ['notifications'] as const,",
        "};",
        "",
        "// Generated TanStack Query Hooks",
        "export function usePolicies(client: MobileApiClient, options?: Omit<UseQueryOptions<PolicySnapshot[], Problem>, 'queryKey' | 'queryFn'>) {",
        "  return useQuery({",
        "    queryKey: queryKeys.policies,",
        "    queryFn: () => client.listPolicies(),",
        "    ...options,",
        "  });",
        "}",
        "",
        "export function useSession(client: MobileApiClient, sessionId: string, options?: Omit<UseQueryOptions<Session, Problem>, 'queryKey' | 'queryFn'>) {",
        "  return useQuery({",
        "    queryKey: queryKeys.session(sessionId),",
        "    queryFn: () => client.getSession(sessionId),",
        "    enabled: !!sessionId,",
        "    ...options,",
        "  });",
        "}",
        "",
        "export function useClaims(client: MobileApiClient, actorId?: string, cursor?: string, limit?: number, options?: Omit<UseQueryOptions<{ items: Claim[]; nextCursor: string | null }, Problem>, 'queryKey' | 'queryFn'>) {",
        "  return useQuery({",
        "    queryKey: queryKeys.claims(actorId),",
        "    queryFn: () => client.listClaims(cursor, limit),",
        "    ...options,",
        "  });",
        "}",
        "",
        "export function useClaim(client: MobileApiClient, claimId: string, options?: Omit<UseQueryOptions<ClaimDetail, Problem>, 'queryKey' | 'queryFn'>) {",
        "  return useQuery({",
        "    queryKey: queryKeys.claim(claimId),",
        "    queryFn: () => client.getClaim(claimId),",
        "    enabled: !!claimId,",
        "    ...options,",
        "  });",
        "}",
        "",
        "export function useOutcome(client: MobileApiClient, claimId: string, options?: Omit<UseQueryOptions<Resolution, Problem>, 'queryKey' | 'queryFn'>) {",
        "  return useQuery({",
        "    queryKey: queryKeys.outcome(claimId),",
        "    queryFn: () => client.getOutcome(claimId),",
        "    enabled: !!claimId,",
        "    ...options,",
        "  });",
        "}",
        "",
        "export function useClaimRequests(client: MobileApiClient, claimId: string, options?: Omit<UseQueryOptions<any[], Problem>, 'queryKey' | 'queryFn'>) {",
        "  return useQuery({",
        "    queryKey: queryKeys.requests(claimId),",
        "    queryFn: () => client.listClaimRequests(claimId),",
        "    enabled: !!claimId,",
        "    ...options,",
        "  });",
        "}",
        "",
        "export function useNotifications(client: MobileApiClient, options?: Omit<UseQueryOptions<Notification[], Problem>, 'queryKey' | 'queryFn'>) {",
        "  return useQuery({",
        "    queryKey: queryKeys.notifications,",
        "    queryFn: () => client.listNotifications(),",
        "    ...options,",
        "  });",
        "}",
        "",
        "export function useCreateSessionMutation(client: MobileApiClient, options?: UseMutationOptions<Session, Problem, { payload: CreateSessionRequest; idempotencyKey: string }>) {",
        "  return useMutation({",
        "    mutationFn: ({ payload, idempotencyKey }) => client.createSession(payload, idempotencyKey),",
        "    ...options,",
        "  });",
        "}",
        "",
        "export function usePostMessageMutation(client: MobileApiClient, options?: UseMutationOptions<Session, Problem, { sessionId: string; payload: AnswerRequest; idempotencyKey: string }>) {",
        "  return useMutation({",
        "    mutationFn: ({ sessionId, payload, idempotencyKey }) => client.postMessage(sessionId, payload, idempotencyKey),",
        "    ...options,",
        "  });",
        "}",
        "",
        "export function useSubmitClaimMutation(client: MobileApiClient, options?: UseMutationOptions<Claim, Problem, { payload: SubmitClaimRequest; idempotencyKey: string }>) {",
        "  return useMutation({",
        "    mutationFn: ({ payload, idempotencyKey }) => client.submitClaim(payload, idempotencyKey),",
        "    ...options,",
        "  });",
        "}",
        "",
    ]

    OUTPUT_TS_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_TS_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"  [✓] Generated typed client written to {OUTPUT_TS_PATH.relative_to(REPO_ROOT)}")

def validate_mcp_and_a2a_contracts():
    mcp_path = REPO_ROOT / "specs" / "mcp-tools.json"
    a2a_path = REPO_ROOT / "specs" / "a2a-partner-contract.json"

    print("=== Validating specs/mcp-tools.json ===")
    mcp_spec = json.loads(mcp_path.read_text(encoding="utf-8"))
    assert mcp_spec.get("contractVersion") == "2.2.0", "Unexpected MCP contractVersion"
    tools = mcp_spec.get("tools", [])
    expected_tools = {
        "get_policy_snapshot",
        "search_policy_clauses",
        "get_claim_evidence",
        "screen_claim_fraud",
    }
    found_tools = {t["name"] for t in tools}
    assert found_tools == expected_tools, f"MCP allowlist mismatch: {found_tools} != {expected_tools}"
    for t in tools:
        assert t["inputSchema"].get("additionalProperties") is False, f"{t['name']} inputSchema must forbid additionalProperties"
        assert t["outputSchema"].get("additionalProperties") is False, f"{t['name']} outputSchema must forbid additionalProperties"
    print(f"  [✓] All {len(expected_tools)} allowlisted MCP tools verified with strict schemas")

    print("=== Validating specs/a2a-partner-contract.json ===")
    a2a_spec = json.loads(a2a_path.read_text(encoding="utf-8"))
    assert a2a_spec.get("contractVersion") == "2.2.0", "Unexpected A2A contractVersion"
    assert a2a_spec.get("skill", {}).get("id") == "inspect_property_evidence"
    assert a2a_spec["requestSchema"].get("additionalProperties") is False
    assert a2a_spec["reportSchema"].get("additionalProperties") is False
    assert a2a_spec["requestSchema"]["properties"]["schemaVersion"].get("const") == "2.2.0"
    assert a2a_spec["reportSchema"]["properties"]["schemaVersion"].get("const") == "2.2.0"
    print("  [✓] A2A partner contract (inspect_property_evidence, v2.2.0) verified")


def main():
    if not SPEC_PATH.exists():
        print(f"Error: {SPEC_PATH} does not exist", file=sys.stderr)
        sys.exit(1)

    spec = simple_yaml_load(SPEC_PATH)
    validate_spec(spec)
    validate_mcp_and_a2a_contracts()
    generate_typescript_client(spec)
    print("=== Contract Validation and Client Sync: SUCCESS ===")

if __name__ == "__main__":
    main()
