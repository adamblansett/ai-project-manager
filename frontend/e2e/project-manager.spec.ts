import { expect, test, type Page } from '@playwright/test';

interface MockState {
  workItems: Array<{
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
  }>;
  digests: Array<{
    id: string;
    week_label: string;
    rag_status: string;
    summary_markdown: string;
    status: string;
    approved_by: string | null;
  }>;
  auditLogs: Array<{
    id: string;
    sequence_num: number;
    actor: string;
    action: string;
    summary: string;
  }>;
}

async function setupMockApi(page: Page): Promise<MockState> {
  const state: MockState = {
    workItems: [
      {
        id: 'w-1',
        issue_key: 'PLAT-104',
        title: 'Implement OAuth2 PKCE refresh rotation',
        team_name: 'Identity',
        assignee: 'Elena Rostova',
        story_points: 5,
        acceptance_criteria: 'Given expired refresh token, return 401 and revoke token family.',
        hygiene_status: 'clean',
        hygiene_findings: 'Sprint-ready: acceptance criteria and sizing verified.',
        stale_days: 2,
      },
      {
        id: 'w-2',
        issue_key: 'DATA-219',
        title: 'Migrate billing warehouse events to partitioned tables',
        team_name: 'Data Platform',
        assignee: null,
        story_points: 13,
        acceptance_criteria: 'TBD',
        hygiene_status: 'flagged',
        hygiene_findings: 'Missing clear acceptance criteria. | Oversized story (13 pts > 8).',
        stale_days: 19,
      },
    ],
    digests: [
      {
        id: 'dig-1',
        week_label: '2026-W52',
        rag_status: 'AMBER',
        summary_markdown:
          '[mock] Status AMBER: Identity unblock targets Wednesday; DATA-219 needs decomposition.',
        status: 'pending_approval',
        approved_by: null,
      },
    ],
    auditLogs: [
      {
        id: 'aud-2',
        sequence_num: 2,
        actor: 'ai-pm-backlog-linter',
        action: 'backlog_item_linted',
        summary: 'Linted DATA-219: flagged',
      },
      {
        id: 'aud-1',
        sequence_num: 1,
        actor: 'ai-pm-bootstrap',
        action: 'program_workspace_seeded',
        summary: 'Seeded backlog items, dependencies, sprint velocities, and weekly digest.',
      },
    ],
  };

  await page.route('**/api/v1/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname;
    const method = req.method();

    const json = (body: unknown, status = 200) =>
      route.fulfill({
        status,
        contentType: 'application/json',
        body: JSON.stringify(body),
      });

    if (path === '/api/v1/health' && method === 'GET') {
      return json({
        status: 'ok',
        service: 'ai-project-manager',
        app_name: 'AI Project & Program Manager',
        version: '1.2.0',
        environment: 'test',
        llm_provider: 'mock',
      });
    }

    if (path === '/api/v1/dashboard/summary' && method === 'GET') {
      return json({
        total_work_items: state.workItems.length,
        flagged_backlog_items: state.workItems.filter((w) => w.hygiene_status === 'flagged').length,
        blocked_dependencies: 3,
        active_forecasts: 1,
        pending_hitl_digests: state.digests.filter((d) => d.status === 'pending_approval').length,
        published_digests: state.digests.filter((d) => d.status === 'published').length,
      });
    }

    if (path === '/api/v1/backlog' && method === 'GET') {
      return json(state.workItems);
    }

    if (path === '/api/v1/backlog/lint' && method === 'POST') {
      const payload = req.postDataJSON() as {
        issue_key: string;
        title: string;
        team_name: string;
        assignee: string;
        story_points: number;
        acceptance_criteria: string;
        stale_days: number;
      };
      const created = {
        id: `w-${state.workItems.length + 1}`,
        issue_key: payload.issue_key.toUpperCase(),
        title: payload.title,
        team_name: payload.team_name,
        assignee: payload.assignee || null,
        story_points: payload.story_points,
        acceptance_criteria: payload.acceptance_criteria,
        hygiene_status: 'clean',
        hygiene_findings: 'Sprint-ready: acceptance criteria and sizing verified.',
        stale_days: payload.stale_days,
      };
      state.workItems = [created, ...state.workItems];
      return json(created, 201);
    }

    if (path === '/api/v1/dependencies' && method === 'GET') {
      return json([
        {
          id: 'dep-1',
          upstream_key: 'GH-101',
          downstream_key: 'GH-102',
          owner_team: 'Platform',
          risk_level: 'high',
          notes: 'OAuth callback waits on KMS binding.',
          status: 'blocked',
        },
        {
          id: 'dep-2',
          upstream_key: 'GH-102',
          downstream_key: 'GH-101',
          owner_team: 'Security',
          risk_level: 'critical',
          notes: 'KMS binding waits on OAuth callback.',
          status: 'blocked',
        },
        {
          id: 'dep-3',
          upstream_key: 'PLAT-104',
          downstream_key: 'CHECKOUT-88',
          owner_team: 'Identity',
          risk_level: 'high',
          notes: 'Checkout SSO flow blocked pending PKCE merge.',
          status: 'blocked',
        },
      ]);
    }

    if (path === '/api/v1/dependencies/risks' && method === 'GET') {
      return json({
        total_edges: 3,
        blocked_edges: 3,
        has_cycle: true,
        cycles: [['GH-101', 'GH-102', 'GH-101']],
        critical_blockers: ['GH-101', 'GH-102', 'PLAT-104'],
      });
    }

    if (path === '/api/v1/forecasting/forecasts' && method === 'GET') {
      return json([
        {
          id: 'fc-1',
          initiative_name: 'Enterprise SSO GA',
          remaining_points: 64,
          p50_sprints: 2.5,
          p85_sprints: 2.9,
          p95_sprints: 3.2,
          confidence_notes: 'Derived from 3 sprints (min=22 pts).',
        },
      ]);
    }

    if (path === '/api/v1/digests' && method === 'GET') {
      return json(state.digests);
    }

    const approveMatch = path.match(/^\/api\/v1\/digests\/([^/]+)\/approve$/);
    if (approveMatch && method === 'POST') {
      const digestId = approveMatch[1];
      const payload = req.postDataJSON() as { approved_by: string };
      const target = state.digests.find((d) => d.id === digestId);
      if (!target) return json({ detail: 'Stakeholder digest not found' }, 404);
      target.status = 'approved';
      target.approved_by = payload.approved_by;
      return json(target);
    }

    const publishMatch = path.match(/^\/api\/v1\/digests\/([^/]+)\/publish$/);
    if (publishMatch && method === 'POST') {
      const digestId = publishMatch[1];
      const target = state.digests.find((d) => d.id === digestId);
      if (!target) return json({ detail: 'Stakeholder digest not found' }, 404);
      if (target.status !== 'approved' || !target.approved_by) {
        return json(
          {
            detail: `HITL PM approval required before broadcasting stakeholder digest '${target.week_label}'.`,
          },
          409,
        );
      }
      target.status = 'published';
      return json(target);
    }

    if (path === '/api/v1/audit' && method === 'GET') {
      return json(state.auditLogs);
    }

    if (path === '/api/v1/audit/verify' && method === 'GET') {
      return json({
        valid: true,
        total_entries: state.auditLogs.length,
        latest_hash: 'a'.repeat(64),
        broken_at_sequence: null,
      });
    }

    return json({ detail: `Unhandled mock route: ${method} ${path}` }, 404);
  });

  return state;
}

test.describe('AI Project & Program Manager E2E Workbench', () => {
  test('renders live API health and portfolio dashboard KPIs', async ({ page }) => {
    await setupMockApi(page);
    await page.goto('/');

    await expect(
      page.getByRole('heading', { name: 'AI Project & Program Manager' }),
    ).toBeVisible();
    await expect(page.getByText('API Healthy (mock)')).toBeVisible();

    await expect(page.getByText('Tracked Work Items')).toBeVisible();
    await expect(page.getByText('Flagged Hygiene')).toBeVisible();
    await expect(page.getByText('Blocked Dependencies')).toBeVisible();
    await expect(page.getByText('Pending HITL Digests')).toBeVisible();

    const kpiCards = page.locator('main section > div');
    await expect(kpiCards).toHaveCount(4);
    await expect(kpiCards.nth(0)).toContainText('2');
    await expect(kpiCards.nth(1)).toContainText('1');
    await expect(kpiCards.nth(2)).toContainText('3');
    await expect(kpiCards.nth(3)).toContainText('1');
  });

  test('lints backlog stories and flags cross-team dependency cycles', async ({ page }) => {
    await setupMockApi(page);
    await page.goto('/');

    await page.getByRole('button', { name: 'Backlog Hygiene' }).click();
    await expect(page.getByText(/DATA-219/)).toBeVisible();

    await page.getByLabel('Issue key').fill('SEC-404');
    await page.getByLabel('Work item title').fill('Automate audit ledger export');
    await page.getByRole('button', { name: 'Lint Backlog Item' }).click();

    await expect(page.getByText('Linted SEC-404: clean')).toBeVisible();
    await expect(page.getByText(/SEC-404 · Automate audit ledger export/)).toBeVisible();

    await page.getByRole('button', { name: 'Dependencies' }).click();
    await expect(
      page.getByText('Blocked edges: 3/3 · Cycles detected: true'),
    ).toBeVisible();
    await expect(page.getByText(/GH-101 → GH-102 \(high\)/)).toBeVisible();
    await expect(page.getByText(/GH-102 → GH-101 \(critical\)/)).toBeVisible();
  });

  test('enforces HTTP 409 HITL approval gate before publishing executive digest', async ({
    page,
  }) => {
    await setupMockApi(page);
    await page.goto('/');

    await page.getByRole('button', { name: 'Digests & HITL' }).click();
    await expect(page.getByText('2026-W52 · RAG AMBER')).toBeVisible();
    await expect(page.getByText('pending_approval')).toBeVisible();

    // Attempting to broadcast before explicit PM approval returns HTTP 409 Conflict
    await page.getByRole('button', { name: 'Publish Broadcast' }).click();
    await expect(
      page.getByText(/HITL PM approval required before broadcasting stakeholder digest '2026-W52'/),
    ).toBeVisible();

    // Grant explicit human PM sign-off, then publish successfully
    await page.getByLabel('Approver').fill('VP Program Management');
    await page.getByRole('button', { name: 'Approve Digest' }).click();
    await expect(page.getByText('Approved 2026-W52 digest (VP Program Management)')).toBeVisible();
    await expect(page.getByText('approved', { exact: true })).toBeVisible();

    await page.getByRole('button', { name: 'Publish Broadcast' }).click();
    await expect(page.getByText('Published 2026-W52 executive status digest')).toBeVisible();
    await expect(page.getByText('published', { exact: true })).toBeVisible();
  });

  test('verifies SHA-256 hash-chained audit trail integrity', async ({ page }) => {
    await setupMockApi(page);
    await page.goto('/');

    await page.getByRole('button', { name: 'Audit Trail' }).click();
    await expect(page.getByText('SHA-256 Hash-Chained PMO Audit')).toBeVisible();
    await expect(page.getByText(/#2 backlog_item_linted/)).toBeVisible();
    await expect(page.getByText(/#1 program_workspace_seeded/)).toBeVisible();

    await page.getByRole('button', { name: 'Verify Chain' }).click();
    await expect(page.getByText('Valid: true')).toBeVisible();
  });
});
