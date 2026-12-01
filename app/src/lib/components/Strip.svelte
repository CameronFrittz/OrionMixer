<script lang="ts">
  import Fader from "./Fader.svelte";
  import Bar from "./Bar.svelte";
  import { fader, inv96, type Strip } from "../api";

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
  } = $props();

  const panLabel = (p: number) => (p === 0 ? "C" : p < 0 ? `L${-p}` : `R${p}`);
  // dimmed when muted, or when another strip is soloed and this one isn't
  const quiet = $derived(strip.mute || (anySolo && !strip.solo && !master));
</script>

<div class="strip" class:master class:quiet>
  <div class="name" title={name}>{name}</div>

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
    display: grid;
    grid-template-rows: auto auto 1fr auto auto auto;
    gap: 8px;
    width: 68px;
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
  .spacer {
    height: 18px;
  }
  .fader-area {
    min-height: 0;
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
