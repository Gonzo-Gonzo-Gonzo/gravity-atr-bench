# Gravity tracking evaluations

Compare how coding agents follow Gravity's tracking setup prompt across pinned applications. The local app stores prompts and results in SQLite and shows the expected events, results by codebase and model, and evidence from each run.

The Codebases page also lists the local application collection. Each local entry uses a project-relative `repoPath` and an immutable `repoRef`. To inspect an application, clone its bundle from this directory and open the cloned README. For example, `git clone codebase-source/custom-cake-studio.bundle ../custom-cake-studio` checks out Juniper Cake Studio. Review status, pins and benchmark coverage are recorded in [CODEBASE_CATALOGUE_PROGRESS.md](CODEBASE_CATALOGUE_PROGRESS.md). For a local run the Gauge CLI passes the selected bundle into the evaluation runtime, which clones it before Gauge checks out the pinned commit. Rebuild the runtime image when upgrading an existing installation.

## Start the app

Use Python 3.11+ with SQLite 3.37+, Node.js 22.13+, and Docker with Linux containers. On Windows, run these commands in WSL with Docker integration enabled. `npm ci` installs Gauge 0.37, which requires a Unix host for local sessions.

```sh
npm ci
docker build -f Dockerfile.gateway -t gravity-eval-gateway:1 .
docker build -f Dockerfile.runtime -t gravity-eval-runtime:1 .
python3 -m gravity_eval
```

Open [the local app](http://127.0.0.1:8765). Use Inputs to pair a prompt revision with an exact Gravity CLI version. Create a child Input to test a different prompt or CLI. A prompt can use `{{platform}}` and `{{advertiser}}`. Start a test to choose an Input, one or more codebases, a coding agent, and its models. Use Evaluate after Gauge records the session. Provider-side web search is disabled for Codex runs.

- **Codex CLI** accepts a local ChatGPT login (`codex login`) or an OpenAI API key.
- **Claude Code** accepts a local Claude Code login (`claude auth login`) or an Anthropic API key.
- **Pi** uses an [OpenRouter API key](https://openrouter.ai/settings/keys). OpenRouter bills model usage to that account.

API-key runs use Gauge's containerized harness. Enter the key for the batch or set `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `OPENROUTER_API_KEY` in the app server's environment. Confirm the provider's usage charges before starting each API-key batch. The app does not save the key with the batch or run. For an existing installation, rerun the gateway build command above to enable OpenRouter access.

Evaluation uses TypeSafe Jev. Set `TYPESAFE_API_KEY` in the app server's environment or put `TYPESAFE_API_KEY='your-key'` in `~/.config/gravity-eval/jev.env` on the machine running the server. The app reads that file when the environment variable is absent. Get a key from the [TypeSafe console](https://console.typesafe.ai).

The run records the rendered prompt, codebase commit, and requirements at launch. The run directory under `.gravity/runs/` retains the Gauge artifacts, including the patch from the pinned base commit. SQLite holds the result and evidence for comparison. Editing a prompt starts a new revision in the prompt scorecard.

**Investigate errors** becomes available on the test run page when the Codex CLI on the app server has an active ChatGPT login. It uses that login to analyze saved evidence from any harness. The timeline shows a summary and arrows with explanations, and the **Findings** filter shows just the annotated steps. The latest successful investigation is saved with the run.

## What the evaluation measures

- Define each codebase once in `cases/codebases.json` with an explicit `platform` for the prompt and `requirementsVersion: 4`. Each expected item, including the browser pixel, declares its `event`, repository-relative `fileHint`, `musts` and `mustNots`. Restart the app after catalog edits. Each run saves these criteria for judging.
- Jev receives structured session data and the source patch in one request. The app records installation separately from correctness. An installed item is Correct when it meets all MUSTs and Partial otherwise. Violated MUST NOTs are reported separately. Discovery reflects the captured CLI plan and the agent's consideration or installation attempts.
- The prompt score averages installation percentages for scored runs of the current revision. Jev also evaluates environment failure in the same request. Runs labeled `env failure` remain visible in history and are excluded from benchmark statistics. Agent implementation mistakes count in the score.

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
