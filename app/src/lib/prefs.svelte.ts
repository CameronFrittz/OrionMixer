// App-side preferences that the Orion doesn't store: strip names, which strips
// to show, and where you left off. Kept in the webview's localStorage.

const KEY = "orion-mixer-prefs-v1";

type Prefs = {
  stripNames: Record<number, string>; // strip 1..32 -> custom name
  mixNames: Record<number, string>; // mix 0..3 -> custom name
  pairs: number[]; // left (odd) strip of each stereo pair; the app mirrors the pair's moves
  session: string; // name of the session last saved or recalled
  thisMixOnly: boolean; // input and insert changes apply to the mix on screen alone
  show: "used" | "all"; // hide strips with no input
  view: string;
  mix: number;
  fxChannel: number; // Effects view: the AFX channel (0..31) on screen, -1 = none yet
  fxFolded: string[]; // Effects view: collapsed rack units, by "type:instance" (follows a unit that moves)
  fxEmptyOpen: boolean; // Effects view: the "Empty channels" group is unfolded
};

const defaults: Prefs = { stripNames: {}, mixNames: {}, pairs: [], session: "", thisMixOnly: false, show: "used", view: "mixer", mix: 0, fxChannel: -1, fxFolded: [], fxEmptyOpen: false };

function load(): Prefs {
  try {
    return { ...defaults, ...JSON.parse(localStorage.getItem(KEY) ?? "{}") };
  } catch {
    return { ...defaults };
  }
}

export const prefs = $state<Prefs>(typeof localStorage === "undefined" ? { ...defaults } : load());

export function savePrefs() {
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs));
  } catch { /* private mode or full: preferences just don't persist */ }
}

export function renameStrip(strip: number, name: string) {
  const clean = name.trim().slice(0, 16);
  if (clean) prefs.stripNames[strip] = clean;
  else delete prefs.stripNames[strip];
  savePrefs();
}
