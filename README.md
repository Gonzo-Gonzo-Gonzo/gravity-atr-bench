# Gravity tracking evaluations

Compare how coding agents follow Gravity's tracking setup prompt across six pinned applications. The local app stores prompts and results in SQLite and shows the expected events, results by codebase and model, and evidence from each run.

## Start the app

Use Python 3.11+ with SQLite 3.37+, Node.js 22.13+, Docker with Linux containers, and the Codex CLI for evaluation. On Windows, run these commands in WSL with Docker integration enabled. Gauge 0.37 requires a Unix host for local sessions.

```sh
npm ci
docker build -f Dockerfile.gateway -t gravity-eval-gateway:1 .
docker build -f Dockerfile.runtime -t gravity-eval-runtime:1 .
codex login
python3 -m gravity_eval
```

Open [the local app](http://127.0.0.1:8765). Use Prompts to create or revise a prompt. A prompt can use `{{platform}}` and `{{advertiser}}`. Start a test to choose a prompt, one or more codebases, and a Codex model. Use Evaluate after Gauge records the session. This release uses the Codex harness with provider-side web search disabled.

The run records the rendered prompt, codebase commit, and requirements at launch. The run directory under `.gravity/runs/` retains the Gauge artifacts, including the patch from the pinned base commit. SQLite holds the result and evidence for comparison. Editing a prompt starts a new revision in the prompt scorecard.

## What the evaluation measures

- Each codebase lists its expected events and optional file hints. The browser pixel counts as one required item. The scorecard gives two fractions over that list: items installed and items installed correctly. The installation percentage measures presence. Each verdict cites its evidence. Additional installed events appear separately and do not change the denominator.
- The clarity score reflects one rating of how clearly and concisely the agent explains what was installed and what the user needs to do next. The judge also reports specific communication verdicts, with quotes verified against user-visible assistant messages. Tool output cannot satisfy a communication check.
- The overall prompt score gives installation and clarity equal weight and averages runs with both scores for the current prompt revision.
- Findings describe the available evidence. The judge reads the source patch and trace. An application behavior that requires runtime evidence remains unverified when the trace lacks that evidence.

## Network isolation

The simulation uses the project's Docker gateway and a synthetic advertiser credential. Matching Gravity setup and event requests are answered by fixtures. Unmatched routes are blocked, including routes on unlisted Gravity hosts. The gateway allows the HTTPS documentation site and essential model, Git, and package endpoints. The shipped branch is exercised against a local bare Git repository and the CLI can print a simulated compare link. The hosted PR, live billing, and browser login approval flows require separate test environments. See [the fixture schema](schemas/fixture.schema.json) for the route format and [the isolation test](tests/test_isolation.py) for how egress is measured.

Run the local test suite with:

```sh
python3 -m unittest discover -s tests
```

After building the gateway image, run the Docker egress probe:

```sh
GRAVITY_TEST_DOCKER=1 python3 -m unittest discover -s tests -p test_isolation.py -v
```
