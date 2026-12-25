// Test-only independent DOM realization of local Ozma intent. No server or real project data.
const { firefox, chromium } = require('../web/node_modules/playwright');
const { spawn } = require('node:child_process');
const readline = require('node:readline');
const path = require('node:path');
const assert = require('node:assert/strict');

function present({ application, intent, view }) {
  if (application.app_id !== intent.application.id || application.revision !== intent.application.revision)
    throw Error('stale application');
  const main = document.querySelector('main');
  main.replaceChildren();
  const add = (parent, tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    parent.append(node);
    return node;
  };
  let pending = false;
  const emit = async (slot, value) => {
    if (pending || !(slot in application.state)) return;
    pending = true;
    await window.localInput({schema:'org.ozma.interaction/1',app_id:application.app_id,
      revision:application.revision,kind:'local',slot,value});
  };
  add(main, 'h1', view.title);
  add(main, 'p', 'Disposable example · no production effects');
  for (const slot of ['filter', 'draft']) {
    if (!application.state[slot]) continue;
    if (!intent.controls.some(c => c.target === slot && c.activation === 'absolute'))
      throw Error('missing field binding');
    const form = add(main, 'form');
    const label = add(form, 'label', slot === 'draft' ? view.input.label : 'Filter');
    const input = add(label, 'input');
    input.value = slot === 'draft' ? view.input.value : view.search;
    if (slot === 'draft') input.oninput = () => {
      for (const button of list.querySelectorAll('button')) button.disabled = true;
    };
    input.maxLength = application.state[slot].value.maxLength;
    add(form, 'button', slot === 'draft' ? 'Submit draft' : 'Apply filter');
    form.onsubmit = event => {event.preventDefault(); emit(slot,input.value);};
  }
  const groups = new Map();
  const list = add(main,'div');
  list.className = view.layout === 'board' ? 'board' : '';
  let initial;
  for (const row of view.rows) {
    if (!application.state.selection.value.enum.includes(row.id) ||
        !intent.controls.some(c => c.target === row.id && c.activation === 'discrete'))
      throw Error('missing control binding');
    if (!groups.has(row.group)) {
      const section = add(list,'section');
      if (row.group) add(section,'h2',row.group);
      groups.set(row.group, section);
    }
    const item = add(groups.get(row.group),'div');
    const button = add(item,'button',row.label);
    button.onclick = () => emit('selection', row.id);
    if (!initial || view.focus === row.id) initial = button;
    if (row.detail) {
      const detail = add(item, ['code','diff'].includes(view.layout) ? 'pre' : 'p', row.detail);
      detail.id = 'detail-' + row.id;
      button.setAttribute('aria-describedby', detail.id);
    }
  }
  add(main,'button','Back').onclick = () => emit('back',true);
  initial?.focus();
  document.body.dataset.revision = application.revision;
}

async function run() {
  const engine = process.argv.includes('--chromium') ? chromium : firefox;
  const browser = await engine.launch({headless:true,
    executablePath:engine === chromium ? process.env.OZAGIA_TEST_CHROMIUM : undefined,
    args:engine === chromium ? ['--disable-background-networking'] : []});
  const child = spawn(process.env.PYTHON || path.resolve(__dirname, '../.venv/bin/python'),
    [path.resolve(__dirname,'native_browser_trace.py')], {stdio:['pipe','pipe','inherit']});
  const lines = readline.createInterface({input:child.stdout})[Symbol.asyncIterator]();
  const next = async () => JSON.parse((await lines.next()).value);
  let state, events = 0, checks = 0;
  try {
    const page = await browser.newPage({viewport:{width:1024,height:768}, offline:true});
    page.setDefaultTimeout(5000);
    await page.setContent(`<!doctype html><html lang="en"><head><title>Ozagia test</title>
      <style>body{font:1rem sans-serif;color:#102433;overflow-wrap:anywhere}button,input{font:inherit;max-width:100%;box-sizing:border-box;min-height:36px}pre{white-space:pre-wrap}.board{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr))}section{min-width:0;padding:8px}button:focus{outline:3px solid #005847}</style></head><body><main></main></body></html>`);
    await page.addScriptTag({path:require.resolve('../web/node_modules/axe-core/axe.min.js')});
    const render = async () => {state = await next(); await page.evaluate(present,state);};
    await page.exposeFunction('localInput', async event => {
      child.stdin.write(JSON.stringify(event)+'\n');
      await render();
      events++;
    });
    const act = async fn => {
      const old = state.application.revision;
      await fn();
      await page.waitForFunction(rev => document.body.dataset.revision !== rev,old,{timeout:20000});
    };
    const select = async name => {
      try { await act(() => page.getByRole('button',{name,exact:true}).click()); }
      catch (error) { throw new Error(`Failed to activate ${name} on ${state.view.title}`, {cause:error}); }
    };
    const audit = async () => {
      for (const width of [1024, 320]) {
        await page.setViewportSize({width,height:720});
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        const violations = await page.evaluate(async () => (await axe.run(document, {
          runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}
        })).violations.map(v => v.id));
        assert.deepEqual(violations,[]);
        checks++;
      }
    };
    await render(); await audit();
    await select('Needs you');
    assert.deepEqual(state.effects,{decisions:0,attempts:0});
    const stale = {schema:'org.ozma.interaction/1',app_id:state.application.app_id,
      revision:state.application.revision,kind:'local',slot:'selection',value:state.view.rows[1].id};
    await act(() => page.getByRole('button',{name:/check-tests/}).press('Enter'));
    await select('Review rejection'); await audit();
    assert.deepEqual(state.effects,{decisions:0,attempts:0});
    await select('Confirm rejection');
    assert.deepEqual(state.effects,{decisions:1,attempts:0});
    child.stdin.write(JSON.stringify(stale)+'\n');
    assert.deepEqual(await next(),{rejected:true});
    assert.deepEqual(await next(),state);
    await select('Return to queue');
    assert.match(state.view.rows[0].label,/review-source/);
    await select('Back'); await select('Projects'); await audit();
    await page.getByRole('textbox').fill('installation');
    await select('Apply filter');
    assert.equal(state.view.rows.filter(r => r.group !== 'View').length,1);
    assert(state.view.rows.some(r => r.label === 'New task'));
    await select('Review installation instructions');
    await select('Custom: Milestone…');
    await page.getByRole('textbox').fill('Draft 2');
    await select('Submit draft');
    assert(!JSON.stringify(state.intent).includes('Draft 2'));
    await select('Approve set_milestone: Draft 2');
    await select('Custom: Task comment…');
    await page.getByRole('textbox').fill('Check on Linux');
    await select('Submit draft'); await audit();
    await select('Approve add_comment: Check on Linux');
    await select('Human change history');
    assert(state.view.rows[0].detail.endsWith('Check on Linux'));
    await select('Back');
    await select('Custom: Iteration name (1–64 characters)…');
    await page.getByRole('textbox').fill('Sprint A'); await select('Submit draft');
    await select('Approve Iteration: Sprint A');
    await select('Custom: Estimate in whole points (0–999)…');
    await page.getByRole('textbox').fill('3'); await select('Submit draft');
    await select('Approve estimate: 3 points');
    await select('Custom: Labels (comma-separated)…');
    await page.getByRole('textbox').fill('Access, Docs'); await select('Submit draft');
    await select('Approve labels: Access, Docs');
    await select('Custom: Parent task ID…');
    await page.getByRole('textbox').fill('review'); await select('Submit draft');
    assert(state.view.title.includes('cycle'));
    await page.getByRole('textbox').fill('release'); await select('Submit draft');
    await select('Approve parent: release');
    assert(state.view.rows.some(r => r.label === 'Inspect parent: release'));
    await select('Back');
    assert(state.view.rows.some(row => row.detail.includes('Draft 2')));
    await page.getByRole('textbox').fill(''); await select('Apply filter');
    await select('Project notifications'); await audit();
    await select('Subscriptions'); await audit();
    await select('Mute · Comments'); await select('Return to inbox');
    assert(!state.view.rows.some(r => r.label.includes('Comment added')));
    await select('Subscriptions'); await select('Subscribe · Comments'); await select('Return to inbox');
    assert(state.view.rows.some(r => r.label.includes('Comment added')));
    await select('Unread · Estimate changed'); await select('Open task');
    assert(state.view.title.includes('Review installation instructions'));
    await select('Back'); await select('Mark read'); await select('Show unread only');
    assert(!state.view.rows.some(r => r.label.includes('Estimate changed')));
    await select('Back');
    await select('Iteration capacity'); await select('Sprint A · publish');
    await select('Set capacity…'); await page.getByRole('textbox').fill('2');
    await select('Submit draft'); await audit();
    assert(state.view.rows.some(r => r.detail.includes('Over capacity by at least 1')));
    await select('Confirm capacity');
    assert(state.view.rows[0].label === 'Capacity · 2');
    await select('Back'); await select('Back');
    await select('Saved views and filters'); await select('Filter by text…');
    await page.getByRole('textbox').fill('installation'); await select('Submit draft');
    await select('Saved views and filters'); await select('Save current view…');
    await page.getByRole('textbox').fill('Install tasks'); await select('Submit draft');
    await select('Saved views and filters'); await select('Clear filters');
    assert(state.view.rows.some(r => r.label === 'Publish approved instructions'));
    await select('Saved views and filters'); await audit(); await select('Restore Install tasks');
    assert(!state.view.rows.some(r => r.label === 'Publish approved instructions'));
    await select('Back');
    for (const name of ['Sessions','Code','Changes','Inference','Settings','Linked delivery']) {
      await select(name);
      assert(!state.view.title.includes('unavailable'));
      await audit();
      if (name === 'Sessions') {
        await select('Inspect parser regression · issue 100'); await select('Fork session');
        await page.getByRole('textbox').fill('Check grammar for a second parser');
        await select('Submit draft'); await audit();
        assert(state.view.rows[0].detail.includes('issue 100'));
        await select('Confirm reviewed text');
        assert(state.view.rows.some(r => r.label === 'Allow once'));
        await select('Deny tool'); await select('Back');
        await select('Start session'); await select('Confirm reviewed text');
        await select('Allow once and checkpoint'); await audit();
        await select('Restore checkpoint and continue'); await select('Confirm');
        await select('Allow once');
        assert(JSON.stringify(state.view).includes('Checkpoint complete'));
        await select('Back');
        await select('Start session');
        await page.getByRole('textbox').fill('Total ledger');
        await select('Submit draft'); await select('Confirm reviewed text');
        await select('Allow once and checkpoint'); await audit();
        await select('Restart sandbox worker'); await audit();
        await select('Confirm · Restart sandbox worker');
        assert(state.view.title.includes('Sandbox worker restarted'));
        await select('Restore checkpoint and continue'); await select('Confirm');
        assert(JSON.stringify(state.view).includes('ledger.txt'));
        await select('Allow once');
        assert(JSON.stringify(state.view).includes('155'));
        await select('Back');
      }
      if (name === 'Code') {
        await select('Search symbols');
        await page.getByRole('textbox').fill('price');
        await select('Submit draft'); await audit();
        await select('tests/test_calc.py::test_price'); await select('Back');
        assert.equal(state.view.input.value,'price');
        await select('Back');
      }
      if (name === 'Changes') {
        await select('Shared review rehearsal');
        for (const [actor, action] of [['Bea','Approve'],['Cy','Request changes']]) {
          await select(actor+' · Reviewer'); await select('Add harvest instructions · open');
          await select(action); await select('Confirm · '+action);
          if (actor === 'Cy') {
            await select('Review status'); await audit();
            assert(state.view.rows[0].detail.includes('Changes requested by cy'));
            await select('Back');
          }
          await select('Back'); await select('Back');
        }
        await select('Revise as Ada');
        await page.getByRole('textbox').fill('Check fruit before picking.');
        await select('Submit draft'); await select('Propose revised instructions');
        await select('Confirm · Propose revised instructions');
        await select('Run fixture check'); await select('Confirm · Run fixture check');
        for (const actor of ['Bea · Reviewer', 'Cy · Reviewer', 'Local integrator']) {
          await select(actor);
          const integrating = actor === 'Local integrator';
          await select('Revise harvest instructions · ' + (integrating ? 'accepted' : 'open'));
          if (actor === 'Bea · Reviewer') {
            await select('Review changes'); await audit();
            const changed = state.view.rows.find(r => r.label.includes('file:README.md'));
            assert(changed.detail.includes('Check fruit before picking.'));
            await select(changed.label); await audit();
            assert(state.view.rows.some(r => r.label.startsWith('After') && r.detail.includes('Check fruit before picking.')));
            await select('Back'); await select('Back');
            await select('Comment on file:README.md');
            await page.getByRole('textbox').fill('Check the revised instruction.');
            await select('Submit draft'); await audit();
            assert(state.view.rows.some(r => r.detail.includes('Check the revised instruction.')));
            await select('Resolve'); await select('Back');
          }
          const op = integrating ? 'Create new local Pack' : 'Approve';
          await select(op); await select('Confirm · '+op);
          if (integrating) assert(state.view.rows.some(r => r.label === 'Verified local Pack'));
          await select('Back'); await select('Back');
        }
        await select('Back');
      }
      if (name === 'Settings') {
        await select('Release readiness'); await audit();
        assert(state.view.title.includes('U4 blocked'));
        await select('W · General workers'); await select('Inspect Live inference'); await audit();
        assert(state.view.rows.some(r => r.detail.includes('Isolated Ollama') && r.detail.includes('no replay')));
        await select('Back'); await select('Back');
        await select('Inspect startup evidence'); await audit();
        assert(state.view.rows.some(r => r.label === 'Manifest not checked'));
        await select('Return to release readiness');
        await select('Return to settings');
      }
      if (name === 'Inference') {
        await select('Compare routing scenarios'); await audit();
        await select('Pin · cloud/fast');
        assert(state.view.rows.some(r => r.group === 'Scenario B' && r.label === 'blocked'));
        await select('Back');
        await select('Loopback inference read'); await select('Return reply');
        await select('Review loopback read'); await audit();
        await select('Confirm one loopback read');
        assert(state.view.rows.some(r => r.detail.includes('Held 0.6')));
        await select('Back'); await select('Budget and recovery');
        await select('Recover loopback read'); await audit();
        await select('Check endpoint receipt');
        assert(state.view.rows.some(r => r.detail.includes('Held 0 · actual 0.20')));
        await select('Back');
      }
      if (name === 'Linked delivery') {
        await select('Inspect linked session');
        assert(JSON.stringify(state.view).includes('Investigate identifier rules for issue 42'));
        await select('Back');
        await select('Explore parser impact');
        assert(JSON.stringify(state.view).includes('test_parser.py::test_name'));
        await select('Back');
        for (const actor of ['Bea', 'Cy']) {
          await select('Review as '+actor);
          await select('Approve'); await select('Confirm · Approve'); await select('Back');
        }
        await select('Inspect integration'); await select('Create new local Pack');
        await select('Confirm · Create new local Pack'); await select('Back');
        await select('Verify integration receipt'); await select('Record on issue 42');
        await audit(); await select('Confirm recording');
        assert(state.view.rows.some(r => r.label === 'Recorded on issue 42'));
        await select('Back');
        await select('Inspect Git publication'); await select('Publish to disposable main');
        await audit(); await select('Confirm · Publish to disposable main');
        assert(state.view.rows[0].detail.includes('Published commit:'));
        await select('Back');
        await select('Inspect disposable remote'); await audit();
        await select('Push and simulate lost reply'); await select('Confirm · Push and simulate lost reply');
        assert(state.view.title.includes('reply unavailable'));
        await select('Reconcile remote main'); await audit(); await select('Confirm · Reconcile remote main');
        assert(state.view.title.includes('Verified remote main'));
        await select('Back');
        await select('Local releases');
        await page.getByRole('textbox').fill('v1.2.3');
        await select('Submit draft'); await select('Create local tag v1.2.3');
        await audit(); await select('Confirm · Create local tag v1.2.3');
        assert(state.view.title.includes('Verified release'));
        await select('Sign release evidence'); await audit(); await select('Confirm · Sign release evidence');
        assert(state.view.rows.some(r => r.label === 'Verified release attestation'));
        await select('Return to releases'); await select('v1.2.3');
        assert(state.view.rows.some(r => r.label === 'Verified release attestation'));
        assert(state.view.rows[0].detail.includes('Pack SHA-256:'));
        await select('Back'); await select('Back');
      }
      await select('Back');
    }
    console.log(JSON.stringify({[engine.name()]:browser.version(),events,checks,effects:state.effects,stale:'refused'}));
  } finally {
    child.stdin.end();
    await browser.close();
  }
}
run().catch(e => { console.error(e); process.exitCode=1; });
