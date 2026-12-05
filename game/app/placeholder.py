"""The Phase 1 placeholder page (Build Plan, Phase 1).

Until the real game page exists (Phase 2), ``GET /`` serves this page so the
pipeline has something visible to deploy. Exit-gate check: edit
``PLACEHOLDER_TEXT``, push, and the page shows the new text and the new
build number after a refresh.

The smoke test reads the build number from the element ``id="build"``.
"""

from __future__ import annotations

from html import escape

from mazecore.buildinfo import BuildInfo

PLACEHOLDER_TEXT = "Minotaur Maze is under construction — deployed by Jenkins."


def render_page(info: BuildInfo, text: str = PLACEHOLDER_TEXT) -> str:
    build, commit, model = escape(info.build), escape(info.commit), escape(info.model_version)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Minotaur Maze</title>
<style>
  body {{ font-family: system-ui, sans-serif; max-width: 40rem; margin: 4rem auto; padding: 0 1rem; }}
  dl {{ display: grid; grid-template-columns: max-content auto; gap: .25rem 1rem; }}
  dt {{ font-weight: 600; }}
  code {{ font-size: .95em; }}
</style>
</head>
<body>
<h1>Minotaur Maze</h1>
<p id="message">{escape(text)}</p>
<dl>
  <dt>Build</dt><dd><code id="build">{build}</code></dd>
  <dt>Commit</dt><dd><code id="commit">{commit}</code></dd>
  <dt>Model</dt><dd><code id="model-version">{model}</code></dd>
</dl>
</body>
</html>
"""
