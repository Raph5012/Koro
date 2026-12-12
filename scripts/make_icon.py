"""Draws frontend/favicon.ico (needs Pillow): a light rounded square with an open book, like the app's greys."""
from pathlib import Path
from PIL import Image, ImageDraw

out = Path(__file__).resolve().parents[1] / "frontend"
S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=56, fill=(236, 236, 236, 255))
ink = (23, 23, 23, 255)
# open book: two pages and a spine
d.rounded_rectangle((52, 72, 124, 184), radius=10, outline=ink, width=14)
d.rounded_rectangle((132, 72, 204, 184), radius=10, outline=ink, width=14)
d.line((70, 108, 106, 108), fill=ink, width=10)
d.line((70, 138, 100, 138), fill=ink, width=10)
d.line((150, 108, 186, 108), fill=ink, width=10)
d.line((150, 138, 180, 138), fill=ink, width=10)
img.save(out / "favicon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.resize((192, 192)).save(out / "icon-192.png")
print("ok")
