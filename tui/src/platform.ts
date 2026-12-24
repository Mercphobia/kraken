// Platform detection: three terminal tiers and the Caps they produce.
//
// Detection runs in the order docs/03-platform.md fixes, and every step is
// allowed to fail quietly: a probe that throws is a machine telling the
// truth about itself, not an error to report. The result is injected into
// the renderer as Caps, never read from globals, so rendering can be tested
// on all three tiers without a real terminal.
//
// This module is pure. Gathering the probes from a live process lives in
// terminal.ts, the one file allowed to touch the tty module.

export type Tier = "tty" | "ioctl" | "plain";

export type Caps = {
  tier: Tier;
  width: number;
  height: number;
  // 256 | 16 | 0, the palette sizes themes.ts normalizes to.
  colors: number;
  unicode: boolean;
  isTermux: boolean;
  isAndroid: boolean;
  clipboard: "xclip" | "wl-copy" | "termux" | "none";
  opener: "xdg-open" | "termux-open" | "none";
};

export type Probes = {
  stdinTTY: boolean;
  stdoutTTY: boolean;
  // False when constructing a tty stream threw (ERR_TTY_INIT_FAILED on the
  // measured machine) even though both streams claimed to be terminals.
  ttyInitOk: boolean;
  // `stty size < /dev/tty` output, or null when /dev/tty is absent or stty
  // failed. Rows first: that is the order stty prints.
  sttySize: { rows: number; cols: number } | null;
  // process.stdout.columns/rows when stdout is a terminal. Preferred over
  // sttySize: it needs no /dev/tty open and no stty binary -- on Termux the
  // open can be refused, and an 80x24 guess on a 45-column phone terminal
  // wraps every row into mush.
  streamSize?: { rows: number; cols: number } | null;
  env: Record<string, string | undefined>;
  // process.platform, injected so an Android result can be faked on Linux.
  platform: string;
  commands: { xclip: boolean; wlCopy: boolean; xdgOpen: boolean; termuxApi: boolean };
};

function positiveInt(text: string | undefined): number | null {
  if (text === undefined) return null;
  const value = Number.parseInt(text, 10);
  return Number.isFinite(value) && value > 0 ? value : null;
}

function colorCount(term: string | undefined): number {
  if (term === undefined || term === "" || term === "dumb") return 0;
  return term.includes("256") ? 256 : 16;
}

function localeIsUtf8(env: Record<string, string | undefined>): boolean {
  const locale = env.LC_ALL ?? env.LC_CTYPE ?? env.LANG ?? "";
  const lowered = locale.toLowerCase();
  return lowered.includes("utf-8") || lowered.includes("utf8");
}

export function detectCaps(probes: Probes): Caps {
  const { env } = probes;

  let tier: Tier = "plain";
  if (probes.stdinTTY && probes.stdoutTTY && probes.ttyInitOk) {
    tier = "tty";
  } else if (probes.sttySize !== null) {
    tier = "ioctl";
  }

  // The tty stream's own numbers first, then `stty size`, then the env, then
  // the 80x24 floor (docs/03-platform.md, detection step 3).
  const size = probes.streamSize ?? probes.sttySize;
  const width = size?.cols ?? positiveInt(env.COLUMNS) ?? 80;
  const height = size?.rows ?? positiveInt(env.LINES) ?? 24;

  const isTermux =
    env.TERMUX_VERSION !== undefined || (env.PREFIX ?? "").includes("com.termux");
  const isAndroid = probes.platform === "android";

  let clipboard: Caps["clipboard"] = "none";
  if (isTermux && probes.commands.termuxApi) {
    clipboard = "termux";
  } else if (probes.commands.wlCopy) {
    clipboard = "wl-copy";
  } else if (probes.commands.xclip) {
    clipboard = "xclip";
  }

  let opener: Caps["opener"] = "none";
  if (isTermux) {
    opener = "termux-open";
  } else if (probes.commands.xdgOpen) {
    opener = "xdg-open";
  }

  return {
    tier,
    width,
    height,
    colors: colorCount(env.TERM),
    unicode: localeIsUtf8(env),
    isTermux,
    isAndroid,
    clipboard,
    opener,
  };
}
