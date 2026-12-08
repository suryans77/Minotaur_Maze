"""Other exit models on the same data (one round's dataset): LightGBM settings
and a multinomial logistic regression (numpy/scipy, missing values as 0 plus a
missing flag, standardised, L2). Each is scored with the committed policy on
1,000 games (seed 500000) and by exit accuracy on the held-out games.

usage (from model/): alt_models.py DATASET OUT_DIR
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

import trainer.paths  # noqa: F401
from features.extract import FeatureExtractor
from features.schema import EXIT_COUNT
from mazecore.intercept import ExitPrediction, InterceptPolicy
from mazecore.maze import load_level
from mazecore.settings import load_rule_settings
from trainer.config import load_config
from trainer.data import load_dataset, split
from trainer.evaluate import checkpoint_accuracy, replay
from trainer.train import train, training_rows

from rounds import score


class Logistic:
    model_version = "model-logistic"

    def __init__(self, extractor, l2=1.0):
        self.extractor, self.l2 = extractor, l2

    def _design(self, rows):
        x = np.asarray(rows, dtype=np.float64)
        miss = np.isnan(x)
        x = np.where(miss, 0.0, x)
        return np.hstack([x, miss[:, self.miss_cols].astype(np.float64)])

    def fit(self, rows, labels, weights):
        x = np.asarray(rows, dtype=np.float64)
        self.miss_cols = np.where(np.isnan(x).any(axis=0))[0]
        x = self._design(rows)
        self.mu, self.sd = x.mean(axis=0), x.std(axis=0) + 1e-9
        x = (x - self.mu) / self.sd
        x = np.hstack([x, np.ones((len(x), 1))])
        y = np.eye(EXIT_COUNT)[labels]
        w = np.asarray(weights)[:, None]
        d = x.shape[1]

        def loss(theta):
            b = theta.reshape(d, EXIT_COUNT)
            z = x @ b
            z -= z.max(axis=1, keepdims=True)
            p = np.exp(z)
            p /= p.sum(axis=1, keepdims=True)
            nll = -(w * y * np.log(p + 1e-12)).sum() / w.sum()
            grad = x.T @ (w * (p - y)) / w.sum()
            reg = self.l2 / len(x)
            return nll + 0.5 * reg * (b[:-1] ** 2).sum(), (grad + reg * np.vstack([b[:-1], 0 * b[-1:]])).ravel()

        res = minimize(loss, np.zeros(d * EXIT_COUNT), jac=True, method="L-BFGS-B", options={"maxiter": 500})
        self.b = res.x.reshape(d, EXIT_COUNT)
        return self

    def probabilities(self, rows):
        x = (self._design(rows) - self.mu) / self.sd
        z = np.hstack([x, np.ones((len(x), 1))]) @ self.b
        z -= z.max(axis=1, keepdims=True)
        p = np.exp(z)
        return p / p.sum(axis=1, keepdims=True)

    def predict(self, track, tick, minotaur):
        p = self.probabilities([self.extractor.extract(track, tick, minotaur)])[0]
        best = max(range(EXIT_COUNT), key=lambda i: (p[i], -i))
        return ExitPrediction(best, round(float(p[best]), 4), tuple(float(v) for v in p))


def evaluate(name, pred, level, rules, test):
    t = time.time()
    table = checkpoint_accuracy(test, {"m": pred})["m"]
    row = {"model": name, "ml_1000": score(level, rules, InterceptPolicy(level, rules, pred), 500, 500000),
           "exit_acc": {p: table[p]["accuracy"] for p in (10, 30, 50, 70, 90)}, "seconds": round(time.time() - t, 1)}
    print(json.dumps(row), flush=True)


def main():
    from features.predictor import LightGBMExitPredictor

    ds, out = load_dataset(Path(sys.argv[1])), Path(sys.argv[2])
    level, rules, config = load_level(), load_rule_settings(), load_config()
    test = [replay(g) for g in split(ds, "test")]
    variants = {
        "lgbm-committed (15 leaves, 300 rounds)": {},
        "lgbm-7-leaves": {"num_leaves": 7},
        "lgbm-31-leaves-600-rounds": {"num_leaves": 31, "rounds": 600},
        "lgbm-lr0.1": {"learning_rate": 0.1},
    }
    for name, change in variants.items():
        cfg = json.loads(json.dumps(config))
        if "rounds" in change:
            cfg["training"]["num_boost_round"] = change.pop("rounds")
        cfg["training"]["hyperparameters"].update(change)
        d = out / name.split(" ")[0]
        train(ds, cfg, level, rules, d, build="p4c-alt", commit="explore", log=lambda m: None)
        evaluate(name, LightGBMExitPredictor.load(d, level, rules), level, rules, test)
    extractor = FeatureExtractor(level, rules)
    rows, labels, weights = training_rows(split(ds, "train"), extractor, True)
    for l2 in (1.0, 100.0):
        evaluate(f"logistic-l2-{l2:g}", Logistic(extractor, l2).fit(rows, labels, weights), level, rules, test)


if __name__ == "__main__":
    main()
