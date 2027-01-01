// Ink painter: the React + Ink renderer main.ts can drive with
// KRAKEN_TUI_RENDERER=ink (Hermes shape: components render, the client
// owns state and input). One Ink root is created and rerendered on every
// state change, so Ink's own diffing owns the terminal output.

import { createElement } from "react";
import { render } from "ink";

import { App, type InkView } from "./app.ts";

export type InkPainter = {
  paint: (view: InkView) => void;
  stop: () => void;
};

const EMPTY_VIEW: InkView = {
  width: 80,
  height: 24,
  lines: [],
  input: "",
  cursor: 0,
};

export function createInkPainter(stdout: NodeJS.WriteStream): InkPainter {
  const instance = render(createElement(App, { view: EMPTY_VIEW }), {
    stdout,
    exitOnCtrlC: false,
    patchConsole: false,
  });
  return {
    paint: (view) => {
      instance.rerender(createElement(App, { view }));
    },
    stop: () => {
      instance.unmount();
    },
  };
}
