import json
from typing import Optional

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Response, UploadFile, File, Form
from fastapi.responses import JSONResponse
from gemini_gop.main import app as gemini_gop_app

from app.schemas import (
    BattleOutput,
    ChromaMode,
    GOPExplorerOutput,
    JPEGEncodeOutput,
    RGBInput,
    ScaleAlgorithm,
    VideoInfoOutput,
    VideoTracksOutput,
    YUVOutput,
)
from services.color_translator import ColorTranslator
from services.dct import DCT8x8
from services.image_ops import (
    create_bbb_multitrack_mp4,
    create_yuv_histogram_video,
    FFmpegError,
    InvalidImageError,
    decode_image_rgb,
    encode_png,
    explore_gop,
    probe_video_with_ffprobe,
    inspect_video_tracks,
    resize_with_ffmpeg,
    resize_video_with_ffmpeg,
    subsample_video_with_ffmpeg,
    visualize_macroblocks_and_motion_vectors,
    subsample_chroma,
)
from services.jpeg import mini_jpeg
from services.metrics import PSNR
from services.battle import TargetUnreachableError, run_battle

app = FastAPI(
    title="Video Coding API",
    openapi_tags=[
        {
            "name": "Practice 1",
            "description": "Exercises implemented for Practice 1.",
        },
        {
            "name": "Seminar 2",
            "description": "Exercises implemented for Seminar 2.",
        },
        {
            "name": "General",
            "description": "Service health and general endpoints.",
        },
    ],
)
app.mount("/gemini", gemini_gop_app)
translator = ColorTranslator()

# Documents in /docs that these endpoints answer with a PNG image.
PNG_RESPONSE = {
    200: {
        "description": "The processed image",
        "content": {"image/png": {"schema": {"type": "string", "format": "binary"}}},
    }
}

MP4_RESPONSE = {
    200: {
        "description": "The resized video",
        "content": {"video/mp4": {"schema": {"type": "string", "format": "binary"}}},
    }
}

BBB_MULTITRACK_RESPONSE = {
    200: {
        "description": "Downloadable 20-second MP4; track details are in the response headers.",
        "content": {"video/mp4": {"schema": {"type": "string", "format": "binary"}}},
        "headers": {
            "X-Video-Track-Count": {
                "description": "FFprobe-verified number of streams (one video and three audio).",
                "schema": {"type": "integer"},
            },
            "X-FFprobe-Streams": {
                "description": "Compact JSON list of the four FFprobe stream records.",
                "schema": {"type": "string"},
            },
        },
    }
}


# The services layer raises plain Python exceptions; here we turn them into HTTP errors.
@app.exception_handler(InvalidImageError)
async def invalid_image_handler(request, exc: InvalidImageError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(FFmpegError)
async def ffmpeg_error_handler(request, exc: FFmpegError):
    return JSONResponse(status_code=500, content={"detail": str(exc)})


@app.exception_handler(TargetUnreachableError)
async def target_unreachable_handler(request, exc: TargetUnreachableError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/health", tags=["General"])
def health_check():
    return {"status": "ok"}

#PRACTICE 1

# 1) POST /color/rgb-to-yuv -> JSON in, JSON out (one RGB pixel)
@app.post("/color/rgb-to-yuv", response_model=YUVOutput, tags=["Practice 1"])
def rgb_to_yuv(payload: RGBInput):
    # ColorTranslator works on images (H x W x 3), so the pixel becomes a 1x1 image.
    rgb_pixel = np.array([[[payload.r, payload.g, payload.b]]], dtype=np.float32)
    yuv_pixel = translator.rgb_to_yuv(rgb_pixel)
    y, u, v = yuv_pixel[0, 0]
    return YUVOutput(y=float(y), u=float(u), v=float(v))


# 2) POST /image/resize -> upload an image, get the resized PNG back (FFmpeg)
# These endpoints are plain `def` (not `async def`) on purpose: the work is blocking
# (FFmpeg, NumPy), so FastAPI runs them in a worker thread instead of freezing the server.
@app.post("/image/resize", responses=PNG_RESPONSE, response_class=Response, tags=["Practice 1"])
def resize_image(
    file: UploadFile = File(..., description="Image file (JPEG, PNG, ...)"),
    width: int = Query(..., gt=0, le=8192, description="Target width in pixels"),
    height: int = Query(..., gt=0, le=8192, description="Target height in pixels"),
    sws_flag: Optional[ScaleAlgorithm] = Query(
        None, description="Optional FFmpeg scaling algorithm (default: FFmpeg's own)"
    ),
):
    resized_png = resize_with_ffmpeg(
        file.file.read(), width, height, sws_flag.value if sws_flag else None
    )
    return Response(content=resized_png, media_type="image/png")



# 3) POST /image/chroma -> upload an image, pick 4:4:4 / 4:2:2 / 4:2:0, get it back
@app.post("/image/chroma", responses=PNG_RESPONSE, response_class=Response, tags=["Practice 1"])
def chroma_subsampling(
    file: UploadFile = File(..., description="Image file (JPEG, PNG, ...)"),
    mode: ChromaMode = Query(ChromaMode.yuv420, description="Chroma subsampling mode"),
):
    img_rgb = decode_image_rgb(file.file.read())
    yuv = translator.rgb_to_yuv(img_rgb)
    yuv = subsample_chroma(yuv, mode.value)
    reconstructed_rgb = np.clip(translator.yuv_to_rgb(yuv), 0, 255).astype(np.uint8)
    return Response(content=encode_png(reconstructed_rgb), media_type="image/png")


# 4) POST /jpeg/encode -> run the mini-JPEG, return the sizes and the PSNR
@app.post("/jpeg/encode", response_model=JPEGEncodeOutput, tags=["Practice 1"])
def jpeg_encode(
    file: UploadFile = File(..., description="Image file (JPEG, PNG, ...)"),
    quality: int = Query(50, ge=1, le=100, description="JPEG quantization quality (1-100)"),
):
    raw_bytes = file.file.read()
    original_rgb = decode_image_rgb(raw_bytes)

    dct8x8 = DCT8x8(quality=quality)
    rle_encoding, decoded_rgb = mini_jpeg(original_rgb, dct8x8, translator)

    reconstructed_rgb = np.clip(decoded_rgb, 0, 255).astype(np.uint8)
    psnr_value = float(PSNR(original_rgb, reconstructed_rgb))

    # Huffman-code the RLE symbols of all blocks together to measure the compressed size.
    flat_rle = [(int(val), int(cnt)) for block in rle_encoding for val, cnt in block]
    codec = dct8x8.huffman_encoder(flat_rle)
    encoded_bytes = codec.encode(flat_rle)

    return JPEGEncodeOutput(
        original_size_bytes=len(raw_bytes),
        encoded_size_bytes=len(encoded_bytes),
        psnr_db=round(psnr_value, 4),
    )


# 6) POST /battle -> JPEG vs JPEG2000 at (almost) the same file size; returns PSNR and SSIM of both codecs
@app.post("/battle", response_model=BattleOutput, tags=["Practice 1"])
def battle(
    file: UploadFile = File(..., description="Image file (PNG recommended)"),
    target_size_kb: float = Form(..., gt=0, description="Target file size in KB"),
):
    # int() would turn e.g. 0.0005 KB into 0 bytes, so keep at least 1 byte.
    target_bytes = max(1, int(target_size_kb * 1024))
    return run_battle(file.file.read(), target_bytes)

# SEMINAR 2

# 2) POST /video/big-buck-bunny/resize -> upload Big Buck Bunny, get resized MP4
@app.post(
    "/video/big-buck-bunny/resize",
    responses=MP4_RESPONSE,
    response_class=Response,
    tags=["Seminar 2"],
)
def resize_big_buck_bunny(
    file: UploadFile = File(..., description="Big Buck Bunny source video"),
    width: int = Query(..., gt=0, le=4096, description="Target width in pixels (must be even)"),
    height: int = Query(..., gt=0, le=4096, description="Target height in pixels (must be even)"),
):
    # yuv420p requires even frame dimensions; reject odd sizes before FFmpeg.
    if width % 2 or height % 2:
        raise HTTPException(status_code=422, detail="width and height must be even for yuv420p output")
    resized_mp4 = resize_video_with_ffmpeg(file.file.read(), width, height)
    filename = f"big-buck-bunny-{width}x{height}.mp4"
    return Response(
        content=resized_mp4,
        media_type="video/mp4",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post(
    "/video/chroma-subsampling",
    responses=MP4_RESPONSE,
    response_class=Response,
    tags=["Seminar 2"],
    summary="Apply selected video chroma subsampling and download the MP4",
    description=(
        "Upload a source video, choose 4:4:4, 4:2:2, or 4:2:0, and download "
        "the encoded MP4."
    ),
)
def subsample_video(
    file: UploadFile = File(..., description="Source video to encode"),
    mode: ChromaMode = Query(
        ChromaMode.yuv420,
        description="Video chroma subsampling mode",
    ),
):
    output = subsample_video_with_ffmpeg(file.file.read(), mode.value)
    safe_mode = mode.value.replace(":", "-")
    return Response(
        content=output,
        media_type="video/mp4",
        headers={"Content-Disposition": f'attachment; filename="video-{safe_mode}.mp4"'},
    )


@app.post(
    "/video/macroblocks-motion-vectors",
    responses=MP4_RESPONSE,
    response_class=Response,
    tags=["Seminar 2"],
    summary="Visualize macroblocks and motion vectors",
    description=(
        "Upload a video and download an MP4 with a 16x16 macroblock grid and "
        "FFmpeg-decoded motion vectors overlaid. Motion vectors depend on the "
        "input codec exposing vector side data."
    ),
)
def video_macroblocks_motion_vectors(
    file: UploadFile = File(..., description="Source video to visualize"),
):
    output = visualize_macroblocks_and_motion_vectors(file.file.read())
    return Response(
        content=output,
        media_type="video/mp4",
        headers={"Content-Disposition": 'attachment; filename="macroblocks-motion-vectors.mp4"'},
    )


@app.post(
    "/video/yuv-histogram",
    responses=MP4_RESPONSE,
    response_class=Response,
    tags=["Seminar 2"],
    summary="Create a video showing the YUV histogram",
    description=(
        "Upload a video and download an MP4 showing the Y, U, and V histograms "
        "in a three-panel parade layout."
    ),
)
def video_yuv_histogram(
    file: UploadFile = File(..., description="Source video for the YUV histogram"),
):
    output = create_yuv_histogram_video(file.file.read())
    return Response(
        content=output,
        media_type="video/mp4",
        headers={"Content-Disposition": 'attachment; filename="yuv-histogram.mp4"'},
    )


@app.post(
    "/video/gop-explorer",
    response_model=GOPExplorerOutput,
    tags=["Seminar 2"],
    summary="Explore encoded GOP frame types and sizes",
    description="Encode up to 15 seconds of video and report frame sizes in presentation order.",
)
def video_gop_explorer(
    file: UploadFile = File(..., description="Source video"),
    g: int = Query(250, ge=1, le=2147483647, description="Maximum GOP size"),
    bf: int = Query(3, ge=0, le=16, description="Maximum consecutive B-frames"),
):
    if g == 1 and bf != 0:
        raise HTTPException(status_code=422, detail="bf must be 0 when g is 1")
    return explore_gop(file.file.read(), g, bf)


@app.post(
    "/video/info",
    response_model=VideoInfoOutput,
    tags=["Seminar 2"],
    summary="Read video metadata with ffprobe",
    description=(
        "Upload a video to inspect its container, duration, size, bitrate, "
        "video codec/profile/level, dimensions, frame rate, pixel format, and audio codec."
    ),
)
def video_info(file: UploadFile = File(..., description="Video file to inspect")):
    return probe_video_with_ffprobe(file.file.read())


@app.post(
    "/video/tracks",
    response_model=VideoTracksOutput,
    tags=["Seminar 2"],
    summary="Count and identify video tracks",
    description="Upload an MP4 to get its stream count and each stream's media type and codec.",
)
def video_tracks(file: UploadFile = File(..., description="MP4 video file to inspect")):
    return inspect_video_tracks(file.file.read())


@app.post(
    "/video/big-buck-bunny/multitrack",
    responses=BBB_MULTITRACK_RESPONSE,
    response_class=Response,
    tags=["Seminar 2"],
    summary="Create a 20-second MP4 with three audio tracks",
    description=(
        "Upload Big Buck Bunny. The endpoint cuts the first 20 seconds, keeps "
        "the video stream, and creates AAC mono (128 kb/s), MP3 stereo (96 kb/s), "
        "and AC3 stereo (192 kb/s) audio tracks from its first audio stream. "
        "The response is a downloadable MP4. X-FFprobe-Streams contains the "
        "FFprobe-verified video and audio stream details."
    ),
)
def create_bbb_multitrack(
    file: UploadFile = File(..., description="Big Buck Bunny source video (at least 20 seconds, with audio)"),
):
    output, tracks = create_bbb_multitrack_mp4(file.file.read())
    return Response(
        content=output,
        media_type="video/mp4",
        headers={
            "Content-Disposition": 'attachment; filename="big-buck-bunny-20s-multitrack.mp4"',
            "X-Video-Track-Count": str(len(tracks)),
            "X-FFprobe-Streams": json.dumps(tracks, separators=(",", ":"), ensure_ascii=True),
        },
    )
