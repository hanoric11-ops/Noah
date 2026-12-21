"""Regenerate Noah's synthetic speaker-test WAV; no assets or audio inputs needed."""
from __future__ import annotations

import argparse
import math
from pathlib import Path
import struct
import wave

RATE = 48_000
FREQUENCY = 440
FADE = RATE // 50
AMPLITUDE = 11_468


def generate(output: Path) -> None:
    with wave.open(str(output), 'wb') as wav:
        wav.setparams((2, 2, RATE, 0, 'NONE', 'not compressed'))
        pcm = bytearray()
        for i in range(RATE):
            edge = min(i, RATE - 1 - i, FADE) / FADE
            sample = round(AMPLITUDE * edge * math.sin(math.tau * FREQUENCY * i / RATE))
            pcm.extend(struct.pack('<hh', sample, sample))
        wav.writeframes(pcm)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    generate(parser.parse_args().output)
