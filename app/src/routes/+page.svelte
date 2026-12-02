<script lang="ts">
  import "@fontsource/barlow-condensed/500.css";
  import "@fontsource/barlow-condensed/600.css";
  import "@fontsource/barlow-condensed/700.css";
  import { onMount, untrack } from "svelte";
  import {
    api, subscribe, coalescer, inTauri, SAMPLE_RATES,
    type MixerInfo, type ReverbInfo, type Snapshot, type Health, type Strip,
    type InputsInfo, type Preamp, type Bank, type AfxState, type AfxChainChange,
    type RoutingView, type AfxEffect, type SharedReverb, type EffectsSettings,
  } from "$lib/api";
  import ComputerView from "$lib/components/ComputerView.svelte";
  import { prefs, savePrefs, renameStrip } from "$lib/prefs.svelte";
  import SessionsMenu from "$lib/components/SessionsMenu.svelte";
  import Bar from "$lib/components/Bar.svelte";
  import { inv96, effectName, type RecallResult } from "$lib/api";
  import EffectPicker from "$lib/components/EffectPicker.svelte";
  import { SvelteSet } from "svelte/reactivity";
  import StripView from "$lib/components/Strip.svelte";
  import ReverbPanel from "$lib/components/ReverbPanel.svelte";
  import OutputsPanel from "$lib/components/OutputsPanel.svelte";
  import InputsView from "$lib/components/InputsView.svelte";
  import EffectsView from "$lib/components/EffectsView.svelte";
  import { activeOf, forgetMissing } from "$lib/bypass.svelte";
  import { fxMeters } from "$lib/fxmeters";

  // Each mix has its own color; switching mixes retints the whole surface.
  const MIXES = [
    { name: "Mix 1", color: "#e9a23b" },
    { name: "Mix 2", color: "#3fb8d4" },
    { name: "Mix 3", color: "#a98bf5" },
    { name: "Mix 4", color: "#ef7491" },
  ];

  type View = "mixer" | "inputs" | "effects" | "computer";
  let view = $state<View>((["mixer", "inputs", "effects", "computer"].includes(prefs.view) ? prefs.view : "mixer") as View);
  $effect(() => {
    // remember where you left off
    prefs.view = view;
    prefs.mix = mix;
    savePrefs();
  });
  let shared = $state<SharedReverb | null>(null);
  let confirmShared = $state(false);
  let sharing = $state(false);
  let copyTo = $state("");
  let rack = $state<AfxState | null>(null);
  const rackBusy = new SvelteSet<number>();
  let lastFxEdit = 0;
  let routing = $state<RoutingView | null>(null);
  const routeBusy = new SvelteSet<number>(); // strips with a routing write in flight
  let insertFor = $state<number | null>(null); // strip whose "+ insert" picker is open
  let fxFocus = $state<{ ch: number; slot: number } | null>(null);
  let mix = $state(prefs.mix >= 0 && prefs.mix < 4 ? prefs.mix : 0);
  let inputs = $state<InputsInfo | null>(null);
  let mixer = $state<MixerInfo | null>(null);
  let reverb = $state<ReverbInfo | null>(null);
  let snap = $state<Snapshot | null>(null);
  let health = $state<Health | null>(null);
  let streamDown = $state(false);
  let notice = $state<string | null>(null);
  let releasing = $state(false);

  const send = coalescer();
  const sendFn = send;
  let lastEdit = 0;
  let lastRb = -1;
  let lastLinkRb = -1;
  let lastInputEdit = 0;

  const online = $derived(!!snap?.online && !streamDown);
  const strips = $derived(mixer?.current[String(mix)] ?? []);
  const anySolo = $derived(strips.some((s) => s.ch > 0 && s.solo));
  const meters = $derived(
    snap?.mixer_meters && snap.mixer_meters.mix === mix
      ? new Map(snap.mixer_meters.strips.map((m) => [m.ch, Math.max(0, Math.min(1, (60 - m.raw) / 60))]))
      : null,
  );
  const rate = $derived(snap?.sample_rate_idx != null ? SAMPLE_RATES[snap.sample_rate_idx] : null);
  // each loaded effect's own level and gain reduction. The snapshot stream is much faster than
  // these bytes change, so they go through a string: the map is only rebuilt when one changed.
  const fxMeterBytes = $derived(online && snap?.meters_raw ? `${snap.meters_raw.base}|${snap.meters_raw.bytes.join(",")}` : "");
  const effectMeters = $derived.by(() => {
    if (!fxMeterBytes) return null;
    const [base, bytes] = fxMeterBytes.split("|");
    return fxMeters(rack?.channels, { base: Number(base), bytes: bytes ? bytes.split(",").map(Number) : [] });
  });

  function fail(e: unknown) {
    notice = e instanceof Error ? e.message : String(e);
    setTimeout(() => (notice = null), 5000);
  }

  async function loadMixer() {
    try {
      mixer = await api.mixer();
    } catch (e) {
      if (online) fail(e);
    }
  }
  async function loadReverb() {
    try {
      reverb = await api.reverb();
    } catch { /* offline */ }
  }

  // ---- stereo pairs: kept in the app, which moves both strips together
  const partnerOf = (ch: number) =>
    ch < 1 ? null : ch % 2 === 1 ? (prefs.pairs.includes(ch) ? ch + 1 : null) : prefs.pairs.includes(ch - 1) ? ch - 1 : null;
  const pairSide = (ch: number) => (partnerOf(ch) === null ? null : ch % 2 === 1 ? "L" : "R");
  function togglePair(ch: number) {
    const left = ch % 2 === 1 ? ch : ch - 1;
    if (left < 1 || left + 1 > 32 || routing?.strips[left - 1]?.role || routing?.strips[left]?.role) return;
    if (prefs.pairs.includes(left)) {
      prefs.pairs = prefs.pairs.filter((p) => p !== left);
    } else {
      prefs.pairs = [...prefs.pairs, left];
      const l = mixer?.current[String(mix)][left];
      if (l) {
        // start the pair matched and panned hard left / right in this mix
        editStrip(left, { pan: -30 }, false);
        editStrip(left + 1, { pan: 30, fader: l.fader, mute: l.mute }, false);
      }
    }
    savePrefs();
  }

  function editStrip(ch: number, patch: Partial<Strip>, mirror = true) {
    if (!mixer) return;
    lastEdit = Date.now();
    const m = mix;
    const s = mixer.current[String(m)][ch];
    Object.assign(s, patch); // optimistic; the server cache matches after the write
    for (const [field, value] of Object.entries(patch)) {
      send(`${m}:${ch}:${field}`, () => api.setStrip({ mix: m, channel: ch, [field]: value }), fail);
    }
    const partner = mirror ? partnerOf(ch) : null;
    if (partner !== null) {
      const { fader, mute } = patch;
      const shared = { ...(fader !== undefined && { fader }), ...(mute !== undefined && { mute }) };
      if (Object.keys(shared).length) editStrip(partner, shared, false);
    }
  }

  // ---- sessions
  const sessionUi = () => ({
    stripNames: { ...prefs.stripNames }, mixNames: { ...prefs.mixNames }, pairs: [...prefs.pairs],
  });
  function sessionRecalled(r: RecallResult) {
    const ui = r.ui as Partial<ReturnType<typeof sessionUi>>;
    prefs.stripNames = { ...(ui.stripNames ?? {}) };
    prefs.mixNames = { ...(ui.mixNames ?? {}) };
    prefs.pairs = [...(ui.pairs ?? [])];
    if (r.name !== "Before last recall") prefs.session = r.name;
    savePrefs();
    lastEdit = lastInputEdit = 0;
    loadMixer();
    loadReverb();
    loadRouting();
    loadInputs();
  }
  let renamingMix = $state<number | null>(null);
  function renameMix(i: number, name: string) {
    renamingMix = null;
    const clean = name.trim().slice(0, 14);
    if (clean) prefs.mixNames[i] = clean;
    else delete prefs.mixNames[i];
    savePrefs();
  }
  const monitor = $derived(snap?.buses?.find((b) => b.bus === 0) ?? null);
  // Monitor B and both headphone outs, next to Monitor A in the top bar for quick level/mute.
  const QUICK_OUTS: [number, string][] = [[5, "Mon B"], [1, "HP 1"], [2, "HP 2"]];
  const quickOuts = $derived(
    QUICK_OUTS.flatMap(([id, short]) => {
      const bus = snap?.buses?.find((b) => b.bus === id);
      return bus ? [{ bus, short }] : [];
    }),
  );

  function selectMix(i: number) {
    mix = i;
    // tells the Orion which mix's meters to report (a view selection, not routing)
    api.selectMix(i).catch(() => {});
  }

  function editReverb(param: string, value: number) {
    const rmix = shared?.enabled ? 0 : mix;
    const rec = reverb?.current?.[rmix];
    if (!rec) return;
    lastEdit = Date.now();
    rec.params[param] = value;
    send(`rev:${param}`, () => api.setReverb({ mix: rmix, param, value }), fail);
  }
  function enableReverb(on: boolean) {
    const rmix = shared?.enabled ? 0 : mix;
    const rec = reverb?.current?.[rmix];
    if (!rec) return;
    rec.enabled = on;
    api.setReverb({ mix: rmix, enabled: on }).catch(fail);
  }

  async function loadInputs() {
    try {
      inputs = await api.inputs();
    } catch { /* offline */ }
  }

  // Optimistic: show the change now (and on a linked partner, which the backend
  // also writes); the stream confirms it from the device a moment later.
  function editPreamp(ch: number, patch: Partial<Omit<Preamp, "ch">>) {
    const list = snap?.channels;
    if (!list) return;
    lastInputEdit = Date.now();
    const partner = inputs?.links.preamp?.[ch >> 1] ? ch ^ 1 : null;
    for (const c of [ch, partner]) {
      const p = c === null ? undefined : list.find((x) => x.ch === c);
      if (!p) continue;
      if (patch.gain !== undefined && c !== ch && p.mode !== list[ch].mode) continue;
      if (patch.phantom !== undefined && p.mode !== "mic") continue;
      Object.assign(p, patch);
      if (patch.mode && patch.mode !== "mic") p.phantom = false;
    }
    for (const [field, value] of Object.entries(patch)) {
      send(`pre:${ch}:${field}`, () => api.setPreamp({ channel: ch, [field]: value }), fail);
    }
  }
  function editDigital(bank: "adat" | "spdif", ch: number, gain: number) {
    const list = snap?.[bank];
    if (!list) return;
    lastInputEdit = Date.now();
    const partner = inputs?.links[bank]?.[ch >> 1] ? ch ^ 1 : null;
    for (const d of list) if (d.ch === ch || d.ch === partner) d.gain = gain;
    send(`${bank}:${ch}`, () => api.setDigitalGain(bank, ch, gain), fail);
  }
  function editLink(bank: Bank, pair: number, enabled: boolean) {
    lastInputEdit = Date.now();
    api.setLink(bank, pair, enabled).then(loadInputs, fail);
  }

  async function loadRouting() {
    try {
      if (routeBusy.size === 0) routing = await api.routing();
      shared = await api.sharedReverb();
    } catch { /* offline */ }
  }
  const route = (write: () => Promise<RoutingView>) => write().then((v) => (routing = v), fail);

  // ---- console features
  function soloStrip(ch: number, on: boolean) {
    lastEdit = Date.now();
    const partner = partnerOf(ch);
    api.solo(mix, ch, on)
      .then(() => (partner === null ? undefined : api.solo(mix, partner, on)))
      .then(loadMixer, fail);
  }
  function clearMix(what: "solo" | "mute") {
    api.mixClear(mix, what).then(loadMixer, fail);
  }
  function copyMix(target: number) {
    copyTo = "";
    api.mixCopy(mix, target).then(() => {
      loadMixer();
      notice = `${mixName(mix)} copied to ${mixName(target)}`;
      setTimeout(() => (notice = null), 3000);
    }, fail);
  }
  async function setShared(enabled: boolean) {
    confirmShared = false;
    sharing = true;
    try {
      shared = await api.setSharedReverb(enabled);
      if (enabled && mix === 0) selectMix(1); // Mix 2 is now what Mix 1 was
      await Promise.all([loadMixer(), loadRouting()]);
    } catch (e) {
      fail(e);
    } finally {
      sharing = false;
    }
  }
  // strips on screen: all of them, or only the ones with an input (or a custom name)
  const visible = $derived(
    strips.slice(1).filter((s) => {
      const r = routing?.strips[s.ch - 1];
      return prefs.show === "all" || !r || r.mixes[mix].input !== "mute" || !!r.role || !!prefs.stripNames[s.ch];
    }),
  );
  const hiddenCount = $derived(Math.max(0, strips.length - 1 - visible.length));
  const preampOf = (ch: number) => {
    const m = /^preamp:(\d+)$/.exec(routing?.strips[ch - 1]?.mixes[mix].input ?? "");
    return m ? (snap?.channels?.[Number(m[1]) - 1] ?? null) : null;
  };
  const modesFor = (p: Preamp) =>
    (inputs?.modes ?? []).filter((m) => m !== "hiz" || inputs?.hiz_channels.includes(p.ch));
  function onKey(e: KeyboardEvent) {
    const t = e.target as HTMLElement;
    if (e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName)) return;
    if (view === "mixer" && e.key >= "1" && e.key <= "4") selectMix(Number(e.key) - 1);
    else if (e.key === "Escape") {
      insertFor = null;
      confirmShared = false;
    } else {
      const next = ({ m: "mixer", i: "inputs", e: "effects", c: "computer" } as Record<string, View>)[e.key.toLowerCase()];
      if (next) view = next;
    }
  }
  const mixName = (i: number) =>
    shared?.enabled && i === 0 ? "Reverb bus" : (prefs.mixNames[i] ?? MIXES[i].name);
  // the reverb send lives on Mix 1's strips; with shared reverb it shows on every mix
  const sendOf = (ch: number) => mixer?.current["0"]?.[ch]?.send ?? 96;
  function editSend(ch: number, send: number) {
    if (!mixer) return;
    lastEdit = Date.now();
    for (const c of [ch, partnerOf(ch)]) {
      if (c === null) continue;
      mixer.current["0"][c].send = send;
      sendFn(`0:${c}:send`, () => api.setStrip({ mix: 0, channel: c, send }), fail);
    }
  }
  async function routeStrip(strip: number, write: () => Promise<RoutingView>) {
    routeBusy.add(strip);
    try {
      routing = await write();
    } catch (e) {
      fail(e);
    } finally {
      routeBusy.delete(strip);
    }
  }
  function setStripInput(strip: number, source: string) {
    routeStrip(strip, () => api.setStripInput(strip, source, mix, prefs.thisMixOnly));
  }
  function setOutput(output: string, pair: number, source: string) {
    api.setOutputSource(output, pair, source).then((v) => (routing = v), fail);
  }
  // Each mix can route a strip differently, so everything on a strip is for the mix on screen.
  const stripMix = (strip: number) => routing?.strips[strip - 1]?.mixes[mix] ?? null;
  const insertNames = (strip: number) => {
    const afx = stripMix(strip)?.afx;
    const chain = afx ? rack?.channels?.[String(afx - 1)] : null;
    if (!chain) return [];
    const names = new Map((rack?.effects ?? []).map((e) => [e.type_id, e.name]));
    return chain.filter((s) => s.type).map((s) => names.get(s.type) ?? `Effect #${s.type}`);
  };
  /** inserts known (read this session) to be bypassed; nothing is polled for this */
  const insertBypassed = (strip: number) => {
    const afx = stripMix(strip)?.afx;
    const chain = afx ? rack?.channels?.[String(afx - 1)] : null;
    return (chain ?? []).filter((s) => s.type).map((s) => activeOf(s.type, s.instance) === false);
  };
  $effect(() => {
    const r = rack; // a copy that left the rack comes back active
    untrack(() => forgetMissing(r));
  });
  /** what a faceplate's needles show for AFX channel `afx` (0-based): the level of the first mixer
   *  strip in the mix on screen that runs through it, i.e. the signal after the effects */
  function meterFor(afx: number): { level: number | null; note: string } {
    const strip = routing?.strips.find((r) => !r.role && r.mixes[mix]?.fx && r.mixes[mix]?.afx === afx + 1);
    if (!strip) return { level: null, note: `No meter: this effect channel isn't on a mixer strip in ${mixName(mix)}.` };
    const m = snap?.mixer_meters && snap.mixer_meters.mix === mix
      ? snap.mixer_meters.strips.find((x) => x.ch === strip.strip)
      : undefined;
    const label = prefs.stripNames[strip.strip] ?? strip.mixes[mix]?.name ?? strip.name;
    return {
      level: m && !m.silence ? m.raw : null,
      note: `Meter shows the output of strip ${strip.strip} (${label}) in ${mixName(mix)}, after the effects. ` +
        "0 VU = -18 dBFS is assumed.",
    };
  }
  // UA-style insert: route the strip through an effect channel first, then load the effect.
  // The backend picks the channel: one already fed by this strip's source, else a free one.
  async function addInsert(strip: number, e: AfxEffect) {
    insertFor = null;
    const m = mix;
    routeBusy.add(strip);
    try {
      if (!stripMix(strip)?.fx) routing = await api.setStripFx(strip, true, m, prefs.thisMixOnly);
      const afx = routing?.strips[strip - 1]?.mixes[m].afx;
      if (!afx) throw new Error("No effect channel is available for this strip");
      // a stereo-linked effect channel loads on both sides: bring the other side's strip along
      if (rack?.links?.[(afx - 1) >> 1]) {
        const other = ((afx - 1) ^ 1) + 1;
        const src = routing?.afx_inputs[other - 1];
        const mate = routing?.strips.find((s) => s.strip !== strip && src !== "mute" && s.mixes[m].input === src && !s.mixes[m].fx);
        if (mate) routing = await api.setStripFx(mate.strip, true, m);
      }
      const chain = rack?.channels?.[String(afx - 1)];
      const slot = chain?.findIndex((s) => s.type === 0) ?? -1;
      if (slot < 0) throw new Error(chain ? `All 8 insert slots on AFX ${afx} are in use` : `AFX ${afx} hasn't been read from the Orion yet`);
      editChain({ channel: afx - 1, operation: "load", slot, effect_id: e.id });
    } catch (err) {
      fail(err);
    } finally {
      routeBusy.delete(strip);
    }
  }
  // when an effect channel ends up empty, strips that ran through it go back to their direct input
  async function unwireEmpty(ch: number) {
    if (rack?.channels?.[String(ch)]?.some((s) => s.type)) return;
    for (const s of routing?.strips ?? []) {
      for (let m = 0; m < 4; m++) {
        const cur = routing?.strips[s.strip - 1]?.mixes[m];
        if (cur?.fx && cur.afx === ch + 1) {
          try {
            routing = await api.setStripFx(s.strip, false, m);
          } catch (err) {
            fail(err);
          }
        }
      }
    }
  }
  function openInsert(strip: number, index: number) {
    const afx = stripMix(strip)?.afx;
    if (!afx) return;
    // the strip lists the effects in order without the empty slots: find the slot of the index-th one
    const chain = rack?.channels?.[String(afx - 1)] ?? [];
    const slot = chain.map((s, i) => (s.type ? i : -1)).filter((i) => i >= 0)[index] ?? index;
    fxFocus = { ch: afx - 1, slot };
    view = "effects";
    loadRack();
  }

  let fxSettings = $state<EffectsSettings | null>(null);
  // effects the owner named themselves aren't in the catalog: add them to the list
  const withExtra = (s: AfxState): AfxState => ({
    ...s,
    effects: [
      ...(s.effects ?? rack?.effects ?? []).filter((e) => !(fxSettings?.extra ?? []).some((x) => x.id === e.id) && !e.id.startsWith("type_")),
      ...(fxSettings?.extra ?? []),
    ].map((e) => ({ ...e, name: effectName(e) })),
  });
  async function loadRack() {
    try {
      fxSettings = await api.effectsSettings();
      const next = await api.afx();
      if (rackBusy.size === 0 && Date.now() - lastFxEdit > 1500) rack = withExtra(next);
    } catch { /* offline */ }
  }
  function setExperimental(on: boolean) {
    api.setExperimentalEffects(on).then((s) => ((fxSettings = s), loadRack()), fail);
  }
  function nameEffect(type: number, name: string) {
    api.nameEffect(type, name).then((s) => ((fxSettings = s), loadRack()), fail);
  }
  // Chain edits are verified by reading the rack back, so they take a moment;
  // the affected channels stay locked until the Orion confirms.
  function editChain(c: AfxChainChange) {
    const chs = rack?.links?.[c.channel >> 1] ? [c.channel & ~1, c.channel | 1] : [c.channel];
    chs.forEach((ch) => rackBusy.add(ch));
    api.afxChain(c)
      .then((s) => (rack = withExtra(s)))
      .catch(fail)
      .finally(() => {
        chs.forEach((ch) => rackBusy.delete(ch));
        loadRack();
        if (c.operation === "remove") chs.forEach(unwireEmpty);
      });
  }
  function editFxParams(channel: number, instance: number, values: Record<string, number>) {
    lastFxEdit = Date.now();
    send(`afx:${instance}`, () => api.afxParams(channel, instance, values), fail);
  }
  function editFxLink(pair: number, enabled: boolean) {
    api.afxLink(pair, enabled).then(loadRack, fail);
  }

  function busLevel(bus: number, level: number) {
    const b = snap?.buses?.find((x) => x.bus === bus);
    if (b) b.level = level;
    lastEdit = Date.now();
    send(`bus:${bus}`, () => api.setBusLevel(bus, level), fail);
  }
  function busFlag(bus: number, flag: "dim" | "mute" | "mono", on: boolean) {
    api.setBusFlag(bus, flag, on).catch(fail);
  }

  async function releaseFromAntelope() {
    if (!inTauri()) return;
    releasing = true;
    try {
      const { invoke } = await import("@tauri-apps/api/core");
      await invoke("antelope_service", { action: "stop" });
    } catch (e) {
      fail(e);
    } finally {
      releasing = false;
    }
  }

  onMount(() => {
    const stop = subscribe(
      (s) => {
        streamDown = false;
        // keep in-progress output edits from being snapped back by the stream
        if (Date.now() - lastEdit < 600 && snap?.buses) s.buses = snap.buses;
        if (Date.now() - lastInputEdit < 600 && snap?.channels) {
          s.channels = snap.channels;
          s.adat = snap.adat;
          s.spdif = snap.spdif;
        }
        snap = s;
        if (s.online && s.link_rb_ver !== undefined && s.link_rb_ver !== lastLinkRb) {
          lastLinkRb = s.link_rb_ver;
          loadInputs();
        }
        if (s.online && s.rb_ver !== undefined && s.rb_ver !== lastRb) {
          lastRb = s.rb_ver;
          loadMixer();
          loadReverb();
          loadRouting();
        }
      },
      () => (streamDown = true),
    );
    const poll = setInterval(async () => {
      try {
        health = await api.health();
      } catch {
        health = null;
      }
      // pick up changes made elsewhere (front panel, the Mac) unless mid-gesture
      if (online && Date.now() - lastEdit > 1500) {
        loadMixer();
        loadReverb();
      }
      if (online && view === "inputs" && Date.now() - lastInputEdit > 1500) loadInputs();
      if (online) {
        loadRack();
        loadRouting();
      }
    }, 3000);
    api.health().then((h) => (health = h)).catch(() => {});
    loadMixer();
    loadReverb();
    loadInputs();
    loadRouting();
    loadRack();
    return () => {
      stop();
      clearInterval(poll);
    };
  });
</script>

<svelte:window onkeydown={onKey} />

<main style:--mix={MIXES[mix].color}>
  <header class="top">
    <div class="brand">Orion Mixer</div>
    <nav class="views" aria-label="View">
      <button aria-current={view === "mixer" ? "page" : undefined} onclick={() => (view = "mixer")}>Mixer</button>
      <button aria-current={view === "inputs" ? "page" : undefined} onclick={() => (view = "inputs")}>Inputs</button>
      <button aria-current={view === "effects" ? "page" : undefined} onclick={() => ((view = "effects"), loadRack())}>Effects</button>
      <button aria-current={view === "computer" ? "page" : undefined} onclick={() => ((view = "computer"), loadRouting())}>Computer</button>
    </nav>
    <nav class="mixes" aria-label="Mixes" hidden={view !== "mixer"}>
      {#each MIXES as m, i (m.name)}
        {#if renamingMix === i}
          <!-- svelte-ignore a11y_autofocus -->
          <input class="mixrename" style:--tab={m.color} value={mixName(i)} maxlength="14" autofocus
            aria-label="Mix name" onfocus={(e) => e.currentTarget.select()}
            onblur={(e) => renamingMix === i && renameMix(i, e.currentTarget.value)}
            onkeydown={(e) => (e.key === "Enter" ? renameMix(i, e.currentTarget.value) : e.key === "Escape" && (renamingMix = null))} />
        {:else}
        <button
          class="mixtab"
          style:--tab={m.color}
          aria-current={mix === i ? "page" : undefined}
          title="Double-click to rename"
          ondblclick={() => !(shared?.enabled && i === 0) && (renamingMix = i)}
          onclick={() => selectMix(i)}>{mixName(i)}</button>
        {/if}
      {/each}
    </nav>
    <div class="status">
      {#if monitor}
        <div class="mon" title="Monitor A level. Double-click to reset to -20 dB.">
          <span>Monitor</span>
          <div class="monbar">
            <Bar label="Monitor level" min={0} max={96} value={96 - monitor.level} reset={96 - 20}
              display="{inv96.label(monitor.level)} dB" onchange={(v) => busLevel(0, 96 - v)} />
          </div>
          <button aria-pressed={monitor.dim} onclick={() => busFlag(0, "dim", !monitor.dim)}>Dim</button>
          <button class="mute" aria-pressed={monitor.mute} onclick={() => busFlag(0, "mute", !monitor.mute)}>Mute</button>
        </div>
      {/if}
      {#if quickOuts.length}
        <div class="quickouts">
          {#each quickOuts as q (q.bus.bus)}
            {@const b = q.bus}
            <div class="qo" title="{b.label} level. Double-click to reset to -20 dB.">
              <span class="qlabel">{q.short}</span>
              <div class="qbar">
                <Bar label="{b.label} level" min={0} max={96} value={96 - b.level} reset={96 - 20}
                  display={inv96.label(b.level)} onchange={(v) => busLevel(b.bus, 96 - v)} />
              </div>
              <button class="mute" aria-pressed={b.mute} aria-label="Mute {b.label}" title="Mute {b.label}"
                onclick={() => busFlag(b.bus, "mute", !b.mute)}>M</button>
            </div>
          {/each}
        </div>
      {/if}
      <SessionsMenu current={prefs.session} disabled={!online} getUi={sessionUi} onrecalled={sessionRecalled}
        onsaved={(n) => ((prefs.session = n), savePrefs())} onerror={fail} />
      {#if rate}<span class="rate">{rate}</span>{/if}
      <span class="pill" class:ok={online}>
        {#if online}{health?.backend === "mock" ? "Simulated Orion" : "Orion connected"}{:else}Offline{/if}
      </span>
    </div>
  </header>

  {#if !online}
    <div class="banner" role="status">
      {#if streamDown && !health}
        <p><strong>The mixer engine isn't running.</strong> It starts with the app; if this persists, restart Orion Mixer.</p>
      {:else if health?.reason === "held_by_vendor_service"}
        <p><strong>Antelope's service is using the Orion.</strong> Only one app can control it at a time. Releasing it stops the Antelope service and Launcher until you start them again; audio keeps playing.</p>
        {#if inTauri()}
          <button onclick={releaseFromAntelope} disabled={releasing}>
            {releasing ? "Waiting for approval…" : "Release from Antelope"}
          </button>
        {/if}
      {:else if health?.reason === "not_found"}
        <p><strong>No Orion found.</strong> Check that it's powered on and connected over USB.</p>
      {:else}
        <p><strong>Connecting to the Orion…</strong></p>
      {/if}
    </div>
  {/if}

  {#if view === "computer"}
    <div class="inputs-body" class:dim={!online}>
      <ComputerView {routing} onrecord={(c, s) => route(() => api.setRecord(c, s))}
        onfollow={() => route(() => api.recordFollow())} />
    </div>
  {:else if view === "effects"}
    <div class="inputs-body" class:dim={!online}>
      <EffectsView {rack} busy={rackBusy} focus={fxFocus} settings={fxSettings} {meterFor} {effectMeters} {routing} {mixName}
        onexperimental={setExperimental} onname={nameEffect} onchain={editChain} onparams={editFxParams} onlink={editFxLink} />
    </div>
  {:else if view === "inputs"}
    <div class="inputs-body" class:dim={!online}>
      <InputsView
        info={inputs}
        preamps={snap?.channels ?? []}
        adat={snap?.adat ?? []}
        spdif={snap?.spdif ?? []}
        meters={snap?.input_meters ?? []}
        onpreamp={editPreamp}
        ondigital={editDigital}
        onlink={editLink}
      />
    </div>
  {:else}
    <div class="mixtools">
      <button
        aria-pressed={prefs.show === "all"}
        title={prefs.show === "all" ? "Showing all 32 strips. Click to hide strips with no input." : "Strips with no input are hidden. Click to show all 32."}
        onclick={() => ((prefs.show = prefs.show === "all" ? "used" : "all"), savePrefs())}>
        {prefs.show === "all" ? "All strips" : hiddenCount ? `In use (+${hiddenCount} hidden)` : "In use"}
      </button>
      <button
        aria-pressed={prefs.thisMixOnly}
        title={prefs.thisMixOnly
          ? "Input and insert changes apply to this mix only. Click to also change other mixes that carry the same source."
          : "Input and insert changes also apply to other mixes that carry the same source. Click to change this mix only."}
        onclick={() => ((prefs.thisMixOnly = !prefs.thisMixOnly), savePrefs())}>
        {prefs.thisMixOnly ? "Routing: this mix only" : "Routing: matching mixes"}
      </button>
      <button disabled={!anySolo} onclick={() => clearMix("solo")}>Clear solo</button>
      <button disabled={anySolo || !strips.some((s) => s.ch > 0 && s.mute)} onclick={() => clearMix("mute")}>Unmute all</button>
      <select aria-label="Copy this mix to another mix" bind:value={copyTo}
        disabled={shared?.enabled && mix === 0}
        onchange={() => copyTo !== "" && copyMix(Number(copyTo))}>
        <option value="">Copy mix to…</option>
        {#each MIXES as m, i (m.name)}
          {#if i !== mix && !(shared?.enabled && i === 0)}<option value={i}>{mixName(i)}</option>{/if}
        {/each}
      </select>
    </div>
  <div class="body">
    <div class="console" class:dim={!online}>
      {#if mixer?.available && strips.length}
        <div class="strips">
          {#each visible as s (s.ch)}
            {@const r0 = routing?.strips[s.ch - 1] ?? null}
            {@const r = r0 ? { ...r0, ...r0.mixes[mix], varies: false } : null}
            {@const pre = preampOf(s.ch)}
            <StripView
              strip={s}
              name={prefs.stripNames[s.ch] ?? r?.name ?? `Ch ${s.ch}`}
              onrename={r?.role ? undefined : (n) => renameStrip(s.ch, n)}
              preamp={pre}
              preampModes={pre ? modesFor(pre) : []}
              gainRange={pre ? (inputs?.gain_ranges[pre.mode] ?? [0, 75]) : [0, 75]}
              onpreamp={pre ? (p) => editPreamp(pre.ch, p) : (null as never)}
              route={r}
              sources={routing?.strip_sources ?? []}
              inserts={rack?.available ? (r?.fx ? insertNames(s.ch) : []) : null}
              bypassedInserts={r?.fx ? insertBypassed(s.ch) : []}
              busy={routeBusy.has(s.ch) || rackBusy.has((r?.afx ?? 0) - 1)}
              onsource={(k) => setStripInput(s.ch, k)}
              onaddinsert={() => (insertFor = s.ch)}
              onopeninsert={(i) => openInsert(s.ch, i)}
              meter={meters?.get(s.ch) ?? 0}
              showSend={!!mixer.has_send && (mixer.send_mixes.includes(mix) || !!shared?.enabled)}
              send={sendOf(s.ch)}
              onsend={(v) => editSend(s.ch, v)}
              onsolo={(on) => soloStrip(s.ch, on)}
              pair={pairSide(s.ch)}
              onpair={() => togglePair(s.ch)}
              onrec={(mode) => routeStrip(s.ch, () => api.setStripRec(s.ch, mode))}
              faderMax={mixer.ranges.fader[1]}
              panRange={mixer.ranges.pan}
              {anySolo}
              onedit={(p) => editStrip(s.ch, p)}
            />
          {/each}
        </div>
        <div class="master-dock">
          <StripView
            strip={strips[0]}
            name="{mixName(mix)} out"
            master
            meter={null}
            showSend={false}
            faderMax={mixer.ranges.fader[1]}
            panRange={mixer.ranges.pan}
            {anySolo}
            onedit={(p) => editStrip(0, p)}
          />
        </div>
      {:else}
        <p class="empty">The mixer appears here once the Orion is connected.</p>
      {/if}
    </div>

    <aside class="side">
      <ReverbPanel info={reverb} mix={shared?.enabled ? 0 : mix} viewMix={mix} {shared}
        onshared={(on) => (on ? (confirmShared = true) : setShared(false))}
        onparam={editReverb} onenable={enableReverb} />
      <hr />
      <OutputsPanel
        buses={snap?.buses ?? []}
        onlevel={busLevel}
        onflag={busFlag}
        routes={routing?.outputs ?? []}
        sources={routing?.output_sources ?? []}
        onsource={setOutput}
      />
    </aside>
  </div>
  {/if}

  {#if insertFor !== null}
    <EffectPicker
      effects={rack?.effects ?? []}
      title="Add insert to {stripMix(insertFor)?.name ?? `strip ${insertFor}`}"
      onpick={(e) => addInsert(insertFor!, e)}
      onclose={() => (insertFor = null)}
    />
  {/if}

  {#if confirmShared || sharing}
    <div class="scrim">
      <div class="dialog" role="dialog" aria-modal="true" aria-labelledby="sr-h">
        <h2 id="sr-h">Use reverb in all mixes</h2>
        <p>The Orion's reverb only runs on Mix 1. This turns Mix 1 into a reverb bus so every mix can have it:</p>
        <ul>
          <li><b>Mix 2 becomes your main mix.</b> Mix 1's faders, pans and mutes are copied to it, replacing Mix 2's, and outputs playing Mix 1 switch to Mix 2.</li>
          <li><b>Mix 1 carries only reverb.</b> Its faders go all the way down; each strip's reverb send still feeds it.</li>
          <li><b>Strips 31 and 32 become Reverb L/R</b> in Mixes 2–4. Their faders set how much reverb each mix gets.</li>
        </ul>
        <p class="warn">
          Not yet tested on a real Orion. It only works if the Orion's reverb send is taken before the fader. If you
          hear no reverb afterwards, it isn't, and you should turn this off.
        </p>
        <p>Everything it changes is saved first and put back exactly when you turn shared reverb off.</p>
        <div class="actions">
          <button onclick={() => (confirmShared = false)} disabled={sharing}>Cancel</button>
          <button class="primary" onclick={() => setShared(true)} disabled={sharing}>
            {sharing ? "Setting up…" : "Turn on shared reverb"}
          </button>
        </div>
      </div>
    </div>
  {/if}

  {#if notice}
    <div class="toast" role="alert">{notice}</div>
  {/if}
</main>

<style>
  :global(:root) {
    --bg: #14181d;
    --panel: #1b2027;
    --panel-hi: #232a32;
    --ink-1: #e6e9ed;
    --ink-2: #a7afb9;
    --ink-3: #6b7480;
    --sig: #5fd38a;
    --hot: #e6c84d;
    --clip: #f0554a;
    --legend: "Barlow Condensed", "Segoe UI", system-ui, sans-serif;
    color-scheme: dark;
  }
  :global(html, body) {
    margin: 0;
    height: 100%;
    background: var(--bg);
    color: var(--ink-1);
    font: 14px/1.4 "Segoe UI Variable Text", "Segoe UI", -apple-system, system-ui, sans-serif;
    overflow: hidden;
    user-select: none;
  }
  main {
    height: 100vh;
    display: flex;
    flex-direction: column;
  }
  .top {
    display: flex;
    align-items: center;
    gap: 18px;
    padding: 0 16px;
    height: 52px;
    background: #0f1216;
    border-bottom: 1px solid #000;
    box-shadow: 0 1px 0 #ffffff08;
  }
  .brand {
    font: 700 20px/1 var(--legend);
    letter-spacing: 0.01em;
  }
  .views {
    display: flex;
    gap: 2px;
    padding: 3px;
    border-radius: 6px;
    background: #191e24;
  }
  .views button {
    height: 28px;
    padding: 0 14px;
    border: 0;
    border-radius: 4px;
    background: none;
    color: var(--ink-3);
    font: 600 16px/1 var(--legend);
    cursor: pointer;
  }
  .views button:hover {
    color: var(--ink-2);
  }
  .views button[aria-current="page"] {
    background: var(--panel-hi);
    color: var(--ink-1);
    box-shadow: inset 0 1px 0 #ffffff14;
  }
  .mixes[hidden] {
    display: none;
  }
  .mon {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .monbar {
    width: 150px;
  }
  .mon button {
    height: 24px;
    padding: 0 9px;
    border: 0;
    border-radius: 3px;
    background: #191e24;
    color: var(--ink-3);
    font: 600 13px/1 var(--legend);
    cursor: pointer;
  }
  .mon button[aria-pressed="true"] {
    background: var(--ink-1);
    color: #101317;
  }
  .mon button.mute[aria-pressed="true"] {
    background: #c9463d;
    color: #fff;
  }
  .quickouts {
    display: flex;
    gap: 10px;
    padding-left: 12px;
    border-left: 1px solid #ffffff12;
  }
  .qo {
    display: grid;
    grid-template-columns: 78px auto;
    grid-template-rows: auto auto;
    column-gap: 4px;
    row-gap: 3px;
    align-items: end;
  }
  .qlabel {
    grid-column: 1 / -1;
    font: 600 11px/1 var(--legend);
    letter-spacing: 0.04em;
    color: var(--ink-3);
    text-transform: uppercase;
  }
  .qo button {
    height: 18px;
    width: 20px;
    padding: 0;
    border: 0;
    border-radius: 3px;
    background: #191e24;
    color: var(--ink-3);
    font: 600 11px/1 var(--legend);
    cursor: pointer;
  }
  .qo button.mute[aria-pressed="true"] {
    background: #c9463d;
    color: #fff;
  }
  @media (max-width: 1700px) {
    .monbar {
      width: 110px;
    }
    .qo {
      grid-template-columns: 62px auto;
    }
  }
  @media (max-width: 1560px) {
    .quickouts {
      display: none;
    }
  }
  .mixrename {
    width: 96px;
    align-self: center;
    height: 26px;
    border: 0;
    border-radius: 4px;
    background: #0e1115;
    color: var(--ink-1);
    font: 600 16px/1 var(--legend);
    text-align: center;
    outline: 2px solid var(--tab);
  }
  .mixtools {
    display: flex;
    gap: 6px;
    align-items: center;
    padding: 8px 14px 0;
  }
  .top,
  .top :global(button) {
    white-space: nowrap;
  }
  .mixtools button,
  .mixtools select {
    height: 26px;
    padding: 0 10px;
    border: 0;
    border-radius: 4px;
    background: #191e24;
    color: var(--ink-2);
    font: 600 14px/1 var(--legend);
    cursor: pointer;
  }
  .mixtools button:disabled,
  .mixtools select:disabled {
    opacity: 0.4;
    cursor: default;
  }
  .scrim {
    position: fixed;
    inset: 0;
    z-index: 20;
    display: grid;
    place-items: center;
    background: #000a;
  }
  .dialog {
    width: min(540px, 92vw);
    padding: 22px 24px;
    border-radius: 10px;
    background: var(--panel);
    box-shadow: 0 20px 60px #000c;
    font-size: 14px;
    color: var(--ink-2);
  }
  .dialog h2 {
    margin: 0 0 10px;
    font: 700 21px/1.1 var(--legend);
    color: var(--ink-1);
  }
  .dialog ul {
    padding-left: 18px;
  }
  .dialog li {
    margin-bottom: 6px;
  }
  .dialog b {
    color: var(--ink-1);
  }
  .dialog .warn {
    padding: 10px 12px;
    border-radius: 6px;
    background: #2a2116;
    color: #f1dcb8;
  }
  .dialog .actions {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    margin-top: 16px;
  }
  .dialog button {
    height: 32px;
    padding: 0 16px;
    border: 0;
    border-radius: 4px;
    background: var(--panel-hi);
    color: var(--ink-1);
    font: 600 15px/1 var(--legend);
    cursor: pointer;
  }
  .dialog button.primary {
    background: #b48df0;
    color: #1a1230;
  }
  .dialog button:disabled {
    opacity: 0.5;
  }
  .inputs-body {
    flex: 1;
    min-height: 0;
  }
  .inputs-body.dim {
    opacity: 0.5;
    pointer-events: none;
  }
  .mixes {
    display: flex;
    gap: 4px;
    height: 100%;
    align-items: stretch;
  }
  .mixtab {
    position: relative;
    border: 0;
    background: none;
    padding: 0 18px;
    font: 600 17px/1 var(--legend);
    color: var(--ink-3);
    cursor: pointer;
  }
  .mixtab::after {
    content: "";
    position: absolute;
    left: 10px;
    right: 10px;
    bottom: 0;
    height: 3px;
    border-radius: 3px 3px 0 0;
    background: var(--tab);
    opacity: 0.25;
  }
  .mixtab:hover {
    color: var(--ink-2);
  }
  .mixtab[aria-current="page"] {
    color: var(--tab);
  }
  .mixtab[aria-current="page"]::after {
    opacity: 1;
    box-shadow: 0 -2px 12px var(--tab);
  }
  .mixtab:focus-visible {
    outline: 2px solid var(--tab);
    outline-offset: -4px;
  }
  .status {
    margin-left: auto;
    display: flex;
    gap: 14px;
    align-items: center;
    font: 500 15px/1 var(--legend);
    color: var(--ink-2);
  }
  .pill {
    padding: 5px 10px 5px 22px;
    border-radius: 12px;
    background: #1d232a;
    position: relative;
  }
  .pill::before {
    content: "";
    position: absolute;
    left: 9px;
    top: 50%;
    width: 7px;
    height: 7px;
    margin-top: -3.5px;
    border-radius: 50%;
    background: var(--clip);
  }
  .pill.ok::before {
    background: var(--sig);
    box-shadow: 0 0 6px var(--sig);
  }
  .banner {
    display: flex;
    gap: 16px;
    align-items: center;
    padding: 12px 18px;
    background: #2a2116;
    border-bottom: 1px solid #4a3920;
    color: #f1dcb8;
  }
  .banner p {
    margin: 0;
    max-width: 78ch;
  }
  .banner button {
    margin-left: auto;
    flex: none;
    height: 32px;
    padding: 0 16px;
    border: 0;
    border-radius: 4px;
    background: #e9a23b;
    color: #1a1206;
    font: 600 15px/1 var(--legend);
    cursor: pointer;
  }
  .body {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: 1fr 320px;
  }
  .console {
    min-width: 0;
    display: flex;
    padding: 14px 0 14px 14px;
    gap: 12px;
  }
  .console.dim {
    opacity: 0.5;
    pointer-events: none;
  }
  .strips {
    flex: 1;
    min-width: 0;
    display: flex;
    gap: 6px;
    overflow-x: auto;
    padding-bottom: 8px;
    scrollbar-color: #39414b transparent;
  }
  .master-dock {
    display: flex;
    padding: 0 14px 8px 12px;
    border-left: 1px solid #00000080;
    box-shadow: -1px 0 0 #ffffff08;
  }
  .empty {
    margin: auto;
    color: var(--ink-3);
  }
  .side {
    padding: 18px;
    background: #171b21;
    border-left: 1px solid #000;
    overflow-y: auto;
  }
  hr {
    border: 0;
    height: 1px;
    background: #ffffff10;
    margin: 20px 0;
  }
  .toast {
    position: fixed;
    left: 50%;
    bottom: 18px;
    transform: translateX(-50%);
    max-width: 70ch;
    padding: 10px 16px;
    border-radius: 6px;
    background: #3a1c1a;
    color: #ffd9d4;
    box-shadow: 0 6px 20px #000a;
  }
  @media (max-width: 1100px) {
    .body {
      grid-template-columns: 1fr;
      grid-template-rows: 1fr auto;
    }
    .side {
      border-left: 0;
      border-top: 1px solid #000;
      max-height: 40vh;
    }
  }
</style>
