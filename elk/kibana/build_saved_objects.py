#!/usr/bin/env python3
"""Generate the Kibana saved objects in elk/kibana/*.ndjson (SRS 8.1 step 5, 8.2).

    python3 elk/kibana/build_saved_objects.py           # rewrite the .ndjson files
    python3 elk/kibana/build_saved_objects.py --check   # exit 1 if they are out of date

The .ndjson files are what Kibana imports (elk/kibana/import.sh, the elk
Ansible role) and they are committed; this script is how they are written,
so every panel is reviewable as code and the files are reproducible byte for
byte. Standard library only. Objects have fixed ids, so importing again
overwrites them in place.

Panels use three visualization types available on the basic licence:
TSVB for time series (it draws the deploy markers from app_deployed events on
every time chart), aggregation-based charts for distributions, and Vega for
the catch heatmap, which needs the maze's walls drawn under the catches.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
MAZE = json.loads((REPO / "levels" / "maze.json").read_text())

CORE_MIGRATION = "8.8.0"
MIGRATION = {"index-pattern": "8.0.0", "search": "10.5.0", "visualization": "8.5.0", "dashboard": "10.2.0"}

GAME, AI, PIPELINE, ALL, ALERTS = "minotaur-game", "minotaur-ai", "minotaur-pipeline", "minotaur-all", "minotaur-alerts"
DATA_VIEWS = {
    ALL: ("minotaur-game-*,minotaur-ai-*,minotaur-pipeline-*", "Minotaur Maze: all events"),
    GAME: ("minotaur-game-*", "Minotaur Maze: game events (game_start, step, game_end)"),
    AI: ("minotaur-ai-*", "Minotaur Maze: Minotaur events (minotaur_decision, prediction_outcome, fallback)"),
    PIPELINE: (
        "minotaur-pipeline-*",
        "Minotaur Maze: pipeline events (app_deployed, pipeline_run, model_trained, model_deployed)",
    ),
    ALERTS: ("minotaur-alerts", "Minotaur Maze: alert documents"),
}

PURPOSEFUL_KQL = "bot_style : (exit_rusher or backtracker)"
AIMLESS_KQL = "bot_style : (right_turner or random_walker)"
PLAYER_GROUPS = [  # (label, KQL, colour)
    ("Humans", "source : human", "#6092C0"),
    ("Purposeful bots", PURPOSEFUL_KQL, "#54B399"),
    ("Aimless bots", AIMLESS_KQL, "#D6BF57"),
]
STYLE_ROWS = [
    ("human", "source : human"),
    ("exit_rusher", "bot_style : exit_rusher"),
    ("backtracker", "bot_style : backtracker"),
    ("right_turner", "bot_style : right_turner"),
    ("random_walker", "bot_style : random_walker"),
]
DEPLOY_COLOUR = "#E7664C"


def kql(query: str) -> dict[str, str]:
    return {"query": query, "language": "kuery"}


def search_source(query: str = "", index_ref: bool = True) -> str:
    source: dict[str, Any] = {"query": kql(query), "filter": []}
    if index_ref:
        source["indexRefName"] = "kibanaSavedObjectMeta.searchSourceJSON.index"
    return json.dumps(source, separators=(",", ":"))


def saved(kind: str, oid: str, attributes: dict, references: list | None = None) -> dict:
    return {
        "attributes": attributes,
        "coreMigrationVersion": CORE_MIGRATION,
        "id": oid,
        "managed": False,
        "references": references or [],
        "type": kind,
        "typeMigrationVersion": MIGRATION[kind],
    }


def index_ref(view: str) -> list[dict]:
    return [{"id": view, "name": "kibanaSavedObjectMeta.searchSourceJSON.index", "type": "index-pattern"}]


# --- data views and searches ------------------------------------------------------------------


def data_views() -> list[dict]:
    return [
        saved("index-pattern", oid, {"name": name, "timeFieldName": "@timestamp", "title": title})
        for oid, (title, name) in DATA_VIEWS.items()
    ]


def saved_search(oid: str, title: str, description: str, view: str, query: str, columns: list[str]) -> dict:
    return saved(
        "search",
        oid,
        {
            "columns": columns,
            "description": description,
            "grid": {},
            "hideChart": True,
            "isTextBasedQuery": False,
            "kibanaSavedObjectMeta": {"searchSourceJSON": search_source(query)},
            "sort": [["@timestamp", "desc"]],
            "title": title,
        },
        index_ref(view),
    )


def searches() -> list[dict]:
    return [
        saved_search(
            "minotaur-http-requests",
            "Minotaur Maze: HTTP requests",
            "http_request events from the game and minotaur services (SRS Appendix B), newest first. "
            "/health probes are not logged.",
            ALL,
            'event : "http_request"',
            [
                "service",
                "method",
                "path",
                "status",
                "latency_ms",
                "build",
                "kubernetes.pod.name",
                "container.image.name",
            ],
        ),
        saved_search(
            "minotaur-deployments",
            "Minotaur Maze: deployments and pipeline runs",
            "app_deployed (one per deployed image) and pipeline_run (one per Jenkins run, with its result) "
            "events, newest first (SRS Appendix B, 8.1 step 1).",
            PIPELINE,
            "event : (app_deployed or pipeline_run or model_deployed)",
            ["event", "build", "image", "commit", "job", "result", "duration_s"],
        ),
        saved_search(
            "minotaur-model-trained",
            "Minotaur Maze: model training runs and gates",
            "model_trained events with their measured gate results (SRS FR-M-09 to FR-M-12), one per "
            "model pipeline run, passed or blocked. Written only by Jenkinsfile.model; nothing is simulated.",
            PIPELINE,
            "event : model_trained",
            [
                "build",
                "model_version",
                "metrics.accuracy_at_gate",
                "metrics.accuracy_mean",
                "metrics.baseline_at_gate",
                "metrics.catch_rate",
                "metrics.latency_p95_ms",
                "gates.quality.passed",
                "gates.fun.passed",
                "gates.latency.passed",
                "rows",
            ],
        ),
        saved_search(
            "minotaur-game-ends",
            "Minotaur Maze: finished games",
            "game_end events with who played and how it ended. Filter bot_style to compare bots; "
            "source : human for players.",
            GAME,
            "event : game_end",
            ["source", "bot_style", "result", "duration_s", "exit_used", "catch_x", "catch_y", "build", "game_id"],
        ),
        saved_search(
            "minotaur-alert-documents",
            "Minotaur Maze: alerts",
            "Documents written by the Kibana alert rules through the index connector (SRS 8.3).",
            ALERTS,
            "",
            ["rule_name", "reason", "value", "threshold"],
        ),
    ]


# --- TSVB time series ---------------------------------------------------------------------------


def deploy_annotation(n: int) -> dict:
    """Every app_deployed and model_deployed event as a marker: the Delivery
    dashboard's 'deploy markers overlaid on every time chart', one per model
    version too (SRS 8.2, Phase 4)."""
    return {
        "color": DEPLOY_COLOUR,
        "fields": "build,image",
        "icon": "fa-tag",
        "id": f"deploys-{n}",
        "ignore_global_filters": 1,
        "ignore_panel_filters": 1,
        "index_pattern": {"id": PIPELINE},
        "query_string": kql("event : (app_deployed or model_deployed)"),
        "template": "Deployed {{image}}",
        "time_field": "@timestamp",
    }


def tsvb_series(sid: str, label: str, metrics: list[dict], *, query: str = "", colour: str = "#54B399",
                split: dict | None = None, chart: str = "line", stacked: str = "none", fill: float = 0.2,
                formatter: str = "number", unit: str = "", axis: int = 0) -> dict:  # fmt: skip
    series = {
        "axis_position": "right",
        "chart_type": chart,
        "color": colour,
        "fill": fill,
        "filter": kql(query),
        "formatter": formatter,
        "id": sid,
        "label": label,
        "line_width": 2,
        "metrics": metrics,
        "override_index_pattern": 0,
        "point_size": 1,
        "separate_axis": axis,
        "split_color_mode": "kibana",
        "split_mode": "everything",
        "stacked": stacked,
        "value_template": "{{value}}" + unit,
    }
    if split:
        series.update(split)
    return series


def split_filters(groups: list[tuple[str, str, str]], prefix: str) -> dict:
    return {
        "split_mode": "filters",
        "split_filters": [
            {"color": colour, "filter": kql(query), "id": f"{prefix}-{i}", "label": label}
            for i, (label, query, colour) in enumerate(groups)
        ],
    }


def split_terms(field: str, size: int = 10) -> dict:
    return {"split_mode": "terms", "terms_field": field, "terms_order_by": "_count", "terms_size": str(size)}


def tsvb(
    oid: str,
    title: str,
    view: str,
    series: list[dict],
    *,
    interval: str = "auto",
    description: str = "",
    deploys: bool = True,
    axis_min: str = "",
    kind: str = "timeseries",
) -> dict:
    params = {
        "annotations": [deploy_annotation(1)] if deploys else [],
        "axis_formatter": "number",
        "axis_min": axis_min,
        "axis_position": "left",
        "axis_scale": "normal",
        "drop_last_bucket": 0,
        "id": f"{oid}-params",
        "index_pattern": {"id": view},
        "interval": interval,
        "isModelInvalid": False,
        "legend_position": "bottom",
        "max_lines_legend": 1,
        "series": series,
        "show_grid": 1,
        "show_legend": 1,
        "time_field": "@timestamp",
        "time_range_mode": "entire_time_range",
        "tooltip_mode": "show_all",
        "truncate_legend": 1,
        "type": kind,
        "use_kibana_indexes": True,
    }
    vis = {"aggs": [], "params": params, "title": title, "type": "metrics"}
    return saved(
        "visualization",
        oid,
        {
            "description": description,
            "kibanaSavedObjectMeta": {"searchSourceJSON": search_source(index_ref=False)},
            "title": title,
            "uiStateJSON": "{}",
            "version": 1,
            "visState": json.dumps(vis, separators=(",", ":")),
        },
    )


def count() -> dict:
    return {"id": "m-count", "type": "count"}


# --- aggregation-based charts -------------------------------------------------------------------


def agg_vis(oid: str, title: str, view: str, query: str, vis_type: str, aggs: list[dict], params: dict,
            description: str = "") -> dict:  # fmt: skip
    vis = {"aggs": aggs, "params": params, "title": title, "type": vis_type}
    return saved(
        "visualization",
        oid,
        {
            "description": description,
            "kibanaSavedObjectMeta": {"searchSourceJSON": search_source(query)},
            "title": title,
            "uiStateJSON": "{}",
            "version": 1,
            "visState": json.dumps(vis, separators=(",", ":")),
        },
        index_ref(view),
    )


def filters_agg(aid: str, schema: str, groups: list[tuple[str, str]]) -> dict:
    return {
        "enabled": True,
        "id": aid,
        "params": {"filters": [{"input": kql(q), "label": label} for label, q in groups]},
        "schema": schema,
        "type": "filters",
    }


def count_agg() -> dict:
    return {"enabled": True, "id": "1", "params": {"emptyAsNull": False}, "schema": "metric", "type": "count"}


def bar_params(*, horizontal: bool = False, percentage: bool = False, value_title: str = "Games",
               legend: str = "right", category_title: str = "") -> dict:  # fmt: skip
    category_position, value_position = ("left", "bottom") if horizontal else ("bottom", "left")
    return {
        "addLegend": True,
        "addTimeMarker": False,
        "addTooltip": True,
        "categoryAxes": [
            {
                "id": "CategoryAxis-1",
                "labels": {"filter": not horizontal, "show": True, "truncate": 100},
                "position": category_position,
                "scale": {"type": "linear"},
                "show": True,
                "style": {},
                "title": {"text": category_title} if category_title else {},
                "type": "category",
            }
        ],
        "detailedTooltip": True,
        "grid": {"categoryLines": False},
        "labels": {"show": False},
        "legendPosition": legend,
        "maxLegendLines": 1,
        "palette": {"name": "default", "type": "palette"},
        "radiusRatio": 0,
        "seriesParams": [
            {
                "data": {"id": "1", "label": value_title},
                "drawLinesBetweenPoints": True,
                "interpolate": "linear",
                "lineWidth": 2,
                "mode": "stacked" if percentage else "normal",
                "show": True,
                "showCircles": True,
                "type": "histogram",
                "valueAxis": "ValueAxis-1",
            }
        ],
        "thresholdLine": {"color": "#E7664C", "show": False, "style": "full", "value": 10, "width": 1},
        "times": [],
        "truncateLegend": True,
        "type": "histogram",
        "valueAxes": [
            {
                "id": "ValueAxis-1",
                "labels": {"filter": False, "rotate": 0, "show": True, "truncate": 100},
                "name": "LeftAxis-1",
                "position": value_position,
                "scale": {"mode": "percentage" if percentage else "normal", "type": "linear"},
                "show": True,
                "style": {},
                "title": {"text": "Share of games" if percentage else value_title},
                "type": "value",
            }
        ],
    }


def markdown(oid: str, title: str, text: str) -> dict:
    vis = {
        "aggs": [],
        "params": {"fontSize": 11, "markdown": text, "openLinksInNewTab": False},
        "title": title,
        "type": "markdown",
    }
    return saved(
        "visualization",
        oid,
        {
            "description": "",
            "kibanaSavedObjectMeta": {"searchSourceJSON": search_source(index_ref=False)},
            "title": title,
            "uiStateJSON": "{}",
            "version": 1,
            "visState": json.dumps(vis, separators=(",", ":")),
        },
    )


# --- Vega: the catch heatmap ------------------------------------------------------------------


def maze_cells() -> tuple[list[dict], list[dict]]:
    walls, exits = [], []
    for y, row in enumerate(MAZE["grid"]):
        for x, ch in enumerate(row):
            if ch == "#":
                walls.append({"x": x, "y": y})
    for e in MAZE["exits"]:
        exits.append({"x": e["cell"][0], "y": e["cell"][1], "label": f"exit {e['id']}"})
    return walls, exits


def catch_heatmap(oid: str, title: str, extra_query: str = "", description: str = "") -> dict:
    """Vega-Lite: the maze's walls in grey, its exits in gold, and every catch
    cell coloured by how many games ended there. Catch cells come straight
    from game_end.catch_x / catch_y; nothing is interpolated or smoothed."""
    walls, exits = maze_cells()
    must: list[Any] = [
        "%dashboard_context-must_clause%",
        {"term": {"event.keyword": "game_end"}},
        {"term": {"result.keyword": "caught"}},
        {"range": {"@timestamp": {"%timefilter%": True}}},
    ]
    if extra_query:
        must.append({"query_string": {"query": extra_query}})
    cells = list(range(MAZE["width"]))
    axis = {"title": None, "labels": False, "ticks": False, "domain": False}
    spec = {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "autosize": {"type": "fit", "contains": "padding"},
        "background": "transparent",
        "encoding": {
            "x": {"field": "x", "type": "ordinal", "scale": {"domain": cells, "paddingInner": 0.06}, "axis": axis},
            "y": {"field": "y", "type": "ordinal", "scale": {"domain": cells, "paddingInner": 0.06}, "axis": axis},
        },
        "layer": [
            {
                "data": {"values": walls},
                "mark": {"type": "rect", "color": "#6b6f78"},
            },
            {
                "data": {"values": exits},
                "mark": {"type": "rect", "color": "#f2c14e", "stroke": "#8a6d1a", "strokeWidth": 1},
                "encoding": {"tooltip": [{"field": "label", "title": "Exit"}]},
            },
            {
                "data": {
                    "name": "catches",
                    "url": {
                        "index": "minotaur-game-*",
                        "body": {
                            "size": 0,
                            "query": {
                                "bool": {
                                    "must": must,
                                    "must_not": ["%dashboard_context-must_not_clause%"],
                                    "filter": ["%dashboard_context-filter_clause%"],
                                }
                            },
                            "aggs": {
                                "cells": {
                                    "composite": {
                                        "size": 1000,
                                        "sources": [
                                            {"x": {"terms": {"field": "catch_x"}}},
                                            {"y": {"terms": {"field": "catch_y"}}},
                                        ],
                                    }
                                }
                            },
                        },
                    },
                    "format": {"property": "aggregations.cells.buckets"},
                },
                "transform": [
                    {"calculate": "datum.key.x", "as": "x"},
                    {"calculate": "datum.key.y", "as": "y"},
                    {"calculate": "datum.doc_count", "as": "catches"},
                ],
                "mark": {"type": "rect", "stroke": "#3d0a05", "strokeWidth": 0.5},
                "encoding": {
                    "color": {
                        "field": "catches",
                        "type": "quantitative",
                        "scale": {"scheme": "orangered", "zero": True},
                        "legend": {"title": "Catches", "orient": "right"},
                    },
                    "tooltip": [
                        {"field": "x", "title": "x"},
                        {"field": "y", "title": "y"},
                        {"field": "catches", "title": "Games caught here"},
                    ],
                },
            },
        ],
        "view": {"stroke": None},
    }
    vis = {"aggs": [], "params": {"spec": json.dumps(spec, indent=1)}, "title": title, "type": "vega"}
    return saved(
        "visualization",
        oid,
        {
            "description": description,
            "kibanaSavedObjectMeta": {"searchSourceJSON": search_source(index_ref=False)},
            "title": title,
            "uiStateJSON": "{}",
            "version": 1,
            "visState": json.dumps(vis, separators=(",", ":")),
        },
    )


# --- dashboards ----------------------------------------------------------------------------------


def options_control(cid: str, order: int, field: str, title: str, view: str) -> tuple[dict, dict]:
    panel = {
        "explicitInput": {
            "enhancements": {},
            "fieldName": field,
            "id": cid,
            "searchTechnique": "prefix",
            "selectedOptions": [],
            "title": title,
        },
        "grow": True,
        "order": order,
        "type": "optionsListControl",
        "width": "medium",
    }
    ref = {"id": view, "name": f"controlGroup_{cid}:optionsListDataView", "type": "index-pattern"}
    return panel, ref


def dashboard(oid: str, title: str, description: str, layout: list[tuple[dict, int, int, int, int]],
              controls: list[tuple[str, str]] = (), control_view: str = GAME, time_from: str = "now-24h",
              query: str = "") -> dict:  # fmt: skip
    """``layout``: (saved object, x, y, w, h) on Kibana's 48-column grid."""
    panels, references = [], []
    for n, (obj, x, y, w, h) in enumerate(layout, start=1):
        index = f"p{n}"
        panels.append(
            {
                "embeddableConfig": {"enhancements": {}},
                "gridData": {"h": h, "i": index, "w": w, "x": x, "y": y},
                "panelIndex": index,
                "panelRefName": f"panel_{index}",
                "type": obj["type"],
            }
        )
        references.append({"id": obj["id"], "name": f"{index}:panel_{index}", "type": obj["type"]})
    attributes: dict[str, Any] = {
        "description": description,
        "kibanaSavedObjectMeta": {"searchSourceJSON": search_source(query, index_ref=False)},
        "optionsJSON": json.dumps(
            {
                "hidePanelTitles": False,
                "syncColors": True,
                "syncCursor": True,
                "syncTooltips": True,
                "useMargins": True,
            },
            separators=(",", ":"),
        ),
        "panelsJSON": json.dumps(panels, separators=(",", ":")),
        "refreshInterval": {"pause": True, "value": 60000},
        "timeFrom": time_from,
        "timeRestore": True,
        "timeTo": "now",
        "title": title,
        "version": 3,
    }
    if controls:
        control_panels = {}
        for order, (field, label) in enumerate(controls):
            cid = f"{oid}-control-{field.split('.')[0]}"
            panel, ref = options_control(cid, order, field, label, control_view)
            control_panels[cid] = panel
            references.append(ref)
        attributes["controlGroupInput"] = {
            "chainingSystem": "HIERARCHICAL",
            "controlStyle": "oneLine",
            "ignoreParentSettingsJSON": json.dumps(
                {"ignoreFilters": False, "ignoreQuery": False, "ignoreTimerange": False, "ignoreValidations": False},
                separators=(",", ":"),
            ),
            "panelsJSON": json.dumps(control_panels, separators=(",", ":")),
            "showApplySelections": False,
        }
    return saved("dashboard", oid, attributes, references)


# --- Gameplay ------------------------------------------------------------------------------------


def gameplay() -> list[dict]:
    intro = markdown(
        "minotaur-gameplay-notes",
        "About this dashboard",
        "**How are players doing, and where do they get caught?** (SRS 8.2)\n\n"
        "Every panel is computed from `game_start` / `step` / `game_end` events. Use the controls above to "
        "filter by **source** (human or bot), **bot style** and **build**. Purposeful bots (exit_rusher, "
        "backtracker) are the training set; aimless bots (right_turner, random_walker) never are. "
        "Dataset-generator games ran with `GAME_TIME_SCALE=4`: same ticks, 4x faster wall clock, so they "
        "show as bursts in games per minute. Orange markers are deploys (`app_deployed`).",
    )
    per_minute = tsvb(
        "minotaur-games-per-minute",
        "Games per minute",
        GAME,
        [
            tsvb_series(
                "games",
                "Games finished",
                [count()],
                query="event : game_end",
                chart="bar",
                stacked="stacked",
                fill=0.8,
                split=split_filters(PLAYER_GROUPS, "players"),
            )  # fmt: skip
        ],
        interval="1m",
        description="game_end events per minute, by player group, with deploy markers.",
    )
    outcomes = agg_vis(
        "minotaur-win-loss",
        "Win/loss ratio by player",
        GAME,
        "event : game_end",
        "histogram",
        [
            count_agg(),
            filters_agg("2", "segment", [(label, q) for label, q in STYLE_ROWS]),
            {
                "enabled": True,
                "id": "3",
                "params": {
                    "field": "result.keyword",
                    "missingBucket": False,
                    "missingBucketLabel": "Missing",
                    "order": "asc",
                    "orderBy": "_key",
                    "otherBucket": False,
                    "otherBucketLabel": "Other",
                    "size": 5,
                },
                "schema": "group",
                "type": "terms",
            },
        ],
        bar_params(percentage=True, category_title="Player"),
        "Share of escaped / caught / timeout / abandoned games for humans and each bot style (100 % stacked).",
    )
    escape_time = agg_vis(
        "minotaur-escape-time",
        "Escape time distribution",
        GAME,
        "event : game_end and result : escaped",
        "histogram",
        [
            count_agg(),
            {
                "enabled": True,
                "id": "2",
                "params": {
                    "extended_bounds": {},
                    "field": "duration_s",
                    "has_extended_bounds": False,
                    "interval": 1,
                    "min_doc_count": False,
                    "used_interval": 1,
                },
                "schema": "segment",
                "type": "histogram",
            },
            filters_agg("3", "group", [(label, q) for label, q, _ in PLAYER_GROUPS]),
        ],
        bar_params(value_title="Escapes", category_title="Game time to escape (s)"),
        "Seconds of game time (ticks / 10) to escape, in 1 s bins, by player group.",
    )
    exits = agg_vis(
        "minotaur-exit-active-vs-used",
        "Active exit vs exit used",
        GAME,
        "event : game_start or (event : game_end and result : escaped)",
        "histogram",
        [
            count_agg(),
            filters_agg(
                "2",
                "segment",
                [
                    (f"Exit {e['id']}", f"active_exit : {e['id']} or exit_used : {e['id']}")
                    for e in sorted(MAZE["exits"], key=lambda e: e["id"])
                ],
            ),
            filters_agg(
                "3",
                "group",
                [("Games with this exit active", "event : game_start"), ("Escapes through it", "event : game_end")],
            ),  # fmt: skip
        ],
        bar_params(value_title="Games", category_title="Exit"),
        "For each exit: games in which it was the active exit (game_start.active_exit), and escapes through "
        "it (game_end.exit_used). An escape is always through the active exit.",
    )
    heat_all = catch_heatmap(
        "minotaur-catch-heatmap",
        "Catch heatmap (all games, follows the filters)",
        description="Where games ended in a catch: game_end.catch_x / catch_y over the fixed 25x25 maze.",
    )
    heat_purposeful = catch_heatmap(
        "minotaur-catch-heatmap-purposeful", "Catch heatmap: purposeful bots", PURPOSEFUL_KQL
    )
    heat_aimless = catch_heatmap("minotaur-catch-heatmap-aimless", "Catch heatmap: aimless bots", AIMLESS_KQL)
    board = dashboard(
        "minotaur-gameplay",
        "Minotaur Maze: Gameplay",
        "How are players doing, and where do they get caught? (SRS 8.2)",
        [
            (intro, 0, 0, 16, 12),
            (per_minute, 16, 0, 32, 12),
            (outcomes, 0, 12, 24, 14),
            (escape_time, 24, 12, 24, 14),
            (heat_all, 0, 26, 20, 22),
            (heat_purposeful, 20, 26, 14, 16),
            (heat_aimless, 34, 26, 14, 16),
            (exits, 20, 42, 28, 12),
        ],
        controls=[("source.keyword", "Source"), ("bot_style.keyword", "Bot style"), ("build.keyword", "Build")],
        time_from="now-7d",
    )
    return [intro, per_minute, outcomes, escape_time, heat_all, heat_purposeful, heat_aimless, exits, board]


# --- Platform ------------------------------------------------------------------------------------


def platform() -> list[dict]:
    notes = markdown(
        "minotaur-platform-notes",
        "What is measured here",
        "**Is load balanced, is scaling working, is anything failing?** (SRS 8.2)\n\n"
        "* **Measured from events:** requests per pod (`http_request` + Filebeat pod name), Minotaur "
        "latency (`minotaur_decision.latency_ms`, time inside the service), errors (`error`, HTTP 5xx), "
        "fallbacks (`fallback.reason`).\n"
        "* **Derived from events:** *active games per game pod* counts the distinct `game_id`s with a `step` "
        "on each pod in each interval; *pods over time* counts the distinct pods that wrote events. A pod "
        "that logs nothing (the frontend's nginx writes plain text, which Logstash drops) does not appear.\n"
        "* **Not instrumented yet:** CPU, memory and HPA replica targets (Phase 5, `kubectl top` / "
        "`kubectl get hpa`).\n\nOrange markers are deploys.",
    )
    requests = tsvb(
        "minotaur-requests-per-pod",
        "Requests per pod",
        ALL,
        [
            tsvb_series(
                "req",
                "Requests",
                [count()],
                query="event : http_request",
                split=split_terms("kubernetes.pod.name.keyword", 20),
            )  # fmt: skip
        ],
        description="http_request events per pod (game and minotaur). NFR-04: within +-20 % of the mean.",
    )
    requests_total = tsvb(
        "minotaur-requests-per-pod-total",
        "Requests per pod (whole time range)",
        ALL,
        [
            tsvb_series(
                "req",
                "Requests",
                [count()],
                query="event : http_request",
                split=split_terms("kubernetes.pod.name.keyword", 20),
            )  # fmt: skip
        ],
        description="Total http_request events per pod over the selected time range (NFR-04 balance check).",
        deploys=False,
        kind="top_n",
    )
    latency = tsvb(
        "minotaur-decision-latency",
        "Minotaur decision latency p50 / p95 (ms)",
        AI,
        [
            tsvb_series(
                "lat",
                "Decision latency",
                [
                    {
                        "field": "latency_ms",
                        "id": "m-pct",
                        "percentiles": [
                            {"color": "#54B399", "id": "p50", "mode": "line", "shade": 0.2, "value": "50"},
                            {"color": "#D36086", "id": "p95", "mode": "line", "shade": 0.2, "value": "95"},
                        ],
                        "type": "percentile",
                    }
                ],
                query="event : minotaur_decision",
                unit=" ms",
            ),
            tsvb_series(
                "target",
                "NFR-01 target (20 ms)",
                [{"id": "m-static", "type": "static", "value": "20"}],
                colour="#E7664C",
                fill=0,
                unit=" ms",
            ),  # fmt: skip
        ],
        description="latency_ms of minotaur_decision events: time inside the service per decision (Appendix B).",
        axis_min="0",
    )
    latency_by_pod = tsvb(
        "minotaur-decision-latency-by-pod",
        "Minotaur p95 latency by pod (ms)",
        AI,
        [
            tsvb_series(
                "podlat",
                "p95",
                [
                    {
                        "field": "latency_ms",
                        "id": "m-pct",
                        "type": "percentile",
                        "percentiles": [{"id": "p95", "mode": "line", "value": "95"}],
                    }
                ],
                query="event : minotaur_decision",
                split=split_terms("pod.keyword", 20),
                unit=" ms",
            )  # fmt: skip
        ],
        axis_min="0",
    )
    active_games = tsvb(
        "minotaur-active-games-per-pod",
        "Active games per game pod (games with a tick in each interval)",
        GAME,
        [
            tsvb_series(
                "active",
                "Active games",
                [{"field": "game_id.keyword", "id": "m-card", "type": "cardinality"}],
                query="event : step",
                split=split_terms("kubernetes.pod.name.keyword", 20),
                chart="bar",
                stacked="stacked",
                fill=0.7,
            )  # fmt: skip
        ],
        interval=">=10s",
        description="Distinct game_id with at least one step on each pod per interval.",
    )
    pods = tsvb(
        "minotaur-pod-count",
        "Pods writing events, by Deployment",
        ALL,
        [
            tsvb_series(
                "pods",
                "Pods",
                [{"field": "kubernetes.pod.name.keyword", "id": "m-card", "type": "cardinality"}],
                split=split_terms("kubernetes.deployment.name.keyword", 10),
            )  # fmt: skip
        ],
        interval=">=1m",
        description="Distinct pod names with at least one event per interval, by Deployment.",
    )
    errors = tsvb(
        "minotaur-errors-by-service",
        "Errors by service",
        ALL,
        [
            tsvb_series(
                "err",
                "error events",
                [count()],
                query="event : error",
                chart="bar",
                stacked="stacked",
                fill=0.8,
                split=split_terms("service.keyword", 10),
            ),
            tsvb_series(
                "http5xx",
                "HTTP 5xx",
                [count()],
                query="event : http_request and status >= 500",
                colour="#CC5642",
                chart="bar",
                stacked="stacked",
                fill=0.8,
            ),
        ],  # fmt: skip
        interval=">=1m",
    )
    fallbacks = tsvb(
        "minotaur-fallbacks",
        "Fallback decisions by reason",
        AI,
        [
            tsvb_series(
                "fb",
                "Fallbacks",
                [count()],
                query="event : fallback",
                chart="bar",
                stacked="stacked",
                fill=0.8,
                split=split_terms("reason.keyword", 5),
            )  # fmt: skip
        ],
        interval=">=1m",
        description="FR-M-22 fallbacks: error, deadline (50 ms), illegal_move, config_mismatch.",
    )
    board = dashboard(
        "minotaur-platform",
        "Minotaur Maze: Platform",
        "Is load balanced, is scaling working, is anything failing? (SRS 8.2)",
        [
            (notes, 0, 0, 16, 15),
            (requests, 16, 0, 32, 15),
            (latency, 0, 15, 24, 14),
            (latency_by_pod, 24, 15, 24, 14),
            (active_games, 0, 29, 24, 14),
            (pods, 24, 29, 24, 14),
            (errors, 0, 43, 24, 13),
            (fallbacks, 24, 43, 24, 13),
            (requests_total, 0, 56, 24, 12),
            (searches_by_id()["minotaur-alert-documents"], 24, 56, 24, 12),
        ],
        controls=[("build.keyword", "Build"), ("service.keyword", "Service")],
        control_view=ALL,
    )
    return [notes, requests, latency, latency_by_pod, active_games, pods, errors, fallbacks, requests_total, board]


# --- Delivery ------------------------------------------------------------------------------------


def delivery() -> list[dict]:
    notes = markdown(
        "minotaur-delivery-notes",
        "What changed, and when",
        "**What changed, and when?** (SRS 8.2)\n\n"
        "* **Deployments** come from `app_deployed`: one event per deployed image, posted by the Jenkins "
        "deploy stage after the rollout and smoke test pass, so every one is a successful deploy.\n"
        "* **Pipeline outcomes** come from `pipeline_run`: one event per Jenkins run with its result "
        "(SUCCESS, UNSTABLE, FAILURE, ABORTED), added in Phase 3. Runs before that change have none.\n"
        "* **Deploy markers** (orange) are drawn on every time chart of the three dashboards.\n"
        "* **Model training runs and gate results** come from `model_trained` events, written by the model "
        "pipeline (`Jenkinsfile.model`) for every run, passed or blocked, with each gate's measured value; "
        "model deploys from `model_deployed`. Live accuracy per model is on the Minotaur model dashboard.",
    )
    deploys = tsvb(
        "minotaur-deploys-over-time",
        "Deployments over time, by image",
        PIPELINE,
        [
            tsvb_series(
                "dep",
                "Deployed images",
                [count()],
                query="event : app_deployed",
                chart="bar",
                stacked="stacked",
                fill=0.8,
                split=split_terms("image.keyword", 20),
            )  # fmt: skip
        ],
        interval=">=1h",
    )
    builds = tsvb(
        "minotaur-builds-over-time",
        "Builds deployed over time",
        PIPELINE,
        [
            tsvb_series(
                "builds",
                "Distinct builds deployed",
                [{"field": "build.keyword", "id": "m-card", "type": "cardinality"}],
                query="event : app_deployed",
                chart="bar",
                fill=0.8,
            )  # fmt: skip
        ],
        interval=">=1d",
    )
    outcomes = tsvb(
        "minotaur-pipeline-outcomes",
        "Pipeline runs by result",
        PIPELINE,
        [
            tsvb_series(
                "runs",
                "Runs",
                [count()],
                query="event : pipeline_run",
                chart="bar",
                stacked="stacked",
                fill=0.8,
                split=split_terms("result.keyword", 5),
            )  # fmt: skip
        ],
        interval=">=1d",
        description="pipeline_run events (Jenkins post-build), split by result.",
    )
    activity = tsvb(
        "minotaur-activity-with-deploys",
        "Game activity with deploy markers",
        ALL,
        [
            tsvb_series("games", "Games finished", [count()], query="event : game_end", chart="bar", fill=0.6),
            tsvb_series("requests", "HTTP requests", [count()], query="event : http_request", colour="#6092C0", axis=1),
        ],
        interval=">=1m",
        description="What the deploys changed: activity around each deploy marker.",
    )
    board = dashboard(
        "minotaur-delivery",
        "Minotaur Maze: Delivery",
        "What changed, and when? (SRS 8.2)",
        [
            (notes, 0, 0, 16, 14),
            (deploys, 16, 0, 32, 14),
            (builds, 0, 14, 16, 12),
            (outcomes, 16, 14, 32, 12),
            (activity, 0, 26, 48, 13),
            (searches_by_id()["minotaur-deployments"], 0, 39, 48, 14),
            (searches_by_id()["minotaur-model-trained"], 0, 53, 48, 9),
        ],
        controls=[("build.keyword", "Build"), ("event.keyword", "Event")],
        control_view=PIPELINE,
        time_from="now-30d",
    )
    return [notes, deploys, builds, outcomes, activity, board]


# --- Minotaur model (Phase 4) ---------------------------------------------------------------------

LIVE_OUTCOMES = "event : prediction_outcome and from_fallback : false"


def accuracy(sid: str, label: str, query: str, *, split: dict | None = None, colour: str = "#54B399") -> dict:
    """Share of prediction_outcome events with correct : true (Appendix B, FR-M-16)."""
    return tsvb_series(
        sid,
        label,
        [
            {
                "id": f"{sid}-ratio",
                "type": "filter_ratio",
                "numerator": kql("correct : true"),
                "denominator": kql("*"),
                "metric_agg": "count",
            }
        ],
        query=query,
        split=split,
        colour=colour,
        formatter="percent",
    )


def model() -> list[dict]:
    notes = markdown(
        "minotaur-model-notes",
        "How well does the Minotaur predict?",
        "**How well does the Minotaur predict, per model version?** (SRS 8.2, FR-M-16)\n\n"
        "* **Live accuracy** is the share of `prediction_outcome` events with `correct : true`: ten per game, "
        "at 10 % ... 100 % of game time, written when the game ends. Fallback decisions "
        "(`from_fallback : true`) never count towards a model (Appendix B).\n"
        "* `model_version` is the model that made the decision: `model-<build>` for the ML Minotaur, "
        "`rule-based` for the nearest-exit baseline it replaced.\n"
        "* **Gate scores** are in the `model_trained` table: accuracy at 50 % of game time (the quality gate, "
        "FR-M-10) and over all checkpoints (`accuracy_mean`), measured offline on held-out games.\n"
        "* **Accuracy alert** (FR-M-16): when a model's live accuracy over all checkpoints is more than 10 "
        "points below its `accuracy_mean` gate score, with at least 300 outcomes, the rule writes a "
        "document to `minotaur-alerts` (table at the bottom).\n"
        "* Orange markers are app and model deploys. Filter `source` to compare humans and bots (FR-M-17).",
    )
    over_time = tsvb(
        "minotaur-model-accuracy-over-time",
        "Live exit-prediction accuracy by model version",
        AI,
        [accuracy("acc", "Accuracy", LIVE_OUTCOMES, split=split_terms("model_version.keyword", 10))],
        interval=">=1h",
        axis_min="0",
        description="prediction_outcome, all ten checkpoints, fallback decisions excluded.",
    )
    by_version = tsvb(
        "minotaur-model-accuracy-by-version",
        "Live accuracy by model version (whole time range)",
        AI,
        [accuracy("acc", "All checkpoints", LIVE_OUTCOMES, split=split_terms("model_version.keyword", 10))],
        deploys=False,
        kind="top_n",
        description="Compare with each model's accuracy_mean gate score in the model_trained table.",
    )
    at_gate = tsvb(
        "minotaur-model-accuracy-at-50",
        "Live accuracy at 50 % of game time (the quality-gate checkpoint)",
        AI,
        [
            accuracy(
                "acc50",
                "At 50 %",
                LIVE_OUTCOMES + " and game_time_pct : 50",
                split=split_terms("model_version.keyword", 10),
            )
        ],
        deploys=False,
        kind="top_n",
        description="Compare with each model's accuracy_at_gate (FR-M-10) in the model_trained table.",
    )
    by_source = tsvb(
        "minotaur-model-accuracy-by-source",
        "Live accuracy by player (drift, FR-M-17)",
        AI,
        [accuracy(f"src{i}", label, f"{LIVE_OUTCOMES} and {q}", colour=c) for i, (label, q, c) in
         enumerate(PLAYER_GROUPS)],
        interval=">=1h",
        axis_min="0",
        description="Humans against purposeful and aimless bots: a gap is drift the next training run can fix.",
    )
    outcomes = tsvb(
        "minotaur-model-outcomes-volume",
        "Prediction outcomes by model version",
        AI,
        [
            tsvb_series(
                "n",
                "Outcomes",
                [count()],
                query=LIVE_OUTCOMES,
                chart="bar",
                stacked="stacked",
                fill=0.8,
                split=split_terms("model_version.keyword", 10),
            )  # fmt: skip
        ],
        interval=">=1h",
        description="How many outcomes each accuracy point rests on (the alert needs 300).",
    )
    board = dashboard(
        "minotaur-model",
        "Minotaur Maze: Minotaur model",
        "How well does the Minotaur predict, per model version? (SRS 8.2, FR-M-16, FR-M-17)",
        [
            (notes, 0, 0, 16, 16),
            (over_time, 16, 0, 32, 16),
            (by_version, 0, 16, 16, 12),
            (at_gate, 16, 16, 16, 12),
            (outcomes, 32, 16, 16, 12),
            (by_source, 0, 28, 48, 13),
            (searches_by_id()["minotaur-model-trained"], 0, 41, 48, 12),
            (searches_by_id()["minotaur-alert-documents"], 0, 53, 48, 10),
        ],
        controls=[("source.keyword", "Player"), ("bot_style.keyword", "Bot style"), ("build.keyword", "Build")],
        control_view=AI,
        time_from="now-7d",
    )
    return [notes, over_time, by_version, at_gate, by_source, outcomes, board]


def searches_by_id() -> dict[str, dict]:
    return {s["id"]: s for s in searches()}


# --- files ----------------------------------------------------------------------------------------


def files() -> dict[str, list[dict]]:
    return {
        "data-views.ndjson": data_views(),
        "discover.ndjson": searches(),
        "dashboard-gameplay.ndjson": gameplay(),
        "dashboard-platform.ndjson": platform(),
        "dashboard-delivery.ndjson": delivery(),
        "dashboard-model.ndjson": model(),
    }


def render(objects: list[dict]) -> str:
    return "".join(json.dumps(o, sort_keys=True, ensure_ascii=False) + "\n" for o in objects)


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = []
    for name, objects in files().items():
        path = HERE / name
        text = render(objects)
        if check:
            if not path.is_file() or path.read_text() != text:
                stale.append(name)
        else:
            path.write_text(text)
            print(f"wrote {path.relative_to(REPO)}: {len(objects)} objects")
    if stale:
        print(f"out of date: {', '.join(stale)}; run python3 elk/kibana/build_saved_objects.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
