"""Static checks of the ELK configuration in Git (SRS 8.1-8.3, Phase 3).

    python3 -m unittest discover -s elk/test -v

Standard library only, read-only, and needs no running stack: the live
checks are elk/kibana/check_kibana.py and the elk Ansible role's asserts.
The Jenkinsfile's "Check ELK config" stage runs this in python:3.11-slim.
"""

from __future__ import annotations

import io
import json
import re
import sys
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ES = REPO / "elk" / "elasticsearch"
KIBANA = REPO / "elk" / "kibana"
ALERTS = KIBANA / "alerts"
FAMILIES = ("game", "ai", "pipeline")


def load(path: Path):
    return json.loads(path.read_text())


def ndjson(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


class LifecycleAndTemplates(unittest.TestCase):
    def test_policy_keeps_30_days(self):
        phases = load(ES / "ilm-minotaur-30d.json")["policy"]["phases"]
        self.assertEqual(set(phases), {"hot", "delete"})
        self.assertEqual(phases["delete"]["min_age"], "30d")
        self.assertIn("delete", phases["delete"]["actions"])

    def test_settings_attach_the_policy_by_index_date(self):
        index = load(ES / "component-minotaur-settings.json")["template"]["settings"]["index"]
        self.assertEqual(index["lifecycle"]["name"], "minotaur-30d")
        # Age from the date in the index name, so a late-created daily index
        # is not kept longer than 30 days after its day.
        self.assertEqual(index["lifecycle"]["parse_origination_date"], "true")
        self.assertEqual(index["number_of_replicas"], "0")  # one node: stays green

    def test_one_template_per_event_family(self):
        for family in FAMILIES:
            with self.subTest(family=family):
                template = load(ES / f"index-template-minotaur-{family}.json")
                self.assertEqual(template["index_patterns"], [f"minotaur-{family}-*"])
                self.assertEqual(template["composed_of"], ["minotaur-settings", "minotaur-events-mappings"])
                self.assertGreater(template["priority"], 100)  # above Elastic's built-in templates

    def test_alerts_index_is_retained_too(self):
        template = load(ES / "index-template-minotaur-alerts.json")
        self.assertEqual(template["index_patterns"], ["minotaur-alerts"])
        self.assertEqual(template["template"]["settings"]["index"]["lifecycle"]["name"], "minotaur-30d")

    def test_dashboard_fields_have_the_right_types(self):
        props = load(ES / "component-minotaur-events-mappings.json")["template"]["mappings"]["properties"]
        numbers = {"catch_x": "long", "catch_y": "long", "active_exit": "long", "exit_used": "long",
                   "latency_ms": "float", "duration_s": "float", "status": "long", "tick": "long"}  # fmt: skip
        for field, kind in numbers.items():
            self.assertEqual(props[field]["type"], kind, field)
        for field in ("@timestamp", "ts"):
            self.assertEqual(props[field]["type"], "date", field)
        # Strings keep the shape the indices had before the templates (text +
        # .keyword), so the data views see no conflicting field types.
        for field in ("event", "game_id", "source", "bot_style", "build", "result", "service", "image", "job"):
            with self.subTest(field=field):
                self.assertEqual(props[field]["type"], "text")
                self.assertEqual(props[field]["fields"]["keyword"]["type"], "keyword")

    def test_ansible_role_applies_every_file(self):
        defaults = (REPO / "ansible" / "roles" / "elk" / "defaults" / "main.yml").read_text()
        for path in ES.glob("*.json"):
            name = re.sub(r"^(component|index-template|ilm)-", "", path.stem)
            with self.subTest(file=path.name):
                self.assertRegex(defaults, rf"(?m)^\s*(- |elk_ilm_policy: ){re.escape(name)}\s*$")


class Logstash(unittest.TestCase):
    conf = (REPO / "elk" / "logstash" / "pipeline" / "logstash.conf").read_text()

    def test_http_input_takes_pipeline_events_only(self):
        allow = re.search(r"\[@metadata\]\[via_http\] and \[event\] not in \[([^\]]*)\]", self.conf)
        self.assertIsNotNone(allow)
        self.assertEqual(
            set(re.findall(r'"(\w+)"', allow.group(1))),
            {"app_deployed", "model_deployed", "model_trained", "pipeline_run"},
        )

    def test_model_events_go_to_the_pipeline_family(self):
        family = r'\{\s*mutate \{ replace => \{ "\[@metadata\]\[family\]" => "pipeline"'
        route = re.search(r"\[event\] in \[([^\]]*)\]\s*" + family, self.conf)
        self.assertIn('"model_trained"', route.group(1))
        self.assertIn('"model_deployed"', route.group(1))

    def test_pipeline_run_goes_to_the_pipeline_family(self):
        family = r'\{\s*mutate \{ replace => \{ "\[@metadata\]\[family\]" => "pipeline"'
        route = re.search(r"\[event\] in \[([^\]]*)\]\s*" + family, self.conf)
        self.assertIsNotNone(route)
        self.assertIn('"pipeline_run"', route.group(1))

    def test_documents_have_content_ids(self):
        # The same line shipped twice is one document, not two.
        self.assertRegex(self.conf, r'fingerprint \{[^}]*"\[@metadata\]\[raw\]"[^}]*method\s*=> "SHA256"')
        self.assertRegex(self.conf, r'document_id\s*=> "%\{\[@metadata\]\[doc_id\]\}"')


class SavedObjects(unittest.TestCase):
    def setUp(self):
        self.objects = [o for path in sorted(KIBANA.glob("*.ndjson")) for o in ndjson(path)]

    def test_files_match_the_generator(self):
        sys.path.insert(0, str(KIBANA))
        try:
            import build_saved_objects
        finally:
            sys.path.pop(0)
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = build_saved_objects.main(["--check"])
        self.assertEqual(code, 0, out.getvalue())

    def test_files_are_ascii(self):
        # The elk role uploads them unencoded (multipart_encoding: 7or8bit).
        for path in KIBANA.glob("*.ndjson"):
            with self.subTest(file=path.name):
                path.read_bytes().decode("ascii")

    def test_ids_are_unique_and_references_resolve(self):
        keys = [(o["type"], o["id"]) for o in self.objects]
        self.assertEqual(len(keys), len(set(keys)))
        for obj in self.objects:
            for ref in obj.get("references", []):
                with self.subTest(object=obj["id"], ref=ref["id"]):
                    self.assertIn((ref["type"], ref["id"]), keys)

    def test_four_dashboards_with_filters(self):
        dashboards = {o["id"]: o for o in self.objects if o["type"] == "dashboard"}
        self.assertEqual(
            set(dashboards), {"minotaur-gameplay", "minotaur-platform", "minotaur-delivery", "minotaur-model"}
        )
        controls = json.loads(dashboards["minotaur-gameplay"]["attributes"]["controlGroupInput"]["panelsJSON"])
        fields = {c["explicitInput"]["fieldName"] for c in controls.values()}
        self.assertEqual(fields, {"source.keyword", "bot_style.keyword", "build.keyword"})

    def test_model_dashboard_shows_live_accuracy_per_model_version(self):
        # FR-M-16: accuracy per model version, fallback decisions excluded.
        vis = {o["id"]: json.loads(o["attributes"]["visState"]) for o in self.objects
               if o["type"] == "visualization" and o["id"].startswith("minotaur-model-accuracy")}  # fmt: skip
        self.assertEqual(
            set(vis),
            {"minotaur-model-accuracy-over-time", "minotaur-model-accuracy-by-version",
             "minotaur-model-accuracy-at-50", "minotaur-model-accuracy-by-source"},
        )  # fmt: skip
        for oid in ("minotaur-model-accuracy-over-time", "minotaur-model-accuracy-by-version"):
            series = vis[oid]["params"]["series"][0]
            self.assertEqual(series["terms_field"], "model_version.keyword")
            self.assertIn("from_fallback : false", series["filter"]["query"])
            self.assertEqual(series["metrics"][0]["type"], "filter_ratio")
            self.assertEqual(series["metrics"][0]["numerator"]["query"], "correct : true")

    def test_deploy_markers_include_model_deploys(self):
        for obj in self.objects:
            if obj["type"] != "visualization":
                continue
            for note in json.loads(obj["attributes"]["visState"])["params"].get("annotations", []):
                self.assertEqual(note["query_string"]["query"], "event : (app_deployed or model_deployed)")

    def test_data_views_cover_only_minotaur_indices(self):
        for view in (o for o in self.objects if o["type"] == "index-pattern"):
            for pattern in view["attributes"]["title"].split(","):
                self.assertTrue(pattern.startswith("minotaur-"), pattern)


class Alerts(unittest.TestCase):
    connectors = load(ALERTS / "connectors.json")
    rules = {p.name: load(p) for p in sorted(ALERTS.glob("rule-*.json"))}

    def test_only_basic_licence_connectors(self):
        self.assertEqual({c["connector_type_id"] for c in self.connectors}, {".index", ".server-log"})
        index = next(c for c in self.connectors if c["connector_type_id"] == ".index")
        self.assertEqual(index["config"]["index"], "minotaur-alerts")

    def test_fixed_ids_are_uuids(self):
        # Kibana only accepts predefined ids for encrypted objects as UUIDs.
        ids = [c["id"] for c in self.connectors] + [r["id"] for r in self.rules.values()]
        self.assertEqual(len(ids), len(set(ids)))
        for value in ids:
            self.assertEqual(str(uuid.UUID(value)), value)

    def test_rules_act_through_known_connectors(self):
        known = {c["id"] for c in self.connectors}
        for name, rule in self.rules.items():
            with self.subTest(rule=name):
                self.assertEqual(rule["rule_type_id"], ".es-query")
                self.assertTrue(rule["actions"])
                for action in rule["actions"]:
                    self.assertIn(action["id"], known)
                    self.assertIn(action["group"], {"query matched", "recovered"})

    def test_srs_thresholds(self):
        latency = self.rules["rule-minotaur-latency.json"]["params"]
        self.assertIn("PERCENTILE(latency_ms, 95)", latency["esqlQuery"]["esql"])
        self.assertRegex(latency["esqlQuery"]["esql"], r"WHERE p95_ms > 20\b")
        errors = self.rules["rule-minotaur-error-rate.json"]["params"]
        self.assertRegex(errors["esqlQuery"]["esql"], r"bad_pct > 1\b")
        for params in (latency, errors):
            self.assertEqual((params["timeWindowSize"], params["timeWindowUnit"]), (5, "m"))

    def test_accuracy_alert_fr_m_16(self):
        # More than 10 points below the model's gate score, from enough outcomes,
        # fallback decisions excluded, one document per state change.
        rule = self.rules["rule-minotaur-model-accuracy.json"]
        esql = rule["params"]["esqlQuery"]["esql"]
        self.assertIn("from_fallback == false", esql)
        self.assertIn("metrics.accuracy_mean", esql)
        self.assertRegex(esql, r"live < gate_score - 0\.10\b")
        self.assertRegex(esql, r"outcomes >= 300\b")
        self.assertIn("BY model_version = model_version.keyword", esql)
        for action in rule["actions"]:
            self.assertEqual(action["frequency"]["notify_when"], "onActionGroupChange")
        index = next(c["id"] for c in self.connectors if c["connector_type_id"] == ".index")
        self.assertIn(index, {a["id"] for a in rule["actions"] if a["group"] == "query matched"})

    def test_gate_scores_are_mapped_as_numbers(self):
        props = load(ES / "component-minotaur-events-mappings.json")["template"]["mappings"]["properties"]
        for name in ("accuracy_mean", "accuracy_at_gate", "catch_rate", "latency_p95_ms"):
            self.assertEqual(props["metrics"]["properties"][name]["type"], "float")


class Jenkins(unittest.TestCase):
    def test_app_pipeline_records_every_run(self):
        text = (REPO / "Jenkinsfile").read_text()
        post = text[text.rindex("post {") :]
        self.assertIn("always", post)
        self.assertIn('"event":"pipeline_run"', post)

    def test_model_pipeline_triggers_and_records(self):
        text = (REPO / "Jenkinsfile.model").read_text()
        self.assertIn("githubPush()", text)
        self.assertIn("cron('0 2 * * *')", text)  # FR-M-14: 02:00
        self.assertIn("-- model/ features/", text)  # a push runs it only if it changed the model
        self.assertNotIn(":latest", text)
        post = text[text.rindex("post {") :]
        self.assertIn('"event":"pipeline_run"', post)
        self.assertIn("event model_trained", post)

    def test_app_pipeline_fun_check_only_on_config_change(self):
        text = (REPO / "Jenkinsfile").read_text()
        self.assertIn("-- config/game.yaml", text)
        self.assertRegex(text, r"stage\('Fun check'\) \{\s*when \{ environment name: 'CONFIG_CHANGED', value: 'true' \}")

    def test_dataset_job_never_runs_on_push(self):
        text = (REPO / "Jenkinsfile.datagen").read_text()
        self.assertNotIn("githubPush", text)
        self.assertNotRegex(text, r"btriggers\s*\{")
        self.assertIn("--replicas=0", text)  # the datagen game server is scaled back down


if __name__ == "__main__":
    unittest.main()
