<script lang="ts">
  import { parsePreset, serializePreset, type Preset } from '../lib/graph-programs';

  let { value, onchange, onreset }: {
    value: Preset;
    onchange: (next: Preset) => void;
    onreset: () => void;
  } = $props();

  const choices = {
    layout: ['orbit', 'layers', 'matrix', 'spatial', 'dependencies'],
    style: ['stars', 'paths', 'tiles'],
    grouping: ['group', 'kind', 'state', 'none']
  } as const;
  const colors = { running: '#54ffca', active: '#54ffca', queued: '#ffc471', waiting: '#ffc471', blocked: '#ff8277', failed: '#ff8277' };
  const experience = $derived(value.experience);
  let picker: HTMLInputElement;
  let error = $state('');
  let status = $state('');

  function update(patch: Partial<Pick<Preset['experience'], keyof typeof choices | 'palette'>>, name = value.name) {
    error = status = '';
    onchange({ ...value, name, experience: { ...experience, ...patch } });
  }

  async function load(file?: File) {
    if (!file) return;
    picker.value = '';
    const previous = value;
    try {
      if (file.size > 1024*1024) throw new Error('Oversized file');
      const preset = parsePreset(await file.text());
      if (previous !== value) return;
      const { layout, style, grouping, palette } = preset.experience;
      error='';
      onchange({schema:value.schema,name:preset.name,experience:{...experience,layout,style,grouping,palette},
        ...(preset.materials ? {materials:preset.materials} : {})});
      status = `Imported ${preset.name}`;
    } catch {
      status = '';
      error = 'Could not import this file. Choose a valid graph preset JSON file.';
    }
  }

  function save() {
    error = status = '';
    try {
      const blob = new Blob([serializePreset(value)], { type: 'application/json' });
      const link = document.createElement('a');
      link.download = `${value.name.trim().replace(/[^a-z0-9_-]+/gi, '-') || 'experience'}.json`;
      link.href = URL.createObjectURL(blob);
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    } catch {
      error = 'Could not export this preset. Check its name and settings.';
    }
  }
</script>

<details>
  <summary>Edit experience <span>{value.name || 'Untitled'} · {experience.layout} / {experience.style}</span></summary>
  <div class="controls">
    <label>Preset name
      <input type="text" required maxlength="200" value={value.name} oninput={e => update({}, e.currentTarget.value)} />
    </label>
    {#each Object.entries(choices) as [field, options]}
      <label>{field}
        <select value={experience[field as keyof typeof choices] ?? 'group'} onchange={e => update({ [field]: e.currentTarget.value })}>
          {#each options as option}<option value={option}>{option}</option>{/each}
        </select>
      </label>
    {/each}
  </div>
  <div class="bar">
    <div class="palette" role="group" aria-label="State colors">
      {#each Object.entries(colors) as [state, fallback]}
        <label>
          <input type="color" value={experience.palette?.[state] ?? fallback}
            oninput={e => update({ palette: { ...experience.palette, [state]: e.currentTarget.value } })} />
          {state}
        </label>
      {/each}
    </div>
    <input hidden type="file" accept=".json,application/json" bind:this={picker} onchange={() => load(picker.files?.[0])} />
    <button type="button" onclick={() => picker.click()}>Import JSON</button>
    <button type="button" disabled={!value.name.trim()} onclick={save}>Export JSON</button>
    <button type="button" onclick={() => { error = ''; status = 'Experience reset'; onreset(); }}>Reset</button>
  </div>
  <div role="status">{status}</div>
  {#if error}<div role="alert">{error}</div>{/if}
</details>

<style>
  details {
    color-scheme: dark;
    color: var(--muted, #a5bdcf);
    background: linear-gradient(105deg, #102d37, #0c1d2b 50%, #101d33);
    border-bottom: 1px solid var(--stroke, #263e50);
    padding: 0 var(--gutter, 1rem);
    font-size: .75rem;
    overflow-wrap: anywhere;
  }
  summary { padding: .625rem 0; color: var(--mint, #74f6d2); font-weight: 650; cursor: pointer; }
  summary span { margin-left: .75rem; color: #c1d9e9; font: .75rem var(--font-mono, monospace); }
  .controls, .bar, .palette { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
  .controls, .bar, [role='alert'], [role='status']:not(:empty) { padding-bottom: .75rem; }
  label, select { text-transform: capitalize; }
  .controls label { display: grid; gap: .25rem; flex: 1 1 8rem; min-width: 0; }
  .controls label:first-child { flex: 2 1 12rem; }
  button, input, select {
    box-sizing: border-box;
    min-width: 0;
    min-height: 2.125rem;
    border: 1px solid #486478;
    border-radius: .375rem;
    padding: .375rem .625rem;
    background: #12283a;
    color: #e0effb;
    font: 550 .8125rem/1.4 var(--font-sans, system-ui);
    cursor: pointer;
  }
  input[type='text'] { cursor: text; }
  .palette { margin-right: auto; gap: .25rem .75rem; }
  .palette label { display: flex; align-items: center; gap: .3rem; cursor: pointer; }
  input[type='color'] { width: 1.75rem; min-height: 1.75rem; padding: 2px; }
  :is(button:enabled, input, select):hover { border-color: #7196ac; background: #19394d; }
  :focus-visible { outline: 2px solid #a1ecff; outline-offset: 2px; }
  button:disabled { opacity: .6; cursor: default; }
  [role='alert'] { color: #ffaba3; }
</style>
