<script lang="ts">
  // The effect browser: category tabs, search, and a card per effect. Effects with a faceplate
  // show a small picture of it (Antelope's own art, served by the backend from their software
  // on this computer): the background first, then the whole faceplate with every control at
  // rest once the card scrolls into view (FacePreview); the others get a plain tile.
  import { onMount } from "svelte";
  import { afxPanelList, artUrl, TESTED_EFFECTS as TESTED } from "../api";
  import type { AfxEffect } from "../api";
  import FacePreview from "./FacePreview.svelte";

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

  let query = $state("");
  let tab = $state("All");
  let thumbs = $state<Map<number, string>>(new Map());
  let broken = $state<Set<number>>(new Set());
  /** whole faceplates that failed (no layout, missing pictures): the plain picture stays */
  let flat = $state<Set<number>>(new Set());

  onMount(() => {
    afxPanelList().then(
      (l) => (thumbs = new Map(l.panels.filter((p) => p.available && p.background).map((p) => [p.type_id, p.background!]))),
      () => {}, // no thumbnails, plain tiles
    );
  });

  const categories = $derived.by(() => {
    const n = new Map<string, number>();
    for (const e of effects) n.set(e.category, (n.get(e.category) ?? 0) + 1);
    return [...n.entries()].sort(([a], [b]) => a.localeCompare(b));
  });
  const tabs = $derived<[string, number][]>([["All", effects.length], ...categories]);
  // a search looks through every category
  const list = $derived.by(() => {
    const q = query.trim().toLowerCase();
    return effects
      .filter((e) => (q ? e.name.toLowerCase().includes(q) || e.category.toLowerCase().includes(q) : tab === "All" || e.category === tab))
      .sort((a, b) => Number(b.loadable) - Number(a.loadable) || a.name.localeCompare(b.name));
  });
  const thumb = (e: AfxEffect) => (e.type_id != null && !broken.has(e.type_id) ? thumbs.get(e.type_id) : undefined);
  const initials = (name: string) =>
    name.replace(/[^A-Za-z0-9 -]/g, "").split(/[\s-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  function choose(e: AfxEffect) {
    if (e.loadable) onpick(e);
  }
  function keys(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.stopPropagation();
      onclose();
    }
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="scrim" onclick={onclose}>
  <div class="picker" role="dialog" aria-modal="true" aria-label={title} tabindex="-1"
    onclick={(e) => e.stopPropagation()} onkeydown={keys}>
    <div class="pk-head">
      <h2>{title}</h2>
      <!-- svelte-ignore a11y_autofocus -->
      <input type="search" placeholder="Search effects" aria-label="Search effects" bind:value={query} autofocus
        onkeydown={(e) => {
          if (e.key === "Enter") {
            const first = list.find((x) => x.loadable);
            if (first) choose(first);
          }
        }} />
      <button class="close" aria-label="Close" title="Close (Esc)" onclick={onclose}>✕</button>
    </div>
    <div class="tabs" role="tablist" aria-label="Categories" class:searching={!!query.trim()}>
      {#each tabs as [name, n] (name)}
        <button role="tab" aria-selected={tab === name} onclick={() => ((tab = name), (query = ""))}>
          {name} <small>{n}</small>
        </button>
      {/each}
    </div>
    <div class="grid">
      {#each list as e (e.id)}
        {@const bg = thumb(e)}
        <button class="card" disabled={!e.loadable} onclick={() => choose(e)}
          title={e.loadable ? `Add ${e.name}` : "Not decoded yet: loading this effect hasn't been captured"}>
          <span class="art" class:plain={!bg}>
            {#if bg}
              <img src={artUrl(bg)} alt="" loading="lazy" draggable="false"
                onerror={() => e.type_id != null && (broken = new Set([...broken, e.type_id]))} />
              {#if e.type_id != null && !flat.has(e.type_id)}
                {@const t = e.type_id}
                <FacePreview type_id={t} onfail={() => !flat.has(t) && (flat = new Set([...flat, t]))} />
              {/if}
            {:else}
              <span class="mono" aria-hidden="true">{initials(e.name)}</span>
            {/if}
          </span>
          <span class="meta">
            <span class="nm">{e.name}</span>
            <span class="sub">
              {#if query.trim() || tab === "All"}<span>{e.category}</span>{/if}
              {#if !e.loadable}<span class="badge off">Not yet supported</span>
              {:else if !TESTED.has(e.id)}<span class="badge">Untested</span>{/if}
            </span>
          </span>
        </button>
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
    z-index: 30;
    display: grid;
    place-items: center;
    background: #000a;
    animation: fade 120ms ease-out;
  }
  @keyframes fade {
    from { opacity: 0; }
  }
  .picker {
    width: min(980px, 94vw);
    height: min(720px, 86vh);
    display: flex;
    flex-direction: column;
    border-radius: 10px;
    background: var(--panel);
    box-shadow: 0 20px 60px #000c;
    overflow: hidden;
    outline: none;
  }
  .pk-head {
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 14px 16px 10px;
  }
  .pk-head h2 {
    flex: 1;
    min-width: 0;
    margin: 0;
    font: 600 19px/1.1 var(--legend);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .pk-head input {
    width: 260px;
    height: 32px;
    padding: 0 10px;
    border: 1px solid #2f3740;
    border-radius: 5px;
    background: #12161b;
    color: var(--ink-1);
    font: inherit;
  }
  .pk-head input:focus-visible {
    outline: 2px solid #b48df0;
    outline-offset: 0;
  }
  .close {
    width: 32px;
    height: 32px;
    border: 0;
    border-radius: 5px;
    background: var(--panel-hi);
    color: var(--ink-2);
    cursor: pointer;
  }
  .tabs {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    padding: 0 16px 10px;
    border-bottom: 1px solid #ffffff0d;
  }
  .tabs button {
    height: 26px;
    padding: 0 10px;
    border: 0;
    border-radius: 13px;
    background: #12161b;
    color: var(--ink-2);
    font: 600 14px/1 var(--legend);
    cursor: pointer;
  }
  .tabs button small {
    margin-left: 3px;
    color: var(--ink-3);
    font-weight: 500;
  }
  .tabs button[aria-selected="true"] {
    background: #b48df0;
    color: #150f22;
  }
  .tabs button[aria-selected="true"] small {
    color: #150f22aa;
  }
  .tabs.searching button[aria-selected="true"] {
    background: #12161b;
    color: var(--ink-2);
  }
  .grid {
    flex: 1;
    overflow-y: auto;
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
    grid-auto-rows: max-content;
    align-content: start;
    gap: 10px;
    padding: 14px 16px 18px;
    scrollbar-color: #39414b transparent;
  }
  .card {
    display: flex;
    flex-direction: column;
    padding: 0;
    border: 1px solid #ffffff0d;
    border-radius: 6px;
    background: #14181d;
    color: var(--ink-1);
    font: inherit;
    text-align: left;
    cursor: pointer;
    overflow: hidden;
    transition: transform 120ms ease-out, border-color 120ms, box-shadow 120ms;
  }
  .card:hover:not(:disabled) {
    transform: translateY(-2px);
    border-color: #b48df080;
    box-shadow: 0 6px 18px #0008;
  }
  .card:focus-visible {
    outline: 2px solid #b48df0;
    outline-offset: 1px;
  }
  .card:disabled {
    cursor: default;
    opacity: 0.45;
  }
  .art {
    position: relative;
    display: grid;
    place-items: center;
    flex: none;
    width: 100%;
    aspect-ratio: 908 / 215;
    background: #000;
    overflow: hidden;
  }
  .art img {
    display: block;
    width: 100%;
    height: auto;
    aspect-ratio: 908 / 215;
    object-fit: cover;
  }
  .art.plain {
    background:
      repeating-linear-gradient(90deg, #ffffff05 0 1px, transparent 1px 3px),
      linear-gradient(180deg, #353b43, #1f2328);
  }
  .mono {
    font: 700 20px/1 var(--legend);
    letter-spacing: 0.1em;
    color: #d3d8de;
    text-shadow: 0 -1px 0 #000c;
  }
  .meta {
    display: flex;
    flex-direction: column;
    gap: 3px;
    padding: 8px 10px 9px;
  }
  .nm {
    font: 600 15px/1.1 var(--legend);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sub {
    display: flex;
    align-items: center;
    gap: 6px;
    min-height: 16px;
    font-size: 12px;
    color: var(--ink-3);
  }
  .badge {
    padding: 2px 6px;
    border-radius: 3px;
    background: #2a2116;
    color: #f1dcb8;
    font: 600 11px/1 var(--legend);
    letter-spacing: 0.03em;
  }
  .badge.off {
    background: #22272e;
    color: var(--ink-3);
  }
  .muted {
    grid-column: 1 / -1;
    margin: 8px;
    font-size: 13px;
    color: var(--ink-3);
  }
</style>
