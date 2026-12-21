import asyncio
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

app = FastAPI(title="GOP Explorer API")

MAX_DURATION_SECONDS = 15
SUBPROCESS_TIMEOUT_SECONDS = 120
UPLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MB

# --- Response Models ---


class FrameInfo(BaseModel):
    index: int
    type: str
    size_bytes: int


class FrameTypeCounts(BaseModel):
    I: int
    P: int
    B: int


class FrameTypeAverages(BaseModel):
    I: Optional[float]
    P: Optional[float]
    B: Optional[float]


class GopExplorerResponse(BaseModel):
    g: int
    bf: int
    total_frames: int
    total_size_bytes: int
    frame_counts: FrameTypeCounts
    average_size_bytes: FrameTypeAverages
    frames: list[FrameInfo]


# --- Video Processing Helpers ---


def _run_command(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    """Run an external binary with a timeout and capture output."""
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT_SECONDS,
            check=False,
        )
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Required binary not found on server: {cmd[0]}",
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(
            status_code=504,
            detail=f"Processing timed out after {SUBPROCESS_TIMEOUT_SECONDS}s.",
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Server error while invoking {cmd[0]}: {exc}",
        ) from exc


def validate_input_video(input_path: Path) -> None:
    """Verify the uploaded file contains at least one valid video stream."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_type",
        "-of",
        "json",
        str(input_path),
    ]
    result = _run_command(cmd)
    if result.returncode != 0:
        raise HTTPException(
            status_code=400,
            detail="Uploaded file is not a valid or supported video.",
        )

    try:
        probe_data = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=500,
            detail="Failed to parse ffprobe validation output.",
        ) from exc

    streams = probe_data.get("streams", [])
    if not streams:
        raise HTTPException(
            status_code=400,
            detail="Uploaded file does not contain a video stream.",
        )


def encode_video(input_path: Path, output_path: Path, g: int, bf: int) -> None:
    """Encode up to 15 seconds of video with libx264, CRF 23, and no audio."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-t",
        str(MAX_DURATION_SECONDS),
        "-c:v",
        "libx264",
        "-crf",
        "23",
        "-g",
        str(g),
        "-bf",
        str(bf),
        "-an",
        str(output_path),
    ]
    result = _run_command(cmd)
    if result.returncode != 0 or not output_path.exists():
        stderr_snippet = (result.stderr or "").strip().splitlines()[-3:]
        raise HTTPException(
            status_code=500,
            detail=f"FFmpeg encoding failed: {' | '.join(stderr_snippet)}",
        )


def probe_frames(encoded_path: Path) -> list[FrameInfo]:
    """Extract picture type and packet size for every encoded video frame."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "frame=pict_type,pkt_size",
        "-of",
        "json",
        str(encoded_path),
    ]
    result = _run_command(cmd)
    if result.returncode != 0:
        stderr_snippet = (result.stderr or "").strip().splitlines()[-3:]
        raise HTTPException(
            status_code=500,
            detail=f"ffprobe frame extraction failed: {' | '.join(stderr_snippet)}",
        )

    try:
        probe_data = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=500,
            detail="Failed to parse ffprobe frame output.",
        ) from exc

    raw_frames = probe_data.get("frames", [])
    frames: list[FrameInfo] = []

    for idx, frame in enumerate(raw_frames):
        pict_type = frame.get("pict_type")
        pkt_size = frame.get("pkt_size")
        if pict_type is None or pkt_size is None:
            raise HTTPException(
                status_code=500,
                detail=f"Missing pict_type or pkt_size for frame {idx}.",
            )
        try:
            size_bytes = int(pkt_size)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=500,
                detail=f"Invalid pkt_size value for frame {idx}: {pkt_size}",
            ) from exc

        frames.append(FrameInfo(index=idx, type=str(pict_type), size_bytes=size_bytes))

    if not frames:
        raise HTTPException(
            status_code=500,
            detail="Encoded video produced zero frames.",
        )

    return frames


def build_response(g: int, bf: int, frames: list[FrameInfo]) -> GopExplorerResponse:
    """Aggregate frame counts, total size, and per-type average sizes."""
    counts: dict[Literal["I", "P", "B"], int] = {"I": 0, "P": 0, "B": 0}
    totals: dict[Literal["I", "P", "B"], int] = {"I": 0, "P": 0, "B": 0}
    total_size_bytes = 0

    for frame in frames:
        total_size_bytes += frame.size_bytes
        if frame.type in counts:
            frame_type: Literal["I", "P", "B"] = frame.type  # type: ignore[assignment]
            counts[frame_type] += 1
            totals[frame_type] += frame.size_bytes

    averages = {
        ftype: round(totals[ftype] / counts[ftype], 2) if counts[ftype] > 0 else None
        for ftype in ("I", "P", "B")
    }

    return GopExplorerResponse(
        g=g,
        bf=bf,
        total_frames=len(frames),
        total_size_bytes=total_size_bytes,
        frame_counts=FrameTypeCounts(**counts),
        average_size_bytes=FrameTypeAverages(**averages),
        frames=frames,
    )


# --- API Endpoint ---


@app.post("/gop-explorer", response_model=GopExplorerResponse)
async def gop_explorer(
    file: UploadFile = File(..., description="Video file to analyze"),
    g: int = Form(250, description="Maximum GOP size (-g in FFmpeg)"),
    bf: int = Form(3, description="Maximum consecutive B-frames (-bf in FFmpeg)"),
) -> GopExplorerResponse:
    # 1. Validate parameters
    if g < 1:
        raise HTTPException(status_code=422, detail="Parameter 'g' must be >= 1.")
    if bf < 0:
        raise HTTPException(status_code=422, detail="Parameter 'bf' must be >= 0.")
    if g == 1 and bf != 0:
        raise HTTPException(
            status_code=422,
            detail="When 'g' is 1 (all-intra), 'bf' must be 0.",
        )

    # 2. Ensure FFmpeg / ffprobe exist before processing
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise HTTPException(
            status_code=500,
            detail="FFmpeg and ffprobe must be installed on the server.",
        )

    # 3. Process inside a temporary directory (always cleaned up on exit or error)
    with tempfile.TemporaryDirectory(prefix="gop_explorer_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        suffix = Path(file.filename or "upload.bin").suffix or ".bin"
        input_path = tmp_path / f"input{suffix}"
        output_path = tmp_path / "output.mp4"

        # Stream upload to disk and reject empty files
        bytes_written = 0
        try:
            with input_path.open("wb") as buffer:
                while chunk := await file.read(UPLOAD_CHUNK_SIZE):
                    bytes_written += len(chunk)
                    buffer.write(chunk)
        finally:
            await file.close()

        if bytes_written == 0:
            raise HTTPException(
                status_code=400,
                detail="Uploaded file is empty.",
            )

        # Offload blocking subprocess work to a worker thread
        await asyncio.to_thread(validate_input_video, input_path)
        await asyncio.to_thread(encode_video, input_path, output_path, g, bf)
        frames = await asyncio.to_thread(probe_frames, output_path)

        return build_response(g=g, bf=bf, frames=frames)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
