<script lang="ts">
  // An effect's own faceplate: our layout (backend/orion_backend/panels/*.json) drawn with
  // Antelope's pictures, which the backend serves from Antelope's software on this computer.
  // Values come from the same EffectParams the sliders use; every change goes out as
  // onchange(control id, raw value).
  import { BACKEND } from "../api";
  import type { AfxPanel, AfxPanelControl, AfxPanelFace, EffectParamControl, EffectParams } from "../api";

  let {
    panel,
    params,
    valueOf,
    shown,
    locked,
    bypassed = false,
    maxHeight = 600,
    onchange,
  }: {
    panel: AfxPanel;
    params: EffectParams;
    /** current raw value (a change still on its way to the Orion included) */
    valueOf: (c: EffectParamControl) => number;
    /** the value as text */
    shown: (c: EffectParamControl) => string;
    locked: (c: EffectParamControl) => boolean;
    bypassed?: boolean;
    maxHeight?: number;
    onchange: (control: string, value: number) => void;
  } = $props();

  const byId = $derived(new Map(params.controls.map((c) => [c.id, c])));
  const picker = $derived(panel.variants ? byId.get(panel.variants.control) : undefined);
  const face: AfxPanelFace = $derived(
    (picker && panel.variants?.faces.find((f) => f.value === valueOf(picker))) || panel,
  );
  const hidpi = $derived(new Set(panel.hidpi));

  let boxW = $state(0);
  const k = $derived(Math.max(0.2, Math.min(boxW / face.width, maxHeight / face.height, 2.5)) || 1);
  const sharp = $derived(k * (globalThis.devicePixelRatio || 1) > 1.05);
  /** the double-size version of a picture is used when it would otherwise be blown up */
  const doubled = (rel: string) => sharp && hidpi.has(rel);
  const src = (rel: string) =>
    `${BACKEND}/api/orion/afx-art/${encodeURI(doubled(rel) ? rel.slice(0, -4) + "@2x.png" : rel)}`;

  // ---- value <-> position
  const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
  /** the raw values a control can take, in order; null = every whole number from min to max */
  function steps(c: AfxPanelControl, p: EffectParamControl): number[] | null {
    if (c.values) return c.values;
    if (c.kind === "stepped" || c.kind === "switch") return Array.from({ length: p.max - p.min + 1 }, (_, i) => p.min + i);
    return null;
  }
  function nearest(list: number[], v: number) {
    let best = 0;
    for (let i = 1; i < list.length; i++) if (Math.abs(list[i] - v) < Math.abs(list[best] - v)) best = i;
    return best;
  }
  /** 0..1 along the control's travel (the dev tool panel_preview.py does the same) */
  function fraction(c: AfxPanelControl, p: EffectParamControl, v: number) {
    const f = c.values
      ? nearest(c.values, v) / (c.values.length - 1)
      : (clamp(v, p.min, p.max) - p.min) / (p.max - p.min);
    return c.invert ? 1 - f : f;
  }
  function frame(c: AfxPanelControl, f: number) {
    const n = c.frames ?? c.images?.length ?? 1;
    const lo = c.frame_min ?? 0;
    const hi = c.frame_max ?? n - 1;
    return (((Math.round(lo + f * (hi - lo)) % n) + n) % n);
  }
  const angle = (c: AfxPanelControl, f: number) =>
    c.angles ? c.angles[Math.round(f * (c.angles.length - 1))] : c.angle_min! + f * (c.angle_max! - c.angle_min!);
  const size = (c: AfxPanelControl) => ({ w: c.frame_w * (c.scale ?? 1), h: c.frame_h * (c.scale ?? 1) });
  /** where the mouse grabs it: the knob itself, not the shadow around it in the picture */
  function grab(c: AfxPanelControl) {
    const { w, h } = size(c);
    if (c.handle) {
      const t = c.travel ?? 0;
      return c.axis === "y"
        ? { x: c.x, y: c.y + Math.min(0, t), w, h: h + Math.abs(t) }
        : { x: c.x + Math.min(0, t), y: c.y, w: w + Math.abs(t), h };
    }
    const inner = c.image ? 0.56 : 1;
    return { x: c.x + (w * (1 - inner)) / 2, y: c.y + (h * (1 - inner)) / 2, w: w * inner, h: h * inner };
  }
  const text = (p: EffectParamControl) => p.options?.[String(valueOf(p))] ?? shown(p);
  const title = (c: AfxPanelControl, p: EffectParamControl) => c.label ?? p.label;

  // ---- interaction
  let hot = $state<string | null>(null); // the control under the mouse / being moved
  let drag: { id: string; y: number; x: number; from: number; index: number; moved: boolean } | null = null;

  function send(c: AfxPanelControl, p: EffectParamControl, v: number) {
    const list = steps(c, p);
    const next = list ? list[clamp(nearest(list, v), 0, list.length - 1)] : clamp(Math.round(v), p.min, p.max);
    if (next !== valueOf(p)) onchange(p.id, next);
  }
  /** one notch up or down (the way the picture turns, so "up" is always clockwise / on) */
  function nudge(c: AfxPanelControl, p: EffectParamControl, dir: number, big = false) {
    const d = (c.invert ? -dir : dir) * (big ? 5 : 1);
    const list = steps(c, p);
    if (list) send(c, p, list[clamp(nearest(list, valueOf(p)) + d, 0, list.length - 1)]);
    else send(c, p, valueOf(p) + d * Math.max(1, Math.round((p.max - p.min) / 100)));
  }
  function cycle(c: AfxPanelControl, p: EffectParamControl, back = false) {
    const list = steps(c, p)!;
    const i = nearest(list, valueOf(p));
    send(c, p, list[(i + (back ? list.length - 1 : 1)) % list.length]);
  }
  function down(e: PointerEvent, c: AfxPanelControl, p: EffectParamControl) {
    if (locked(p) || e.button !== 0) return;
    const list = steps(c, p);
    drag = { id: p.id, x: e.clientX, y: e.clientY, from: valueOf(p), index: list ? nearest(list, valueOf(p)) : 0, moved: false };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  }
  function move(e: PointerEvent, c: AfxPanelControl, p: EffectParamControl) {
    if (!drag || drag.id !== p.id) return;
    const dx = e.clientX - drag.x;
    const dy = drag.y - e.clientY; // up = more
    if (!drag.moved && Math.abs(dx) < 3 && Math.abs(dy) < 3) return;
    drag.moved = true;
    if (c.kind === "switch") return;
    const sign = c.invert ? -1 : 1;
    const list = steps(c, p);
    if (c.handle) {
      const along = (c.axis === "y" ? -dy : dx) / (Math.abs(c.travel ?? 1) * k) * Math.sign(c.travel ?? 1);
      send(c, p, drag.from + sign * along * (p.max - p.min));
    } else if (list) {
      const per = Math.max(8, Math.min(22, 160 / list.length)); // px per step
      send(c, p, list[clamp(drag.index + sign * Math.round(dy / per), 0, list.length - 1)]);
    } else {
      send(c, p, drag.from + sign * (dy / (e.shiftKey ? 800 : 180)) * (p.max - p.min));
    }
  }
  function up(c: AfxPanelControl, p: EffectParamControl, e: PointerEvent) {
    const d = drag;
    drag = null;
    if (!d || d.id !== p.id || d.moved || locked(p)) return;
    if (c.kind === "switch" || c.kind === "stepped") cycle(c, p, e.shiftKey); // a plain click
  }
  function wheel(e: WheelEvent, c: AfxPanelControl, p: EffectParamControl) {
    if (locked(p)) return;
    e.preventDefault();
    nudge(c, p, e.deltaY < 0 ? 1 : -1);
  }
  function key(e: KeyboardEvent, c: AfxPanelControl, p: EffectParamControl) {
    if (locked(p)) return;
    const dir = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 1, PageDown: -1 }[e.key];
    if (dir !== undefined) {
      e.preventDefault();
      nudge(c, p, dir, e.key.startsWith("Page"));
    } else if ((e.key === "Enter" || e.key === " ") && c.kind === "switch") {
      e.preventDefault();
      cycle(c, p);
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      const list = steps(c, p) ?? [p.min, p.max];
      send(c, p, (e.key === "Home") !== !!c.invert ? list[0] : list[list.length - 1]);
    }
  }
  /** double-click: a knob or slider goes back to 0 if it has one in the middle, else to its middle */
  function reset(c: AfxPanelControl, p: EffectParamControl) {
    if (locked(p) || c.kind === "switch" || c.kind === "stepped") return;
    send(c, p, p.min < 0 && p.max > 0 ? 0 : (p.min + p.max) / 2);
  }

  const hotText = $derived.by(() => {
    const p = hot ? byId.get(hot) : undefined;
    const c = p && face.controls.find((x) => x.control === p.id);
    return p && c ? `${title(c, p)}: ${text(p)}` : "";
  });
</script>

<div class="plugin" bind:clientWidth={boxW}>
  {#if picker && panel.variants}
    <label class="variant">
      <span>{picker.label}</span>
      <select value={String(valueOf(picker))} disabled={locked(picker)}
        onchange={(e) => onchange(picker.id, Number(e.currentTarget.value))}>
        {#if !panel.variants.faces.some((f) => f.value === valueOf(picker))}
          <option value={String(valueOf(picker))}>{valueOf(picker)}</option>
        {/if}
        {#each panel.variants.faces as f (f.value)}
          <option value={String(f.value)}>{f.name || f.value}</option>
        {/each}
      </select>
    </label>
  {/if}

  <div class="fit" style:width="{face.width * k}px" style:height="{face.height * k}px">
    <div class="stage" role="group" aria-label="{params.name} panel"
      style:width="{face.width}px" style:height="{face.height}px" style:transform="scale({k})">
      <img class="bg" src={src(face.background)} alt="" draggable="false" />
      {#each face.static ?? [] as s, i (i)}
        {@const rel = bypassed && s.bypassed ? s.bypassed : s.image}
        <img class="still" alt="" draggable="false" src={src(rel)}
          style:left="{s.x}px" style:top="{s.y}px" style:transform="scale({(s.scale ?? 1) * (doubled(rel) ? 0.5 : 1)})" />
      {/each}

      {#each face.controls as c (c.control)}
        {@const p = byId.get(c.control)}
        {#if p}
          {@const f = fraction(c, p, valueOf(p))}
          {@const sz = size(c)}
          <div class="art" style:left="{c.x}px" style:top="{c.y}px" style:width="{sz.w}px" style:height="{sz.h}px">
            {#if c.image}
              {@const n = c.frames ?? 1}
              <div class="strip"
                style:background-image="url('{src(c.image)}')"
                style:background-size={c.axis === "y" ? `${sz.w}px ${sz.h * n}px` : `${sz.w * n}px ${sz.h}px`}
                style:background-position={c.axis === "y" ? `0 ${-frame(c, f) * sz.h}px` : `${-frame(c, f) * sz.w}px 0`}></div>
            {:else if c.images}
              {#each c.images as rel, i (i)}
                <img alt="" draggable="false" src={src(rel)} style:opacity={i === frame(c, f) ? 1 : 0} />
              {/each}
            {:else if c.pointer}
              {#each c.under ?? [] as rel, i (i)}<img alt="" draggable="false" src={src(rel)} />{/each}
              <img alt="" draggable="false" src={src(c.pointer)} style:transform="rotate({angle(c, f)}deg)" />
              {#each c.over ?? [] as rel, i (i)}<img alt="" draggable="false" src={src(rel)} />{/each}
            {:else if c.handle}
              <img alt="" draggable="false" src={src(c.handle)}
                style:transform={c.axis === "y" ? `translateY(${f * (c.travel ?? 0)}px)` : `translateX(${f * (c.travel ?? 0)}px)`} />
            {/if}
          </div>
        {/if}
      {/each}

      <!-- what the mouse and keyboard reach, above every picture -->
      {#each face.controls as c (c.control)}
        {@const p = byId.get(c.control)}
        {#if p}
          {@const g = grab(c)}
          {@const list = steps(c, p)}
          <!-- svelte-ignore a11y_no_noninteractive_tabindex (the role is always button or slider) -->
          <div
            class="grab {c.kind}"
            class:locked={locked(p)}
            class:round={!c.handle && c.kind !== "switch"}
            style:left="{g.x}px" style:top="{g.y}px" style:width="{g.w}px" style:height="{g.h}px"
            role={c.kind === "switch" ? "button" : "slider"}
            tabindex={locked(p) ? -1 : 0}
            aria-label={c.kind === "switch" ? `${title(c, p)}: ${text(p)}` : title(c, p)}
            aria-disabled={locked(p)}
            aria-valuemin={c.kind === "switch" ? undefined : list ? 0 : p.min}
            aria-valuemax={c.kind === "switch" ? undefined : list ? list.length - 1 : p.max}
            aria-valuenow={c.kind === "switch" ? undefined : list ? nearest(list, valueOf(p)) : valueOf(p)}
            aria-valuetext={c.kind === "switch" ? undefined : text(p)}
            title="{title(c, p)}: {text(p)}"
            onpointerdown={(e) => down(e, c, p)}
            onpointermove={(e) => move(e, c, p)}
            onpointerup={(e) => up(c, p, e)}
            onpointercancel={() => (drag = null)}
            onpointerenter={() => (hot = p.id)}
            onpointerleave={() => !drag && hot === p.id && (hot = null)}
            onfocus={() => (hot = p.id)}
            onblur={() => hot === p.id && (hot = null)}
            onwheel={(e) => wheel(e, c, p)}
            onkeydown={(e) => key(e, c, p)}
            ondblclick={() => reset(c, p)}
          ></div>
        {/if}
      {/each}
    </div>
  </div>
  <p class="readout" aria-live="polite">{hotText || " "}</p>
</div>

<style>
  .plugin {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 10px;
    width: 100%;
    min-width: 0;
  }
  .variant {
    align-self: flex-start;
    display: flex;
    align-items: center;
    gap: 8px;
    font: 600 13px/1 var(--legend);
    color: var(--ink-2);
  }
  .variant select {
    height: 26px;
    padding: 0 6px;
    border: 1px solid #2f3740;
    border-radius: 4px;
    background: #12161b;
    color: var(--ink-1);
    font: 600 13px/1 var(--legend);
  }
  .fit {
    position: relative;
    flex: none;
    overflow: hidden;
    border-radius: 4px;
    box-shadow: 0 6px 30px #000a;
    background: #000;
  }
  .stage {
    position: absolute;
    left: 0;
    top: 0;
    transform-origin: 0 0;
    overflow: hidden;
    user-select: none;
  }
  .stage img {
    position: absolute;
    left: 0;
    top: 0;
    width: 100%;
    height: 100%;
    pointer-events: none;
  }
  .stage img.still {
    width: auto;
    height: auto;
    transform-origin: 0 0;
  }
  .art {
    position: absolute;
    pointer-events: none;
  }
  .strip {
    position: absolute;
    inset: 0;
    background-repeat: no-repeat;
  }
  .grab {
    position: absolute;
    cursor: ns-resize;
    touch-action: none;
    outline: none;
  }
  .grab.round {
    border-radius: 50%;
  }
  .grab.switch {
    cursor: pointer;
  }
  .grab.slider {
    cursor: ew-resize;
  }
  .grab.locked {
    cursor: default;
  }
  .grab:focus-visible {
    box-shadow: 0 0 0 1.5px #fff, 0 0 0 3px #b48df0;
  }
  .readout {
    margin: 0;
    font: 600 13px/1 var(--legend);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
</style>
