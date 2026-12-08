"""Generate Smart Photo Studio application icons."""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


_OUTPUT_SIZE = 512
_MASTER_SIZE = 1024
_ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def _gradient(size: tuple[int, int], start: tuple[int, int, int],
              end: tuple[int, int, int]) -> Image.Image:
    width, height = size
    strip = Image.new("RGBA", (width, 1))
    draw = ImageDraw.Draw(strip)
    for x in range(width):
        ratio = x / max(1, width - 1)
        color = tuple(round(a + (b - a) * ratio) for a, b in zip(start, end))
        draw.point((x, 0), fill=(*color, 255))
    return strip.resize((width, height), Image.Resampling.BILINEAR)


def _polar_point(center: tuple[float, float], radius: float,
                 angle: float) -> tuple[float, float]:
    radians = math.radians(angle)
    return (
        center[0] + radius * math.cos(radians),
        center[1] + radius * math.sin(radians),
    )


def _star_points(center: tuple[float, float], outer_radius: float,
                 inner_radius: float) -> list[tuple[float, float]]:
    points = []
    for index in range(8):
        radius = outer_radius if index % 2 == 0 else inner_radius
        points.append(_polar_point(center, radius, -90 + index * 45))
    return points


def _render_master_icon() -> Image.Image:
    size = (_MASTER_SIZE, _MASTER_SIZE)
    center = (_MASTER_SIZE / 2, _MASTER_SIZE / 2)
    icon = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(icon)

    draw.rounded_rectangle(
        (42, 42, 982, 982),
        radius=226,
        fill="#0B0F19",
    )

    border_mask = Image.new("L", size, 0)
    border_draw = ImageDraw.Draw(border_mask)
    border_draw.rounded_rectangle((42, 42, 982, 982), radius=226, fill=255)
    border_draw.rounded_rectangle((62, 62, 962, 962), radius=208, fill=0)
    border = _gradient(size, (37, 99, 235), (56, 189, 248))
    border.putalpha(border_mask)
    icon.alpha_composite(border)

    glow = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((188, 188, 836, 836), fill=(37, 99, 235, 92))
    icon.alpha_composite(glow.filter(ImageFilter.GaussianBlur(58)))

    lens_back = Image.new("RGBA", size, (0, 0, 0, 0))
    lens_draw = ImageDraw.Draw(lens_back)
    lens_draw.ellipse((192, 192, 832, 832), fill=(11, 24, 48, 255))
    icon.alpha_composite(lens_back)

    ring_mask = Image.new("L", size, 0)
    ImageDraw.Draw(ring_mask).ellipse((190, 190, 834, 834), outline=255, width=18)
    ring = _gradient(size, (37, 99, 235), (56, 189, 248))
    ring.putalpha(ring_mask)
    icon.alpha_composite(ring)

    blade_gradient = _gradient(size, (29, 78, 216), (56, 189, 248))
    blade_center = center
    outer_radius = 278
    inner_radius = 124
    for index in range(6):
        angle = -90 + index * 60
        blade_points = [
            _polar_point(blade_center, outer_radius, angle - 27),
            _polar_point(blade_center, outer_radius, angle + 27),
            _polar_point(blade_center, inner_radius, angle + 8),
            _polar_point(blade_center, inner_radius, angle - 20),
        ]
        blade_mask = Image.new("L", size, 0)
        ImageDraw.Draw(blade_mask).polygon(blade_points, fill=255)
        blade = blade_gradient.copy()
        blade.putalpha(blade_mask)
        icon.alpha_composite(blade)
        ImageDraw.Draw(icon).line(
            blade_points + [blade_points[0]],
            fill=(125, 211, 252, 210),
            width=5,
            joint="curve",
        )

    aperture_points = [
        _polar_point(center, 130, -90 + index * 60) for index in range(6)
    ]
    ImageDraw.Draw(icon).polygon(
        aperture_points,
        fill=(7, 16, 31, 255),
        outline=(56, 189, 248, 255),
        width=8,
    )

    sparkle_center = (704, 340)
    sparkle_glow = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(sparkle_glow).ellipse(
        (sparkle_center[0] - 94, sparkle_center[1] - 94,
         sparkle_center[0] + 94, sparkle_center[1] + 94),
        fill=(56, 189, 248, 150),
    )
    icon.alpha_composite(sparkle_glow.filter(ImageFilter.GaussianBlur(34)))
    sparkle = _star_points(sparkle_center, 82, 16)
    ImageDraw.Draw(icon).polygon(
        sparkle,
        fill=(235, 252, 255, 255),
        outline=(125, 211, 252, 255),
    )
    ImageDraw.Draw(icon).ellipse(
        (sparkle_center[0] - 7, sparkle_center[1] - 7,
         sparkle_center[0] + 7, sparkle_center[1] + 7),
        fill=(255, 255, 255, 255),
    )

    return icon


def ensure_app_icons(assets_dir: str | Path | None = None) -> tuple[Path, Path]:
    """Create missing PNG and multi-size ICO assets and return their paths."""
    assets = Path(assets_dir) if assets_dir else Path(__file__).resolve().parent.parent / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    png_path = assets / "app_icon.png"
    ico_path = assets / "app_icon.ico"

    if png_path.is_file() and ico_path.is_file():
        return png_path, ico_path

    master = _render_master_icon()
    if not png_path.is_file():
        master.resize(
            (_OUTPUT_SIZE, _OUTPUT_SIZE), Image.Resampling.LANCZOS
        ).save(png_path, format="PNG", optimize=True)
    if not ico_path.is_file():
        master.save(ico_path, format="ICO", sizes=_ICO_SIZES)
    return png_path, ico_path


if __name__ == "__main__":
    png, ico = ensure_app_icons()
    print(f"Generated application icons:\n{png}\n{ico}")
