<script lang="ts">
  // A rotary control drawn with CSS, for rack units that have no faceplate artwork.
  // Continuous (min..max) or stepped (a list of choices). Drag up / down (Shift = fine),
  // scroll, arrow / Page / Home / End keys; double-click resets a continuous knob.
  let {
    label,
    value,
    min = 0,
    max = 100,
    options,
    display,
    disabled = false,
    reset,
    size = 46,
    onchange,
  }: {
    label: string;
    value: number;
    min?: number;
    max?: number;
    /** stepped: the choices in dial order; overrides min / max */
    options?: { value: number; label: string }[];
    /** the value as text; defaults to the option label or the number */
    display?: string;
    disabled?: boolean;
    /** double-click goes here (continuous only); default: 0 if the range has one, else the middle */
    reset?: number;
    size?: number;
    onchange: (v: number) => void;
  } = $props();

  const SWEEP = 270;
  const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
  function nearest(v: number) {
    if (!options?.length) return 0;
    let best = 0;
    for (let i = 1; i < options.length; i++)
      if (Math.abs(options[i].value - v) < Math.abs(options[best].value - v)) best = i;
    return best;
  }
  const index = $derived(nearest(value));
  const fraction = $derived(
    options?.length
      ? options.length > 1 ? index / (options.length - 1) : 0
      : max > min ? (clamp(value, min, max) - min) / (max - min) : 0,
  );
  const angle = $derived(-SWEEP / 2 + fraction * SWEEP);
  const text = $derived(display ?? (options?.length ? (options[index]?.label ?? String(value)) : String(value)));

  function send(v: number) {
    const next = options?.length ? options[clamp(Math.round(v), 0, options.length - 1)].value : clamp(Math.round(v), min, max);
    if (next !== value) onchange(next);
  }
  /** move by `n` notches: one choice, or 1% of the range (at least 1) */
  function nudge(n: number) {
    if (options?.length) send(index + n);
    else send(value + n * Math.max(1, Math.round((max - min) / 100)));
  }

  let drag: { y: number; from: number } | null = null;
  function down(e: PointerEvent) {
    if (disabled || e.button !== 0) return;
    drag = { y: e.clientY, from: options?.length ? index : value };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    (e.currentTarget as HTMLElement).focus();
  }
  function move(e: PointerEvent) {
    if (!drag || disabled) return;
    const dy = drag.y - e.clientY; // up = more
    if (options?.length) {
      const per = Math.max(10, Math.min(24, 160 / options.length));
      send(drag.from + Math.round(dy / per));
    } else {
      send(drag.from + (dy / (e.shiftKey ? 800 : 180)) * (max - min));
    }
  }
  function wheel(e: WheelEvent) {
    if (disabled) return;
    e.preventDefault();
    nudge(e.deltaY < 0 ? 1 : -1);
  }
  function key(e: KeyboardEvent) {
    if (disabled) return;
    const dir = ({ ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 5, PageDown: -5 } as Record<string, number>)[e.key];
    if (dir !== undefined) {
      e.preventDefault();
      nudge(options?.length ? Math.sign(dir) : dir);
    } else if (e.key === "Home" || e.key === "End") {
      e.preventDefault();
      if (options?.length) send(e.key === "Home" ? 0 : options.length - 1);
      else send(e.key === "Home" ? min : max);
    }
  }
  function dbl() {
    if (disabled || options?.length) return;
    send(reset ?? (min < 0 && max > 0 ? 0 : (min + max) / 2));
  }
</script>

<div class="knob" class:disabled style:--size="{size}px">
  <div
    class="dial"
    role="slider"
    tabindex={disabled ? -1 : 0}
    aria-label={label}
    aria-disabled={disabled}
    aria-valuemin={options?.length ? 0 : min}
    aria-valuemax={options?.length ? options.length - 1 : max}
    aria-valuenow={options?.length ? index : value}
    aria-valuetext={text}
    title="{label}: {text}"
    style:--f={fraction}
    onpointerdown={down}
    onpointermove={move}
    onpointerup={() => (drag = null)}
    onpointercancel={() => (drag = null)}
    onwheel={wheel}
    onkeydown={key}
    ondblclick={dbl}
  >
    <div class="arc"></div>
    {#if options?.length && options.length <= 12}
      {#each options as o, i (o.value)}
        {@const a = -SWEEP / 2 + (options.length > 1 ? i / (options.length - 1) : 0) * SWEEP}
        <span class="tick" class:on={i === index} style:transform="rotate({a}deg)"></span>
      {/each}
    {/if}
    <div class="cap" style:transform="rotate({angle}deg)"><span class="pointer"></span></div>
  </div>
  <span class="label">{label}</span>
  <span class="value">{text}</span>
</div>

<style>
  .knob {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 3px;
    width: calc(var(--size) + 34px);
    min-width: 0;
  }
  .dial {
    position: relative;
    width: var(--size);
    height: var(--size);
    border-radius: 50%;
    cursor: ns-resize;
    touch-action: none;
    outline: none;
  }
  .disabled .dial {
    cursor: default;
  }
  /* the value arc: 270 degrees from 7:30 to 4:30 */
  .arc {
    position: absolute;
    inset: -5px;
    border-radius: 50%;
    background: conic-gradient(
      from -135deg,
      var(--knob-accent, #e9a23b) 0deg calc(var(--f) * 270deg),
      #ffffff14 calc(var(--f) * 270deg) 270deg,
      transparent 270deg
    );
    -webkit-mask: radial-gradient(circle, transparent calc(50% - 3px), #000 calc(50% - 2.5px));
    mask: radial-gradient(circle, transparent calc(50% - 3px), #000 calc(50% - 2.5px));
    transition: opacity 150ms;
  }
  .disabled .arc {
    opacity: 0.35;
  }
  .tick {
    position: absolute;
    left: 50%;
    top: -9px;
    width: 2px;
    height: 4px;
    margin-left: -1px;
    border-radius: 1px;
    background: #ffffff30;
    transform-origin: 1px calc(var(--size) / 2 + 9px);
  }
  .tick.on {
    background: var(--knob-accent, #e9a23b);
  }
  .cap {
    position: absolute;
    inset: 3px;
    border-radius: 50%;
    background:
      radial-gradient(circle at 35% 30%, #5a6370 0%, #2b3139 45%, #15191e 100%);
    box-shadow:
      0 3px 6px #000c,
      0 1px 0 #ffffff1f inset,
      0 -2px 4px #0008 inset;
  }
  .pointer {
    position: absolute;
    left: 50%;
    top: 4px;
    width: 3px;
    height: 30%;
    margin-left: -1.5px;
    border-radius: 2px;
    background: #f2f4f6;
    box-shadow: 0 0 4px #fff6;
  }
  .disabled .pointer {
    background: #8c949e;
    box-shadow: none;
  }
  .dial:focus-visible {
    box-shadow: 0 0 0 2px #14181d, 0 0 0 4px #b48df0;
  }
  .label {
    margin-top: 6px;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font: 600 12px/1.1 var(--legend);
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #c9ced5;
    text-shadow: 0 1px 0 #000;
  }
  .value {
    font: 500 12.5px/1.1 var(--legend);
    font-variant-numeric: tabular-nums;
    color: var(--knob-accent, #e9a23b);
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .disabled .value {
    color: #6b7480;
  }
</style>
