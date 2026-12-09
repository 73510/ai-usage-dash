"""Draw the app's small vector-style quota icon for Windows (.ico) and macOS (.icns) packaging."""
from pathlib import Path
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parents[1]


def draw(size: int, margin: int) -> Image.Image:
    # Coordinates are designed on a 256 grid; macOS icons get a wider margin.
    s = (size - 2 * margin) / 240
    at = lambda v: margin + (v - 8) * s
    icon = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(icon)
    d.rounded_rectangle((at(8), at(8), at(248), at(248)), radius=54 * s, fill='#161821')
    for x, top, color in [(52,130,'#d97757'), (108,84,'#7c9cf5'), (164,52,'#10a37f')]:
        d.rounded_rectangle((at(x), at(top), at(x+38), at(200)), radius=10 * s, fill=color)
    return icon


draw(256, 8).save(root/'web/icon.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])
draw(1024, 100).save(root/'web/icon.icns')
