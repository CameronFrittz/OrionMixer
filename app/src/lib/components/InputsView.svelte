<script lang="ts">
  import Bar from "./Bar.svelte";
  import type { Bank, DigitalInput, InputMeter, InputsInfo, Preamp } from "../api";

  let {
    info,
    preamps,
    adat,
    spdif,
    meters,
    onpreamp,
    ondigital,
    onlink,
  }: {
    info: InputsInfo | null;
    preamps: Preamp[];
    adat: DigitalInput[];
    spdif: DigitalInput[];
    meters: InputMeter[];
    onpreamp: (ch: number, patch: Partial<Omit<Preamp, "ch">>) => void;
    ondigital: (bank: "adat" | "spdif", ch: number, gain: number) => void;
    onlink: (bank: Bank, pair: number, enabled: boolean) => void;
  } = $props();

  const MODE_LABEL: Record<string, string> = { mic: "Mic", line: "Line", hiz: "Hi-Z", direct: "Direct" };
  const db = (v: number) => (v > 0 ? `+${v}` : `${v}`) + " dB";
  const level = (m: InputMeter | undefined) => (m ? Math.max(0, Math.min(1, (60 - m.raw) / 60)) : 0);
  const pairsOf = <T,>(xs: T[]) => Array.from({ length: Math.ceil(xs.length / 2) }, (_, i) => xs.slice(i * 2, i * 2 + 2));
  const linked = (bank: Bank, pair: number) => info?.links?.[bank]?.[pair];

  // 48V can damage ribbon mics and some gear: turning it on takes a second click.
  let armed = $state<number | null>(null);
  let armTimer: ReturnType<typeof setTimeout> | undefined;
  function phantom(p: Preamp) {
    if (p.phantom) return onpreamp(p.ch, { phantom: false });
    if (armed === p.ch) {
      armed = null;
      clearTimeout(armTimer);
      return onpreamp(p.ch, { phantom: true });
    }
    armed = p.ch;
    clearTimeout(armTimer);
    armTimer = setTimeout(() => (armed = null), 3000);
  }
</script>

{#snippet linkButton(bank: Bank, pair: number, a: number, b: number)}
  {@const on = linked(bank, pair)}
  <button
    class="link"
    aria-pressed={on === true}
    title={on === undefined ? "Link state not read from the Orion yet" : on ? "Unlink" : `Link ${a} + ${b} (copies ${a}'s settings to ${b})`}
    onclick={() => onlink(bank, pair, !on)}
  >
    <svg viewBox="0 0 20 10" aria-hidden="true"><path d="M8 2H5a3 3 0 0 0 0 6h3M12 2h3a3 3 0 0 1 0 6h-3M7 5h6" /></svg>
    {on ? "Linked" : on === undefined ? "Link ?" : "Link"}
  </button>
{/snippet}

{#snippet preampCard(p: Preamp)}
  {@const range = info?.gain_ranges[p.mode] ?? [0, 75]}
  {@const m = meters[p.ch]}
  <div class="pre" class:hot={p.phantom}>
    <div class="head">
      <span class="name">Preamp {p.ch + 1}</span>
      <span class="meter" class:clip={m?.clip}><i style:width="{level(m) * 100}%"></i></span>
    </div>
    <div class="modes" role="radiogroup" aria-label="Preamp {p.ch + 1} input mode">
      {#each info?.modes ?? [] as mode (mode)}
        {@const hizOff = mode === "hiz" && !info?.hiz_channels.includes(p.ch)}
        {#if !hizOff}
          <button role="radio" aria-checked={p.mode === mode} onclick={() => p.mode !== mode && onpreamp(p.ch, { mode })}>
            {MODE_LABEL[mode] ?? mode}
          </button>
        {/if}
      {/each}
    </div>
    <Bar
      label="Preamp {p.ch + 1} gain"
      min={range[0]}
      max={range[1]}
      value={Math.min(range[1], Math.max(range[0], p.gain))}
      reset={Math.max(range[0], 0)}
      display={db(p.gain)}
      onchange={(v) => onpreamp(p.ch, { gain: v })}
    />
    <div class="toggles">
      <button
        class="p48"
        aria-pressed={p.phantom}
        class:armed={armed === p.ch}
        disabled={p.mode !== "mic"}
        title={p.mode !== "mic" ? "48V is only available in mic mode" : p.phantom ? "Turn 48V off" : "Turn 48V on (click twice)"}
        onclick={() => phantom(p)}>{armed === p.ch ? "Confirm 48V" : "48V"}</button>
      <button aria-pressed={p.phase_invert} title="Invert polarity" onclick={() => onpreamp(p.ch, { phase_invert: !p.phase_invert })}>
        Ø
      </button>
    </div>
  </div>
{/snippet}

{#snippet digitalRow(bank: "adat" | "spdif", d: DigitalInput, name: string)}
  {@const r = (bank === "adat" ? info?.adat_gain : info?.spdif_gain) ?? [-6, 12]}
  <div class="dig">
    <span class="name">{name}</span>
    <Bar label="{name} gain" min={r[0]} max={r[1]} value={d.gain} reset={0} display={db(d.gain)} bipolar
      onchange={(v) => ondigital(bank, d.ch, v)} />
  </div>
{/snippet}

<div class="inputs">
  {#if !info || !preamps.length}
    <p class="empty">Inputs appear here once the Orion is connected.</p>
  {:else}
    <section aria-labelledby="pre-h">
      <h2 id="pre-h">Preamps</h2>
      <div class="pairs">
        {#each pairsOf(preamps) as pair, i (i)}
          <div class="pair" class:linked={linked("preamp", i)}>
            {#each pair as p (p.ch)}{@render preampCard(p)}{/each}
            <div class="pairbar">{@render linkButton("preamp", i, i * 2 + 1, i * 2 + 2)}</div>
          </div>
        {/each}
      </div>
    </section>

    <div class="digital">
      <section aria-labelledby="adat-h">
        <h2 id="adat-h">ADAT in</h2>
        <div class="digpairs">
          {#each pairsOf(adat) as pair, i (i)}
            <div class="digpair" class:linked={linked("adat", i)}>
              {#each pair as d (d.ch)}{@render digitalRow("adat", d, `ADAT ${d.ch + 1}`)}{/each}
              {@render linkButton("adat", i, i * 2 + 1, i * 2 + 2)}
            </div>
          {/each}
        </div>
      </section>
      <section aria-labelledby="spdif-h">
        <h2 id="spdif-h">S/PDIF in</h2>
        <div class="digpair" class:linked={linked("spdif", 0)}>
          {#each spdif as d (d.ch)}{@render digitalRow("spdif", d, d.ch === 0 ? "S/PDIF L" : "S/PDIF R")}{/each}
          {@render linkButton("spdif", 0, 1, 2)}
        </div>
      </section>
    </div>
  {/if}
</div>

<style>
  .inputs {
    --accent: #6cc3e0;
    height: 100%;
    overflow-y: auto;
    padding: 18px;
    box-sizing: border-box;
    scrollbar-color: #39414b transparent;
  }
  h2 {
    margin: 0 0 12px;
    font: 600 17px/1 var(--legend);
  }
  .empty {
    color: var(--ink-3);
    text-align: center;
    margin-top: 20vh;
  }
  .pairs {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(380px, 1fr));
    gap: 12px;
  }
  .pair {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 1px;
    border-radius: 8px;
    overflow: hidden;
    background: #0d1014;
    border: 1px solid #00000080;
  }
  .pair.linked {
    border-color: color-mix(in srgb, var(--accent) 55%, transparent);
  }
  .pairbar {
    grid-column: 1 / -1;
    display: flex;
    justify-content: center;
    padding: 6px;
    background: var(--panel);
  }
  .pre {
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding: 12px;
    background: var(--panel);
  }
  .pre.hot {
    box-shadow: inset 0 2px 0 #e05a4a;
  }
  .head {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .name {
    font: 600 15px/1 var(--legend);
    white-space: nowrap;
  }
  .meter {
    flex: 1;
    height: 6px;
    border-radius: 3px;
    background: #0e1115;
    overflow: hidden;
  }
  .meter i {
    display: block;
    height: 100%;
    background: linear-gradient(90deg, var(--sig) 70%, var(--hot) 90%, var(--clip));
    background-size: 200px 100%;
    transition: width 60ms linear;
  }
  .meter.clip {
    box-shadow: 0 0 0 1px var(--clip);
  }
  .modes {
    display: flex;
    gap: 2px;
    padding: 2px;
    border-radius: 5px;
    background: #12161b;
  }
  .modes button {
    flex: 1;
    height: 24px;
    border: 0;
    border-radius: 3px;
    background: none;
    color: var(--ink-3);
    font: 600 13px/1 var(--legend);
    cursor: pointer;
  }
  .modes button:hover {
    color: var(--ink-2);
  }
  .modes button[aria-checked="true"] {
    background: var(--panel-hi);
    color: var(--ink-1);
    box-shadow: inset 0 1px 0 #ffffff14;
  }
  .toggles {
    display: flex;
    gap: 4px;
  }
  .toggles button,
  .link {
    height: 24px;
    padding: 0 10px;
    border: 0;
    border-radius: 3px;
    background: #151a20;
    color: var(--ink-3);
    font: 600 13px/1 var(--legend);
    cursor: pointer;
    box-shadow: inset 0 1px 0 #ffffff12;
  }
  .toggles button[aria-pressed="true"] {
    background: var(--ink-1);
    color: #101317;
  }
  .p48[aria-pressed="true"] {
    background: #c9463d !important;
    color: #fff !important;
  }
  .p48.armed {
    background: #4a2320;
    color: #ffb4aa;
    box-shadow: inset 0 0 0 1px #c9463d;
  }
  .toggles button:disabled {
    opacity: 0.35;
    cursor: default;
  }
  .link {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .link svg {
    width: 18px;
    height: 9px;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.6;
    stroke-linecap: round;
  }
  .link[aria-pressed="true"] {
    background: var(--accent);
    color: #101317;
  }
  .digital {
    display: grid;
    grid-template-columns: 2fr 1fr;
    gap: 24px;
    margin-top: 28px;
  }
  .digpairs {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
    gap: 10px;
  }
  .digpair {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 10px;
    border-radius: 8px;
    background: var(--panel);
    border: 1px solid #00000080;
  }
  .digpair.linked {
    border-color: color-mix(in srgb, var(--accent) 55%, transparent);
  }
  .digpair .link {
    align-self: flex-start;
  }
  .dig {
    display: grid;
    grid-template-columns: 70px 1fr;
    align-items: center;
    gap: 8px;
  }
  .dig .name {
    font-size: 14px;
  }
  @media (max-width: 1000px) {
    .digital {
      grid-template-columns: 1fr;
    }
  }
</style>
