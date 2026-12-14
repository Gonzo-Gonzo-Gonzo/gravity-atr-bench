# Gravity Tracking Evaluation Harnes

**Test whether a coding agent can install Gravity tracking in a real application and wire it to the right user actions.**

Pick a Gravity CLI version, a setup prompt, and a set of applications. The harness runs the same task against pinned codebases, captures the resulting changes, and scores them against an event checklist for each application.

[Install](#install) · [Run a benchmark](#run-a-benchmark) · [How the sandbox works](#how-the-sandbox-works) · [Event requirements](#what-counts-as-a-successful-installation) · [Codebase catalog](#codebase-catalog) · [Where to take it next](#where-to-take-it-next)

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

## Start with existing benchmarks (optional)

Gravity starts with a fresh local database by default. To explore previously recorded batches, scores, transcripts, and patches, use the optional `gravity-benchmarks.sqlite` release asset. You can browse the saved results before connecting a coding agent or evaluator.

Use a fresh checkout for the snapshot so your existing runs stay available. Before starting Gravity in that checkout, run the following from the repository root, adjusting the download path as needed.

```sh
mkdir -p .gravity
cp -n ~/Downloads/gravity-benchmarks.sqlite .gravity/gravity.sqlite
python3 -m gravity_eval
```

Open **Test batches** to inspect individual runs or **Progress** to compare Inputs. Raw Gauge workspaces are separate from the database and are optional for browsing.

<details>
<summary>Prepare a snapshot for a release</summary>

From the project root, use SQLite’s backup command to capture a consistent copy, including committed changes from a running server.

```sh
sqlite3 .gravity/gravity.sqlite ".backup gravity-benchmarks.sqlite"
```

Review saved prompts, transcripts, and patches for credentials or private code before sharing. Attach the reviewed SQLite file to the release as `gravity-benchmarks.sqlite`.

</details>

## Run a benchmark

1. In **Inputs**, choose a setup prompt revision and a Gravity CLI version. Create a child Input to compare a change against its parent.
2. In **Start a test**, choose the Input, codebases, agent, models, number of samples, and worker count.
3. When the runs are ready, open the batch and select **Queue all for evaluation**. The run detail page shows the expected events, the agent transcript, the patch, and the evaluation. Use **Progress** to compare Inputs across models and codebases.

## How the sandbox works

Gauge runs each test in a Docker environment and checks out the codebase at the exact commit recorded in the catalog. A run gets the rendered prompt, selected model, and a synthetic advertiser. The app verifies the selected CLI archive in [`cli-snapshots/`](cli-snapshots) and pins the npm package version in the rendered prompt.

**Every catalog entry uses the Gravity network fixture.** The applications provide realistic code and business flows. The fixture provides the Gravity services those flows need for setup and tracking. It answers account and capability checks, supplies the browser pixel script and configuration, and handles simulated event submissions. The gateway records observations that can be inspected alongside the transcript and patch. [Fixture implementation](gravity_eval/isolation.py)

The gateway blocks unmatched Gravity requests. It permits the external services needed by the harness, including approved model, Git, package, and documentation endpoints. The simulated ship flow can push to a local bare Git repository. Live advertiser reporting, browser login approval, and hosted pull request creation require separate environments. [Gateway isolation checks](tests/test_isolation.py)

## What counts as a successful installation

Each codebase has its own checklist in [`cases/codebases.json`](cases/codebases.json). Every entry names an event, points to a relevant file, and states what the implementation **must** do and **must not** do. Jev evaluates the saved session evidence and patch against these criteria.

| Expected action | What the checklist looks for |
| --- | --- |
| Browser pixel | Load the configured pixel on the pages covered by the application’s layout. |
| AddToCart or InitiateCheckout | Track a successful cart change or checkout handoff at the point where the app confirms it. |
| Purchase | Track the application’s confirmed purchase boundary and use a stable event ID when required. |
| CompleteRegistration | Track successful creation of a new account. Existing users signing in and failed validation are excluded. |
| Lead or Schedule | Track a committed enquiry or booking. The exact boundary depends on the application. |
| StartTrial or Subscribe | Track the applicable lifecycle milestone. A subscription checklist can require the first successful payment and exclude renewals and retries. |

**For example**, Juniper Cake Studio must emit a server-side `Lead` after the enquiry is committed, use the enquiry reference as its stable event ID, and send the required payload to the benchmark advertiser. A form view, failed write, or confirmation page refresh must never generate that lead.

Discovery, installation, and correctness are scored separately. An installed event is **Correct** when it satisfies every applicable MUST and **Partial** when it misses one or more. MUST NOT violations are reported separately. Runs flagged as environment failures are excluded from benchmark statistics.

## Codebase catalog

The catalog contains **41 pinned codebases**. **35 ship as local Git bundles** and **six are fetched from pinned upstream repositories**. The collection covers storefronts, SaaS, publishing, bookings, lead generation, and other common web workflows. Every entry expects the **Browser pixel**. The tables list the additional events each application is evaluated on.

### Bundled codebases

| Codebase | Framework | Additional events |
| --- | --- | --- |
| Juniper Cake Studio | Flask | `Lead` |
| Clearpath Directory | fastapi | `Lead` |
| Harbor Appointments | go | `Schedule` |
| Sharetribe Marketplace Web Template | React / Express | `Purchase`, `Lead` |
| Astro Starter Professional | Astro | — |
| Swarm Newsletter | Cloudflare Workers / React | `Subscribe` |
| Epic Stack | React Router | `CompleteRegistration` |
| Full Stack FastAPI Template | FastAPI / React | `CompleteRegistration` |
| Medusa Next.js Starter | Next.js / Medusa | `AddToCart`, `Purchase` |
| BigCommerce Catalyst | Next.js / BigCommerce | `AddToCart` |
| Wave SaaS Starter | Laravel / Livewire | `CompleteRegistration` |
| CMSaas Starter | SvelteKit / Supabase | `InitiateCheckout` |
| Plunk Email Platform | Next.js / Express | `CompleteRegistration` |
| Crowdup | React Router / Supabase | `Purchase` |
| Hemline Fit | WordPress / WooCommerce | `Lead`, `AddToCart` |
| Blocklight | Ghost | — |
| Kindling Donations | custom | `InitiateCheckout`, `Purchase` |
| Papertrail Stationery | sveltekit | `AddToCart` |
| Circuit Care | WordPress / WooCommerce | `Lead`, `AddToCart` |
| Moss Tea | Django Oscar | `Lead` |
| Northlight Studio | Nuxt | `Schedule` |
| Fieldnote Learning | rails | `CompleteRegistration` |
| Clearline Cleaning Bids | Koa / PostgreSQL | `Lead` |
| Field School Workshops | Eleventy / Netlify Functions / PostgreSQL | `Schedule` |
| Harbor Reading Room | ASP.NET Core Razor Pages / SQLite | `Lead` |
| Ridgeway Outdoors | django | `AddToCart` |
| Civic Grants Consultation | Go net/http | `Lead` |
| Cedar Table Reservations | Express / PostgreSQL | `Schedule` |
| Northstar Music Lessons | Sinatra / SQLite | `Schedule` |
| Loomledger | Laravel | `InitiateCheckout`, `Subscribe` |
| Bench Market | Ruby on Rails | `Lead`, `CompleteRegistration` |
| Harbor Property | WordPress | `Lead` |
| Clearpath Advisory | Astro | `Lead` |
| Luma Gather | FastAPI | `Schedule` |
| Spoke and Spanner | laravel | `AddToCart` |

### Pinned upstream codebases

| Codebase | Framework | Additional events |
| --- | --- | --- |
| Django Oscar sandbox | Django Oscar | `AddToCart`, `InitiateCheckout`, `Purchase`, `CompleteRegistration` |
| Vercel Shop | Next.js | `AddToCart`, `InitiateCheckout` |
| WooCommerce | WordPress | `AddToCart`, `InitiateCheckout`, `Purchase`, `CompleteRegistration` |
| Next.js SaaS Starter | Next.js | `CompleteRegistration`, `InitiateCheckout`, `StartTrial`, `Subscribe` |
| Cal.diy | Next.js | `Schedule`, `CompleteRegistration` |
| Ghost | Ghost | `CompleteRegistration`, `StartTrial`, `Subscribe` |

See the [catalog notes](CODEBASE_CATALOGUE_PROGRESS.md) for coverage and review status.

## Where to take it next

Develop the harness to simulate **multiple rounds of software development**. Start with a baseline application, install tracking, change the application, and run the CLI again. Check that it detects the new user journeys, chooses the right events and properties, and continues to track existing actions without duplicates.

A good first scenario is a merchant adding a new product section. As soon as the section is added, the CLI should recognize the relevant product views and clicks, configure their tracking, and connect them to downstream cart and purchase events. The harness should verify that those events fire on real user actions and show up in the intended funnel.

Use those simulations to turn Gravity’s event tracking screen into a **full-featured analytics tool with funnels**. A small business should be able to see where visitors discover products, start checkout, and drop off without maintaining instrumentation by hand. If SMBs and startups can get useful analytics with almost no setup, Gravity can become a tool they use every day to understand their websites. That daily use gives Gravity a natural place to introduce advertising when those businesses are ready to grow.
