#!/usr/bin/env python3
"""Draw the site favicon: a black rounded square with a red geometric "A".

    .venv/bin/python3 scripts/make_favicon.py

Writes templates/favicon/{favicon.svg, favicon.ico, apple-touch-icon.png},
which are committed; scripts/publish_site_assets.py publishes them under
/local/, and the viewer function serves /favicon.ico and /apple-touch-icon.png
from there. Re-run only to change the design.

The "A" is polygons, not text, so it looks the same whatever fonts a machine
has. Coordinates are in a 64-unit square.
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT_DIR = Path(__file__).parent.parent / 'templates' / 'favicon'

BLACK = '#000000'
RED = '#E10600'
RADIUS = 14
# The letter, then its counter (the hole under the apex) cut back out in black.
OUTER = [(6, 56), (32, 4), (58, 56), (45, 56), (40.5, 47), (23.5, 47), (19, 56)]
COUNTER = [(27.5, 39), (36.5, 39), (32, 30)]


def points(polygon) -> str:
    return ' '.join(f'{x:g},{y:g}' for x, y in polygon)


def svg() -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="{RADIUS}" fill="{BLACK}"/>'
        f'<polygon points="{points(OUTER)}" fill="{RED}"/>'
        f'<polygon points="{points(COUNTER)}" fill="{BLACK}"/>'
        '</svg>\n')


def raster(size: int, rounded: bool = True, supersample: int = 8) -> Image.Image:
    """Drawn large and scaled down, which antialiases the edges."""
    big = size * supersample
    k = big / 64
    image = Image.new('RGBA', (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if rounded:
        draw.rounded_rectangle([0, 0, big - 1, big - 1], radius=RADIUS * k, fill=BLACK)
    else:
        draw.rectangle([0, 0, big - 1, big - 1], fill=BLACK)
    draw.polygon([(x * k, y * k) for x, y in OUTER], fill=RED)
    draw.polygon([(x * k, y * k) for x, y in COUNTER], fill=BLACK)
    return image.resize((size, size), Image.LANCZOS)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / 'favicon.svg').write_text(svg())
    # Each size drawn separately rather than downscaled from one image.
    sizes = [16, 32, 48]
    icons = [raster(s) for s in sizes]
    icons[-1].save(OUT_DIR / 'favicon.ico', sizes=[(s, s) for s in sizes],
                   append_images=icons[:-1])
    # iOS rounds the corners itself, so the touch icon is a full square.
    raster(180, rounded=False).convert('RGB').save(OUT_DIR / 'apple-touch-icon.png')
    print(f"wrote favicon.svg, favicon.ico, apple-touch-icon.png to {OUT_DIR}")


if __name__ == '__main__':
    main()
