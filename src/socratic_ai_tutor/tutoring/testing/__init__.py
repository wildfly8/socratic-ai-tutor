"""Test support of the tutoring context (specs/001-tutoring plan.md, "As built"): in-memory fakes of the neighbours' ports, the scripted
models and test ports of the turn graph, the golden world's curriculum, and the world that wires the real application over them.

It is not an adapter and no production code imports it: the learner gate, the guard, the safe-response script, the progress and held-out
queries are the neighbours' own (`004`, `005`, `002`, `008`), the models are the platform's, and a composition root wires those. What is
here stands in for them in the tests of the application layer, in the process-invariant evidence, and in `adapters/golden_harness.py`,
which plays the golden scenarios of `007-evaluation` on the real application. A module here may take a learner's words (a guard double
reads a transcript): family's scan of the adapters (FAM-P2 S3) would rightly flag that in `adapters/`, where a function that takes learner
data takes the gate's token. Synthetic data only.
"""
