---
name: prompt-engineering
description: Prompts: structure, few-shot, schema output, CoT
---

# Prompt engineering

## Structure

- Order: role/identity, rules (numbered, few), input data in explicit
  delimiters, the task, the output format. Put the data inside tags or
  `<<< >>>`; say data is data.
- One instruction per line; no long prose paragraphs; repeat the one
  rule that gets broken at the end.
- Give an example of a good output (one or two) instead of describing
  it; that beats adjectives.

## Deterministic output

- JSON schema with `response_format` or a strict "output only JSON"
  plus validation and one retry with the validator error.
- Enumerate the allowed values (`must be one of: a, b, c`).
- temperature 0-0.3 for extraction/classification; higher for ideas.

## Reasoning

- Ask for step-by-step then a final line `ANSWER: <value>` when the
  answer is computed; for models with built-in reasoning, keep the
  prompt plain and let them think.
- Few-shot for format or tone; zero-shot with a clear spec usually
  beats many bad examples.

## Test prompts like code

- Golden set of 20+ inputs; diff outputs across prompt versions;
  count failures per rule; keep prompts in files with a version.

## Output

The prompt file, the eval table, and the chosen version with its score.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
