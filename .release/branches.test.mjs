import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { checkPullRequest, checkSourcePullRequest, requirePreparationLabel, requireReviewedImplementation } from './branches.mjs'
import { renderChangelog } from './changelog.mjs'
import { config, releaseNotes, syncVersion } from './release.mjs'

test('a ready release PR can change only the generated version metadata', t => {
    const originalDirectory = process.cwd()
    const directory = mkdtempSync(join(tmpdir(), 'sonnen-version-test-'))
    t.after(() => {
        process.chdir(originalDirectory)
        rmSync(directory, { recursive: true })
    })
    const settings = config()
    const repository = { full_name: settings.branch_workflow.prepare_ci.repository }
    const [manifest] = settings.version_files
    process.chdir(directory)
    const git = (...args) => execFileSync('git', args, { encoding: 'utf8' }).trim()
    git('init', '-q', '-b', 'main')
    git('config', 'user.name', 'Release Test')
    git('config', 'user.email', 'release-test@example.test')
    mkdirSync('.release')
    writeFileSync('.release/config.json', JSON.stringify(settings))
    mkdirSync('custom_components/sonnenbatterie', { recursive: true })
    writeFileSync(manifest.path, '{\n  "version": "0.1.1",\n  "name": "Battery"\n}\n')
    writeFileSync('README.md', '[![Version](https://img.shields.io/badge/version-0.1.1-03a9f4.svg)](custom_components/sonnenbatterie/manifest.json)\n\nBattery integration\n')
    const changelog = '# Changelog\n\n## 0.1.1\n\nInitial release\n'
    writeFileSync('CHANGELOG.md', changelog)
    git('add', '.')
    git('commit', '-qm', '🎉 Init: Add battery integration')
    git('tag', 'v0.1.1')
    const main = git('rev-parse', 'HEAD')
    git('switch', '-qc', 'release/0.1.2')
    writeFileSync('feature.txt', 'Battery diagnostic\n')
    git('add', '.')
    git('commit', '-qm', '✨ Feat: Add battery diagnostic')
    const pr = {
        base: { ref: 'main', repo: repository },
        head: { ref: 'release/0.1.2', sha: git('rev-parse', 'HEAD'), repo: repository },
        draft: false,
    }
    assert.equal(checkSourcePullRequest(settings, pr, main), '0.1.2')
    for (const draft of [true, false]) {
        assert.throws(() => checkPullRequest(settings, { ...pr, draft }, main), /Prepare the release branch/)
    }
    assert.throws(() => requireReviewedImplementation({ ...pr, draft: true }, pr.head.sha, pr.head.sha), /Complete the review/)
    assert.throws(() => requireReviewedImplementation(pr, pr.head.sha, main), /reviewed implementation SHA/)
    requireReviewedImplementation(pr, pr.head.sha, pr.head.sha)
    assert.throws(() => requirePreparationLabel(pr, 'release-ready'), /approval label/)
    assert.throws(() => requirePreparationLabel({ ...pr, labels: [{ name: 'reviewed' }] }, 'release-ready'), /approval label/)
    requirePreparationLabel({ ...pr, labels: [{ name: 'release-ready' }] }, 'release-ready')
    const notes = releaseNotes('0.1.2')
    const date = git('log', '-1', '--format=%cs')
    syncVersion('0.1.2')
    writeFileSync('CHANGELOG.md', renderChangelog(changelog, '0.1.2', notes, date))
    git('add', '.')
    git('commit', '-qm', '⚙️ Chore: set version to 0.1.2', '-m', 'Release-Branch: release/0.1.2')
    const prepared = git('rev-parse', 'HEAD')
    const check = () => checkPullRequest(settings, {
        base: { ref: 'main', repo: repository },
        head: { ref: 'release/0.1.2', sha: git('rev-parse', 'HEAD'), repo: repository },
        draft: false,
    }, main)
    check()

    for (const [path, change, error] of [
        ['feature.txt', () => writeFileSync('feature.txt', 'Changed diagnostic\n'), /must not change feature.txt/],
        ['README.md', () => chmodSync('README.md', 0o755), /must not change README.md or its file mode/],
        [manifest.path, () => writeFileSync(manifest.path, readFileSync(manifest.path, 'utf8').replace('Battery', 'Renamed')), /must change only the version/],
        ['CHANGELOG.md', () => writeFileSync('CHANGELOG.md', readFileSync('CHANGELOG.md', 'utf8').replace('Initial release', 'Changed history')), /preserve earlier entries/],
    ]) {
        change()
        git('add', '--', path)
        git('commit', '-q', '--amend', '--no-edit')
        assert.throws(check, error)
        git('reset', '--hard', prepared)
    }
})
