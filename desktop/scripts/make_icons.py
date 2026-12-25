"""Render the Courtside app icon (no image libraries needed: numpy + zlib).

Writes desktop/build/icon.png (1024px), desktop/build/icon.ico (the Windows engine's icon),
desktop/build/appx/ (the Microsoft Store version's icons), docs/images/store/icon-300.png (its Store
page's) and web/public/icon-192.png / icon-512.png.
Usage: python desktop/scripts/make_icons.py
"""

import struct
import zlib
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
INK = np.array([0x15, 0x16, 0x1A]) / 255
ORANGE = np.array([0xE2, 0x53, 0x1F]) / 255


def render(size: int, ss: int = 4) -> np.ndarray:
    n = size * ss
    y, x = np.mgrid[0:n, 0:n] / n * 64  # icon is designed on a 64-unit grid
    img = np.zeros((n, n, 4))
    # Rounded square background (radius 12).
    r = 12
    cx = np.clip(x, r, 64 - r)
    cy = np.clip(y, r, 64 - r)
    bg = (x - cx) ** 2 + (y - cy) ** 2 <= r * r
    img[bg, :3] = INK
    img[bg, 3] = 1
    d = np.hypot(x - 32, y - 32)
    ball = np.abs(d - 19) <= 2.0
    seams = ((np.abs(y - 32) <= 1.5) | (np.abs(x - 32) <= 1.5)) & (d <= 19)
    # Curved seams: arcs of circles centred far left/right.
    arc_l = (np.abs(np.hypot(x - 2.5, y - 32) - 19.5) <= 1.5) & (d <= 19)
    arc_r = (np.abs(np.hypot(x - 61.5, y - 32) - 19.5) <= 1.5) & (d <= 19)
    mark = (ball | seams | arc_l | arc_r) & bg
    img[mark, :3] = ORANGE
    # Downsample (anti-alias).
    img = img.reshape(size, ss, size, ss, 4).mean(axis=(1, 3))
    rgb = np.where(img[..., 3:4] > 0, img[..., :3] / np.maximum(img[..., 3:4], 1e-9), 0)
    out = np.concatenate([rgb, img[..., 3:4]], axis=2)
    return (np.clip(out, 0, 1) * 255).astype(np.uint8)


def png(rgba: np.ndarray) -> bytes:
    h, w, _ = rgba.shape
    raw = b"".join(b"\x00" + rgba[i].tobytes() for i in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    head = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
    return head + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def ico(sizes: tuple[int, ...]) -> bytes:
    """A Windows icon file: a table of sizes (256 is written as 0), then each size as a PNG."""
    images = [png(render(size)) for size in sizes]
    table, start = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes)
    for size, image in zip(sizes, images):
        table += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), start)
        start += len(image)
    return table + b"".join(images)


def on_canvas(width: int, height: int, size: int) -> np.ndarray:
    """The icon at `size`, centred on a see-through canvas."""
    canvas = np.zeros((height, width, 4), dtype=np.uint8)
    top, left = (height - size) // 2, (width - size) // 2
    canvas[top : top + size, left : left + size] = render(size)
    return canvas


def store_icons() -> dict[str, bytes]:
    """The Microsoft Store package's icons by file name: the tiles, and the sizes the taskbar and Start use.
    Without its own, electron-builder packs Microsoft's sample icons. Tiles for sharper screens would only add
    files: electron-builder indexes them in a way Windows reads from a bundle of packages, not from one."""
    tiles = {  # width, height and the icon's share of the height
        "StoreLogo": (50, 50, 1),
        "Square44x44Logo": (44, 44, 1),
        "SmallTile": (71, 71, 0.75),
        "Square150x150Logo": (150, 150, 0.6),
        "Wide310x150Logo": (310, 150, 0.6),
        "LargeTile": (310, 310, 0.6),
    }
    files = {f"{name}.png": png(on_canvas(w, h, round(h * share))) for name, (w, h, share) in tiles.items()}
    for size in (16, 24, 32, 48, 256):
        icon = png(render(size))
        # Unplated: on the taskbar and in Start, without a colored square behind it, in dark and light mode.
        for form in ("", "_altform-unplated", "_altform-lightunplated"):
            files[f"Square44x44Logo.targetsize-{size}{form}.png"] = icon
    return files


if __name__ == "__main__":
    (ROOT / "desktop" / "build" / "icon.png").write_bytes(png(render(1024, 2)))
    (ROOT / "desktop" / "build" / "icon.ico").write_bytes(ico((16, 24, 32, 48, 64, 128, 256)))
    (ROOT / "desktop" / "build" / "appx").mkdir(exist_ok=True)
    for name, image in store_icons().items():
        (ROOT / "desktop" / "build" / "appx" / name).write_bytes(image)
    (ROOT / "docs" / "images" / "store" / "icon-300.png").write_bytes(png(render(300)))
    (ROOT / "web" / "public" / "icon-512.png").write_bytes(png(render(512)))
    (ROOT / "web" / "public" / "icon-192.png").write_bytes(png(render(192)))
    print("icons written")
