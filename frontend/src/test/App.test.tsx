import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import App from '../App';

function createMockFetch() {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    const okJson = (data: unknown) => ({ ok: true, status: 200, json: async () => data });

    if (url.endsWith('/api/v1/health')) {
      return okJson({
        status: 'ok',
        service: 'ai-project-manager',
        app_name: 'AI Project & Program Manager',
        version: '1.0.0',
        environment: 'test',
        llm_provider: 'mock',
      });
    }
    if (url.endsWith('/api/v1/dashboard/summary')) {
      return okJson({
        total_work_items: 2,
        flagged_backlog_items: 1,
        blocked_dependencies: 2,
        active_forecasts: 1,
        pending_hitl_digests: 1,
        published_digests: 0,
      });
    }
    if (url.endsWith('/api/v1/backlog')) {
      return okJson([
        {
          id: 'w-1',
          issue_key: 'PLAT-104',
          title: 'Implement OAuth2 PKCE refresh rotation',
          team_name: 'Identity',
          assignee: 'Elena Rostova',
          story_points: 5,
          acceptance_criteria: 'Given expired token, return 401.',
          hygiene_status: 'clean',
          hygiene_findings: 'Sprint-ready',
          stale_days: 2,
        },
      ]);
    }
    return okJson([]);
  });
}

describe('AI Project & Program Manager workbench', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('renders live API health, KPIs, and backlog hygiene tab', async () => {
    vi.stubGlobal('fetch', createMockFetch());
    const user = userEvent.setup();

    render(<App />);

    expect(
      screen.getByRole('heading', { name: 'AI Project & Program Manager' }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/API Healthy \(mock\)/i)).toBeInTheDocument();
    });
    expect(screen.getByText('Tracked Work Items')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Backlog Hygiene/i }));
    await waitFor(() => {
      expect(screen.getByText(/PLAT-104/i)).toBeInTheDocument();
    });
  });
});
