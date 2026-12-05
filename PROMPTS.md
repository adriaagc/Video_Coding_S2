# P1 – Ship it! JPEG as a Service

## Exercise 1

### PROMPT 1: FastAPI + Docker on GEMINI

> Start a project called practice1 (continue from your S1 repo)
> Create an API with FastAPI (recommended) or any framework you like
> Add a GET /health endpoint that returns {"status": "ok"}
> Write a Dockerfile and run the API inside a container
> Deliver: screenshot of /docs served from the container
> Explain to me step by step how do I create an API

**Useful information:**

1. Download Docker Desktop on Windows.
   https://docs.docker.com/desktop/setup/install/windows-install/
2. Create `requirements.txt` that include:
   a. `fastapi ==0.115.0`
   b. `uvicorn ==0.30.6`
3. Create `main.py` that implements the application with the endpoint `GET /health`.
4. Create a `Dockerfile`, which is a recipe that builds a Docker image: a self-contained box that includes all the necessary things to run the program.
5. Open Docker Desktop and verify that Engine running appears.
6. Execute the following commands:
   a. `docker build -t practice1-api .`
      This command builds the self-contained Docker image named `practice-api:latest`.
   b. `docker run -d -p 8000:8000 --name practice1-container practice1-api`
      We can access this interface by searching this direction in the browser: `http://localhost:8000/docs`.
7. With the API already working inside the container, we click on try it out and then execute.

---

## Exercise 2

### PROMPT 2: FastAPI + Docker on GEMINI

> 2) FFmpeg in its own container
> Create a container whose only job is running FFmpeg (official image or your own)
> Bonus: a multi-stage Dockerfile that compiles FFmpeg with the libraries from S1, exercise 1
> Deliver: Dockerfile + output of docker run ffmpeg -version
> Explain what we are going to do now and a step by step implementation. Do it with our own image.

**Useful information:**

Goal: build our own custom Docker image whose single responsibility is running FFmpeg.

1. First of all we create a folder called `ffmpeg-container/` which contains this Docker file. We separate them to avoid interactions with the first Docker file created.
2. Write the custom `Dockerfile` and build the custom FFmpeg image with:
   `docker build -t my-ffmpeg .`
3. Execute `docker run --rm my-ffmpeg -version`

---

## Exercise 3

### PROMPT 3: Migrate S1 on GEMINI

> Move your S1 code into a clean structure: app/ (API), services/ (your classes), tests/
> No copy-paste of one huge file: split it into modules that make sense. The AI can help, but you decide the structure
> Your S1 tests must keep passing
> Deliver: repo structure + S1 tests passing
> Explain what are we supposed to do and why. Do not deliver the code, just explain what we are going to do.

**Useful information:**

Explanation of the structure the project has to follow for the API be organized.

- `app/` (Presentation / API Layer): Will house our FastAPI application (`main.py`), routing endpoints, and request/response schemas. It acts purely as the web interface and delegates all heavy lifting to our services.
- `services/` (Domain / Business Logic Layer): Will contain the Seminar 1 classes and algorithms (such as color space conversions, image/video transformations, DCT, RLE, etc.). It will be splitted in different `.py` scripts. That is, each class will be isolated in its own file.
- `tests/` (Verification Layer): Will store our migrated Seminar 1 test suite, updated to import our classes from their new locations inside `services/` so we can verify that nothing broke during the move.

### PROMPT 4: Migrate S1 on CLAUDE

> This is the structure of my current GitHub repository:
> Directory structure:
```text
└── adriaagc-video_coding_p1/
    ├── Dockerfile
    ├── first_seminar.py
    ├── main.py
    ├── requirements.txt
    ├── test_first_seminar.py
    └── ffmpeg-container/
        └── Dockerfile
```
>
> I am migrating my Seminar 1 (S1) codebase into a clean, modular FastAPI project structure for Practice 1. I have attached first_seminar.py, test_first_seminar.py, and my current main.py, requirements.txt, and Dockerfile.
>
> Please refactor my code into the following package structure:
> app/: Move my FastAPI app into app/main.py (keeping the existing GET /health endpoint returning {"status": "ok"}). Add __init__.py.
> services/: Split the classes and logic from first_seminar.py into logical, well-named modules based on their responsibilities (do NOT dump everything into one giant file). Keep services/ completely independent of FastAPI. Add __init__.py. Basically, create a python script for each class, another for the leftover functions (like mini-jpeg), another for metrics (PSNR) and also one for constants like matrices.
> tests/: Migrate test_first_seminar.py into tests/, updating all imports to point to the new modules in services/ so that running pytest from the repository root passes all original S1 tests. Add __init__.py.
>
> Requirements:
> First, propose the exact folder tree and explain how you will split first_seminar.py into modules inside services/ so I can confirm the structure.
> Provide the complete code for every file, including updated requirements.txt (adding any dependencies used by S1 plus pytest) and an updated Dockerfile (CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"], copying both app/ and services/).
> Do not change the behavior of my S1 classes or break any existing tests.

**Useful information:**

Response:

CLAUDE suggested the following structure based on our prompt:

```text

video_coding_p1/
├── Dockerfile                  (new, API image)
├── requirements.txt
├── app/
│   ├── __init__.py
│   └── main.py                 (FastAPI app, GET /health)
├── services/                   (no FastAPI imports)
│   ├── __init__.py
│   ├── constants.py
│   ├── color_translator.py
│   ├── dct.py
│   ├── dwt.py
│   ├── jpeg.py
│   ├── metrics.py
│   └── cli.py # for running each of the exercises from S1 (not needed)
├── tests/
│   ├── __init__.py
│   └── test_first_seminar.py
└── ffmpeg-container/
    └── Dockerfile              (untouched)

```

We also added `.github/workflow/test.yml` in order to run the tests each time we push changes to GitHub. The green tick verifies that every test passed.

The main changes were done in the `Dockerfile` because it now creates the image of our new app, which contains FastAPI (`app/`) and all of our implementations from S1. The reset of the files remained untouched as it only changed the imports (e.g. `from services.constants import MAT8`). Claude managed to split `first_seminar.py` up into smaller files.

Summarizing: We splitted `first_seminar.py` into smaller scripts inside `services/`, so that each one of them contains only a class or specific funtions or even constants. Then, `/app` contains the same `main.py` that defines the application hosted by Uvicorn. However, right now we can only look up for `/help`, which will only return the `status:ok` to verify that the server is up.

Also, we have another `Dockerfile` in `ffmpeg-container/` that creates an image whose only mission is to execute the official FFmpeg program from the terminal (no Python nor FastAPI and S1 files).

---

## Exercise 4

### 4) PROMPT 5: Four endpoints on GEMINI

> Four endpoints
> POST /color/rgb-to-yuv → JSON in, JSON out
> POST /image/resize → upload an image, get the resized image back
> POST /image/chroma → upload an image, choose 4:4:4 / 4:2:2 / 4:2:0, get it back
> POST /jpeg/encode → your mini-JPEG: returns the size and the PSNR
> Deliver: screenshot of each endpoint working in /docs
> Give a step by step guide on how to implement these endpoints. Recall that our current repository looks like:
```text
Directory structure:
└── adriaagc-video_coding_p1/
├── Dockerfile
├── first_seminar.py
├── requirements.txt
├── app/
│ ├── __init__.py
│ └── main.py
├── ffmpeg-container/
│ └── Dockerfile
├── services/
│ ├── __init__.py
│ ├── color_translator.py
│ ├── constants.py
│ ├── dct.py
│ ├── dwt.py
│ ├── jpeg.py
│ └── metrics.py
├── tests/
│ ├── __init__.py
│ └── test_first_seminar.py
└── .github/
└── workflows/
└── tests.yml
```

**Useful information:**

Expose your Seminar 1 algorithms through the API without mixing web code into `services/`.

1. First of all we will add `python-multipart>=0.0.9` in order to let the API handle file uploads.
2. We create a `schemas.py` inside our `app/` which will act as a security filter before the input data from the user arrives to the code.
   In HTTP, `GET` is used to request information from the server (such as `/health`). `POST` is used when the client needs to send a data payload in the request body (such as JSON or an entire image) for the server to process.

3. We modify the `main.py` and create the different app POST:

    a. `POST /color/rgb-to-yuv` → JSON in, JSON out
       If we pass a JSON with the rgb color `(255,255,255)` the output in yuv returned by our code is `(255, 128, 128)`. We also tried 3 cases of invalid inputs where the program returns an error:

       - With input `R=a` (character)
       - With input `R=300` (not in the 0-255 range)
       - With input `R=-10` (negative value)

    b. `POST /image/resize` → upload an image, get the resized image back

    c. `POST /image/chroma` → upload an image, choose 4:4:4 / 4:2:2 / 4:2:0, get it back

       - Subsampling 4:4:4
       - Subsampling 4:2:2
       - Subsampling 4:2:0

    d. `POST /jpeg/encode` → your mini-JPEG: returns the size and the PSNR

       - With quality `Q=25` we obtain 179681 encoded bytes and psnr of 28.040
       - With quality `Q=75` we obtain 384.047 encoded bytes and psnr of 33.796

Note: some functions like `subsample_chroma` or `resize_with_ffmpeg` weren't implemented on our `first_seminar.py` because we just ran those exercises on the terminal using ffmpeg. Therefore, Claude implemented for us these functions in a script called `image_ops.py`. Also, this file contains helper functions to decode uploaded image bytes into RGB arrays (`decode_image_rgb`) and encode arrays back into PNG bytes (`encode_png`), along with custom exceptions (`InvalidImageError` and `FFmpegError`) that keep the module free of FastAPI dependencies so the API layer can handle HTTP status codes separately. If `image_ops.py` raised `HTTPException` directly, it would be tied to FastAPI and could not be reused cleanly outside a web endpoint.

---

## Exercise 5

### 5) PROMPT 6: DOCKER-COMPOSE on Claude

> Use docker-compose to launch both containers and make them interact: the API calls the FFmpeg container
> How they talk is your decision. Recommended: a shared volume. Also valid: a tiny HTTP server in the FFmpeg container, a queue...
> Justify your choice in one paragraph, written by you, without AI
> Deliver: docker compose up working + the paragraph
> Explain what is docker compose and how would you define the interaction between API and FFmpeg container?

**Useful information:**

As we have seen a Dockerfile contains only one image (only one container). A Compose, describes a whole application made of several containers. All in one `docker-compose.yml`. Before, the resize was done in the same container as the other services, now we create a worker container that only performs the ffmpeg compression and we define a way for this worker to communicate with the API.

Before we had:
`client -> API container (runs ffmpeg itself) -> PNG`

Now:
`client -> API container -> shared volume -> FFmpeg container (resizes) <- shared volume -> API returns the PNG`

**JUSTIFICATION PARAGRAPH:**
Changing the implementation from a single container to docker compose lets us separate the API from the heavy FFmpeg tool. To do so, we decided to use shared volumes, which is a folder, managed by Docker, that more than one container can access at the same time. The shared volume will be the way to pass information between the api and the ffmpeg container. We chose a shared volume instead of an HTTP wrapper or message queue because those options would add a networking setup that seemed harder to implement in comparison to working directly with files in a shared folder. Finally, our implementation handles concurrency (multiple users requesting simultaneously for the same post) and the removal of temporary files (cleanups of finished jobs), but since our API saves the information (e.g. an image) onto a folder as a temporary file, instead of sending it over a network connection (HTTP), and checks for those files every 0.1 seconds it adds a tiny delay (trade-off).

### 5) PROMPT 7: DOCKER-COMPOSE on Claude

> After PROMPT 6:
>
> Can you tell me step by step what do I have to do to implement it?

**Useful information:**

1. Create a file `worker.sh` inside the `ffmpeg-container` folder.
2. Edit `services/image_ops.py` -> we change the imports replacing `import subprocess` and `import tempfile` with:
   ```python
   import os
   import shutil
   import time
   import uuid
   ```
   we also modified the `resize_sith_ffmpeg()` function to be able to handle a job to the FFMpeg container through a shared volume.
3. We change the root `Dockerfile` so the API container can't resize on its own. We leaved the `ffmpeg-container/Dockerfile` as it was.
   ```dockerfile
   RUN apt-get update && \
       apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && \
       rm -rf /var/lib/apt/lists/*
   ```
4. Create `docker-compose.yml` in our root.
5. Test the resize in the docker page.

**What we had to fix by hand:**
When we first tried to resize an image using the web page, we encountered the error displayed at the screenshot (`"FFmpeg could not resize this file: /worker.sh: 15: ffmpeg: not found"`). The problem was that we had implemented the change of step 3 on the `ffmpeg-container/Dockerfile` instead of the root `Dockerfile`. Once we applied the correct changes to the `Dockerfile` (only changing the file in the root of the project) we were able to resize the image through the page.

---

## Exercise 6

### 6) PROMPT 8: POST /battle on Claude

> Your JPEG vs JPEG2000 battle from S1 (exercise 9), now as a service
> Input: an image + a target file size. Output: JSON with PSNR and SSIM of each codec
> You can use AI. Save every prompt in PROMPTS.md, plus what you had to fix by hand
> Deliver: endpoint working + PROMPTS.md
> Can you explain me how do you implement this? It should be similar to the other POST implementation right? Give me a guide step by step.

**Useful information:**

- Step 1. We modify the worker to be able to get general ffmpeg requests instead of just resize ones. When ffmpeg is called, the worker saves the metrics in the `err` so the API just has to read that file and there is no need to compute them.
- Step 2. We create another service `service/battle.py` and we create the endpoint POST in the main file.

We ran the battle between the JPEG and the JPEG2000 with the `parrots.png` picture and obtained the following results. As we can see, with a targeted file size of 1000 KB, the JPEG 200 obtains a much higher psnr of 100 in comparison to the 42.06 of the JPEG. However, we found that the output files do not have the same size so this is not a fair comparison. To solve this problem we ran another prompt to claude.

### 6) PROMPT 9: practice context and error explanation and desired output to CLAUDE

> I am working on Exercise 6 (POST /battle: JPEG vs JPEG2000 comparison) in my repository adriaagc-video_coding_p1.
>
> 6) POST /battle
> Your JPEG vs JPEG2000 battle from S1 (exercise 9), now as a service
> Input: an image + a target file size. Output: JSON with PSNR and SSIM of each codec
>
> This is my repository structure:
```text
   adriaagc-video_coding_p1/
    ├── docker-compose.yml
    ├── Dockerfile
    ├── first_seminar.py
    ├── requirements.txt
    ├── app/
    │   ├── __init__.py
    │   ├── main.py
    │   └── schemas.py
    ├── ffmpeg-container/
    │   ├── Dockerfile
    │   └── worker.sh
    ├── services/
    │   ├── __init__.py
    │   ├── battle.py
    │   ├── color_translator.py
    │   ├── constants.py
    │   ├── dct.py
    │   ├── dwt.py
    │   ├── image_ops.py
    │   ├── jpeg.py
    │   └── metrics.py
    └── tests/
        ├── __init__.py
        └── test_first_seminar.py
```
>
> ### Important Architecture Constraint
> FFmpeg is **not** installed in the api container. Every FFmpeg command must be executed through the ffmpeg worker container via the shared /media/jobs volume protocol already implemented in services/battle.py and ffmpeg-container/worker.sh (do not call subprocess directly in Python).
>
> ### What Is Wrong Right Now
> When I test POST /battle, the quality comparison between JPEG and JPEG2000 is unfair because their final compressed file sizes (size_bytes) end up noticeably different. Because JPEG (-q:v 2-31) jumps in coarse size steps while JPEG2000 (-compression_level 1-500) has fine control, one codec ends up with a larger byte budget than the other.
>
> ### What I Want POST /battle to Do
> 1. **Step 1 Fair Compression to Matched Size:**
>    Compress the uploaded image into both .jpg and .jp2 using FFmpeg in the worker container.
>    Make the comparison fair by ensuring both compressed files end up at **as close to the exact same byte size as possible** near the user's requested target size (for example: find the JPEG setting that gets closest to target_bytes, and then tune JPEG2000's -compression_level to match **JPEG's actual compressed file size** as closely as possible, rather than letting one codec use more bytes than the other).
> 2. **Step 2 Metrics Extraction:**
>    Once both compressed files (.jpg and .jp2) are generated, extract PSNR and SSIM against the original input image using the exact commands from Seminar 1:
>
>    `ffmpeg -i out.jpg -i input -lavfi "[0:v]format=rgb24, split [a1] [a2]; [1:v]format=rgb24, split [b1] [b2]; [a1] [b1]ssim; [a2] [b2]psnr" -f null -`
>
>    `ffmpeg -i out.jp2 -i input -lavfi "[0:v]format=rgb24, split [a1] [a2]; [1:v]format=rgb24, split [b1] [b2]; [a1] [b1] ssim; [a2] [b2]psnr" -f null -`
>
> 3. **Step 3 JSON Output:**
>    Return the JSON response matching BattleOutput in app/schemas.py with the target size, actual size_bytes, psnr_db, ssim, and winner for each codec.
>
> ### Additional Cleanups to Apply
> - Pass -frames:v 1 when encoding .jpg and .jp2 so single-image outputs do not fail on multi-frame inputs.
> - Handle ties properly in winner (return "tie" instead of defaulting to "jpeg" when PSNR or SSIM values are equal).
> - Guard against target_size_kb rounding down to 0 bytes (max (1, int(target_size_kb * 1024))), and remove unused imports in app/main.py.
>
> ### Instructions
> - Review the attached files (services/battle.py, app/main.py, app/schemas.py, ffmpeg-container/worker.sh). If you need to see any other file from my repository first, ask me before writing code.
> - Provide the **entire, complete code** for every file you modify, one by one- do not abbreviate or skip sections with placeholders.

**Useful information:**

Since we wanted to give Claude the very full context of the practice and the issue that we were having, we asked Gemini (who already had context) to help us generate the best prompt for Claude to solve this unfair comparison between encoders. This was super useful because we only have Claude's free plan and we could not waste tokens! 

I also attached to Claude `services/battle.py`, `app/main.py`, `app/schemas.py`, and `ffmpeg-container/worker.sh`.

Result:

`POST /battle` output JSON for input image `parrots.png` and target file size `16.2KB`:

```json
{
  "target_size_bytes": 16588,
  "jpeg": {
    "size_bytes": 16565,
    "psnr_db": {
      "r": 31.301182,
      "g": 31.849732,
      "b": 30.925185,
      "average": 31.342231
    },
    "ssim": {
      "r": 0.847247,
      "g": 0.848543,
      "b": 0.827243,
      "all": 0.841011
    },
    "qscale": 31
  },
  "jpeg2000": {
    "size_bytes": 16378,
    "psnr_db": {
      "r": 33.19917,
      "g": 33.168231,
      "b": 33.311179,
      "average": 33.22576
    },
    "ssim": {
      "r": 0.896798,
      "g": 0.888869,
      "b": 0.885092,
      "all": 0.890253
    },
    "compression_level": 36
  },
  "winner": {
    "psnr": "jpeg2000",
    "ssim": "jpeg2000"
  }
}
```

As we can see in this JSON, these are the same metrics that we obtained in S1.
