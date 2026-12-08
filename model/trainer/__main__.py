"""Command line for the model pipeline (``Jenkinsfile.model``) and local runs.

Run from ``model/``: ``uv run python -m trainer <command> --help``.

=============  ==============================================================
fetch          step events from Elasticsearch to a dataset file (FR-M-06/07)
simulate       a dataset file from games simulated under config/game.yaml
train        fit the exit predictor, write ``model.txt`` + ``metadata.json``
gates          quality (FR-M-10), FR-M-18 baseline check, fun (FR-M-11)
latency        HTTP load test of a running service: latency gate (FR-M-12)
verdict        print every gate; exit 1 unless all blocking gates passed
ablation       ML vs rule-based Minotaur, identical settings (FR-M-19)
sweep          catch rate per speed / sight range combination (FR-M-20)
fun-check      the app pipeline's 30-game config check (FR-D-23)
event          post ``model_trained`` or ``model_deployed`` to Logstash
=============  ==============================================================

Exit codes: 0 success; 1 a gate or check failed (the reasons are printed);
2 the command could not run (no data, bad configuration, missing model).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path

import trainer.paths  # noqa: F401  (game/ and simbots/ on sys.path)

EXIT_FAILED = 1
EXIT_UNUSABLE = 2


class Unusable(RuntimeError):
    """The command cannot run; not a gate failure."""


def _log(message: str) -> None:
    print(message, flush=True)


def _load_settings(args):
    from mazecore.maze import load_level
    from mazecore.settings import load_rule_settings

    from trainer.config import load_config

    config = load_config(args.config) if args.config else load_config()
    return config, load_level(), load_rule_settings()


def _predictor(model_dir: Path | None, level, rules):
    """The ML predictor in ``model_dir``, or ``None`` for the rule-based Minotaur."""
    from features.predictor import LightGBMExitPredictor, has_model

    if model_dir is None or not has_model(model_dir):
        return None
    return LightGBMExitPredictor.load(model_dir, level, rules)


def _policy(predictor, level, rules):
    from mazecore.intercept import InterceptPolicy
    from mazecore.policy import RuleBasedPolicy

    return RuleBasedPolicy(level, rules) if predictor is None else InterceptPolicy(level, rules, predictor)


def _require_model(model_dir: Path, level, rules):
    predictor = _predictor(model_dir, level, rules)
    if predictor is None:
        raise Unusable(f"no model in {model_dir}")
    return predictor


def _progress(label: str):
    def report(done: int, total: int) -> None:
        if done == total or done % max(1, total // 5) == 0:
            _log(f"  {label}: {done}/{total} games")

    return report


# --- commands ------------------------------------------------------------------


def cmd_fetch(args) -> int:
    from datetime import datetime

    from simbots.dataset import Elasticsearch
    from trainer.data import DataError, fetch_dataset, save_dataset, summary

    config, _, _ = _load_settings(args)
    end = datetime.fromisoformat(args.end.replace("Z", "+00:00")) if args.end else None
    try:
        es = Elasticsearch.from_env()
        dataset = fetch_dataset(es, config, end=end, log=_log)
    except DataError as exc:
        raise Unusable(f"insufficient or unusable training data: {exc}") from exc
    save_dataset(dataset, Path(args.out))
    _log(json.dumps({"window": dataset["window"], "selection": dataset["selection"], **summary(dataset)}, indent=1))
    return 0


def cmd_simulate(args) -> int:
    from trainer.data import save_dataset, summary
    from trainer.harness import InProcessDecider
    from trainer.simulate import simulate_dataset

    config, level, rules = _load_settings(args)
    cfg, data = config["simulate"], config["data"]
    predictor = _predictor(Path(args.minotaur_model), level, rules) if args.minotaur_model else None
    if args.minotaur_model and predictor is None:
        raise Unusable(f"no model in {args.minotaur_model}")
    decider = InProcessDecider(_policy(predictor, level, rules))
    games = args.games_per_style or cfg["games_per_style"]
    aimless = cfg["aimless_games_per_style"] if args.aimless_games_per_style is None else args.aimless_games_per_style
    _log(
        f"simulating {games} games x {data['purposeful_styles']} and {aimless} x {data['aimless_styles']} "
        f"against {decider.model_version} under config/game.yaml"
    )
    dataset = simulate_dataset(
        level,
        rules,
        decider,
        purposeful=data["purposeful_styles"],
        aimless=data["aimless_styles"],
        games_per_style=games,
        aimless_games_per_style=aimless,
        seed=cfg["seed"],
        split_salt=data["split_salt"],
        test_fraction=data["test_fraction"],
        progress=_progress("simulate"),
    )
    save_dataset(dataset, Path(args.out))
    _log(json.dumps({"selection": dataset["selection"], **summary(dataset)}, indent=1))
    return 0


def cmd_train(args) -> int:
    from trainer.data import load_dataset
    from trainer.train import TrainingError, train

    config, level, rules = _load_settings(args)
    if args.gate_test:
        if args.gate_test not in GATE_TESTS:
            raise Unusable(f"unknown gate test {args.gate_test!r}; known: {sorted(GATE_TESTS)}")
        description, overrides = GATE_TESTS[args.gate_test]
        _log(f"GATE TEST candidate {args.gate_test!r}: {description}. It is never published.")
        training = {**config["training"], "num_boost_round": overrides["num_boost_round"]}
        training["hyperparameters"] = {**training["hyperparameters"], **overrides["hyperparameters"]}
        config = {**config, "training": training}
    try:
        metadata = train(
            load_dataset(Path(args.dataset)),
            config,
            level,
            rules,
            Path(args.out),
            build=args.build,
            commit=args.commit,
            log=_log,
        )
    except TrainingError as exc:
        raise Unusable(str(exc)) from exc
    if args.gate_test:
        metadata["gate_test"] = args.gate_test
        from trainer.train import write_metadata

        write_metadata(Path(args.out), metadata)
    _log(
        f"trained {metadata['model_version']} on {metadata['data']['train_rows']} rows in "
        f"{metadata['training_seconds']} s -> {args.out}"
    )
    return 0


def cmd_gates(args) -> int:
    from features.predictor import BASELINE_VERSION, ModelLoadError, NearestExitPredictor

    from trainer.data import load_dataset, split
    from trainer.evaluate import checkpoint_accuracy, mean_accuracy, replay, report_table
    from trainer.gates import baseline_check, fun_gate, quality_gate, summary_lines
    from trainer.harness import InProcessDecider, catch_summary, percentile, run_games
    from trainer.train import read_metadata, write_metadata

    config, level, rules = _load_settings(args)
    model_dir = Path(args.model)
    candidate = _require_model(model_dir, level, rules)
    metadata = read_metadata(model_dir)
    baseline = NearestExitPredictor(level, rules)
    try:
        production = _predictor(Path(args.production), level, rules) if args.production else None
    except ModelLoadError as exc:
        raise Unusable(
            f"the production model cannot be scored with this feature schema ({exc}); "
            "FR-M-10 needs both on the same games"
        ) from exc
    production_version = "rule-based" if production is None else production.model_version
    dataset = load_dataset(Path(args.dataset))
    checkpoint = config["gates"]["quality"]["checkpoint"]

    _log(f"quality gate: {model_dir} against production {production_version} and {BASELINE_VERSION}")
    test_games = [replay(g) for g in split(dataset, "test")]
    tables = checkpoint_accuracy(
        test_games, {"candidate": candidate, "production": production or baseline, "baseline": baseline}
    )
    _log(report_table(tables))
    aimless = checkpoint_accuracy(
        [replay(g) for g in split(dataset, "aimless")], {"candidate": candidate, "baseline": baseline}
    )
    _log("aimless bots (adversarial evaluation, never trained on):\n" + report_table(aimless))
    quality = quality_gate(tables, checkpoint, production_version)
    floor = baseline_check(tables, checkpoint)

    fun_cfg = config["gates"]["fun"]
    decider = InProcessDecider(_policy(candidate, level, rules), record=True)
    _log(f"fun gate: {fun_cfg['games_per_style']} games x {fun_cfg['styles']} at the config/game.yaml settings")
    games = run_games(
        level,
        rules,
        decider,
        fun_cfg["styles"],
        fun_cfg["games_per_style"],
        fun_cfg["seed"],
        progress=_progress("fun gate"),
    )
    fun_summary = catch_summary(games)
    fun = fun_gate(fun_summary, fun_cfg["min_catch_rate"], fun_cfg["max_catch_rate"])
    if args.requests_out:
        Path(args.requests_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.requests_out).write_text("\n".join(decider.requests) + "\n")

    results = [quality, floor, fun]
    metadata["metrics"] = {
        **metadata.get("metrics", {}),
        "accuracy_at_gate": tables["candidate"][checkpoint]["accuracy"],
        "accuracy_mean": mean_accuracy(tables["candidate"]),
        "baseline_at_gate": tables["baseline"][checkpoint]["accuracy"],
        "production_at_gate": tables["production"][checkpoint]["accuracy"],
        "production_version": production_version,
        "gate_checkpoint_pct": checkpoint,
        "test_games": len(test_games),
        "checkpoint_accuracy": tables,
        "aimless_checkpoint_accuracy": aimless,
        "catch_rate": fun_summary["catch_rate"],
        "fun_games": fun_summary,
        "in_process_decision_p95_ms": percentile(decider.latencies_ms, 95),
    }
    metadata["gates"] = {**metadata.get("gates", {}), **{r.name: r.as_dict() for r in results}}
    write_metadata(model_dir, metadata)
    _log(summary_lines(results))
    return EXIT_FAILED if any(r.blocking and not r.passed for r in results) else 0


def cmd_latency(args) -> int:
    from trainer import loadtest
    from trainer.gates import latency_gate
    from trainer.train import read_metadata, write_metadata

    config, _, rules = _load_settings(args)
    cfg = config["gates"]["latency"]
    model_dir = Path(args.model)
    metadata = read_metadata(model_dir)
    bodies = [json.loads(line) for line in Path(args.requests).read_text().splitlines() if line.strip()]
    served = loadtest.wait_healthy(args.url, args.wait)
    if served["model_version"] != metadata["model_version"]:
        raise Unusable(f"{args.url} serves {served['model_version']}, not {metadata['model_version']}")
    requests = args.requests_count or cfg["requests"]
    games = args.games or cfg["games"]
    _log(
        f"load test: {requests} decisions from {games} concurrent games at {rules.tick_rate} ticks/s against {args.url}"
    )
    result = loadtest.run(
        args.url,
        bodies,
        requests=requests,
        games=games,
        tick_rate=rules.tick_rate,
        expect_version=metadata["model_version"],
    )
    gate = latency_gate(
        result.latencies_ms,
        cfg["p95_ms"],
        how=f"HTTP round trip, {games} concurrent games at {rules.tick_rate} ticks/s, {result.seconds} s",
        failures=result.failures,
    )
    gate.measured["games"] = games
    gate.measured["late_ticks"] = result.late_ticks
    if result.first_failure:
        gate.reasons.append(f"first failure: {result.first_failure}")
    metadata["metrics"] = {**metadata.get("metrics", {}), "latency_p95_ms": gate.measured["p95_ms"]}
    metadata["gates"] = {**metadata.get("gates", {}), "latency": gate.as_dict()}
    write_metadata(model_dir, metadata)
    _log(gate.line())
    return 0 if gate.passed else EXIT_FAILED


REQUIRED_GATES = ("quality", "fun", "latency")

# Controlled candidates for demonstrating a blocked build (Build Plan Phase 4
# gate 2) without manufacturing a failed real build: trained on the same
# data with deliberately crippled training settings, marked ``gate_test`` in
# their metadata, and always refused by ``verdict``, whatever the gates say.
GATE_TESTS = {
    "untrained": (
        "one boosting round at a negligible learning rate, so it predicts little more than the label prior",
        {"num_boost_round": 1, "hyperparameters": {"learning_rate": 1e-6}},
    ),
}
FR_M20_GAMES = 200  # games per combination the SRS asks of a full sweep


def cmd_verdict(args) -> int:
    from trainer.train import read_metadata

    metadata = read_metadata(Path(args.model))
    gates = metadata.get("gates", {})
    ok = True
    _log(f"{metadata['model_version']} (build {metadata['build']}, commit {metadata['git_commit'][:12]})")
    if metadata.get("gate_test"):
        _log(f"GATE TEST candidate ({metadata['gate_test']}): never published, whatever the gates say")
        ok = False
    for name in REQUIRED_GATES:
        gate = gates.get(name)
        if gate is None:
            _log(f"{name:<9} MISSING: the gate did not run")
            ok = False
            continue
        verdict = "PASS" if gate["passed"] else "FAIL"
        measured = ", ".join(f"{k}={v}" for k, v in gate["measured"].items() if not isinstance(v, dict | list))
        _log(f"{name:<9} {verdict:<5} {measured}")
        for reason in gate["reasons"]:
            _log(f"{'':<9} reason: {reason}")
        ok = ok and gate["passed"]
    if "baseline" in gates:
        b = gates["baseline"]
        _log(
            f"baseline  {'PASS' if b['passed'] else 'FAIL'} (FR-M-18, non-blocking): "
            f"{b['measured']['checkpoints_above_floor']}/{b['measured']['checkpoints']} checkpoints above 33.3%"
        )
    return 0 if ok else EXIT_FAILED


def _comparison(level, rules, config_section, model_dir, label, resume=None):
    from trainer.harness import InProcessDecider, catch_summary, run_games

    out = {}
    for name, predictor in (("rule_based", None), ("ml", _require_model(model_dir, level, rules))):
        decider = InProcessDecider(_policy(predictor, level, rules))
        games = run_games(
            level,
            rules,
            decider,
            config_section["styles"],
            config_section["games_per_style"],
            config_section["seed"],
            progress=_progress(f"{label} {name}"),
            settings_label={"minotaur": name},
            resume=resume,
        )
        out[name] = catch_summary(games)
    return out


def cmd_ablation(args) -> int:
    config, level, rules = _load_settings(args)
    cfg = dict(config["ablation"])
    if args.games_per_style:
        cfg["games_per_style"] = args.games_per_style
    _log(
        f"ablation (FR-M-19): {cfg['games_per_style']} games x {cfg['styles']}, same seeds, "
        f"speed {rules.speed}, sight {rules.sight_range}"
    )
    result = _comparison(
        level, rules, cfg, Path(args.model), "ablation", resume=Path(args.resume) if args.resume else None
    )
    report = {"settings": dataclasses.asdict(rules), **cfg, **result}
    for name in ("rule_based", "ml"):
        s = result[name]
        styles = ", ".join(f"{k} {v['caught']}/{v['finished']}" for k, v in s["styles"].items())
        _log(f"{name:<10} catch rate {s['catch_rate']} ({s['caught']}/{s['finished']}; {styles})")
    _write(args.out, report)
    return 0


def cmd_sweep(args) -> int:
    from trainer.harness import InProcessDecider, catch_summary, run_games

    config, level, rules = _load_settings(args)
    cfg = config["sweep"]
    per_combination = args.games or cfg["games_per_combination"]
    styles = cfg["styles"]
    if per_combination % len(styles):
        raise Unusable(f"{per_combination} games do not split evenly over {styles}")
    model_dir = Path(args.model) if args.model else None
    rows = []
    from trainer.simulate import with_rules

    for combo in cfg["combinations"]:
        try:
            tuned = with_rules(rules, combo)
        except ValueError as exc:
            raise Unusable(f"sweep combination {combo}: {exc}") from exc
        predictor = _predictor(model_dir, level, tuned)
        decider = InProcessDecider(_policy(predictor, level, tuned))
        label = dict(combo)
        games = run_games(
            level,
            tuned,
            decider,
            styles,
            per_combination // len(styles),
            cfg["seed"],
            settings_label=label,
            resume=Path(args.resume) if args.resume else None,
            progress=_progress(f"sweep {label}"),
        )
        s = catch_summary(games)
        objective = None if s["catch_rate"] is None else round(abs(100 * s["catch_rate"] - 50), 2)
        rows.append({**label, "games": s["games"], "catch_rate": s["catch_rate"], "objective": objective, "summary": s})
        _log(
            f"{', '.join(f'{k} {v}' for k, v in label.items())}: catch rate {s['catch_rate']} "
            f"({s['caught']}/{s['finished']}), abs(rate - 50) = {objective}"
        )
    scored = [r for r in rows if r["objective"] is not None]
    best = min(scored, key=lambda r: r["objective"]) if scored else None
    complete = all(r["games"] >= FR_M20_GAMES for r in rows)
    report = {
        "minotaur": "rule-based" if model_dir is None else str(model_dir),
        "games_per_combination": per_combination,
        "full_sweep": complete,
        "selected": None
        if best is None
        else {k: v for k, v in best.items() if k not in ("games", "objective", "summary")},
        "combinations": rows,
    }
    _log(f"selected: {report['selected']}" + ("" if complete else " (SMOKE RUN: fewer games than FR-M-20 asks)"))
    _write(args.out, report)
    return 0


def cmd_fun_check(args) -> int:
    from trainer.gates import fun_gate
    from trainer.harness import InProcessDecider, catch_summary, run_games

    config, level, rules = _load_settings(args)
    cfg = config["fun_check"]
    predictor = _predictor(Path(args.model), level, rules) if args.model else None
    version = "rule-based" if predictor is None else predictor.model_version
    total = cfg["games_per_style"] * len(cfg["styles"])
    _log(
        f"fun check (FR-D-23): {total} games against {version} at the settings in config/game.yaml "
        f"(speed {rules.speed}, sight {rules.sight_range})"
    )
    games = run_games(
        level,
        rules,
        InProcessDecider(_policy(predictor, level, rules)),
        cfg["styles"],
        cfg["games_per_style"],
        cfg["seed"],
        progress=_progress("fun check"),
    )
    result = fun_gate(catch_summary(games), cfg["min_catch_rate"], cfg["max_catch_rate"], more_than=total - 1)
    _log(result.line())
    _write(args.out, {"model_version": version, **result.as_dict()})
    return 0 if result.passed else EXIT_FAILED


def cmd_event(args) -> int:
    from trainer import events
    from trainer.train import read_metadata

    if args.kind == "model_trained":
        event = events.model_trained(read_metadata(Path(args.model)))
    else:
        if not all((args.build, args.model_version, args.image, args.commit)):
            raise Unusable("model_deployed needs --build, --model-version, --image and --commit")
        event = events.model_deployed(
            build=args.build, model_version=args.model_version, image=args.image, commit=args.commit
        )
    url = args.url or os.environ.get("LOGSTASH_HTTP_URL")
    if args.dry_run or not url:
        print(json.dumps(event, separators=(",", ":")), flush=True)  # one line, as Logstash takes it
        return 0
    events.post(url, event)
    _log(f"{args.kind}: {event['model_version']} posted")
    return 0


def _write(path: str | None, report: dict) -> None:
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(report, indent=1) + "\n")
        _log(f"report: {path}")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m trainer", description=__doc__.split("\n")[0])
    p.add_argument("--config", help="model config (default model/config.yaml)")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("fetch", help="dataset from Elasticsearch")
    s.add_argument("--out", required=True)
    s.add_argument("--end", help="window end, ISO 8601 (default now)")
    s.set_defaults(func=cmd_fetch)

    s = sub.add_parser("simulate", help="dataset from simulated games under config/game.yaml")
    s.add_argument("--out", required=True)
    s.add_argument("--minotaur-model", help="ML Minotaur model directory to play against (default rule-based)")
    s.add_argument("--games-per-style", type=int, help="purposeful games per style (default from config)")
    s.add_argument("--aimless-games-per-style", type=int, help="aimless games per style (default from config)")
    s.set_defaults(func=cmd_simulate)

    s = sub.add_parser("train", help="train the exit predictor")
    s.add_argument("--dataset", required=True)
    s.add_argument("--out", required=True, help="model directory")
    s.add_argument("--build", default=os.environ.get("BUILD_NUMBER", "dev"))
    s.add_argument("--commit", default=os.environ.get("GIT_COMMIT", "unknown"))
    s.add_argument("--gate-test", help="mark a controlled gate-test candidate (never published)")
    s.set_defaults(func=cmd_train)

    s = sub.add_parser("gates", help="quality, baseline and fun gates")
    s.add_argument("--dataset", required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--production", help="the deployed model directory (absent or empty: rule-based)")
    s.add_argument("--requests-out", help="save the fun gate's decision requests for the load test")
    s.set_defaults(func=cmd_gates)

    s = sub.add_parser("latency", help="HTTP load test: latency gate")
    s.add_argument("--model", required=True)
    s.add_argument("--url", required=True)
    s.add_argument("--requests", required=True, help="recorded requests (gates --requests-out)")
    s.add_argument("--requests-count", type=int)
    s.add_argument("--games", type=int, help="concurrent games (default gates.latency.games)")
    s.add_argument("--wait", type=float, default=0, help="seconds to wait for the service to be healthy")
    s.set_defaults(func=cmd_latency)

    s = sub.add_parser("verdict", help="all gates; exit 1 unless every blocking gate passed")
    s.add_argument("--model", required=True)
    s.set_defaults(func=cmd_verdict)

    s = sub.add_parser("ablation", help="ML vs rule-based Minotaur (FR-M-19)")
    s.add_argument("--model", required=True)
    s.add_argument("--games-per-style", type=int)
    s.add_argument("--resume")
    s.add_argument("--out")
    s.set_defaults(func=cmd_ablation)

    s = sub.add_parser("sweep", help="settings sweep (FR-M-20)")
    s.add_argument("--model", help="model directory (default: the rule-based Minotaur)")
    s.add_argument("--games", type=int, help="games per combination (default from config: 200)")
    s.add_argument("--resume")
    s.add_argument("--out")
    s.set_defaults(func=cmd_sweep)

    s = sub.add_parser("fun-check", help="FR-D-23 config fun check")
    s.add_argument("--model", help="the production model directory (absent or empty: rule-based)")
    s.add_argument("--out")
    s.set_defaults(func=cmd_fun_check)

    s = sub.add_parser("event", help="post a pipeline event to Logstash")
    s.add_argument("kind", choices=["model_trained", "model_deployed"])
    s.add_argument("--model", help="model directory (model_trained)")
    s.add_argument("--build")
    s.add_argument("--model-version")
    s.add_argument("--image")
    s.add_argument("--commit")
    s.add_argument("--url", help="Logstash HTTP input (default $LOGSTASH_HTTP_URL)")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(func=cmd_event)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except Unusable as exc:
        print(f"error: {exc}", file=sys.stderr, flush=True)
        return EXIT_UNUSABLE


if __name__ == "__main__":
    sys.exit(main())
