/** Read-only DOM binding for a trusted operation owner. */

export interface OwnerOperation {
  /** Owner-local key; never copied into the DOM projection. */
  key: string;
  label: string;
  effect: string;
}

export interface OwnerSnapshot {
  applicationInstance: string;
  authorityScope: string;
  revision: number;
  operations: OwnerOperation[];
}

export interface OwnerPatch {
  applicationInstance: string;
  authorityScope: string;
  bindingGeneration: number;
  baseRevision: number;
  revision: number;
  operations: OwnerOperation[];
}

export interface OwnerReceipt {
  operationId: string;
  outcome: string;
}

export type Reconciliation = 'committed' | 'absent' | 'unknown';

export interface ConfirmationRequest {
  operationKey: string;
  expectedRevision: number;
  operationId: string;
}

/** The original runtime implements this port and remains the authority. */
export interface OperationOwner {
  confirm(request: ConfirmationRequest): Promise<OwnerReceipt>;
  reconcile(operationId: string): Promise<Reconciliation>;
}

export interface DomOperation {
  /** Random and scoped by the adapter's instance, authority and generation. */
  id: string;
  label: string;
  effect: string;
}

export type ConfirmationState = 'idle' | 'sending' | 'unknown' | 'retry-ready' | 'complete';
export type BindingInvalidationReason =
  | 'permission-loss'
  | 'focus-change'
  | 'property-change'
  | 'dom-mutation'
  | 'reconnect';

export interface DomBindingView {
  bindingGeneration: number;
  revision: number;
  active: boolean;
  operations: DomOperation[];
  selectedId: string | null;
  confirmation: ConfirmationState;
  message: string;
}

export interface DomEvent {
  bindingGeneration: number;
  revision: number;
  operationId: string;
}

type IdFactory = () => string;
type Listener = (view: DomBindingView) => void;

/**
 * Keeps owner keys private and turns current DOM events into explicit owner
 * intents. Reads, selection, patching and revocation never call `confirm`.
 */
export class InterfaceIntentAdapter {
  private generation = 0;
  private revision = 0;
  private authorityScope = '';
  private active = false;
  private keyToId = new Map<string, string>();
  private idToKey = new Map<string, string>();
  private operations: OwnerOperation[] = [];
  private selectedId: string | null = null;
  private confirmation: ConfirmationState = 'idle';
  private message = '';
  private operationId: string | null = null;
  private pendingOperationKey: string | null = null;
  private pendingRevision: number | null = null;
  private pendingScope: string | null = null;
  private readonly listeners = new Set<Listener>();

  constructor(
    private readonly applicationInstance: string,
    private readonly owner: OperationOwner,
    private readonly makeId: IdFactory = () => crypto.randomUUID(),
  ) {}

  get view(): DomBindingView {
    return {
      bindingGeneration: this.generation,
      revision: this.revision,
      active: this.active,
      operations: this.active
        ? this.operations.map(({ key, label, effect }) => ({ id: this.keyToId.get(key)!, label, effect }))
        : [],
      selectedId: this.selectedId,
      confirmation: this.confirmation,
      message: this.message,
    };
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    listener(this.view);
    return () => this.listeners.delete(listener);
  }

  /** Start from a fresh owner-authorized snapshot, invalidating prior IDs. */
  attach(snapshot: OwnerSnapshot): void {
    if (snapshot.applicationInstance !== this.applicationInstance) {
      this.revoke('The owner snapshot could not be verified. Refresh before continuing.');
      throw new Error('snapshot belongs to a different application instance');
    }
    if (
      typeof snapshot.authorityScope !== 'string' ||
      !snapshot.authorityScope || snapshot.authorityScope.length > 256 ||
      !Number.isSafeInteger(snapshot.revision) || snapshot.revision < 0
    ) {
      this.revoke('The owner snapshot could not be verified. Refresh before continuing.');
      throw new Error('invalid owner snapshot');
    }
    try {
      this.validateOperations(snapshot.operations);
    } catch (error) {
      this.revoke('The owner snapshot could not be verified. Refresh before continuing.');
      throw error;
    }
    let bindings: { keyToId: Map<string, string>; idToKey: Map<string, string> };
    try {
      bindings = this.createBindings(snapshot.operations, false);
    } catch (error) {
      this.revoke('The owner snapshot could not be verified. Refresh before continuing.');
      throw error;
    }
    const unresolved =
      (this.confirmation === 'sending' || this.confirmation === 'unknown') && this.operationId !== null;
    this.generation += 1;
    this.revision = snapshot.revision;
    this.authorityScope = snapshot.authorityScope;
    this.operations = snapshot.operations.map((operation) => ({ ...operation }));
    this.keyToId = bindings.keyToId;
    this.idToKey = bindings.idToKey;
    this.active = true;
    this.selectedId = null;
    if (unresolved) {
      this.confirmation = 'unknown';
      this.message = 'A prior operation outcome needs owner reconciliation before another confirmation.';
    } else {
      this.confirmation = 'idle';
      this.operationId = null;
      this.pendingOperationKey = null;
      this.pendingRevision = null;
      this.pendingScope = null;
      this.message = '';
    }
    this.publish();
  }

  /** Apply a complete revision patch atomically; stale or malformed patches revoke. */
  applyPatch(patch: OwnerPatch): boolean {
    if (this.confirmation === 'unknown' || this.confirmation === 'sending') {
      this.revoke('An operation outcome is pending. Reconcile it before applying a new view.');
      return false;
    }
    if (
      !this.active ||
      patch.applicationInstance !== this.applicationInstance ||
      patch.authorityScope !== this.authorityScope ||
      patch.bindingGeneration !== this.generation ||
      patch.baseRevision !== this.revision ||
      !Number.isSafeInteger(patch.revision) ||
      patch.revision <= patch.baseRevision
    ) {
      this.revoke('The operation view changed. Refresh before continuing.');
      return false;
    }
    try {
      this.validateOperations(patch.operations);
    } catch {
      this.revoke('The operation view could not be verified. Refresh before continuing.');
      return false;
    }

    let bindings: { keyToId: Map<string, string>; idToKey: Map<string, string> };
    try {
      bindings = this.createBindings(patch.operations, true);
    } catch {
      this.revoke('The operation view could not be verified. Refresh before continuing.');
      return false;
    }
    const oldSelectedKey = this.selectedId ? this.idToKey.get(this.selectedId) : undefined;
    const oldSelected = oldSelectedKey
      ? this.operations.find(({ key }) => key === oldSelectedKey)
      : undefined;
    const next = patch.operations.map((operation) => ({ ...operation }));
    this.operations = next;
    this.keyToId = bindings.keyToId;
    this.idToKey = bindings.idToKey;
    this.revision = patch.revision;
    const nextSelected = oldSelectedKey
      ? next.find(({ key }) => key === oldSelectedKey)
      : undefined;
    if (
      !oldSelected ||
      !nextSelected ||
      oldSelected.label !== nextSelected.label ||
      oldSelected.effect !== nextSelected.effect
    ) {
      this.selectedId = null;
    }
    this.confirmation = 'idle';
    this.operationId = null;
    this.message = '';
    this.publish();
    return true;
  }

  /** Revocation hides values and makes all events from this generation stale. */
  revoke(message = 'Access changed. Refresh the operation view.'): void {
    const unresolved = this.confirmation === 'sending' || this.confirmation === 'unknown';
    this.generation += 1;
    this.active = false;
    this.operations = [];
    this.keyToId.clear();
    this.idToKey.clear();
    this.selectedId = null;
    this.confirmation = unresolved && this.operationId ? 'unknown' : 'idle';
    if (this.confirmation === 'idle') {
      this.operationId = null;
      this.pendingOperationKey = null;
      this.pendingRevision = null;
      this.pendingScope = null;
      this.message = message;
    } else {
      this.message = `${message} A pending owner outcome must be reconciled before retrying.`;
    }
    this.publish();
  }

  invalidate(reason: BindingInvalidationReason): void {
    const messages: Record<BindingInvalidationReason, string> = {
      'permission-loss': 'Permission changed. Refresh the authorized operation view.',
      'focus-change': 'Focus context changed. Refresh the operation view before continuing.',
      'property-change': 'A bound property changed. Refresh the operation view before continuing.',
      'dom-mutation': 'The bound DOM changed unexpectedly. Refresh the operation view before continuing.',
      reconnect: 'The connection changed. Refresh the operation view before continuing.',
    };
    this.revoke(messages[reason]);
  }

  select(event: DomEvent): boolean {
    if (!this.isCurrent(event) || !this.idToKey.has(event.operationId)) {
      return false;
    }
    const key = this.idToKey.get(event.operationId)!;
    if (
      this.confirmation !== 'idle' &&
      !(this.confirmation === 'retry-ready' && key === this.pendingOperationKey)
    ) return false;
    this.selectedId = event.operationId;
    this.publish();
    return true;
  }

  /** Called only by the explicit confirmation control in the DOM. */
  async confirm(event: DomEvent): Promise<boolean> {
    if (!this.isCurrent(event) || event.operationId !== this.selectedId || !this.active) return false;
    if (this.confirmation === 'unknown' || this.confirmation === 'sending' || this.confirmation === 'complete') {
      return false;
    }
    const operationKey = this.idToKey.get(event.operationId);
    if (!operationKey) return false;
    if (this.confirmation === 'retry-ready') {
      if (
        operationKey !== this.pendingOperationKey ||
        this.revision !== this.pendingRevision ||
        this.authorityScope !== this.pendingScope
      ) return false;
    } else {
      this.operationId = this.makeId();
      this.pendingOperationKey = operationKey;
      this.pendingRevision = this.revision;
      this.pendingScope = this.authorityScope;
    }
    const requestGeneration = this.generation;
    const requestOperationId = this.operationId;
    this.confirmation = 'sending';
    this.message = 'Waiting for the operation owner…';
    this.publish();
    try {
      const receipt = await this.owner.confirm({
        operationKey,
        expectedRevision: this.revision,
        operationId: requestOperationId!,
      });
      if (requestGeneration !== this.generation || !this.active) return false;
      if (receipt.operationId !== requestOperationId) {
        this.confirmation = 'unknown';
        this.message = 'The owner returned a different operation receipt. Reconcile before retrying.';
      } else {
        this.confirmation = 'complete';
        this.message = receipt.outcome;
      }
    } catch {
      if (requestGeneration !== this.generation || !this.active) return false;
      this.confirmation = 'unknown';
      this.message = 'The reply was lost. Check the owner outcome before retrying.';
    }
    this.publish();
    return this.confirmation === 'complete';
  }

  /** Resolve uncertainty with the owner; never infer effect from the reply. */
  async reconcile(): Promise<Reconciliation | 'not-needed'> {
    if (this.confirmation !== 'unknown' || !this.operationId) return 'not-needed';
    const operationId = this.operationId;
    let result: Reconciliation;
    try {
      result = await this.owner.reconcile(operationId);
    } catch {
      this.message = 'The owner outcome is still unknown. Do not retry yet.';
      this.publish();
      return 'unknown';
    }
    if (this.operationId !== operationId) return 'unknown';
    if (result === 'committed') {
      this.confirmation = 'complete';
      this.message = 'The owner confirms the operation completed.';
    } else if (result === 'absent') {
      const sameBinding =
        this.active &&
        this.revision === this.pendingRevision &&
        this.authorityScope === this.pendingScope;
      if (sameBinding) {
        this.confirmation = 'retry-ready';
        this.message = 'The owner confirms no operation effect. Retry uses the same operation identity.';
      } else {
        this.confirmation = 'idle';
        this.operationId = null;
        this.pendingOperationKey = null;
        this.pendingRevision = null;
        this.pendingScope = null;
        this.message = 'The owner confirms no operation effect. Refresh and review the current operation before confirming.';
      }
    } else {
      this.message = 'The owner outcome is still unknown. Do not retry yet.';
    }
    this.publish();
    return result;
  }

  private isCurrent(event: DomEvent): boolean {
    return (
      this.active &&
      event.bindingGeneration === this.generation &&
      event.revision === this.revision &&
      this.idToKey.has(event.operationId)
    );
  }

  private createBindings(
    operations: OwnerOperation[],
    reuseExisting: boolean,
  ): { keyToId: Map<string, string>; idToKey: Map<string, string> } {
    const keyToId = new Map<string, string>();
    const idToKey = new Map<string, string>();
    for (const operation of operations) {
      const id = reuseExisting && this.keyToId.has(operation.key)
        ? this.keyToId.get(operation.key)!
        : this.makeId();
      if (idToKey.has(id)) throw new Error('opaque ID collision');
      keyToId.set(operation.key, id);
      idToKey.set(id, operation.key);
    }
    return { keyToId, idToKey };
  }

  private validateOperations(operations: OwnerOperation[]): void {
    if (!Array.isArray(operations) || operations.length > 100) {
      throw new Error('owner operation list exceeds bounds');
    }
    const keys = new Set<string>();
    for (const operation of operations) {
      if (
        typeof operation.key !== 'string' || !operation.key || operation.key.length > 256 || keys.has(operation.key) ||
        typeof operation.label !== 'string' || !operation.label || operation.label.length > 256 ||
        typeof operation.effect !== 'string' || !operation.effect || operation.effect.length > 2048
      ) {
        throw new Error('invalid or duplicate owner operation');
      }
      keys.add(operation.key);
    }
  }

  private publish(): void {
    const view = this.view;
    for (const listener of this.listeners) listener(view);
  }
}
