// Input history on disk: the same drafts across restarts (Hermes keeps
// `.hermes_history`). Pure path/serialise helpers; the caller does the I/O.

export const HISTORY_LIMIT = 500;

export function historyPath(krakenHome: string | undefined, homedir: string): string {
  const home =
    krakenHome !== undefined && krakenHome !== "" ? krakenHome : `${homedir}/.config/kraken`;
  return `${home}/tui-history.json`;
}

export function parseHistory(raw: string): string[] {
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is string => typeof item === "string").slice(-HISTORY_LIMIT);
  } catch {
    return [];
  }
}

export function serializeHistory(history: string[]): string {
  return JSON.stringify(history.slice(-HISTORY_LIMIT));
}
