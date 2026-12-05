# Experiment PR scope: smoke test

## Background
Verify the experiment-specific scope check with a new Markdown report and no code changes.

## Reproduce
Open the PR and inspect the `Experiment PR scope` check and its changed files.

## Expected result
Exactly one new Markdown file under `experiments/` is in scope.

## Limitations
This checks paths and PR revision. It does not execute experiments or evaluate their scientific claims.
