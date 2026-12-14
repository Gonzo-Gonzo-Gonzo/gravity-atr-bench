# Gravity Tracking Evaluation Harnes

**Test whether a coding agent can install Gravity tracking in a real application and wire it to the right user actions.**

Pick a Gravity CLI version, a setup prompt, and a set of applications. The harness runs the same task against pinned codebases, captures the resulting changes, and scores them against an event checklist for each application.

[Install](#install) · [Run a benchmark](#run-a-benchmark) · [How the sandbox works](#how-the-sandbox-works) · [Event requirements](#what-counts-as-a-successful-installation)

## Install

You’ll need **Python 3.11+** with **SQLite 3.37+**, **Node.js 22.13+** with npm, and **Docker** running Linux containers. On Windows, use a WSL distribution with Docker integration enabled. Run the commands below from the repository root in that Linux shell.

```sh
npm ci
docker build -f Dockerfile.gateway -t gravity-eval-gateway:1 .
docker build -f Dockerfile.runtime -t gravity-eval-runtime:1 .
python3 -m gravity_eval
```

Open [Gravity at localhost:8765](http://127.0.0.1:8765).

**Connect a coding agent.** Sign in on the machine running the app with `codex login` or `claude auth login`. You can also enter an OpenAI or Anthropic API key when launching a batch. Pi uses OpenRouter. To configure keys on the server, use `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `OPENROUTER_API_KEY`. The provider can bill API-key runs.

**Connect the evaluator.** Get a TypeSafe Jev key and set `TYPESAFE_API_KEY` before starting Gravity. The app also accepts a line such as `TYPESAFE_API_KEY='your-key'` in `~/.config/gravity-eval/jev.env`. [TypeSafe console](https://console.typesafe.ai)

On first launch, Gravity loads the bundled benchmark database. Open **Test batches** to explore the saved results.

## Run a benchmark

1. In **Inputs**, choose a setup prompt revision and a Gravity CLI version. Create a child Input to compare a change against its parent.
2. In **Start a test**, choose the Input, codebases, agent, models, number of samples, and worker count.
3. When the runs are ready, open the batch and select **Queue all for evaluation**. The run detail page shows the expected events, the agent transcript, the patch, and the evaluation. Use **Progress** to compare Inputs across models and codebases.

## How the sandbox works

Each test runs in a container. Requests for Gravity services are handled by local fixtures, so the test sends no network requests to Gravity servers.

## What counts as a successful installation

Each codebase is pinned to a specific commit and has its own checklist of expected events. For example, Juniper Cake Studio should send a `Lead` when it saves a new enquiry. Refreshing the confirmation page should never send a second lead. The evaluator checks the run evidence against these rules and reports which events were installed and which met every required condition. [Browse the codebase checklists](cases/codebases.json)
