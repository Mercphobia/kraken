// Picker: a cyclic selector. Ctrl+P cycles it (docs/08-tui.md, keys
// panel), so both directions wrap -- a picker that stops at the end
// would need a second key to get back, and there is none.

export type PickerState = { items: string[]; index: number };

export function createPicker(items: string[]): PickerState {
  return { items: [...items], index: 0 };
}

export function pickerNext(picker: PickerState): PickerState {
  if (picker.items.length === 0) return picker;
  return { ...picker, index: (picker.index + 1) % picker.items.length };
}

export function pickerPrev(picker: PickerState): PickerState {
  if (picker.items.length === 0) return picker;
  return { ...picker, index: (picker.index - 1 + picker.items.length) % picker.items.length };
}

export function pickerCurrent(picker: PickerState): string | null {
  return picker.items[picker.index] ?? null;
}
