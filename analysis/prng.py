"""A random number generator that is specified, not inherited: SplitMix64 (Steele, Lea and Flood, 2014), in integer arithmetic.

The analysis' bootstrap must give the same draws on every machine, every Python and every run (specs/008-outcomes OUT-I5 S2), so it does
not use the interpreter's `random` module, whose algorithms may change between versions. `below(n)` is unbiased (rejection sampling).
"""

from __future__ import annotations

MASK = (1 << 64) - 1
GAMMA = 0x9E3779B97F4A7C15


class SplitMix64:
    def __init__(self, seed: int) -> None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("a seed is an integer")
        self._state = seed & MASK

    def next(self) -> int:
        self._state = (self._state + GAMMA) & MASK
        z = self._state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def below(self, n: int) -> int:
        """A uniform integer in [0, n)."""
        if n < 1:
            raise ValueError("below(n) needs n of at least 1")
        limit = ((MASK + 1) // n) * n
        while True:
            value = self.next()
            if value < limit:
                return value % n
