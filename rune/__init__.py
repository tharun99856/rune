"""Rune: describe the algorithm; the compiler chooses the implementation, and
proves it. `import rune` gives the embedding API; see README, "Use it from
Python"."""

from rune.api import (
    Decision,
    Program,
    Proof,
    ProofError,
    Result,
    RuneRuntimeError,
    RuneSyntaxError,
    compile,
    run,
)
from rune.judge import CheckReport, UnsupportedShape, check

__version__ = "0.2.0"
