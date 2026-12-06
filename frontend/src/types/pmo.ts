export interface HealthStatus {
  status: string;
  service: string;
  app_name: string;
  version: string;
  environment: string;
  llm_provider: string;
}

export interface DashboardSummary {
  total_work_items: number;
  flagged_backlog_items: number;
  blocked_dependencies: number;
  active_forecasts: number;
  pending_hitl_digests: number;
  published_digests: number;
}

export interface WorkItem {
  id: string;
  issue_key: string;
  title: string;
  team_name: string;
  assignee: string | null;
  story_points: number;
  acceptance_criteria: string;
  hygiene_status: string;
  hygiene_findings: string;
  stale_days: number;
}

export interface DependencyEdge {
  id: string;
  upstream_key: string;
  downstream_key: string;
  owner_team: string;
  risk_level: string;
  notes: string;
  status: string;
}

export interface DependencyRisk {
  total_edges: number;
  blocked_edges: number;
  has_cycle: boolean;
  cycles: string[][];
  critical_blockers: string[];
}

export interface DeliveryForecast {
  id: string;
  initiative_name: string;
  remaining_points: number;
  p50_sprints: number;
  p85_sprints: number;
  p95_sprints: number;
  confidence_notes: string;
}

export interface StakeholderDigest {
  id: string;
  week_label: string;
  rag_status: string;
  summary_markdown: string;
  status: string;
  approved_by: string | null;
}

export interface AuditLogEntry {
  id: string;
  sequence_num: number;
  actor: string;
  action: string;
  summary: string;
}

export interface AuditVerifyResult {
  valid: boolean;
  total_entries: number;
}
