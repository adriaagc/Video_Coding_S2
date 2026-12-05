import math
from unittest.mock import MagicMock, patch

import matplotlib.pyplot as plt
import numpy as np
import pytest

from services.color_translator import ColorTranslator
from services.constants import MAT8
from services.dct import DCT8x8
from services.dwt import DWT
from services.jpeg import mini_jpeg
from services.metrics import PSNR


# ----------------------------
# ColorTranslator tests
# ----------------------------

def test_rgb_to_yuv():
    translator = ColorTranslator()
    black = np.array([[[0, 0, 0]]], dtype=np.uint8)
    white = np.array([[[255, 255, 255]]], dtype=np.uint8)

    yuv_black = translator.rgb_to_yuv(black)
    yuv_white = translator.rgb_to_yuv(white)

    assert np.allclose(yuv_black, [[[16.0, 128.0, 128.0]]], atol=1e-2)
    assert np.allclose(yuv_white, [[[235.045, 128.0, 128.0]]], atol=1e-2)


def test_yuv_to_rgb():
    translator = ColorTranslator()
    yuv_black = np.array([[[16.0, 128.0, 128.0]]], dtype=np.float32)
    assert np.allclose(translator.yuv_to_rgb(yuv_black), [[[0.0, 0.0, 0.0]]], atol=1e-2)

    rng = np.random.default_rng(42)
    rgb = rng.integers(0, 256, size=(16, 16, 3), dtype=np.uint8)
    restored = translator.yuv_to_rgb(translator.rgb_to_yuv(rgb))
    assert np.allclose(restored, rgb, atol=2.0)


def test_blur_chroma():
    translator = ColorTranslator()
    y_grid, x_grid = np.indices((128, 128))
    checker = ((x_grid + y_grid) % 2 * 100.0 + 50.0).astype(np.float32)
    yuv = np.stack([checker, checker, checker], axis=-1)

    blurred = translator.blur_chroma(yuv)

    assert blurred.shape == yuv.shape
    assert np.array_equal(blurred[:, :, 0], yuv[:, :, 0])
    assert np.std(blurred[:, :, 1]) < np.std(yuv[:, :, 1])
    assert np.std(blurred[:, :, 2]) < np.std(yuv[:, :, 2])


def test_blur_luma():
    translator = ColorTranslator()
    y_grid, x_grid = np.indices((128, 128))
    checker = ((x_grid + y_grid) % 2 * 100.0 + 50.0).astype(np.float32)
    yuv = np.stack([checker, checker, checker], axis=-1)

    blurred = translator.blur_luma(yuv)

    assert blurred.shape == yuv.shape
    assert np.std(blurred[:, :, 0]) < np.std(yuv[:, :, 0])
    assert np.array_equal(blurred[:, :, 1], yuv[:, :, 1])
    assert np.array_equal(blurred[:, :, 2], yuv[:, :, 2])


@patch("first_seminar.subprocess.run")
def test_ffmpeg_resize(mock_run):
    mock_run.return_value = MagicMock(returncode=0)
    translator = ColorTranslator()

    translator.ffmpeg_resize(2)
    mock_run.assert_called_with([
        "ffmpeg", "-y", "-i", "Barns_grand_tetons.jpg",
        "-vf", "scale=iw/2:ih/2", "bicubic2_Barns_grand_tetons.jpg",
    ])

    translator.ffmpeg_resize(4, sws_falg="gauss")
    mock_run.assert_called_with([
        "ffmpeg", "-y", "-i", "Barns_grand_tetons.jpg",
        "-vf", "scale=iw/4:ih/4", "-sws_flags", "gauss",
        "gauss4_Barns_grand_tetons.jpg",
    ])


def test_zigzag():
    translator = ColorTranslator()
    assert translator.zigzag(MAT8) == list(range(64))
    assert translator.zigzag([[1, 2], [3, 4]]) is None


# def test_inverse_zigzag():
#     translator = ColorTranslator()
#     reconstructed = translator.inverse_zigzag(list(range(64)))
#     assert np.array_equal(reconstructed, np.array(MAT8))
#     assert translator.inverse_zigzag([1, 2, 3]) is None


def test_inverse_zigzag():
    translator = ColorTranslator()

    # 1. Original integer test
    reconstructed = translator.inverse_zigzag(list(range(64)))
    assert np.array_equal(reconstructed, np.array(MAT8))

    # 2. Test floating-point values
    float_list = [i + 0.25 for i in range(64)]

    reconstructed_float = translator.inverse_zigzag(float_list)

    expected_float = np.array(MAT8, dtype=float) + 0.25

    assert np.allclose(reconstructed_float, expected_float)
    assert np.issubdtype(reconstructed_float.dtype, np.floating)

    # 3. Test a complete zigzag/inverse-zigzag round trip
    rng = np.random.default_rng(42)

    original = rng.integers(-100, 100, size=(8, 8))

    encoded = translator.zigzag(original)
    decoded = translator.inverse_zigzag(encoded)

    assert np.array_equal(decoded, original)

    # 4. Invalid input
    assert translator.inverse_zigzag([1, 2, 3]) is None



# ----------------------------
# DCT8x8 tests
# ----------------------------

def test_dct8x8_init():
    dct_50 = DCT8x8(quality=50)
    assert np.array_equal(dct_50.Q, DCT8x8.QY)

    dct_100 = DCT8x8(quality=100)
    assert np.array_equal(dct_100.Q, np.ones((8, 8), dtype=int))

    dct_10 = DCT8x8(quality=10)
    assert np.all(dct_10.Q >= dct_50.Q)
    assert np.all(dct_10.Q <= 255)

    with pytest.raises(ValueError):
        DCT8x8(quality=0)
    with pytest.raises(ValueError):
        DCT8x8(quality=101)


def test_dct8x8_encode():
    dct_obj = DCT8x8(quality=100)

    mid_gray = np.full((8, 8), 128)
    assert np.array_equal(dct_obj.encode(mid_gray), np.zeros((8, 8), dtype=int))

    flat_200 = np.full((8, 8), 200)
    encoded = dct_obj.encode(flat_200)
    assert encoded[0, 0] == 576
    assert np.all(encoded.flatten()[1:] == 0)

    with pytest.raises(ValueError):
        dct_obj.encode(np.zeros((4, 4)))


def test_dct8x8_decode():
    dct_obj = DCT8x8(quality=100)
    rng = np.random.default_rng(0)
    block = rng.integers(0, 256, size=(8, 8), dtype=np.uint8)

    reconstructed = dct_obj.decode(dct_obj.encode(block))
    assert reconstructed.shape == (8, 8)
    assert reconstructed.dtype == np.uint8
    assert np.allclose(reconstructed, block, atol=3)

    with pytest.raises(ValueError):
        dct_obj.decode(np.zeros((4, 4)))


# def test_run_length_encoder():
#     dct_obj = DCT8x8()
#     assert dct_obj.run_length_encoder([5, 5, 5, 0, 0, 2]) == [(5, 3), (0, 2), (2, 1)]
#     assert dct_obj.run_length_encoder([42]) == [(42, 1)]


@pytest.mark.parametrize(
    "original, expected",
    [
        ([], []),
        ([42], [(42, 1)]),
        ([5, 5, 5, 0, 0, 2], [(5, 3), (0, 2), (2, 1)]),
        ([0, 0, 0, 0], [(0, 4)]),
        ([1, 2, 3, 4], [(1, 1), (2, 1), (3, 1), (4, 1)]),
        ([-1, -1, 0, 3, 3], [(-1, 2), (0, 1), (3, 2)]),
    ]
)
def test_run_length_encoder(original, expected):
    dct_obj = DCT8x8()

    assert dct_obj.run_length_encoder(original) == expected


# def test_run_length_decoder():
#     dct_obj = DCT8x8()
#     rle = [(5, 3), (0, 2), (2, 1)]
#     assert dct_obj.run_length_decoder(rle) == [5, 5, 5, 0, 0, 2]

#     original = [1, 1, 0, 0, 0, -3, 7, 7]
#     assert dct_obj.run_length_decoder(dct_obj.run_length_encoder(original)) == original


def test_run_length_decoder():
    dct_obj = DCT8x8()

    # Empty input
    assert dct_obj.run_length_decoder([]) == []

    # Normal RLE decoding
    rle = [(5, 3), (0, 2), (2, 1)]
    assert dct_obj.run_length_decoder(rle) == [5, 5, 5, 0, 0, 2]

    # Complete encoding/decoding round trip
    original = [1, 1, 0, 0, 0, -3, 7, 7]

    encoded = dct_obj.run_length_encoder(original)
    decoded = dct_obj.run_length_decoder(encoded)

    assert decoded == original


def test_huffman_encoder():
    dct_obj = DCT8x8()
    rle = [(45, 1), (0, 50), (-2, 2), (0, 11)]
    codec = dct_obj.huffman_encoder(rle)
    encoded_bytes = codec.encode(rle)

    assert isinstance(encoded_bytes, bytes)
    assert codec.decode(encoded_bytes) == rle


# ----------------------------
# DWT tests
# ----------------------------

def test_dwt_encoder_decoder(monkeypatch):
    monkeypatch.setattr(plt, "show", lambda: None)
    dwt = DWT()
    rng = np.random.default_rng(1)

    rgb = rng.integers(0, 256, size=(64, 64, 3), dtype=np.uint8)
    expected_gray = np.mean(rgb[..., :3], axis=-1)
    reconstructed_rgb = dwt.encoder_decoder(rgb)
    assert reconstructed_rgb.shape == (64, 64)
    assert np.allclose(reconstructed_rgb, expected_gray, atol=1e-5)

    gray = rng.integers(0, 256, size=(64, 64), dtype=np.uint8).astype(float)
    reconstructed_gray = dwt.encoder_decoder(gray)
    assert np.allclose(reconstructed_gray, gray, atol=1e-5)

    plt.close("all")


# ----------------------------
# Standalone function tests
# ----------------------------

def test_mini_jpeg():
    translator = ColorTranslator()
    dct_obj = DCT8x8(quality=100)
    rng = np.random.default_rng(7)
    img = rng.integers(20, 235, size=(18, 22, 3), dtype=np.uint8)

    rle_encoding, decoded = mini_jpeg(img, dct_obj, translator)

    assert decoded.shape == img.shape
    assert len(rle_encoding) == 9  # 18x22 pads to 24x24 -> 3x3 = 9 blocks
    assert np.mean(np.abs(decoded - img.astype(np.float32))) < 5.0


# def test_psnr():
#     img1 = np.full((8, 8), 100.0)
#     img2 = np.full((8, 8), 90.0)

#     assert PSNR(img1, img1) == 100
#     assert PSNR(img1, img2) == pytest.approx(20 * math.log10(25.5), rel=1e-5)


def test_psnr():
    # 1. Identical images should return 100 (project convention)
    img1 = np.full((8, 8), 100.0)
    assert PSNR(img1, img1) == 100

    # 2. Test ordinary floating-point inputs
    img2 = np.full((8, 8), 90.0)
    expected = 20 * math.log10(255.0 / 10.0)

    assert PSNR(img1, img2) == pytest.approx(
        expected, rel=1e-5
    )

    # 3. Test uint8 inputs (important: catches overflow)
    original = np.zeros((8, 8), dtype=np.uint8)
    compressed = np.full((8, 8), 16, dtype=np.uint8)

    expected = 20 * math.log10(255.0 / 16.0)

    assert PSNR(original, compressed) == pytest.approx(
        expected, rel=1e-5
    )

    # 4. Test that subtraction works in the opposite direction too
    original = np.full((8, 8), 16, dtype=np.uint8)
    compressed = np.zeros((8, 8), dtype=np.uint8)

    assert PSNR(original, compressed) == pytest.approx(
        expected, rel=1e-5
    )

    # Images with incompatible dimensions should be rejected
    with pytest.raises(ValueError):
        PSNR(np.zeros((8, 8)), np.zeros((1, 8)))
