import { fireEvent, render, screen } from '@testing-library/svelte';
import { describe, expect, it } from 'vitest';
import traceFixture from '../fixtures/interface-intent-dom.v1.json';
import InterfaceIntentReview from '../src/components/InterfaceIntentReview.svelte';
import {
  InterfaceIntentAdapter,
  type ConfirmationRequest,
  type OperationOwner,
  type OwnerReceipt,
  type OwnerSnapshot,
  type Reconciliation,
} from '../src/lib/interface-intent';

const operation = traceFixture.owner_operation;

class FakeOwner implements OperationOwner {
  calls: ConfirmationRequest[] = [];
  effects = 0;
  nextOutcome: 'normal' | 'effect-then-lost-reply' | 'no-effect-lost-reply' = 'normal';
  reconciliation: Reconciliation = 'unknown';

  async confirm(request: ConfirmationRequest): Promise<OwnerReceipt> {
    this.calls.push(request);
    if (this.nextOutcome === 'effect-then-lost-reply') {
      this.effects += 1;
      throw new Error('acknowledgement lost after effect');
    }
    if (this.nextOutcome === 'no-effect-lost-reply') {
      throw new Error('recipient did not receive the operation');
    }
    this.effects += 1;
    return { operationId: request.operationId, outcome: 'Recorded by owner.' };
  }

  async reconcile(): Promise<Reconciliation> {
    return this.reconciliation;
  }
}

function snapshot(overrides: Partial<OwnerSnapshot> = {}): OwnerSnapshot {
  return {
    applicationInstance: traceFixture.application_instance,
    authorityScope: traceFixture.authority_scope,
    revision: traceFixture.initial_revision,
    operations: [operation],
    ...overrides,
  };
}

function setup(): { adapter: InterfaceIntentAdapter; owner: FakeOwner };
function setup<T extends OperationOwner>(owner: T): { adapter: InterfaceIntentAdapter; owner: T };
function setup(owner: OperationOwner = new FakeOwner()) {
  let serial = 0;
  const adapter = new InterfaceIntentAdapter('app-instance-a', owner, () => `opaque-${++serial}`);
  adapter.attach(snapshot());
  return { adapter, owner };
}

describe('interface intent DOM adapter', () => {
  it('revokes atomically when a patch would collide opaque row IDs', () => {
    const owner = new FakeOwner();
    let serial = 0;
    const adapter = new InterfaceIntentAdapter('app-instance-a', owner, () => {
      serial += 1;
      return serial === 1 ? 'opaque-first' : 'opaque-first';
    });
    adapter.attach(snapshot());
    const before = adapter.view;
    expect(adapter.applyPatch({
      applicationInstance: 'app-instance-a',
      authorityScope: 'project-scope-a',
      bindingGeneration: before.bindingGeneration,
      baseRevision: before.revision,
      revision: before.revision + 1,
      operations: [operation, { key: 'new-private-key', label: 'New review', effect: 'New effect.' }],
    })).toBe(false);
    expect(adapter.view.active).toBe(false);
    expect(adapter.view.operations).toEqual([]);
    expect(owner.calls).toHaveLength(0);
    expect(adapter.select({
      bindingGeneration: before.bindingGeneration,
      revision: before.revision,
      operationId: before.operations[0].id,
    })).toBe(false);
  });

  it('keeps opaque row identity over reorder and invalidates events on revision gaps and revocation', () => {
    const { adapter, owner } = setup();
    const initial = adapter.view;
    const id = initial.operations[0].id;
    expect(initial.bindingGeneration).toBe(traceFixture.binding_generation);
    expect(traceFixture.dom_projection.private_owner_key_exposed).toBe(false);
    expect(traceFixture.dom_projection.stable_id_scope).toEqual([
      'application_instance', 'authority_scope', 'binding_generation',
    ]);
    expect(traceFixture.browser_validation.cases).toBe(4);
    expect(traceFixture.invalidation_sources_tested).toEqual([
      'permission-loss', 'focus-change', 'property-change', 'dom-mutation', 'reconnect',
    ]);
    expect(id).not.toContain(operation.key);
    expect(adapter.applyPatch({
      applicationInstance: 'app-instance-a',
      authorityScope: 'project-scope-a',
      bindingGeneration: initial.bindingGeneration,
      baseRevision: 4,
      revision: 5,
      operations: [
        { key: 'other-private-key', label: 'Other review', effect: 'Other effect.' },
        operation,
      ],
    })).toBe(true);
    expect(adapter.view.operations[1].id).toBe(id);
    expect(adapter.select({ ...initial, operationId: id })).toBe(false);

    const current = adapter.view;
    expect(adapter.select({ bindingGeneration: current.bindingGeneration, revision: 5, operationId: id })).toBe(true);
    adapter.revoke('Permission was removed.');
    expect(adapter.view.operations).toEqual([]);
    expect(adapter.view.active).toBe(false);
    expect(adapter.view.message).toBe('Permission was removed.');
    expect(owner.calls).toHaveLength(0);
    expect(adapter.select({ bindingGeneration: current.bindingGeneration, revision: 5, operationId: id })).toBe(false);
    adapter.attach(snapshot({ authorityScope: 'project-scope-b' }));
    expect(adapter.view.bindingGeneration).toBeGreaterThan(current.bindingGeneration);
    expect(adapter.view.operations[0].id).not.toBe(id);
    expect(adapter.select({
      bindingGeneration: current.bindingGeneration,
      revision: 5,
      operationId: id,
    })).toBe(false);
  });

  it('reconciles a lost acknowledgement separately from an absent effect', async () => {
    const lostAckOwner = new FakeOwner();
    lostAckOwner.nextOutcome = 'effect-then-lost-reply';
    lostAckOwner.reconciliation = 'committed';
    const committed = setup(lostAckOwner);
    const view = committed.adapter.view;
    const event = { bindingGeneration: view.bindingGeneration, revision: view.revision, operationId: view.operations[0].id };
    expect(committed.adapter.select(event)).toBe(true);
    expect(await committed.adapter.confirm(event)).toBe(false);
    expect(lostAckOwner.effects).toBe(1);
    expect(committed.adapter.view.confirmation).toBe('unknown');
    expect(lostAckOwner.effects).toBe(traceFixture.recipient_outcomes[0].effect_count);
    expect(await committed.adapter.confirm(event)).toBe(false);
    expect(lostAckOwner.calls).toHaveLength(1);
    expect(await committed.adapter.reconcile()).toBe('committed');
    expect(committed.adapter.view.confirmation).toBe('complete');
    expect(lostAckOwner.effects).toBe(1);

    const absentOwner = new FakeOwner();
    absentOwner.nextOutcome = 'no-effect-lost-reply';
    absentOwner.reconciliation = 'absent';
    const absent = setup(absentOwner);
    const retryView = absent.adapter.view;
    const retryEvent = {
      bindingGeneration: retryView.bindingGeneration,
      revision: retryView.revision,
      operationId: retryView.operations[0].id,
    };
    absent.adapter.select(retryEvent);
    await absent.adapter.confirm(retryEvent);
    expect(absentOwner.effects).toBe(0);
    expect(await absent.adapter.confirm(retryEvent)).toBe(false);
    expect(absentOwner.calls).toHaveLength(1);
    expect(await absent.adapter.reconcile()).toBe('absent');
    expect(absent.adapter.view.confirmation).toBe('retry-ready');
    absentOwner.nextOutcome = 'normal';
    expect(await absent.adapter.confirm(retryEvent)).toBe(true);
    expect(absentOwner.effects).toBe(1);
    expect(absentOwner.calls).toHaveLength(2);
    expect(absentOwner.calls[0].operationId).toBe(absentOwner.calls[1].operationId);
    expect(absentOwner.effects).toBe(traceFixture.recipient_outcomes[1].effect_count);
  });

  it('renders live DOM with stable binding IDs and calls the owner only after explicit confirmation', async () => {
    const { adapter, owner } = setup();
    const { container } = render(InterfaceIntentReview, { props: { adapter } });
    const row = container.querySelector('[data-binding-id]')!;
    const id = row.getAttribute('data-binding-id');
    expect(id).not.toContain(operation.key);
    await fireEvent.click(screen.getByRole('button', { name: 'Review project change' }));
    expect(owner.calls).toHaveLength(0);
    await fireEvent.click(screen.getByRole('button', { name: 'Confirm operation' }));
    expect(owner.calls).toHaveLength(1);
    expect(owner.effects).toBe(1);
    expect(await screen.findByText('Recorded by owner.')).toBeTruthy();

    adapter.revoke('Access revoked.');
    expect(await screen.findByText('Access revoked.')).toBeTruthy();
    expect(container.querySelector('[data-binding-id]')).toBeNull();
    expect(owner.effects).toBe(1);
  });

  it('keeps a late confirmation reply from reviving a revoked DOM binding', async () => {
    let finish!: (receipt: OwnerReceipt) => void;
    let ownerRequest!: ConfirmationRequest;
    const owner: OperationOwner = {
      confirm: async (request) => {
        ownerRequest = request;
        return await new Promise<OwnerReceipt>((resolve) => (finish = resolve));
      },
      reconcile: async () => 'committed',
    };
    const { adapter } = setup(owner);
    const view = adapter.view;
    const event = {
      bindingGeneration: view.bindingGeneration,
      revision: view.revision,
      operationId: view.operations[0].id,
    };
    adapter.select(event);
    const pending = adapter.confirm(event);
    adapter.revoke('Access revoked during confirmation.');
    finish({ operationId: ownerRequest.operationId, outcome: 'Completed.' });
    expect(await pending).toBe(false);
    expect(adapter.view.active).toBe(false);
    expect(adapter.view.operations).toEqual([]);
    expect(adapter.view.message).toContain('Access revoked during confirmation.');
    expect(await adapter.reconcile()).toBe('committed');
    expect(adapter.view.active).toBe(false);
  });
});
