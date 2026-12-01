<script lang="ts">
  // Horizontal value bar: pan (bipolar, fills from center), sends and parameters
  // (fill from the left). Drag, scroll or arrows; double-click resets.
  let {
    value,
    min,
    max,
    label,
    display,
    bipolar = false,
    reset = bipolar ? 0 : min,
    step = 1,
    disabled = false,
    onchange,
  }: {
    value: number;
    min: number;
    max: number;
    label: string;
    display: string;
    bipolar?: boolean;
    reset?: number;
    step?: number;
    disabled?: boolean;
    onchange: (v: number) => void;
  } = $props();

  let el: HTMLDivElement;
  let dragging = false;
  let startX = 0;
  let startV = 0;
  const clamp = (v: number) => Math.min(max, Math.max(min, Math.round(v / step) * step));
  const frac = $derived((value - min) / (max - min));
  const center = $derived(bipolar ? (0 - min) / (max - min) : 0);

  function down(e: PointerEvent) {
    if (disabled) return;
    dragging = true;
    startX = e.clientX;
    startV = value;
    el.setPointerCapture(e.pointerId);
  }
  function move(e: PointerEvent) {
    if (!dragging) return;
    const w = el.getBoundingClientRect().width;
    const fine = e.shiftKey ? 0.2 : 1;
    onchange(clamp(startV + ((e.clientX - startX) / w) * (max - min) * fine));
  }
  function wheel(e: WheelEvent) {
    if (disabled) return;
    e.preventDefault();
    onchange(clamp(value - Math.sign(e.deltaY) * step * (e.shiftKey ? 1 : 2)));
  }
  function key(e: KeyboardEvent) {
    const d = { ArrowRight: step, ArrowUp: step, ArrowLeft: -step, ArrowDown: -step }[e.key];
    if (d !== undefined) {
      e.preventDefault();
      onchange(clamp(value + d));
    }
  }
</script>

<div
  class="bar"
  class:disabled
  bind:this={el}
  role="slider"
  tabindex={disabled ? -1 : 0}
  aria-label={label}
  aria-valuemin={min}
  aria-valuemax={max}
  aria-valuenow={value}
  aria-valuetext={display}
  title={label}
  onpointerdown={down}
  onpointermove={move}
  onpointerup={() => (dragging = false)}
  onpointercancel={() => (dragging = false)}
  onwheel={wheel}
  onkeydown={key}
  ondblclick={() => !disabled && onchange(reset)}
>
  <div
    class="fill"
    style:left="{Math.min(center, frac) * 100}%"
    style:width="{Math.abs(frac - center) * 100}%"
  ></div>
  {#if bipolar}<div class="mid"></div>{/if}
  <span class="readout">{display}</span>
</div>

<style>
  .bar {
    position: relative;
    height: 18px;
    background: #0a0d10;
    border-radius: 3px;
    box-shadow: inset 0 1px 2px #000c;
    cursor: ew-resize;
    touch-action: none;
    overflow: hidden;
  }
  .bar:focus-visible {
    outline: 2px solid var(--mix);
    outline-offset: 1px;
  }
  .fill {
    position: absolute;
    top: 0;
    bottom: 0;
    background: color-mix(in oklab, var(--mix) 55%, transparent);
  }
  .mid {
    position: absolute;
    left: 50%;
    top: 3px;
    bottom: 3px;
    width: 1px;
    background: var(--ink-3);
  }
  .readout {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    font: 500 12px/1 var(--legend);
    color: var(--ink-1);
    letter-spacing: 0.02em;
    pointer-events: none;
    font-variant-numeric: tabular-nums;
  }
  .disabled {
    opacity: 0.35;
    cursor: default;
  }
</style>
