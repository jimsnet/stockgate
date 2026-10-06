from __future__ import annotations

import io

import pytest
from PIL import Image

from wms_platform.images import (
    MAX_SOURCE_SIDE,
    ImageDimensions,
    ImageTooLarge,
    InvalidImage,
    UnsupportedImage,
    process_image,
)


def encode(fmt: str, size: tuple[int, int] = (300, 120), mode: str = "RGB", **save: object) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, (10, 120, 200) if mode == "RGB" else (10, 120, 200, 128)).save(
        out, format=fmt, **save
    )
    return out.getvalue()


def decode(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_logo_formats_are_re_encoded_as_png(fmt: str) -> None:
    result = process_image("logo", encode(fmt))
    image = decode(result.data)
    assert image.format == "PNG"
    assert image.mode == "RGBA"
    assert (result.width, result.height) == image.size == (300, 120)
    assert len(result.digest) == 64


def test_large_logo_is_fitted_and_never_upscaled() -> None:
    assert decode(process_image("logo", encode("PNG", (2048, 256))).data).size == (1024, 128)
    assert decode(process_image("logo", encode("PNG", (40, 20))).data).size == (40, 20)


def test_favicon_is_fitted_and_padded_square() -> None:
    image = decode(process_image("favicon", encode("PNG", (1000, 500))).data)
    assert image.size == (256, 256)
    assert image.getpixel((0, 0))[3] == 0  # transparent padding  # type: ignore[index]
    assert image.getpixel((128, 128))[3] == 255  # type: ignore[index]


def test_favicon_accepts_ico_using_its_largest_size() -> None:
    data = encode("ICO", (64, 64), sizes=[(16, 16), (32, 32), (64, 64)])
    assert decode(process_image("favicon", data).data).size == (64, 64)


def test_ico_is_not_a_logo_and_jpeg_is_not_a_favicon() -> None:
    with pytest.raises(UnsupportedImage):
        process_image("logo", encode("ICO", (32, 32)))
    with pytest.raises(UnsupportedImage):
        process_image("favicon", encode("JPEG", (32, 32)))


def test_metadata_and_appended_payloads_are_dropped() -> None:
    exif = Image.Exif()
    exif[0x010E] = "secret description"  # ImageDescription
    source = encode("JPEG", exif=exif.tobytes()) + b"<script>alert(1)</script>"
    data = process_image("logo", source).data
    assert b"secret description" not in data
    assert b"<script>" not in data
    assert not decode(data).getexif()


def test_identical_pixels_give_the_same_digest() -> None:
    assert process_image("logo", encode("PNG")).digest == process_image("logo", encode("PNG")).digest
    assert (
        process_image("logo", encode("PNG")).digest != process_image("logo", encode("PNG", (301, 120))).digest
    )


def test_refusals() -> None:
    with pytest.raises(ImageTooLarge):
        process_image("logo", b"\0" * (2 * 1024 * 1024 + 1))
    with pytest.raises(InvalidImage):
        process_image("logo", b"")
    with pytest.raises(UnsupportedImage):
        process_image("logo", b'<svg xmlns="http://www.w3.org/2000/svg"/>')
    with pytest.raises(UnsupportedImage):
        process_image("logo", encode("GIF"))
    with pytest.raises(ImageDimensions):
        process_image("logo", encode("PNG", (15, 100)))
    with pytest.raises(ImageDimensions):
        process_image("logo", encode("PNG", (MAX_SOURCE_SIDE + 1, 16)))


def test_truncated_image_is_invalid() -> None:
    data = encode("PNG", (500, 500))
    with pytest.raises((InvalidImage, UnsupportedImage)):
        process_image("logo", data[: len(data) // 2])
