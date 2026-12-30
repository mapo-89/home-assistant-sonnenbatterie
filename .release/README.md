# Release preparation

The public GitHub repository runs the full `Validate` workflow on pushes,
pull requests, and manual CI runs. Release checks use the tools in this directory
and require no private standards checkout or CI secrets. The notes generator,
changelog writer, and category definitions come from the shared Coding Standards
release tools.

Collect categorized English commits on `release/X.Y.Z`, cut from current
`main`. Squash reviewed feature and dependency PRs individually into the release
branch. Direct categorized commits are also supported. Open a draft release
PR to `main`. Ordinary changes leave version metadata and the changelog alone.

## Review the scope

Use Node.js 24 or newer. From the repository root, preview the automatically
categorized notes for the release branch:

```sh
node .release/release.mjs notes --version 0.1.2 --ref HEAD
node --test .release/*.test.mjs
```

The notes include categorized commits since the previous tag, including commits
that reached `main` after that tag. Use English for the README, changelog, and
release notes.

## Prepare the version once

Keep the PR as a draft while collecting changes. When the scope is final,
mark it ready for review and review the exact implementation commit. The
`Validate` workflow runs full application CI in both states. The separate
`Release policy` workflow owns the required `validate` status check and
blocks merging until the prepared version commit passes.

After reviewing the implementation and confirming green application CI, the
repository owner applies the `release-ready` label to authorize preparation.
Create that repository label once if it is missing. The preparation workflow
checks the exact SHA from the label event against the current ready PR, its
label, and the latest full CI. It then generates and pushes the version commit
to the release branch. For later implementation changes, remove and reapply
the label only after reviewing the new commit and verifying fresh CI.

If GitHub requests approval for checks triggered by the bot's push, approve the
runs from the PR. The required `Release policy` check verifies the prepared
metadata and waits for successful application CI on that exact head. If it
times out waiting for CI, rerun the policy check after the application run.

For explicitly authorized local preparation, fetch `main` and the release
tags and use a clean checkout of the current pushed release branch:

```sh
node .release/branches.mjs check-ci
node .release/branches.mjs prepare --reviewed-sha REVIEWED_IMPLEMENTATION_SHA
git show --stat HEAD
```

`check-ci` is read-only. `prepare` repeats the same checks before writing
anything. Both commands use the public GitHub API and accept an optional
`GH_TOKEN` with repository read access for API rate limits. They verify the
latest PR run and its required successful steps, the same-repository release
PR, current `main`, and the absence of an existing release tag. The maintainer
running `prepare` confirms the completed review by supplying the reviewed
implementation SHA. Preparation requires the PR to be ready for review and
the supplied SHA to match the verified PR head.

`prepare` creates a local version commit with the manifest, README badge,
and generated changelog entry. Review that commit before obtaining push
authorization. If implementation changes follow, wait for the full CI on the
new scope before preparing again.

## Review, merge, and publish

Once the version commit is pushed, require successful `Validate` and
`Release policy` on the exact prepared tip. PRs to `main` must come from a
release branch and carry the prepared metadata before merge.

Use a GitHub merge commit titled `🚀 Release: X.Y.Z` only with explicit
publication authorization. The separate `Release` workflow starts after
`Validate` completes on `main`. It accepts a successful push run from this
repository and checks out that run's exact commit. An ordinary commit without a
release marker skips publication. To publish manually, run `Release` on
`main` and enter the exact version from its prepared release merge.

Both routes require the latest successful full `Validate` push run for that
commit. The workflow verifies the prepared two-parent merge, builds
`sonnenbatterie.zip` from its tracked integration files, and stages it with the
generated English notes. It checks the draft and archive digest before and
after creating `vX.Y.Z` at that merge, then sends the verified notes in the
publication request.

If publication is interrupted, rerun the failed job for the same merge while it
is still the tip of `main`. The job can resume a matching draft or confirm an
already published release. A conflicting tag, release, or asset stops the job.
