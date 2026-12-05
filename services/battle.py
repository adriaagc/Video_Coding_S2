"""JPEG vs JPEG2000 battle. Framework-independent (no FastAPI imports).

ffmpeg runs in its own container, so every ffmpeg call is a job on the shared
volume, the same protocol as resize_with_ffmpeg in image_ops.py.

Fairness: JPEG is tuned to land as close as possible to the requested size, and
JPEG2000 is then tuned to match the *actual* size of that JPEG, so both codecs
are compared with (almost) the same number of bytes.
"""

import re
import shutil
import time
import uuid
from pathlib import Path

from services.image_ops import MEDIA_DIR, FFmpegError, InvalidImageError


class TargetUnreachableError(Exception):
    """A codec cannot reach the requested file size, even at its hardest setting."""


# Parameter ranges. For both codecs a higher value gives a smaller file.
JPEG_Q_MIN, JPEG_Q_MAX = 2, 31                       # ffmpeg -q:v
J2K_LEVEL_MIN, J2K_LEVEL_MAX = 1, 500                # ffmpeg -compression_level

METRICS_FILTER = (
    "[0:v]format=rgb24,split[a1][a2];"
    "[1:v]format=rgb24,split[b1][b2];"
    "[a1][b1]ssim;[a2][b2]psnr"
)
PSNR_RE = re.compile(r"PSNR r:(\S+) g:(\S+) b:(\S+) average:(\S+)")
SSIM_RE = re.compile(r"SSIM R:(\S+) \(\S+\) G:(\S+) \(\S+\) B:(\S+) \(\S+\) All:(\S+)")


def _run(job: Path, args: list[str], timeout: float = 60.0) -> str:
    """Run one ffmpeg command in the worker container; return its stderr.

    Paths in `args` are relative to the job folder.
    """
    for name in ("done", "error"):                   # leftovers of the previous call
        (job / name).unlink(missing_ok=True)
    (job / "cmd").write_text("\n".join(args) + "\n")
    (job / "ready").touch()                          # signal the worker, always last

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (job / "done").exists():
            return (job / "err").read_text()
        if (job / "error").exists():
            msg = (job / "err").read_text().strip()[-500:]
            raise InvalidImageError(f"FFmpeg could not process this file: {msg}")
        time.sleep(0.1)
    raise FFmpegError("ffmpeg container did not answer in time")


# higher param -> smaller file, for both codecs
# "-frames:v 1" = write exactly one picture, even if the input has several frames
def _encode_jpeg(job: Path, qscale: int) -> None:
    _run(job, ["-i", "input", "-frames:v", "1", "-q:v", str(qscale), "out.jpg"])


def _encode_j2k(job: Path, level: int) -> None:
    # -compression_level is multiplied by 2 internally (see S1 ex. 9)
    _run(job, ["-i", "input", "-frames:v", "1", "-c:v", "libopenjpeg",
               "-pix_fmt", "rgb24", "-compression_level", str(level), "out.jp2"])


def _fit(encode, job: Path, out_name: str, lo: int, hi: int,
         goal_bytes: int) -> tuple[int, int]:
    """Param in [lo, hi] whose file size is closest to `goal_bytes`.

    The file shrinks as the param grows, so a binary search finds the boundary
    between "fits the goal" and "is over the goal". The closest file is one of
    the two neighbours of that boundary (just under the goal or just over it).

    Returns (param, size_bytes) and leaves the file of that param on disk.
    """
    sizes: dict[int, int] = {}                       # param -> file size, to never encode twice
    on_disk = None                                   # param of the file currently in the job folder

    def size_of(param: int) -> int:
        nonlocal on_disk
        if param not in sizes:
            encode(job, param)
            on_disk = param
            sizes[param] = (job / out_name).stat().st_size
        return sizes[param]

    under = None                                     # smallest param whose file is <= goal
    a, b = lo, hi
    while a <= b:
        mid = (a + b) // 2
        if size_of(mid) <= goal_bytes:
            under, b = mid, mid - 1
        else:
            a = mid + 1

    if under is None:
        candidates = [hi]                            # even the hardest setting is over the goal
    elif under == lo:
        candidates = [under]                         # even the softest setting fits
    else:
        candidates = [under, under - 1]              # on a tie the one under the goal wins

    best = min(candidates, key=lambda p: abs(size_of(p) - goal_bytes))
    if on_disk != best:
        encode(job, best)                            # the file on disk is the last one tried
    return best, (job / out_name).stat().st_size


def _metrics(job: Path, distorted: str) -> dict:
    log = _run(job, ["-i", distorted, "-i", "input",
                     "-lavfi", METRICS_FILTER, "-f", "null", "-"])
    psnr, ssim = PSNR_RE.search(log), SSIM_RE.search(log)
    if not psnr or not ssim:
        raise FFmpegError("Could not parse PSNR/SSIM from ffmpeg output")

    def num(s: str) -> float:
        v = float(s)                                 # ffmpeg prints "inf" for identical images
        return 100.0 if v == float("inf") else v

    return {
        "psnr_db": {"r": num(psnr.group(1)), "g": num(psnr.group(2)),
                    "b": num(psnr.group(3)), "average": num(psnr.group(4))},
        "ssim": {"r": num(ssim.group(1)), "g": num(ssim.group(2)),
                 "b": num(ssim.group(3)), "all": num(ssim.group(4))},
    }


def _winner(jpeg_value: float, j2k_value: float) -> str:
    """Higher is better (PSNR and SSIM). Equal values are a tie."""
    if jpeg_value == j2k_value:
        return "tie"
    return "jpeg2000" if j2k_value > jpeg_value else "jpeg"


def run_battle(image_bytes: bytes, target_bytes: int) -> dict:
    if not image_bytes:
        raise InvalidImageError("Uploaded file is empty")

    job = MEDIA_DIR / uuid.uuid4().hex
    job.mkdir(parents=True)
    try:
        (job / "input").write_bytes(image_bytes)

        # Step 1a: JPEG as close as possible to the requested size.
        q, jpeg_size = _fit(_encode_jpeg, job, "out.jpg", JPEG_Q_MIN, JPEG_Q_MAX, target_bytes)
        if q == JPEG_Q_MAX and jpeg_size > target_bytes:
            raise TargetUnreachableError(
                f"Target size too small: JPEG cannot go below {jpeg_size} bytes "
                f"(requested {target_bytes})"
            )

        # Step 1b: JPEG2000 matched to the size JPEG really got, not to the target.
        lvl, j2k_size = _fit(_encode_j2k, job, "out.jp2", J2K_LEVEL_MIN, J2K_LEVEL_MAX, jpeg_size)
        if lvl == J2K_LEVEL_MAX and j2k_size > jpeg_size:
            raise TargetUnreachableError(
                f"JPEG2000 cannot go below {j2k_size} bytes, so it cannot match "
                f"the JPEG size ({jpeg_size} bytes)"
            )

        # Step 2: PSNR and SSIM of both files against the original.
        jpeg = {"qscale": q, "size_bytes": jpeg_size, **_metrics(job, "out.jpg")}
        j2k = {"compression_level": lvl, "size_bytes": j2k_size, **_metrics(job, "out.jp2")}
    finally:
        shutil.rmtree(job, ignore_errors=True)       # no stale job folders

    # Step 3: JSON output (validated by BattleOutput in app/schemas.py).
    return {
        "target_size_bytes": target_bytes,
        "jpeg": jpeg,
        "jpeg2000": j2k,
        "winner": {
            "psnr": _winner(jpeg["psnr_db"]["average"], j2k["psnr_db"]["average"]),
            "ssim": _winner(jpeg["ssim"]["all"], j2k["ssim"]["all"]),
        },
    }