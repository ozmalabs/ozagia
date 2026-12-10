import { fireEvent, render, screen } from '@testing-library/svelte';
import { tick } from 'svelte';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import Chip from '../src/components/Chip.svelte';
import Palette from '../src/components/Palette.svelte';

beforeAll(() => {
  // jsdom lacks the modal dialog API.
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.removeAttribute('open');
    this.dispatchEvent(new Event('close'));
  };
});

describe('Chip', () => {
  it('carries state in text, with a decorative shape', () => {
    const { container } = render(Chip, { label: 'Failed', tone: 'danger' });
    expect(screen.getByText('Failed')).toBeTruthy();
    expect(container.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true');
  });
});

describe('Palette', () => {
  function setup() {
    const ran: string[] = [];
    const commands = ['Go to Home', 'Go to Components', 'Theme: light'].map((label, i) => ({
      id: `c${i}`,
      label,
      run: () => ran.push(label),
    }));
    render(Palette, { open: true, commands });
    return { ran };
  }

  it('filters as you type and runs the selected command on Enter', async () => {
    const { ran } = setup();
    await tick();
    const input = screen.getByRole('combobox');
    await fireEvent.input(input, { target: { value: 'comp' } });
    expect(screen.getAllByRole('option').map((o) => o.textContent?.trim())).toEqual(['Go to Components']);
    await fireEvent.keyDown(input, { key: 'Enter' });
    expect(ran).toEqual(['Go to Components']);
  });

  it('moves the active option with arrow keys and wraps', async () => {
    const { ran } = setup();
    await tick();
    const input = screen.getByRole('combobox');
    await fireEvent.keyDown(input, { key: 'ArrowUp' });
    const active = input.getAttribute('aria-activedescendant');
    expect(active).toBe('palette-option-c2');
    expect(document.getElementById(active!)?.getAttribute('aria-selected')).toBe('true');
    await fireEvent.keyDown(input, { key: 'ArrowDown' });
    await fireEvent.keyDown(input, { key: 'Enter' });
    expect(ran).toEqual(['Go to Home']);
  });

  it('says when nothing matches and runs nothing', async () => {
    const { ran } = setup();
    await tick();
    const input = screen.getByRole('combobox');
    await fireEvent.input(input, { target: { value: 'zzzz' } });
    expect(screen.getByText('No matching commands')).toBeTruthy();
    const spy = vi.fn();
    await fireEvent.keyDown(input, { key: 'Enter' });
    expect(spy).not.toHaveBeenCalled();
    expect(ran).toEqual([]);
  });
});
