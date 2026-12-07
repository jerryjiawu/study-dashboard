"""Makes icon.ico from the project's pixel-art icon.png."""

from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
img = Image.open(HERE.parent / "icon.png").convert("RGBA")
img = img.crop(img.getbbox())
side = max(img.size)
square = Image.new("RGBA", (side, side))
square.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
# Upscale with hard pixel edges first, so every size stays crisp.
big = square.resize((side * 16, side * 16), Image.NEAREST)
sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
frames = [big.resize((n, n), Image.BOX) for n in sizes]
frames[-1].save(HERE / "icon.ico", sizes=[(n, n) for n in sizes], append_images=frames[:-1])
