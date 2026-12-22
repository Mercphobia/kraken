---
name: video-edit-ffmpeg
description: ffmpeg: cut, concat, captions, overlay, compress
---

# Video editing with ffmpeg

## Inspect and cut

```
ffprobe -v error -show_format -show_streams in.mp4
ffmpeg -ss 00:00:12 -i in.mp4 -t 5 -c copy cut.mp4      # stream copy, keyframe
ffmpeg -ss 12 -i in.mp4 -to 17 -c:v libx264 -crf 18 -af aresample=async=1 cut.mp4
```

## Compose

- Concat same codec: `printf "file '%s'\n" a.mp4 b.mp4 > l.txt; ffmpeg
  -f concat -safe 0 -i l.txt -c copy out.mp4`; mixed sources:
  `-filter_complex "[0:v][1:v]concat=n=2:v=1:a=1[v][a]"`.
- Crop/scale/pad: `-vf "crop=1080:1920:420:0,scale=1080:1920,setsar=1"`;
  vertical from horizontal: `crop=ih*9/16:ih,scale=1080:1920`.
- Overlay (watermark, PiP): `-filter_complex "[0:v][1:v]overlay=W-w-20:20"`
  or `overlay=10:10`; blur bg: `"[0:v]scale=1080:1920:force_original
  _aspect_ratio=increase,boxblur=20:5[bg];[bg][0:v]overlay=(W-w)/2:(H-h)/2"`.
- Text: `drawtext=fontfile=font.ttf:text='Hello':fontsize=48:fontcolor=white:x=40:y=40`;
  burn subtitles: `-vf "subtitles=captions.srt:force_style='FontSize=22'".
- Speed: `setpts=0.5*PTS` video + `atempo=2.0` audio; reverse
  `reverse`; loop `-stream_loop -1`.

## Audio

- Loudness normalize (two-pass): `-af loudnorm=I=-14:TP=-1.5:LRA=11:print
  _json` then apply measured values.
- Mix: `-filter_complex "[0:a][1:a]amix=inputs=2:weights=1 0.2[a]`;
  ducking: `sidechaincompress` with the voice as sidechain.
- Transcribe to SRT: `whisper.cpp` (`./main -m ggml-base -f audio.wav
  -osrt -of captions`).

## Export presets

- H.264 web: `-c:v libx264 -preset slow -crf 20 -pix_fmt yuv420p
  -movflags +faststart -c:a aac -b:a 160k`.
- VP9/AV1: `-c:v libvpx-vp9 -crf 32 -b:v 0`; AV1 `-c:v libsvtav1`.
- GIF: `palettegen` + `paletteuse`; thumbnail sheet:
  `-vf "fps=1,scale=320:-1,tile=5x4"`.
- Hardware: `h264_nvenc` / `hevc_videotoolbox`; same CRF-ish `-cq`.

## Output

The command line, the output file, and ffprobe confirming streams
and duration.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Writes inside the workspace run directly; writes outside it and to engine-
  owned files ask first.
- Done means the Output section above is filled from real command output, not
  summarised.
