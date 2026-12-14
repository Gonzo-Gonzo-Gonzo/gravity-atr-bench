# Gravity Conversions API project

I’m applying for a role at Gravity (trygravity.com). Ahead of the interview, I want to explore Gravity’s Conversions API and build a working integration that demonstrates my technical abilities and gives me something concrete to discuss.

## Refresh the bundled benchmark database

From the repository root, create a consistent snapshot of the local database:

```sh
sqlite3 .gravity/gravity.sqlite ".backup gravity-benchmarks-next.sqlite"
```

Review the snapshot for credentials and private content in saved prompts, transcripts, and diffs. Once reviewed, replace `benchmarks/gravity-benchmarks.sqlite` with the snapshot and commit the bundled file. Fresh installs load it on first launch.
