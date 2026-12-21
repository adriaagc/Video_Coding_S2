"""GOP Explorer API.

Run with:
    uvicorn main:app --host 0.0.0.0 --port 8000

The host must provide both FFmpeg and ffprobe (or configure FFMPEG_BIN and
FFPROBE_BIN). See README.md for Docker-based usage.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from pydantic import BaseModel


logger = logging.getLogger("gop_explorer")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

FFMPEG_BIN = os.getenv("FFMPEG_BIN", "ffmpeg")
FFPROBE_BIN = os.getenv("FFPROBE_BIN", "ffprobe")
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(500 * 1024 * 1024)))
PROCESS_TIMEOUT_SECONDS = int(os.getenv("PROCESS_TIMEOUT_SECONDS", "180"))
CHUNK_SIZE = 1024 * 1024
MAX_ENCODE_SECONDS = 15
FRAME_TYPES = ("I", "P", "B")

app = FastAPI(
    title="GOP Explorer",
    version="1.0.0",
    description=(
        "Upload a video and inspect the frame types and encoded packet sizes "
        "for an H.264 encode of up to 15 seconds."
    ),
)


class FrameInfo(BaseModel):
    index: int
    type: Literal["I", "P", "B"]
    size_bytes: int


class GOPExplorerResponse(BaseModel):
    g: int
    bf: int
    total_frames: int
    total_size_bytes: int
    frame_type_counts: dict[str, int]
    average_size_bytes: dict[str, float | None]
    frames: list[FrameInfo]


class InvalidVideoError(Exception):
    """The uploaded file is empty, unsupported, or cannot be decoded."""


class MediaToolUnavailableError(Exception):
    """FFmpeg/ffprobe is missing or cannot be executed by the server."""


class MediaToolTimeoutError(Exception):
    """A media-processing command exceeded the configured time limit."""


class MediaPipelineError(Exception):
    """A server-side encode or inspection step failed."""


def run_media_command(
    command: list[str],
    *,
    timeout: int,
    invalid_input_is_client_error: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run FFmpeg/ffprobe and translate operating-system failures."""
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaToolTimeoutError from exc
    except (FileNotFoundError, PermissionError) as exc:
        raise MediaToolUnavailableError from exc
    except OSError as exc:
        raise MediaToolUnavailableError from exc

    if result.returncode != 0:
        # During input validation a non-zero exit means the submitted media
        # could not be parsed/decoded. Failures after validation are server
        # pipeline failures and should be reported as 5xx responses.
        if invalid_input_is_client_error:
            raise InvalidVideoError
        diagnostic = (result.stderr or "").strip()
        raise MediaPipelineError(diagnostic[-4000:])

    return result


def save_upload_to_path(upload: UploadFile, destination: Path) -> int:
    """Copy the upload to disk with a bounded size; return bytes written."""
    total_bytes = 0
    with destination.open("wb") as output:
        while True:
            chunk = upload.file.read(CHUNK_SIZE)
            if not chunk:
                break

            total_bytes += len(chunk)
            if total_bytes > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Video upload exceeds the {MAX_UPLOAD_BYTES}-byte limit.",
                )
            output.write(chunk)

    if total_bytes == 0:
        raise HTTPException(status_code=400, detail="The uploaded video file is empty.")

    return total_bytes


def validate_video_input(input_path: Path) -> None:
    """Check that the file has a video stream and that its first 15s decode."""
    probe_command = [
        FFPROBE_BIN,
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
    probe_result = run_media_command(
        probe_command,
        timeout=PROCESS_TIMEOUT_SECONDS,
        invalid_input_is_client_error=True,
    )

    try:
        probe_data = json.loads(probe_result.stdout)
    except json.JSONDecodeError as exc:
        raise InvalidVideoError from exc

    streams = probe_data.get("streams", [])
    if not streams or streams[0].get("codec_type") != "video":
        raise InvalidVideoError

    # Decode the video stream before encoding. This lets the API distinguish
    # malformed/corrupt uploads (4xx) from failures in the actual encode step
    # (5xx), such as a missing libx264 encoder or a server-side pipeline issue.
    decode_test_command = [
        FFMPEG_BIN,
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-i",
        str(input_path),
        "-map",
        "0:v:0",
        "-an",
        "-t",
        str(MAX_ENCODE_SECONDS),
        "-f",
        "null",
        "-",
    ]
    run_media_command(
        decode_test_command,
        timeout=PROCESS_TIMEOUT_SECONDS,
        invalid_input_is_client_error=True,
    )


def encode_video(input_path: Path, output_path: Path, g: int, bf: int) -> None:
    """Encode up to 15 seconds as H.264 using the requested GOP parameters."""
    command = [
        FFMPEG_BIN,
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-i",
        str(input_path),
        "-map",
        "0:v:0",
        "-t",
        str(MAX_ENCODE_SECONDS),
        "-c:v",
        "libx264",
        "-crf",
        "23",
        "-g",
        str(g),
        "-bf",
        str(bf),
        "-an",
        "-y",
        str(output_path),
    ]
    run_media_command(command, timeout=PROCESS_TIMEOUT_SECONDS)


def extract_frame_data(output_path: Path) -> list[FrameInfo]:
    """Read picture type and encoded packet size for every output frame."""
    command = [
        FFPROBE_BIN,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_frames",
        "-show_entries",
        "frame=pict_type,pkt_size",
        "-of",
        "json",
        str(output_path),
    ]
    result = run_media_command(command, timeout=PROCESS_TIMEOUT_SECONDS)

    try:
        probe_data = json.loads(result.stdout)
        raw_frames = probe_data["frames"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise MediaPipelineError("ffprobe returned malformed frame metadata") from exc

    frames: list[FrameInfo] = []
    for index, raw_frame in enumerate(raw_frames):
        picture_type = raw_frame.get("pict_type")
        raw_size = raw_frame.get("pkt_size")

        if picture_type not in FRAME_TYPES or raw_size is None:
            raise MediaPipelineError("ffprobe omitted or returned an unsupported frame field")

        try:
            size_bytes = int(raw_size)
        except (TypeError, ValueError) as exc:
            raise MediaPipelineError("ffprobe returned an invalid packet size") from exc

        if size_bytes < 0:
            raise MediaPipelineError("ffprobe returned a negative packet size")

        frames.append(
            FrameInfo(index=index, type=picture_type, size_bytes=size_bytes)
        )

    if not frames:
        # The input passed the decode check but yielded no encoded frames.
        raise InvalidVideoError

    return frames


def build_response(g: int, bf: int, frames: list[FrameInfo]) -> GOPExplorerResponse:
    counts = {frame_type: 0 for frame_type in FRAME_TYPES}
    size_totals = {frame_type: 0 for frame_type in FRAME_TYPES}

    for frame in frames:
        counts[frame.type] += 1
        size_totals[frame.type] += frame.size_bytes

    averages: dict[str, float | None] = {
        frame_type: (
            round(size_totals[frame_type] / counts[frame_type], 2)
            if counts[frame_type]
            else None
        )
        for frame_type in FRAME_TYPES
    }

    return GOPExplorerResponse(
        g=g,
        bf=bf,
        total_frames=len(frames),
        total_size_bytes=sum(frame.size_bytes for frame in frames),
        frame_type_counts=counts,
        average_size_bytes=averages,
        frames=frames,
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/gop-explorer", response_model=GOPExplorerResponse)
def gop_explorer(
    file: UploadFile = File(..., description="Video file to analyze"),
    g: int = Query(default=250, description="Maximum GOP size (-g); must be >= 1"),
    bf: int = Query(
        default=3,
        description="Maximum consecutive B-frames (-bf); must be >= 0",
    ),
) -> GOPExplorerResponse:
    """Encode up to 15 seconds of a video and report frame sizes/types."""
    if g < 1:
        raise HTTPException(status_code=422, detail="g must be greater than or equal to 1.")
    if bf < 0:
        raise HTTPException(status_code=422, detail="bf must be greater than or equal to 0.")
    if g == 1 and bf != 0:
        raise HTTPException(status_code=422, detail="When g=1, bf must be 0.")

    try:
        # TemporaryDirectory cleans up input and output files on success and
        # on every exception raised below.
        with tempfile.TemporaryDirectory(prefix="gop-explorer-") as temp_dir:
            work_dir = Path(temp_dir)
            input_path = work_dir / "upload.bin"
            output_path = work_dir / "encoded.mp4"

            save_upload_to_path(file, input_path)
            validate_video_input(input_path)
            encode_video(input_path, output_path, g=g, bf=bf)
            frames = extract_frame_data(output_path)
            return build_response(g=g, bf=bf, frames=frames)

    except InvalidVideoError:
        raise HTTPException(
            status_code=422,
            detail="The uploaded file is not a valid, decodable video with a video stream.",
        ) from None
    except MediaToolUnavailableError:
        logger.exception("FFmpeg/ffprobe executable is unavailable")
        raise HTTPException(
            status_code=503,
            detail="Video processing is unavailable because a media tool cannot be executed.",
        ) from None
    except MediaToolTimeoutError:
        logger.exception("FFmpeg/ffprobe command timed out")
        raise HTTPException(
            status_code=504,
            detail="Video processing timed out. Try a smaller or simpler video.",
        ) from None
    except MediaPipelineError as exc:
        logger.error("Media processing pipeline failed: %s", exc)
        raise HTTPException(
            status_code=500,
            detail="The server failed to encode or inspect the video.",
        ) from None
    finally:
        # FastAPI also closes UploadFile after the request; closing here makes
        # cleanup explicit even when validation or processing raises.
        file.file.close()
