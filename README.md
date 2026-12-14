# Gravity Tracking Evaluation Harnes

**Test whether a coding agent can install Gravity tracking in a real application and wire it to the right user actions.**

Pick a Gravity CLI version, a setup prompt, and a set of applications. The harness runs the same task against pinned codebases, captures the resulting changes, and scores them against an event checklist for each application.

[Install](#install) · [Run a benchmark](#run-a-benchmark) · [How the sandbox works](#how-the-sandbox-works) · [Event requirements](#what-counts-as-a-successful-installation)

## Install and Run Locally

You’ll need **Python 3.11+** with **SQLite 3.37+**, **Node.js 22.13+** with npm, and **Docker** running Linux containers. On Windows, use a WSL distribution with Docker integration enabled. Run the commands below from the repository root in that Linux shell.

```sh
npm ci
docker build -f Dockerfile.gateway -t gravity-eval-gateway:1 .
docker build -f Dockerfile.runtime -t gravity-eval-runtime:1 .
python3 -m gravity_eval
```
On first launch, Gravity loads a database with exsiting benchmarked data. You can also run batches and evaluations yourself.

**Connect a coding agent.** Only if you want to run to test runs or have your agent investigate errors. Sign in on the machine running the app with `codex login` or `claude auth login` the app then let you use your token budget to run tests. You can also enter provider API keys or an OpenRouter key if you want to test Pi. To configure keys on the server, use `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `OPENROUTER_API_KEY`. 

**Connect the evaluator.** Only if you want to run evaluations on your test runs. Get a TypeSafe Jev key and set `TYPESAFE_API_KEY` before starting Gravity. The app also accepts a line such as `TYPESAFE_API_KEY='your-key'` in `~/.config/gravity-eval/jev.env`. [TypeSafe console](https://console.typesafe.ai). 



## Run a benchmark and Hillclimp

The system is designed to run inputs which are a combination of a prompt and a CLI version. Running a benchmark means giving an input to a coding agent and a codebase and evaluating if it successfully installs events in that codebase. You can create an offshoot from an existing input to make incremental progress, or you can create a new root. 


1. Go to inputs, pick an input you want to test and click **Run Test**. Alternatively you can click the arrow next to it and test that one if you want to hillclimb. 
2. Choose from the codebases, models and samples. They multiply eachother so these can be slow. Keep worker count appropriate to your machines cpabilities (usually between 3 and 6). Multiple batches can contribute to the stats for one input. 
3. When the runs are ready, open the batch and select **Queue all for evaluation**. The run detail page shows the expected events, the agent transcript, the patch, and the evaluation. Use **Progress** to compare Inputs across models and codebases.

It's better to be consistent across inputs when running tests. 

## Monitor Progress

Points in the graph represent a new version of an input, and multiple metrics you can use tor track the impact of your changes.For example, this shows the impact of the changes made on 12/12 (new CLI version and prompt) on the agents ability to discover events:
![alt text](7781ecab-ec0c-403a-a04e-44e5e8fb8068.png)

Discovering an event means the agent named the event or it was recommended by the CLI for installation. It does not mean it was previously installed or installed at all. 

There are two correct installation metrics. Correctness among discovered events = correctly installed events ÷ discovered events. Overall correctness = correctly installed events ÷ all required events. Both are expressed as percentages. 

## How the sandbox works

Each test runs in a docker container that clones a codebase, has a CLI installed and runs the prompt you give it. The system stores traces for the agent and the diffs it made to code. 

The session is conained, and will not reach your severs. The app uses an open source CLI internally to run these isolated sessions and wraps them to completely restrict reaching the gravity servers. 

## What counts as a successful installation

Each codebase is pinned has its own checklist of expected events with instructions for judging correctness and the file path where the event should be installed. There are 40 codebases that represent a variety of web applications.


## Original Idea. 

This app was build to test a very specific part of the gravity onboarding process. The moment when the user copys this prompt into their chat. They expect attribution to be installed in one shot, or for the agent to provide explicit intructions on what it's next steps are. Instead the agent provides unclear explanations that seem to assume that the user understands the prompt they have copy pasted. It also does not install event reliably and does not communicate clearly about what events have or have not been installed.

![alt text](image.png)

# What's next

I think we can develop this tool into something that can test the customers entire experience with attribution and analytics. Making prompts and MCP UIs that allow a user to seamless add rich analytics to their apps. For example if a user creates a new section on their site, gravity automatically installs all necessary events. Many startups don't have any marketing analytics set up. If you give them an easy way to just have that you can bring them into your ecosystem and make your platform central to their growth planning. 