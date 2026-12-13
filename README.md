# Gravity tracking evaluations

Compare how coding agents follow Gravity's tracking setup prompt across pinned applications. The local app stores prompts and results in SQLite and shows the expected events, results by codebase and model, and evidence from each run.

The Codebases page also lists the local application collection. Each local entry uses a project-relative `repoPath` and an immutable `repoRef`. To inspect an application, clone its bundle from this directory and open the cloned README. For example, `git clone codebase-source/custom-cake-studio.bundle ../custom-cake-studio` checks out Juniper Cake Studio. Review status, pins and benchmark coverage are recorded in [CODEBASE_CATALOGUE_PROGRESS.md](CODEBASE_CATALOGUE_PROGRESS.md). For a local run the Gauge CLI passes the selected bundle into the evaluation runtime, which clones it before Gauge checks out the pinned commit. Rebuild the runtime image when upgrading an existing installation.

## Start the app

Use Python 3.11+ with SQLite 3.37+, Node.js 22.13+, Docker with Linux containers, and the Codex CLI for evaluation. On Windows, run these commands in WSL with Docker integration enabled. Gauge 0.37 requires a Unix host for local sessions.

```sh
npm ci
docker build -f Dockerfile.gateway -t gravity-eval-gateway:1 .
docker build -f Dockerfile.runtime -t gravity-eval-runtime:1 .
codex login
python3 -m gravity_eval
```

Open [the local app](http://127.0.0.1:8765). Create a Case to pin a prompt revision, an exact Gravity CLI version, and a codebase commit. Branch from a Case to compare a change to any of the three. A prompt can use `{{platform}}` and `{{advertiser}}`. Start a test to choose a Case and one or more Codex models. Use Evaluate after Gauge records the session. This release uses the Codex harness with provider-side web search disabled.

The run records the rendered prompt, codebase commit, and requirements at launch. The run directory under `.gravity/runs/` retains the Gauge artifacts, including the patch from the pinned base commit. SQLite holds the result and evidence for comparison. Editing a prompt starts a new revision in the prompt scorecard.

## CLI snapshots

Each directory under `cli-snapshots/` contains the published npm tarball and its SHA-512 integrity value. Inspect a release with `tar -tf cli-snapshots/0.1.1/tracking.tgz` or read a file with `tar -xzOf cli-snapshots/0.1.1/tracking.tgz package/package.json`.

Archive another release with `python -m gravity_eval.snapshots VERSION` and commit the resulting directory. The Cases page lists archived releases. Each run mounts only its selected package as a Gauge files input, verifies its bytes before launch, and records its integrity in the run evidence. Rebuild the gateway image after upgrading for the npm package download restriction.

## What the evaluation measures

- Define each codebase once in `cases/codebases.json` with `requirementsVersion: 3`. Each entry in `eventRequirements` needs an `event`, a repository-relative `fileHint`, and `instructions` describing the successful trigger and exclusions. Restart the app after catalog edits. The judge uses the saved run snapshot, and the coding agent does not receive the answer key. The browser pixel counts as one required item. The scorecard gives two fractions over that list: items installed and items installed correctly. Rubric 8 requires captured CLI discovery and evidence of installation for credit. A located event or detected pixel layout/initialization satisfies discovery. Missing plans show Unknown and earn no installation credit. Correct, Partial and Incorrect count as installed. Only installed items receive correctness grades. Discovered minus installed counts missed installations among discovered items. The observed grade remains visible for manual installs. Each verdict cites its evidence. Additional installed events appear separately and do not change the denominator.
- The prompt score averages installation percentages for scored runs of the current revision. Correctness is reported separately.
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
