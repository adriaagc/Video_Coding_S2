# S2 Video Coding Lab

This project provides a FastAPI for image and video coding exercises. The S2 API sends FFmpeg and ffprobe jobs to a separate Docker worker.

## Running the project

Run `docker compose up --build -d` from the project folder. Open [S2 Swagger](http://localhost:8001/docs). The Gemini comparison is at [8001/gemini/docs](http://localhost:8001/gemini/docs) and the separate ChatGPT service is at [8002/docs](http://localhost:8002/docs).

## Exercises 1 and 2 — Repository context

We gave an AI coding agent a task to resize Big Buck Bunny with and without `AI_CONTEXT.md`. The version with context followed the existing app and service layout, used the FFmpeg worker and added endpoint tests. The version without context proposed a standalone app that called FFmpeg directly.

We shortened the source video to 30 seconds to reduce processing time and avoid timeouts.

## Exercise 3 — Video chroma subsampling

The endpoint lets us choose 4:4:4, 4:2:2 or 4:2:0 and download the encoded video. The first approach compared all three file sizes in one request and encountered processing errors. We changed it to process one selected mode at a time. Smaller resolutions in the resizing exercise produced smaller files.

## Exercise 4 — Video metadata

The endpoint uses ffprobe to return JSON metadata such as codec, profile, bitrate, frame rate, pixel format and duration. This makes it possible to inspect a video without opening it in an editor.

## Exercise 5 — Multiple audio tracks

The endpoint cuts Big Buck Bunny to 20 seconds and packages the video with three audio tracks in one MP4.

| Audio codec | Channels | Target bitrate |
|---|---|---|
| AAC | Mono | 128 kb/s |
| MP3 | Stereo | 96 kb/s |
| AC3 | Stereo | 192 kb/s |

The response headers include ffprobe stream details. The output had four tracks in total, one video and three audio.

## Exercise 6 — Track inspection

The track endpoint returns the number, type and codec of each stream. The 20-second source had two tracks, H.264 video and AAC audio. The multitrack output had four, H.264, AAC, MP3 and AC3.

## Exercise 7 — Macroblocks and motion vectors

The endpoint exports motion vectors during decoding and uses `codecview=mv=pf+bf+bb` to draw them. It also draws a red 16×16 grid using `drawgrid`. The grid illustrates macroblock boundaries and does not show every actual codec partition.

The filtered video is encoded as H.264. The audio is copied when available.

## Exercise 8 — YUV histogram

The endpoint uses `format=yuv420p,histogram=display_mode=parade:components=7`. The output shows three histograms side by side. Y represents brightness, U the blue difference component and V the red difference component.

## Exercise 9 — GOP Explorer

The endpoint encodes up to 15 seconds with the chosen GOP size `g` and maximum B-frame count `bf`. It uses ffprobe to report frame types, sizes and summary statistics.

Our report compared five settings on 360 frames each.

| Setting | g | bf | I | P | B | Total frame bytes |
|---|---:|---:|---:|---:|---:|---:|
| Intra only | 1 | 0 | 360 | 0 | 0 | 6,213,230 |
| Low latency | 30 | 0 | 14 | 346 | 0 | 1,812,589 |
| Short GOP with B-frames | 30 | 3 | 14 | 126 | 220 | 1,856,463 |
| Long GOP | 250 | 0 | 4 | 356 | 0 | 1,473,958 |
| Standard compression | 250 | 3 | 4 | 125 | 231 | 1,502,493 |

Longer GOPs reduced the total size in these runs. B-frames were smaller on average, but enabling them slightly increased the total at the same CRF in these results. Longer GOPs can make seeking and error recovery harder. B-frames can add buffering and delay.

## Exercise 10 — Prompt battle

We gave the GOP Explorer prompt to Gemini and ChatGPT without the S2 repository context. Both produced standalone FastAPI applications that called FFmpeg directly.

| Aspect | Gemini | ChatGPT |
|---|---|---|
| Placement | Mounted at `/gemini` inside S2 | Separate Compose service on port 8002 |
| FFmpeg setup | Expected tools in the API container | Supplied a Dockerfile that installs the tools |
| Result | HTTP 500 because tools were missing | HTTP 200 with frame statistics |
| Integration into S2 | Needs adaptation to the worker | Needs adaptation to the worker |

The S2 API moved to port 8001 because P2 occupied port 8000. We kept both generated implementations unchanged for comparison. Project context helps an AI follow the existing worker architecture and reduces integration work. The different deployment setups also affected the observed results.
