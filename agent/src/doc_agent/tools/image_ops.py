"""Deterministic image operations (Pillow) and image preparation for the vision model."""

import base64
import io
from typing import Annotated, Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from doc_agent.ingest.safety import MAX_IMAGE_PIXELS

VISION_MAX_SIDE = 1536
_OUTPUT_FORMATS = {"png": "PNG", "jpeg": "JPEG", "webp": "WEBP"}


class Resize(BaseModel):
    """Resize to an exact size, or scale both sides by a factor."""

    op: Literal["resize"] = "resize"
    width: int | None = Field(default=None, ge=1, le=10_000)
    height: int | None = Field(default=None, ge=1, le=10_000)
    scale: float | None = Field(default=None, gt=0, le=8)


class Crop(BaseModel):
    """Crop to the box (left, top, right, bottom) in pixels."""

    op: Literal["crop"] = "crop"
    left: int = Field(ge=0)
    top: int = Field(ge=0)
    right: int = Field(gt=0)
    bottom: int = Field(gt=0)


class Rotate(BaseModel):
    """Rotate counter-clockwise by degrees; the canvas grows to fit."""

    op: Literal["rotate"] = "rotate"
    degrees: float


class Flip(BaseModel):
    """Mirror the image."""

    op: Literal["flip"] = "flip"
    direction: Literal["horizontal", "vertical"]


class Grayscale(BaseModel):
    """Convert to grayscale."""

    op: Literal["grayscale"] = "grayscale"


class Convert(BaseModel):
    """Change the output format."""

    op: Literal["convert"] = "convert"
    format: Literal["png", "jpeg", "webp"]


ImageOp = Annotated[Resize | Crop | Rotate | Flip | Grayscale | Convert, Field(discriminator="op")]


def apply_image_ops(data: bytes, ops: list[ImageOp]) -> bytes:
    """Apply ``ops`` in order. Raises ``ValueError`` for an impossible operation."""
    with Image.open(io.BytesIO(data)) as source:
        output_format = (source.format or "PNG").upper()
        image = source.copy()
    for op in ops:
        if isinstance(op, Convert):
            output_format = _OUTPUT_FORMATS[op.format]
        else:
            image = _apply(image, op)
        if image.width * image.height > MAX_IMAGE_PIXELS:
            raise ValueError("resulting image would be too large")
    return _encode(image, output_format)


def _apply(image: Image.Image, op: Resize | Crop | Rotate | Flip | Grayscale) -> Image.Image:
    if isinstance(op, Resize):
        return image.resize(_target_size(image, op))
    if isinstance(op, Crop):
        if op.right <= op.left or op.bottom <= op.top:
            raise ValueError("crop box must have right > left and bottom > top")
        if op.right > image.width or op.bottom > image.height:
            raise ValueError(f"crop box exceeds the image size {image.width}x{image.height}")
        return image.crop((op.left, op.top, op.right, op.bottom))
    if isinstance(op, Rotate):
        return image.rotate(op.degrees, expand=True)
    if isinstance(op, Flip):
        return ImageOps.mirror(image) if op.direction == "horizontal" else ImageOps.flip(image)
    return ImageOps.grayscale(image)


def _target_size(image: Image.Image, op: Resize) -> tuple[int, int]:
    if op.scale is not None:
        return max(1, round(image.width * op.scale)), max(1, round(image.height * op.scale))
    if op.width is not None and op.height is not None:
        return op.width, op.height
    # One side given: keep the aspect ratio.
    if op.width is not None:
        return op.width, max(1, round(image.height * op.width / image.width))
    if op.height is not None:
        return max(1, round(image.width * op.height / image.height)), op.height
    raise ValueError("resize needs width, height or scale")


def _encode(image: Image.Image, output_format: str) -> bytes:
    if output_format == "JPEG" and image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, format=output_format)
    return buffer.getvalue()


def to_vision_data_url(data: bytes) -> str:
    """PNG data URL of the image, downscaled so its longest side is at most VISION_MAX_SIDE."""
    with Image.open(io.BytesIO(data)) as source:
        image = source.copy()
    image.thumbnail((VISION_MAX_SIDE, VISION_MAX_SIDE))
    if image.mode not in ("RGB", "RGBA", "L"):
        image = image.convert("RGBA")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
