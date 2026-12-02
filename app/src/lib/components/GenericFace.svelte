<script lang="ts" module>
  /** one control on a generic rack unit; the parent turns its own settings into these */
  export type FaceControl = {
    id: string;
    label: string;
    value: number;
    /** continuous */
    min: number;
    max: number;
    /** stepped / switch: the choices in dial order */
    options?: { value: number; label: string }[];
    display: string;
    locked: boolean;
  };
</script>

<script lang="ts">
  // A rack unit for effects that have no faceplate artwork: a brushed dark-metal panel drawn
  // with CSS, the name engraved, the settings as round knobs (or small switches).
  import Knob from "./Knob.svelte";

  let {
    name,
    controls = [],
    note = "",
    onchange,
  }: {
    name: string;
    controls?: FaceControl[];
    /** shown where the controls would be (no controls, or not read yet) */
    note?: string;
    onchange?: (id: string, v: number) => void;
  } = $props();

  /** a few short choices read better as a switch than as a dial */
  const isSwitch = (c: FaceControl) =>
    !!c.options && c.options.length >= 2 && c.options.length <= 3 && c.options.every((o) => o.label.length <= 7);
</script>

<div class="face">
  <span class="screw tl" aria-hidden="true"></span>
  <span class="screw tr" aria-hidden="true"></span>
  <span class="screw bl" aria-hidden="true"></span>
  <span class="screw br" aria-hidden="true"></span>
  <div class="plate">
    <div class="brand">
      <span class="name">{name}</span>
      <span class="maker">Orion · AFX</span>
    </div>
    {#if controls.length}
      <div class="controls">
        {#each controls as c (c.id)}
          {#if isSwitch(c)}
            <div class="switch">
              <div class="seg" role="radiogroup" aria-label={c.label}>
                {#each c.options! as o (o.value)}
                  <button role="radio" aria-checked={c.value === o.value} disabled={c.locked}
                    onclick={() => c.value !== o.value && onchange?.(c.id, o.value)}>{o.label}</button>
                {/each}
              </div>
              <span class="label">{c.label}</span>
            </div>
          {:else}
            <Knob label={c.label} value={c.value} min={c.min} max={c.max} options={c.options} display={c.display}
              disabled={c.locked} onchange={(v) => onchange?.(c.id, v)} />
          {/if}
        {/each}
      </div>
    {/if}
    {#if note}<p class="note">{note}</p>{/if}
  </div>
</div>

<style>
  .face {
    position: relative;
    min-height: 120px;
    padding: 16px 34px;
    background:
      repeating-linear-gradient(90deg, #ffffff05 0 1px, transparent 1px 3px),
      linear-gradient(180deg, #353b43 0%, #262b31 18%, #1f2328 82%, #181b1f 100%);
    box-shadow: inset 0 1px 0 #ffffff1c, inset 0 -1px 0 #0009;
    container-type: inline-size;
  }
  .screw {
    position: absolute;
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: radial-gradient(circle at 35% 35%, #9aa2ab, #4a5058 60%, #2a2e33);
    box-shadow: 0 1px 1px #000a;
  }
  .screw::after {
    content: "";
    position: absolute;
    left: 1px;
    right: 1px;
    top: 4px;
    height: 1px;
    background: #1a1d21;
    transform: rotate(35deg);
  }
  .tl { left: 12px; top: 10px; }
  .tr { right: 12px; top: 10px; }
  .bl { left: 12px; bottom: 10px; }
  .br { right: 12px; bottom: 10px; }
  .plate {
    display: flex;
    align-items: center;
    gap: 26px;
    min-height: 88px;
  }
  .brand {
    flex: none;
    width: 150px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .name {
    font: 700 22px/1 var(--legend);
    letter-spacing: 0.04em;
    text-transform: uppercase;
    /* engraved into the metal */
    color: #d3d8de;
    text-shadow: 0 -1px 0 #000c, 0 1px 0 #ffffff14;
    overflow-wrap: anywhere;
  }
  .maker {
    font: 600 11px/1 var(--legend);
    letter-spacing: 0.18em;
    text-transform: uppercase;
    color: #8a929c;
  }
  .controls {
    flex: 1;
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    gap: 14px 8px;
  }
  .switch {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 9px;
    padding-top: 12px;
  }
  .seg {
    display: flex;
    gap: 2px;
    padding: 2px;
    border-radius: 4px;
    background: #111417;
    box-shadow: inset 0 1px 3px #000c, 0 1px 0 #ffffff14;
  }
  .seg button {
    height: 24px;
    padding: 0 9px;
    border: 0;
    border-radius: 3px;
    background: none;
    color: #8a929c;
    font: 600 12.5px/1 var(--legend);
    cursor: pointer;
  }
  .seg button[aria-checked="true"] {
    background: linear-gradient(#4a525c, #343a42);
    color: #ffe2b0;
    box-shadow: inset 0 1px 0 #ffffff22, 0 0 6px #e9a23b55;
  }
  .seg button:focus-visible {
    outline: 2px solid #b48df0;
    outline-offset: 1px;
  }
  .seg button:disabled {
    cursor: default;
    opacity: 0.55;
  }
  .label {
    font: 600 12px/1.1 var(--legend);
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #c9ced5;
    text-shadow: 0 1px 0 #000;
  }
  .note {
    flex: 1;
    margin: 0;
    font-size: 13px;
    color: #9aa2ab;
  }
  @container (max-width: 560px) {
    .plate {
      flex-direction: column;
      align-items: flex-start;
      gap: 12px;
    }
  }
</style>
