#!/usr/bin/env python3
"""Génère icons/icon16.png, icon48.png, icon128.png sans dépendance (zlib + struct).

Dessin : carré arrondi indigo avec une coche blanche. Usage : python3 tools/make_icons.py
"""
import math
import struct
import zlib
from pathlib import Path

BG = (79, 70, 229)      # indigo
FG = (255, 255, 255)    # blanc
SS = 4                  # sur-échantillonnage (anti-crénelage)


def _in_round_rect(x: float, y: float, r: float) -> bool:
    """Carré arrondi unité [0,1]² avec rayon r."""
    if not (0 <= x <= 1 and 0 <= y <= 1):
        return False
    cx = min(max(x, r), 1 - r)
    cy = min(max(y, r), 1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def _dist_segment(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _pixel(x: float, y: float):
    """Retourne (r,g,b,a) 0-255 pour un point en coordonnées unité."""
    if not _in_round_rect(x, y, 0.22):
        return (0, 0, 0, 0)
    w = 0.075  # demi-épaisseur de la coche
    d = min(_dist_segment(x, y, 0.27, 0.54, 0.43, 0.70), _dist_segment(x, y, 0.43, 0.70, 0.74, 0.32))
    return (*(FG if d <= w else BG), 255)


def render(size: int) -> bytes:
    rows = []
    for j in range(size):
        row = bytearray([0])  # filtre PNG « None »
        for i in range(size):
            acc = [0, 0, 0, 0]
            for sj in range(SS):
                for si in range(SS):
                    r, g, b, a = _pixel((i + (si + .5) / SS) / size, (j + (sj + .5) / SS) / size)
                    acc[0] += r * a; acc[1] += g * a; acc[2] += b * a; acc[3] += a  # alpha pré-multiplié
            n = SS * SS
            a = acc[3] / n
            if acc[3] == 0:
                row += bytes((0, 0, 0, 0))
            else:
                row += bytes((round(acc[0] / acc[3]), round(acc[1] / acc[3]), round(acc[2] / acc[3]), round(a)))
        rows.append(bytes(row))
    raw = b''.join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 9))
            + chunk(b'IEND', b''))


def main() -> None:
    out = Path(__file__).resolve().parent.parent / 'icons'
    out.mkdir(exist_ok=True)
    for s in (16, 48, 128):
        (out / f'icon{s}.png').write_bytes(render(s))
        print('écrit', out / f'icon{s}.png')


if __name__ == '__main__':
    main()
