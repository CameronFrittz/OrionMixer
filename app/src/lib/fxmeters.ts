// Per-effect meters. The Orion's free-running meter report holds, from byte 32, one pair of bytes
// per loaded effect: [level, gain reduction]. The backend passes the first 32 of those bytes on
// in every snapshot as `meters_raw` (about twice a second), so the first 16 effects have meters.
//
// Seen on Cameron's Orion (2026-12-02, music and oscillator tests, read-only):
//   order  rack order = AFX channel ascending (0..31), then slot ascending (0..7), counting only
//          slots that hold an effect; pairs past the last effect read 96, 96
//   level  inverted like the other Orion meters: lower = louder, 96 = silence
//   gain reduction  0 = none, larger = more (music through a compressor: 9..36, slammed: ~80)
import type { AfxSlot, Snapshot } from "./api";

/** ASSUMPTION, to calibrate against Antelope's own meters: dB of gain reduction per count of the
 *  Orion's gain-reduction byte. The unit is not known; 0.25 makes a slammed compressor's ~80 read
 *  20 dB. Every gain-reduction needle, bar and number goes through this one factor. */
export const GR_DB_PER_COUNT = 0.25;

/** where the per-effect pairs start in the Orion's meter report */
const FX_METER_BASE = 32;
const SILENT = 96;

export type FxMeter = {
  /** the effect's own output level: dB below full scale, 0 (full) .. 96 (silent) */
  level: number;
  /** gain reduction in dB (GR_DB_PER_COUNT is an assumption), 0 = none */
  gr: number;
};

export const fxMeterKey = (channel: number, slot: number) => `${channel}:${slot}`;

/** (AFX channel, slot) -> that effect's meter, for the effects `meters_raw` covers.
 *  The n-th loaded effect in rack order owns bytes[2n], bytes[2n + 1] counted from report byte 32.
 *  A channel whose chain hasn't been read makes every later position unknown, so the walk stops
 *  there rather than guess. */
export function fxMeters(
  channels: Record<string, AfxSlot[] | null> | undefined,
  raw: Snapshot["meters_raw"],
): Map<string, FxMeter> {
  const out = new Map<string, FxMeter>();
  const bytes = raw?.bytes;
  if (!channels || !bytes || typeof raw?.base !== "number") return out;
  const first = FX_METER_BASE - raw.base; // index of pair 0 in `bytes`
  let n = 0;
  for (let ch = 0; ch < 32; ch++) {
    const chain = channels[String(ch)];
    if (!chain) break;
    for (let slot = 0; slot < chain.length; slot++) {
      if (!chain[slot].type) continue;
      const at = first + 2 * n++;
      if (at < 0) continue;
      if (at + 1 >= bytes.length) return out;
      const level = bytes[at];
      const gr = bytes[at + 1];
      if (typeof level !== "number" || typeof gr !== "number") return out;
      out.set(fxMeterKey(ch, slot), {
        level: Math.max(0, Math.min(SILENT, level)),
        // 96, 96 is what an unused pair reads: no signal, so no gain reduction either
        gr: level >= SILENT && gr >= SILENT ? 0 : Math.max(0, gr) * GR_DB_PER_COUNT,
      });
    }
  }
  return out;
}
