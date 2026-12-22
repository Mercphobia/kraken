---
name: ai-video-local
description: Local video gen: ComfyUI, AnimateDiff, Wan, upscale
---

# Local AI video generation

## Setup

- ComfyUI portable or venv: `pip install -r requirements.txt`; start
  `python main.py --listen --port 8188`; manager for custom nodes:
  `ComfyUI-Manager`, `ComfyUI-VideoHelperSuite` (VHS_LoadVideo /
  VHS_VideoCombine), `ComfyUI-GGUF` (quantized models),
  `ComfyUI-KJNodes`, `rgthree`.
- Models: T2V/I2V family -- Wan 2.x (1.3B/14B), HunyuanVideo, LTX-Video
  (fast, 2B), CogVideoX, Mochi; SD1.5 AnimateDiff with motion module
  (`mm_sd_v15_v2`) + `AnimateDiff-Evolved`; SVD for image-to-video.
- VRAM: 8 GB -> LTX 2B/SVD/AnimateDiff at 512-576; 12-16 GB -> Wan 1.3B
  or 14B GGUF Q4; 24 GB -> Wan 14B / HunyuanVideo. Use `--lowvram`,
  FP8/GGUF, tiled VAE decode, and 49-81 frames first.

## Workflow pattern

1. Stills: SDXL/Flux -> pick a first frame and a last frame.
2. I2V: start image + prompt (`motion: ...`, one move) + steps 25-30
   (or 4-8 with a LoRA/distill) + CFG 5-6; seed fixed per shot.
3. Extend: take the last frame as the next start image; or VHS
   `VHS_LoadVideo` + `VHS_VideoCombine` for assembly, `RIFE VFI` node
   to interpolate 16->32 fps.
4. Upscale: latent upscale 1.5-2x then `VAE Decode (Tiled)`; or
   `RealESRGAN`/`4x-UltraSharp` on frames.
5. Lip-sync (local): Wav2Lip / LatentSync on the face crop.

## Batch and QC

- Drive by API: POST `/prompt` with the workflow JSON (export API
  format), poll `/history/<id>`, save outputs per shot folder;
  seed list per shot for variations (3 takes).
- QC: watch for morphing limbs, background churn, identity drift;
  shorter clips are more stable; keep `-v` fps and duration exact.
- OOM: lower res/frames, `--lowvram`, tiled VAE, smaller text encoder
  (t5 fp8/gguf).

## Output

The workflow JSON, output MP4 path, and the prompt/seed table used.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
