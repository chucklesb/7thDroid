#!/usr/bin/env python3
"""Write an animated GIF shaped like the one that crashed the app: 1200x1200, 170 frames, 50 ms each.

    python make_gif.py <dest.gif> [--size 1200] [--frames 170]

Each frame moves a few shapes over a smooth background, so the frames differ from each other
and the file has a realistic size. Needs Pillow.
"""

import argparse
import math
import random

from PIL import Image, ImageDraw


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dest")
    parser.add_argument("--size", type=int, default=1200)
    parser.add_argument("--frames", type=int, default=170)
    parser.add_argument("--delay", type=int, default=50, help="milliseconds per frame")
    args = parser.parse_args()
    size = args.size
    rng = random.Random(7)
    # A fixed, smooth backdrop (coarse noise scaled up), so the file stays a few MB like a real one.
    backdrop = Image.effect_noise((size // 40, size // 40), 60).convert("RGB").resize(
        (size, size), Image.Resampling.BICUBIC)
    colours = [tuple(rng.randrange(64, 256) for _ in range(3)) for _ in range(6)]
    frames, palette = [], None
    for i in range(args.frames):
        t = 2 * math.pi * i / args.frames
        image = backdrop.copy()
        draw = ImageDraw.Draw(image)
        for k in range(6):
            cx = size / 2 + size * 0.35 * math.cos(t * (k + 1) + k)
            cy = size / 2 + size * 0.35 * math.sin(t * (k + 2) - k)
            r = size * (0.05 + 0.02 * k)
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=colours[k])
        if palette is None:
            palette = image.quantize(colors=128, dither=Image.Dither.NONE)
        # One palette for every frame, so unchanged areas stay identical and the frames shrink.
        frames.append(image.quantize(palette=palette, dither=Image.Dither.NONE))
    frames[0].save(args.dest, save_all=True, append_images=frames[1:], duration=args.delay,
                   loop=0, optimize=True)
    print(args.dest)


if __name__ == "__main__":
    main()
