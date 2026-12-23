# Corgi Astronaut Slurping Ramen in Zero Gravity

[![make.fun · u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8](https://make.fun/badge/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8.svg)](https://make.fun/bounty/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8)
[![rank](https://make.fun/badge/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/atu098/corgi-ramen-image/rank.svg)](https://make.fun/bounty/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/leaderboard)
[![reward](https://make.fun/badge/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8/atu098/corgi-ramen-image/reward.svg)](https://make.fun/bounty/u-anhtan7d123-corgi-astronaut-slurping-ramen-in-zero-f73bc4e8)

A cheerful corgi in a tiny astronaut suit floats beside a porthole window
overlooking Earth, mid-slurp on a cup of instant ramen. The noodles loop
upward in ribbons, broth hangs in spheres, and a halved egg, a narutomaki
and a slice of chashu drift away — dinner in zero gravity is hard work.

## How it works

`main.py` is pure Python standard library: a small scanline rasteriser
(span fills for ellipses, polygons, thick paths and arcs) draws the whole
scene into an RGB bytearray, and a hand-rolled PNG encoder (`zlib` +
`struct`) writes it out. No PIL, no image assets, fully deterministic.

## Run

```sh
python3 main.py            # writes /output/entry.png
MAKEFUN_OUTPUT_DIR=/tmp/out python3 main.py
```

Output: 1024×1024 PNG, well under 1 MiB.
