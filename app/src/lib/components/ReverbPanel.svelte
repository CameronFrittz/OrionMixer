<script lang="ts">
  import Bar from "./Bar.svelte";
  import type { ReverbInfo } from "../api";

  let {
    info,
    mix,
    onparam,
    onenable,
  }: {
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
  {:else if info?.available}
    <p class="hint">
      The Orion only exposes Gazelle Reverb on Mix 1 so far. Settings for Mixes 2–4 exist in the
      device's readback; whether they process audio is the next thing to test.
    </p>
  {:else}
    <p class="hint">Reverb state is still loading from the device.</p>
  {/if}
</section>

<style>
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
