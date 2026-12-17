import { mount } from 'svelte';
import InterfaceIntentReview from './components/InterfaceIntentReview.svelte';
import { InterfaceIntentAdapter, type OwnerOperation } from './lib/interface-intent';

const operations: OwnerOperation[] = [
  { key: 'private-operation-a', label: 'Review project change', effect: 'Record the reviewed change.' },
  { key: 'private-operation-b', label: 'Review settings change', effect: 'Record the reviewed settings.' },
];
let calls = 0;
let effects = 0;
const callsOutput = document.querySelector<HTMLOutputElement>('#owner-calls')!;
const effectsOutput = document.querySelector<HTMLOutputElement>('#owner-effects')!;

const adapter = new InterfaceIntentAdapter('browser-pilot-instance', {
  async confirm(request) {
    calls += 1;
    effects += 1;
    callsOutput.textContent = String(calls);
    effectsOutput.textContent = String(effects);
    return { operationId: request.operationId, outcome: 'Recorded by the fixture owner.' };
  },
  async reconcile() {
    return 'unknown';
  },
});

adapter.attach({
  applicationInstance: 'browser-pilot-instance',
  authorityScope: 'browser-pilot-scope',
  revision: 1,
  operations,
});
mount(InterfaceIntentReview, {
  target: document.querySelector<HTMLElement>('#intent-root')!,
  props: { adapter },
});

document.querySelector<HTMLButtonElement>('#reorder')!.addEventListener('click', () => {
  const current = adapter.view;
  operations.reverse();
  adapter.applyPatch({
    applicationInstance: 'browser-pilot-instance',
    authorityScope: 'browser-pilot-scope',
    bindingGeneration: current.bindingGeneration,
    baseRevision: current.revision,
    revision: current.revision + 1,
    operations,
  });
});

document.querySelector<HTMLButtonElement>('#revoke')!.addEventListener('click', () => {
  adapter.revoke('Permission was removed.');
});
