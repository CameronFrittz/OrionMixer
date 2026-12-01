<script lang="ts">
  import Bar from "./Bar.svelte";
  import { inv96, type Bus, type OutputRoute, type SourceOption } from "../api";

  let {
    buses,
    onlevel,
    onflag,
    routes = [],
    sources = [],
    onsource,
  }: {
    buses: Bus[];
    onlevel: (bus: number, level: number) => void;
    onflag: (bus: number, flag: "dim" | "mute" | "mono", on: boolean) => void;
    routes?: OutputRoute[];
    sources?: SourceOption[];
    onsource?: (output: string, pair: number, source: string) => void;
  } = $props();

  // bus ids (level/dim/mute) -> routing destination names (what plays there)
  const BUS_OUTPUT: Record<number, string> = { 0: "monitor_a", 5: "monitor_b", 1: "headphone_1", 2: "headphone_2" };
  const routeOf = (name: string) => routes.find((r) => r.name === name);
  const extra = $derived(routes.filter((r) => !Object.values(BUS_OUTPUT).includes(r.name)));

  const FLAGS = ["dim", "mono", "mute"] as const;
  // Monitors and headphones are what you reach for while playing; line/reamp live in settings.
  const shown = $derived(buses.filter((b) => [0, 5, 1, 2].includes(b.bus)));
</script>

<section aria-labelledby="out-h">
  <h2 id="out-h">Outputs</h2>
  {#each shown as b (b.bus)}
    <div class="out">
      <div class="row">
        <span class="name">{b.label}</span>
        {#if routeOf(BUS_OUTPUT[b.bus])}
          {@render sourcePick(BUS_OUTPUT[b.bus], routeOf(BUS_OUTPUT[b.bus])!.pairs[0], b.label)}
        {/if}
        <span class="flags">
          {#each FLAGS as f (f)}
            <button class={f} aria-pressed={b[f]} onclick={() => onflag(b.bus, f, !b[f])}>
              {f === "dim" ? "Dim" : f === "mono" ? "Mono" : "Mute"}
            </button>
          {/each}
        </span>
      </div>
      <Bar
        label="{b.label} level"
        min={0}
        max={96}
        value={96 - b.level}
        reset={96 - 20}
        display="{inv96.label(b.level)} dB"
        onchange={(v) => onlevel(b.bus, 96 - v)}
      />
    </div>
  {:else}
    <p class="hint">Waiting for output state…</p>
  {/each}

  {#if extra.length}
    <details class="more">
      <summary>More outputs</summary>
      {#each extra as r (r.name)}
        {#each r.pairs as p (p.pair)}
          <div class="row">
            <span class="name">{p.label}</span>
            {@render sourcePick(r.name, p, p.label)}
          </div>
        {/each}
      {/each}
    </details>
  {/if}
</section>

{#snippet sourcePick(output: string, p: OutputRoute["pairs"][number], label: string)}
  <select
    class="src"
    aria-label="{label} plays"
    value={p.source ?? ""}
    onchange={(e) => onsource?.(output, p.pair, (e.currentTarget as HTMLSelectElement).value)}
  >
    {#if p.source === "custom" || p.source === null}
      <option value={p.source ?? ""} disabled>{p.source === null ? "…" : "Custom"}</option>
    {/if}
    {#each sources as o (o.key)}<option value={o.key}>{o.label}</option>{/each}
  </select>
{/snippet}

<style>
  h2 {
    margin: 0 0 12px;
    font: 600 17px/1 var(--legend);
    color: var(--ink-1);
  }
  .out + .out {
    margin-top: 14px;
  }
  .row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 6px;
  }
  .name {
    font-size: 13.5px;
    color: var(--ink-1);
  }
  .src {
    margin-left: auto;
    margin-right: 8px;
    height: 20px;
    max-width: 110px;
    border: 0;
    border-radius: 3px;
    background: #12161b;
    color: var(--ink-2);
    font: 600 12.5px/1 var(--legend);
    box-shadow: inset 0 0 0 1px #ffffff0f;
    cursor: pointer;
  }
  .more {
    margin-top: 16px;
  }
  .more summary {
    cursor: pointer;
    font: 600 14px/1 var(--legend);
    color: var(--ink-2);
    margin-bottom: 8px;
  }
  .more .row {
    margin-bottom: 6px;
  }
  .more .src {
    margin-right: 0;
  }
  .flags {
    display: flex;
    gap: 3px;
  }
  button {
    height: 20px;
    padding: 0 7px;
    border: 0;
    border-radius: 3px;
    font: 600 12px/1 var(--legend);
    background: #151a20;
    color: var(--ink-3);
    cursor: pointer;
    box-shadow: inset 0 1px 0 #ffffff12;
  }
  button[aria-pressed="true"] {
    color: #101317;
    background: var(--ink-1);
  }
  .mute[aria-pressed="true"] {
    background: #c9463d;
    color: #fff;
  }
  .hint {
    font-size: 12.5px;
    color: var(--ink-3);
  }
</style>
