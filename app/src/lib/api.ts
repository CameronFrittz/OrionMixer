// HTTP client for the backend (Antelope-Ctl device server API, or the mock).

// VITE_ORION_BACKEND lets `npm run dev` use a simulator on another port while the real app is open
export const BACKEND: string = import.meta.env.VITE_ORION_BACKEND ?? "http://127.0.0.1:8714";

export type Strip = { ch: number; fader: number; pan: number; send: number; mute: boolean; solo: boolean };

export type MixerInfo = {
  available: boolean;
  n_mixes: number;
  channels_per_mix: number;
  has_master: boolean;
  has_send: boolean;
  send_mixes: number[];
  send_master: boolean;
  ranges: { fader: [number, number]; pan: [number, number]; send: [number, number] };
  current: Record<string, Strip[]>;
};

export type ReverbRecord = { params: Record<string, number>; enabled: boolean | null; wet: number | null };
export type ReverbInfo = {
  available: boolean;
  mix: number;
  params: string[];
  range: [number, number];
  current: ReverbRecord[] | null;
};

export type Bus = {
  bus: number; name: string; label: string; level: number;
  dim: boolean; mute: boolean; mute_ambiguous: boolean; mono: boolean;
};

export type MeterStrip = { ch: number; raw: number; silence: boolean | null };

export type Preamp = { ch: number; mode: string; gain: number; phantom: boolean; phase_invert: boolean };
export type DigitalInput = { ch: number; gain: number };
export type InputMeter = { raw: number; db: number | null; clip: boolean | null; silence: boolean | null };
export type Bank = "preamp" | "adat" | "spdif";

/** Limits from the Orion profile plus the device's current link flags. */
export type InputsInfo = {
  preamps: number;
  adat: number;
  spdif: number;
  modes: string[];
  gain_ranges: Record<string, [number, number]>;
  hiz_channels: number[];
  adat_gain: [number, number];
  spdif_gain: [number, number];
  pairs: Record<Bank, number>;
  links: Partial<Record<Bank, boolean[]>>;
};

// ---- AFX effects rack (Antelope-Ctl's captured rack runtime, webui/afx_test.py)

export type AfxSlot = { type: number; instance: number }; // {0,0} = empty
export type AfxControl = {
  id: string;
  label: string;
  kind: "continuous" | "enum";
  range?: [number, number];
  options?: Record<string, string>;
};
export type AfxEffect = {
  id: string;
  name: string;
  category: string;
  type_id: number | null;
  loadable: boolean;
  panel?: { description?: string | null; controls: AfxControl[] };
};
export type AfxState = {
  available: boolean;
  online?: boolean;
  writes_enabled?: boolean;
  channels?: Record<string, AfxSlot[] | null>;
  parameters?: Record<string, Record<string, number>>;
  links?: (boolean | null)[];
  effects?: AfxEffect[];
};
/** experimental loading of effects Antelope-Ctl hasn't captured (backend afx_ext.py) */
export type EffectsSettings = {
  experimental: boolean;
  names: Record<string, string>; // effect type id -> the owner's name for it
  extra: AfxEffect[];
  catalog_types: number;
};
/** experimental settings of effects other than Memory Cat (backend afx_params.py) */
export type EffectParamControl = {
  id: string;
  label: string;
  kind: "continuous" | "enum";
  offset: number; // within the effect's parameter block
  width: 1 | 2;
  signed: boolean;
  min: number;
  max: number;
  options: Record<string, string> | null; // enum: raw value -> label
  scale?: number; // display only: shown value = raw * scale
  source: "orion" | "sibling";
  value: number;
};
export type EffectParams = {
  type_id: number;
  instance: number;
  name: string;
  /** "orion": every control was observed on an Orion; "sibling": some come from Antelope's other interfaces */
  source: "orion" | "sibling";
  active: boolean | null; // false = bypassed on the device
  block: string; // hex
  mirrored: boolean; // a linked partner gets the same settings
  controls: EffectParamControl[];
};
/** an effect's faceplate (backend afx_art.py): our layout, drawn with Antelope's own pictures if they are installed */
export type AfxPanelControl = {
  control: string; // EffectParamControl id
  kind: "knob" | "stepped" | "switch" | "slider";
  x: number;
  y: number;
  frame_w: number;
  frame_h: number;
  scale?: number;
  invert?: boolean;
  values?: number[]; // raw values in frame order
  label?: string;
  // drawn as one of: a strip of frames
  image?: string;
  frames?: number;
  axis?: "x" | "y";
  frame_min?: number;
  frame_max?: number;
  // one picture per frame
  images?: string[];
  // a picture that turns (degrees clockwise), with still pictures below / above it
  pointer?: string;
  angle_min?: number;
  angle_max?: number;
  angles?: number[];
  under?: string[];
  over?: string[];
  // a picture that slides `travel` px along `axis`
  handle?: string;
  travel?: number;
};
export type AfxPanelFace = {
  background: string;
  width: number;
  height: number;
  controls: AfxPanelControl[];
  /** "toggle": "bypass" = clicking the picture bypasses / enables the effect */
  static?: { image: string; x: number; y: number; scale?: number; bypassed?: string; toggle?: "bypass" }[];
  meters?: AfxPanelMeter[];
};
/** a needle on a faceplate (backend afx_art.py). "output" shows the effect's own output level
 *  (else the mixer strip its AFX channel feeds); "gain_reduction" the effect's gain reduction. */
export type AfxPanelMeter = {
  kind: "needle";
  source: "output" | "gain_reduction";
  image: string;
  frame_w: number;
  frame_h: number;
  scale?: number;
  pivot_x?: number; // inside the picture (natural px); default: middle of the bottom edge
  pivot_y?: number;
  x: number; // the pivot on the background
  y: number;
  rest: number; // degrees clockwise from upright, no signal
  /** [reading, angle], rising. Output: readings in VU. Gain reduction: minus dB, ending at [0, rest] */
  marks?: [number, number][];
  source_control?: { control: string; output: number[] };
  clip?: { image: string; x: number; y: number; scale?: number };
  label?: string;
};
/** experimental effect bypass (backend afx_bypass.py): read back before it returns */
export type EffectBypass = {
  channel: number;
  slot: number;
  type_id: number;
  instance: number;
  name: string;
  active: boolean;
  mirrored: boolean;
  partner_channel: number | null;
};
export type AfxPanel = AfxPanelFace & {
  effect: string;
  type_id: number;
  notes?: string;
  /** one setting (the guitar amp's model) swaps the whole face */
  variants?: { control: string; faces: (AfxPanelFace & { value: number; name?: string })[] };
  available: boolean; // every picture exists on this computer
  missing: string[];
  hidpi: string[]; // pictures that also exist as <name>@2x.png
};
export type AfxPanelList = {
  art: boolean;
  panels: { effect: string; type_id: number; available: boolean; background?: string }[];
  /** effect types whose settings are decoded (effect-params works for them); older backends omit it */
  params?: number[];
};
/** the five effects whose loads Antelope-Ctl captured and tested on hardware */
export const TESTED_EFFECTS = new Set(["memory_brigade", "instinct", "deesser", "turboensembler", "bbdchorus"]);
/** a picture of an effect's faceplate, served from Antelope's software on this computer */
export const artUrl = (rel: string) => `${BACKEND}/api/orion/afx-art/${encodeURI(rel)}`;
let panelList: Promise<AfxPanelList> | null = null;
/** the faceplate list, asked once per app run (read-only; nothing is asked of the Orion) */
export function afxPanelList(): Promise<AfxPanelList> {
  panelList ??= api.afxPanels().catch((e) => {
    panelList = null; // an older backend, or it went away: ask again next time
    throw e;
  });
  return panelList;
}
const panelCache = new Map<number, Promise<AfxPanel>>();
/** one faceplate layout, asked once per app run (read-only; a failure is asked again next time) */
export function afxPanelCached(type_id: number): Promise<AfxPanel> {
  let p = panelCache.get(type_id);
  if (!p) {
    p = api.afxPanel(type_id).catch((e) => {
      panelCache.delete(type_id);
      throw e;
    });
    panelCache.set(type_id, p);
  }
  return p;
}
export type AfxChainChange = {
  channel: number;
  operation: "load" | "replace" | "remove" | "move";
  slot: number;
  source?: number;
  effect_id?: string;
};

// ---- UA-style routing (backend routing.py over the Orion's routing matrix)

export type SourceOption = { key: string; label: string; group: string };
export type StripRoute = {
  strip: number; // 1..32
  input: string; // source key, e.g. "preamp:3", "compplay:5", "mute"
  per_mix: string[];
  varies: boolean; // the four mixes listen to different sources
  fx: boolean; // runs through an AFX channel (inserts)
  afx: number | null; // which AFX channel, 1..32
  /** the same four fields for each mix: mixes can be routed differently */
  mixes: { input: string; fx: boolean; afx: number | null; name: string }[];
  name: string; // short label, e.g. "Pre 3"
  /** what DAW input N records: the strip's input (dry), its inserts (wet), following with
   *  nothing to send, off, or something else picked in the Computer view */
  rec: "dry" | "wet" | "follow" | "off" | "other" | null;
  role?: "reverb_return";
};
export type RecordRoute = { channel: number; source: string; label: string; strip: string; fx: boolean };
export type SharedReverb = {
  available: boolean;
  enabled: boolean;
  return_strips?: number[];
  can_enable?: boolean;
  reason?: string | null;
};
export type OutputRoute = {
  name: string;
  dest: number;
  pairs: { pair: number; label: string; source: string | null }[];
};
export type RoutingView = {
  available: boolean;
  strips: StripRoute[];
  outputs: OutputRoute[];
  strip_sources: SourceOption[];
  output_sources: SourceOption[];
  record: RecordRoute[];
  record_sources: SourceOption[];
  afx_inputs: string[]; // what feeds each AFX channel
};

export type SessionInfo = { name: string; saved: number; auto: boolean };
export type RecallResult = {
  name: string;
  changed: Record<string, number>;
  notes: string[];
  ui: Record<string, unknown>;
};

export type Snapshot = {
  version: number;
  online: boolean;
  mock?: boolean;
  rb_ver?: number;
  buses?: Bus[];
  mixer_meters?: { mix: number; strips: MeterStrip[]; raw_range: [number, number] } | null;
  sample_rate_idx?: number;
  channels?: Preamp[];
  adat?: DigitalInput[];
  spdif?: DigitalInput[];
  input_meters?: InputMeter[];
  link_rb_ver?: number;
  /** 32 bytes of the Orion's meter report from byte `base` (32): one [level, gain reduction] pair
   *  per loaded effect in rack order, refreshed about twice a second (see fxmeters.ts) */
  meters_raw?: { base: number; bytes: number[] } | null;
};

export type Health = {
  backend: "real" | "mock";
  version: string;
  device: string | null;
  online: boolean;
  reason: "held_by_vendor_service" | "not_found" | "connecting" | null;
  detail: string | null;
};

export class ApiError extends Error {}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(BACKEND + path, body === undefined ? undefined : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      detail = j.detail ?? j.error ?? detail;
    } catch { /* not JSON */ }
    throw new ApiError(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => call<Health>("/api/orion/health"),
  mixer: () => call<MixerInfo>("/api/mixer"),
  setStrip: (s: { mix: number; channel: number } & Partial<Omit<Strip, "ch">>) => call("/api/mix", s),
  selectMix: (mix: number) => call("/api/mixer-select", { mix }),
  reverb: () => call<ReverbInfo>("/api/auraverb"),
  setReverb: (c: { mix: number; param?: string; value?: number; enabled?: boolean }) => call("/api/auraverb", c),
  setBusLevel: (bus: number, level: number) => call("/api/bus", { bus, level }),
  setBusFlag: (bus: number, param: "dim" | "mute" | "mono", on: boolean) =>
    call("/api/bus-toggle", { bus, param, on }),
  // inputs go through the backend's safety layer (inputs.py), not the raw device endpoints
  inputs: () => call<InputsInfo>("/api/orion/inputs"),
  setPreamp: (c: { channel: number } & Partial<Omit<Preamp, "ch">>) => call("/api/orion/preamp", c),
  setDigitalGain: (bank: "adat" | "spdif", channel: number, gain: number) =>
    call("/api/orion/digital-gain", { bank, channel, gain }),
  setLink: (bank: Bank, pair: number, enabled: boolean) => call("/api/orion/link", { bank, pair, enabled }),
  // every rack write is read back from the Orion before it returns
  afx: (channel = 0, refresh = false) =>
    call<AfxState>(`/api/afx/memorycat-test?channel=${channel}&refresh=${refresh}`),
  afxChain: (c: AfxChainChange) => call<AfxState>("/api/afx/memorycat-test/chain", c),
  afxParams: (channel: number, instance: number, values: Record<string, number>) =>
    call("/api/afx/memorycat-test/parameters", { channel, instance, values }),
  afxLink: (pair: number, enabled: boolean) => call("/api/afx/link", { pair, enabled }),
  effectsSettings: () => call<EffectsSettings>("/api/orion/effects"),
  setExperimentalEffects: (enabled: boolean) =>
    call<EffectsSettings>("/api/orion/effects/experimental", { enabled }),
  nameEffect: (type_id: number, name: string) =>
    call<EffectsSettings>("/api/orion/effects/name", { type_id, name }),
  // experimental: asks the Orion for one effect's settings / changes one of them (read back before it returns)
  effectParams: (channel: number, slot: number) =>
    call<EffectParams>(`/api/orion/effect-params?channel=${channel}&slot=${slot}`),
  setEffectParam: (channel: number, slot: number, control: string, value: number) =>
    call<EffectParams>("/api/orion/effect-params", { channel, slot, control, value }),
  // experimental: an effect's bypass state (asks the Orion) / bypass or enable it (read back before it returns)
  effectBypass: (channel: number, slot: number) =>
    call<EffectBypass>(`/api/orion/effect-bypass?channel=${channel}&slot=${slot}`),
  setEffectBypass: (channel: number, slot: number, active: boolean) =>
    call<EffectBypass>("/api/orion/effect-bypass", { channel, slot, active }),
  setChannelBypass: (channel: number, active: boolean) =>
    call<{ channel: number; active: boolean; effects: EffectBypass[] }>("/api/orion/effect-bypass-channel", { channel, active }),
  // effect faceplates: read-only, nothing is asked of the Orion
  afxPanels: () => call<AfxPanelList>("/api/orion/afx-panels"),
  afxPanel: (type_id: number) => call<AfxPanel>(`/api/orion/afx-panel?type=${type_id}`),
  // routing writes are read back from the Orion before these return the new view
  routing: () => call<RoutingView>("/api/orion/routing"),
  setStripInput: (strip: number, source: string, mix: number, only = false) =>
    call<RoutingView>("/api/orion/routing/strip-input", { strip, source, mix, only }),
  setStripFx: (strip: number, enabled: boolean, mix: number, only = false) =>
    call<RoutingView>("/api/orion/routing/strip-fx", { strip, enabled, mix, only }),
  setOutputSource: (output: string, pair: number, source: string) =>
    call<RoutingView>("/api/orion/routing/output", { output, pair, source }),
  setStripRec: (strip: number, mode: "dry" | "wet" | "off") =>
    call<RoutingView>("/api/orion/routing/strip-rec", { strip, mode }),
  setRecord: (channel: number, source: string) =>
    call<RoutingView>("/api/orion/routing/record", { channel, source }),
  recordFollow: () => call<RoutingView>("/api/orion/routing/record-follow", {}),
  // console features (backend console.py)
  solo: (mix: number, channel: number, on: boolean) => call("/api/orion/solo", { mix, channel, on }),
  mixCopy: (source: number, target: number) => call("/api/orion/mix-copy", { source, target }),
  mixClear: (mix: number, what: "solo" | "mute") => call("/api/orion/mix-clear", { mix, what }),
  sessions: () => call<{ sessions: SessionInfo[] }>("/api/orion/sessions"),
  saveSession: (name: string, ui: unknown) => call<SessionInfo>("/api/orion/sessions/save", { name, ui }),
  recallSession: (name: string, ui: unknown) => call<RecallResult>("/api/orion/sessions/recall", { name, ui }),
  deleteSession: (name: string) => call("/api/orion/sessions/delete", { name }),
  sharedReverb: () => call<SharedReverb>("/api/orion/shared-reverb"),
  setSharedReverb: (enabled: boolean) => call<SharedReverb>("/api/orion/shared-reverb", { enabled }),
};

/** Live state over Server-Sent Events; EventSource reconnects by itself. */
export function subscribe(onSnap: (s: Snapshot) => void, onDown: () => void): () => void {
  const es = new EventSource(BACKEND + "/api/stream");
  es.onmessage = (e) => onSnap(JSON.parse(e.data));
  es.onerror = () => onDown();
  return () => es.close();
}

/**
 * Coalesce rapid edits (fader drags) into at most one request in flight per key,
 * always sending the latest value -- the same discipline Antelope-Ctl's own UI uses
 * so the device's command queue never backs up.
 */
export function coalescer() {
  const pending = new Map<string, () => Promise<unknown>>();
  const busy = new Set<string>();
  async function pump(key: string, onError: (e: unknown) => void) {
    if (busy.has(key)) return;
    busy.add(key);
    try {
      while (pending.has(key)) {
        const job = pending.get(key)!;
        pending.delete(key);
        try { await job(); } catch (e) { onError(e); }
      }
    } finally {
      busy.delete(key);
    }
  }
  return (key: string, job: () => Promise<unknown>, onError: (e: unknown) => void) => {
    pending.set(key, job);
    void pump(key, onError);
  };
}

// ---- value conversions (Orion encodings, see Antelope-Ctl profiles/orion_studio_sc.json)

/** Mixer fader: raw = dB of attenuation 0..90. Position uses an audio-taper curve. */
export const fader = {
  toPos: (raw: number, max = 90) => 1 - Math.sqrt(Math.min(max, Math.max(0, raw)) / max),
  fromPos: (pos: number, max = 90) => Math.round(max * (1 - Math.min(1, Math.max(0, pos))) ** 2),
  label: (raw: number, max = 90) => (raw >= max ? "−∞" : raw === 0 ? "0.0" : `−${raw.toFixed(1)}`),
};

/** Inverted 0..96 scales (reverb send, output level, meters): 0 = full, 96 = silent. */
export const inv96 = {
  toPos: (raw: number) => 1 - Math.min(96, Math.max(0, raw)) / 96,
  fromPos: (pos: number) => Math.round(96 * (1 - Math.min(1, Math.max(0, pos)))),
  label: (raw: number) => (raw >= 96 ? "−∞" : raw === 0 ? "0" : `−${raw}`),
};

export const SAMPLE_RATES = ["32k", "44.1k", "48k", "88.2k", "96k", "176.4k", "192k"];

export const inTauri = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

// Antelope's product names for effects the catalog only knows by an internal id.
const PRODUCT_NAMES: Record<string, string> = {
  uad_1176: "FET-A76", uad_1178: "FET-A78", tube_176: "Tube 176", vca160: "VCA160", x903: "X903",
  altec_436c: "ALT-436C", staylevin: "Stay-Levin", ba6a: "BA-6A", ba_31: "BA-31", summit_100a: "SMT-100A",
  telefunken_v76: "VPA 76", opto2a: "Opto-2A", liverpool: "Liverpool", rd_47: "RD-47",
  gyratec_xiv: "Gyratec XIV", gyratex_ix: "Gyratec IX", gyratex_x: "Gyratec X", impresser: "Impresser",
  diode609: "Diode609", mg4: "MG4+", powerex: "PowerEX", powergate: "PowerGate", compressor: "Compressor",
  deesser: "Master De-Esser", gate_keeper: "VP Gate Keeper", drum_all_nite: "VP Drum-All-Nite",
  brainiac: "VP Brainiac", bbdchorus: "BBD-Chorus", turboensembler: "V12 Chorus", vibrato: "Adaptive Vibrato",
  antelope_tremolo: "Vari-Speed Tremolo", space_flanger: "Space Flanger", marblewhite: "MarbleWhite AutoWah",
  audiobaton: "Audio Baton", filtek: "Filtek MK3", reel_to_reel: "Reel To Reel",
  ssl_black: "VEQ-4K Black", ssl_brown: "VEQ-4K Brown", ssl_orange: "VEQ-4K Orange", ssl_pink: "VEQ-4K Pink",
  ssl4kstrip: "Comp-4K Strip", ssl4kbus: "Comp-4K Bus", neve_1023: "BAE-1023", neve_1073: "BAE-1073",
  neve_1073_mp: "BAE-1073MP", neve_1084: "BAE-1084", bae_10dcf: "BAE-10DCF", helios_69: "UK-69",
  harrison_32c: "VEQ-HA32C", pultec_eqp: "VEQ-1A", pultec_hlf: "VEQ-HLF", pultec_meq: "VMEQ-5",
  api_550: "VEQ-55A", api_550b: "VEQ-55B", veq56: "VEQ-56", veq_stu_089: "VEQ-STU 089",
  veq_stu_169: "VEQ-STU 169", veq_stu_900: "VEQ-STU 900", neumann_pev: "NEU-PEV", neumann_w492: "NEU-W492",
  neumann_w495: "NEU-W495", u473a: "NEU-473A", tubechild670: "Tubechild 670", lang: "LANG PEQ-2",
  veq_432c: "VEQ-432C", guitar_amp: "Guitar Amp", guitar_cab: "Guitar Cab", memory_brigade: "Memory Cat Brigade",
  instinct: "Instinct", eq: "ClearQ", atuner: "ATuner", autowah: "Auto-Wah", distortion: "Distortion",
  pitch_shifter: "Pitch Shifter", mvchorus: "MV Chorus", multiband: "MultiBand",
  antares_autotune: "Antares Auto-Tune", bbd_126: "BBD-126", vp_440: "VP-440", vp_610: "VP-610",
};

/** The name to show for an effect: Antelope's product name where we know it. */
export function effectName(e: { id: string; name: string }): string {
  return PRODUCT_NAMES[e.id] ?? e.name;
}
