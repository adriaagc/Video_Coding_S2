"""Endpoint tests for app/main.py (Exercise 7).

Run them inside Docker (this also starts the ffmpeg worker container through
`depends_on`):

    docker compose run --rm api pytest

Design notes
------------
* Every image is generated in memory with NumPy + Pillow + io.BytesIO. Nothing is
  read from disk and all random data uses a fixed seed, so the tests are
  deterministic and fast.
* /image/resize and /battle hand their work to the FFmpeg *worker container*
  through the shared /media volume. The session fixture `ffmpeg_worker` waits
  until that worker answers a tiny probe job and skips the tests that need it if
  it never does (for example when pytest is run outside docker compose).
* FFmpegError cannot be provoked reliably with a healthy worker, so the three
  custom exception handlers are also tested in isolation with monkeypatch.
"""

import io
import itertools
import math
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import app.main as main_module
from app.schemas import BattleOutput, ChromaMode, ScaleAlgorithm
from services.battle import TargetUnreachableError
from services.color_translator import ColorTranslator
from services.image_ops import FFmpegError, InvalidImageError, _summarize_gop_frames, resize_with_ffmpeg

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CORRUPTED_BYTES = b"this is plain text, definitely not an image"
WORKER_WAIT_SECONDS = 30.0  # how long to wait for the ffmpeg worker to come up


# ---------------------------------------------------------------------------
# Helpers: synthetic images and response checks
# ---------------------------------------------------------------------------
def make_photo_like(width: int, height: int, seed: int = 0, noise: float = 10.0) -> np.ndarray:
    """Smooth colour gradients plus a little seeded noise (HxWx3 uint8).

    It has both smooth areas and fine detail, so JPEG quality visibly changes
    the PSNR and the size of the encoded stream.
    """
    rng = np.random.default_rng(seed)
    xx, yy = np.meshgrid(np.linspace(0.0, 1.0, width), np.linspace(0.0, 1.0, height))
    base = np.stack(
        [
            255.0 * xx,
            255.0 * yy,
            255.0 * (1.0 - xx) * (1.0 - yy) + 30.0 * np.sin(18.0 * xx) * np.cos(14.0 * yy),
        ],
        axis=-1,
    )
    image = base + rng.normal(0.0, noise, size=base.shape)
    return np.clip(np.rint(image), 0, 255).astype(np.uint8)


def make_chroma_noise(width: int, height: int, seed: int = 1) -> np.ndarray:
    """Uniform random RGB noise: maximum colour detail at pixel level.

    Chroma subsampling has to destroy a lot of it, which makes the difference
    between 4:4:4, 4:2:2 and 4:2:0 easy to measure.
    """
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)


def encode_image(array: np.ndarray, fmt: str = "PNG") -> bytes:
    """Encode an HxWx3 uint8 array as PNG/JPEG bytes, entirely in memory."""
    buffer = io.BytesIO()
    options = {"quality": 95} if fmt == "JPEG" else {}
    Image.fromarray(array).save(buffer, format=fmt, **options)
    return buffer.getvalue()


def upload(content: bytes, name: str = "image.png", mime: str = "image/png") -> dict:
    """The `files=` argument for a multipart upload in the field called `file`."""
    return {"file": (name, content, mime)}


def decode_rgb(content: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(content)).convert("RGB"), dtype=np.int16)


def mse(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2))


def assert_png_response(response, expected_size=None) -> Image.Image:
    """200 + image/png + a PNG that really decodes (optionally with (width, height))."""
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(PNG_SIGNATURE)
    image = Image.open(io.BytesIO(response.content))
    image.load()  # forces a full decode; raises if the PNG is broken
    assert image.format == "PNG"
    if expected_size is not None:
        assert image.size == expected_size  # PIL size is (width, height)
    return image


TINY_PNG = encode_image(make_photo_like(8, 8))


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def client():
    with TestClient(main_module.app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def ffmpeg_worker():
    """Wait for the ffmpeg worker container; skip dependent tests if it is not there."""
    probe = encode_image(make_photo_like(4, 4))
    deadline = time.monotonic() + WORKER_WAIT_SECONDS
    while True:
        try:
            resize_with_ffmpeg(probe, 2, 2, timeout=5.0)
            return
        except OSError as exc:  # /media is missing or not writable
            pytest.skip(
                f"shared /media volume not usable ({exc}); "
                "run the tests with `docker compose run api pytest`"
            )
        except FFmpegError:  # no answer yet: the worker is probably still starting
            if time.monotonic() >= deadline:
                pytest.skip(
                    "the ffmpeg worker container did not answer; "
                    "run the tests with `docker compose run api pytest`"
                )


needs_ffmpeg = pytest.mark.usefixtures("ffmpeg_worker")


# ---------------------------------------------------------------------------
# POST /video/big-buck-bunny/resize
# ---------------------------------------------------------------------------
BIG_BUCK_BUNNY_URL = "/video/big-buck-bunny/resize"


def test_big_buck_bunny_resize_returns_mp4(client, monkeypatch):
    expected = b"synthetic mp4 bytes"
    calls = []

    def fake_resize(raw_bytes, width, height):
        calls.append((raw_bytes, width, height))
        return expected

    monkeypatch.setattr(main_module, "resize_video_with_ffmpeg", fake_resize)
    response = client.post(
        BIG_BUCK_BUNNY_URL,
        params={"width": 640, "height": 360},
        files=upload(b"video input", "bbb.mp4", "video/mp4"),
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert response.content == expected
    assert calls == [(b"video input", 640, 360)]


@pytest.mark.parametrize("params", [
    {"width": 641, "height": 360},
    {"width": 640, "height": 361},
    {"width": 0, "height": 360},
    {"width": 640, "height": 4097},
    {"width": "bad", "height": 360},
])
def test_big_buck_bunny_resize_rejects_invalid_dimensions(client, monkeypatch, params):
    monkeypatch.setattr(main_module, "resize_video_with_ffmpeg", lambda *a: pytest.fail("must not run"))
    response = client.post(BIG_BUCK_BUNNY_URL, params=params, files=upload(b"video input"))
    assert response.status_code == 422


def test_big_buck_bunny_resize_empty_upload_returns_400(client, monkeypatch):
    def fail(*args, **kwargs):
        raise InvalidImageError("Uploaded file is empty")

    monkeypatch.setattr(main_module, "resize_video_with_ffmpeg", fail)
    response = client.post(
        BIG_BUCK_BUNNY_URL,
        params={"width": 640, "height": 360},
        files=upload(b""),
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "Uploaded file is empty"}


def test_big_buck_bunny_resize_ffmpeg_timeout_returns_500(client, monkeypatch):
    def fail(*args, **kwargs):
        raise FFmpegError("ffmpeg container did not answer in time")

    monkeypatch.setattr(main_module, "resize_video_with_ffmpeg", fail)
    response = client.post(
        BIG_BUCK_BUNNY_URL,
        params={"width": 640, "height": 360},
        files=upload(b"video input"),
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "ffmpeg container did not answer in time"}


# ---------------------------------------------------------------------------
# POST /video/chroma-subsampling
# ---------------------------------------------------------------------------
VIDEO_CHROMA_URL = "/video/chroma-subsampling"


def test_video_chroma_endpoint_returns_download_for_selected_mode(client, monkeypatch):
    source = b"video source bytes"
    expected_mp4 = b"processed mp4 bytes"
    calls = []

    def fake_subsample(raw_bytes, mode):
        calls.append((raw_bytes, mode))
        return expected_mp4

    monkeypatch.setattr(main_module, "subsample_video_with_ffmpeg", fake_subsample)
    response = client.post(
        VIDEO_CHROMA_URL,
        params={"mode": "4:2:2"},
        files=upload(source, "source.mp4", "video/mp4"),
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["content-disposition"] == 'attachment; filename="video-4-2-2.mp4"'
    assert response.content == expected_mp4
    assert calls == [(source, "4:2:2")]


@pytest.mark.parametrize("mode", ["444", "4:2:1", "4:2:0;bad"])
def test_video_chroma_endpoint_rejects_unknown_mode(client, monkeypatch, mode):
    monkeypatch.setattr(
        main_module,
        "subsample_video_with_ffmpeg",
        lambda *args: pytest.fail("must not run for an invalid mode"),
    )
    response = client.post(
        VIDEO_CHROMA_URL,
        params={"mode": mode},
        files=upload(b"video input", "source.mp4", "video/mp4"),
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /video/macroblocks-motion-vectors
# ---------------------------------------------------------------------------
VIDEO_MACROBLOCKS_URL = "/video/macroblocks-motion-vectors"


def test_video_macroblocks_motion_vectors_returns_mp4(client, monkeypatch):
    source = b"video source bytes"
    expected_mp4 = b"visualized mp4 bytes"
    calls = []

    def fake_visualize(raw_bytes):
        calls.append(raw_bytes)
        return expected_mp4

    monkeypatch.setattr(main_module, "visualize_macroblocks_and_motion_vectors", fake_visualize)
    response = client.post(
        VIDEO_MACROBLOCKS_URL,
        files=upload(source, "source.mp4", "video/mp4"),
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["content-disposition"] == (
        'attachment; filename="macroblocks-motion-vectors.mp4"'
    )
    assert response.content == expected_mp4
    assert calls == [source]


# ---------------------------------------------------------------------------
# POST /video/yuv-histogram
# ---------------------------------------------------------------------------
VIDEO_YUV_HISTOGRAM_URL = "/video/yuv-histogram"

GOP_URL = "/video/gop-explorer"


def test_gop_explorer_returns_frame_summary(client, monkeypatch):
    expected = {
        "g": 12, "bf": 2,
        "summary": {
            "total_frames": 3, "total_size_bytes": 60,
            "counts": {"I": 1, "P": 1, "B": 1},
            "average_size_bytes": {"I": 30, "P": 20, "B": 10},
        },
        "frames": [
            {"index": 0, "type": "I", "size_bytes": 30},
            {"index": 1, "type": "B", "size_bytes": 10},
            {"index": 2, "type": "P", "size_bytes": 20},
        ],
    }
    calls = []

    def fake_explore(raw, g, bf):
        calls.append((raw, g, bf))
        return expected

    monkeypatch.setattr(main_module, "explore_gop", fake_explore)
    response = client.post(GOP_URL, params={"g": 12, "bf": 2}, files=upload(b"video"))
    assert response.status_code == 200
    assert response.json() == expected
    assert calls == [(b"video", 12, 2)]


@pytest.mark.parametrize("params", [{"g": 0}, {"bf": -1}, {"bf": 17}, {"g": 1, "bf": 1}])
def test_gop_explorer_rejects_invalid_parameters(client, monkeypatch, params):
    monkeypatch.setattr(main_module, "explore_gop", lambda *args: pytest.fail("must not encode"))
    response = client.post(GOP_URL, params=params, files=upload(b"video"))
    assert response.status_code == 422


def test_gop_frame_summary_uses_packet_sizes_and_handles_missing_types():
    result = _summarize_gop_frames({"frames": [
        {"pict_type": "I", "pkt_size": "100"},
        {"pict_type": "P", "pkt_size": "20"},
        {"pict_type": "P", "pkt_size": "40"},
    ]})
    assert result["summary"] == {
        "total_frames": 3, "total_size_bytes": 160,
        "counts": {"I": 1, "P": 2, "B": 0},
        "average_size_bytes": {"I": 100, "P": 30, "B": None},
    }
    assert result["frames"][2] == {"index": 2, "type": "P", "size_bytes": 40}


def test_video_yuv_histogram_returns_mp4(client, monkeypatch):
    source = b"video source bytes"
    expected_mp4 = b"YUV histogram video bytes"
    calls = []

    def fake_histogram(raw_bytes):
        calls.append(raw_bytes)
        return expected_mp4

    monkeypatch.setattr(main_module, "create_yuv_histogram_video", fake_histogram)
    response = client.post(
        VIDEO_YUV_HISTOGRAM_URL,
        files=upload(source, "source.mp4", "video/mp4"),
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["content-disposition"] == 'attachment; filename="yuv-histogram.mp4"'
    assert response.content == expected_mp4
    assert calls == [source]


# ---------------------------------------------------------------------------
# GET /health
# ---------------------------------------------------------------------------
def test_health_returns_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# ---------------------------------------------------------------------------
# POST /color/rgb-to-yuv
# ---------------------------------------------------------------------------
RGB_URL = "/color/rgb-to-yuv"
reference_translator = ColorTranslator()


def expected_yuv(r: float, g: float, b: float) -> tuple:
    """What ColorTranslator returns for one pixel (the endpoint does the same)."""
    pixel = np.array([[[r, g, b]]], dtype=np.float32)
    y, u, v = reference_translator.rgb_to_yuv(pixel)[0, 0]
    return float(y), float(u), float(v)


KNOWN_PIXELS = [
    pytest.param((0, 0, 0), id="black"),
    pytest.param((255, 255, 255), id="white"),
    pytest.param((128, 128, 128), id="mid-grey"),
    pytest.param((255, 0, 0), id="red"),
    pytest.param((0, 255, 0), id="green"),
    pytest.param((0, 0, 255), id="blue"),
    pytest.param((255, 128, 0), id="orange"),
    pytest.param((12.5, 99.25, 200.75), id="fractional"),
]


@pytest.mark.parametrize("rgb", KNOWN_PIXELS)
def test_rgb_to_yuv_matches_color_translator(client, rgb):
    r, g, b = rgb
    response = client.post(RGB_URL, json={"r": r, "g": g, "b": b})

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"y", "u", "v"}
    assert all(isinstance(body[key], float) for key in "yuv")
    assert (body["y"], body["u"], body["v"]) == pytest.approx(expected_yuv(r, g, b), abs=1e-3)


def test_rgb_to_yuv_black_and_white_reference_values(client):
    """BT.601 limited range: black is (16, 128, 128), white is (235, 128, 128)."""
    black = client.post(RGB_URL, json={"r": 0, "g": 0, "b": 0}).json()
    white = client.post(RGB_URL, json={"r": 255, "g": 255, "b": 255}).json()

    assert (black["y"], black["u"], black["v"]) == pytest.approx((16.0, 128.0, 128.0), abs=1.0)
    assert (white["y"], white["u"], white["v"]) == pytest.approx((235.0, 128.0, 128.0), abs=1.0)


@pytest.mark.parametrize(
    "rgb",
    list(itertools.product((0, 255), repeat=3)),
    ids=lambda rgb: "rgb-%d-%d-%d" % rgb,
)
def test_rgb_to_yuv_stays_inside_the_limited_range(client, rgb):
    r, g, b = rgb
    body = client.post(RGB_URL, json={"r": r, "g": g, "b": b}).json()

    assert 16.0 - 1.0 <= body["y"] <= 235.0 + 1.0
    assert 16.0 - 1.0 <= body["u"] <= 240.0 + 1.0
    assert 16.0 - 1.0 <= body["v"] <= 240.0 + 1.0


INVALID_RGB_PAYLOADS = [
    pytest.param({"r": -1, "g": 0, "b": 0}, {"r"}, id="r-negative"),
    pytest.param({"r": 0, "g": -0.5, "b": 0}, {"g"}, id="g-negative"),
    pytest.param({"r": 0, "g": 0, "b": -100}, {"b"}, id="b-negative"),
    pytest.param({"r": 256, "g": 0, "b": 0}, {"r"}, id="r-above-255"),
    pytest.param({"r": 0, "g": 255.001, "b": 0}, {"g"}, id="g-just-above-255"),
    pytest.param({"r": 0, "g": 0, "b": 1000}, {"b"}, id="b-far-above-255"),
    pytest.param({"r": "red", "g": 0, "b": 0}, {"r"}, id="r-is-a-string"),
    pytest.param({"r": 0, "g": None, "b": 0}, {"g"}, id="g-is-null"),
    pytest.param({"r": 0, "g": 0, "b": [1, 2]}, {"b"}, id="b-is-a-list"),
    pytest.param({"g": 0, "b": 0}, {"r"}, id="r-missing"),
    pytest.param({"r": 0, "g": 0}, {"b"}, id="b-missing"),
    pytest.param({}, {"r", "g", "b"}, id="all-missing"),
]


@pytest.mark.parametrize("payload,bad_fields", INVALID_RGB_PAYLOADS)
def test_rgb_to_yuv_rejects_invalid_payloads(client, payload, bad_fields):
    response = client.post(RGB_URL, json=payload)

    assert response.status_code == 422
    reported_fields = {error["loc"][-1] for error in response.json()["detail"]}
    assert bad_fields <= reported_fields


def test_rgb_to_yuv_rejects_missing_or_malformed_body(client):
    assert client.post(RGB_URL).status_code == 422
    malformed = client.post(RGB_URL, content=b"{not json", headers={"Content-Type": "application/json"})
    assert malformed.status_code == 422


# ---------------------------------------------------------------------------
# POST /image/resize  (needs the ffmpeg worker, except for the validation tests)
# ---------------------------------------------------------------------------
RESIZE_URL = "/image/resize"


@pytest.fixture(scope="module")
def resize_source_png():
    return encode_image(make_photo_like(32, 24, seed=2))


@needs_ffmpeg
@pytest.mark.parametrize(
    "width,height",
    [(16, 12), (80, 50), (7, 61), (1, 1), (8192, 1)],
    ids=["downscale", "upscale", "odd-aspect", "min-1x1", "max-width-8192"],
)
def test_resize_returns_png_with_requested_dimensions(client, resize_source_png, width, height):
    response = client.post(
        RESIZE_URL,
        params={"width": width, "height": height},
        files=upload(resize_source_png),
    )
    assert_png_response(response, expected_size=(width, height))


@needs_ffmpeg
@pytest.mark.parametrize("sws_flag", [algorithm.value for algorithm in ScaleAlgorithm])
def test_resize_accepts_every_scale_algorithm(client, resize_source_png, sws_flag):
    response = client.post(
        RESIZE_URL,
        params={"width": 20, "height": 10, "sws_flag": sws_flag},
        files=upload(resize_source_png),
    )
    assert_png_response(response, expected_size=(20, 10))


@needs_ffmpeg
def test_resize_keeps_the_pixel_content(client):
    """A 2x2 red/green/blue/white image scaled 4x with nearest neighbour keeps its colours."""
    source = np.array(
        [[[255, 0, 0], [0, 255, 0]], [[0, 0, 255], [255, 255, 255]]],
        dtype=np.uint8,
    )
    response = client.post(
        RESIZE_URL,
        params={"width": 8, "height": 8, "sws_flag": "neighbor"},
        files=upload(encode_image(source)),
    )
    image = assert_png_response(response, expected_size=(8, 8))
    pixels = np.asarray(image.convert("RGB"), dtype=np.int16)

    # One pixel well inside each 4x4 quadrant (the borders are avoided on purpose).
    probes = {(1, 1): (255, 0, 0), (1, 6): (0, 255, 0), (6, 1): (0, 0, 255), (6, 6): (255, 255, 255)}
    for (row, col), colour in probes.items():
        np.testing.assert_allclose(pixels[row, col], colour, atol=3)


INVALID_RESIZE_PARAMS = [
    pytest.param({"width": 0, "height": 10}, id="width-zero"),
    pytest.param({"width": -5, "height": 10}, id="width-negative"),
    pytest.param({"width": 8193, "height": 10}, id="width-above-8192"),
    pytest.param({"width": 10, "height": 0}, id="height-zero"),
    pytest.param({"width": 10, "height": -5}, id="height-negative"),
    pytest.param({"width": 10, "height": 8193}, id="height-above-8192"),
    pytest.param({"height": 10}, id="width-missing"),
    pytest.param({"width": 10}, id="height-missing"),
    pytest.param({}, id="both-missing"),
    pytest.param({"width": "abc", "height": 10}, id="width-not-a-number"),
    pytest.param({"width": 10.5, "height": 10}, id="width-fractional"),
]


@pytest.mark.parametrize("params", INVALID_RESIZE_PARAMS)
def test_resize_rejects_invalid_dimensions(client, resize_source_png, params):
    response = client.post(RESIZE_URL, params=params, files=upload(resize_source_png))
    assert response.status_code == 422
    assert "detail" in response.json()


@pytest.mark.parametrize("sws_flag", ["bogus", "bicubic+accurate_rnd", "LANCZOS"])
def test_resize_rejects_unknown_scale_algorithm(client, resize_source_png, sws_flag):
    response = client.post(
        RESIZE_URL,
        params={"width": 10, "height": 10, "sws_flag": sws_flag},
        files=upload(resize_source_png),
    )
    assert response.status_code == 422


@needs_ffmpeg
def test_resize_corrupted_bytes_return_400(client):
    # resize_with_ffmpeg turns an ffmpeg failure into InvalidImageError -> 400.
    # (500 is only returned when the worker does not answer in time.)
    response = client.post(
        RESIZE_URL,
        params={"width": 10, "height": 10},
        files=upload(CORRUPTED_BYTES),
    )
    assert response.status_code == 400
    assert "could not resize" in response.json()["detail"]


# ---------------------------------------------------------------------------
# POST /image/chroma
# ---------------------------------------------------------------------------
CHROMA_URL = "/image/chroma"
CHROMA_SIZE = (64, 48)  # (width, height)


@pytest.fixture(scope="module")
def chroma_source():
    return make_chroma_noise(*CHROMA_SIZE)


@pytest.fixture(scope="module")
def chroma_png(chroma_source):
    return encode_image(chroma_source)


@pytest.fixture(scope="module")
def chroma_results(client, chroma_png):
    """Decoded output of /image/chroma for every ChromaMode, computed once."""
    results = {}
    for mode in ChromaMode:
        response = client.post(CHROMA_URL, params={"mode": mode.value}, files=upload(chroma_png))
        assert response.status_code == 200, response.text
        results[mode.value] = decode_rgb(response.content)
    return results


@pytest.mark.parametrize("size", [CHROMA_SIZE, (33, 17)], ids=["even-size", "odd-size"])
@pytest.mark.parametrize("mode", [mode.value for mode in ChromaMode])
def test_chroma_returns_png_with_original_dimensions(client, mode, size):
    width, height = size
    png = encode_image(make_chroma_noise(width, height))
    response = client.post(CHROMA_URL, params={"mode": mode}, files=upload(png))
    assert_png_response(response, expected_size=size)


def test_chroma_default_mode_is_420(client, chroma_png):
    default = client.post(CHROMA_URL, files=upload(chroma_png))
    explicit = client.post(CHROMA_URL, params={"mode": "4:2:0"}, files=upload(chroma_png))

    assert_png_response(default, expected_size=CHROMA_SIZE)
    assert default.content == explicit.content  # PNG encoding is deterministic


def test_chroma_subsampling_really_removes_colour_detail(chroma_source, chroma_results):
    errors = {mode: mse(chroma_source, output) for mode, output in chroma_results.items()}

    # More subsampling -> further from the original.
    assert errors["4:4:4"] < errors["4:2:2"] < errors["4:2:0"]
    # 4:4:4 keeps (almost) everything, 4:2:0 loses most of the colour detail.
    assert errors["4:4:4"] < 0.1 * errors["4:2:0"]


@pytest.mark.parametrize("mode", ["4:1:1", "420", "yuv420", "", "4:2:0 "])
def test_chroma_rejects_invalid_mode(client, chroma_png, mode):
    response = client.post(CHROMA_URL, params={"mode": mode}, files=upload(chroma_png))
    assert response.status_code == 422


def test_chroma_corrupted_bytes_return_400(client):
    response = client.post(CHROMA_URL, files=upload(CORRUPTED_BYTES))
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid image file"}


# ---------------------------------------------------------------------------
# POST /video/tracks
# ---------------------------------------------------------------------------
VIDEO_TRACKS_URL = "/video/tracks"


def test_video_tracks_returns_count_type_and_codec_for_each_track(client, monkeypatch):
    uploaded_bytes = b"synthetic MP4 upload"
    expected = {
        "track_count": 4,
        "tracks": [
            {"index": 0, "type": "video", "codec": "h264"},
            {"index": 1, "type": "audio", "codec": "aac"},
            {"index": 2, "type": "audio", "codec": "mp3"},
            {"index": 3, "type": "audio", "codec": "ac3"},
        ],
    }
    calls = []

    def fake_inspect(raw_bytes):
        calls.append(raw_bytes)
        return expected

    monkeypatch.setattr(main_module, "inspect_video_tracks", fake_inspect)
    response = client.post(
        VIDEO_TRACKS_URL,
        files=upload(uploaded_bytes, "exercise5.mp4", "video/mp4"),
    )

    assert response.status_code == 200, response.text
    assert response.json() == expected
    assert calls == [uploaded_bytes]


# ---------------------------------------------------------------------------
# POST /jpeg/encode
# ---------------------------------------------------------------------------
JPEG_URL = "/jpeg/encode"


@pytest.fixture(scope="module")
def jpeg_png():
    return encode_image(make_photo_like(64, 64, seed=3))


@pytest.fixture(scope="module")
def quality_runs(client, jpeg_png):
    """JSON bodies for a low and a high quality on the same image, computed once."""
    runs = {}
    for quality in (20, 85):
        response = client.post(JPEG_URL, params={"quality": quality}, files=upload(jpeg_png))
        assert response.status_code == 200, response.text
        runs[quality] = response.json()
    return runs


def assert_valid_encode_body(body: dict, uploaded_length: int) -> None:
    assert set(body) == {"original_size_bytes", "encoded_size_bytes", "psnr_db"}
    assert body["original_size_bytes"] == uploaded_length
    assert isinstance(body["encoded_size_bytes"], int) and body["encoded_size_bytes"] > 0
    assert isinstance(body["psnr_db"], float)
    assert math.isfinite(body["psnr_db"]) and body["psnr_db"] > 0


@pytest.mark.parametrize("fmt", ["PNG", "JPEG"])
def test_jpeg_encode_with_default_quality(client, fmt):
    raw = encode_image(make_photo_like(64, 64, seed=3), fmt)
    response = client.post(JPEG_URL, files=upload(raw, f"image.{fmt.lower()}", f"image/{fmt.lower()}"))

    assert response.status_code == 200, response.text
    assert_valid_encode_body(response.json(), uploaded_length=len(raw))


def test_jpeg_encode_default_quality_is_50(client, jpeg_png):
    default = client.post(JPEG_URL, files=upload(jpeg_png))
    explicit = client.post(JPEG_URL, params={"quality": 50}, files=upload(jpeg_png))

    assert default.status_code == explicit.status_code == 200
    assert default.json() == explicit.json()


def test_jpeg_higher_quality_gives_higher_psnr_and_larger_stream(quality_runs, jpeg_png):
    low, high = quality_runs[20], quality_runs[85]

    assert_valid_encode_body(low, uploaded_length=len(jpeg_png))
    assert_valid_encode_body(high, uploaded_length=len(jpeg_png))
    assert high["psnr_db"] > low["psnr_db"]
    assert high["encoded_size_bytes"] > low["encoded_size_bytes"]


@pytest.mark.parametrize("quality", [1, 100])
def test_jpeg_encode_accepts_boundary_quality(client, jpeg_png, quality):
    response = client.post(JPEG_URL, params={"quality": quality}, files=upload(jpeg_png))

    assert response.status_code == 200, response.text
    assert_valid_encode_body(response.json(), uploaded_length=len(jpeg_png))


@pytest.mark.parametrize("quality", [0, 101, -1, 1000, "abc", 50.5])
def test_jpeg_encode_rejects_out_of_range_quality(client, jpeg_png, quality):
    response = client.post(JPEG_URL, params={"quality": quality}, files=upload(jpeg_png))
    assert response.status_code == 422


def test_jpeg_encode_corrupted_bytes_return_400(client):
    response = client.post(JPEG_URL, files=upload(CORRUPTED_BYTES))
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid image file"}


# ---------------------------------------------------------------------------
# POST /battle  (target_size_kb is a multipart *form field*, not a query param)
# ---------------------------------------------------------------------------
BATTLE_URL = "/battle"
BATTLE_TARGET_KB = 16


@pytest.fixture(scope="module")
def battle_png():
    return encode_image(make_photo_like(128, 128, seed=5))


@pytest.fixture(scope="module")
def battle_response(client, ffmpeg_worker, battle_png):
    """One real battle run, shared by every test that inspects a successful result."""
    return client.post(
        BATTLE_URL,
        files=upload(battle_png),
        data={"target_size_kb": str(BATTLE_TARGET_KB)},
    )


def expected_winner(jpeg_value: float, jpeg2000_value: float) -> str:
    if jpeg_value == jpeg2000_value:
        return "tie"
    return "jpeg2000" if jpeg2000_value > jpeg_value else "jpeg"


def assert_valid_codec_metrics(codec) -> None:
    assert codec.size_bytes > 0
    for psnr in (codec.psnr_db.r, codec.psnr_db.g, codec.psnr_db.b, codec.psnr_db.average):
        assert math.isfinite(psnr) and 0 < psnr <= 100  # the service maps "inf" to 100
    for ssim in (codec.ssim.r, codec.ssim.g, codec.ssim.b, codec.ssim.all):
        assert 0.0 <= ssim <= 1.0


def test_battle_returns_valid_battle_output(battle_response):
    assert battle_response.status_code == 200, battle_response.text
    assert battle_response.headers["content-type"] == "application/json"

    result = BattleOutput(**battle_response.json())  # fails if the JSON does not match the schema
    assert result.target_size_bytes == BATTLE_TARGET_KB * 1024
    assert_valid_codec_metrics(result.jpeg)
    assert_valid_codec_metrics(result.jpeg2000)
    assert 2 <= result.jpeg.qscale <= 31
    assert 1 <= result.jpeg2000.compression_level <= 500


def test_battle_winner_is_consistent_with_the_metrics(battle_response):
    result = BattleOutput(**battle_response.json())

    assert result.winner.psnr == expected_winner(
        result.jpeg.psnr_db.average, result.jpeg2000.psnr_db.average
    )
    assert result.winner.ssim == expected_winner(result.jpeg.ssim.all, result.jpeg2000.ssim.all)


def test_battle_unreachable_target_returns_422_with_detail(client, ffmpeg_worker, battle_png):
    # 0.001 KB -> 1 byte: no JPEG can be that small, so TargetUnreachableError is raised.
    response = client.post(
        BATTLE_URL,
        files=upload(battle_png),
        data={"target_size_kb": "0.001"},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, str)  # our handler's message, not a pydantic error list
    assert "too small" in detail.lower()


@pytest.mark.parametrize("target", ["0", "-1", "-0.5", "abc", ""])
def test_battle_rejects_non_positive_or_invalid_target(client, battle_png, target):
    response = client.post(BATTLE_URL, files=upload(battle_png), data={"target_size_kb": target})
    assert response.status_code == 422


def test_battle_rejects_missing_target(client, battle_png):
    response = client.post(BATTLE_URL, files=upload(battle_png))

    assert response.status_code == 422
    assert "target_size_kb" in {error["loc"][-1] for error in response.json()["detail"]}


def test_battle_target_in_the_query_string_is_not_accepted(client, battle_png):
    response = client.post(
        BATTLE_URL,
        params={"target_size_kb": BATTLE_TARGET_KB},
        files=upload(battle_png),
    )
    assert response.status_code == 422


@needs_ffmpeg
def test_battle_corrupted_bytes_return_400(client):
    response = client.post(
        BATTLE_URL,
        files=upload(CORRUPTED_BYTES),
        data={"target_size_kb": str(BATTLE_TARGET_KB)},
    )
    assert response.status_code == 400
    assert "FFmpeg could not process this file" in response.json()["detail"]


# ---------------------------------------------------------------------------
# Behaviour shared by every endpoint that takes an uploaded file
# (none of these reach FFmpeg, so they do not need the worker)
# ---------------------------------------------------------------------------
FILE_ENDPOINTS = [
    pytest.param("/image/resize", {"width": 8, "height": 8}, None, id="resize"),
    pytest.param(BIG_BUCK_BUNNY_URL, {"width": 640, "height": 360}, None, id="big-buck-bunny-resize"),
    pytest.param(VIDEO_CHROMA_URL, {"mode": "4:2:0"}, None, id="video-chroma-download"),
    pytest.param(VIDEO_MACROBLOCKS_URL, None, None, id="video-macroblocks-motion-vectors"),
    pytest.param(VIDEO_YUV_HISTOGRAM_URL, None, None, id="video-yuv-histogram"),
    pytest.param(VIDEO_TRACKS_URL, None, None, id="video-tracks"),
    pytest.param("/image/chroma", None, None, id="chroma"),
    pytest.param("/jpeg/encode", None, None, id="jpeg-encode"),
    pytest.param("/battle", None, {"target_size_kb": "16"}, id="battle"),
]


@pytest.mark.parametrize("url,params,data", FILE_ENDPOINTS)
def test_missing_file_returns_422(client, url, params, data):
    response = client.post(url, params=params, data=data)

    assert response.status_code == 422
    assert "file" in {error["loc"][-1] for error in response.json()["detail"]}


@pytest.mark.parametrize("url,params,data", FILE_ENDPOINTS)
def test_file_sent_under_the_wrong_field_name_returns_422(client, url, params, data):
    response = client.post(url, params=params, data=data, files={"image": ("image.png", TINY_PNG, "image/png")})
    assert response.status_code == 422


@pytest.mark.parametrize("url,params,data", FILE_ENDPOINTS)
def test_empty_file_returns_400(client, url, params, data):
    response = client.post(url, params=params, data=data, files=upload(b""))

    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Custom exception handlers, tested in isolation with monkeypatch
# ---------------------------------------------------------------------------
def test_invalid_image_error_handler_returns_400(client, monkeypatch):
    def fail(*args, **kwargs):
        raise InvalidImageError("synthetic invalid image")

    monkeypatch.setattr(main_module, "decode_image_rgb", fail)
    response = client.post(CHROMA_URL, files=upload(TINY_PNG))

    assert response.status_code == 400
    assert response.json() == {"detail": "synthetic invalid image"}


def test_ffmpeg_error_handler_returns_500(client, monkeypatch):
    def fail(*args, **kwargs):
        raise FFmpegError("ffmpeg container did not answer in time")

    monkeypatch.setattr(main_module, "resize_with_ffmpeg", fail)
    response = client.post(RESIZE_URL, params={"width": 8, "height": 8}, files=upload(TINY_PNG))

    assert response.status_code == 500
    assert response.json() == {"detail": "ffmpeg container did not answer in time"}


def test_target_unreachable_error_handler_returns_422(client, monkeypatch):
    def fail(*args, **kwargs):
        raise TargetUnreachableError("synthetic: target size too small")

    monkeypatch.setattr(main_module, "run_battle", fail)
    response = client.post(BATTLE_URL, files=upload(TINY_PNG), data={"target_size_kb": "1"})

    assert response.status_code == 422
    assert response.json() == {"detail": "synthetic: target size too small"}
