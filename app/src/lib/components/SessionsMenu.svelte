<script lang="ts">
  import { api, type SessionInfo, type RecallResult } from "../api";

  let {
    current,
    disabled = false,
    getUi,
    onrecalled,
    onsaved,
    onerror,
  }: {
    current: string;
    disabled?: boolean;
    /** the app-side part of a session (strip names, mix names, stereo pairs) */
    getUi: () => Record<string, unknown>;
    onrecalled: (result: RecallResult) => void;
    onsaved: (name: string) => void;
    onerror: (e: unknown) => void;
  } = $props();

  let open = $state(false);
  let list = $state<SessionInfo[]>([]);
  let name = $state("");
  let busy = $state(false);
  let result = $state<RecallResult | null>(null);
  let confirmDelete = $state<string | null>(null);

  const when = (t: number) =>
    new Date(t * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const exists = $derived(list.some((s) => s.name.toLowerCase() === name.trim().toLowerCase()));

  async function refresh() {
    try {
      list = (await api.sessions()).sessions;
    } catch (e) {
      onerror(e);
    }
  }
  function toggle() {
    open = !open;
    result = null;
    confirmDelete = null;
    if (open) {
      name = current;
      refresh();
    }
  }
  async function run(job: () => Promise<void>) {
    busy = true;
    try {
      await job();
    } catch (e) {
      onerror(e);
    } finally {
      busy = false;
      refresh();
    }
  }
  const save = () =>
    run(async () => {
      const saved = await api.saveSession(name.trim(), getUi());
      onsaved(saved.name);
    });
  const recall = (n: string) =>
    run(async () => {
      result = await api.recallSession(n, getUi());
      onrecalled(result);
    });
  const remove = (n: string) =>
    run(async () => {
      confirmDelete = null;
      await api.deleteSession(n);
    });
</script>

<div class="sessions">
  <button class="trigger" aria-expanded={open} {disabled} onclick={toggle} title="Save and recall the whole console">
    <span class="label">Session</span>
    <span class="cur">{current || "Unsaved"}</span>
  </button>

  {#if open}
    <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
    <div class="scrim" onclick={() => (open = false)}></div>
    <div class="panel" role="dialog" aria-label="Sessions">
      <form class="save" onsubmit={(e) => (e.preventDefault(), name.trim() && save())}>
        <input placeholder="Session name" maxlength="60" bind:value={name} aria-label="Session name" />
        <button class="primary" disabled={busy || !name.trim()}>{exists ? "Save over" : "Save"}</button>
      </form>

      {#if result}
        <div class="result" role="status">
          <b>Recalled "{result.name}".</b>
          {#each result.notes as n (n)}<p>{n}</p>{/each}
        </div>
      {/if}

      <div class="list">
        {#each list as s (s.name)}
          <div class="row" class:auto={s.auto} class:cur={s.name === current}>
            <div class="meta">
              <span class="nm">{s.auto ? "Undo last recall" : s.name}</span>
              <small>{s.auto ? `your console as it was ${when(s.saved)}` : when(s.saved)}</small>
            </div>
            {#if confirmDelete === s.name}
              <button class="danger" disabled={busy} onclick={() => remove(s.name)}>Delete</button>
              <button onclick={() => (confirmDelete = null)}>Keep</button>
            {:else}
              <button disabled={busy} onclick={() => recall(s.name)}>{s.auto ? "Undo" : "Recall"}</button>
              {#if !s.auto}
                <button class="x" aria-label="Delete {s.name}" title="Delete" onclick={() => (confirmDelete = s.name)}>×</button>
              {/if}
            {/if}
          </div>
        {:else}
          <p class="empty">No sessions yet. Name one above and save your current setup.</p>
        {/each}
      </div>
      <p class="foot">
        A session holds your mixes, routing, preamp settings, reverb and strip names. Recall never turns 48V on and
        doesn't change output levels or the effects loaded in the rack.
      </p>
    </div>
  {/if}
</div>

<style>
  .sessions {
    position: relative;
  }
  .trigger {
    display: flex;
    align-items: baseline;
    gap: 8px;
    height: 30px;
    padding: 0 12px;
    border: 0;
    border-radius: 5px;
    background: #191e24;
    color: var(--ink-1);
    font: 600 15px/1 var(--legend);
    cursor: pointer;
    max-width: 240px;
  }
  .trigger .label {
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--ink-3);
  }
  .trigger .cur {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .trigger[aria-expanded="true"] {
    background: var(--panel-hi);
  }
  .scrim {
    position: fixed;
    inset: 0;
    z-index: 30;
  }
  .panel {
    position: absolute;
    z-index: 31;
    top: 38px;
    right: 0;
    width: 380px;
    white-space: normal;
    padding: 14px;
    border-radius: 10px;
    background: var(--panel);
    box-shadow: 0 16px 50px #000c, inset 0 0 0 1px #ffffff0f;
  }
  .save {
    display: flex;
    gap: 6px;
  }
  input {
    flex: 1;
    min-width: 0;
    height: 30px;
    padding: 0 10px;
    border: 1px solid #2f3740;
    border-radius: 5px;
    background: #12161b;
    color: var(--ink-1);
    font: inherit;
  }
  button {
    height: 28px;
    padding: 0 12px;
    border: 0;
    border-radius: 4px;
    background: var(--panel-hi);
    color: var(--ink-1);
    font: 600 14px/1 var(--legend);
    cursor: pointer;
  }
  .save button {
    height: 30px;
  }
  button.primary {
    background: #e9a23b;
    color: #1a1206;
  }
  button.danger {
    background: #c9463d;
    color: #fff;
  }
  button.x {
    padding: 0 8px;
    background: none;
    color: var(--ink-3);
    font-size: 18px;
  }
  button:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .list {
    margin-top: 12px;
    max-height: 46vh;
    overflow-y: auto;
  }
  .row {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 7px 8px;
    border-radius: 6px;
  }
  .row:hover {
    background: #ffffff08;
  }
  .row.cur .nm {
    color: #e9a23b;
  }
  .row.auto {
    margin-top: 6px;
    border-top: 1px solid #ffffff0d;
    border-radius: 0 0 6px 6px;
  }
  .meta {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .nm {
    font: 600 15px/1.1 var(--legend);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  small,
  .foot,
  .empty {
    font-size: 12px;
    color: var(--ink-3);
  }
  .foot {
    margin: 12px 0 0;
  }
  .result {
    margin-top: 12px;
    padding: 10px 12px;
    border-radius: 6px;
    background: #1d2a22;
    color: #cfe9d8;
    font-size: 13px;
  }
  .result p {
    margin: 4px 0 0;
  }
</style>
