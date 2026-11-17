// Picker: the cyclic selector behind Ctrl+P (docs/08-tui.md, keys panel).

import { test } from "node:test";
import assert from "node:assert/strict";

import { createPicker, pickerNext, pickerPrev, pickerCurrent } from "../src/picker.ts";

test("next and prev walk and wrap around", () => {
  let picker = createPicker(["a", "b", "c"]);
  assert.equal(pickerCurrent(picker), "a");
  picker = pickerNext(picker);
  assert.equal(pickerCurrent(picker), "b");
  picker = pickerNext(pickerNext(picker));
  assert.equal(pickerCurrent(picker), "a"); // wrapped past the end
  picker = pickerPrev(picker);
  assert.equal(pickerCurrent(picker), "c"); // wrapped past the start
});

test("an empty picker has no current item and survives cycling", () => {
  const picker = createPicker([]);
  assert.equal(pickerCurrent(picker), null);
  assert.equal(pickerCurrent(pickerNext(picker)), null);
});
