<script lang="ts" module>
  // a strip's insert opens this page with a focus; it is acted on once, not again each time the
  // page is opened from the tabs
  let handledFocus: object | null = null;
</script>

<script lang="ts">
  // The Effects page: a list of AFX channels on the left, and the selected channel's rack on the
  // right, its effects stacked top to bottom in signal order like units in a hardware rack.
  // Each unit shows the effect's own faceplate (PluginPanel) when Antelope's artwork for it is on
  // this computer, else a plain metal face with knobs (GenericFace).
  import EffectPicker from "./EffectPicker.svelte";
  import GenericFace, { type FaceControl } from "./GenericFace.svelte";
  import PluginPanel from "./PluginPanel.svelte";
  import RackUnit from "./RackUnit.svelte";
  import { tick, untrack } from "svelte";
  import { flip } from "svelte/animate";
  import { SvelteSet } from "svelte/reactivity";
  import { afxPanelList, api, TESTED_EFFECTS } from "../api";
  import { fxMeterKey, type FxMeter } from "../fxmeters";
  import { activeOf, copyKey, remember, rememberChange } from "../bypass.svelte";
  import { prefs, savePrefs } from "../prefs.svelte";
  import type {
    AfxChainChange, AfxEffect, AfxPanel, AfxSlot, AfxState, EffectParamControl, EffectParams, EffectsSettings,
    RoutingView,
  } from "../api";

  let {
    rack,
    busy,
    onchain,
    onparams,
    onlink,
    settings = null,
    onexperimental,
    onname,
    focus = null,
    meterFor,
    effectMeters = null,
    routing = null,
    mixName = (i: number) => `Mix ${i + 1}`,
  }: {
    focus?: { ch: number; slot: number } | null;
    /** what the faceplate needles show for an AFX channel (0-based) when the effect has no meter
     *  of its own: the mixer strip it feeds */
    meterFor?: (afx: number) => { level: number | null; note: string };
    /** each loaded effect's own output level and gain reduction, by fxMeterKey(channel, slot);
     *  only the first 16 effects of the rack have one */
    effectMeters?: Map<string, FxMeter> | null;
    settings?: EffectsSettings | null;
    onexperimental?: (enabled: boolean) => void;
    onname?: (type: number, name: string) => void;
    rack: AfxState | null;
    busy: Set<number>;
    onchain: (c: AfxChainChange) => void;
    onparams: (channel: number, instance: number, values: Record<string, number>) => void;
    onlink: (pair: number, enabled: boolean) => void;
    /** which mixer strips run through which AFX channel */
    routing?: RoutingView | null;
    mixName?: (i: number) => string;
  } = $props();

  const MEMORY_CAT = 73;
  const effects = $derived(rack?.effects ?? []);
  const byType = $derived(new Map(effects.filter((e) => e.type_id != null).map((e) => [e.type_id!, e])));
  const writable = $derived(rack?.writes_enabled !== false);
  const experimental = $derived(!!settings?.experimental);

  const chainOf = (ch: number) => rack?.channels?.[String(ch)] ?? null;
  const linked = (ch: number) => rack?.links?.[ch >> 1] === true;
  const name = (type: number) => byType.get(type)?.name ?? settings?.names?.[String(type)] ?? `Effect #${type}`;
  const known = (type: number) => !!byType.get(type)?.loadable;
  const inCatalog = (type: number) => effects.some((e) => e.type_id === type && !e.id.startsWith("type_"));

  const CATEGORY_COLORS: Record<string, string> = {
    Dynamics: "#e9a23b",
    "EQ & Filters": "#3fb8d4",
    Modulation: "#a98bf5",
    Preamps: "#ef7491",
    "Delay & Reverb": "#5fd38a",
    "Saturation & Distortion": "#f0554a",
    "Pitch & Tuning": "#e6c84d",
    "Amps & Cabinets": "#d08a5a",
  };
  const colorOf = (type: number) => CATEGORY_COLORS[byType.get(type)?.category ?? ""] ?? "#8a929c";

  // ---- what each channel is used for (routing)
  type Use = { strip: number; label: string; mixes: number[]; wet: boolean };
  const usesBy = $derived.by(() => {
    const out = new Map<number, Use[]>();
    for (const s of routing?.strips ?? []) {
      if (s.role) continue;
      const by = new Map<number, number[]>();
      s.mixes.forEach((m, i) => m.fx && m.afx && by.set(m.afx - 1, [...(by.get(m.afx - 1) ?? []), i]));
      for (const [ch, mixes] of by) {
        const label = prefs.stripNames[s.strip] ?? s.mixes[mixes[0]]?.name ?? s.name;
        out.set(ch, [...(out.get(ch) ?? []), { strip: s.strip, label, mixes, wet: s.rec === "wet" }]);
      }
    }
    return out;
  });
  const usesOf = (chs: number[]) => chs.flatMap((c) => usesBy.get(c) ?? []);
  function feedOf(ch: number) {
    const key = routing?.afx_inputs?.[ch];
    if (!key || key === "mute") return "";
    return routing?.strip_sources.find((s) => s.key === key)?.label ?? key;
  }
  const mixesText = (m: number[]) => (m.length === 4 ? "all mixes" : m.map(mixName).join(", "));
  function shortUse(chs: number[]) {
    const u = usesOf(chs);
    if (u.length) return `Strip ${u[0].strip} · ${u[0].label}${u.length > 1 ? ` +${u.length - 1}` : ""}`;
    const feed = chs.map(feedOf).filter(Boolean)[0];
    return feed ? `Fed by ${feed} · not on a strip` : "Not on a mixer strip";
  }
  function longUse(chs: number[]) {
    const u = usesOf(chs);
    if (!u.length) {
      const feed = chs.map(feedOf).filter(Boolean)[0];
      return feed ? `Fed by ${feed}; no mixer strip runs through it` : "No mixer strip runs through it";
    }
    return u
      .map((x) => `On strip ${x.strip} (${x.label}) in ${mixesText(x.mixes)}${x.wet ? ` · DAW in ${x.strip} records it` : ""}`)
      .join(" · ");
  }

  // ---- the channel list: channels in use first, the empty ones folded away
  type Row = { chs: number[]; linked: boolean; used: boolean };
  const rows = $derived.by(() => {
    const out: Row[] = [];
    for (let p = 0; p < 16; p++) {
      const groups = rack?.links?.[p] === true ? [[2 * p, 2 * p + 1]] : [[2 * p], [2 * p + 1]];
      for (const chs of groups) {
        const used = chs.some((c) => chainOf(c)?.some((s) => s.type) || (usesBy.get(c)?.length ?? 0) > 0);
        out.push({ chs, linked: chs.length === 2, used });
      }
    }
    return out;
  });
  const usedRows = $derived(rows.filter((r) => r.used));
  const emptyRows = $derived(rows.filter((r) => !r.used));
  const rowTitle = (r: Row) => (r.linked ? `AFX ${r.chs[0] + 1} + ${r.chs[1] + 1} · stereo` : `AFX ${r.chs[0] + 1}`);

  let selCh = $state(prefs.fxChannel >= 0 && prefs.fxChannel < 32 ? prefs.fxChannel : -1);
  // nothing picked yet: the first channel in use
  $effect(() => {
    if (selCh < 0 && rack?.channels) selCh = usedRows[0]?.chs[0] ?? 0;
  });
  function select(ch: number) {
    scrollTo = null;
    if (ch === selCh) return;
    selCh = ch;
    prefs.fxChannel = ch;
    savePrefs();
    if (!usedRows.some((r) => r.chs.includes(ch)) && !prefs.fxEmptyOpen) {
      prefs.fxEmptyOpen = true;
      savePrefs();
    }
  }
  const viewCh = $derived(Math.max(0, selCh));
  const selRow = $derived(rows.find((r) => r.chs.includes(viewCh)) ?? null);

  let listEl = $state<HTMLElement>();
  async function listKey(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp" && e.key !== "Home" && e.key !== "End") return;
    const nav = [...usedRows, ...(prefs.fxEmptyOpen ? emptyRows : [])];
    if (!nav.length) return;
    e.preventDefault();
    const i = nav.findIndex((r) => r.chs.includes(viewCh));
    const next =
      e.key === "Home" ? 0 : e.key === "End" ? nav.length - 1
        : Math.min(nav.length - 1, Math.max(0, i + (e.key === "ArrowDown" ? 1 : -1)));
    select(nav[next].chs[0]);
    await tick();
    listEl?.querySelector<HTMLElement>('[aria-selected="true"]')?.focus();
  }

  // ---- the rack of the selected channel
  type Unit = AfxSlot & { slot: number; key: string };
  const chain = $derived(chainOf(viewCh));
  const units = $derived<Unit[]>(
    (chain ?? []).map((s, slot) => ({ ...s, slot, key: copyKey(s.type, s.instance) })).filter((u) => u.type),
  );
  const firstEmpty = $derived(chain ? chain.findIndex((s) => s.type === 0) : -1);
  const chBusy = $derived(busy.has(viewCh));
  // a linked pair normally holds the same effects; if not, each side can be looked at
  const sidesDiffer = $derived.by(() => {
    if (!selRow?.linked) return false;
    const [a, b] = selRow.chs.map(chainOf);
    return !!a && !!b && a.some((s, i) => s.type !== b[i]?.type);
  });
  const meter = $derived(meterFor ? meterFor(viewCh) : { level: null, note: "" });
  const fxMeterOf = (u: Unit) => effectMeters?.get(fxMeterKey(viewCh, u.slot)) ?? null;

  // ---- faceplates (read-only, from Antelope's software on this computer)
  let panelTypes = $state<Set<number> | null>(null);
  let paramTypes = $state<Set<number> | null>(null);
  let panels = $state<Record<number, AfxPanel>>({});
  const panelAsked = new Set<number>();
  const broken = new SvelteSet<number>(); // pictures failed to load: the plain face instead
  $effect(() => {
    if (!rack?.available || panelTypes) return;
    afxPanelList().then(
      (l) => {
        panelTypes = new Set(l.panels.filter((p) => p.available).map((p) => p.type_id));
        // an older backend doesn't list them: every faceplate has decoded settings
        paramTypes = new Set(l.params ?? l.panels.map((p) => p.type_id));
      },
      () => {}, // tried again when the rack next changes
    );
  });
  $effect(() => {
    for (const u of units) {
      const t = u.type;
      if (panelTypes?.has(t) && !panelAsked.has(t)) {
        panelAsked.add(t);
        api.afxPanel(t).then(
          (p) => (p.available ? (panels[t] = p) : broken.add(t)),
          () => broken.add(t),
        );
      }
    }
  });
  const hasFace = (t: number) => !!panelTypes?.has(t) && !broken.has(t);
  const hasParams = (t: number) => t !== MEMORY_CAT && !!paramTypes?.has(t);

  // ---- settings and bypass state of each copy of an effect ("type:instance"). Experimental (backend
  // afx_params.py / afx_bypass.py): only read with "All effects" on, one request at a time.
  let fxData = $state<Record<string, EffectParams>>({});
  let drafts = $state<Record<string, { id: string; value: number }>>({}); // moved, not yet confirmed by the Orion
  let unitErr = $state<Record<string, string>>({});
  const sending = new SvelteSet<string>();
  const bpBusy = new SvelteSet<string>();
  let allBusy = $state(false);
  let allErr = $state("");
  const timers = new Map<string, ReturnType<typeof setTimeout>>();
  $effect(() => () => timers.forEach(clearTimeout));

  /** every request to the Orion about effects goes through here, strictly one after another */
  let tail: Promise<unknown> = Promise.resolve();
  function serial<T>(job: () => Promise<T>): Promise<T> {
    const p = tail.then(job);
    tail = p.catch(() => {});
    return p;
  }
  // a copy that left the rack forgets what was read of it (a new load starts with its defaults)
  $effect(() => {
    const chans = rack?.channels;
    if (!chans || !Object.values(chans).every(Boolean)) return;
    const present = new Set(Object.values(chans).flatMap((c) => c!.filter((s) => s.type).map((s) => copyKey(s.type, s.instance))));
    untrack(() => {
      for (const k of Object.keys(fxData)) if (!present.has(k)) delete fxData[k];
      for (const k of Object.keys(unitErr)) if (!present.has(k)) delete unitErr[k];
    });
  });
  const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

  /** where a copy sits now (the rack may have changed since it was asked for) */
  function locate(key: string): { ch: number; slot: number } | null {
    for (const ch of [viewCh, ...Array.from({ length: 32 }, (_, i) => i)]) {
      const i = chainOf(ch)?.findIndex((s) => s.type && copyKey(s.type, s.instance) === key) ?? -1;
      if (i >= 0) return { ch, slot: i };
    }
    return null;
  }

  // automatic reads: units in view whose state isn't known, one at a time; the first failure
  // stops them until the owner retries
  const visible = new SvelteSet<string>();
  let readingKey = $state<string | null>(null);
  let autoStop = $state<string | null>(null);
  const mismatched = new Set<string>();
  const needsRead = (u: Unit) =>
    experimental && !!paramTypes && !mismatched.has(u.key) &&
    (hasParams(u.type) ? !fxData[u.key] : activeOf(u.type, u.instance) === undefined);
  const waiting = (u: Unit) => readingKey === u.key || (!autoStop && !unitErr[u.key] && visible.has(u.key) && needsRead(u));

  function readJob(u: Unit, ch: number) {
    const { key, type, instance, slot } = u;
    return hasParams(type)
      ? () => api.effectParams(ch, slot).then((r) => {
          if (r.type_id !== type || r.instance !== instance) return void mismatched.add(key);
          fxData[key] = r;
          remember(type, instance, r.active);
        })
      : () => api.effectBypass(ch, slot).then((r) => {
          if (r.type_id !== type || r.instance !== instance) return void mismatched.add(key);
          rememberChange(r, rack);
        });
  }
  let pumping = false;
  function pump() {
    if (pumping || autoStop) return;
    const next = units.find((u) => visible.has(u.key) && needsRead(u) && !unitErr[u.key]);
    if (!next) return;
    pumping = true;
    readingKey = next.key;
    serial(readJob(next, viewCh))
      .catch((e) => (autoStop = message(e)))
      .finally(() => {
        pumping = false;
        readingKey = null;
        pump();
      });
  }
  $effect(() => {
    // whatever can make a new read due: what's in view, what's known, the switch, a read finishing
    void [units, [...visible], experimental, paramTypes, autoStop, readingKey, fxData, unitErr];
    for (const u of units) void [fxData[u.key], unitErr[u.key], activeOf(u.type, u.instance)];
    untrack(pump);
  });
  function readAgain(u: Unit) {
    const at = locate(u.key);
    if (!at) return;
    unitErr[u.key] = "";
    mismatched.delete(u.key);
    readingKey = u.key;
    serial(readJob(u, at.ch))
      .catch((e) => (unitErr[u.key] = message(e)))
      .finally(() => readingKey === u.key && (readingKey = null));
  }

  // seen on screen
  let scroller = $state<HTMLElement>();
  let io: IntersectionObserver | null = null;
  $effect(() => {
    if (!scroller) return;
    io = new IntersectionObserver(
      (entries) => {
        for (const en of entries) {
          const k = (en.target as HTMLElement).dataset.key!;
          if (en.isIntersecting) visible.add(k);
          else visible.delete(k);
        }
      },
      { root: scroller, rootMargin: "80px 0px" },
    );
    scroller.querySelectorAll<HTMLElement>("[data-key]").forEach((el) => io!.observe(el));
    return () => {
      io?.disconnect();
      io = null;
      visible.clear();
    };
  });
  function watch(el: HTMLElement) {
    io?.observe(el);
    return () => {
      io?.unobserve(el);
      visible.delete(el.dataset.key!);
    };
  }

  // ---- changing settings (experimental). Sent after a short pause, one change at a time per
  // effect, the latest value wins; other controls of that effect wait until it is read back.
  const valueOf = (key: string, c: EffectParamControl) => (drafts[key]?.id === c.id ? drafts[key].value : c.value);
  const lockedFx = (key: string, c: EffectParamControl) =>
    !writable || ((sending.has(key) || !!drafts[key]) && drafts[key]?.id !== c.id);
  function shownFx(c: EffectParamControl, v: number) {
    return c.scale ? (v * c.scale).toFixed(c.scale < 0.1 ? 2 : 1) : String(v);
  }
  /** enum choices in dial order; a byte above 127 on an unsigned control is a negative step */
  function fxOptions(c: EffectParamControl) {
    const order = (raw: number) => (!c.signed && c.width === 1 && raw > 127 ? raw - 256 : raw);
    return Object.entries(c.options ?? {})
      .map(([raw, label]) => ({ value: Number(raw), label }))
      .sort((a, b) => order(a.value) - order(b.value));
  }
  function sendFx(key: string) {
    const d = drafts[key];
    if (!d) return;
    if (sending.has(key)) {
      timers.set(key, setTimeout(() => sendFx(key), 80));
      return;
    }
    const at = locate(key);
    if (!at) {
      delete drafts[key];
      return;
    }
    sending.add(key);
    serial(() => api.setEffectParam(at.ch, at.slot, d.id, d.value))
      .then(
        (r) => {
          if (copyKey(r.type_id, r.instance) === key) {
            fxData[key] = r;
            remember(r.type_id, r.instance, r.active);
          }
          unitErr[key] = "";
        },
        (e) => (unitErr[key] = message(e)),
      )
      .finally(() => {
        sending.delete(key);
        const now = drafts[key];
        if (now && now.id === d.id && now.value === d.value) delete drafts[key];
      });
  }
  function setFx(key: string, c: EffectParamControl, v: number) {
    if (v === valueOf(key, c)) return;
    drafts[key] = { id: c.id, value: v };
    clearTimeout(timers.get(key));
    timers.set(key, setTimeout(() => sendFx(key), c.kind === "enum" || c.max - c.min <= 24 ? 60 : 180));
  }
  function changeFx(key: string, id: string, v: number) {
    const c = fxData[key]?.controls.find((x) => x.id === id);
    if (c) setFx(key, c, v);
  }
  function fxControls(key: string, p: EffectParams): FaceControl[] {
    return p.controls.map((c) => {
      const v = valueOf(key, c);
      const options = c.kind === "enum" ? fxOptions(c) : undefined;
      return {
        id: c.id, label: c.label, value: v, min: c.min, max: c.max, options,
        display: options ? (options.find((o) => o.value === v)?.label ?? String(v)) : shownFx(c, v),
        locked: lockedFx(key, c),
      };
    });
  }
  /** a faceplate before its settings are known: controls at rest, nothing can be moved */
  function placeholder(panel: AfxPanel, label: string): EffectParams {
    const ids = new Set([...panel.controls, ...(panel.variants?.faces.flatMap((f) => f.controls) ?? [])].map((c) => c.control));
    if (panel.variants) ids.delete(panel.variants.control);
    return {
      type_id: panel.type_id, instance: -1, name: label, source: "orion", active: null, block: "", mirrored: false,
      controls: [...ids].map((id) => ({
        id, label: id, kind: "continuous", offset: 0, width: 1, signed: false, min: 0, max: 100,
        options: null, source: "orion", value: 50,
      })),
    };
  }

  // ---- Memory Cat: decoded and confirmed by Antelope-Ctl, not experimental
  const mcValues = (instance: number) => rack?.parameters?.[String(instance)];
  function mcControls(u: Unit): FaceControl[] {
    const values = mcValues(u.instance) ?? {};
    return (byType.get(MEMORY_CAT)?.panel?.controls ?? []).map((c) => {
      const v = values[c.id] ?? 0;
      const options = c.kind === "enum" ? Object.values(c.options ?? {}).map((label, i) => ({ value: i, label })) : undefined;
      return {
        id: c.id, label: c.label, value: v, min: c.range?.[0] ?? 0, max: c.range?.[1] ?? 100, options,
        display: options ? (options[v]?.label ?? String(v)) : String(v), locked: !writable,
      };
    });
  }
  function setMc(u: Unit, id: string, v: number) {
    const values = { ...(mcValues(u.instance) ?? {}), [id]: v };
    rack!.parameters![String(u.instance)] = values; // optimistic
    onparams(viewCh, u.instance, values);
  }

  // ---- bypass (experimental): every change is read back by the backend
  function power(u: Unit) {
    const key = u.key;
    const at = locate(key);
    if (!at) return;
    const now = activeOf(u.type, u.instance);
    bpBusy.add(key);
    unitErr[key] = "";
    const job = now === undefined ? () => api.effectBypass(at.ch, at.slot) : () => api.setEffectBypass(at.ch, at.slot, !now);
    serial(job)
      .then((r) => {
        rememberChange(r, rack);
        const f = fxData[copyKey(r.type_id, r.instance)];
        if (f) f.active = r.active;
      }, (e) => (unitErr[key] = message(e)))
      .finally(() => bpBusy.delete(key));
  }
  function bypassAll(active: boolean) {
    const ch = viewCh;
    allBusy = true;
    allErr = "";
    serial(() => api.setChannelBypass(ch, active))
      .then((r) => {
        for (const e of r.effects) {
          rememberChange(e, rack);
          const f = fxData[copyKey(e.type_id, e.instance)];
          if (f) f.active = e.active;
        }
      }, (e) => (allErr = message(e)))
      .finally(() => (allBusy = false));
  }
  const powerOf = (u: Unit) => {
    const a = activeOf(u.type, u.instance);
    return {
      enabled: experimental,
      busy: bpBusy.has(u.key),
      title: !experimental
        ? 'Bypass is experimental: turn on "All effects" to use it'
        : a === undefined ? "Not read yet. Click to ask the Orion whether it is on (experimental)"
          : a ? "On. Click to bypass (experimental, read back from the Orion)"
            : "Bypassed. Click to switch it on (experimental, read back from the Orion)",
      onclick: () => power(u),
    };
  };
  const anyKnownOn = $derived(units.some((u) => activeOf(u.type, u.instance) !== false));

  // ---- folding (remembered per copy of an effect, so it follows the unit when it moves)
  const folded = $derived(new Set(prefs.fxFolded));
  function setFolded(keys: string[], fold: boolean) {
    const next = new Set(prefs.fxFolded);
    for (const k of keys) fold ? next.add(k) : next.delete(k);
    // forget copies that left the rack
    if (rack?.channels && Object.values(rack.channels).every(Boolean)) {
      const present = new Set(Object.values(rack.channels).flatMap((c) => c!.filter((s) => s.type).map((s) => copyKey(s.type, s.instance))));
      for (const k of next) if (!present.has(k)) next.delete(k);
    }
    prefs.fxFolded = [...next];
    savePrefs();
  }
  const allFolded = $derived(units.length > 0 && units.every((u) => folded.has(u.key)));

  // ---- picker
  let picking = $state<{ ch: number; slot: number; replace: boolean } | null>(null);
  let scrollTo = $state<{ ch: number; slot: number } | null>(null);
  function pick(e: AfxEffect) {
    if (!picking || !e.loadable) return;
    const { ch, slot, replace } = picking;
    picking = null;
    onchain({ channel: ch, operation: replace ? "replace" : "load", slot, effect_id: e.id });
    scrollTo = { ch, slot };
  }

  // ---- reorder: drag a unit by its handle; the line shows where it lands
  let dragKey = $state<string | null>(null);
  let dropAt = $state<number | null>(null); // before units[dropAt]; units.length = after the last
  const dragIndex = $derived(dragKey ? units.findIndex((u) => u.key === dragKey) : -1);
  const dropShown = $derived(dropAt !== null && dragIndex >= 0 && dropAt !== dragIndex && dropAt !== dragIndex + 1);
  function over(e: DragEvent, i: number) {
    if (!dragKey) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    dropAt = e.clientY < r.top + r.height / 2 ? i : i + 1;
  }
  function moveTo(src: Unit, before: number) {
    // `before` = the slot it should end up in front of; the chain op pops it, then inserts
    const target = src.slot < before ? before - 1 : before;
    if (target !== src.slot && target >= 0 && target <= 7) {
      onchain({ channel: viewCh, operation: "move", slot: target, source: src.slot });
    }
  }
  function drop(e: DragEvent) {
    e.preventDefault();
    const src = dragIndex >= 0 ? units[dragIndex] : null;
    if (src && dropShown && dropAt !== null) {
      moveTo(src, dropAt < units.length ? units[dropAt].slot : units[units.length - 1].slot + 1);
    }
    dragKey = dropAt = null;
  }
  const movable = (u: Unit) => writable && known(u.type);

  // ---- opened from a strip's insert: that channel, that unit, unfolded and in view
  $effect(() => {
    const f = focus;
    if (!f || f === handledFocus) return;
    handledFocus = f;
    untrack(() => {
      select(f.ch);
      scrollTo = { ch: f.ch, slot: f.slot };
    });
  });
  $effect(() => {
    const s = scrollTo;
    if (!s || s.ch !== viewCh || !chain) return;
    const u = units.find((x) => x.slot === s.slot);
    if (!u) return; // not there yet (a load is still being read back)
    untrack(() => {
      scrollTo = null;
      if (folded.has(u.key)) setFolded([u.key], false);
      tick().then(() =>
        scroller?.querySelector<HTMLElement>(`[data-key="${u.key}"]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }),
      );
    });
  });

  // ---- experimental switch
  let expOpen = $state(false);
  let expEl = $state<HTMLElement>();
</script>

<svelte:window
  onpointerdown={(e) => expOpen && expEl && !expEl.contains(e.target as Node) && (expOpen = false)}
  onkeydown={(e) => expOpen && e.key === "Escape" && (expOpen = false)} />

{#snippet chips(ch: number)}
  <span class="chips" aria-hidden="true">
    {#each (chainOf(ch) ?? []).filter((s) => s.type) as s, i (i)}
      <span class="chip" class:off={activeOf(s.type, s.instance) === false} style:--c={colorOf(s.type)}></span>
    {/each}
  </span>
{/snippet}

{#snippet row(r: Row)}
  {@const on = r.chs.includes(viewCh)}
  {@const fx = (chainOf(r.chs[0]) ?? []).filter((s) => s.type)}
  <button
    class="row"
    role="option"
    aria-selected={on}
    tabindex={on ? 0 : -1}
    class:busy={r.chs.some((c) => busy.has(c))}
    title={fx.length ? fx.map((s) => name(s.type) + (activeOf(s.type, s.instance) === false ? " (bypassed)" : "")).join(" → ") : "No effects"}
    onclick={() => select(r.chs[0])}
  >
    <span class="row-top">
      <span class="row-title">{rowTitle(r)}</span>
      {#if fx.length}<span class="count">{fx.length}</span>{/if}
    </span>
    <span class="row-use">{shortUse(r.chs)}</span>
    {#if fx.length}{@render chips(r.chs[0])}{/if}
  </button>
{/snippet}

{#snippet face(u: Unit)}
  {@const t = u.type}
  {@const label = name(t)}
  {@const active = activeOf(t, u.instance)}
  {#if t === MEMORY_CAT && mcValues(u.instance)}
    <GenericFace name={label} controls={mcControls(u)} onchange={(id, v) => setMc(u, id, v)} />
  {:else if !paramTypes}
    <div class="face-loading" aria-label="Loading"></div>
  {:else if hasFace(t)}
    {@const panel = panels[t]}
    {@const p = fxData[u.key]}
    {#if panel}
      <PluginPanel
        {panel}
        params={p ?? placeholder(panel, label)}
        valueOf={p ? (c) => valueOf(u.key, c) : (c) => c.value}
        shown={(c) => shownFx(c, p ? valueOf(u.key, c) : c.value)}
        locked={p ? (c) => lockedFx(u.key, c) : () => true}
        bypassed={active === false}
        maxHeight={4000}
        compact
        onchange={(id, v) => changeFx(u.key, id, v)}
        ontoggle={experimental && active !== undefined && !bpBusy.has(u.key) && !chBusy ? () => power(u) : undefined}
        toggleBusy={bpBusy.has(u.key)}
        level={meter.level}
        meterNote={meter.note}
        fx={fxMeterOf(u)}
        onbroken={() => broken.add(t)}
      />
      {#if !p && !waiting(u)}
        <div class="face-note">
          {experimental
            ? autoStop ? "Settings not read: reading from the Orion has stopped." : "Settings not read yet."
            : 'Turn on "All effects" to read and change this effect\'s settings (experimental).'}
        </div>
      {/if}
    {:else}
      <div class="face-loading" aria-label="Loading the faceplate"></div>
    {/if}
  {:else if hasParams(t)}
    {@const p = fxData[u.key]}
    <GenericFace name={label} controls={p ? fxControls(u.key, p) : []} onchange={(id, v) => changeFx(u.key, id, v)}
      note={p ? ""
        : !experimental ? 'Turn on "All effects" to read and change this effect\'s settings (experimental).'
          : waiting(u) ? "Reading its settings from the Orion…"
            : autoStop ? "Settings not read: reading from the Orion has stopped." : "Settings not read yet."} />
  {:else}
    <GenericFace name={label}
      note={inCatalog(t) || known(t)
        ? "Controls not decoded yet — set it in Antelope's Launcher; it keeps those settings."
        : `Effect type ${t}, unknown to Orion Mixer. Controls not decoded yet — set it in Antelope's Launcher; it keeps those settings.`} />
  {/if}
{/snippet}

<div class="fx">
  {#if !rack?.available}
    <p class="placeholder">The effects rack appears here once the Orion is connected.</p>
  {:else}
    <nav class="channels" aria-label="AFX channels">
      <h2>Channels</h2>
      <!-- svelte-ignore a11y_no_static_element_interactions (the arrow keys move the listbox selection) -->
      <div class="list" bind:this={listEl} onkeydown={listKey}>
        <div role="listbox" aria-label="Channels in use" aria-orientation="vertical">
          {#each usedRows as r (r.chs.join("+"))}{@render row(r)}{/each}
          {#if !usedRows.length}<p class="muted small">No channel has effects or a mixer strip yet.</p>{/if}
        </div>
        {#if emptyRows.length}
          <button class="fold" aria-expanded={prefs.fxEmptyOpen}
            onclick={() => ((prefs.fxEmptyOpen = !prefs.fxEmptyOpen), savePrefs())}>
            <svg viewBox="0 0 12 12" aria-hidden="true" class:open={prefs.fxEmptyOpen}><path d="M4.5 3 7.5 6 4.5 9" /></svg>
            Empty channels ({emptyRows.reduce((n, r) => n + r.chs.length, 0)})
          </button>
          {#if prefs.fxEmptyOpen}
            <div role="listbox" aria-label="Empty channels" aria-orientation="vertical" class="empties">
              {#each emptyRows as r (r.chs.join("+"))}{@render row(r)}{/each}
            </div>
          {/if}
        {/if}
      </div>
    </nav>

    <section class="rack-area" aria-label="Rack">
      <div class="topbar">
        <div class="title">
          <h2>{selRow ? rowTitle(selRow) : `AFX ${viewCh + 1}`}</h2>
          <p title={longUse(selRow?.chs ?? [viewCh])}>{longUse(selRow?.chs ?? [viewCh])}</p>
        </div>
        <div class="tools">
          {#if sidesDiffer && selRow}
            <div class="seg" role="radiogroup" aria-label="Side of the pair">
              {#each selRow.chs as c (c)}
                <button role="radio" aria-checked={viewCh === c} onclick={() => select(c)}>AFX {c + 1}</button>
              {/each}
            </div>
          {/if}
          <button class="tool" aria-pressed={linked(viewCh)} disabled={!writable || chBusy}
            title={linked(viewCh)
              ? `Unlink AFX ${(viewCh & ~1) + 1} and ${(viewCh | 1) + 1}: each side gets its own effects`
              : `Link AFX ${(viewCh & ~1) + 1} and ${(viewCh | 1) + 1} as a stereo pair: edits apply to both`}
            onclick={() => onlink(viewCh >> 1, !linked(viewCh))}>
            <svg viewBox="0 0 20 10" aria-hidden="true"><path d="M8 2H5a3 3 0 0 0 0 6h3M12 2h3a3 3 0 0 1 0 6h-3M7 5h6" /></svg>
            {linked(viewCh) ? "Stereo" : `Link ${(viewCh & ~1) + 1}+${(viewCh | 1) + 1}`}
          </button>
          {#if experimental && units.length}
            <button class="tool" disabled={allBusy || chBusy}
              title="{anyKnownOn ? 'Bypass' : 'Enable'} every effect on AFX {viewCh + 1}{linked(viewCh) ? ' and its linked partner' : ''}, one at a time, each read back (experimental)"
              onclick={() => bypassAll(!anyKnownOn)}>{allBusy ? "Working…" : anyKnownOn ? "Bypass all" : "Enable all"}</button>
          {/if}
          {#if units.length}
            <button class="tool" onclick={() => setFolded(units.map((u) => u.key), !allFolded)}>
              {allFolded ? "Expand all" : "Collapse all"}
            </button>
          {/if}
          {#if settings && onexperimental}
            <div class="exp-wrap" bind:this={expEl}>
              <button class="pill" class:on={experimental} aria-expanded={expOpen} aria-haspopup="dialog"
                onclick={() => (expOpen = !expOpen)}>
                {experimental ? "All effects: on" : "5 effects · Allow all…"}
              </button>
              {#if expOpen}
                <div class="pop" role="dialog" aria-label="All effects">
                  {#if experimental}
                    <p><b>All effects: on.</b> Effects marked untested have never been loaded by this app on a real
                      Orion. They load with their default settings. Their settings are read when they come into view;
                      changing them, and bypass, are untested too.</p>
                    <div class="pop-actions">
                      <button onclick={() => ((expOpen = false), onexperimental(false))}>Turn off</button>
                    </div>
                  {:else}
                    <p><b>Load effects that haven't been tested?</b> Only 5 effects have been loaded this way on real
                      hardware. The others use the same command, but an untested load could be refused or hang the Orion
                      until you power-cycle it. Try the first one with your monitors down.</p>
                    <p class="small">Only the 5 tested effects can be added now. {settings.catalog_types - 5} more are known by name.</p>
                    <div class="pop-actions">
                      <button onclick={() => (expOpen = false)}>Cancel</button>
                      <button class="go" onclick={() => ((expOpen = false), onexperimental(true))}>Yes, turn on</button>
                    </div>
                  {/if}
                </div>
              {/if}
            </div>
          {/if}
        </div>
      </div>

      {#if !writable}
        <div class="banner bad" role="alert">
          An effect change didn't read back as written, so effect editing is paused to protect the Orion.
          Restart Orion Mixer to re-read the rack before trying again.
        </div>
      {/if}
      {#if autoStop && experimental}
        <div class="banner" role="alert">
          <span>Stopped reading settings from the Orion: {autoStop}. Reconnect the Orion to try again.</span>
          <button onclick={() => (autoStop = null)}>Try again</button>
        </div>
      {/if}
      {#if allErr}<div class="banner bad" role="alert">{allErr}</div>{/if}

      <div class="scroller" bind:this={scroller}>
        <div class="rack" class:busy={chBusy} aria-busy={chBusy}>
          <div class="rail left" aria-hidden="true"></div>
          <div class="units" role="list">
            {#if !chain}
              <p class="muted center">Reading AFX {viewCh + 1} from the Orion…</p>
            {:else}
              {#each units as u, i (u.key)}
                {@const fx = byType.get(u.type)}
                <div
                  class="slotwrap"
                  class:before={dropShown && dropAt === i}
                  class:after={dropShown && dropAt === units.length && i === units.length - 1}
                  class:dragging={dragKey === u.key}
                  data-key={u.key}
                  role="listitem"
                  {@attach watch}
                  ondragover={(e) => over(e, i)}
                  ondrop={drop}
                  animate:flip={{ duration: 180 }}
                >
                  <RackUnit
                    slot={u.slot}
                    name={name(u.type)}
                    color={colorOf(u.type)}
                    untested={!!fx?.loadable && !TESTED_EFFECTS.has(fx.id)}
                    note={linked(viewCh) && !sidesDiffer ? "L + R" : ""}
                    collapsed={folded.has(u.key)}
                    active={activeOf(u.type, u.instance)}
                    power={powerOf(u)}
                    movable={movable(u)}
                    disabled={chBusy}
                    reading={waiting(u)}
                    meter={fxMeterOf(u)}
                    dynamics={fx?.category === "Dynamics"}
                    error={unitErr[u.key] ?? ""}
                    ontogglefold={() => setFolded([u.key], !folded.has(u.key))}
                    ondragstart={() => ((dragKey = u.key), (dropAt = null))}
                    ondragend={() => (dragKey = dropAt = null)}
                    onreplace={known(u.type) && writable ? () => (picking = { ch: viewCh, slot: u.slot, replace: true }) : undefined}
                    onremove={known(u.type) && writable ? () => onchain({ channel: viewCh, operation: "remove", slot: u.slot }) : undefined}
                    onreread={experimental ? () => readAgain(u) : undefined}
                    onmoveup={movable(u) && i > 0 ? () => moveTo(u, units[i - 1].slot) : undefined}
                    onmovedown={movable(u) && i < units.length - 1 ? () => moveTo(u, units[i + 1].slot + 1) : undefined}
                    naming={!inCatalog(u.type) && onname
                      ? { current: settings?.names?.[String(u.type)] ?? "", onsave: (n) => onname(u.type, n) }
                      : undefined}
                  >
                    {@render face(u)}
                  </RackUnit>
                  {#if !known(u.type)}
                    <p class="locked-note">
                      {inCatalog(u.type)
                        ? `Loaded by Antelope's software. Turn on "All effects" to move, remove or replace it here.`
                        : "Loaded by Antelope's software. Name it, and with \"All effects\" on you can add more of it, move it and remove it."}
                    </p>
                  {/if}
                </div>
              {/each}

              {#if firstEmpty >= 0}
                <button
                  class="add"
                  disabled={!writable || chBusy}
                  ondragover={(e) => dragKey && units.length && (e.preventDefault(), (dropAt = units.length))}
                  ondrop={drop}
                  onclick={() => (picking = { ch: viewCh, slot: firstEmpty, replace: false })}
                >
                  <span class="plus" aria-hidden="true">+</span>
                  <span class="add-text">Add effect</span>
                  <span class="slots">Slots: {units.length} of {chain.length} used</span>
                </button>
              {:else}
                <p class="full">All {chain.length} slots are in use.</p>
              {/if}
            {/if}
          </div>
          <div class="rail right" aria-hidden="true"></div>
        </div>
        <p class="foot">
          Drag a unit by its handle to reorder. On a faceplate: drag a knob up or down (Shift for fine), scroll, or use
          the arrow keys; click a switch; double-click a knob to reset it. Changing settings and bypass are experimental
          and untested on a real Orion. Faceplate artwork © Antelope Audio, shown from Antelope's software installed on
          this computer.
        </p>
      </div>
    </section>
  {/if}

  {#if picking}
    <EffectPicker
      {effects}
      title="{picking.replace ? 'Replace with' : 'Add to'} AFX {picking.ch + 1} · slot {picking.slot + 1}"
      onpick={pick}
      onclose={() => (picking = null)}
    />
  {/if}
</div>

<style>
  .fx {
    --accent: #b48df0;
    height: 100%;
    display: grid;
    grid-template-columns: 228px minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr);
    min-height: 0;
  }
  .placeholder {
    grid-column: 1 / -1;
    margin-top: 20vh;
    text-align: center;
    color: var(--ink-3);
  }
  .muted {
    color: var(--ink-3);
    font-size: 13px;
  }
  .small {
    font-size: 12px;
  }
  .center {
    padding: 40px 0;
    text-align: center;
  }

  /* ---- channel list */
  .channels {
    display: flex;
    flex-direction: column;
    min-height: 0;
    background: #171b21;
    border-right: 1px solid #000;
  }
  .channels h2 {
    margin: 0;
    padding: 14px 14px 8px;
    font: 600 13px/1 var(--legend);
    letter-spacing: 0.1em;
    text-transform: uppercase;
    color: var(--ink-3);
  }
  .list {
    flex: 1;
    overflow-y: auto;
    padding: 0 8px 14px;
    scrollbar-color: #39414b transparent;
  }
  .row {
    position: relative;
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 3px;
    margin-bottom: 2px;
    padding: 7px 10px 8px;
    border: 0;
    border-radius: 5px;
    background: none;
    color: var(--ink-1);
    font: inherit;
    text-align: left;
    cursor: pointer;
    transition: background 100ms;
  }
  .row:hover {
    background: #ffffff08;
  }
  .row[aria-selected="true"] {
    background: var(--panel-hi);
    box-shadow: inset 3px 0 0 var(--accent);
  }
  .row:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }
  .row.busy {
    opacity: 0.6;
  }
  .row-top {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .row-title {
    font: 600 15px/1.1 var(--legend);
  }
  .count {
    margin-left: auto;
    color: var(--ink-3);
    font: 600 12px/1 var(--legend);
  }
  .row-use {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 12px;
    color: var(--ink-3);
  }
  .chips {
    display: flex;
    gap: 3px;
    margin-top: 2px;
  }
  .chip {
    width: 16px;
    height: 6px;
    border-radius: 2px;
    background: var(--c);
    box-shadow: 0 0 4px color-mix(in srgb, var(--c) 40%, transparent);
  }
  .chip.off {
    opacity: 0.25;
    box-shadow: none;
  }
  .fold {
    display: flex;
    align-items: center;
    gap: 6px;
    width: 100%;
    margin: 10px 0 4px;
    padding: 6px 8px;
    border: 0;
    border-radius: 4px;
    background: none;
    color: var(--ink-3);
    font: 600 13px/1 var(--legend);
    letter-spacing: 0.04em;
    cursor: pointer;
  }
  .fold:hover {
    color: var(--ink-2);
  }
  .fold:focus-visible {
    outline: 2px solid var(--accent);
  }
  .fold svg {
    width: 12px;
    height: 12px;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linecap: round;
    transition: transform 140ms;
  }
  .fold svg.open {
    transform: rotate(90deg);
  }
  .empties .row {
    padding: 5px 10px;
  }

  /* ---- rack area */
  .rack-area {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
  }
  .topbar {
    display: flex;
    align-items: center;
    gap: 16px;
    width: 100%;
    max-width: 1136px; /* the rack's 1100 px plus the scroller's padding */
    box-sizing: border-box;
    margin: 0 auto;
    padding: 12px 18px 10px;
  }
  .title {
    flex: 1;
    min-width: 0;
  }
  .title h2 {
    margin: 0;
    font: 700 22px/1.1 var(--legend);
  }
  .title p {
    margin: 3px 0 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 13px;
    color: var(--ink-3);
  }
  .tools {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    justify-content: flex-end;
  }
  .tool,
  .seg button,
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 11px;
    border: 0;
    border-radius: 4px;
    background: #1d232a;
    color: var(--ink-2);
    font: 600 14px/1 var(--legend);
    white-space: nowrap;
    cursor: pointer;
  }
  .tool:hover:not(:disabled),
  .pill:hover {
    color: var(--ink-1);
  }
  .tool:focus-visible,
  .seg button:focus-visible,
  .pill:focus-visible,
  .pop button:focus-visible,
  .banner button:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .tool:disabled {
    opacity: 0.4;
    cursor: default;
  }
  .tool svg {
    width: 16px;
    height: 8px;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.6;
    stroke-linecap: round;
  }
  .tool[aria-pressed="true"] {
    background: var(--accent);
    color: #150f22;
  }
  .seg {
    display: flex;
    gap: 2px;
    padding: 2px;
    border-radius: 5px;
    background: #12161b;
  }
  .seg button {
    height: 24px;
    background: none;
  }
  .seg button[aria-checked="true"] {
    background: var(--panel-hi);
    color: var(--ink-1);
  }
  .exp-wrap {
    position: relative;
  }
  .pill {
    border-radius: 14px;
    padding: 0 12px 0 24px;
    position: relative;
  }
  .pill::before {
    content: "";
    position: absolute;
    left: 10px;
    top: 50%;
    width: 7px;
    height: 7px;
    margin-top: -3.5px;
    border-radius: 50%;
    background: var(--ink-3);
  }
  .pill.on {
    background: #2a2116;
    color: #f1dcb8;
  }
  .pill.on::before {
    background: #e9a23b;
    box-shadow: 0 0 6px #e9a23b;
  }
  .pop {
    position: absolute;
    right: 0;
    top: calc(100% + 6px);
    z-index: 6;
    width: 360px;
    padding: 12px 14px;
    border-radius: 8px;
    background: #232a32;
    box-shadow: 0 14px 40px #000d;
    font-size: 13px;
    color: var(--ink-2);
    animation: pop 110ms ease-out;
  }
  @keyframes pop {
    from { opacity: 0; transform: translateY(-4px); }
  }
  .pop p {
    margin: 0 0 8px;
  }
  .pop b {
    color: var(--ink-1);
  }
  .pop-actions {
    display: flex;
    justify-content: flex-end;
    gap: 6px;
  }
  .pop button,
  .banner button {
    height: 26px;
    padding: 0 12px;
    border: 0;
    border-radius: 4px;
    background: var(--panel-hi);
    color: var(--ink-1);
    font: 600 13.5px/1 var(--legend);
    cursor: pointer;
  }
  .pop button {
    background: #1a1f25;
  }
  .pop button.go {
    background: #e9a23b;
    color: #1a1206;
  }
  .banner {
    display: flex;
    align-items: center;
    gap: 12px;
    width: calc(100% - 36px);
    max-width: 1100px;
    box-sizing: border-box;
    margin: 0 auto 8px;
    padding: 8px 12px;
    border-radius: 6px;
    background: #2a2116;
    color: #f1dcb8;
    font-size: 13px;
  }
  .banner span {
    flex: 1;
  }
  .banner.bad {
    background: #3a1c1a;
    color: #ffd9d4;
  }

  /* ---- the rack itself */
  .scroller {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: 0 18px 24px;
    scrollbar-color: #39414b transparent;
  }
  .rack {
    display: grid;
    grid-template-columns: 24px minmax(0, 1fr) 24px;
    max-width: 1100px;
    margin: 0 auto;
    min-height: 260px;
    border-radius: 4px;
    background: #07080a;
    box-shadow: inset 0 0 30px #000, 0 0 0 1px #000, 0 1px 0 1px #ffffff0a;
    transition: opacity 150ms;
  }
  .rack.busy {
    opacity: 0.7;
    pointer-events: none;
  }
  /* metal rails with screw holes, every rack unit (~44 px) */
  .rail {
    background:
      radial-gradient(circle at 50% 22px, #050607 0 3.5px, #ffffff1a 4px, transparent 5px) 0 0 / 100% 44px repeat-y,
      linear-gradient(90deg, #3d434b, #5a616b 30%, #4a5058 55%, #2c3036);
    box-shadow: inset 0 0 0 1px #0008;
  }
  .rail.left {
    border-radius: 4px 0 0 4px;
  }
  .rail.right {
    border-radius: 0 4px 4px 0;
  }
  .units {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 8px 6px 10px;
    min-width: 0;
  }
  .slotwrap {
    position: relative;
  }
  .slotwrap.dragging {
    opacity: 0.45;
  }
  .slotwrap.before::before,
  .slotwrap.after::after {
    content: "";
    position: absolute;
    left: -4px;
    right: -4px;
    height: 3px;
    border-radius: 2px;
    background: var(--accent);
    box-shadow: 0 0 10px var(--accent);
    z-index: 4;
  }
  .slotwrap.before::before {
    top: -5px;
  }
  .slotwrap.after::after {
    bottom: -5px;
  }
  .locked-note {
    margin: 0;
    padding: 6px 12px;
    background: #12151a;
    color: var(--ink-3);
    font-size: 12.5px;
  }
  .face-loading {
    aspect-ratio: 908 / 215;
    background: linear-gradient(180deg, #2a2f36, #1b1f24);
  }
  .face-note {
    position: absolute;
    left: 50%;
    top: 50%;
    transform: translate(-50%, -50%);
    max-width: 80%;
    padding: 7px 12px;
    border-radius: 5px;
    background: #0d0f12e0;
    color: var(--ink-2);
    font-size: 13px;
    text-align: center;
    pointer-events: none;
  }
  .add {
    display: flex;
    align-items: center;
    gap: 12px;
    min-height: 64px;
    padding: 0 18px;
    border: 2px dashed #2c323a;
    border-radius: 3px;
    background:
      repeating-linear-gradient(90deg, #ffffff03 0 1px, transparent 1px 3px),
      #0e1013;
    color: var(--ink-3);
    font: 600 16px/1 var(--legend);
    letter-spacing: 0.06em;
    text-transform: uppercase;
    cursor: pointer;
    transition: border-color 120ms, color 120ms, background-color 120ms;
  }
  .add:hover:not(:disabled) {
    border-color: var(--accent);
    color: var(--ink-1);
  }
  .add:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  .add:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .plus {
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    border-radius: 50%;
    background: #1a1e23;
    font-size: 22px;
  }
  .add-text {
    flex: 1;
    text-align: left;
  }
  .slots {
    font: 500 13px/1 var(--legend);
    letter-spacing: 0.02em;
    text-transform: none;
    color: var(--ink-3);
  }
  .full {
    margin: 4px 0 0;
    text-align: center;
    color: var(--ink-3);
    font-size: 13px;
  }
  .foot {
    max-width: 1100px;
    margin: 12px auto 0;
    font-size: 12px;
    color: var(--ink-3);
    text-align: center;
  }
</style>
