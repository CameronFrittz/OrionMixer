<script lang="ts">
  // An effect's own faceplate: our layout (backend/orion_backend/panels/*.json) drawn with
  // Antelope's pictures, which the backend serves from Antelope's software on this computer.
  // Values come from the same EffectParams the sliders use; every change goes out as
  // onchange(control id, raw value). Pictures marked "toggle": "bypass" call ontoggle.
  // Needles show `fx`, the effect's own output level and gain reduction (fxmeters.ts). Without it
  // (more than 16 effects loaded, offline) output needles show `level`, the output of the mixer
  // strip this AFX channel feeds (after the effects), and gain-reduction needles stay at rest.
  import { BACKEND } from "../api";
  import type { FxMeter } from "../fxmeters";
  import type { AfxPanel, AfxPanelControl, AfxPanelFace, AfxPanelMeter, EffectParamControl, EffectParams } from "../api";

  let {
    panel,
    params,
    valueOf,
    shown,
    locked,
    bypassed = false,
    maxHeight = 600,
    onchange,
    ontoggle,
    toggleBusy = false,
    level = null,
    meterNote = "",
    fx = null,
    compact = false,
    preview = false,
    onbroken,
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
    /** bypass / enable the effect; omitted = the bypass pictures only show the state */
    ontoggle?: () => void;
    toggleBusy?: boolean;
    /** the mixer meter reading for the strip this effect channel feeds: raw 0 (full) .. 96 (silent);
     *  null = no reading (no strip, or silence) */
    level?: number | null;
    /** says where the needles' level comes from */
    meterNote?: string;
    /** this effect's own output level and gain reduction; null = none (then `level` is used) */
    fx?: FxMeter | null;
    /** inline in the rack: no frame, the readout floats over the faceplate, the meter note is
     *  only in the needles' tooltip */
    compact?: boolean;
    /** a picture only (the effect picker's cards): no model selector, nothing to point at,
     *  focus or read out; hidden from assistive technology */
    preview?: boolean;
    /** a picture failed to load (Antelope's software moved or was removed) */
    onbroken?: () => void;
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

  // ---- meters
  /** ASSUMPTION: the raw meter is dB below full scale, and 0 VU sits at -18 dBFS */
  const ZERO_VU_DBFS = -18;
  /** the output level the needles show: the effect's own when it has one, else the mixer strip's */
  const outRaw = $derived(fx ? fx.level : level);
  const vu = $derived(outRaw === null || outRaw === undefined || outRaw >= 96 ? null : -outRaw - ZERO_VU_DBFS);
  /** gain reduction as a needle reading: minus the dB, so 0 = none */
  const grReading = $derived(fx ? -fx.gr : null);
  function showsOutput(m: AfxPanelMeter) {
    if (m.source !== "output") return false;
    const sc = m.source_control;
    if (!sc) return true;
    const p = byId.get(sc.control);
    return !!p && sc.output.includes(valueOf(p));
  }
  /** a gain-reduction needle reads minus dB on its own marks; a VU meter switched to gain reduction
   *  reads it on the VU marks (0 VU = none, -3 VU = 3 dB), as on the hardware */
  const readingOf = (m: AfxPanelMeter) => (showsOutput(m) ? vu : grReading);
  /** the needle angle for a reading (VU, or minus dB of gain reduction); for output the dev tool
   *  panel_preview.py does the same */
  function needleAngle(m: AfxPanelMeter, reading: number | null) {
    const marks = m.marks;
    if (reading === null || !marks?.length) return m.rest;
    const last = marks[marks.length - 1];
    if (reading >= last[0]) return last[1];
    if (reading < marks[0][0]) {
      // more gain reduction than the scale prints: the needle stops at the last mark
      if (!showsOutput(m)) return marks[0][1];
      // below the printed scale: amplitude-linear down to the rest position
      const f = Math.pow(10, (reading - marks[0][0]) / 20);
      return m.rest + f * (marks[0][1] - m.rest);
    }
    for (let i = 1; i < marks.length; i++) {
      const [r0, a0] = marks[i - 1];
      const [r1, a1] = marks[i];
      if (reading <= r1) return a0 + ((reading - r0) / (r1 - r0)) * (a1 - a0);
    }
    return last[1];
  }
  const OWN_NOTE = "Meter shows this effect's own output level. 0 VU = -18 dBFS is assumed.";
  /** where the output needles' level comes from */
  const outNote = $derived(fx ? OWN_NOTE : meterNote);
  const grText = (db: number) => `${db.toFixed(1)} dB`;
  function meterTitle(m: AfxPanelMeter) {
    if (showsOutput(m)) {
      const name = m.source === "output" && m.label ? m.label : "Output level";
      return `${name}: ${outNote || "the output of the mixer strip this effect channel feeds"}`;
    }
    if (!fx) return "Gain reduction: no reading for this effect (the Orion reports the first 16 effects of the rack)";
    if (!m.marks?.length) return `Gain reduction: ${grText(fx.gr)} (this meter has no scale yet)`;
    return `Gain reduction: ${grText(fx.gr)} (this effect's own; the scale of the Orion's reading is assumed)`;
  }
  // natural sizes of a meter's window picture (the needle is only drawn where it is opaque; a CSS
  // mask needs its size) and of the clickable bypass pictures
  let sizes = $state<Record<string, { w: number; h: number }>>({});
  const asked = new Set<string>();
  const plain = (rel: string) => `${BACKEND}/api/orion/afx-art/${encodeURI(rel)}`;
  $effect(() => {
    const rels = [
      ...(face.meters ?? []).map((m) => m.clip?.image),
      ...(face.static ?? []).filter((x) => x.toggle === "bypass").map((x) => x.image),
    ];
    for (const rel of rels) {
      if (!rel || asked.has(rel)) continue;
      asked.add(rel);
      const im = new Image();
      im.onload = () => (sizes[rel] = { w: im.naturalWidth, h: im.naturalHeight });
      im.src = plain(rel);
    }
  });
  function maskStyle(m: AfxPanelMeter) {
    const c = m.clip;
    if (!c) return "";
    const sz = sizes[c.image];
    if (!sz) return "visibility:hidden";
    const k = c.scale ?? 1;
    const v = `url('${plain(c.image)}') ${c.x}px ${c.y}px / ${sz.w * k}px ${sz.h * k}px no-repeat`;
    return `-webkit-mask:${v};mask:${v}`;
  }

  const hotText = $derived.by(() => {
    const p = hot ? byId.get(hot) : undefined;
    const c = p && face.controls.find((x) => x.control === p.id);
    return p && c ? `${title(c, p)}: ${text(p)}` : "";
  });
</script>

<div class="plugin" class:compact class:preview bind:clientWidth={boxW} aria-hidden={preview || undefined}>
  {#if picker && panel.variants && !preview}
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
    <div class="stage" role={preview ? undefined : "group"} aria-label={preview ? undefined : `${params.name} panel`}
      style:width="{face.width}px" style:height="{face.height}px" style:transform="scale({k})">
      <img class="bg" src={src(face.background)} alt="" draggable="false" onerror={() => onbroken?.()} />
      {#each face.static ?? [] as s, i (i)}
        {@const rel = bypassed && s.bypassed ? s.bypassed : s.image}
        <img class="still" alt="" draggable="false" src={src(rel)}
          style:left="{s.x}px" style:top="{s.y}px" style:transform="scale({(s.scale ?? 1) * (doubled(rel) ? 0.5 : 1)})" />
      {/each}

      {#each face.meters ?? [] as m, i (i)}
        {@const k = m.scale ?? 1}
        {@const px = (m.pivot_x ?? m.frame_w / 2) * k}
        {@const py = (m.pivot_y ?? m.frame_h) * k}
        <div class="window" style={maskStyle(m)}>
          <div class="needle" style:left="{m.x - px}px" style:top="{m.y - py}px"
            style:width="{m.frame_w * k}px" style:height="{m.frame_h * k}px"
            style:transform-origin="{px}px {py}px"
            style:transform="rotate({needleAngle(m, readingOf(m))}deg)">
            <img alt="" draggable="false" src={src(m.image)} />
          </div>
        </div>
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

      {#if !preview}
      <!-- meters only explain themselves -->
      {#each face.meters ?? [] as m, i (i)}
        {@const r = Math.max(m.frame_h * (m.scale ?? 1), 24) * 0.8}
        <div class="meter-hit" title={meterTitle(m)}
          style:left="{m.x - r}px" style:top="{m.y - r}px" style:width="{2 * r}px" style:height="{r}px"></div>
      {/each}

      <!-- bypass pictures, under the controls: where they overlap, the control wins -->
      {#if ontoggle}
        {#each face.static ?? [] as s, i (i)}
          {#if s.toggle === "bypass" && sizes[s.image]}
            <button class="toggle" disabled={toggleBusy}
              style:left="{s.x}px" style:top="{s.y}px"
              style:width="{sizes[s.image].w * (s.scale ?? 1)}px"
              style:height="{sizes[s.image].h * (s.scale ?? 1)}px"
              aria-label={bypassed ? `Switch ${params.name} on` : `Bypass ${params.name}`}
              aria-pressed={!bypassed}
              title={bypassed ? "Bypassed. Click to switch the effect on (experimental)" : "On. Click to bypass the effect (experimental)"}
              onclick={ontoggle}></button>
          {/if}
        {/each}
      {/if}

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
      {/if}

    </div>
  </div>
  {#if !preview}
  <p class="readout" class:shown={!!hotText} aria-live="polite">{hotText || " "}</p>
  {#if face.meters?.length && outNote && !compact}<p class="meter-note">{outNote}</p>{/if}
  {/if}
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
  .window {
    position: absolute;
    inset: 0;
    pointer-events: none;
  }
  .needle {
    position: absolute;
    /* ballistics: readings arrive about twice a second, so the needle takes about 400 ms to
       swing to each one and is nearly always moving, like a real VU meter */
    transition: transform 400ms cubic-bezier(0.3, 0.7, 0.4, 1);
  }
  .meter-hit {
    position: absolute;
    border-radius: 50% 50% 0 0;
  }
  .toggle {
    position: absolute;
    padding: 0;
    border: 0;
    background: none;
    cursor: pointer;
    outline: none;
  }
  .toggle:disabled {
    cursor: progress;
  }
  .toggle:focus-visible {
    box-shadow: 0 0 0 1.5px #fff, 0 0 0 3px #b48df0;
  }
  .meter-note {
    margin: -4px 0 0;
    font-size: 12px;
    color: var(--ink-3);
    text-align: center;
  }
  .compact {
    position: relative;
    gap: 6px;
  }
  .compact .fit {
    border-radius: 0;
    box-shadow: none;
  }
  .compact .readout {
    position: absolute;
    left: 50%;
    bottom: 8px;
    transform: translateX(-50%);
    padding: 5px 10px;
    border-radius: 4px;
    background: #0d0f12e6;
    color: var(--ink-1);
    box-shadow: 0 2px 10px #000a;
    pointer-events: none;
    opacity: 0;
    transition: opacity 120ms;
    white-space: nowrap;
  }
  .compact .readout.shown {
    opacity: 1;
  }
  .preview {
    pointer-events: none;
  }
  .preview .needle {
    transition: none;
  }
  .compact .variant {
    padding: 0 10px;
  }
  .readout {
    margin: 0;
    font: 600 13px/1 var(--legend);
    color: var(--ink-2);
    font-variant-numeric: tabular-nums;
  }
</style>
