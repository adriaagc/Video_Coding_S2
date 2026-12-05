# Practice 1 — Video Coding API

A containerized FastAPI service for image and video coding experiments, including RGB-to-YUV color conversion, FFmpeg-powered resizing, chroma subsampling (`4:4:4`, `4:2:2`, `4:2:0`), a custom mini-JPEG pipeline (DCT, quantization, RLE, Huffman, PSNR), and a JPEG vs. JPEG2000 rate-distortion battle (PSNR & SSIM).

---

## Architecture

The application runs as two Docker Compose services communicating through a shared `media` volume:

- **`api` container (`Dockerfile`):** Python 3.12 + Uvicorn serving the FastAPI routes (`app/`) and core image-processing logic (`services/`).
- **`ffmpeg` container (`ffmpeg-container/Dockerfile`):** Runs `worker.sh`, which polls `/media/jobs/` every `0.1s` for `ready` jobs, executes FFmpeg commands (resizing with `sws_flags`, JPEG/JPEG2000 encoding, PSNR/SSIM), and writes back `done` or `error` markers.
- **CI/CD (`.github/workflows/tests.yml`):** Automatically builds the containers and runs the `pytest` suite with coverage on every push or pull request to `main`/`master`.

```mermaid
flowchart LR
    Client["Client / Swagger UI<br/>(/docs)"]
    CI["CI / Testing<br/>(.github/workflows/tests.yml)<br/>pytest (pytest.ini)<br/>test_endpoints.py, test_first_seminar.py"]

    subgraph Compose["Docker Compose (docker-compose.yml)"]
        subgraph API["api Container (Dockerfile - Python 3.12 / Uvicorn :8000)"]
            App["app/ (FastAPI Layer)<br/>main.py: /health, /color/rgb-to-yuv,<br/>/image/resize, /image/chroma, /jpeg/encode, /battle<br/>schemas.py: Pydantic Models"]
            Services["services/ (Core Logic)<br/>color_translator.py, image_ops.py, jpeg.py,<br/>dct.py, dwt.py, metrics.py, battle.py, constants.py"]
            App <--> Services
        end

        Volume[("Shared Volume (media:/media)<br/>/media/jobs/<br/>(input, args/cmd, ready -> output, done/error)")]

        subgraph FFmpegBox["ffmpeg Container (ffmpeg-container/Dockerfile)"]
            Worker["worker.sh<br/>(polling loop 0.1s)"]
            FFmpeg["FFmpeg CLI<br/>(resize sws_flags, JPEG & JPEG2000 battle, PSNR/SSIM)"]
            Worker --> FFmpeg
        end

        Services -->|"Writes job files & polls"| Volume
        Volume -->|"Reads output PNG / metrics"| Services
        Volume <-->|"Claims ready & writes done/error"| FFmpeg
    end

    Client -->|"HTTP :8000"| App
    CI -->|"docker compose run"| API
```

---

## Project Structure

```text
adriaagc-video_coding_p1/
├── docker-compose.yml          # Orchestrates api + ffmpeg worker + shared volume
├── Dockerfile                  # Python 3.12 API image
├── pytest.ini                  # Pytest configuration
├── requirements.txt            # Python dependencies
├── app/
│   ├── main.py                 # FastAPI endpoints & exception handlers
│   └── schemas.py              # Pydantic request/response models & enums
├── ffmpeg-container/
│   ├── Dockerfile              # FFmpeg worker image
│   └── worker.sh               # Polling loop executing FFmpeg jobs
├── services/
│   ├── battle.py               # JPEG vs. JPEG2000 codec battle
│   ├── color_translator.py     # RGB <-> YUV conversion (BT.601)
│   ├── constants.py            # Shared constants
│   ├── dct.py                  # 8x8 DCT, quantization, RLE & Huffman
│   ├── dwt.py                  # Discrete Wavelet Transform
│   ├── image_ops.py            # Image decode/encode, chroma subsampling, FFmpeg jobs
│   ├── jpeg.py                 # Mini-JPEG pipeline
│   └── metrics.py              # PSNR calculation
├── tests/
│   ├── test_endpoints.py       # API & protocol integration tests
│   └── test_first_seminar.py   # First seminar unit tests
└── .github/workflows/
    └── tests.yml               # GitHub Actions CI pipeline
```

---

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/install/)
- `curl` (pre-installed on macOS, Linux, and Windows 10/11)

---

## How to Run

1. **Clone the repository:**
   ```bash
   git clone https://github.com/adriaagc/Video_Coding_P1.git
   cd Video_Coding_P1
   ```

2. **Build and start the services:**
   ```bash
   docker compose up --build
   ```
   The API will be available at **`http://localhost:8000`**, and the interactive Swagger UI documentation at **`http://localhost:8000/docs`**.

3. **Stop the services when finished:**
   ```bash
   docker compose down
   ```

---

## API Endpoints & `curl` Examples

> **Need a test image?** Run this one-liner first to download a sample image (`sample.jpg`) into your current directory before running the image upload examples:
> ```bash
> curl -sL "https://picsum.photos/256/256.jpg" -o sample.jpg
> ```

### 1. Health Check — `GET /health`
Verifies that the API container is running.

```bash
curl -X GET "http://localhost:8000/health"
```
**Example response:**
```json
{"status":"ok"}
```

---

### 2. RGB to YUV Conversion — `POST /color/rgb-to-yuv`
Converts a single RGB pixel (`0–255`) to BT.601 limited-range YUV.

```bash
curl -X POST "http://localhost:8000/color/rgb-to-yuv" -H "Content-Type: application/json" -d "{\"r\": 255, \"g\": 128, \"b\": 0}"
```

---

### 3. Resize Image (FFmpeg) — `POST /image/resize`
Resizes an uploaded image using the `ffmpeg` worker container and returns a PNG.
- **Query parameters:** `width` (`1–8192`), `height` (`1–8192`), and optional `sws_flag` (`fast_bilinear`, `bilinear`, `bicubic`, `neighbor`, `area`, `bicublin`, `gauss`, `sinc`, `lanczos`, `spline`).

```bash
curl -X POST "http://localhost:8000/image/resize?width=320&height=240&sws_flag=lanczos" -F "file=@sample.jpg" -o resized.png
```
*(Saves the resized image to `resized.png`.)*

---

### 4. Chroma Subsampling — `POST /image/chroma`
Applies chroma subsampling (`4:4:4`, `4:2:2`, or `4:2:0`) to an uploaded image and returns the reconstructed PNG.

```bash
curl -X POST "http://localhost:8000/image/chroma?mode=4:2:0" -F "file=@sample.jpg" -o chroma.png
```
*(Saves the processed image to `chroma.png`.)*

---

### 5. Mini-JPEG Encode — `POST /jpeg/encode`
Runs the custom 8x8 DCT + quantization + RLE + Huffman mini-JPEG pipeline and returns the original size, Huffman-encoded luma size, and PSNR (dB).
- **Query parameter:** `quality` (`1–100`, default `50`).

```bash
curl -X POST "http://localhost:8000/jpeg/encode?quality=50" -F "file=@sample.jpg"
```

---

### 6. Codec Battle (JPEG vs. JPEG2000) — `POST /battle`
Compresses an uploaded image with both JPEG and JPEG2000 to match a target file size (`target_size_kb`) and compares their PSNR and SSIM scores.

```bash
curl -X POST "http://localhost:8000/battle" -F "file=@sample.jpg" -F "target_size_kb=10"
```

---

## Running Tests & Code Coverage

Run the full test suite inside Docker with `pytest-cov`:

```bash
docker compose run --rm api pytest --cov=app --cov=services --cov-report=term-missing
```

Clean up the background `ffmpeg` worker afterward:

```bash
docker compose down
```