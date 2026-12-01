<script lang="ts">
  import Bar from "./Bar.svelte";
  import type { ReverbInfo, SharedReverb } from "../api";

  let {
    info,
    mix,
    onparam,
    onenable,
    shared = null,
    viewMix = 0,
    onshared,
  }: {
    shared?: SharedReverb | null;
    /** the mix tab on screen (0-based); `mix` is the reverb being edited */
    viewMix?: number;
    onshared?: (enabled: boolean) => void;
    info: ReverbInfo | null;
    mix: number;
    onparam: (param: string, value: number) => void;
    onenable: (on: boolean) => void;
  } = $props();

  const NAMES: Record<string, string> = {
    room_size: "Room size",
    color: "Color",
    pre_delay: "Pre-delay",
    early_ref_gain: "Early reflections",
    late_ref_delay: "Late delay",
    richness: "Richness",
    reverb_time: "Decay",
    reverb_level: "Level",
  };
  const fmt = (p: string, v: number) => (p === "pre_delay" ? `${((v * 32) / 100).toFixed(1)} ms` : `${v}`);

  const record = $derived(info?.current?.[mix] ?? null);
  const usable = $derived(!!info?.available && mix === info.mix && !!record);
</script>

<section aria-labelledby="rev-h">
  <header>
    <h2 id="rev-h">Gazelle Reverb</h2>
    {#if usable && record}
      <button class="power" aria-pressed={!!record.enabled} onclick={() => onenable(!record.enabled)}>
        {record.enabled ? "On" : "Off"}
      </button>
    {/if}
  </header>

  {#if usable && record}
    <div class="params" class:off={!record.enabled}>
      {#each info!.params as p (p)}
        <label>
          <span>{NAMES[p] ?? p}</span>
          <Bar
            label="Reverb {NAMES[p] ?? p}"
            min={info!.range[0]}
            max={info!.range[1]}
            value={record.params[p] ?? 0}
            reset={50}
            display={fmt(p, record.params[p] ?? 0)}
            onchange={(v) => onparam(p, v)}
          />
        </label>
      {/each}
    </div>
    <p class="hint">Each channel's send is the bottom bar on its strip.</p>
    {#if shared?.enabled}
      <p class="hint on">
        <b>Shared reverb is on.</b> Mix 1 is the reverb bus.
        {#if viewMix === 0}
          Its faders stay down so it carries only reverb.
        {:else}
          The <b>Reverb L/R</b> strips set how much reverb this mix gets.
        {/if}
      </p>
      <button class="share" onclick={() => onshared?.(false)}>Turn shared reverb off</button>
    {:else if shared?.available && onshared}
      <p class="hint">This reverb only runs on Mix 1. Orion Mixer can share it with every mix.</p>
      <button class="share" disabled={!shared.can_enable} title={shared.reason ?? ""} onclick={() => onshared(true)}>
        Use reverb in all mixes…
      </button>
    {/if}
  {:else if info?.available}
    <p class="hint">
      The Orion's reverb only runs on Mix 1. Orion Mixer can share it with every mix by turning Mix 1
      into a reverb bus, like an aux in UA Console.
    </p>
    {#if shared?.available && onshared}
      <button class="share" disabled={!shared.can_enable} title={shared.reason ?? ""} onclick={() => onshared(true)}>
        Use reverb in all mixes…
      </button>
      {#if shared.reason}<p class="hint">{shared.reason}</p>{/if}
    {/if}
  {:else}
    <p class="hint">Reverb state is still loading from the device.</p>
  {/if}
</section>

<style>
  .share {
    height: 28px;
    padding: 0 12px;
    border: 0;
    border-radius: 4px;
    background: var(--panel-hi);
    color: var(--ink-1);
    font: 600 14px/1 var(--legend);
    cursor: pointer;
    box-shadow: inset 0 1px 0 #ffffff14;
  }
  .share:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .hint.on {
    color: #cdb8f5;
  }
  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 12px;
  }
  h2 {
    margin: 0;
    font: 600 17px/1 var(--legend);
    color: var(--ink-1);
  }
  .power {
    min-width: 52px;
    height: 24px;
    border: 0;
    border-radius: 12px;
    font: 600 13px/1 var(--legend);
    background: #151a20;
    color: var(--ink-2);
    cursor: pointer;
    box-shadow: inset 0 1px 0 #ffffff12;
  }
  .power[aria-pressed="true"] {
    background: var(--mix);
    color: #101317;
  }
  .params {
    display: grid;
    gap: 9px;
  }
  .params.off {
    opacity: 0.5;
  }
  label {
    display: grid;
    grid-template-columns: 112px 1fr;
    align-items: center;
    gap: 10px;
    font-size: 13px;
    color: var(--ink-2);
  }
  .hint {
    margin: 12px 0 0;
    font-size: 12.5px;
    line-height: 1.45;
    color: var(--ink-3);
  }
</style>
