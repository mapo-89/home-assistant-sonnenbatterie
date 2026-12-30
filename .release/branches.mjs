import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { parseArgs } from 'node:util'
import { changelogVersionHeadings, checkCommits, config, git, isMain, planRelease, releaseNotes, syncVersion, verifyPreparedRelease, versionedContent, versionTuple } from './release.mjs'
import { renderChangelog } from './changelog.mjs'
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
    const pr = await requireGreenCi(settings, branch, sha, tag)
    const main = pr.base.sha
    git('merge-base', '--is-ancestor', main, sha)
    if (main === sha) throw new Error('Include the release changes before preparation.')
    checkCommits(main, sha)
    return pr
}

function releaseChangelog(original, version, source) {
    const headings = changelogVersionHeadings(original)
    const index = headings.findIndex(heading => heading[1] === version)
    const previous = index < 0 ? original : original.slice(0, headings[index].index)
        + original.slice(headings[index + 1]?.index ?? original.length)
    const notes = releaseNotes(version, source, null, null, false)
    return renderChangelog(previous, version, notes, git('log', '-1', '--format=%cs', source), original)
}

function versionFiles(settings) {
    return [...settings.version_files, ...settings.version_text_files]
}

function fileAt(ref, path) {
    return execFileSync('git', ['show', `${ref}:${path}`], { encoding: 'utf8' })
}

export function verifyVersionCommit(settings, sha, version) {
    verifyPreparedRelease(sha, version)
    const [, source, ...otherParents] = git('rev-list', '--parents', '-1', sha).split(' ')
    if (!source || otherParents.length) throw new Error('The version commit must have one implementation parent.')
    const files = versionFiles(settings)
    const allowed = new Set(['CHANGELOG.md', ...files.map(file => file.path)])
    const changes = git('diff', '--raw', '--no-abbrev', '--no-renames', '-z', source, sha).split('\0')
    for (let index = 0; index + 1 < changes.length; index += 2) {
        const [before, after, , , status] = changes[index].slice(1).split(' ')
        const path = changes[index + 1]
        if (!allowed.has(path) || status !== 'M' || before !== after) {
            throw new Error(`The version commit must not change ${path} or its file mode.`)
        }
    }
    for (const file of files) {
        if (fileAt(sha, file.path) !== versionedContent(fileAt(source, file.path), file, version)) {
            throw new Error(`The version commit must change only the version in ${file.path}.`)
        }
    }
    if (fileAt(sha, 'CHANGELOG.md') !== releaseChangelog(fileAt(source, 'CHANGELOG.md'), version, source)) {
        throw new Error('Prepare the changelog from the categorized release commits and preserve earlier entries.')
    }
}

export function requireReviewedImplementation(pr, sha, reviewedSha) {
    if (pr.draft !== false || pr.head.sha !== sha || reviewedSha !== sha) {
        throw new Error('Complete the review on a ready release PR and supply the reviewed implementation SHA.')
    }
}

export function requirePreparationLabel(pr, label) {
    if (!label || !pr.labels?.some(item => item.name === label)) {
        throw new Error('The review approval label must still be present on the release PR.')
    }
}

async function prepare(settings, branch, version, sha, reviewedSha, requireLabel) {
    unchangedWorktree(sha)
    const pr = await checkImplementation(settings, branch, version, sha)
    requireReviewedImplementation(pr, sha, reviewedSha)
    if (requireLabel) requirePreparationLabel(pr, settings.branch_workflow.prepare_label)
    unchangedWorktree(sha)
    if (git('branch', '--show-current') !== branch) throw new Error('The active release branch changed.')
    if (git('log', '-1', '--format=%s', sha) === `⚙️ Chore: set version to ${version}`) {
        verifyVersionCommit(settings, sha, version)
        return
    }

    const changelog = releaseChangelog(readFileSync('CHANGELOG.md', 'utf8'), version, sha)
    syncVersion(version)
    writeFileSync('CHANGELOG.md', changelog)
    const files = ['CHANGELOG.md', ...versionFiles(settings).map(file => file.path)]
    git('add', '--', ...files)
    git('commit', '-m', `⚙️ Chore: set version to ${version}`, '-m', `Release-Branch: ${branch}`)
    verifyVersionCommit(settings, 'HEAD', version)
}

export function checkSourcePullRequest(settings, pr, main) {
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
    return version
}

export function checkPullRequest(settings, pr, main) {
    const version = checkSourcePullRequest(settings, pr, main)
    if (version) verifyVersionCommit(settings, pr.head.sha, version)
}

async function main([command, ...args]) {
    const settings = config()
    const usage = 'Usage: node .release/branches.mjs <check-ci|prepare --reviewed-sha SHA [--require-label]|check-source|check-pr|check-merge-ci>'
    const { values } = parseArgs({
        args, options: command === 'prepare'
            ? { 'reviewed-sha': { type: 'string' }, 'require-label': { type: 'boolean' } } : {},
    })
    if (['check-pr', 'check-source', 'check-merge-ci'].includes(command)) {
        const { pull_request: pr } = JSON.parse(readFileSync(process.env.GITHUB_EVENT_PATH, 'utf8'))
        if (command === 'check-merge-ci') {
            const version = branchVersion(pr.head.ref, settings.branch_workflow)
            const tag = settings.tag_prefix + version
            await requireGreenCi(settings, pr.head.ref, pr.head.sha, tag, fetch, { waitForCompletionMs: 180000 })
            return
        }
        const check = command === 'check-pr' ? checkPullRequest : checkSourcePullRequest
        check(settings, pr, 'refs/remotes/origin/' + settings.branch_workflow.main)
        return
    }
    if (!['check-ci', 'prepare'].includes(command)) {
        throw new Error(usage)
    }
    const branch = git('branch', '--show-current')
    const version = branchVersion(branch, settings.branch_workflow)
    const sha = git('rev-parse', 'HEAD')
    if (command === 'check-ci') {
        await checkImplementation(settings, branch, version, sha)
        console.log(`Full release PR CI verified for ${sha}.`)
    } else {
        if (!/^[a-f0-9]{40}$/.test(values['reviewed-sha'] ?? '')) throw new Error(usage)
        await prepare(settings, branch, version, sha, values['reviewed-sha'], values['require-label'])
        console.log(`Release ${version} prepared locally at ${git('rev-parse', 'HEAD')}.`)
    }
}

if (isMain(import.meta.url)) {
    try { await main(process.argv.slice(2)) } catch (error) {
        console.error(error.message)
        process.exitCode = 1
    }
}
