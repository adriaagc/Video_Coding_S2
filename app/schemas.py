from enum import Enum

from pydantic import BaseModel, Field


# Input of POST /color/rgb-to-yuv. FastAPI/Pydantic reject anything that is not a
# number between 0 and 255 with a 422 error before our code runs.
class RGBInput(BaseModel):
    r: float = Field(..., ge=0, le=255, description="Red channel (0-255)", examples=[255])
    g: float = Field(..., ge=0, le=255, description="Green channel (0-255)", examples=[128])
    b: float = Field(..., ge=0, le=255, description="Blue channel (0-255)", examples=[0])


# Output of POST /color/rgb-to-yuv (BT.601 limited range: Y in 16-235, U/V in 16-240).
class YUVOutput(BaseModel):
    y: float = Field(..., description="Luma (Y)")
    u: float = Field(..., description="Chroma blue-difference (Cb)")
    v: float = Field(..., description="Chroma red-difference (Cr)")


# Lets the user pick the chroma subsampling mode (shown as a dropdown in /docs).
class ChromaMode(str, Enum):
    yuv444 = "4:4:4"
    yuv422 = "4:2:2"
    yuv420 = "4:2:0"


# FFmpeg scaling algorithms accepted by /image/resize (dropdown in /docs). Using an
# Enum instead of a free string means users cannot inject arbitrary FFmpeg values.
class ScaleAlgorithm(str, Enum):
    fast_bilinear = "fast_bilinear"
    bilinear = "bilinear"
    bicubic = "bicubic"
    neighbor = "neighbor"
    area = "area"
    bicublin = "bicublin"
    gauss = "gauss"
    sinc = "sinc"
    lanczos = "lanczos"
    spline = "spline"


# What POST /jpeg/encode (mini-JPEG) returns.
class JPEGEncodeOutput(BaseModel):
    original_size_bytes: int = Field(..., description="Size of the uploaded file in bytes")
    encoded_size_bytes: int = Field(
        ...,
        description=(
            "Size of the Huffman-coded luma (Y) stream in bytes. It does not include "
            "headers, the Huffman table or the chroma channels."
        ),
    )
    psnr_db: float = Field(..., description="PSNR between the original and the decoded image, in dB")

class PSNRValues(BaseModel):
    r: float
    g: float
    b: float
    average: float

class SSIMValues(BaseModel):
    r: float
    g: float
    b: float
    all: float

class CodecMetrics(BaseModel):
    size_bytes: int
    psnr_db: PSNRValues
    ssim: SSIMValues

class JPEGResult(CodecMetrics):
    qscale: int = Field(..., description="ffmpeg -q:v value (2-31, higher = smaller file)")

class JPEG2000Result(CodecMetrics):
    compression_level: int = Field(..., description="ffmpeg -compression_level (x2 = real ratio)")

class BattleWinner(BaseModel):
    psnr: str
    ssim: str

class BattleOutput(BaseModel):
    target_size_bytes: int
    jpeg: JPEGResult
    jpeg2000: JPEG2000Result
    winner: BattleWinner


class VideoInfoOutput(BaseModel):
    container_format: str
    duration_seconds: float | None = Field(..., description="Duration in seconds")
    size_bytes: int = Field(..., description="Uploaded container size in bytes")
    bitrate_bps: int | None = Field(None, description="Average container bitrate in bits per second")
    video_codec: str
    profile: str | None = None
    level: int | None = Field(None, description="Codec level as reported by ffprobe")
    width: int | None = None
    height: int | None = None
    fps: float | None = Field(None, description="Average frame rate in frames per second")
    pixel_format: str | None = None
    audio_codec: str | None = None


class VideoTrackOutput(BaseModel):
    index: int
    type: str
    codec: str


class VideoTracksOutput(BaseModel):
    track_count: int
    tracks: list[VideoTrackOutput]


class GOPFrame(BaseModel):
    index: int
    type: str
    size_bytes: int


class GOPStats(BaseModel):
    total_frames: int
    total_size_bytes: int
    counts: dict[str, int]
    average_size_bytes: dict[str, float | None]


class GOPExplorerOutput(BaseModel):
    g: int
    bf: int
    summary: GOPStats
    frames: list[GOPFrame]
