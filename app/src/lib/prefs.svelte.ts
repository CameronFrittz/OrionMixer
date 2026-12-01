// App-side preferences that the Orion doesn't store: strip names, which strips
// to show, and where you left off. Kept in the webview's localStorage.

const KEY = "orion-mixer-prefs-v1";

type Prefs = {
  stripNames: Record<number, string>; // strip 1..32 -> custom name
  show: "used" | "all"; // hide strips with no input
  view: string;
  mix: number;
};

const defaults: Prefs = { stripNames: {}, show: "used", view: "mixer", mix: 0 };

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
