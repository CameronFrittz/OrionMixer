"""Guided meter finder for the owner's real Orion.

Looks for where the Orion reports an effect's gain reduction, by recording the
device's own status reports while you put a compressor through a few states,
then ranking the bytes that change with compression. Read-only: it only talks
to the running Orion Mixer app's /api/orion/probe endpoints, which send nothing
to the Orion.

    backend\\.venv\\Scripts\\python backend\\tools\\find_meters.py

Before you start (in Orion Mixer and your DAW):
  * load ONE compressor (e.g. FET-A76) on an effect channel that feeds a mixer strip
  * play a steady, loud-ish signal through it (a looped drum or sine) at a
    comfortable monitor level
Results are written to meter-finder-<time>.json in the current folder.
"""
import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8714"
STEPS = [
    ("silence", "Stop the audio (no signal through the compressor)."),
    ("signal_light", "Play the audio with the compressor barely working (threshold high / input low)."),
    ("signal_heavy", "Keep the SAME audio level, but make the compressor squash hard (threshold low / input high)."),
    ("signal_light_2", "Back to barely compressing, same audio level as before."),
    ("bypassed_heavy", "Squash hard again, but BYPASS the compressor (in the Launcher or Orion Mixer)."),
]
SECONDS = 8


def call(path, body=None):
    req = urllib.request.Request(BASE + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def main():
    try:
        st = call("/api/orion/probe")
    except OSError:
        sys.exit("Orion Mixer isn't running (nothing on 127.0.0.1:8714). Open it first.")
    if not st.get("available"):
        sys.exit("The meter finder needs Orion Mixer connected to the real Orion.")
    call("/api/orion/probe/start", {})
    try:
        for name, what in STEPS:
            input(f"\n{what}\nPress Enter when it's set up, then keep still for {SECONDS} seconds... ")
            call("/api/orion/probe/mark", {"name": name})
            for left in range(SECONDS, 0, -1):
                print(f"  recording {name}: {left}s ", end="\r", flush=True)
                time.sleep(1)
            call("/api/orion/probe/mark", {"name": "_between"})
            print(f"  recorded {name}.          ")
    finally:
        call("/api/orion/probe/stop", {})

    pairs = [("signal_light", "signal_heavy"), ("signal_light_2", "signal_heavy"),
             ("bypassed_heavy", "signal_heavy"), ("silence", "signal_light")]
    result = {name: call(f"/api/orion/probe/analyze?a={a}&b={b}&top=30")
              for name, (a, b) in {f"{a}_vs_{b}": (a, b) for a, b in pairs}.items()}
    out = f"meter-finder-{time.strftime('%Y%m%d-%H%M%S')}.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)

    # A gain-reduction byte should separate light from heavy in BOTH comparisons,
    # and go quiet again when the compressor is bypassed.
    print("\nStrongest candidates (light vs heavy compression, same signal):")
    for kind, rep in result["signal_light_vs_signal_heavy"]["reports"].items():
        again = {b["offset"]: b for b in result["signal_light_2_vs_signal_heavy"]["reports"].get(kind, {}).get("bytes", [])}
        byp = {b["offset"]: b for b in result["bypassed_heavy_vs_signal_heavy"]["reports"].get(kind, {}).get("bytes", [])}
        for b in rep["bytes"][:12]:
            mark = ("repeats" if b["offset"] in again else "") + (" + gone when bypassed" if b["offset"] in byp else "")
            print(f"  {kind} byte {b['offset']:3}: light {b['mean_a']:6} heavy {b['mean_b']:6} score {b['score']:6}  {mark}")
    print(f"\nFull results saved to {out}. Send that file to Claude.")


if __name__ == "__main__":
    main()
