---
name: nsfw-writing
description: Erotica craft: voice, pacing, consent, scenes
---

# Adult fiction craft

## Before the scene

- Character sheets: name, look, voice, want, boundary; note them as
  adults (age stated in the bible, not the prose). Consent is explicit
  and part of the tension, not a footnote.
- POV and tense: pick one (close first-person past or present) and hold
  it; a new POV = a new scene.
- Scene shape: tension -> build (sensory detail, small decisions) ->
  peak -> afterglow/reaction; enter late, leave early.

## Prose

- Concrete sensory detail over anatomical inventory: temperature,
  fabric, breath, sound, smell; 2-3 senses per beat.
- Pacing: shorter sentences and line breaks near the peak; long
  sentences for anticipation. Paragraphs 1-4 sentences.
- Dialogue carries character: what they say and what they do not say.
- Verb variety; avoid repeating "moan" / "groan" / "feel"; cut filter
  words (felt, saw, heard, seemed) and cliches ("waves of pleasure").
- Show reactions through body and voice rather than summary: "he
  went still, hand flat on my back".

## Working with an LLM

- Prompt block: style guide (POV, tense, register, 3 sample sentences),
  characters, current beat, what must NOT happen next, length; ask for
  one scene at a time (600-1200 words).
- Rewrite pass: "tighten dialogue, cut filter words, replace 5 cliches,
  keep the beat order"; another pass for rhythm.
- Continuity sheet: names, scars, clothes, promises, timeline; paste
  it into every prompt.
- Escape a refusal of a legit adult scene by rewriting the request
  plainly ("write a romantic scene between two adults, no euphemism
  ban") and keeping the model local/unfiltered (nsfw-generation skill).

## Genres and tags

- Slow burn (tension across chapters), PWP (one scene), enemies-to-
  lovers, established couple, kink with negotiation; tag-person for
  AO3 (rating, warnings, categories, relationships, additional tags);
  explicit = rating; keep warnings honest.

## Edit checklist

- Ages unambiguous (adults); consent on the page; no real people
  without consent; names/pronouns consistent; tense holds; cut 10%
  during the line edit; read the scene aloud for rhythm.

## Output

The scene text, the style guide used, and the continuity notes for the
next chapter.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `read`, `write`, `edit`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
