import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { test } from 'node:test'
import { publishRelease, releaseRequest, requireMainValidation } from './publish.mjs'

const plan = {
    version: '0.1.3', tag: 'v0.1.3', sha: 'a'.repeat(40),
    body: '### 🐛 Fixes\n- Fix polling\n', archive: Buffer.from('archive fixture'),
}
const asset = {
    name: 'sonnenbatterie.zip', state: 'uploaded', size: plan.archive.length,
    digest: 'sha256:' + createHash('sha256').update(plan.archive).digest('hex'),
}

function fixture() {
    const data = { tag: null, main: plan.sha, release: null, asset, writes: [], reads: [] }
    data.api = async (method, path, body, binary) => {
        if (method === 'GET') {
            data.reads.push(path)
            if (path === '/git/ref/heads/main') return { object: { sha: data.main } }
            if (path === '/git/ref/tags/v0.1.3') return data.tag && { object: { type: 'commit', sha: data.tag } }
            if (path === '/releases/tags/v0.1.3') return data.release?.draft === false ? data.release : null
            if (path === '/releases?per_page=100') return data.release ? [data.release] : []
            if (path === '/releases/12') return structuredClone(data.release)
        }
        data.writes.push(path)
        if (method === 'POST' && path === '/releases') {
            assert.equal(body.target_commitish, plan.sha)
            assert.equal(body.draft, true)
            return data.release = { id: 12, assets: [], ...body }
        }
        if (method === 'POST' && path === '/releases/12/assets?name=sonnenbatterie.zip') {
            assert.equal(binary, true)
            assert.deepEqual(body, plan.archive)
            data.release.assets.push(data.asset)
            return data.asset
        }
        if (method === 'POST' && path === '/git/refs') {
            assert.deepEqual(body, { ref: 'refs/tags/v0.1.3', sha: plan.sha })
            data.tag = body.sha
            return {}
        }
        if (method === 'PATCH' && path === '/releases/12') {
            assert.equal(data.tag, plan.sha)
            assert.deepEqual(body, {
                tag_name: plan.tag, target_commitish: plan.sha, name: 'sonnenBatterie 0.1.3',
                body: plan.body, draft: false, prerelease: false, make_latest: 'true',
            })
            return data.release = { ...data.release, ...body, published_at: '2026-12-30T00:00:00Z' }
        }
        throw new Error(`Unexpected request: ${method} ${path}`)
    }
    return data
}

test('uploads the verified ZIP before tagging and publishing the exact merge', async () => {
    const data = fixture()
    const release = await publishRelease(data.api, plan)
    assert.equal(release.draft, false)
    assert.deepEqual(data.writes, ['/releases', '/releases/12/assets?name=sonnenbatterie.zip', '/git/refs', '/releases/12'])
    data.writes.length = 0
    assert.equal(await publishRelease(data.api, plan), release)
    assert.deepEqual(data.writes, [])
})

test('resumes a matching draft with the verified ZIP and creates no duplicate asset', async () => {
    const data = fixture()
    data.release = {
        id: 12, assets: [asset], tag_name: plan.tag, target_commitish: plan.sha,
        name: 'sonnenBatterie 0.1.3', draft: true, prerelease: false, body: plan.body,
    }
    await publishRelease(data.api, plan)
    assert.deepEqual(data.writes, ['/git/refs', '/releases/12'])
})

test('rejects a conflicting tag without writing to GitHub', async () => {
    const data = fixture()
    data.tag = 'b'.repeat(40)
    await assert.rejects(publishRelease(data.api, plan), /different commit/)
    assert.deepEqual(data.writes, [])
})

test('rejects publication when main advanced beyond the validated merge', async () => {
    const data = fixture()
    data.main = 'b'.repeat(40)
    await assert.rejects(publishRelease(data.api, plan), /tip of main/)
    assert.deepEqual(data.writes, [])
})

test('leaves a draft unpublished when its asset fails verification', async () => {
    const data = fixture()
    data.asset = { ...asset, digest: 'sha256:wrong' }
    await assert.rejects(publishRelease(data.api, plan), /asset sonnenbatterie.zip failed verification/)
    assert.equal(data.release.draft, true)
    assert.equal(data.tag, null)
    assert.deepEqual(data.writes, ['/releases', '/releases/12/assets?name=sonnenbatterie.zip'])
})

test('leaves the release untagged when the notes change during the ZIP upload', async () => {
    const data = fixture()
    const api = async (method, path, ...args) => {
        const result = await data.api(method, path, ...args)
        if (path === '/releases/12/assets?name=sonnenbatterie.zip') data.release.body = 'Concurrent edit'
        return result
    }
    await assert.rejects(publishRelease(api, plan), /changed before publication/)
    assert.equal(data.release.draft, true)
    assert.equal(data.tag, null)
    assert.deepEqual(data.writes, ['/releases', '/releases/12/assets?name=sonnenbatterie.zip'])
})

test('rechecks the ZIP after tagging and leaves the draft unpublished if it changes', async () => {
    const data = fixture()
    const api = async (method, path, ...args) => {
        const result = await data.api(method, path, ...args)
        if (path === '/git/refs') data.release.assets = [{ ...asset, digest: 'sha256:wrong' }]
        return result
    }
    await assert.rejects(publishRelease(api, plan), /changed before publication/)
    assert.equal(data.release.draft, true)
    assert.equal(data.tag, plan.sha)
    assert.equal(data.reads.filter(path => path === '/releases/12').length, 2)
    assert.deepEqual(data.writes, ['/releases', '/releases/12/assets?name=sonnenbatterie.zip', '/git/refs'])
})

test('publishes the generated notes even if the draft body changes after the last read', async () => {
    const data = fixture()
    const api = async (method, path, ...args) => {
        const result = await data.api(method, path, ...args)
        if (method === 'GET' && path === '/releases/12' && data.tag) data.release.body = 'Concurrent edit'
        return result
    }
    const published = await publishRelease(api, plan)
    assert.equal(published.draft, false)
    assert.equal(published.body, plan.body)
})

const repository = { full_name: 'mapo-89/home-assistant-sonnenbatterie' }
const settings = {
    branch_workflow: { prepare_ci: { repository: repository.full_name } },
    publish_ci: { workflow: 'validate.yml', job: 'validate', steps: ['Test Home Assistant integration'] },
}
const run = {
    id: 12, run_attempt: 2, status: 'completed', conclusion: 'success',
    event: 'push', head_branch: 'main', head_sha: plan.sha,
    path: '.github/workflows/validate.yml', repository, head_repository: repository,
}
const env = {
    GITHUB_REPOSITORY: repository.full_name, GITHUB_REF: 'refs/heads/main',
    GITHUB_SHA: 'b'.repeat(40), GITHUB_EVENT_NAME: 'workflow_run', GH_TOKEN: 'test',
}

test('the automatic route uses the trusted Validate run SHA instead of the release workflow SHA', () => {
    const event = { repository, action: 'completed', workflow_run: run }
    assert.deepEqual(releaseRequest(settings, env, event, plan.sha), { mode: 'push', version: '', run })
    for (const changes of [{ event: 'pull_request' }, { head_branch: 'feature/test' },
        { head_repository: { full_name: 'example/fork' } }, { path: '.github/workflows/other.yml' },
        { conclusion: 'failure' }, { head_sha: env.GITHUB_SHA }]) {
        assert.throws(() => releaseRequest(settings, env, {
            ...event, workflow_run: { ...run, ...changes },
        }, plan.sha), /successful push CI/)
    }
})

test('manual dispatch requires an explicit stable version and the selected main SHA', () => {
    const manual = { ...env, GITHUB_SHA: plan.sha, GITHUB_EVENT_NAME: 'workflow_dispatch' }
    assert.deepEqual(releaseRequest(settings, manual, {
        repository, inputs: { version: '0.1.3' },
    }, plan.sha), { mode: 'manual', version: '0.1.3' })
    assert.throws(() => releaseRequest(settings, manual, {
        repository, inputs: { version: 'patch' },
    }, plan.sha), /exact release version/)
    assert.throws(() => releaseRequest(settings, { ...manual, GITHUB_REF: 'refs/heads/feature/test' }, {
        repository, inputs: { version: '0.1.3' },
    }, plan.sha), /configured repository/)
})

test('both routes require the latest full main push CI for the exact release commit', async () => {
    const job = {
        name: 'validate', head_sha: plan.sha, status: 'completed', conclusion: 'success',
        run_id: 12, run_attempt: 2,
        steps: [{ name: 'Test Home Assistant integration', status: 'completed', conclusion: 'success' }],
    }
    let runs = [run]
    let reads = 0
    const api = async (method, url) => {
        assert.equal(method, 'GET')
        if (url.startsWith('/actions/workflows/validate.yml/runs?')) {
            assert.match(url, new RegExp(`branch=main&event=push&head_sha=${plan.sha}`))
            return { workflow_runs: [runs[Math.min(reads++, runs.length - 1)]] }
        }
        assert.equal(url, '/actions/runs/12/attempts/2/jobs?per_page=100')
        return { jobs: [job] }
    }
    await requireMainValidation(api, settings, plan.sha, run)
    await requireMainValidation(api, settings, plan.sha)
    await assert.rejects(requireMainValidation(api, settings, plan.sha, { ...run, run_attempt: 1 }), /latest successful/)
    job.steps[0].conclusion = 'skipped'
    await assert.rejects(requireMainValidation(api, settings, plan.sha), /all full Validate checks/)
    job.steps[0].conclusion = 'success'
    reads = 0
    runs = [run, { ...run, status: 'in_progress' }]
    await assert.rejects(requireMainValidation(api, settings, plan.sha), /changed during verification/)
})
