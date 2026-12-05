# AI Infrastructure Review

To make our Docker setup lighter, safer, and cleaner, we reviewed our Dockerfiles and `docker-compose.yml` focusing on image size, running as root, layer caching, secrets, and general container reliability. Below is a summary of the changes we accepted and the suggestions we rejected after testing them.

---

## Accepted Changes

### 1. API `Dockerfile` (and `requirements.txt`)
* **Lighter OpenCV dependency:** We replaced `opencv-python` with `opencv-python-headless` in `requirements.txt`. Because the API never opens GUI windows, this let us remove the `apt-get` step that installed `libgl1` and `libglib2.0-0`, saving a lot of space.
* **Multi-stage build:** We split the `Dockerfile` into three stages (`builder`, `test`, and `runtime`). The `runtime` stage stays lean by leaving out test files, while the `test` stage includes `tests/`, `pytest.ini`, and `first_seminar.py` so `docker compose` and GitHub Actions can run `pytest`.
* **Read-only friendly testing:** In the `test` stage, we set `COVERAGE_FILE="/tmp/.coverage"` and `PYTEST_ADDOPTS="-o cache_dir=/tmp/.pytest_cache"`. This lets `pytest-cov` write its temporary files to `/tmp` while keeping the rest of the container filesystem read-only.
* **Non-root user:** Instead of running the server as `root`, we created a dedicated non-root user (`appuser` with UID/GID `10001`). That way, if an uploaded image ever triggers a bug in a library, the attacker does not get root access inside the container.
* **Cleaner and more reproducible:** We removed old commented-out lines, pinned the base image to `python:3.12-slim-bookworm`, and added a `HEALTHCHECK` that pings `/health`.

### 2. `ffmpeg-container/Dockerfile`
* **Static FFmpeg on Alpine (huge size drop):** Instead of installing `ffmpeg` through `apt-get` or `apk`, we used a multi-stage build that copies only the standalone static `ffmpeg` binary from `mwader/static-ffmpeg:7.1` into `alpine:3.21`. This cut the image size from ~747 MB down to ~110 MB while still including `libopenjpeg` (needed for JPEG 2000 in `/battle`) and `/bin/sh` for `worker.sh`.
* **Matching non-root user:** We created the exact same non-root user (`10001:10001`) and gave it ownership of `/media`. Using the same UID/GID in both containers is important so `api` and `ffmpeg` can both read and write job files in the shared volume without permission errors.

### 3. `docker-compose.yml`
* **Better startup order:** Previously, `depends_on: [ffmpeg]` only waited for the container to start, not for `worker.sh` to actually be running. We added `healthcheck` blocks to both services (checking `/proc` for `worker.sh` and `/health` for the API) and set `condition: service_healthy` so `api` waits until the worker is ready.
* **Localhost-only port:** We changed the port mapping from `"8000:8000"` to `"127.0.0.1:8000:8000"` so the API is only accessible from our own machine instead of everyone on the local Wi-Fi.
* **Container hardening:** We set `read_only: true` on both containers (with `/tmp` mounted as `tmpfs`), dropped all Linux capabilities (`cap_drop: [ALL]`), and enabled `no-new-privileges:true`.
* **Resource limits & restarts:** We added `mem_limit` and `cpus` caps so a huge image upload cannot freeze the host computer, and added `restart: unless-stopped` to the `api` service to match `ffmpeg`.

### 4. `.dockerignore`
* **Faster builds and no leaked secrets:** We added a `.dockerignore` file to exclude `.git`, `.venv`, `__pycache__`, sample images, and sensitive files (like `.env`, `*.pem`, `*.key`) so they never get sent to Docker or accidentally baked into an image.

---

## Rejected Suggestions

### 1. Installing FFmpeg via `apk add ffmpeg` on Alpine
* **Why we rejected it:** Although switching to `alpine:3.21` with `apk add --no-cache ffmpeg` made the image much smaller, Alpine's default FFmpeg package is compiled without `libopenjpeg`. When we tested `POST /battle`, it failed with:
  `Unknown encoder 'libopenjpeg' — Error opening output file out.jp2`.
  We solved this by copying the static binary from `mwader/static-ffmpeg:7.1` into Alpine instead.

### 2. Switching the FFmpeg container to `debian:bookworm-slim` with `apt-get install ffmpeg`
* **Why we rejected it:** To fix the missing `libopenjpeg` encoder, we briefly tried `debian:bookworm-slim`. While it fixed `/battle`, Debian's `ffmpeg` package still pulled in hundreds of MB of desktop, audio, and graphics libraries, making the image **larger** than before (growing from 747 MB to 759 MB). That went against the main goal of reducing image size.

### 3. Using `target: runtime` in `docker-compose.yml` without redirecting `pytest` temp files
* **Why we rejected it:** When we first combined `read_only: true` with `target: runtime`, our GitHub Actions pipeline (`docker compose run --rm api pytest --cov=...`) crashed with:
  `OSError: [Errno 30] Read-only file system: '/code/.coverage'`.
  Pointing `docker-compose.yml` to the `test` stage and redirecting `.coverage` and `.pytest_cache` to `/tmp` fixed CI while keeping the container read-only.

### 4. Replacing the shared `/media` volume and `worker.sh` with Redis + Celery
* **Why we rejected it:** Even though a message queue like Redis with Celery is standard in large production systems, it is overkill for this practice project. Adding a third container and rewriting the worker in Python would make the setup much more complex and heavier to run, while our current shared volume + `worker.sh` approach is simple and already passes all tests reliably.