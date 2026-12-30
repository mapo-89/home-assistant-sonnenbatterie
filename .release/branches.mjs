import { readFileSync, writeFileSync } from 'node:fs'
import { changelogVersionHeadings, checkCommits, config, git, isMain, planRelease, preparedNotes, releaseNotes, syncVersion, verifyPreparedRelease, versionTuple } from './release.mjs'
import { updateChangelog } from './changelog.mjs'
import { requireGreenCi } from './ci.mjs'

function branchVersion(branch, { release_prefix: prefix }) {
    if (!branch.startsWith(prefix)) throw new Error('Expected a release/X.Y.Z branch.')
    const version = branch.slice(prefix.length)
    if (versionTuple(version).join('.') !== version) throw new Error('Expected a release/X.Y.Z branch.')
    return version
}

function unchangedWorktree(sha) {
    if (git('rev-parse', 'HEAD') !== sha || git('status', '--porcelain')) {
        throw new Error('Prepare from the checked release commit with a clean worktree and index.')
    }
}

async function checkImplementation(settings, branch, version, sha) {
    const { tag, is_existing_release: alreadyTagged } = planRelease('manual', 'patch', version, sha, false)
    if (alreadyTagged === 'true') throw new Error('Released versions are immutable.')
    const main = await requireGreenCi(settings, branch, sha, tag)
    git('merge-base', '--is-ancestor', main, sha)
    if (main === sha) throw new Error('Include the release changes before preparation.')
    checkCommits(main, sha)
}

async function prepare(settings, branch, version, sha) {
    unchangedWorktree(sha)
    await checkImplementation(settings, branch, version, sha)
    unchangedWorktree(sha)
    if (git('branch', '--show-current') !== branch) throw new Error('The active release branch changed.')
    if (git('log', '-1', '--format=%s', sha) === `⚙️ Chore: set version to ${version}`) {
        verifyPreparedRelease(sha, version)
        return
    }

    const notes = releaseNotes(version, sha, null, null, false)
    syncVersion(version)
    const changelog = readFileSync('CHANGELOG.md', 'utf8')
    const headings = changelogVersionHeadings(changelog)
    const index = headings.findIndex(heading => heading[1] === version)
    if (index >= 0) {
        writeFileSync('CHANGELOG.md', changelog.slice(0, headings[index].index)
            + changelog.slice(headings[index + 1]?.index ?? changelog.length))
    }
    updateChangelog(version, notes, null, sha)
    const files = ['CHANGELOG.md', ...settings.version_files.map(file => file.path),
        ...settings.version_text_files.map(file => file.path)]
    git('add', '--', ...files)
    git('commit', '-m', `⚙️ Chore: set version to ${version}`, '-m', `Release-Branch: ${branch}`)
    verifyPreparedRelease('HEAD', version)
}

export function checkPullRequest(settings, pr, main) {
    const workflow = settings.branch_workflow
    if (pr.base.ref !== workflow.main) return
    const version = branchVersion(pr.head.ref, workflow)
    const repository = workflow.prepare_ci.repository
    if (pr.head.repo?.full_name !== repository || pr.base.repo?.full_name !== repository) {
        throw new Error('Release pull requests to main must come from this repository.')
    }
    const sha = pr.head.sha
    if (!/^[a-f0-9]{40}$/.test(sha)) throw new Error('Expected the release PR head commit SHA.')
    git('merge-base', '--is-ancestor', main, sha)
    checkCommits(main, sha)
    if (pr.draft) return
    verifyPreparedRelease(sha, version)
    const source = git('rev-parse', `${sha}^`)
    const expected = releaseNotes(version, source, null, null, false).split('\n').slice(1).join('\n').trim()
    if (preparedNotes(sha, version) !== expected) {
        throw new Error('Prepare the changelog from the categorized release commits.')
    }
}

async function main([command, ...args]) {
    const settings = config()
    if (args.length) throw new Error('Usage: node .release/branches.mjs <check-ci|prepare|check-pr>')
    if (command === 'check-pr') {
        const { pull_request: pr } = JSON.parse(readFileSync(process.env.GITHUB_EVENT_PATH, 'utf8'))
        checkPullRequest(settings, pr, 'refs/remotes/origin/' + settings.branch_workflow.main)
        return
    }
    if (!['check-ci', 'prepare'].includes(command)) {
        throw new Error('Usage: node .release/branches.mjs <check-ci|prepare|check-pr>')
    }
    const branch = git('branch', '--show-current')
    const version = branchVersion(branch, settings.branch_workflow)
    const sha = git('rev-parse', 'HEAD')
    if (command === 'check-ci') {
        await checkImplementation(settings, branch, version, sha)
        console.log(`Full release PR CI verified for ${sha}.`)
    } else {
        await prepare(settings, branch, version, sha)
        console.log(`Release ${version} prepared locally at ${git('rev-parse', 'HEAD')}.`)
    }
}

if (isMain(import.meta.url)) {
    try { await main(process.argv.slice(2)) } catch (error) {
        console.error(error.message)
        process.exitCode = 1
    }
}
