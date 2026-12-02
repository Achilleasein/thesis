"""Draw the application icon and save it in the formats each OS wants.

In plain words: the icon is four bars, like four beats of a 4/4 bar. The
first one, the downbeat, is taller and red; the other three are white. It is
drawn with code (Pillow) instead of in a paint program, so it can be changed
by editing a few numbers here and running:

    python packaging/icon/make_icon.py

Output, next to this file:

    icon.png    1024x1024, the master copy; also the window icon (Tk)
    icon.ico    Windows executable icon (16-256 px inside one file)
    icon.icns   macOS app bundle icon

The colours are the window's own accent colours (GUI/palette.py).
"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SIZE = 1024
SCALE = 4                     # draw 4x larger, then shrink: smooth edges

BACKGROUND = "#154360"        # palette accent (light theme)
BAR = "#FFFFFF"
DOWNBEAT = "#FF7070"          # palette "mark" (dark theme): readable on the blue
CORNER = 0.22                 # rounded-square corner radius, share of the size
MARGIN = 0.08                 # transparent space around the square (macOS style)

# Four beats: (height as a share of the drawing area, colour). Beat 1 accented.
BARS = [(0.62, DOWNBEAT), (0.36, BAR), (0.46, BAR), (0.36, BAR)]


def draw(size: int = SIZE) -> Image.Image:
    """The icon at ``size`` pixels square, with a transparent margin."""
    big = size * SCALE
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    m = int(big * MARGIN)
    d.rounded_rectangle([m, m, big - m, big - m], radius=int(big * CORNER), fill=BACKGROUND)

    # Bars stand on a common baseline, centred horizontally.
    inner = big - 2 * m
    bar_w = inner * 0.12
    gap = inner * 0.07
    total = len(BARS) * bar_w + (len(BARS) - 1) * gap
    x = (big - total) / 2
    baseline = m + inner * 0.80
    for height, colour in BARS:
        top = baseline - inner * height
        d.rounded_rectangle([x, top, x + bar_w, baseline], radius=bar_w / 2, fill=colour)
        x += bar_w + gap

    return img.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    """Write icon.png, icon.ico and icon.icns."""
    master = draw()
    master.save(HERE / "icon.png")
    master.save(HERE / "icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    master.save(HERE / "icon.icns")
    print("wrote icon.png, icon.ico, icon.icns in", HERE)


if __name__ == "__main__":
    main()
