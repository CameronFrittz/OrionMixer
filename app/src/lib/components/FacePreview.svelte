<script lang="ts">
  // A picture of an effect's whole faceplate for the effect picker: every control at rest, nothing
  // to point at. The layout is only asked for (once per app run, api.afxPanelCached) when the card
  // scrolls into view; until then, and whenever anything fails, the card's plain picture shows.
  import { onMount } from "svelte";
  import { afxPanelCached } from "../api";
  import type { AfxPanel, AfxPanelControl, EffectParamControl, EffectParams } from "../api";
  import PluginPanel from "./PluginPanel.svelte";

  let { type_id, onfail }: { type_id: number; onfail: () => void } = $props();

  let el: HTMLElement;
  let panel = $state<AfxPanel | null>(null);
  let w = $state(0);
  let h = $state(0);

  onMount(() => {
    let alive = true;
    const fail = () => alive && onfail();
    const io = new IntersectionObserver(
      (entries) => {
        if (!entries.some((x) => x.isIntersecting)) return;
        io.disconnect();
        afxPanelCached(type_id).then((p) => {
          if (!alive) return;
          if (p.available) panel = p;
          else onfail();
        }, fail);
      },
      // the picker's grid scrolls; start a little before a card comes into sight
      { root: el.closest(".grid"), rootMargin: "120px 0px" },
    );
    io.observe(el);
    return () => {
      alive = false;
      io.disconnect();
    };
  });

  const nearest = (list: number[], v: number) =>
    list.reduce((best, x, i) => (Math.abs(x - v) < Math.abs(list[best] - v) ? i : best), 0);
  /** knobs and sliders in the middle of their travel, switches at raw 0 */
  function rest(c: AfxPanelControl): EffectParamControl {
    let min = 0, max = 100, value = 50;
    if (c.values?.length) {
      min = Math.min(...c.values);
      max = Math.max(min + 1, ...c.values);
      value = c.kind === "switch" ? c.values[nearest(c.values, 0)] : c.values[Math.floor((c.values.length - 1) / 2)];
    } else if (c.kind === "switch" || c.kind === "stepped") {
      max = Math.max(1, (c.frames ?? c.images?.length ?? c.angles?.length ?? 2) - 1);
      value = c.kind === "switch" ? 0 : Math.round(max / 2);
    }
    return {
      id: c.control, label: c.label ?? c.control, kind: "continuous", offset: 0, width: 1, signed: false,
      min, max, options: null, source: "orion", value,
    };
  }
  /** a panel with several faces (the guitar amp's models) shows its first one */
  function resting(p: AfxPanel): EffectParams {
    const v = p.variants;
    const controls = (v?.faces[0] ?? p).controls.map(rest);
    if (v) {
      const vals = v.faces.map((f) => f.value);
      controls.push({
        id: v.control, label: v.control, kind: "continuous", offset: 0, width: 1, signed: false,
        min: Math.min(...vals), max: Math.max(Math.min(...vals) + 1, ...vals), options: null, source: "orion",
        value: v.faces[0].value,
      });
    }
    return { type_id: p.type_id, instance: -1, name: p.effect, source: "orion", active: null, block: "", mirrored: false, controls };
  }
  const params = $derived(panel ? resting(panel) : null);
  const noop = () => {};
</script>

<span class="face" class:on={!!panel} bind:this={el} bind:clientWidth={w} bind:clientHeight={h} aria-hidden="true">
  {#if panel && params && w > 0 && h > 0}
    <PluginPanel {panel} {params} preview compact maxHeight={h}
      valueOf={(c) => c.value} shown={() => ""} locked={() => true} onchange={noop} onbroken={onfail} />
  {/if}
</span>

<style>
  .face {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    pointer-events: none;
  }
  /* a faceplate that isn't 908 x 215 is fitted inside the card, on black */
  .face.on {
    background: #000;
  }
</style>
