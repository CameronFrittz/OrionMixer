<script lang="ts">
  import type { AfxEffect } from "../api";

  let {
    effects,
    title,
    onpick,
    onclose,
  }: {
    effects: AfxEffect[];
    title: string;
    onpick: (e: AfxEffect) => void;
    onclose: () => void;
  } = $props();

  // the five effects whose loads Antelope-Ctl captured and tested on hardware
  const TESTED = new Set(["memory_brigade", "instinct", "deesser", "turboensembler", "bbdchorus"]);
  let query = $state("");
  // effects that can be loaded today first, then the rest of the catalog by category
  const groups = $derived.by(() => {
    const q = query.trim().toLowerCase();
    const list = effects.filter((e) => !q || e.name.toLowerCase().includes(q) || e.category.toLowerCase().includes(q));
    const out = new Map<string, AfxEffect[]>();
    for (const e of [...list].sort((a, b) => Number(b.loadable) - Number(a.loadable) || a.name.localeCompare(b.name))) {
      const key = e.loadable ? "Available" : e.category;
      out.set(key, [...(out.get(key) ?? []), e]);
    }
    return [...out.entries()].sort(([a], [b]) => (a === "Available" ? -1 : b === "Available" ? 1 : a.localeCompare(b)));
  });
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="scrim" onclick={onclose}>
  <div class="picker" role="dialog" aria-modal="true" aria-label="Choose an effect" tabindex="-1" onclick={(e) => e.stopPropagation()}>
    <div class="pk-head">
      <h2>{title}</h2>
      <!-- svelte-ignore a11y_autofocus -->
      <input placeholder="Search effects" bind:value={query} autofocus onkeydown={(e) => e.key === "Escape" && onclose()} />
    </div>
    <div class="pk-list">
      {#each groups as [group, list] (group)}
        <h3>{group}</h3>
        {#each list as e (e.id)}
          <button class="pk-item" disabled={!e.loadable} onclick={() => e.loadable && onpick(e)}
            title={e.loadable ? "" : "Not decoded yet: loading this effect hasn't been captured"}>
            <span>{e.name}</span>
            {#if e.loadable}<small>{e.category}{TESTED.has(e.id) ? "" : " · untested"}</small>{:else}<small>Not yet supported</small>{/if}
          </button>
        {/each}
      {:else}
        <p class="muted">No effects match.</p>
      {/each}
    </div>
  </div>
</div>

<style>
  .scrim {
    position: fixed;
    inset: 0;
    z-index: 10;
    display: grid;
    place-items: center;
    background: #0009;
  }
  .picker {
    width: min(480px, 92vw);
    max-height: 76vh;
    display: flex;
    flex-direction: column;
    border-radius: 10px;
    background: var(--panel);
    box-shadow: 0 20px 60px #000c;
    overflow: hidden;
  }
  .pk-head {
    padding: 16px 16px 10px;
    border-bottom: 1px solid #ffffff0d;
  }
  .pk-head h2 {
    margin: 0 0 10px;
    font: 600 18px/1 var(--legend);
  }
  .pk-head input {
    width: 100%;
    box-sizing: border-box;
    height: 32px;
    padding: 0 10px;
    border: 1px solid #2f3740;
    border-radius: 5px;
    background: #12161b;
    color: var(--ink-1);
    font: inherit;
  }
  .pk-list {
    overflow-y: auto;
    padding: 6px 8px 12px;
  }
  .pk-list h3 {
    margin: 12px 8px 4px;
    font: 600 12px/1 var(--legend);
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--ink-3);
  }
  .pk-item {
    width: 100%;
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    padding: 7px 8px;
    border: 0;
    border-radius: 4px;
    background: none;
    color: var(--ink-1);
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .pk-item:hover:not(:disabled) {
    background: #ffffff0a;
  }
  .pk-item small {
    color: var(--ink-3);
  }
  .pk-item:disabled {
    color: var(--ink-3);
    opacity: 0.6;
  }
  .muted {
    margin: 8px;
    font-size: 13px;
    color: var(--ink-3);
  }
</style>
