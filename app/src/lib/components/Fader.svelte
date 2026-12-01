<script lang="ts">
  // Vertical fader with an optional meter lane. Position is 0..1 (top = 1).
  // Drag, scroll, arrow keys; double-click resets. Shift = fine.
  let {
    pos,
    label,
    meter = null,
    resetPos = 1,
    disabled = false,
    onchange,
  }: {
    pos: number;
    label: string;
    meter?: number | null; // 0..1 linear meter fill, null = no lane
    resetPos?: number;
    disabled?: boolean;
    onchange: (pos: number) => void;
  } = $props();

  let track: HTMLDivElement;
  let dragging = $state(false);
  let startY = 0;
  let startPos = 0;

  const clamp = (v: number) => Math.min(1, Math.max(0, v));

  function down(e: PointerEvent) {
    if (disabled) return;
    dragging = true;
    startY = e.clientY;
    startPos = pos;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    // clicking the track away from the cap jumps there; grabbing the cap doesn't
    const r = track.getBoundingClientRect();
    const travel = r.height - 28;
    const clicked = clamp(1 - (e.clientY - r.top - 14) / travel);
    if (Math.abs(clicked - pos) * travel > 16) {
      startPos = clicked;
      onchange(clicked);
    }
  }
  function move(e: PointerEvent) {
    if (!dragging) return;
    const h = track.getBoundingClientRect().height - 28;
    const scale = e.shiftKey ? 0.2 : 1;
    onchange(clamp(startPos - ((e.clientY - startY) / h) * scale));
  }
  function up() {
    dragging = false;
  }
  function wheel(e: WheelEvent) {
    if (disabled) return;
    e.preventDefault();
    onchange(clamp(pos - Math.sign(e.deltaY) * (e.shiftKey ? 0.005 : 0.02)));
  }
  function key(e: KeyboardEvent) {
    const step = e.shiftKey ? 0.005 : 0.02;
    const map: Record<string, number> = { ArrowUp: step, ArrowDown: -step, PageUp: 0.1, PageDown: -0.1 };
    if (e.key in map) {
      e.preventDefault();
      onchange(clamp(pos + map[e.key]));
    } else if (e.key === "Home") onchange(resetPos);
  }

  const meterColor = (m: number) => (m > 0.94 ? "var(--clip)" : m > 0.81 ? "var(--hot)" : "var(--sig)");
</script>

<div class="fader" class:disabled>
  <div
    class="track"
    bind:this={track}
    role="slider"
    tabindex={disabled ? -1 : 0}
    aria-label={label}
    aria-valuemin={0}
    aria-valuemax={100}
    aria-valuenow={Math.round(pos * 100)}
    onpointerdown={down}
    onpointermove={move}
    onpointerup={up}
    onpointercancel={up}
    onwheel={wheel}
    onkeydown={key}
    ondblclick={() => !disabled && onchange(resetPos)}
  >
    <div class="slot"></div>
    <div class="unity" style:bottom="calc({resetPos} * (100% - 28px) + 14px)"></div>
    <div class="cap" class:active={dragging} style:bottom="calc({pos} * (100% - 28px))"></div>
  </div>
  {#if meter !== null}
    <div class="meter" aria-hidden="true">
      <div class="fill" style:height="{meter * 100}%" style:background={meterColor(meter)}></div>
    </div>
  {/if}
</div>

<style>
  .fader {
    display: flex;
    gap: 6px;
    height: 100%;
    min-height: 140px;
    justify-content: center;
  }
  .track {
    position: relative;
    width: 30px;
    cursor: ns-resize;
    touch-action: none;
    border-radius: 4px;
  }
  .track:focus-visible {
    outline: 2px solid var(--mix);
    outline-offset: 2px;
  }
  .slot {
    position: absolute;
    left: 50%;
    top: 14px;
    bottom: 14px;
    width: 4px;
    transform: translateX(-50%);
    background: #06080a;
    border-radius: 2px;
    box-shadow: inset 0 1px 1px #000, 0 1px 0 #ffffff10;
    pointer-events: none;
  }
  .unity {
    position: absolute;
    left: 3px;
    right: 3px;
    height: 1px;
    background: var(--ink-3);
    pointer-events: none;
  }
  .cap {
    position: absolute;
    left: 0;
    width: 30px;
    height: 28px;
    border-radius: 3px;
    background:
      linear-gradient(to bottom, transparent 12px, var(--mix) 12px, var(--mix) 16px, transparent 16px),
      linear-gradient(to bottom, #4a525d, #2b3139 45%, #22272e 55%, #39414b);
    box-shadow: 0 3px 6px #0009, inset 0 1px 0 #ffffff26;
    pointer-events: none;
    transition: box-shadow 0.1s;
  }
  .cap.active {
    box-shadow: 0 0 0 1px var(--mix), 0 4px 10px #000b, inset 0 1px 0 #ffffff26;
  }
  .meter {
    position: relative;
    width: 6px;
    margin: 14px 0;
    background: #06080a;
    border-radius: 1px;
    overflow: hidden;
    /* segment gaps */
    mask: repeating-linear-gradient(to top, #000 0 3px, transparent 3px 4px);
  }
  .fill {
    position: absolute;
    bottom: 0;
    left: 0;
    right: 0;
    transition: height 60ms linear;
  }
  .disabled {
    opacity: 0.4;
  }
  .disabled .track {
    cursor: default;
  }
  @media (prefers-reduced-motion: reduce) {
    .fill { transition: none; }
  }
</style>
