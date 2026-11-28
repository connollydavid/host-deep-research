# host-deep-research

One task in; a report, a source ledger and a receipt out. The shim runs the
pinned OpenCode v2.4.2 binary and the confirmed deep-research arm in an
isolated scratch tree, reads the real replies and fetched pages from the
engine's database, and validates the run contract. It does not score the
report; the selection and confirmation harness do that.

## Prerequisites

- OpenCode v2.4.2, binary digest
  `523b1502d1d556998b0904235cef65eb1d8cf8362b4e2faa7ae7a170c9a44cd4`.
  The shim refuses another binary.
- Python 3.11 or later.
- `ROPE_BEARER` in the environment for the pinned route
  `api.d07yx58.net/qwen3.8-flash-next`.

## Run

```sh
host-deep-research run \
  --task task.json \
  --out out/ \
  --opencode /path/to/opencode-v2.4.2/opencode \
  --arm null
```

The task is the plan's task schema: a key, kind, digest and either a house
question with `must_cover` or a SimpleQA row reference. The output carries
`report.md`, `sources.json`, `fetch-log.jsonl`, `snapshots/`, `replies.jsonl`,
`result.json` and the run receipt. A valid run exits 0; a contract failure or
budget exhaustion exits 1 with the reason in `result.json`.

`--arm` selects the bundled arm. `null` is the frozen control prompt with the
built-in `websearch`/`webfetch` tools; `hffmnnj` is the pinned plugin with its
embedding mode off. The default comes from `default_arm` in `pins.json`; the
plan sets it to the confirmed arm after the confirmation.

`--keep` leaves the scratch tree for inspection; `--scratch` places it at a
chosen path.

## Verify

```sh
host-deep-research verify --pins --opencode /path/to/opencode
host-deep-research verify --self-test
```

The first checks the binary digest and prints the model pin. The second runs
the contract, receipt, reply-ledger and canonical-URL self-test without a model.

## The pins

`resources/pins.json` carries the harness tag and digests, the model provider,
route, deployment and limits, the SimpleQA benchmark, the search provider, the
budget caps, the arm licenses and each arm's native search route. The receipt
records the harness and model pins and the config digests.

The `hffmnnj` arm runs with `options.embedding.mode = "off"`: keyword search
only, no local model download. Its native search route is `none`; the null
arm's is `exa`. The optional `gptr-mcp` arm is out because it has no license at
its pin and is an MCP server rather than a deep-research arm.

## Contract

The source ledger carries, for every cited source, the URL, a verbatim quote
and a locator. The receipt carries the harness, model, search provider, budget
and config digests. Every cited URL must have a fetched page in the run's
fetch log; a Wikipedia permalink, action-API URL or REST summary URL resolves
to the article URL for that check. The report's explicit non-citation notes do
not become sources.

## Licensing

The component's own files are Unlicense. The bundled `hffmnnj.deep-research`
plugin is MIT at pin `d977301`; its license is copied at
`resources/arms/hffmnnj/LICENSE` and listed in `THIRD-PARTY.md`. The OpenCode
binary and the SimpleQA dataset are external prerequisites, recorded with
their pins and licenses in `THIRD-PARTY.md`.

## Build

```sh
cargo build --release --locked
cargo test --locked
cargo clippy --all-targets -- -D warnings
```

The release artifact is the single binary; `build.rs` embeds `resources/` so
the arm, prompts, pins and runner travel with it. The reproducible build and
its canonical digest are recorded in the host recipe (`host-lifecycle`), not
here.
