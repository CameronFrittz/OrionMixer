<script lang="ts">
  import Bar from "./Bar.svelte";
  import { inv96, type Bus } from "../api";

  let {
    buses,
    onlevel,
    onflag,
  }: {
    buses: Bus[];
    onlevel: (bus: number, level: number) => void;
    onflag: (bus: number, flag: "dim" | "mute" | "mono", on: boolean) => void;
  } = $props();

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
</section>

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
