---
name: video-generation
description: AI video: script, shots, image-to-video, lip-sync
---

# AI video generation

## Pipeline

idea -> script -> shot list -> reference stills -> image-to-video (or
text-to-video) -> voice/lip-sync -> music/SFX -> edit -> upscale ->
captions -> export.

## Shot list

- One shot = one camera framing + one action + one duration (3-5 s
  for most models). Write: `[shot] subject, action, camera move,
  lens, lighting, style, duration`.
- Camera vocabulary: dolly in/out, pan left/right, orbit, crane up,
  handheld, static tripod; lens: 24 mm wide, 35 mm standard, 50 mm
  portrait, 85 mm close-up.
- Lighting: golden hour, softbox, neon rim, overcast; style: film
  stock, anime, 3D render, documentary.
- Keep a character sheet (3-5 stills of the same person/clothes) and
  reuse the same model + seed per character for consistency.

## Generate

- Image models for stills (Flux, SDXL, Midjourney), then image-to-video
  for control: Runway Gen-4, Kling, Veo, Hailuo, Pika, Luma. Text-to-video
  only when a still cannot express the shot.
- One motion per prompt; negative: `morphing, extra fingers, warped
  face, text, watermark, cuts` (model-specific).
- Accept: generate 2-3 takes per shot, pick by (a) faces clean, (b)
  motion matches, (c) no background warp; keep seed notes.

## Audio and dialogue

- Voice: TTS first (ElevenLabs/OpenAI voice) -> lip-sync (Act-One,
  Sync, Kling lip-sync, LatentSync local); write dialogue per shot.
- Music: Suno/Udio (instrumental) or a licensed track; SFX layer;
  duck music -18 dB under voice; loudnorm to -14 LUFS.

## Edit and export

- Assemble in ffmpeg or an NLE: cuts on action, J/L cuts for dialogue,
  match color across shots (LUT), 24 fps cinematic, 1080p+ (upscale
  Topaz if needed), 16:9 or 9:16 master; burn or sidecar captions.

## Output

Final MP4 (codec, resolution, duration), shot list matched, and a note
of which shots needed retries.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Tools this skill names: `write`, `edit`, `list`.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
