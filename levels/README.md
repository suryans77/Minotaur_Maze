# The level: `levels/maze.json` + `config/game.yaml`

The game has one fixed level (SRS FR-G-01). It is defined by two files,
each the only source of truth for what it holds:

| File | Holds | Changes when |
|---|---|---|
| [`levels/maze.json`](maze.json) | Static topology: the grid and the three exit coordinates | The maze itself is redesigned |
| [`config/game.yaml`](../config/game.yaml), section `level` | Tunable settings: `safe_zone_radius`, `min_start_distance`, `min_route_turns`, `min_route_decisions`, `start_cell_count` | Balance is tuned (SRS §3.2) |

**Safe zones** and **start cells** appear in neither file. They are
derived from the two every time the level is loaded, so they can never fall
out of step with the maze or with the settings. The maze loader rejects a
maze file that tries to carry settings, safe zones or start cells.

Current level (Phase 4c), with the committed settings (safe-zone radius 2;
every route from a start at least 20 moves, 10 turns and 5 junctions; 12
start cells):

| | |
|---|---|
| Grid | 25 × 25 cells, a 12 × 12 room lattice |
| Exits | 3, in a pinwheel: `[1, 3]` (exit 0, west), `[21, 1]` (exit 1, north), `[17, 23]` (exit 2, south) |
| Braid ratio | 15.70 % (19 of 121 walls removed) |
| Safe zones | 7, 5 and 5 cells |
| Junctions | 35 of 306 walkable cells |
| Eligible start cells | 39 |
| Start cells | 12, labelled A–L in the viewer. Furthest exit: exit 0 for 4 of them, exit 1 for 4, exit 2 for 4 |
| Easiest way out of any start | at least 31 moves, 10 turns and 5 junctions |
| Generator seed | 2238 |

Until Phase 4c the exits were at `[11, 1]`, `[1, 19]` and `[23, 19]` (seed
1048, 10 start cells). All ten starts sat around the middle, so under
`game.active_exit: furthest` nine of them sent the player to the same exit.
The Phase 4c layout search (`docs/phase4c/exploration/`) chose this maze and
these exits, and the start cells are now shared out evenly between the exits
(see [Start cells](#start-cells-fr-g-17-derived)).

Validate it from `mazecore/`:

```sh
uv run python -m mazecore.maze                      # prints the measured properties; exit status 0/1
uv run python -m mazecore.maze --config other.yaml  # the same maze under other settings
uv run pytest test/test_level.py test/test_level_validation.py test/test_settings.py
```

To see it, with the start cells marked, run the maze viewer:
[`frontend/maze-viewer/`](../frontend/maze-viewer/README.md).

## `levels/maze.json` format

UTF-8 JSON, `format_version` 2. Field order is fixed by the generator so
diffs stay readable. Unknown fields are rejected.

| Field | Meaning |
|---|---|
| `format_version` | Always `2`. The loader refuses other values |
| `name` | Display name |
| `coordinates`, `legend` | Reminders of the conventions below. Not read by code |
| `generator` | The tool and the seed that produced this file |
| `width`, `height` | Grid size in cells |
| `exits` | `[{"id": 0, "cell": [x, y]}, ...]`, ids `0, 1, 2` |
| `grid` | `height` strings of `width` characters, `grid[y][x]` |

### Coordinates

A cell is `[x, y]` in JSON and `(x, y)` in Python. `x` is the column,
counted from 0 at the west edge. `y` is the row, counted from 0 at the north
edge. Row `y` of the grid is `grid[y]`, and the cell's character is
`grid[y][x]`. North is up on screen, so moving north means `y - 1`.

### Cells

| Char | Kind | Walkable |
|---|---|---|
| `#` | Wall | No |
| `.` | Floor | Yes |
| `E` | Exit | Yes, as a route's final cell only. See [Exits are endpoints](#exits-are-endpoints) |

Movement is one cell north, east, south or west onto a walkable cell. There
are no diagonal moves. Every distance and route below is measured on this
4-neighbour graph.

The grid is a **room lattice**, which is what makes "walls removed" countable:

- **Rooms** are at cells where `x` and `y` are both odd. There are 17 × 17 of
  them, and they are always walkable.
- **Pillars** are at cells where `x` and `y` are both even. They and the
  outer border are always wall.
- **Wall slots** are every other interior cell. Each sits between two
  orthogonally adjacent rooms and is either a wall (`#`) or opened (`.`).

An **exit** is a room on the outermost ring of rooms (`x` = 1 or 33, or
`y` = 1 or 33), marked `E` and listed in `exits`. The border wall beside it is
kept intact, so the exit is a cell the player steps onto, not a hole in the
map.

## `config/game.yaml`, section `level`

```yaml
level:
  safe_zone_radius: 2      # FR-G-05
  min_start_distance: 12   # FR-G-17
```

Both are required non-negative integers, and other keys in the section are
rejected. The SRS values are floors: validation fails if `safe_zone_radius`
is below 2 or `min_start_distance` is below 12, because going lower changes
the SRS rather than tuning within it. Raising either is a normal balance
change. The derived level follows automatically, and the tests prove it
(`test/test_settings.py`).

Other sections of `config/game.yaml` (Minotaur speed and so on) belong to
later phases and are ignored by the level loader.

## Definitions and checks

All checks live in [`mazecore/mazecore/maze.py`](../mazecore/mazecore/maze.py). The graph
algorithms are in [`mazecore/mazecore/graph.py`](../mazecore/mazecore/graph.py).

### Size: FR-G-01, at least 25 × 25

The grid must be at least 25 × 25 **cells**, which is how this level reads
FR-G-01's "a grid of at least 25×25". The level is 25 × 25 cells, a
12 × 12 room lattice, the minimum. (It was 35 × 35 until the first playtest;
before that the floor was a 25 × 25 room lattice, a 51 × 51-cell grid. The team
chose a smaller maze each time.)

### Braid ratio: FR-G-01, 10–20 % of walls removed

On an `Rx × Ry` room lattice there are `S = Rx(Ry−1) + Ry(Rx−1)` wall slots.
A perfect maze, with exactly one route between any two rooms, is a spanning
tree of the `R = Rx·Ry` rooms. So any perfect maze opens exactly `R − 1`
slots and keeps `S − (R − 1)` walls. With `O` slots open:

```
braid ratio = (O − (R − 1)) / (S − (R − 1))
            = walls removed beyond a perfect maze / walls a perfect maze has
```

Here `S = 544` and `R = 289`, so a perfect maze has 256 walls. This level
opens `O = 327` slots, which removes 39 of them: **15.23 %**. The ratio is
computed from the grid alone. It doesn't matter how the level was made. It
is 0 for a perfect maze and 1 when every slot is open, and both endpoints
are tested.

### Exits: FR-G-03, exactly 3

The grid must have exactly three `E` cells, and `exits` must list the same
three cells with ids 0, 1 and 2.

### Distance

Every distance is the **shortest walkable path**, counted in moves,
computed by breadth-first search from each exit over the full walkable
graph. That is how far the player actually has to travel, which is why it
was chosen over straight-line distance. Because walls force detours, some
start cells are closer than `min_start_distance` as the crow flies, and a
test asserts that this happens. Start F, `[21, 13]`, is 12 cells from exit 1
in a straight line but 68 moves away on foot. The other exits are not blocked when measuring distance.
Blocking them could only make distances longer, so this is the stricter of
the two choices for a minimum distance.

### Safe zones: FR-G-05, derived

The safe zone of an exit is every walkable cell whose distance (as above)
from that exit is at most `safe_zone_radius`, including the exit itself. With
radius 2, each zone in this level is the exit plus 2 cells either way along
the outer corridor, 5 cells in all. The Minotaur may never occupy a zone
cell. The player may. Enforcing this belongs to the movement rules in a
later phase.

Validation also makes sure the zones cannot make the maze unsolvable:

- the zones are pairwise disjoint;
- no start cell is in a zone;
- the cells outside all zones form one connected region. The Minotaur can
  therefore reach every part of the maze it is allowed in, and patrol
  between exits (FR-M-03). A zone that walls off a pocket fails;
- the player's routes may pass through zones.

### Exits are endpoints

An exit is a terminal endpoint. A route to exit `t`:

- **ends at `t`**: it reaches `t` exactly once, as its last cell, and never
  continues past it;
- **never passes through another exit**: during route validation, the
  other two exits are treated as blocked cells. Routes to `t` are counted
  in the walkable graph with those two cells removed.

This applies to every exit equally. Each of the three is a destination for
its own routes and an obstacle for the routes to the other two.

### Two distinct routes: FR-G-02

A **route** is a simple path: a sequence of distinct cells, each a
neighbour of the next, from the start cell to the exit, obeying the endpoint
rule above. Two routes are **distinct** if their cell sequences differ.
They **may share** any number of intermediate cells. Even sharing every cell
but one is allowed, as long as the sequences differ. Routes do *not* have to
be vertex-disjoint.

Every valid start cell must have **at least two distinct routes to each of
the three exits**. A start with only one route to any exit, or no route at
all, is rejected.

> This is the wording of SRS FR-G-02 in `docs/SRS.md`, which replaced the
> earlier "two disjoint routes" (see the SRS change table).

How it is decided, exactly and with no length cutoff:

- **The fact used.** Let `P` be any route from `s` to `t`. A second,
  distinct route exists **if and only if some step of `P` is not a bridge**.
  A bridge is a connection whose removal disconnects the graph.
  - If a step of `P` is not a bridge, `s` and `t` stay connected without
    it. Any route found then differs from `P`, because `P` uses that step.
  - If every step of `P` is a bridge, every route must cross each of them,
    in order, with nothing in between. So every route equals `P`.
- **Validator (all cells at once, O(V+E)).** For each exit, it builds the
  graph with the other exits removed and finds the bridges. It then takes
  one route per cell from a breadth-first tree rooted at the exit, and keeps
  the cells whose route has a non-bridge step.
- **Tests (constructive, exhaustive).** For every walkable cell far enough
  from every exit, and for each exit, the tests build the routes
  explicitly. First a shortest route `P`, then, for each step of `P`, a route
  that avoids that step. Each route is checked independently: a real walk on
  the maze, ending at the first arrival at its exit, touching no other exit.
  The two routes must differ. The resulting set must equal the validator's
  start set. On small random graphs, both methods are also compared with
  brute-force enumeration of every simple path.

### Route complexity: no straightforward way out

FR-G-17's distance rule alone lets in starts with an easy way out: in a
braid maze, loops often offer a long but nearly straight run to an exit. So
the team added two measures, each a minimum over **every** route under the
endpoint rule, not over one chosen route:

- **Turns**: the number of direction changes along a route. The fewest
  turns of any route to an exit must be at least `min_route_turns`.
- **Decisions**: junctions passed on the way. A junction is a walkable cell
  with three or more walkable neighbours, where the player has to choose. The
  start and the exit themselves don't count. The fewest junctions of any
  route to an exit must be at least `min_route_decisions`.

Both are exact 0-1 breadth-first searches in
[`mazecore/mazecore/graph.py`](../mazecore/mazecore/graph.py) (`fewest_turns`,
`fewest_marked`), with no length cutoff. They minimise over walks. That gives
the same answer as over simple paths, because cutting a loop out of a walk
never adds a junction and never adds a turn: a loop must turn at least once
to come back. How they are tested:

- On small random grid graphs, both are compared with brute-force
  enumeration of every simple path.
- On the level, the turns are recomputed by a different algorithm, a
  breadth-first search over straight runs.
- The junctions are recomputed by a heap-based search from the start side.

With the committed thresholds both rules filter. Of the 131 cells that meet
the distance and two-route rules, 55 need 10 or more turns, and 41 of those
also pass 5 or more junctions.

### Start cells: FR-G-17, derived

A cell is **eligible** when all of these hold:

1. it is walkable, is not an exit, and is not in any safe zone;
2. its distance (as above) to every exit is at least `min_start_distance`;
3. it has at least two distinct routes to every exit under the endpoint
   rule;
4. every route to every exit makes at least `min_route_turns` turns and
   passes at least `min_route_decisions` junctions;
5. (Phase 4c) one exit is strictly further from it, by walking distance,
   than the other two: its **furthest exit**. Under `game.active_exit:
   furthest` that is the exit a player starting there is sent to, so it is
   never decided by a tie.

With the committed settings, 41 cells pass rules 1–4 and 2 of them are tied
between two exits, so 39 are eligible. Their furthest exits are exit 0 for 6,
exit 1 for 27 and exit 2 for 6. The game uses `start_cell_count` (12) of
them, chosen by **farthest-point selection on walking distance, balanced
across the exits**:

- It starts with the cell whose easiest way out is hardest (most turns,
  then most junctions, then farthest).
- Then it repeatedly adds, among the eligible cells whose furthest exit has
  the fewest chosen cells so far, the one farthest from every cell chosen so
  far. An exit with no eligible cell left drops out.
- Ties go to the more complex cell, then to row-major order.

So the set is deterministic, it is spread across the maze, and each exit is
the furthest exit of the same number of start cells, give or take one (here
4, 4 and 4). Validation fails with `start-balance` if the counts differ by
more than one, and with `start-furthest-tie` if a start cell has no single
furthest exit. A test re-implements the selection and checks it gives the
same set. The start cells are listed by row, then column; the viewer labels
them A–L in that order. The game picks one at random each game (FR-G-17).
If fewer than `start_cell_count` cells are eligible, the level is rejected
(`start-count`).

## Regenerating

The maze is deterministic.
[`mazecore/tools/generate_maze.py`](../mazecore/tools/generate_maze.py) rebuilds it
byte for byte from the seed recorded in the file, and a test fails if the
file and the generator ever disagree.

```sh
cd mazecore
uv run python -m tools.generate_maze --check   # verify the committed file against its seed
uv run python -m tools.generate_maze           # search seeds from 2238 and rewrite the file
```

The generator carves a perfect maze with a seeded recursive backtracker,
then braids it in three passes. First it removes every dead end. Next, while
any articulation point remains, it opens a wall between two rooms that share
no biconnected component. Last, it opens random walls until the ratio
reaches 15 %, the middle of the band. It places the exits and keeps the
first seed from `BASE_SEED` upward whose level, derived with the settings in
`config/game.yaml`, passes the full validator, including the route-complexity
and start-balance rules.

`BASE_SEED` (2238) and the exit cells were chosen by the Phase 4c layout
search ([`docs/phase4c/exploration/`](../docs/phase4c/exploration/README.md)):
2,000 seeds × 21 exit placements, of which 13 layouts pass every rule with
at least four eligible start cells per furthest exit. Of those, this one
spreads its start cells furthest apart (mean walking distance between
starts 14.7), has the clearest furthest exits (on average 8 moves further
than the next exit) and the longest routes (67 moves on average).

`--check` uses only the recorded seed, not the settings, so changing a
setting never makes it fail. If a settings change makes the current maze
invalid, `python -m mazecore.maze` and the tests fail instead.

Changing the maze changes the game for every model and every Kibana chart
(SRS §8.2 catch heatmap), so treat it like a contract.
