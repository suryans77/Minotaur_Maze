# minotaur/model/

Where a trained exit predictor is placed **at build time** to be baked into
the `minotaur` image at `/opt/minotaur/model` (`MODEL_DIR`). Never committed:
everything here except this file is git-ignored, and models are versioned as
images (`minotaur:model-<build>`, SRS FR-M-13).

| File | Written by | What |
|---|---|---|
| `model.txt` | `python -m trainer train` (`model/`) | LightGBM text model |
| `metadata.json` | the trainer and the gates | version, commit, build, data window, rows, feature schema, hyperparameters, metrics, gate results |

* **Model pipeline** (`Jenkinsfile.model`): copies a model that passed every
  gate here and builds `minotaur:model-<build>`.
* **App pipeline** (`Jenkinsfile`): copies here the model the cluster is
  serving (from the deployed image), so an app build keeps the production
  model.
* **Empty**: the image serves the rule-based Minotaur (Phase 2 behaviour).

A model here that does not load (wrong feature schema, corrupt file) stops
the service at startup, so the pod never becomes ready (FR-D-17).
