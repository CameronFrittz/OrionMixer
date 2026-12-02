<script lang="ts">
  import Bar from "./Bar.svelte";
  import EffectPicker from "./EffectPicker.svelte";
  import type { AfxChainChange, AfxEffect, AfxState, EffectsSettings } from "../api";

  let {
    rack,
    busy,
    onchain,
    onparams,
    onlink,
    settings = null,
    onexperimental,
    onname,
    focus = null,
  }: {
    focus?: { ch: number; slot: number } | null;
    settings?: EffectsSettings | null;
    onexperimental?: (enabled: boolean) => void;
    onname?: (type: number, name: string) => void;
    rack: AfxState | null;
    busy: Set<number>;
    onchain: (c: AfxChainChange) => void;
    onparams: (channel: number, instance: number, values: Record<string, number>) => void;
    onlink: (pair: number, enabled: boolean) => void;
  } = $props();

  const CHANNELS = Array.from({ length: 32 }, (_, i) => i);
  const effects = $derived(rack?.effects ?? []);
  const byType = $derived(new Map(effects.filter((e) => e.type_id != null).map((e) => [e.type_id!, e])));
  const writable = $derived(rack?.writes_enabled !== false);

  const chainOf = (ch: number) => rack?.channels?.[String(ch)] ?? null;
  const linked = (ch: number) => rack?.links?.[ch >> 1] ?? null;

  // ---- selection / editor
  let selected = $state<{ ch: number; slot: number } | null>(null);
  // opened from a strip's insert: select that effect
  $effect(() => {
    if (focus) selected = { ...focus };
  });
  const selSlot = $derived(selected ? chainOf(selected.ch)?.[selected.slot] : null);
  const selEffect = $derived(selSlot && selSlot.type ? byType.get(selSlot.type) : undefined);
  const selValues = $derived(
    selSlot && selEffect?.panel ? rack?.parameters?.[String(selSlot.instance)] : undefined,
  );
  // Memory Cat is the one effect whose controls are decoded for writing.
  const editable = $derived(selEffect?.id === "memory_brigade" && !!selValues);

  function setParam(id: string, v: number) {
    if (!selected || !selSlot || !selValues) return;
    const values = { ...selValues, [id]: v };
    rack!.parameters![String(selSlot.instance)] = values; // optimistic
    onparams(selected.ch, selSlot.instance, values);
  }

  // ---- effect picker
  let picking = $state<{ ch: number; slot: number; replace: boolean } | null>(null);
  function pick(e: AfxEffect) {
    if (!picking || !e.loadable) return;
    const { ch, slot, replace } = picking;
    picking = null;
    onchain({ channel: ch, operation: replace ? "replace" : "load", slot, effect_id: e.id });
    selected = { ch, slot };
  }

  // ---- drag to reorder within a channel
  let drag = $state<{ ch: number; slot: number } | null>(null);
  let over = $state<{ ch: number; slot: number } | null>(null);
  function drop(ch: number, slot: number) {
    if (drag && drag.ch === ch && drag.slot !== slot) {
      onchain({ channel: ch, operation: "move", slot, source: drag.slot });
      if (selected?.ch === ch && selected.slot === drag.slot) selected = { ch, slot };
    }
    drag = over = null;
  }

  const name = (type: number) => byType.get(type)?.name ?? settings?.names?.[String(type)] ?? `Effect #${type}`;
  const inCatalog = (type: number) => effects.some((e) => e.type_id === type && !e.id.startsWith("type_"));
  let confirmExp = $state(false);
  const known = (type: number) => !!byType.get(type)?.loadable;
</script>

<div class="fx">
  {#if !rack?.available}
    <p class="placeholder">The effects rack appears here once the Orion is connected.</p>
  {:else}
    <div class="main">
      {#if !writable}
        <div class="warn" role="alert">
          An effect change didn't read back as written, so effect editing is paused to protect the Orion.
          Restart Orion Mixer to re-read the rack before trying again.
        </div>
      {/if}
      <p class="hint">
        32 AFX channels with 8 inserts each, running on the Orion's FPGA. A channel processes whatever is routed
        through it. Drag to reorder.
      </p>
      {#if settings && onexperimental}
        <div class="exp" class:on={settings.experimental}>
          {#if settings.experimental}
            <span><b>All effects: on.</b> Effects marked untested have never been loaded by this app on a real
              Orion. They load with their default settings; only Memory Cat's controls can be changed here.</span>
            <button onclick={() => onexperimental(false)}>Turn off</button>
          {:else if confirmExp}
            <span><b>Load effects that haven't been tested?</b> Only 5 effects have been loaded this way on real
              hardware. The others use the same command, but an untested load could be refused or hang the Orion
              until you power-cycle it. Try the first one with your monitors down.</span>
            <button class="go" onclick={() => ((confirmExp = false), onexperimental(true))}>Yes, turn on</button>
            <button onclick={() => (confirmExp = false)}>Cancel</button>
          {:else}
            <span>Only the 5 tested effects can be added. {settings.catalog_types - 5} more are known by name.</span>
            <button onclick={() => (confirmExp = true)}>Allow all effects…</button>
          {/if}
        </div>
      {/if}
      <div class="racks">
        {#each CHANNELS.filter((c) => c % 2 === 0) as left (left)}
          {@const on = linked(left)}
          <div class="pair" class:linked={on}>
            <button
              class="link"
              aria-pressed={on === true}
              disabled={!writable}
              title={on ? "Unlink AFX " + (left + 1) + "/" + (left + 2) : "Link as a stereo pair: edits apply to both"}
              onclick={() => onlink(left >> 1, !on)}
            >
              <svg viewBox="0 0 20 10" aria-hidden="true"><path d="M8 2H5a3 3 0 0 0 0 6h3M12 2h3a3 3 0 0 1 0 6h-3M7 5h6" /></svg>
              {on ? "Stereo" : "Link"}
            </button>
            <div class="cols">
              {#each [left, left + 1] as ch (ch)}
                {@const chain = chainOf(ch)}
                <div class="col" class:busy={busy.has(ch)} aria-label="AFX {ch + 1}">
                  <div class="colhead">AFX {ch + 1}</div>
                  {#if !chain}
                    <div class="unknown">Reading…</div>
                  {:else}
                    {#each chain as s, slot (slot)}
                      {#if s.type === 0}
                        <button
                          class="slot empty"
                          class:over={over?.ch === ch && over.slot === slot}
                          disabled={!writable || busy.has(ch)}
                          title="Add an effect"
                          ondragover={(e) => drag?.ch === ch && (e.preventDefault(), (over = { ch, slot }))}
                          ondrop={() => drop(ch, slot)}
                          onclick={() => (picking = { ch, slot, replace: false })}>+</button>
                      {:else}
                        <button
                          class="slot full"
                          class:locked={!known(s.type)}
                          class:sel={selected?.ch === ch && selected.slot === slot}
                          class:over={over?.ch === ch && over.slot === slot}
                          draggable={writable && known(s.type)}
                          title={known(s.type) ? name(s.type) : `${name(s.type)}: loaded by Antelope's software. Orion Mixer can't move or remove it yet.`}
                          ondragstart={() => (drag = { ch, slot })}
                          ondragend={() => (drag = over = null)}
                          ondragover={(e) => drag?.ch === ch && (e.preventDefault(), (over = { ch, slot }))}
                          ondrop={() => drop(ch, slot)}
                          onclick={() => (selected = { ch, slot })}>
                          {#if !known(s.type)}<span class="lock" aria-hidden="true">🔒</span>{/if}
                          <span class="nm">{name(s.type)}</span>
                        </button>
                      {/if}
                    {/each}
                  {/if}
                </div>
              {/each}
            </div>
          </div>
        {/each}
      </div>
    </div>

    <aside class="editor" aria-label="Effect editor">
      {#if !selected || !selSlot || selSlot.type === 0}
        <p class="muted">Select an effect to edit it, or click <b>+</b> on an empty slot to add one.</p>
      {:else}
        <div class="ed-head">
          <span class="where">AFX {selected.ch + 1} · slot {selected.slot + 1}</span>
          <h2>{name(selSlot.type)}</h2>
          {#if selEffect?.panel?.description}<p class="desc">{selEffect.panel.description}</p>{/if}
        </div>
        {#if editable && selEffect?.panel}
          <div class="controls">
            {#each selEffect.panel.controls as c (c.id)}
              {#if c.kind === "continuous"}
                <div class="ctl">
                  <span>{c.label}</span>
                  <Bar label={c.label} min={c.range?.[0] ?? 0} max={c.range?.[1] ?? 100}
                    value={selValues![c.id] ?? 0} display={String(selValues![c.id] ?? 0)}
                    disabled={!writable} onchange={(v) => setParam(c.id, v)} />
                </div>
              {:else}
                <div class="ctl">
                  <span>{c.label}</span>
                  <div class="seg" role="radiogroup" aria-label={c.label}>
                    {#each Object.values(c.options ?? {}) as label, i (label)}
                      <button role="radio" aria-checked={selValues![c.id] === i} disabled={!writable}
                        onclick={() => setParam(c.id, i)}>{label}</button>
                    {/each}
                  </div>
                </div>
              {/if}
            {/each}
          </div>
        {:else if known(selSlot.type)}
          <p class="muted">
            This effect runs on the Orion with its current settings. Its controls haven't been decoded yet, so
            they can't be changed here.
          </p>
        {:else}
          <p class="muted">
            {#if inCatalog(selSlot.type)}
              Loaded by Antelope's software. Turn on "Allow all effects" to move, remove or add this effect here.
            {:else}
              Orion Mixer doesn't know what effect type {selSlot.type} is. Name it, and with "Allow all effects"
              on you can add more of it, move it and remove it.
            {/if}
          </p>
          {#if !inCatalog(selSlot.type) && onname}
            {#key selSlot.type}
              <form class="namer" onsubmit={(e) => {
                e.preventDefault();
                onname(selSlot!.type, new FormData(e.currentTarget).get("n") as string);
              }}>
                <input name="n" maxlength="40" placeholder="e.g. FET-A76 compressor"
                  value={settings?.names?.[String(selSlot.type)] ?? ""} aria-label="Name for effect type {selSlot.type}" />
                <button>Save name</button>
              </form>
            {/key}
          {/if}
        {/if}
        {#if known(selSlot.type)}
          <div class="ed-actions">
            <button disabled={!writable || busy.has(selected.ch)}
              onclick={() => (picking = { ch: selected!.ch, slot: selected!.slot, replace: true })}>Replace…</button>
            <button class="danger" disabled={!writable || busy.has(selected.ch)}
              onclick={() => { onchain({ channel: selected!.ch, operation: "remove", slot: selected!.slot }); selected = null; }}>
              Remove
            </button>
          </div>
        {/if}
      {/if}
    </aside>
  {/if}

  {#if picking}
    <EffectPicker
      {effects}
      title="{picking.replace ? 'Replace with' : 'Add to'} AFX {picking.ch + 1} · slot {picking.slot + 1}"
      onpick={pick}
      onclose={() => (picking = null)}
    />
  {/if}
</div>

<style>
  .exp {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 12px;
    padding: 8px 12px;
    border-radius: 6px;
    background: #1b2027;
    font-size: 13px;
    color: var(--ink-2);
    max-width: 900px;
  }
  .exp.on {
    background: #2a2116;
    color: #f1dcb8;
  }
  .exp span {
    flex: 1;
  }
  .exp button,
  .namer button {
    flex: none;
    height: 26px;
    padding: 0 12px;
    border: 0;
    border-radius: 4px;
    background: var(--panel-hi);
    color: var(--ink-1);
    font: 600 13.5px/1 var(--legend);
    cursor: pointer;
  }
  .exp button.go {
    background: #e9a23b;
    color: #1a1206;
  }
  .namer {
    display: flex;
    gap: 6px;
    margin-top: 10px;
  }
  .namer input {
    flex: 1;
    min-width: 0;
    height: 26px;
    padding: 0 8px;
    border: 1px solid #2f3740;
    border-radius: 4px;
    background: #12161b;
    color: var(--ink-1);
    font: inherit;
  }
  .fx {
    --accent: #b48df0;
    height: 100%;
    display: grid;
    grid-template-columns: 1fr 320px;
    min-height: 0;
  }
  .placeholder {
    grid-column: 1 / -1;
    margin-top: 20vh;
    text-align: center;
    color: var(--ink-3);
  }
  .main {
    min-width: 0;
    overflow: auto;
    padding: 14px 18px;
    scrollbar-color: #39414b transparent;
  }
  .hint,
  .muted {
    margin: 0 0 12px;
    font-size: 13px;
    color: var(--ink-3);
  }
  .warn {
    margin-bottom: 12px;
    padding: 10px 12px;
    border-radius: 6px;
    background: #3a1c1a;
    color: #ffd9d4;
  }
  .racks {
    display: flex;
    gap: 10px;
    width: max-content;
  }
  .pair {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 6px;
    border-radius: 8px;
    border: 1px solid transparent;
  }
  .pair.linked {
    border-color: color-mix(in srgb, var(--accent) 50%, transparent);
    background: color-mix(in srgb, var(--accent) 5%, transparent);
  }
  .cols {
    display: flex;
    gap: 4px;
  }
  .col {
    width: 118px;
    display: flex;
    flex-direction: column;
    gap: 3px;
  }
  .col.busy {
    opacity: 0.55;
    pointer-events: none;
  }
  .colhead {
    font: 600 14px/1 var(--legend);
    color: var(--ink-2);
    padding: 2px 2px 4px;
  }
  .unknown {
    font-size: 12px;
    color: var(--ink-3);
  }
  .slot {
    height: 30px;
    border-radius: 4px;
    font: 600 13px/1 var(--legend);
    cursor: pointer;
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 0 8px;
    text-align: left;
  }
  .slot.empty {
    justify-content: center;
    border: 1px dashed #2f3740;
    background: none;
    color: #3d4650;
    font-size: 16px;
  }
  .slot.empty:hover:not(:disabled) {
    color: var(--ink-2);
    border-color: var(--ink-3);
  }
  .slot.full {
    border: 0;
    background: linear-gradient(#2c2540, #241f34);
    color: #e7dcff;
    box-shadow: inset 0 1px 0 #ffffff14, inset 3px 0 0 var(--accent);
  }
  .slot.full.locked {
    background: #1f242b;
    color: var(--ink-2);
    box-shadow: inset 0 1px 0 #ffffff0d;
    cursor: default;
  }
  .slot.sel {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .slot.over {
    box-shadow: inset 0 3px 0 var(--ink-1);
  }
  .nm {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .lock {
    font-size: 10px;
  }
  .link {
    align-self: center;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 22px;
    padding: 0 10px;
    border: 0;
    border-radius: 3px;
    background: #151a20;
    color: var(--ink-3);
    font: 600 12px/1 var(--legend);
    cursor: pointer;
  }
  .link svg {
    width: 16px;
    height: 8px;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.6;
    stroke-linecap: round;
  }
  .link[aria-pressed="true"] {
    background: var(--accent);
    color: #150f22;
  }
  .editor {
    padding: 18px;
    background: #171b21;
    border-left: 1px solid #000;
    overflow-y: auto;
  }
  .ed-head h2 {
    margin: 4px 0 6px;
    font: 700 22px/1.1 var(--legend);
  }
  .where {
    font: 600 13px/1 var(--legend);
    color: var(--accent);
    letter-spacing: 0.03em;
  }
  .desc {
    margin: 0 0 14px;
    font-size: 13px;
    color: var(--ink-2);
  }
  .controls {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .ctl > span {
    display: block;
    margin-bottom: 5px;
    font-size: 13px;
    color: var(--ink-2);
  }
  .seg {
    display: flex;
    gap: 2px;
    padding: 2px;
    border-radius: 5px;
    background: #12161b;
  }
  .seg button {
    flex: 1;
    height: 24px;
    border: 0;
    border-radius: 3px;
    background: none;
    color: var(--ink-3);
    font: 600 13px/1 var(--legend);
    cursor: pointer;
  }
  .seg button[aria-checked="true"] {
    background: var(--panel-hi);
    color: var(--ink-1);
  }
  .ed-actions {
    display: flex;
    gap: 6px;
    margin-top: 20px;
  }
  .ed-actions button {
    height: 28px;
    padding: 0 14px;
    border: 0;
    border-radius: 4px;
    background: #232a32;
    color: var(--ink-1);
    font: 600 14px/1 var(--legend);
    cursor: pointer;
  }
  .ed-actions .danger {
    background: #4a2320;
    color: #ffb4aa;
  }
  button:disabled {
    opacity: 0.4;
    cursor: default;
  }
</style>
