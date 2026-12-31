// Inline shell interpolation: `{!cmd}` runs before the prompt leaves the
// client, the same shape Hermes uses. Pure apart from the injected runner,
// so the expansion is testable without a shell and without the engine.

export type ShellRunner = (command: string) => string;

export function hasInterpolation(text: string): boolean {
  return /\{![^{}]+\}/.test(text);
}

export function interpolateShell(text: string, run: ShellRunner): string {
  return text.replace(/\{!([^{}]+)\}/g, (_match, command: string) => {
    const output = run(command.trim());
    return output.replace(/\r\n/g, "\n").replace(/\n$/, "");
  });
}
