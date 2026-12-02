<script lang="ts">
  // One effect in the rack: a thin label strip (drag handle, slot, name, power, fold, menu)
  // above the effect's face, which the Effects view passes in as `children`.
  import type { Snippet } from "svelte";
  import { slide } from "svelte/transition";
  import type { FxMeter } from "../fxmeters";

  let {
    slot,
    name,
    color = "#8a929c",
    untested = false,
    note = "",
    collapsed = false,
    active,
    power,
    movable = false,
    disabled = false,
    reading = false,
    meter = null,
    dynamics = false,
    error = "",
    ontogglefold,
    ondragstart,
    ondragend,
    onreplace,
    onremove,
    onreread,
    onmoveup,
    onmovedown,
    naming,
    children,
  }: {
    slot: number;
    name: string;
    /** the effect's category colour */
    color?: string;
    untested?: boolean;
    /** a short tag after the name, e.g. "L + R" */
    note?: string;
    collapsed?: boolean;
    /** true = processing, false = bypassed, undefined = not known (not read yet) */
    active: boolean | undefined;
    /** the power button; omitted = no button */
    power?: { enabled: boolean; busy: boolean; title: string; onclick: () => void };
    movable?: boolean;
    /** the channel is being changed: no actions */
    disabled?: boolean;
    reading?: boolean;
    /** the effect's own output level and gain reduction; null = no reading, nothing is shown */
    meter?: FxMeter | null;
    /** a compressor, gate etc.: its gain-reduction bar is there from the start */
    dynamics?: boolean;
    error?: string;
    ontogglefold: () => void;
    ondragstart?: (e: DragEvent) => void;
    ondragend?: () => void;
    onreplace?: () => void;
    onremove?: () => void;
    onreread?: () => void;
    /** the keyboard way to reorder */
    onmoveup?: () => void;
    onmovedown?: () => void;
    /** unknown effect types can be named */
    naming?: { current: string; onsave: (name: string) => void };
    children: Snippet;
  } = $props();

  let head = $state<HTMLElement>();
  let menuOpen = $state(false);
  let menuEl = $state<HTMLElement>();
  let namingOpen = $state(false);
  // ---- the small meters in the label strip
  const LEVEL_FLOOR = 60; // dB below full scale at the left end of the level bar
  const GR_FULL = 20; // dB of gain reduction that fills the bar
  // an effect that has ever reduced gain keeps its bar (this component lives as long as the copy)
  let grSeen = $state(false);
  $effect(() => {
    if (meter && meter.gr > 0) grSeen = true;
  });
  const showGr = $derived(dynamics || grSeen);
  const levelPart = $derived(meter ? Math.max(0, Math.min(1, (LEVEL_FLOOR - meter.level) / LEVEL_FLOOR)) : 0);
  const grPart = $derived(meter ? Math.max(0, Math.min(1, meter.gr / GR_FULL)) : 0);
  const levelText = $derived(!meter || meter.level >= 96 ? "silent" : `${meter.level ? "−" : ""}${meter.level} dBFS`);
  const grText = $derived(meter ? `${meter.gr.toFixed(1)} dB` : "");

  const hasMenu = $derived(!!(onreplace || onremove || onreread || onmoveup || onmovedown || naming));

  function closeMenu() {
    menuOpen = false;
    namingOpen = false;
  }
  function act(fn?: () => void) {
    closeMenu();
    fn?.();
  }
  function startDrag(e: DragEvent) {
    if (!movable || disabled || !e.dataTransfer) return;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", name);
    if (head) e.dataTransfer.setDragImage(head, 16, 14);
    ondragstart?.(e);
  }
</script>

<svelte:window
  onpointerdown={(e) => menuOpen && menuEl && !menuEl.contains(e.target as Node) && closeMenu()}
  onkeydown={(e) => menuOpen && e.key === "Escape" && closeMenu()} />

<article class="unit" class:off={active === false} class:disabled style:--cat={color} aria-label="Slot {slot + 1}: {name}">
  <header class="head" bind:this={head}>
    <span
      class="handle"
      class:movable={movable && !disabled}
      draggable={movable && !disabled}
      role="button"
      tabindex="-1"
      aria-label="Drag to move {name}"
      title={movable ? "Drag to change the order" : "This effect can't be moved from here"}
      ondragstart={startDrag}
      ondragend={() => ondragend?.()}
    >
      <svg viewBox="0 0 8 14" aria-hidden="true"><g>{#each [2, 7, 12] as y (y)}<circle cx="2" cy={y} r="1.2" /><circle cx="6" cy={y} r="1.2" />{/each}</g></svg>
    </span>
    <span class="slot" title="Slot {slot + 1} of 8">{slot + 1}</span>
    {#if power}
      <button
        class="power"
        class:on={active === true}
        class:bypassed={active === false}
        class:busy={power.busy}
        disabled={!power.enabled || power.busy || disabled}
        aria-label={active === undefined ? `${name}: read power state` : active ? `Bypass ${name}` : `Switch ${name} on`}
        aria-pressed={active === undefined ? undefined : active}
        title={power.title}
        onclick={power.onclick}
      >
        <span class="led" aria-hidden="true"></span>
      </button>
    {/if}
    <span class="name">{name}</span>
    {#if note}<span class="tag">{note}</span>{/if}
    {#if untested}<span class="tag warn" title="This effect has never been loaded by Orion Mixer on a real Orion">untested</span>{/if}
    {#if active === false}<span class="tag">bypassed</span>{/if}
    {#if reading}<span class="tag dim">reading…</span>{/if}
    <span class="spacer"></span>
    {#if meter}
      <span class="meters" role="img"
        aria-label="Output level {levelText}{showGr ? `, gain reduction ${grText}` : ''}">
        <span class="bar level" title="This effect's own output level: {levelText}">
          <span class="cover" style:width="{(1 - levelPart) * 100}%"></span>
        </span>
        {#if showGr}
          <span class="gr" class:idle={meter.gr <= 0}
            title="Gain reduction: {grText}. The scale of the Orion's reading is assumed (not calibrated yet).">
            <span class="gr-tag">GR</span>
            <span class="bar reduction"><span class="fill" style:width="{grPart * 100}%"></span></span>
            <span class="gr-val">{grText}</span>
          </span>
        {/if}
      </span>
    {/if}
    <button class="icon" aria-label={collapsed ? `Expand ${name}` : `Collapse ${name}`} aria-expanded={!collapsed}
      title={collapsed ? "Expand" : "Collapse"} onclick={ontogglefold}>
      <svg viewBox="0 0 12 12" aria-hidden="true" class="chev" class:up={!collapsed}><path d="M3 4.5 6 7.5 9 4.5" /></svg>
    </button>
    {#if hasMenu}
      <div class="menu-wrap" bind:this={menuEl}>
        <button class="icon" aria-label="More actions for {name}" aria-haspopup="menu" aria-expanded={menuOpen}
          disabled={disabled} onclick={() => (menuOpen ? closeMenu() : (menuOpen = true))}>⋯</button>
        {#if menuOpen}
          <div class="menu" role="menu">
            {#if onreplace}<button role="menuitem" onclick={() => act(onreplace)}>Replace…</button>{/if}
            {#if onmoveup}<button role="menuitem" onclick={() => act(onmoveup)}>Move up</button>{/if}
            {#if onmovedown}<button role="menuitem" onclick={() => act(onmovedown)}>Move down</button>{/if}
            {#if onreread}<button role="menuitem" onclick={() => act(onreread)}>Read settings again</button>{/if}
            {#if naming}
              {#if namingOpen}
                <form class="namer" onsubmit={(e) => {
                  e.preventDefault();
                  const v = new FormData(e.currentTarget).get("n") as string;
                  closeMenu();
                  naming.onsave(v);
                }}>
                  <!-- svelte-ignore a11y_autofocus -->
                  <input name="n" maxlength="40" placeholder="e.g. FET-A76 compressor" value={naming.current}
                    aria-label="Name for this effect" autofocus />
                  <button>Save</button>
                </form>
              {:else}
                <button role="menuitem" onclick={() => (namingOpen = true)}>Name this effect…</button>
              {/if}
            {/if}
            {#if onremove}<button role="menuitem" class="danger" onclick={() => act(onremove)}>Remove</button>{/if}
          </div>
        {/if}
      </div>
    {/if}
  </header>
  {#if !collapsed}
    <div class="body" transition:slide={{ duration: 160 }}>
      <div class="face" class:reading>
        {@render children()}
      </div>
      {#if error}<p class="error" role="alert">{error}</p>{/if}
    </div>
  {:else if error}
    <p class="error" role="alert">{error}</p>
  {/if}
</article>

<style>
  .unit {
    position: relative;
    background: #0b0d10;
    box-shadow: 0 2px 0 #000, 0 6px 14px #0009;
    border-radius: 2px;
  }
  .unit.disabled {
    opacity: 0.6;
  }
  .head {
    display: flex;
    align-items: center;
    gap: 8px;
    height: 28px;
    padding: 0 6px 0 4px;
    background: linear-gradient(#2b3037, #1e2227);
    border-top: 1px solid #ffffff14;
    border-bottom: 1px solid #000;
    box-shadow: inset 3px 0 0 var(--cat);
    font: 600 14px/1 var(--legend);
    color: var(--ink-1);
  }
  .handle {
    display: grid;
    place-items: center;
    width: 18px;
    height: 24px;
    margin-left: 4px;
    color: #4c545e;
    cursor: default;
  }
  .handle.movable {
    color: #8a929c;
    cursor: grab;
  }
  .handle.movable:active {
    cursor: grabbing;
  }
  .handle svg {
    width: 8px;
    height: 14px;
    fill: currentColor;
  }
  .slot {
    min-width: 18px;
    height: 18px;
    display: grid;
    place-items: center;
    border-radius: 3px;
    background: #111417;
    box-shadow: inset 0 1px 2px #000;
    color: var(--ink-3);
    font: 600 12px/1 var(--legend);
  }
  .name {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }
  .tag {
    flex: none;
    padding: 2px 6px;
    border-radius: 3px;
    background: #12161a;
    color: var(--ink-2);
    font: 600 11.5px/1 var(--legend);
    letter-spacing: 0.03em;
  }
  .tag.warn {
    background: #2a2116;
    color: #f1dcb8;
  }
  .tag.dim {
    background: none;
    color: var(--ink-3);
  }
  .spacer {
    flex: 1;
  }
  /* the effect's own meters: a level bar and, for compressors, gain reduction growing leftwards */
  .meters {
    flex: none;
    display: flex;
    align-items: center;
    gap: 10px;
    margin-right: 4px;
  }
  .bar {
    position: relative;
    display: block;
    height: 5px;
    border-radius: 1.5px;
    background: #0d0f12;
    box-shadow: inset 0 1px 2px #000, 0 1px 0 #ffffff12;
    overflow: hidden;
  }
  .bar.level {
    width: 72px;
    /* left = -60 dBFS, right = full scale: yellow from about -12, red for the last 3 dB */
    background: linear-gradient(90deg, #2f9c62 0%, #5fd38a 70%, #e6c84d 82%, #e9a23b 93%, #f0554a 96%);
  }
  /* readings arrive about twice a second: the bars glide to each one */
  .cover {
    position: absolute;
    top: 0;
    right: 0;
    bottom: 0;
    background: #0d0f12;
    box-shadow: inset 0 1px 2px #000;
    transition: width 380ms cubic-bezier(0.3, 0.7, 0.4, 1);
  }
  .gr {
    display: flex;
    align-items: center;
    gap: 5px;
    color: #e9a23b;
    font: 600 11.5px/1 var(--legend);
    letter-spacing: 0.03em;
    transition: color 200ms;
  }
  .gr.idle {
    color: var(--ink-3);
  }
  .gr-tag {
    color: var(--ink-3);
  }
  .bar.reduction {
    width: 44px;
  }
  .fill {
    position: absolute;
    top: 0;
    right: 0;
    bottom: 0;
    border-radius: 1.5px;
    background: linear-gradient(270deg, #e9a23b, #f3c06c);
    transition: width 380ms cubic-bezier(0.3, 0.7, 0.4, 1);
  }
  .gr-val {
    width: 46px;
    text-align: right;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .off .meters {
    opacity: 0.55;
  }
  @media (prefers-reduced-motion: reduce) {
    .cover,
    .fill {
      transition: none;
    }
  }
  /* a hardware power switch with a LED */
  .power {
    flex: none;
    display: grid;
    place-items: center;
    width: 22px;
    height: 20px;
    padding: 0;
    border: 0;
    border-radius: 4px;
    background: linear-gradient(#3a4048, #23272d);
    box-shadow: inset 0 1px 0 #ffffff22, 0 1px 2px #000c;
    cursor: pointer;
  }
  .power:active:not(:disabled) {
    box-shadow: inset 0 1px 3px #000c;
  }
  .power:disabled {
    cursor: default;
  }
  .led {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #59616b; /* unknown: neutral */
    box-shadow: inset 0 1px 1px #0008;
    transition: background 150ms, box-shadow 150ms;
  }
  .power.on .led {
    background: #6ff09a;
    box-shadow: 0 0 6px #5fd38a, 0 0 2px #b9ffd0 inset;
  }
  .power.bypassed .led {
    background: #1b1f23;
    box-shadow: inset 0 1px 2px #000;
  }
  .power.busy .led {
    animation: blink 0.6s ease-in-out infinite alternate;
  }
  @keyframes blink {
    to { opacity: 0.3; }
  }
  .icon {
    flex: none;
    width: 24px;
    height: 22px;
    display: grid;
    place-items: center;
    padding: 0;
    border: 0;
    border-radius: 3px;
    background: none;
    color: var(--ink-2);
    font: 700 16px/1 var(--legend);
    cursor: pointer;
  }
  .icon:hover:not(:disabled) {
    background: #ffffff10;
    color: var(--ink-1);
  }
  .icon:disabled {
    opacity: 0.4;
    cursor: default;
  }
  .chev {
    width: 12px;
    height: 12px;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linecap: round;
    stroke-linejoin: round;
    transition: transform 160ms;
  }
  .chev.up {
    transform: rotate(180deg);
  }
  button:focus-visible,
  .menu input:focus-visible {
    outline: 2px solid #b48df0;
    outline-offset: 1px;
  }
  .menu-wrap {
    position: relative;
  }
  .menu {
    position: absolute;
    right: 0;
    top: calc(100% + 4px);
    z-index: 5;
    min-width: 190px;
    display: flex;
    flex-direction: column;
    padding: 4px;
    border-radius: 6px;
    background: #232a32;
    box-shadow: 0 10px 30px #000c;
    animation: pop 100ms ease-out;
  }
  @keyframes pop {
    from { opacity: 0; transform: translateY(-3px); }
  }
  .menu > button {
    height: 30px;
    padding: 0 10px;
    border: 0;
    border-radius: 4px;
    background: none;
    color: var(--ink-1);
    font: 500 14px/1 "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif;
    text-align: left;
    cursor: pointer;
  }
  .menu > button:hover {
    background: #ffffff10;
  }
  .menu > button.danger {
    color: #ffb4aa;
  }
  .namer {
    display: flex;
    gap: 4px;
    padding: 4px;
  }
  .namer input {
    flex: 1;
    min-width: 0;
    width: 180px;
    height: 26px;
    padding: 0 8px;
    border: 1px solid #2f3740;
    border-radius: 4px;
    background: #12161b;
    color: var(--ink-1);
    font: 13px/1 "Segoe UI", system-ui, sans-serif;
  }
  .namer button {
    height: 26px;
    padding: 0 10px;
    border: 0;
    border-radius: 4px;
    background: #b48df0;
    color: #150f22;
    font: 600 13px/1 var(--legend);
    cursor: pointer;
  }
  .body {
    overflow: hidden;
  }
  .face {
    position: relative;
    transition: filter 200ms ease-out;
  }
  /* a bypassed effect looks powered off */
  .off .face {
    filter: brightness(0.42) saturate(0.5);
  }
  /* settings not known yet: a soft sweep over the faceplate */
  .face.reading::after {
    content: "";
    position: absolute;
    inset: 0;
    pointer-events: none;
    background: linear-gradient(100deg, transparent 30%, #ffffff12 50%, transparent 70%) 0 0 / 250% 100%;
    animation: shimmer 1.4s linear infinite;
  }
  @keyframes shimmer {
    from { background-position: 100% 0; }
    to { background-position: -150% 0; }
  }
  .error {
    margin: 0;
    padding: 7px 12px;
    background: #3a1c1a;
    color: #ffd9d4;
    font-size: 13px;
  }
</style>
