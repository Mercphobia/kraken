---
name: nsfw-generation
description: Adult image/video: local models, prompts, ComfyUI
---

# NSFW generation (local, adults only)

All subjects are adults (18+); every character is fictional or a
consenting adult; never a real person's likeness without their consent.
Run local when the work must not pass a hosted moderation filter.

## Text models (uncensored)

- Local runtime: Ollama or vLLM serving an uncensored/abliterated
  instruct model (e.g. a Llama/Qwen/Mistral finetune with the refusals
  removed); `ollama pull <tag>`, `ollama serve`; OpenAI-compatible at
  `:11434/v1`.
- System prompt: persona + what you want + the format; the style
  instructions from nsfw-writing go in the prompt; temperature 0.7-0.9
  for prose, 0.3 for extraction.

## Image models

- Checkpoints: SDXL finetunes (Pony / Illustrious family for tag style;
  "realism" finetunes for photo look) or Flux + a style/character LoRA;
  ComfyUI `CheckpointLoaderSimple` -> `CLIPTextEncode` -> `KSampler`
  -> `VAEDecode` -> `SaveImage` (+ `4x-UltraSharp` upscale, `ADetailer`
  face/hand fix).
- Tag-style prompt order: `score_9, score_8_up, score_7_up, source_anime,
  1girl/1boy, solo, <character>, <body>, <clothing or nsfw tag>, <pose>,
  <setting>, <lighting>, <camera>` + `rating_questionable` or
  `rating_explicit`; natural-language prompt for Flux/SDXL "realistic"
  checkpoints.
- Negative: `worst quality, low quality, bad anatomy, extra digits,
  fewer digits, bad hands, text, watermark, jpeg artifacts`; SDXL
  portrait 832x1216, steps 25-30, CFG 5-7, sampler Euler a, hires
  fix 1.5x denoise 0.4.
- Control: img2img denoise 0.4-0.6 for variations; inpaint mask for
  one region; ControlNet openpose/depth for pose; IPAdapter(faceid)
  for a consistent original character; LoRA weight 0.6-0.9.
- Character LoRA: 20-50 captioned images, `kohya_ss`, rank/dim 16-32,
  lr 1e-4, 10-20 epochs; dataset captions in tag style.

## Video

- Wan/LTX image-to-video from the approved still; SVD for subtle
  motion; AnimateDiff pose LoRA for dance-style loops; RIFE to 30 fps;
  keep clips 3-5 s, extend from the last frame.

## Private by default

- Local only; strip metadata (`exiftool -all= -overwrite_original`),
  no EXIF, no uploads to services with logs.
- Keep a `banned.json` of your own hard limits (ages, real persons) and
  check prompts against it before a batch; a shared folder only for
  people you trust.

## Output

Prompt/seed table, chosen takes, final files with metadata stripped.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
