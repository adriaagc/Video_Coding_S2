"""Image helpers used by the API (no FastAPI imports).

These functions raise plain Python exceptions; the API layer decides which
HTTP status code each one maps to.
"""

import json
import math
import os
import shutil
import time
import uuid
from fractions import Fraction
from pathlib import Path
from typing import Optional

import cv2
import numpy as np


class InvalidImageError(ValueError):
    """The uploaded data is empty, is not an image, or cannot be processed."""


class FFmpegError(RuntimeError):
    """FFmpeg is missing, timed out, or otherwise unusable (server-side problem)."""


# (horizontal, vertical) subsampling factor of the chroma planes for each mode
CHROMA_FACTORS = {
    "4:4:4": (1, 1),   # no subsampling
    "4:2:2": (2, 1),   # half horizontal resolution
    "4:2:0": (2, 2),   # half horizontal and half vertical resolution
}

VIDEO_CHROMA_PIXEL_FORMATS = {
    "4:4:4": "yuv444p",
    "4:2:2": "yuv422p",
    "4:2:0": "yuv420p",
}


def decode_image_rgb(raw_bytes: bytes) -> np.ndarray:
    """Decode an uploaded image file (JPEG, PNG, ...) into an HxWx3 uint8 RGB array."""
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty")
    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    img_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)   # OpenCV decodes to BGR
    if img_bgr is None:
        raise InvalidImageError("Invalid image file")
    return cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)


def encode_png(img_rgb: np.ndarray) -> bytes:
    """Encode an HxWx3 uint8 RGB array as PNG bytes."""
    ok, buf = cv2.imencode(".png", cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR))
    if not ok:
        raise RuntimeError("Failed to encode output image")
    return buf.tobytes()


def subsample_chroma(yuv: np.ndarray, mode: str) -> np.ndarray:
    """Simulate chroma subsampling on an HxWx3 YUV array.

    U and V are downsampled to the size required by `mode` and then upsampled
    back to full size, so the result keeps the original shape but shows the
    loss of colour detail. Y is untouched. Returns a new array.
    """
    try:
        factor_x, factor_y = CHROMA_FACTORS[mode]
    except KeyError:
        raise ValueError(f"Unknown chroma mode {mode!r}; expected one of {list(CHROMA_FACTORS)}")

    out = yuv.copy()
    h, w = yuv.shape[:2]
    # ceil division so odd sizes keep their last column/row of chroma
    sub_w = max(1, -(-w // factor_x))
    sub_h = max(1, -(-h // factor_y))

    if (sub_w, sub_h) != (w, h):
        for ch in (1, 2):  # U (Cb) and V (Cr)
            down = cv2.resize(yuv[:, :, ch], (sub_w, sub_h), interpolation=cv2.INTER_AREA)
            out[:, :, ch] = cv2.resize(down, (w, h), interpolation=cv2.INTER_LINEAR)
    return out

MEDIA_DIR = Path(os.environ.get("MEDIA_DIR", "/media")) / "jobs"


def resize_with_ffmpeg(
    raw_bytes: bytes,
    width: int,
    height: int,
    sws_flag: Optional[str] = None,
    timeout: float = 60.0,
) -> bytes:
    """Resize an image by handing a job to the FFmpeg container through a shared volume."""
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty")

    job = MEDIA_DIR / uuid.uuid4().hex
    job.mkdir(parents=True)
    try:
        (job / "input").write_bytes(raw_bytes)
        (job / "args").write_text(f"{width}\n{height}\n{sws_flag or ''}\n")
        (job / "ready").touch()                      # signal the worker, always last

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (job / "done").exists():
                return (job / "output.png").read_bytes()
            if (job / "error").exists():
                msg = (job / "err").read_text().strip()
                raise InvalidImageError(f"FFmpeg could not resize this file: {msg}")
            time.sleep(0.1)
        raise FFmpegError("ffmpeg container did not answer in time")
    finally:
        shutil.rmtree(job, ignore_errors=True)       # no stale job folders


def resize_video_with_ffmpeg(
    raw_bytes: bytes,
    width: int,
    height: int,
    timeout: float = 60.0,
) -> bytes:
    """Resize an uploaded video through the isolated FFmpeg worker.

    The worker consumes one FFmpeg argument per line from ``cmd``. Dimensions
    are integers validated by the HTTP layer, and this function never invokes
    a shell or starts FFmpeg in the API container.
    """
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty")

    job = MEDIA_DIR / uuid.uuid4().hex
    job.mkdir(parents=True)
    try:
        (job / "input").write_bytes(raw_bytes)
        args = [
            "-i", "input", "-vf", f"scale={width}:{height}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-movflags", "+faststart", "-f", "mp4", "output.mp4",
        ]
        (job / "cmd").write_text("\n".join(args) + "\n")
        (job / "ready").touch()                    # signal the worker, always last

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (job / "done").exists():
                try:
                    return (job / "output.mp4").read_bytes()
                except OSError as exc:
                    raise FFmpegError("FFmpeg completed without producing an MP4") from exc
            if (job / "error").exists():
                msg = (job / "err").read_text().strip()[-500:]
                raise InvalidImageError(f"FFmpeg could not process this video: {msg}")
            time.sleep(0.1)
        raise FFmpegError("ffmpeg container did not answer in time")
    finally:
        shutil.rmtree(job, ignore_errors=True)       # no stale job folders


def subsample_video_with_ffmpeg(
    raw_bytes: bytes,
    mode: str,
    timeout: float = 300.0,
) -> bytes:
    """Encode a video using the selected chroma format via the FFmpeg worker.

    Use a low-buffering x264 configuration so high-resolution 4:4:4 encoding
    fits the FFmpeg worker's memory limit.
    """
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty")

    try:
        pixel_format = VIDEO_CHROMA_PIXEL_FORMATS[mode]
    except KeyError as exc:
        raise InvalidImageError("Unknown chroma mode; expected 4:4:4, 4:2:2, or 4:2:0") from exc

    job = MEDIA_DIR / uuid.uuid4().hex
    job.mkdir(parents=True)
    try:
        (job / "input").write_bytes(raw_bytes)
        args = [
            "-i", "input",
            "-map", "0:v:0",
            "-map", "0:a?",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-tune", "zerolatency",
            "-crf", "23",
            "-threads", "1",
            "-x264-params", "ref=1:rc-lookahead=0:sync-lookahead=0:mbtree=0",
            "-pix_fmt", pixel_format,
            "-c:a", "copy",
            "-movflags", "+faststart",
            "-f", "mp4",
            "output.mp4",
        ]
        (job / "cmd").write_text("\n".join(args) + "\n")
        (job / "ready").touch()                    # signal the worker, always last

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (job / "done").exists():
                try:
                    output = (job / "output.mp4").read_bytes()
                except OSError as exc:
                    raise FFmpegError("FFmpeg completed without producing an MP4") from exc
                if not output:
                    raise FFmpegError("FFmpeg produced an empty MP4")
                return output
            if (job / "error").exists():
                msg = (job / "err").read_text().strip()[-500:]
                raise InvalidImageError(f"FFmpeg could not process this video: {msg}")
            time.sleep(0.1)
        raise FFmpegError("ffmpeg container did not answer in time")
    finally:
        shutil.rmtree(job, ignore_errors=True)       # no stale job folders


def visualize_macroblocks_and_motion_vectors(
    raw_bytes: bytes,
    timeout: float = 300.0,
) -> bytes:
    """Overlay 16x16 macroblock boundaries and decoded motion vectors on a video."""
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty")

    job = MEDIA_DIR / uuid.uuid4().hex
    job.mkdir(parents=True)
    try:
        (job / "input").write_bytes(raw_bytes)
        args = [
            "-flags2", "+export_mvs",
            "-i", "input",
            "-map", "0:v:0",
            "-map", "0:a?",
            "-vf", "drawgrid=width=16:height=16:thickness=1:color=red@0.55,codecview=mv=pf+bf+bb",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "20",
            "-threads", "1",
            "-pix_fmt", "yuv420p",
            "-c:a", "copy",
            "-movflags", "+faststart",
            "-f", "mp4",
            "output.mp4",
        ]
        (job / "cmd").write_text("\n".join(args) + "\n")
        (job / "ready").touch()

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (job / "done").exists():
                try:
                    output = (job / "output.mp4").read_bytes()
                except OSError as exc:
                    raise FFmpegError("FFmpeg completed without producing an MP4") from exc
                if not output:
                    raise FFmpegError("FFmpeg produced an empty MP4")
                return output
            if (job / "error").exists():
                msg = (job / "err").read_text().strip()[-1000:]
                raise InvalidImageError(f"FFmpeg could not visualize this video: {msg}")
            time.sleep(0.1)
        raise FFmpegError("ffmpeg worker did not answer in time")
    finally:
        shutil.rmtree(job, ignore_errors=True)


def create_yuv_histogram_video(raw_bytes: bytes, timeout: float = 300.0) -> bytes:
    """Render a Y, U, and V histogram video from an uploaded video."""
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty")

    job = MEDIA_DIR / uuid.uuid4().hex
    job.mkdir(parents=True)
    try:
        (job / "input").write_bytes(raw_bytes)
        args = [
            "-i", "input",
            "-map", "0:v:0",
            "-vf", "format=yuv420p,histogram=display_mode=parade:components=7",
            "-an",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "20",
            "-threads", "1",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-f", "mp4",
            "output.mp4",
        ]
        (job / "cmd").write_text("\n".join(args) + "\n")
        (job / "ready").touch()

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (job / "done").exists():
                try:
                    output = (job / "output.mp4").read_bytes()
                except OSError as exc:
                    raise FFmpegError("FFmpeg completed without producing an MP4") from exc
                if not output:
                    raise FFmpegError("FFmpeg produced an empty MP4")
                return output
            if (job / "error").exists():
                msg = (job / "err").read_text().strip()[-1000:]
                raise InvalidImageError(f"FFmpeg could not create the YUV histogram video: {msg}")
            time.sleep(0.1)
        raise FFmpegError("ffmpeg worker did not answer in time")
    finally:
        shutil.rmtree(job, ignore_errors=True)


def probe_video_with_ffprobe(raw_bytes: bytes, timeout: float = 60.0) -> dict:
    """Return useful container/video/audio metadata from ffprobe JSON output."""
    result = _run_ffprobe_json(raw_bytes, timeout)
    return _video_info_from_probe(result, len(raw_bytes))


def inspect_video_tracks(raw_bytes: bytes, timeout: float = 60.0) -> dict:
    """Return the number, media type, and codec of each ffprobe stream."""
    result = _run_ffprobe_json(raw_bytes, timeout)
    if not isinstance(result, dict) or not isinstance(result.get("streams", []), list):
        raise InvalidImageError("ffprobe returned an unexpected stream list")
    tracks = []
    for stream in result.get("streams", []):
        if not isinstance(stream, dict):
            raise InvalidImageError("ffprobe returned an unexpected stream record")
        tracks.append({
            "index": stream.get("index", len(tracks)),
            "type": stream.get("codec_type", "unknown"),
            "codec": stream.get("codec_name", "unknown"),
        })
    return {"track_count": len(tracks), "tracks": tracks}


def _run_ffprobe_json(raw_bytes: bytes, timeout: float = 60.0, *, frames: bool = False) -> dict:
    """Run ffprobe through the media worker and return its parsed JSON document."""
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty")

    job = MEDIA_DIR / uuid.uuid4().hex
    job.mkdir(parents=True)
    try:
        (job / "input").write_bytes(raw_bytes)
        (job / "probe").touch()
        if frames:
            (job / "frames").touch()
        (job / "ready").touch()                    # signal the worker, always last

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (job / "done").exists():
                try:
                    result = json.loads((job / "output.json").read_text())
                except (OSError, json.JSONDecodeError) as exc:
                    raise FFmpegError("ffprobe returned invalid JSON") from exc
                return result
            if (job / "error").exists():
                msg = (job / "err").read_text().strip()[-500:]
                raise InvalidImageError(f"ffprobe could not read this video: {msg}")
            time.sleep(0.1)
        raise FFmpegError("ffprobe worker did not answer in time")
    finally:
        shutil.rmtree(job, ignore_errors=True)


def explore_gop(raw_bytes: bytes, g: int, bf: int, timeout: float = 300.0) -> dict:
    """Encode a short video and summarize its decoded frame metadata."""
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty")
    if g < 1 or bf < 0 or bf > 16 or (g == 1 and bf != 0):
        raise ValueError("g must be at least 1, bf must be 0 to 16, and bf must be 0 when g is 1")

    job = MEDIA_DIR / uuid.uuid4().hex
    job.mkdir(parents=True)
    try:
        (job / "input").write_bytes(raw_bytes)
        args = [
            "-i", "input", "-map", "0:v:0", "-t", "15",
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
            "-c:v", "libx264", "-crf", "23", "-g", str(g), "-bf", str(bf),
            "-threads", "1", "-pix_fmt", "yuv420p", "-an",
            "-f", "mp4", "output.mp4",
        ]
        (job / "cmd").write_text("\n".join(args) + "\n")
        (job / "ready").touch()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (job / "done").exists():
                try:
                    encoded = (job / "output.mp4").read_bytes()
                except OSError as exc:
                    raise FFmpegError("FFmpeg completed without producing an MP4") from exc
                if not encoded:
                    raise FFmpegError("FFmpeg produced an empty MP4")
                break
            if (job / "error").exists():
                msg = (job / "err").read_text().strip()[-1000:]
                if any(marker in msg.lower() for marker in (
                    "unknown encoder", "no space left", "error opening output",
                    "error initializing output stream",
                )):
                    raise FFmpegError(f"FFmpeg could not encode the GOP: {msg}")
                raise InvalidImageError(f"FFmpeg could not encode this video: {msg}")
            time.sleep(0.1)
        else:
            raise FFmpegError("ffmpeg worker did not answer in time")
    finally:
        shutil.rmtree(job, ignore_errors=True)

    try:
        probe = _run_ffprobe_json(encoded, frames=True)
    except InvalidImageError as exc:
        raise FFmpegError(f"ffprobe could not inspect the encoded video: {exc}") from exc
    return {"g": g, "bf": bf, **_summarize_gop_frames(probe)}


def _summarize_gop_frames(probe: dict) -> dict:
    """Summarize packet sizes in ffprobe's presentation order."""
    if not isinstance(probe, dict) or not isinstance(probe.get("frames"), list):
        raise FFmpegError("ffprobe returned an invalid frame list")
    frames = []
    counts = dict.fromkeys(("I", "P", "B"), 0)
    sizes = dict.fromkeys(("I", "P", "B"), 0)
    for frame in probe["frames"]:
        try:
            kind = frame["pict_type"]
            size = int(frame["pkt_size"])
            if kind not in counts or size < 0:
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise FFmpegError("ffprobe returned an invalid frame type or packet size") from exc
        frames.append({"index": len(frames), "type": kind, "size_bytes": size})
        counts[kind] += 1
        sizes[kind] += size
    if not frames:
        raise FFmpegError("ffprobe found no encoded video frames")
    return {
        "summary": {
            "total_frames": len(frames), "total_size_bytes": sum(sizes.values()),
            "counts": counts,
            "average_size_bytes": {k: sizes[k] / counts[k] if counts[k] else None for k in counts},
        },
        "frames": frames,
    }


def create_bbb_multitrack_mp4(
    raw_bytes: bytes,
    timeout: float = 300.0,
) -> tuple[bytes, list[dict]]:
    """Cut a video to 20 seconds and package video plus three audio encodings.

    The video is stream-copied; all audio tracks are encoded from the source's
    first audio stream: AAC mono at 128 kb/s, MP3 stereo at 96 kb/s, and AC3
    stereo at 192 kb/s. The result is checked with ffprobe before it is returned.
    """
    if not raw_bytes:
        raise InvalidImageError("Uploaded file is empty")

    source_probe = _run_ffprobe_json(raw_bytes)
    source_info = _video_info_from_probe(source_probe, len(raw_bytes))
    source_streams = source_probe.get("streams", [])
    if not any(stream.get("codec_type") == "audio" for stream in source_streams):
        raise InvalidImageError("The uploaded video must contain an audio stream")
    source_duration = source_info.get("duration_seconds")
    if source_duration is not None and source_duration < 20:
        raise InvalidImageError("The uploaded video must be at least 20 seconds long")

    job = MEDIA_DIR / uuid.uuid4().hex
    job.mkdir(parents=True)
    try:
        (job / "input").write_bytes(raw_bytes)
        args = [
            "-i", "input",
            "-t", "20",
            "-map", "0:v:0",
            "-map", "0:a:0",
            "-map", "0:a:0",
            "-map", "0:a:0",
            "-c:v", "copy",
            "-c:a:0", "aac",
            "-ac:a:0", "1",
            "-b:a:0", "128k",
            "-metadata:s:a:0", "title=AAC mono (128 kb/s)",
            "-c:a:1", "libmp3lame",
            "-ac:a:1", "2",
            "-b:a:1", "96k",
            "-metadata:s:a:1", "title=MP3 stereo (96 kb/s)",
            "-c:a:2", "ac3",
            "-ac:a:2", "2",
            "-b:a:2", "192k",
            "-metadata:s:a:2", "title=AC3 stereo (192 kb/s)",
            "-disposition:a:0", "default",
            "-disposition:a:1", "0",
            "-disposition:a:2", "0",
            "-map_metadata", "-1",
            "-map_chapters", "-1",
            "-movflags", "+faststart",
            "-f", "mp4",
            "output.mp4",
        ]
        (job / "cmd").write_text("\n".join(args) + "\n")
        (job / "ready").touch()                    # signal the worker, always last

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (job / "done").exists():
                try:
                    output = (job / "output.mp4").read_bytes()
                except OSError as exc:
                    raise FFmpegError("FFmpeg completed without producing an MP4") from exc
                if not output:
                    raise FFmpegError("FFmpeg produced an empty MP4")
                break
            if (job / "error").exists():
                msg = (job / "err").read_text().strip()[-1000:]
                raise InvalidImageError(f"FFmpeg could not create the four-track MP4: {msg}")
            time.sleep(0.1)
        else:
            raise FFmpegError("ffmpeg container did not answer in time")
    finally:
        shutil.rmtree(job, ignore_errors=True)

    final_probe = _run_ffprobe_json(output)
    streams = final_probe.get("streams", [])
    videos = [stream for stream in streams if stream.get("codec_type") == "video"]
    audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if len(videos) != 1 or len(audios) != 3 or len(streams) != 4:
        raise FFmpegError("ffprobe did not find exactly one video track and three audio tracks")

    expected_audio = [("aac", 1), ("mp3", 2), ("ac3", 2)]
    for stream, (codec, channels) in zip(audios, expected_audio):
        if stream.get("codec_name") != codec or stream.get("channels") != channels:
            raise FFmpegError("ffprobe found an unexpected audio codec or channel count")

    final_info = _video_info_from_probe(final_probe, len(output))
    duration = final_info.get("duration_seconds")
    if duration is not None and not 19.5 <= duration <= 20.5:
        raise FFmpegError(f"Expected a 20-second output, ffprobe reported {duration:.3f} seconds")

    track_summaries = []
    for stream in streams:
        tags = stream.get("tags", {})
        track_summaries.append({
            "index": stream.get("index"),
            "codec_type": stream.get("codec_type"),
            "codec_name": stream.get("codec_name"),
            "profile": stream.get("profile"),
            "width": stream.get("width"),
            "height": stream.get("height"),
            "pixel_format": stream.get("pix_fmt"),
            "channels": stream.get("channels"),
            "channel_layout": stream.get("channel_layout"),
            "sample_rate": stream.get("sample_rate"),
            "bit_rate": stream.get("bit_rate"),
            "duration": stream.get("duration"),
            "title": tags.get("title"),
        })

    return output, track_summaries


def _video_info_from_probe(data: dict, uploaded_size: int) -> dict:
    """Normalize ffprobe's format and stream fields for the API response."""
    if not isinstance(data, dict):
        raise InvalidImageError("ffprobe returned an unexpected JSON structure")
    streams = data.get("streams", [])
    if not isinstance(streams, list):
        raise InvalidImageError("ffprobe returned an unexpected stream list")
    video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    if video is None:
        raise InvalidImageError("The uploaded file has no video stream")
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    container = data.get("format", {})
    if not isinstance(container, dict):
        container = {}

    def parse_int(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def parse_float(value):
        try:
            parsed = float(value)
            return parsed if math.isfinite(parsed) else None
        except (TypeError, ValueError):
            return None

    def parse_fps(value):
        if not value or value in {"0/0", "N/A"}:
            return None
        try:
            return round(float(Fraction(value)), 3)
        except (TypeError, ValueError, ZeroDivisionError):
            return None

    duration = parse_float(container.get("duration"))
    if duration is None:
        duration = parse_float(video.get("duration"))

    size_bytes = parse_int(container.get("size")) or uploaded_size
    bitrate = parse_int(container.get("bit_rate"))
    if bitrate is None:
        bitrate = parse_int(video.get("bit_rate"))
    if bitrate is None and duration and duration > 0:
        bitrate = round(size_bytes * 8 / duration)

    return {
        "container_format": container.get("format_name", "unknown"),
        "duration_seconds": duration,
        "size_bytes": size_bytes,
        "bitrate_bps": bitrate,
        "video_codec": video.get("codec_name", "unknown"),
        "profile": video.get("profile"),
        "level": parse_int(video.get("level")),
        "width": parse_int(video.get("width")),
        "height": parse_int(video.get("height")),
        "fps": parse_fps(video.get("avg_frame_rate") or video.get("r_frame_rate")),
        "pixel_format": video.get("pix_fmt"),
        "audio_codec": audio.get("codec_name") if audio else None,
    }
