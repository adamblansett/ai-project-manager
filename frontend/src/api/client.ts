import type {
  AuditLogEntry,
  AuditVerifyResult,
  DashboardSummary,
  DeliveryForecast,
  DependencyEdge,
  DependencyRisk,
  HealthStatus,
  StakeholderDigest,
  WorkItem,
} from '../types/pmo';

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  });
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const errBody = (await response.json()) as { detail?: string };
      if (errBody.detail) detail = errBody.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const pmApi = {
  getHealth: () => requestJson<HealthStatus>('/api/v1/health'),
  getSummary: () => requestJson<DashboardSummary>('/api/v1/dashboard/summary'),
  listBacklog: () => requestJson<WorkItem[]>('/api/v1/backlog'),
  lintWorkItem: (payload: {
    issue_key: string;
    title: string;
    team_name: string;
    assignee: string;
    story_points: number;
    acceptance_criteria: string;
    stale_days: number;
  }) =>
    requestJson<WorkItem>('/api/v1/backlog/lint', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listDependencies: () => requestJson<DependencyEdge[]>('/api/v1/dependencies'),
  getDependencyRisks: () => requestJson<DependencyRisk>('/api/v1/dependencies/risks'),
  listForecasts: () => requestJson<DeliveryForecast[]>('/api/v1/forecasting/forecasts'),
  runForecast: (payload: { initiative_name: string; remaining_points: number }) =>
    requestJson<DeliveryForecast>('/api/v1/forecasting/run', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listDigests: () => requestJson<StakeholderDigest[]>('/api/v1/digests'),
  approveDigest: (id: string, approved_by: string) =>
    requestJson<StakeholderDigest>(`/api/v1/digests/${id}/approve`, {
      method: 'POST',
      body: JSON.stringify({ approved_by }),
    }),
  publishDigest: (id: string) =>
    requestJson<StakeholderDigest>(`/api/v1/digests/${id}/publish`, { method: 'POST' }),
  listAuditLogs: () => requestJson<AuditLogEntry[]>('/api/v1/audit'),
  verifyAudit: () => requestJson<AuditVerifyResult>('/api/v1/audit/verify'),
};
