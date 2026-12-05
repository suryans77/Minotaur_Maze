"""Minotaur Maze shared core (SRS Appendix A).

One implementation of what the game server, the minotaur service and the sim
bots must agree on: the level and its validation (``maze``, ``graph``), the
rule settings (``settings``), movement legality (``movement``), line of sight
and hearing (``perception``), the gameplay configuration fingerprint
(``confighash``), the rule-based Minotaur (``policy``), and the Appendix B
event envelope (``eventlog``, ``buildinfo``).
"""

__version__ = "0.1.0"
