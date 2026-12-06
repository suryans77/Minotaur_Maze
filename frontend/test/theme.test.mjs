// Checks for the page themes in site/style.css: node --test frontend/test
//
// The default theme and the bronze demo theme (docs/PHASE3_GATE.md) must
// define the same colours with readable contrast, in light and dark mode,
// and index.html may only switch to a theme that exists. These hold whether
// the demo push has turned the bronze theme on or not.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const css = readFileSync(new URL("../site/style.css", import.meta.url), "utf8");
const html = readFileSync(new URL("../site/index.html", import.meta.url), "utf8");

// Every rule as { media, selector, vars }: enough of a CSS parser for this file.
function rules(text) {
  const out = [];
  const source = text.replace(/\/\*[\s\S]*?\*\//g, "");
  const walk = (body, media) => {
    let depth = 0;
    let start = 0;
    let head = "";
    for (let i = 0; i < body.length; i++) {
      if (body[i] === "{") {
        if (depth === 0) {
          head = body.slice(start, i).trim();
          start = i + 1;
        }
        depth++;
      } else if (body[i] === "}") {
        depth--;
        if (depth === 0) {
          const inner = body.slice(start, i);
          if (head.startsWith("@media")) walk(inner, head);
          else {
            const vars = Object.fromEntries([...inner.matchAll(/(--[\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
            out.push({ media, selector: head, vars });
          }
          start = i + 1;
        }
      }
    }
  };
  walk(source, "");
  return out;
}

const DARK = "@media (prefers-color-scheme: dark)";

function palette(selector, dark) {
  const all = rules(css);
  const pick = (sel, media) => Object.assign({}, ...all.filter((r) => r.selector === sel && r.media === media).map((r) => r.vars));
  const colours = { ...pick(":root", ""), ...(dark ? pick(":root", DARK) : {}) };
  if (selector !== ":root") Object.assign(colours, pick(selector, ""), dark ? pick(selector, DARK) : {});
  return colours;
}

function luminance(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const lin = (c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const THEMES = { default: ":root", bronze: ':root[data-theme="bronze"]' };

for (const [name, selector] of Object.entries(THEMES)) {
  for (const dark of [false, true]) {
    test(`${name} theme (${dark ? "dark" : "light"}) is readable`, () => {
      const c = palette(selector, dark);
      for (const key of ["--bg", "--fg", "--muted", "--accent", "--bad"]) {
        assert.match(c[key] ?? "", /^#[0-9a-f]{6}$/i, `${key} is a colour`);
      }
      // WCAG AA for normal text: 4.5:1.
      assert.ok(contrast(c["--fg"], c["--bg"]) >= 4.5, "text on background");
      assert.ok(contrast(c["--muted"], c["--bg"]) >= 4.5, "muted text on background");
      assert.ok(contrast("#ffffff", c["--accent"]) >= 4.5, "button label on accent");
    });
  }
}

test("the bronze theme changes what people see", () => {
  const plain = palette(THEMES.default, false);
  const bronze = palette(THEMES.bronze, false);
  for (const key of ["--bg", "--fg", "--accent"]) assert.notEqual(bronze[key], plain[key], key);
});

test("index.html only selects a theme that exists", () => {
  const theme = html.match(/<html[^>]*\sdata-theme="([^"]*)"/)?.[1];
  if (theme !== undefined) assert.ok(theme in THEMES && theme !== "default", `unknown theme ${theme}`);
  assert.match(html, /<html lang="en"( data-theme="bronze")?>/, "the switch is the one documented line");
});
