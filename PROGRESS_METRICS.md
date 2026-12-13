# Progress metrics

The Progress chart plots one metric at a time for each visible prompt revision. The x-axis follows prompt creation order, with prompt IDs shown beneath the chart. Lines connect a revision to its direct parent when both have a measurement. At a fork, the earliest child continues the parent’s color and each additional child starts a new color. Expand **Chart values** to see the measurements, parent IDs, and contributing run counts.

Select any combination of models and codebases. A run must match both filters when both have selections. An empty filter includes all values for that field.

| Metric | Calculation |
| --- | --- |
| **Correct installation (%)** | Correctly installed benchmark items divided by **all expected benchmark items**, including the browser pixel when it is part of the benchmark. Missing, partial, and incorrect items earn zero credit. This is the primary metric and the default chart view. |
| Event discovery (%) | Expected conversion events located in at least one captured Gravity CLI discovery plan, divided by all expected conversion events in the run’s discovery benchmark. The browser pixel is excluded, as in the Overview discovery chart. Runs qualify as soon as a plan is captured. |
| Event installed (%) | Benchmark items counted as installed by the run’s evaluation rubric divided by all expected benchmark items. Correct, partial, and incorrect installations all contribute to coverage. |
| Correct (%) | Items graded correct divided by installed benchmark items. Measures the quality of the installations found. |
| Partial (%) | Items graded partial divided by installed benchmark items. A partial installation meets only some of its rubric requirements. |
| Incorrect (%) | Items graded incorrect divided by installed benchmark items. An installation was found and graded incorrect under the rubric. |
| Not installed (%) | Expected benchmark items minus items counted as installed, divided by all expected benchmark items. Under the current rubric this includes items that received no installation credit because discovery could not be verified. |
| Steps to completion (count) | Agent messages plus recorded tool calls in the installation transcript. Tool results, the starting prompt, and the final diff are excluded. Fewer steps is better. |
| Install time (seconds) | Elapsed time between the earliest and latest timestamped transcript events. This measures the observed installation session and excludes queue time and the separate judging step. It needs at least two timestamps. |
| Verbosity | Placeholder in the metric selector. The harness has no verbosity measurement yet. |
| Tool calls (count) | Number of recorded tool-call events in the installation transcript, including file edits and failed calls. Tool results are excluded. |
| File changes (count) | Number of file entries in the final Git diff. An added, modified, deleted, or renamed file contributes one entry when reported that way in the diff, regardless of how many edits were made to it. |

Percentage points pool each metric’s numerator and denominator across qualifying runs. For example, 2 correct items out of 5 expected in one run and 1 out of 2 in another produce a Correct installation point of 3 out of 7, or 42.9%. Count and time points are arithmetic means across runs with the required evidence.

Missing evidence and zero denominators leave gaps. Older evaluations contribute to metrics for which they recorded the required counts. Steps and time exclude sessions recorded as incomplete. Tool calls and file changes can use evidence from incomplete sessions. A recorded empty diff counts as zero file changes.
