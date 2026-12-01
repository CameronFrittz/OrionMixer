<script lang="ts">
  import Fader from "./Fader.svelte";
  import Bar from "./Bar.svelte";
  import { fader, inv96, type SourceOption, type Strip, type StripRoute } from "../api";

  let {
    strip,
    name,
    master = false,
    meter = null,
    showSend,
    faderMax,
    panRange,
    anySolo,
    onedit,
    route = null,
    sources = [],
    inserts = null,
    busy = false,
    onsource,
    onaddinsert,
    onopeninsert,
  }: {
    strip: Strip;
    name: string;
    master?: boolean;
    meter?: number | null;
    showSend: boolean;
    faderMax: number;
    panRange: [number, number];
    anySolo: boolean;
    onedit: (patch: Partial<Strip>) => void;
    /** UA-style input and inserts; omitted on the mix output strip */
    route?: StripRoute | null;
    sources?: SourceOption[];
    inserts?: string[] | null;
    busy?: boolean;
    onsource?: (key: string) => void;
    onaddinsert?: () => void;
    onopeninsert?: (index: number) => void;
  } = $props();

  const groups = $derived(
    [...new Set(sources.map((o) => o.group))].map((g) => [g, sources.filter((o) => o.group === g)] as const),
  );

  const panLabel = (p: number) => (p === 0 ? "C" : p < 0 ? `L${-p}` : `R${p}`);
  // dimmed when muted, or when another strip is soloed and this one isn't
  const quiet = $derived(strip.mute || (anySolo && !strip.solo && !master));
</script>

<div class="strip" class:master class:quiet>
  <div class="name" title={name}>{name}</div>

  {#if route && onsource}
    <select
      class="src"
      class:varies={route.varies}
      disabled={busy}
      aria-label="{name} input"
      title={route.varies ? "Each mix listens to a different input here. Picking one sets all four mixes." : "Input (all mixes)"}
      value={route.varies ? "" : route.input}
      onchange={(e) => onsource((e.currentTarget as HTMLSelectElement).value)}
    >
      {#if route.varies}<option value="" disabled>Varies</option>{/if}
      {#each groups as [group, opts] (group)}
        <optgroup label={group}>
          {#each opts as o (o.key)}<option value={o.key}>{o.label}</option>{/each}
        </optgroup>
      {/each}
    </select>
  {/if}

  {#if inserts && onaddinsert}
    <div class="inserts" aria-label="{name} inserts">
      {#each inserts.slice(0, 3) as fx, i (i)}
        <button class="ins" title="{fx} (open in Effects)" onclick={() => onopeninsert?.(i)}>{fx}</button>
      {/each}
      {#if inserts.length > 3}
        <button class="ins more" onclick={() => onopeninsert?.(3)}>+{inserts.length - 3} more</button>
      {/if}
      {#if inserts.length < 8}
        <button class="ins add" disabled={busy} title="Add an insert effect" onclick={onaddinsert}>+</button>
      {/if}
    </div>
  {/if}

  {#if !master}
    <Bar
      label="{name} pan"
      bipolar
      min={panRange[0]}
      max={panRange[1]}
      value={strip.pan}
      display={panLabel(strip.pan)}
      onchange={(pan) => onedit({ pan })}
    />
  {:else}
    <div class="spacer"></div>
  {/if}

  <div class="fader-area">
    <Fader
      label="{name} level"
      pos={fader.toPos(strip.fader, faderMax)}
      {meter}
      onchange={(p) => onedit({ fader: fader.fromPos(p, faderMax) })}
    />
  </div>
  <div class="db">{fader.label(strip.fader, faderMax)}</div>

  <div class="buttons">
    <button class="mute" aria-pressed={strip.mute} onclick={() => onedit({ mute: !strip.mute })}>M</button>
    {#if !master}
      <button class="solo" aria-pressed={strip.solo} onclick={() => onedit({ solo: !strip.solo })}>S</button>
    {/if}
  </div>

  {#if showSend}
    <Bar
      label="{name} reverb send"
      min={0}
      max={96}
      value={96 - strip.send}
      reset={0}
      display={inv96.label(strip.send)}
      onchange={(v) => onedit({ send: 96 - v })}
    />
  {/if}
</div>

<style>
  .strip {
    display: flex;
    flex-direction: column;
    gap: 8px;
    width: 76px;
    flex: none;
    padding: 10px 6px 10px;
    background: linear-gradient(to bottom, var(--panel-hi), var(--panel));
    border-radius: 6px;
    box-shadow: inset 0 1px 0 #ffffff0d;
  }
  .strip.master {
    width: 84px;
    background: linear-gradient(to bottom, color-mix(in oklab, var(--mix) 16%, var(--panel-hi)), var(--panel));
  }
  .strip.quiet .fader-area,
  .strip.quiet .db {
    opacity: 0.45;
  }
  .name {
    font: 600 14px/1 var(--legend);
    color: var(--ink-1);
    text-align: center;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    padding-bottom: 6px;
    border-bottom: 2px solid var(--mix);
  }
  .src {
    width: 100%;
    height: 22px;
    padding: 0 2px;
    border: 0;
    border-radius: 3px;
    background: #12161b;
    color: var(--ink-1);
    font: 600 12.5px/1 var(--legend);
    cursor: pointer;
    box-shadow: inset 0 0 0 1px #ffffff0f;
  }
  .src.varies {
    color: var(--hot);
  }
  .src:focus-visible {
    outline: 2px solid var(--mix);
  }
  .inserts {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-height: 70px;
  }
  .ins {
    flex: none;
    height: 20px;
    padding: 0 5px;
    font: 600 11.5px/1 var(--legend);
    text-align: left;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    color: #e7dcff;
    background: linear-gradient(#2c2540, #241f34);
    box-shadow: inset 2px 0 0 #b48df0;
  }
  .ins.more {
    color: var(--ink-2);
    background: #1a1f26;
    box-shadow: none;
  }
  .ins.add {
    text-align: center;
    color: #3d4650;
    background: none;
    box-shadow: inset 0 0 0 1px #2a313a;
  }
  .ins.add:hover:not(:disabled) {
    color: var(--ink-2);
  }
  .spacer {
    height: 18px;
  }
  .fader-area {
    flex: 1;
    min-height: 120px;
    transition: opacity 0.15s;
  }
  .db {
    font: 500 13px/1 var(--legend);
    text-align: center;
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
  .buttons {
    display: flex;
    gap: 4px;
  }
  button {
    flex: 1;
    height: 24px;
    border: 0;
    border-radius: 3px;
    font: 700 13px/1 var(--legend);
    color: var(--ink-2);
    background: #151a20;
    box-shadow: inset 0 1px 0 #ffffff12, 0 1px 2px #0008;
    cursor: pointer;
  }
  button:focus-visible {
    outline: 2px solid var(--mix);
    outline-offset: 1px;
  }
  .mute[aria-pressed="true"] {
    background: #c9463d;
    color: #fff;
    box-shadow: 0 0 10px #c9463d66;
  }
  .solo[aria-pressed="true"] {
    background: #e2c044;
    color: #1b1600;
    box-shadow: 0 0 10px #e2c04466;
  }
</style>
