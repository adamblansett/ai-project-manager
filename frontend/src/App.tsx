import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  FileText,
  GitBranch,
  LayoutDashboard,
  ListChecks,
  ShieldCheck,
  TrendingUp,
} from 'lucide-react';
import { pmApi } from './api/client';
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
} from './types/pmo';

type TabId = 'overview' | 'backlog' | 'dependencies' | 'forecasting' | 'digests' | 'audit';

const TABS: Array<{ id: TabId; label: string; icon: typeof LayoutDashboard }> = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'backlog', label: 'Backlog Hygiene', icon: ListChecks },
  { id: 'dependencies', label: 'Dependencies', icon: GitBranch },
  { id: 'forecasting', label: 'Forecasting', icon: TrendingUp },
  { id: 'digests', label: 'Digests & HITL', icon: FileText },
  { id: 'audit', label: 'Audit Trail', icon: ShieldCheck },
];

export default function App() {
  const [activeTab, setActiveTab] = useState<TabId>('overview');
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [offline, setOffline] = useState(false);
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [workItems, setWorkItems] = useState<WorkItem[]>([]);
  const [deps, setDeps] = useState<DependencyEdge[]>([]);
  const [depRisk, setDepRisk] = useState<DependencyRisk | null>(null);
  const [forecasts, setForecasts] = useState<DeliveryForecast[]>([]);
  const [digests, setDigests] = useState<StakeholderDigest[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogEntry[]>([]);
  const [auditVerify, setAuditVerify] = useState<AuditVerifyResult | null>(null);
  const [issueKey, setIssueKey] = useState('PLAT-188');
  const [titleInput, setTitleInput] = useState('Implement audit export endpoint');
  const [approverInput, setApproverInput] = useState('Principal PM');
  const [banner, setBanner] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [sRes, bRes, dRes, rRes, fRes, digRes, aRes] = await Promise.all([
        pmApi.getSummary(),
        pmApi.listBacklog(),
        pmApi.listDependencies(),
        pmApi.getDependencyRisks(),
        pmApi.listForecasts(),
        pmApi.listDigests(),
        pmApi.listAuditLogs(),
      ]);
      setSummary(sRes);
      setWorkItems(bRes);
      setDeps(dRes);
      setDepRisk(rRes);
      setForecasts(fRes);
      setDigests(digRes);
      setAuditLogs(aRes);
    } catch {
      // handled cleanly in UI
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function boot() {
      try {
        const h = await pmApi.getHealth();
        if (!cancelled) {
          setHealth(h);
          setOffline(false);
          await refreshAll();
        }
      } catch {
        if (!cancelled) setOffline(true);
      }
    }
    void boot();
    return () => {
      cancelled = true;
    };
  }, [refreshAll]);

  async function handleLintStory(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setBanner(null);
    try {
      const res = await pmApi.lintWorkItem({
        issue_key: issueKey,
        title: titleInput,
        team_name: 'Core Platform',
        assignee: 'Jordan Lee',
        story_points: 5,
        acceptance_criteria: 'Returns downloadable CSV and logs audit event.',
        stale_days: 0,
      });
      setBanner(`Linted ${res.issue_key}: ${res.hygiene_status}`);
      await refreshAll();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Backlog lint failed');
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-indigo-600">
              Phase 3 — Self-Hosted Program Management Workbench
            </p>
            <h1 className="mt-0.5 text-2xl font-bold tracking-tight">
              AI Project & Program Manager
            </h1>
          </div>
          <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3.5 py-1.5 text-xs font-medium">
            <Activity
              className={`h-3.5 w-3.5 ${
                health?.status === 'ok'
                  ? 'text-emerald-600'
                  : offline
                  ? 'text-amber-600'
                  : 'text-slate-400'
              }`}
            />
            <span>
              {health?.status === 'ok'
                ? `API Healthy (${health.llm_provider})`
                : offline
                ? 'Offline Preview'
                : 'Connecting...'}
            </span>
          </div>
        </div>
        <nav className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-6">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-medium ${
                  activeTab === tab.id
                    ? 'border-indigo-600 text-indigo-700'
                    : 'border-transparent text-slate-600 hover:text-slate-900'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {tab.label}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="mx-auto max-w-6xl space-y-6 px-6 py-6">
        {banner && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-xs text-emerald-900">
            {banner}
          </div>
        )}
        {errorMsg && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs text-rose-900">
            {errorMsg}
          </div>
        )}

        {activeTab === 'overview' && (
          <section className="grid gap-4 sm:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Tracked Work Items</p>
              <p className="mt-1 text-2xl font-bold">{summary?.total_work_items ?? 0}</p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Flagged Hygiene</p>
              <p className="mt-1 text-2xl font-bold text-amber-600">
                {summary?.flagged_backlog_items ?? 0}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Blocked Dependencies</p>
              <p className="mt-1 text-2xl font-bold text-rose-600">
                {summary?.blocked_dependencies ?? 0}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <p className="text-xs text-slate-500">Pending HITL Digests</p>
              <p className="mt-1 text-2xl font-bold text-indigo-600">
                {summary?.pending_hitl_digests ?? 0}
              </p>
            </div>
          </section>
        )}

        {activeTab === 'backlog' && (
          <section className="space-y-4">
            <form
              onSubmit={(e) => void handleLintStory(e)}
              className="grid gap-2 rounded-xl border border-slate-200 bg-white p-4 sm:grid-cols-3 text-xs"
            >
              <input
                aria-label="Issue key"
                value={issueKey}
                onChange={(e) => setIssueKey(e.target.value)}
                className="rounded border border-slate-300 px-3 py-1.5"
              />
              <input
                aria-label="Work item title"
                value={titleInput}
                onChange={(e) => setTitleInput(e.target.value)}
                className="rounded border border-slate-300 px-3 py-1.5 sm:col-span-2"
              />
              <button
                type="submit"
                className="rounded bg-indigo-600 px-3 py-1.5 font-medium text-white"
              >
                Lint Backlog Item
              </button>
            </form>
            {workItems.map((w) => (
              <article key={w.id} className="rounded-xl border border-slate-200 bg-white p-4 text-xs">
                <div className="flex justify-between font-semibold">
                  <span>
                    {w.issue_key} · {w.title}
                  </span>
                  <span>
                    {w.story_points} pts · {w.hygiene_status}
                  </span>
                </div>
                <p className="mt-1 text-slate-600">{w.hygiene_findings}</p>
              </article>
            ))}
          </section>
        )}

        {activeTab === 'dependencies' && (
          <section className="space-y-3 text-xs">
            {depRisk && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 font-medium">
                Blocked edges: {depRisk.blocked_edges}/{depRisk.total_edges} · Cycles detected:{' '}
                {String(depRisk.has_cycle)}
              </div>
            )}
            {deps.map((d) => (
              <div key={d.id} className="rounded-xl border border-slate-200 bg-white p-4">
                <p className="font-semibold">
                  {d.upstream_key} → {d.downstream_key} ({d.risk_level})
                </p>
                <p className="mt-1 text-slate-600">{d.notes}</p>
              </div>
            ))}
          </section>
        )}

        {activeTab === 'forecasting' && (
          <section className="space-y-3 text-xs">
            {forecasts.map((f) => (
              <div key={f.id} className="rounded-xl border border-slate-200 bg-white p-4">
                <div className="flex justify-between font-semibold">
                  <span>
                    {f.initiative_name} ({f.remaining_points} pts remaining)
                  </span>
                  <span>
                    P50: {f.p50_sprints}s · P85: {f.p85_sprints}s · P95: {f.p95_sprints}s
                  </span>
                </div>
                <p className="mt-1 text-slate-600">{f.confidence_notes}</p>
              </div>
            ))}
          </section>
        )}

        {activeTab === 'digests' && (
          <section className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 text-xs">
            <div className="flex justify-between">
              <h2 className="text-sm font-semibold">HITL Stakeholder Digest Broadcast Gate</h2>
              <input
                aria-label="Approver"
                value={approverInput}
                onChange={(e) => setApproverInput(e.target.value)}
                className="rounded border border-slate-300 px-2 py-1"
              />
            </div>
            {digests.map((d) => (
              <div key={d.id} className="rounded border border-slate-200 p-3">
                <div className="flex justify-between font-semibold">
                  <span>
                    {d.week_label} · RAG {d.rag_status}
                  </span>
                  <span>{d.status}</span>
                </div>
                <p className="mt-1 text-slate-600">{d.summary_markdown}</p>
                <div className="mt-2 flex gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      void pmApi
                        .approveDigest(d.id, approverInput)
                        .then(async (res) => {
                          setErrorMsg(null);
                          setBanner(`Approved ${res.week_label} digest (${res.approved_by ?? approverInput})`);
                          await refreshAll();
                        })
                        .catch((err) => setErrorMsg(err instanceof Error ? err.message : 'Approval failed'))
                    }
                    className="rounded bg-slate-800 px-2.5 py-1 text-white"
                  >
                    Approve Digest
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void pmApi
                        .publishDigest(d.id)
                        .then(async (res) => {
                          setErrorMsg(null);
                          setBanner(`Published ${res.week_label} executive status digest`);
                          await refreshAll();
                        })
                        .catch((err) => {
                          setBanner(null);
                          setErrorMsg(err instanceof Error ? err.message : 'Blocked');
                        })
                    }
                    className="rounded bg-indigo-600 px-2.5 py-1 text-white"
                  >
                    Publish Broadcast
                  </button>
                </div>
              </div>
            ))}
          </section>
        )}

        {activeTab === 'audit' && (
          <section className="rounded-xl border border-slate-200 bg-white p-4 space-y-2 text-xs">
            <div className="flex justify-between">
              <h2 className="text-sm font-semibold">SHA-256 Hash-Chained PMO Audit</h2>
              <button
                type="button"
                onClick={() => void pmApi.verifyAudit().then(setAuditVerify)}
                className="rounded bg-slate-900 px-2.5 py-1 text-white"
              >
                Verify Chain
              </button>
            </div>
            {auditVerify && (
              <p className="text-emerald-700">Valid: {String(auditVerify.valid)}</p>
            )}
            {auditLogs.map((l) => (
              <div key={l.id} className="rounded bg-slate-50 p-2">
                #{l.sequence_num} {l.action}: {l.summary}
              </div>
            ))}
          </section>
        )}
      </main>
    </div>
  );
}
