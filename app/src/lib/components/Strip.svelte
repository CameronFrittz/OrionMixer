<script lang="ts">
  import Fader from "./Fader.svelte";
  import Bar from "./Bar.svelte";
  import { fader, inv96, type Preamp, type SourceOption, type Strip, type StripRoute } from "../api";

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
    bypassedInserts = [],
    busy = false,
    onsource,
    onaddinsert,
    onopeninsert,
    onrec,
    onsolo,
    send = null,
    onsend,
    preamp = null,
    preampModes = [],
    gainRange = [0, 75],
    onpreamp,
    onrename,
    pair = null,
    onpair,
  }: {
    /** which side of a stereo pair this strip is; the app moves both strips together */
    pair?: "L" | "R" | null;
    onpair?: () => void;
    /** the preamp feeding this strip, so its controls sit on the strip like UA Console */
    preamp?: Preamp | null;
    preampModes?: string[];
    gainRange?: [number, number];
    onpreamp?: (patch: Partial<Omit<Preamp, "ch">>) => void;
    onrename?: (name: string) => void;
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
    /** per insert: known to be bypassed on the Orion (read this session) */
    bypassedInserts?: boolean[];
    busy?: boolean;
    onsource?: (key: string) => void;
    onaddinsert?: () => void;
    onopeninsert?: (index: number) => void;
    onrec?: (mode: "dry" | "wet" | "off") => void;
    onsolo?: (on: boolean) => void;
    /** reverb send (0..96 inverted) when this strip has one in the current setup */
    send?: number | null;
    onsend?: (send: number) => void;
  } = $props();

  const isReturn = $derived(route?.role === "reverb_return");
  const MODE: Record<string, string> = { mic: "Mic", line: "Line", hiz: "Hi-Z", direct: "Direct" };

  // 48V takes a second click to turn on (ribbon mics)
  let armed = $state(false);
  let armTimer: ReturnType<typeof setTimeout> | undefined;
  function phantom() {
    if (!preamp || !onpreamp) return;
    clearTimeout(armTimer);
    if (preamp.phantom) return onpreamp({ phantom: false });
    if (armed) {
      armed = false;
      return onpreamp({ phantom: true });
    }
    armed = true;
    armTimer = setTimeout(() => (armed = false), 3000);
  }

  let renaming = $state(false);
  function finishRename(e: Event, commit: boolean) {
    if (!renaming) return;
    renaming = false;
    if (commit) onrename?.((e.currentTarget as HTMLInputElement).value);
  }
  const recOn = $derived(route?.rec === "dry" || route?.rec === "wet");

  const groups = $derived(
    [...new Set(sources.map((o) => o.group))].map((g) => [g, sources.filter((o) => o.group === g)] as const),
  );

  const panLabel = (p: number) => (p === 0 ? "C" : p < 0 ? `L${-p}` : `R${p}`);
  // dimmed when muted, or when another strip is soloed and this one isn't
  const quiet = $derived(strip.mute || (anySolo && !strip.solo && !master));
</script>

<div class="strip" class:master class:quiet class:ret={isReturn} class:pairL={pair === "L"} class:pairR={pair === "R"}>
  {#if renaming}
    <!-- svelte-ignore a11y_autofocus -->
    <input class="rename" value={name} maxlength="16" autofocus aria-label="Strip name"
      onfocus={(e) => e.currentTarget.select()}
      onblur={(e) => finishRename(e, true)}
      onkeydown={(e) => (e.key === "Enter" ? finishRename(e, true) : e.key === "Escape" && finishRename(e, false))} />
  {:else}
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="name" class:editable={!!onrename} title={onrename ? `${name} (double-click to rename)` : name}
      ondblclick={() => onrename && (renaming = true)}>{name}</div>
  {/if}

  {#if isReturn}
    <div class="retnote" title="Mix 1 is the reverb bus. This fader is how much reverb this mix gets.">Return</div>
  {:else if route && onsource}
    <select
      class="src"
      class:varies={route.varies}
      disabled={busy}
      aria-label="{name} input"
      title={route.varies ? "Each mix listens to a different input here. Picking one sets all four mixes." : "Input in this mix. Other mixes that carry the same source change with it."}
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

  {#if preamp && onpreamp}
    <div class="pre" class:hot={preamp.phantom}>
      <Bar
        label="{name} preamp gain"
        min={gainRange[0]}
        max={gainRange[1]}
        value={Math.min(gainRange[1], Math.max(gainRange[0], preamp.gain))}
        reset={Math.max(gainRange[0], 0)}
        display="{preamp.gain > 0 ? '+' : ''}{preamp.gain} dB"
        onchange={(gain) => onpreamp({ gain })}
      />
      <div class="prerow">
        <button class="p48" class:armed aria-pressed={preamp.phantom} disabled={preamp.mode !== "mic"}
          title={preamp.mode !== "mic" ? "48V is only available in mic mode" : preamp.phantom ? "Turn 48V off" : "Turn 48V on (click twice)"}
          onclick={phantom}>{armed ? "Sure?" : "48V"}</button>
        <button aria-pressed={preamp.phase_invert} title="Invert polarity"
          onclick={() => onpreamp({ phase_invert: !preamp.phase_invert })}>Ø</button>
      </div>
      <select class="src mode" aria-label="{name} preamp mode" value={preamp.mode}
        onchange={(e) => onpreamp({ mode: (e.currentTarget as HTMLSelectElement).value })}>
        {#each preampModes as m (m)}<option value={m}>{MODE[m] ?? m}</option>{/each}
      </select>
    </div>
  {:else if onpreamp !== undefined}
    <div class="pre gap"></div>
  {/if}

  {#if inserts && onaddinsert && !isReturn}
    <div class="inserts" aria-label="{name} inserts">
      {#each inserts.slice(0, 3) as fx, i (i)}
        <button class="ins" class:bypassed={bypassedInserts[i]}
          title="{fx}{bypassedInserts[i] ? ' (bypassed)' : ''} (open in Effects)" onclick={() => onopeninsert?.(i)}>{fx}</button>
      {/each}
      {#if inserts.length > 3}
        <button class="ins more" onclick={() => onopeninsert?.(3)}>+{inserts.length - 3} more</button>
      {/if}
      {#if inserts.length < 8}
        <button class="ins add" disabled={busy} title="Add an insert effect" onclick={onaddinsert}>+</button>
      {/if}
    </div>
  {/if}

  {#if route && route.rec !== null && onrec && !isReturn}
    <div class="rec">
      <button
        class="recbtn"
        class:other={route.rec === "other"}
        aria-pressed={recOn}
        disabled={busy}
        title={route.rec === "other"
          ? `DAW input ${route.strip} records something else (see Computer). Click to record this strip instead.`
          : route.rec === "follow"
            ? `DAW input ${route.strip} follows this strip, but computer playback and empty strips aren't sent back to the computer.`
            : recOn ? `DAW input ${route.strip} records this strip. Click to stop sending it.` : `Send this strip to DAW input ${route.strip}`}
        onclick={() => onrec(recOn ? "off" : "dry")}>{route.rec === "other" ? "ALT" : "REC"} {route.strip}</button>
      <button
        class="fxbtn"
        aria-pressed={route.rec === "wet"}
        disabled={busy || !route.fx || !inserts?.length}
        title={route.rec === "wet" ? "Recording with inserts. Click to record the dry input and only monitor the inserts." : "Print inserts: record this strip with its effects"}
        onclick={() => onrec(route.rec === "wet" ? "dry" : "wet")}>FX</button>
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

  {#if onpair && !master && !isReturn}
    <button class="st" aria-pressed={!!pair}
      title={pair ? "Stereo pair: fader, mute, solo and send move together. Click to separate." : "Pair with the next strip as stereo"}
      onclick={onpair}>{pair ? `Stereo ${pair}` : "Stereo"}</button>
  {/if}

  <div class="buttons">
    <button class="mute" aria-pressed={strip.mute} onclick={() => onedit({ mute: !strip.mute })}>M</button>
    {#if !master}
      <button class="solo" aria-pressed={strip.solo}
        onclick={() => (onsolo ? onsolo(!strip.solo) : onedit({ solo: !strip.solo }))}>S</button>
    {/if}
  </div>

  {#if showSend && !isReturn}
    {@const sv = send ?? strip.send}
    <Bar
      label="{name} reverb send"
      min={0}
      max={96}
      value={96 - sv}
      reset={0}
      display={inv96.label(sv)}
      onchange={(v) => (onsend ? onsend(96 - v) : onedit({ send: 96 - v }))}
    />
  {:else if isReturn}
    <div class="sendgap"></div>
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
  .ins.bypassed {
    opacity: 0.45;
    text-decoration: line-through;
    box-shadow: inset 2px 0 0 #6b6478;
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
  .strip.pairL {
    border-radius: 6px 0 0 6px;
    margin-right: -5px;
    box-shadow: inset 0 2px 0 var(--mix);
  }
  .strip.pairR {
    border-radius: 0 6px 6px 0;
    box-shadow: inset 0 2px 0 var(--mix);
  }
  .st {
    flex: none;
    height: 18px;
    font: 700 10.5px/1 var(--legend);
    color: var(--ink-3);
    background: none;
    box-shadow: inset 0 0 0 1px #ffffff0d;
  }
  .st[aria-pressed="true"] {
    color: var(--mix);
    box-shadow: inset 0 0 0 1px var(--mix);
  }
  .name.editable {
    cursor: text;
  }
  .rename {
    width: 100%;
    box-sizing: border-box;
    height: 22px;
    margin-bottom: 0;
    border: 0;
    border-radius: 3px;
    background: #0e1115;
    color: var(--ink-1);
    font: 600 14px/1 var(--legend);
    text-align: center;
    outline: 2px solid var(--mix);
  }
  .pre {
    display: flex;
    flex-direction: column;
    gap: 3px;
    min-height: 66px;
    padding-bottom: 6px;
    border-bottom: 1px solid #ffffff0d;
  }
  .pre.hot {
    box-shadow: inset 0 2px 0 #e05a4a;
    padding-top: 3px;
  }
  .prerow {
    display: flex;
    gap: 2px;
  }
  .prerow button {
    height: 18px;
    padding: 0;
    font: 700 11px/1 var(--legend);
    box-shadow: inset 0 0 0 1px #ffffff0d;
  }
  .prerow button[aria-pressed="true"] {
    background: var(--ink-1);
    color: #101317;
  }
  .prerow .p48[aria-pressed="true"] {
    background: #c9463d;
    color: #fff;
  }
  .prerow .p48.armed {
    background: #4a2320;
    color: #ffb4aa;
  }
  .prerow button:disabled {
    opacity: 0.35;
    cursor: default;
  }
  .src.mode {
    height: 18px;
    font-size: 11.5px;
    color: var(--ink-2);
  }
  .strip.ret {
    background: linear-gradient(to bottom, #2b2440, var(--panel));
  }
  .strip.ret .name {
    border-bottom-color: #b48df0;
  }
  .retnote {
    height: 22px;
    font: 600 12.5px/22px var(--legend);
    text-align: center;
    color: #cdb8f5;
  }
  .sendgap {
    height: 18px;
  }
  .rec {
    display: flex;
    gap: 2px;
  }
  .rec button {
    height: 18px;
    padding: 0;
    font: 700 10.5px/1 var(--legend);
    letter-spacing: 0.02em;
    box-shadow: inset 0 0 0 1px #ffffff0d;
  }
  .rec .recbtn {
    flex: 2.2;
  }
  .rec .recbtn[aria-pressed="true"] {
    background: #b93a32;
    color: #fff;
  }
  .rec .recbtn.other {
    color: var(--hot);
  }
  .rec .fxbtn[aria-pressed="true"] {
    background: #b48df0;
    color: #1a1230;
  }
  .rec button:disabled {
    opacity: 0.4;
    cursor: default;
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
