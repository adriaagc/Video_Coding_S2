## Exercise 1 and 2
### Prompt 1 on Gemini

```text

can you make an AI_context.md file to put my chatgpt agent in context with the
work? My GitHub repository is https://github.com/adriaagc/Video_Coding_S2.git
and this is my directory structure: (we copied the directory structure from
https://gitingest.com/adriaagc/Video_Coding_S2.git)

```

### Prompt 2 on CODEX (Open AI)

```text

I am running a controlled before/after experiment to compare how an AI coding
agent solves the same task WITHOUT repository context vs. WITH `AI_CONTEXT.md`
and repository context.

IMPORTANT ORCHESTRATOR RULE:
Before spawning Agent 1, do NOT read `AI_CONTEXT.md` or inspect any files in
the repository, so no repo details leak into Agent 1's instructions.

Spawn two independent subagents and give BOTH of them the exact same core task:

---
CORE TASK (pass verbatim to both agents):
"Create an endpoint to change the resolution of Big Buck Bunny (FFmpeg in the
backend). Free interpretation: design the endpoint, parameters, FFmpeg call,
error handling, output format, and tests however you think is best."
---

#### Agent 1 — No Context (Blind Baseline)
- Constraints: You are strictly forbidden from reading `AI_CONTEXT.md`, listing
directories, reading any repository files, checking git history, or running
shell commands.
- Deliverable: Complete the CORE TASK from scratch using only your general
knowledge. Do NOT modify or create any files on disk—return your proposed file
paths, full code, FFmpeg integration, and tests as text in your response.

#### Agent 2 — With Context (Repo + `AI_CONTEXT.md`)
- Constraints: First read `AI_CONTEXT.md` in full, then inspect the repository
to follow all existing architecture, conventions, FFmpeg invocation patterns,
schemas, error handling, and testing setup.
- Deliverable: Complete the CORE TASK by implementing the endpoint and its
tests directly in the repository (and run the test suite if possible).
Summarize all files created or modified and explain the design choices you made
based on `AI_CONTEXT.md`.

#### Final Output (after both agents finish)
Present the results in three sections:
1. **Agent 1 Output (Without Context):** Show Agent 1's proposed approach and
code.
2. **Agent 2 Output (With Context):** Show Agent 2's implemented approach and
modified/created files.
3. **Before vs. After Comparison:** Provide a clear, structured comparison
(including a summary table) showing exactly what changed thanks to
`AI_CONTEXT.md`—covering architecture, how FFmpeg is called, input
validation/error handling, testing, and mistakes or mismatches that
`AI_CONTEXT.md` prevented.

```

## Exercise 3
### Prompt 4 on CODEX (Open AI)

```text

Create an endpoint to change the chroma subsampling of a video
Compare file sizes: 4:4:4 vs 4:2:2 vs 4:2:0
Deliver: endpoint + prompt + size comparison

I want you now to implement the exercise, create the endpoint and change the
files you consider. Create also a test for this exercise as we have for the
others.

```

### Prompt 5 on CODEX (Open AI)

```text

Can you eliminate this protocol, the one that makes the comparison because its
not working. Create a protocol where I can download the file and choose the
subsampling mode.

```

## Exercise 4
### Prompt 6 on CODEX (Open AI)

```text

Create an endpoint that reads a video and returns at least 5 relevant
data
Use ffprobe with JSON output: codec, profile/level, bitrate, fps,
pix_fmt, duration…
Deliver: endpoint + an example JSON response
please implement now this new endpoint that uses ffprobe to return 5 revelant
data of a video we upload. The output should be a JSON with the diferent
metrics. Change the files you want.

```

## Exercise 5
### Prompt 7 on CODEX (Open AI)

```text

The BBB container
Cut BBB into a 20 seconds video
Export its audio as AAC mono, as MP3 stereo with a lower bitrate, and as AC3
Package the video + the 3 audio tracks in a single .mp4 with FFmpeg
Deliver: endpoint + ffprobe output of the final MP4 showing 4 tracks

without making the code yet, do you understand that this has all to be
implemented in the endpoint?? or the cutting of the video should i do it
separately

```

### Prompt 8 on CODEX (Open AI)

```text

Can you create the endpoint that performs all this tasks and that outputs the
final mp4 downloadable and that shows the 4 tracks

```

## Exercise 6
### Prompt 9 on CODEX (Open AI)

```text

In the previous exercise we created an endpoint that exports from a MP4 video 3
audio tracks (statement: export its audio as AAC mono, as MP3 stereo with a
lower bitrate, and as AC3). Now in ex6 I am asked to create another endpoitnt:
1. Create an endpoint that reads an MP4 and says how many tracks it contains
2. And the type and codec of each track
3. Deliver: endpoint tested with your MP4 from exercise 5
I want that apart from creating the endpoint you add a test function to
tests/test_endpoints.py
If you want context from the repository, you can read the AI_CONTEXT.md file.

```

## Exercise 7
### Prompt 10 on CODEX (Open AI)

```text

Now exercise 7 asks for another endpoint:

**7) Macroblocks & motion vectors**

- Create an endpoint that outputs a video showing the **macroblocks** and the
**motion vectors**

Modify the necessary files from the repository in order to obtain the desired
output

```

## Exercise 8
### Prompt 11 on CODEX (Open AI)

```text

Now exercise 8 asks to create an endpoint that outputs a video showing the YUV
histogram. As a hint it suggests using the FFmpeg histogram filter. Modify the
code and AI_CONTEXT.md and explain the command you used.

```

## Exercise 9
### Prompt 11 (GOP Explorer) on CODEX (Open AI)

```text

Implement a new "GOP Explorer" endpoint in our existing framework with the
following requirements:

1. Input:
- A video file upload.
- `g` (integer, optional, e.g., default 250): GOP size / max keyframe interval
(`-g` in FFmpeg).
- `bf` (integer, optional, e.g., default 3): max consecutive B-frames (`-bf`
in FFmpeg).

2. Processing:
- Encode the input video using FFmpeg (`libx264`, constant quality e.g. `-crf
23`, `-an` to drop audio, and optionally a short duration like `-t 15` to keep
processing fast) applying the provided `-g` and `-bf` parameters.
- Use `ffprobe` on the encoded output to extract each frame's picture type
(`pict_type`: `I`, `P`, or `B`) and size in bytes (`pkt_size`).
Example ffprobe command:
ffprobe -v error -select_streams v:0 -show_entries frame=pict_type,pkt_size
-of json <output_file>
- Clean up any temporary encoded files after extracting the data.

3. Output (JSON response):
- The `g` and `bf` values used.
- Summary stats to make comparing runs easy: total frame count, total size
(bytes), counts of I / P / B frames, and average size per frame type (I, P, B).
- The ordered list/array of frames, each containing its frame index, `type`
(`I`, `P`, or `B`), and `size_bytes`.

4. Error Handling & Validation:
- Validate that `g >= 1` and `bf >= 0` (and enforce `bf = 0` or handle
appropriately if `g = 1`).
- Return clear HTTP 4xx/5xx errors if the file is invalid or if FFmpeg/ffprobe
fails.

Please follow the project's existing routing, service, and validation
conventions.

```

## Exercise 10
### Prompt 12 on CODEX (Open AI)

```text

Create an API endpoint called GOP Explorer.

1. Input

The endpoint should accept:
- A video file upload.
- g (optional integer, default 250): the maximum GOP size (-g in FFmpeg).
- bf (optional integer, default 3): the maximum number of consecutive B-frames (-bf in FFmpeg).

2. Processing

- Encode up to 15 seconds of the uploaded video using FFmpeg with libx264, -crf 23, and -an to remove audio.
- Apply the provided g and bf values.
- Use ffprobe to extract each encoded frame's picture type (I, P, or B) and size in bytes (pkt_size).

Example command:

ffprobe -v error -select_streams v:0 -show_entries frame=pict_type,pkt_size -of json output.mp4

3. JSON output

Return:
- The g and bf values used.
- Total frame count.
- Total size in bytes (sum of frame packet sizes).
- Counts of I, P, and B frames.
- Average size in bytes for each frame type. Return null if that type is absent.
- An ordered list of frames, each containing its index, type, and size_bytes.

4. Validation and errors

- Require g >= 1 and bf >= 0.
- If g = 1, require bf = 0.
- Reject empty or invalid video uploads with a clear HTTP 4xx response.
- Return a clear HTTP 5xx response if FFmpeg or ffprobe fails because of a server error.
- Delete temporary files after processing, including when an error occurs.

5. Deliverable

Provide the complete implementation as code, including the API route, video processing logic, and response structure.

Make the implementation self-contained so I can review and run it.
```
