"""What build this process is running, read once from the environment.

The Docker image bakes these in at build time (``ARG`` -> ``ENV``), so the
values travel with the image tag rather than with the Kubernetes manifest
(SRS 2.4, FR-D-24): the build number shown on the page is always the build
that produced the running code.

==================  =========================================  ==========
Variable            Meaning                                    Default
==================  =========================================  ==========
``BUILD_NUMBER``    Jenkins build number; also the image tag   ``dev``
``GIT_COMMIT``      Commit the image was built from            ``unknown``
``MODEL_VERSION``   Minotaur model version (FR-G-14); none     ``none``
                    exists before Phase 4
==================  =========================================  ==========
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

COMMIT_LENGTH = 12


@dataclass(frozen=True)
class BuildInfo:
    build: str
    commit: str
    model_version: str

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> BuildInfo:
        env = os.environ if env is None else env
        return cls(
            build=env.get("BUILD_NUMBER", "").strip() or "dev",
            commit=(env.get("GIT_COMMIT", "").strip() or "unknown")[:COMMIT_LENGTH],
            model_version=env.get("MODEL_VERSION", "").strip() or "none",
        )
