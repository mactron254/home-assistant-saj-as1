"""Tests for the images that Home Assistant shows for the integration."""

from pathlib import Path

from PIL import Image
import pytest

BRAND = Path(__file__).parents[1] / "custom_components" / "saj_as1" / "brand"


@pytest.mark.parametrize(
    ("name", "size", "frame"),
    [
        ("logo.png", None, 8),
        ("icon.png", (256, 256), 2),
        ("icon@2x.png", (512, 512), 4),
    ],
)
def test_the_logo_keeps_its_white_frame(
    name: str, size: tuple[int, int] | None, frame: int
) -> None:
    """Without the frame, the letters look cut off on a dark background."""
    with Image.open(BRAND / name) as file:
        image = file.convert("RGBA")
    if size is not None:
        assert image.size == size

    drawn = image.crop(image.getchannel("A").getbbox())
    width, height = drawn.size
    for edge in (
        (0, 0, width, frame),
        (0, height - frame, width, height),
        (0, 0, frame, height),
        (width - frame, 0, width, height),
    ):
        darkest = min(drawn.crop(edge).tobytes())
        assert darkest >= 250, f"{name} is not white at {edge}"
