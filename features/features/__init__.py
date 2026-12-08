"""Minotaur Maze shared feature extraction (SRS FR-M-23, Appendix A).

Imported by both the trainer (``model/``) and the minotaur service
(``minotaur/``), so training and serving compute features with the same
code. Modules:

* ``schema``: the feature names, their order and the schema fingerprint;
* ``extract``: ``FeatureExtractor``, one feature row per decision;
* ``replay``: the observation track of every tick of a logged game;
* ``predictor``: loading a trained model, and the nearest-exit baseline.
"""

__version__ = "0.1.0"
