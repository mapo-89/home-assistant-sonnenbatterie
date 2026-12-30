import assert from 'node:assert/strict'
import { test } from 'node:test'
import { requireGreenCi } from './ci.mjs'

const repository = 'mapo-89/home-assistant-sonnenbatterie'
const branch = 'release/0.1.2'
const tag = 'v0.1.2'
const sha = 'a'.repeat(40)
const main = 'b'.repeat(40)
const proofName = 'Test Home Assistant integration'
const settings = {
    branch_workflow: {
        main: 'main',
        prepare_ci: {
            repository,
            workflows: ['validate.yml'],
            proofs: { 'validate.yml': { job: 'validate', steps: [proofName] } },
        },
    },
}

function fixture() {
    const side = (ref, commit) => ({ ref, sha: commit, repo: { full_name: repository } })
    const complete = { status: 'completed', conclusion: 'success' }
    const pr = { number: 7, draft: true, base: side('main', main), head: side(branch, sha) }
    const run = {
        ...complete,
        id: 12,
        run_attempt: 2,
        path: '.github/workflows/validate.yml',
        event: 'pull_request',
        head_branch: branch,
        head_sha: sha,
        pull_requests: [structuredClone(pr)],
    }
    const job = {
        ...complete,
        name: 'validate',
        run_id: 12,
        run_attempt: 2,
        head_sha: sha,
        steps: [{ ...complete, name: proofName }],
    }
    const data = { pr, runs: [run], race: null, job, refs: [] }
    let runsRequested = 0
    data.request = async url => {
        const path = url.pathname.replace(`/repos/${repository}`, '')
        switch (path) {
            case '/pulls':
                assert.equal(url.searchParams.get('head'), `mapo-89:${branch}`)
                return Response.json([data.pr])
            case '/git/ref/heads/main':
                return Response.json({ object: { sha: main } })
            case '/actions/workflows/validate.yml/runs':
                assert.equal(url.searchParams.get('head_sha'), sha)
                assert.equal(url.searchParams.get('event'), 'pull_request')
                return Response.json({ workflow_runs: ++runsRequested > 1 && data.race ? data.race : data.runs })
            case '/actions/runs/12/attempts/2/jobs':
                return Response.json({ jobs: [data.job] })
            case '/git/matching-refs/tags/v0.1.2':
                return Response.json(data.refs)
            default:
                throw new Error(`Unexpected GitHub request: ${path}`)
        }
    }
    return data
}

test('accepts successful full CI on the current release PR in draft and in review', async () => {
    for (const draft of [true, false]) {
        const data = fixture()
        data.pr.draft = draft
        assert.deepEqual(await requireGreenCi(settings, branch, sha, tag, data.request), data.pr)
    }
})

test('the merge gate waits for application CI to finish on the prepared commit', async () => {
    const data = fixture()
    data.race = data.runs
    data.runs = [{ ...data.race[0], status: 'in_progress', conclusion: null }]
    assert.deepEqual(await requireGreenCi(settings, branch, sha, tag, data.request, {
        waitForCompletionMs: 2000, pollIntervalMs: 1,
    }), data.pr)
})

const rejectedProofs = [
    ['a newer run is pending', data => data.runs.unshift({ status: 'queued' }), /exact current release commit/],
    ['CI ran on the old base', data => { data.runs[0].pull_requests[0].base.sha = sha }, /exact current release commit/],
    ['CI ran on a different head', data => { data.runs[0].head_sha = main }, /exact current release commit/],
    ['an application check was skipped', data => { data.job.steps[0].conclusion = 'skipped' }, /full CI step/],
    ['the tag already exists', data => { data.refs = [{ ref: `refs/tags/${tag}` }] }, /already exists/],
    ['CI is rerun during verification', data => { data.race = [{ ...data.runs[0], run_attempt: 3 }] }, /latest CI run changed/],
]

for (const [description, modify, error] of rejectedProofs) {
    test(`rejects preparation when ${description}`, async () => {
        const data = fixture()
        modify(data)
        await assert.rejects(requireGreenCi(settings, branch, sha, tag, data.request), error)
    })
}
