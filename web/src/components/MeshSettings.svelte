<script lang="ts">
  import { onMount } from 'svelte';
  import { describeError, getJson, postJson } from '../lib/api';
  import { clearParked, parkedFor, signInAgain } from '../lib/assurance';
  let { writable }: { writable: boolean } = $props();
  type Settings = { mesh: string; principal: string; revision: string | null; dimensions: string[]; policy: object };
  type Review = { binding_digest: string; reauth_ready: boolean; route: unknown };
  const base = '/api/system/inference/mesh';
  const endpoint = `${base}/select`;
  let settings = $state<Settings>();
  let draft = $state('');
  let task = $state('module_build');
  let input = $state(2000);
  let output = $state(500);
  let review = $state<Review>();
  let busy = $state(false);
  let message = $state('');

  onMount(() => {
    getJson<Settings>(base).then(data => {
      settings = data;
      const parked = parkedFor('inference', 'shared');
      if (parked?.endpoint === endpoint && parked.body.expected === data.revision) {
        draft = JSON.stringify(parked.body.policy, null, 2);
        void preview(parked.digest);
      } else draft = JSON.stringify(data.policy, null, 2);
    }).catch(e => message = describeError(e));
  });

  async function preview(prior?: string) {
    busy = true; review = undefined; message = '';
    try {
      const result = await postJson<Review>(`${base}/preview`, {
        policy: JSON.parse(draft), expected: settings?.revision, task: prior ? '' : task.trim(), input, output
      });
      if (prior && result.binding_digest !== prior) throw new Error('Mesh changed. Review again.');
      review = result;
    } catch (e) { message = describeError(e); } finally { busy = false; }
  }

  async function save() {
    if (!review || !settings || !writable) return;
    busy = true;
    try {
      const digest = review.binding_digest;
      const body = { policy: JSON.parse(draft), expected: settings.revision, binding_digest: digest };
      if (!review.reauth_ready) {
        await signInAgain({ kind: 'inference', scope: 'shared', digest, endpoint, body, at: Date.now() });
        return;
      }
      const saved = await postJson<Pick<Settings, 'revision' | 'policy'>>(endpoint, body);
      settings = { ...settings, ...saved };
      clearParked(); message = 'Mesh preferences saved.'; review = undefined;
    } catch (e) { message = describeError(e); } finally { busy = false; }
  }
</script>

<h3>Inference mesh</h3>
{#if settings}
  <p>{settings.mesh} · {settings.principal} · Applies to mesh workers only.</p>
  <p>Replace the full policy. Set weights for {settings.dimensions.join(', ')} or use locks to bind task names to model IDs.</p>
  <fieldset disabled={!writable || busy} oninput={() => review = undefined}>
    <legend>Routing preferences</legend>
    <label>Policy JSON<textarea rows="7" bind:value={draft}></textarea></label>
    <label>Task (leave blank to skip route lookup)<input bind:value={task} /></label>
    <label>Input tokens<input type="number" min="1" bind:value={input} /></label>
    <label>Output tokens<input type="number" min="1" bind:value={output} /></label>
    <button class="button" onclick={() => preview()}>Review preferences</button>
    {#if review}
      {#if review.route}<p>60-second preview with current constraints. Saved locks remain in force during preview.</p>
        <pre>{JSON.stringify(review.route, null, 2)}</pre>{/if}
      <button class="button" onclick={save}>{review.reauth_ready ? 'Save preferences' : 'Sign in again to save'}</button>
    {/if}
  </fieldset>
{/if}
{#if message}<p role="status">{message}</p>{/if}
