"""Call pictures stored as standard JPEG, and the Call Home poster in the user's language."""

from __future__ import annotations

import io

from PIL import Image, ImageStat

from custom_components.bticino_intercom.camera import BticinoCallHomeCamera, _font_draws
from custom_components.bticino_intercom.history import _is_rgb_jpeg, _standardize_stored_images, standard_jpeg


def _rgb_jpeg() -> bytes:
    """A JPEG stored as RGB, like the BTicino cloud's pictures (Adobe marker, transform 0)."""
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 120, 40)).save(out, "JPEG", quality=95, keep_rgb=True)
    return out.getvalue()


def test_an_rgb_jpeg_becomes_a_standard_one_with_the_same_colours() -> None:
    data = _rgb_jpeg()
    assert _is_rgb_jpeg(data)

    fixed = standard_jpeg(data)

    assert not _is_rgb_jpeg(fixed)
    before = ImageStat.Stat(Image.open(io.BytesIO(data)).convert("RGB")).mean
    after = ImageStat.Stat(Image.open(io.BytesIO(fixed)).convert("RGB")).mean
    assert all(abs(a - b) < 4 for a, b in zip(before, after, strict=True))


def test_a_standard_jpeg_and_other_data_are_left_alone() -> None:
    out = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(out, "JPEG")
    standard = out.getvalue()
    assert standard_jpeg(standard) is standard
    assert standard_jpeg(b"not a picture") == b"not a picture"


def test_the_pictures_already_on_disk_are_converted(tmp_path) -> None:
    folder = tmp_path / "00_03_50_c0_69_ce"
    folder.mkdir()
    (folder / "a_snapshot.jpg").write_bytes(_rgb_jpeg())
    (folder / "b_snapshot.jpg").write_bytes(standard_jpeg(_rgb_jpeg()))

    assert _standardize_stored_images(tmp_path) == 1
    assert not _is_rgb_jpeg((folder / "a_snapshot.jpg").read_bytes())
    assert _standardize_stored_images(tmp_path) == 0


def test_the_call_home_poster_uses_the_translation_when_the_font_has_it() -> None:
    from PIL import ImageFont

    font = ImageFont.load_default(size=42)
    assert _font_draws(font, "CHIAMA CASA SOLO VOCE")
    assert not _font_draws(font, "ПОЗВОНИТЬ ДОМОЙ")

    italian = BticinoCallHomeCamera._generate_poster("CHIAMA CASA", "SOLO VOCE")
    russian = BticinoCallHomeCamera._generate_poster("ПОЗВОНИТЬ ДОМОЙ", "ТОЛЬКО ГОЛОС")
    english = BticinoCallHomeCamera._generate_poster()
    assert italian != english, "the Italian text is drawn"
    assert russian == english, "a text the font cannot draw falls back to English"
