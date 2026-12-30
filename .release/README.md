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

After the release scope is final and the tool changes have been reviewed,
fetch `main` and the release tags. Check out the current pushed release branch
with a clean worktree and index. Keep its PR as a draft while full CI validates
that exact commit and the current base.

```sh
node .release/branches.mjs check-ci
node .release/branches.mjs prepare
git show --stat HEAD
```

`check-ci` is read-only. `prepare` repeats the same checks before writing
anything. Both commands use the public GitHub API and accept an optional
`GH_TOKEN` with repository read access for API rate limits. They verify the
latest PR run and its required successful steps, the same-repository draft PR,
current `main`, and the absence of an existing release tag.

`prepare` creates a local version commit with the manifest, README badge,
and generated changelog entry. Review that commit before obtaining push
authorization. If implementation changes follow, wait for the full CI on the
new scope before preparing again.

## Review, merge, and publish

Once the version commit is pushed, require successful `Validate` on the exact
prepared tip. Mark the PR ready for review and verify the checks on that tip
again. Ready PRs to `main` must come from a release branch and carry the
prepared metadata.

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
