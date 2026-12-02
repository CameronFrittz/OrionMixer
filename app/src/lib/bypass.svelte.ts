// Experimental effect bypass (backend afx_bypass.py): what this session has read from the Orion.
// Nothing here is polled: a state is only known after the user read it or changed it, and it is
// forgotten when that copy of the effect leaves the rack (a newly loaded effect starts active).
import type { AfxState, EffectBypass } from "./api";

/** "type:instance" (a copy of an effect, unique on the Orion) -> true = active, false = bypassed */
export const bypass = $state<Record<string, boolean>>({});

export const copyKey = (type: number, instance: number) => `${type}:${instance}`;

export function activeOf(type: number, instance: number): boolean | undefined {
  return bypass[copyKey(type, instance)];
}

export function remember(type: number, instance: number, active: boolean | null | undefined) {
  if (typeof active === "boolean") bypass[copyKey(type, instance)] = active;
}

/** a verified change; a linked partner (same slot, same effect) got the same state */
export function rememberChange(r: EffectBypass, rack: AfxState | null) {
  remember(r.type_id, r.instance, r.active);
  if (r.partner_channel !== null) {
    const p = rack?.channels?.[String(r.partner_channel)]?.[r.slot];
    if (p && p.type === r.type_id) remember(p.type, p.instance, r.active);
  }
}

/** drop states of copies no longer in the rack */
export function forgetMissing(rack: AfxState | null) {
  if (!rack?.channels) return;
  const present = new Set<string>();
  for (const chain of Object.values(rack.channels)) {
    if (!chain) return; // a channel not read yet: keep everything
    for (const s of chain) if (s.type) present.add(copyKey(s.type, s.instance));
  }
  for (const k of Object.keys(bypass)) if (!present.has(k)) delete bypass[k];
}
