"""Logo and favicon uploads.

Every upload is decoded and re-encoded as PNG: metadata (EXIF, GPS, comments) and anything appended to the
file are dropped, so the stored image is exactly the pixels we decoded. SVG is not accepted because an SVG
is a document that can carry script; logos are also printed on labels, which need raster images.
"""

from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError
from wms_common.errors import ProblemError

AssetKind = Literal["logo", "favicon"]

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_SOURCE_SIDE = 4096
MIN_SIDE = 16
# The pixel count is checked before decoding; this is Pillow's own bomb guard as a second line.
Image.MAX_IMAGE_PIXELS = MAX_SOURCE_SIDE * MAX_SOURCE_SIDE

ACCEPTED: dict[AssetKind, frozenset[str]] = {
    "logo": frozenset({"PNG", "JPEG", "WEBP"}),
    "favicon": frozenset({"PNG", "ICO", "WEBP"}),
}
# Longest sides of the stored image (never upscaled). The header shows the logo 32px high; labels need more.
BOUNDS: dict[AssetKind, tuple[int, int]] = {"logo": (1024, 256), "favicon": (256, 256)}


class ImageTooLarge(ProblemError):
    status, code, title = 413, "IMAGE_TOO_LARGE", "Image file too large"


class UnsupportedImage(ProblemError):
    status, code, title = 415, "UNSUPPORTED_IMAGE_TYPE", "Unsupported image type"


class InvalidImage(ProblemError):
    status, code, title = 422, "INVALID_IMAGE", "Image cannot be read"


class ImageDimensions(ProblemError):
    status, code, title = 422, "IMAGE_DIMENSIONS", "Image size out of range"


@dataclass(frozen=True)
class ProcessedImage:
    data: bytes
    width: int
    height: int
    digest: str

    content_type = "image/png"


def _formats_hint(kind: AssetKind) -> list[str]:
    return sorted(ACCEPTED[kind])


def process_image(kind: AssetKind, raw: bytes) -> ProcessedImage:
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImageTooLarge(extras={"max_bytes": MAX_UPLOAD_BYTES})
    if not raw:
        raise InvalidImage("The file is empty")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            source = Image.open(io.BytesIO(raw))
        except UnidentifiedImageError:
            raise UnsupportedImage(extras={"accepted": _formats_hint(kind)}) from None
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ImageDimensions(extras={"max_side": MAX_SOURCE_SIDE, "min_side": MIN_SIDE}) from None

        with source:
            if source.format not in ACCEPTED[kind]:
                raise UnsupportedImage(extras={"accepted": _formats_hint(kind)})
            if kind == "favicon" and source.format == "ICO":
                # an .ico holds several sizes; use the largest one
                sizes = source.info.get("sizes") or set()
                if sizes:
                    source.size = max(sizes)  # type: ignore[misc]
            width, height = source.size
            if not (MIN_SIDE <= width <= MAX_SOURCE_SIDE and MIN_SIDE <= height <= MAX_SOURCE_SIDE):
                raise ImageDimensions(extras={"max_side": MAX_SOURCE_SIDE, "min_side": MIN_SIDE})
            try:
                source.seek(0)  # animated images: first frame only
                image = ImageOps.exif_transpose(source).convert("RGBA")
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                raise InvalidImage() from None

    max_w, max_h = BOUNDS[kind]
    image.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    if kind == "favicon" and image.width != image.height:
        side = max(image.width, image.height)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.paste(image, ((side - image.width) // 2, (side - image.height) // 2))
        image = square

    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    data = out.getvalue()
    return ProcessedImage(data, image.width, image.height, hashlib.sha256(data).hexdigest())
