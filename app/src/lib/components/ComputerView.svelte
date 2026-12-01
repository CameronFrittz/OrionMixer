<script lang="ts">
  import type { RoutingView } from "../api";

  let {
    routing,
    onrecord,
    onfollow,
  }: {
    routing: RoutingView | null;
    onrecord: (channel: number, source: string) => void;
    onfollow: () => void;
  } = $props();

  const groups = $derived.by(() => {
    const src = routing?.record_sources ?? [];
    return [...new Set(src.map((o) => o.group))].map((g) => [g, src.filter((o) => o.group === g)] as const);
  });
  const allFollow = $derived(
    !!routing?.record.length && routing.record.every((r) => r.source === "strip" || r.source === "strip:wet"),
  );

  // Where each computer playback channel is heard: strips that listen to it and
  // output pairs that play it directly.
  const playback = $derived.by(() => {
    const rows = new Map<number, string[]>();
    for (const s of routing?.strip_sources ?? []) {
      const [kind, n] = s.key.split(":");
      if (kind === "compplay") rows.set(Number(n), []);
    }
    for (const s of routing?.strips ?? []) {
      const [kind, n] = s.input.split(":");
      if (kind === "compplay") rows.get(Number(n))?.push(`Strip ${s.strip}`);
    }
    for (const o of routing?.outputs ?? []) {
      for (const p of o.pairs) {
        const m = /^compplay:(\d+)-(\d+)$/.exec(p.source ?? "");
        if (m) for (const n of [Number(m[1]), Number(m[2])]) rows.get(n)?.push(p.label);
      }
    }
    return [...rows.entries()];
  });
</script>

<div class="computer">
  {#if !routing?.available || !routing.record.length}
    <p class="placeholder">Computer routing appears here once the Orion is connected.</p>
  {:else}
    <section aria-labelledby="rec-h">
      <div class="head">
        <div>
          <h2 id="rec-h">To computer</h2>
          <p class="hint">
            What each of your DAW's inputs records. An input that follows its strip changes along with the strip's
            input picker; "with inserts" prints the strip's effects.
          </p>
        </div>
        <button class="follow" disabled={allFollow} onclick={onfollow}
          title="Point every DAW input at the strip with the same number. Inputs already printing effects stay as they are.">
          {allFollow ? "All inputs follow their strips" : "Make all inputs follow their strips"}
        </button>
      </div>
      <div class="grid">
        {#each routing.record as r (r.channel)}
          {@const follows = r.source === "strip" || r.source === "strip:wet"}
          <div class="row" class:wet={r.source === "strip:wet"} class:idle={r.label === "None"}>
            <span class="num">{r.channel}</span>
            <select aria-label="DAW input {r.channel} records" value={r.source}
              onchange={(e) => onrecord(r.channel, (e.currentTarget as HTMLSelectElement).value)}>
              {#each groups as [group, opts] (group)}
                <optgroup label={group}>
                  {#each opts as o (o.key)}
                    <option value={o.key} disabled={o.key === "strip:wet" && !r.fx}>{o.label}</option>
                  {/each}
                </optgroup>
              {/each}
            </select>
            <span class="actual" title={follows ? `Follows strip ${r.channel}` : ""}>
              {#if follows}{r.label === "None" ? "nothing to send" : r.label}{/if}
            </span>
          </div>
        {/each}
      </div>
    </section>

    <section aria-labelledby="play-h">
      <h2 id="play-h">From computer</h2>
      <p class="hint">Where each DAW output is heard. Change this with a strip's input picker or an output's source.</p>
      <div class="grid play">
        {#each playback as [n, uses] (n)}
          <div class="row" class:idle={!uses.length}>
            <span class="num">{n}</span>
            <span class="uses">{uses.length ? uses.join(", ") : "not used"}</span>
          </div>
        {/each}
      </div>
    </section>
  {/if}
</div>

<style>
  .computer {
    --accent: #e0655a;
    height: 100%;
    overflow-y: auto;
    padding: 18px;
    box-sizing: border-box;
    scrollbar-color: #39414b transparent;
  }
  .placeholder {
    margin-top: 20vh;
    text-align: center;
    color: var(--ink-3);
  }
  section + section {
    margin-top: 30px;
  }
  .head {
    display: flex;
    gap: 24px;
    align-items: flex-start;
    justify-content: space-between;
  }
  h2 {
    margin: 0 0 6px;
    font: 600 17px/1 var(--legend);
  }
  .hint {
    margin: 0 0 14px;
    max-width: 72ch;
    font-size: 13px;
    color: var(--ink-3);
  }
  .follow {
    flex: none;
    height: 30px;
    padding: 0 14px;
    border: 0;
    border-radius: 4px;
    background: var(--panel-hi);
    color: var(--ink-1);
    font: 600 14px/1 var(--legend);
    cursor: pointer;
    box-shadow: inset 0 1px 0 #ffffff14;
  }
  .follow:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(330px, 1fr));
    gap: 4px 14px;
  }
  .grid.play {
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  }
  .row {
    display: grid;
    grid-template-columns: 26px 150px 1fr;
    align-items: center;
    gap: 8px;
    height: 30px;
    padding: 0 8px;
    border-radius: 5px;
    background: var(--panel);
  }
  .play .row {
    grid-template-columns: 26px 1fr;
  }
  .num {
    font: 600 14px/1 var(--legend);
    color: var(--ink-2);
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .row.wet {
    box-shadow: inset 3px 0 0 #b48df0;
  }
  select {
    height: 22px;
    border: 0;
    border-radius: 3px;
    background: #12161b;
    color: var(--ink-1);
    font: 600 13px/1 var(--legend);
    box-shadow: inset 0 0 0 1px #ffffff0f;
    cursor: pointer;
  }
  .actual,
  .uses {
    font-size: 13px;
    color: var(--ink-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .idle .actual,
  .idle .uses,
  .idle .num {
    color: var(--ink-3);
  }
</style>
