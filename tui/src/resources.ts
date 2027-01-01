// Loaded resources for the expanded startup help: pi lists the skills,
// plugins and prompt templates it found next to the key hints. The client
// reads the same folders the engine does once at startup; a missing folder
// is an empty list, never an error.

import { existsSync, readdirSync } from "node:fs";
import { join } from "node:path";

export type Resources = { skills: string[]; plugins: string[]; prompts: string[] };

function dirsWith(folder: string, marker: string): string[] {
  try {
    return readdirSync(folder, { withFileTypes: true })
      .filter((entry) => entry.isDirectory() && existsSync(join(folder, entry.name, marker)))
      .map((entry) => entry.name)
      .sort();
  } catch {
    return [];
  }
}

function markdownStems(folder: string): string[] {
  try {
    return readdirSync(folder)
      .filter((name) => name.endsWith(".md"))
      .map((name) => name.slice(0, -".md".length))
      .sort();
  } catch {
    return [];
  }
}

export function readResources(home: string, cwd: string): Resources {
  return {
    skills: dirsWith(join(home, "skills"), "SKILL.md"),
    plugins: dirsWith(join(home, "plugins"), "plugin.json"),
    prompts: markdownStems(join(cwd, ".kraken", "commands")),
  };
}
