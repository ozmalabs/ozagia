import { render, screen } from '@testing-library/svelte';
import { describe, expect, it, vi } from 'vitest';
import InboxItem from '../src/components/InboxItem.svelte';
import type { AttentionItem } from '../src/lib/types';

vi.mock('../src/lib/api', () => ({
  getJson: vi.fn(),
  postJson: vi.fn(),
  describeError: (error: unknown) => String(error),
}));

const aware: AttentionItem = {
  id: 'aware:proj:goal-auto',
  kind: 'aware',
  rank: 6,
  urgent: false,
  project_id: 'proj',
  project_name: 'Project',
  intent_id: 'goal-auto',
  title: 'Ship it',
  since: Date.now(),
  members: [
    {
      occurrence: 'aware:goal-auto:or-1',
      label: 'Approved automatically by policy proj.v1',
      since: Date.now(),
      presented: [],
      snoozed_until: null,
    },
  ],
};

describe('an aware inbox entry', () => {
  it('renders in the quietest style, with its policy and a link to the goal', () => {
    const { container } = render(InboxItem, { props: { item: aware } });
    expect(screen.getByText('Approved automatically')).toBeTruthy();
    expect(container.querySelector('[data-level="ambient"]')).not.toBeNull();
    expect(container.querySelector('[data-level="act"]')).toBeNull();
    const review = screen.getByRole('link', { name: /Review\s*:\s*Ship it/ });
    expect(review.getAttribute('href')).toContain('goal-auto');
    expect(review.hasAttribute('data-variant')).toBe(false);
  });

  it('keeps the quiet style for an urgent-looking kind that is not aware', () => {
    const { container } = render(InboxItem, {
      props: { item: { ...aware, kind: 'decision', rank: 1, urgent: true } },
    });
    expect(container.querySelector('[data-level="act"]')).not.toBeNull();
  });
});
