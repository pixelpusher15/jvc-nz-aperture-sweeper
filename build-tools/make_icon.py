"""Draws icon.ico and docs/icon.png: a six-blade lens iris, redrawn for each size so the small ones stay clear."""
import math, os
from PIL import Image, ImageDraw
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLADES = ((86, 167, 247), (60, 142, 232), (41, 118, 207), (30, 97, 180), (41, 118, 207), (60, 142, 232))     # lit from the top left
DARK, LIGHT = (13, 20, 31), (255, 246, 219)

def iris(size):
    k = 8 if size < 128 else 4; n = size * k; c = n / 2; small = size <= 24
    im = Image.new('RGBA', (n, n), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    R = c - k * .25; ring = n * (.06 if small else .05); B = R - ring          # the barrel, and where the blades end
    gap = max(k * 1.0, n * .022); hole = B * (.47 if small else .43); turn = math.radians(12)
    d.ellipse((c - R, c - R, c + R, c + R), fill=DARK + (255,))
    at = lambda a, r: (c + r * math.cos(a), c + r * math.sin(a))
    V = [at(turn + i * math.pi / 3, hole) for i in range(6)]                   # corners of the opening
    def out(p, q):
        """from p through q, on to the barrel: the edge of a blade runs along one side of the opening and past its corner"""
        ux, uy = q[0] - p[0], q[1] - p[1]; l = math.hypot(ux, uy); ux, uy = ux / l, uy / l; x, y = q[0] - c, q[1] - c
        b = x * ux + y * uy; t = -b + math.sqrt(b * b - (x * x + y * y - B * B)); return q[0] + t * ux, q[1] + t * uy
    ends = [out(V[i - 1], V[i]) for i in range(6)]
    for i in range(6):
        p, q = ends[i], ends[(i + 1) % 6]; a, b = math.atan2(p[1] - c, p[0] - c), math.atan2(q[1] - c, q[0] - c)
        while b < a: b += 2 * math.pi
        arc = [at(a + (b - a) * s / 40, B) for s in range(41)]
        light = (math.cos((a + b) / 2 - math.radians(225)) + 1) / 2             # this blade's side of the light
        col = tuple(round(x + (y - x) * light) for x, y in zip(BLADES[3], BLADES[0]))
        d.polygon([V[i], *arc, V[(i + 1) % 6]], fill=col + (255,))
    for i in range(6): d.line((V[i - 1], ends[i]), fill=DARK + (255,), width=round(gap))
    d.polygon(V, fill=LIGHT + (255,)); d.line([*V, V[0], V[1]], fill=DARK + (255,), width=round(gap), joint='curve')
    return im.resize((size, size), Image.LANCZOS)

if __name__ == '__main__':
    sizes = (256, 128, 64, 48, 40, 32, 24, 20, 16); ims = [iris(s) for s in sizes]
    ims[0].save(os.path.join(ROOT, 'icon.ico'), sizes=[(s, s) for s in sizes], append_images=ims[1:])
    ims[0].save(os.path.join(ROOT, 'docs', 'icon.png'), optimize=True)
