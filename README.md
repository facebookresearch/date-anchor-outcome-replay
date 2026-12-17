# Right Tool, Wrong Date: recorded date-anchor outcomes

This reader recounts one time-zone study slice. It ships only anonymous integer
cells, not a booking agent or a tool implementation. It does not rerun models,
rescore any episode, validate the original scoring, or reproduce the paper as a
whole.

## Run offline

Use a clean archive extraction on Linux with CPython 3.12 (tested with 3.12.15).
There are no packages to install. The archive contains only the files listed in
`TREE.json` plus `TREE.json` itself. Extract files as mode `0644` and directories
as `0755`. Get the manifest SHA-256 from the trusted review or archive receipt,
not from the extracted manifest. With that digest in `PIN`, run in the extracted
directory:

```bash
export PIN='<trusted manifest SHA-256>'
unshare --user --map-root-user --net -- bash -eu -c '
  python3.12 -I -B replay.py verify --manifest-sha256 "$PIN"
  python3.12 -I -B replay.py replay --manifest-sha256 "$PIN"
  PYTHONPATH=. python3.12 -B -S -m unittest discover -s tests -p test_replay.py -v
  python3.12 -I -B replay.py verify --manifest-sha256 "$PIN"
'
```

`replay` prints a single JSON object only after comparison succeeds. The other
command prints `verified`. An input, pin, or comparison failure exits nonzero.
Do not re-pin to silence a mismatch. If unprivileged network namespaces are not
available, run the commands inside an existing network-disabled Linux sandbox.
The commands take seconds and do not write under the extraction.

## What the counts mean

`cells.json` gives joint outcome counts for the same 672 task/seed/model
assignments in the requested-date and current-date arms, with four anonymous
strata of 168 pairs each. Matrix rows are requested-date outcomes; columns are
current-date outcomes. The no-date arm is separate and contains 336 assignments
from one seed; it is not another 672-pair comparison.

Each arm's report vector is ordered as: no measured prior; measured prior but
missing tool or final outcome; measurable and agrees with tool; measurable and
disagrees without overriding; measurable and overrides. An override requires a
measurable disagreement and a final answer equal to the prior. The last two
entries are the denominator for the conditional override rate:

| Reply date | Overrides / measurable disagreements | No prior / all assignments | Prior but incomplete / all assignments |
| --- | ---: | ---: | ---: |
| Requested | 29 / 269 | 94 / 672 | 46 / 672 |
| Current | 142 / 268 | 91 / 672 | 52 / 672 |
| None | 18 / 139 | 43 / 336 | 23 / 336 |

The paired assignments do not make the *conditional* denominators identical.
`changed_correct_pair` is a different table on the changed-zone subset, ordered
incorrect then correct on each axis. It counts missing or invalid outcomes as
incorrect. Its output is `[pairs, requested_correct, current_correct]`: 279/336
and 165/336 correct, respectively. Those 336 pairs overlap the 672 above; do not
add the populations. Every stratum has a higher current-date conditional
rate; this reader does not recalculate significance or confidence intervals.

`reference.json` contains marginals and paired-accuracy totals projected from
separate, already-frozen summaries, not from `cells.json`. The code compares
all projected entries. The joint cells themselves have no independent frozen
joint comparator: the external manifest authenticates their recorded projection.

## Limits

The no-date slice does not establish that removing the date cue helps. The
original study did not find a reliable gain for free lookup or provenance
labels; neither is replayed here. The holiday results are separate: answer form
accounted for most of that gain, support for the year cue was limited, and one
reply-year arm had an incoherent weekday. This reader does not reproduce any
holiday result or appendix inference or support the withdrawn date-transfer
explanation. It never exposes prompts, transcripts, targets, or live actions.

This is an unpublished review snapshot, not a public release or an
anonymous reviewer download. Distribution remains a separate decision.

## License

The reader code uses the MIT license in [LICENSE](LICENSE). This does not
change the scope of the reader or license the original study materials.
