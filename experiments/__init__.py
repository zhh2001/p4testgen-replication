"""Seed selection for the P4Testgen path selection experiments."""

import random


def archive_seeds():
    """Reconstruct the ten seeds drawn by the archived 64-bit Python driver."""
    generator = random.Random(0)
    return tuple(generator.randrange(2**63) for _ in range(10))
