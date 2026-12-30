import { setTimeout as delay } from 'node:timers/promises'

function successful(run) {
    return run?.status === 'completed' && run.conclusion === 'success'
}

export async function requireGreenCi({ branch_workflow: workflow }, branch, sha, tag, request = fetch,
    { waitForCompletionMs = 0, pollIntervalMs = 10000 } = {}) {
    const check = workflow?.prepare_ci
    if (!/^[\w.-]+\/[\w.-]+$/.test(check?.repository ?? '')
        || !check.workflows?.length || !/^[a-f0-9]{40}$/.test(sha)) {
        throw new Error('Configure the GitHub repository and required CI workflows.')
    }
    const repository = `https://api.github.com/repos/${check.repository}`
    const owner = check.repository.split('/')[0]
    const headers = { Accept: 'application/vnd.github+json' }
    if (process.env.GH_TOKEN) headers.Authorization = `Bearer ${process.env.GH_TOKEN}`
    async function read(path, query = {}) {
        const url = new URL(repository + path)
        url.search = new URLSearchParams(query)
        const response = await request(url, { headers, redirect: 'error', signal: AbortSignal.timeout(20000) })
        if (!response.ok) throw new Error(`Cannot verify GitHub release state (${path}, HTTP ${response.status}).`)
        return response.json()
    }

    async function currentPullRequest() {
        const pulls = await read('/pulls', { state: 'open', head: `${owner}:${branch}`, base: workflow.main })
        if (pulls.length !== 1) throw new Error(`Expected one open release PR for ${branch}.`)
        const [pr] = pulls
        if (pr.head?.ref !== branch || pr.head.sha !== sha
            || pr.base?.ref !== workflow.main || pr.head.repo?.full_name !== check.repository
            || pr.base.repo?.full_name !== check.repository) {
            throw new Error('Push the exact implementation commit to the same-repository release PR first.')
        }
        const main = await read(`/git/ref/heads/${encodeURIComponent(workflow.main)}`)
        if (main.object?.sha !== pr.base.sha) throw new Error('The release PR base differs from current main.')
        return pr
    }

    const pr = await currentPullRequest()
    const deadline = Date.now() + waitForCompletionMs
    const checkedRuns = []
    for (const filename of check.workflows) {
        const proof = check.proofs?.[filename]
        if (!/^[\w.-]+\.ya?ml$/.test(filename) || !proof?.job || !proof.steps?.length) {
            throw new Error(`Configure the full CI proof for ${filename}.`)
        }
        const path = `/actions/workflows/${filename}/runs`
        const query = { branch, head_sha: sha, event: 'pull_request', per_page: '1' }
        const latestRun = async () => (await read(path, query)).workflow_runs[0]
        let run = await latestRun()
        while ((!run || run.status !== 'completed') && Date.now() < deadline) {
            await delay(Math.min(pollIntervalMs, Math.max(0, deadline - Date.now())))
            run = await latestRun()
        }
        if (!successful(run) || run.path !== `.github/workflows/${filename}`
            || run.event !== 'pull_request' || run.head_branch !== branch || run.head_sha !== sha
            || !run.pull_requests?.some(pull => pull.number === pr.number
                && pull.base?.sha === pr.base.sha && pull.base?.ref === workflow.main
                && pull.head?.sha === sha && pull.head?.ref === branch)
            || !Number.isSafeInteger(run.id) || !Number.isSafeInteger(run.run_attempt)) {
            throw new Error(`Wait for successful ${filename} PR CI on the exact current release commit and base.`)
        }
        const { jobs } = await read(`/actions/runs/${run.id}/attempts/${run.run_attempt}/jobs`, { per_page: '100' })
        const matchingJobs = jobs.filter(job => job.name === proof.job)
        const [job] = matchingJobs
        if (matchingJobs.length !== 1 || !successful(job) || job.head_sha !== sha
            || job.run_id !== run.id || job.run_attempt !== run.run_attempt
            || !proof.steps.every(name => {
                const matching = job.steps?.filter(step => step.name === name)
                return matching?.length === 1 && successful(matching[0])
            })) {
            throw new Error(`${filename} must pass every configured full CI step.`)
        }
        checkedRuns.push({ path, query, run })
    }

    const refs = await read(`/git/matching-refs/tags/${encodeURIComponent(tag)}`)
    if (refs.some(ref => ref.ref === `refs/tags/${tag}`)) throw new Error(`Release tag ${tag} already exists.`)
    const currentPr = await currentPullRequest()
    if (currentPr.number !== pr.number || currentPr.base.sha !== pr.base.sha) {
        throw new Error('The release PR changed while verifying CI. Verify the new state first.')
    }
    for (const { path, query, run } of checkedRuns) {
        const { workflow_runs: [latest] } = await read(path, query)
        if (!successful(latest) || latest.id !== run.id || latest.run_attempt !== run.run_attempt) {
            throw new Error('The latest CI run changed while verifying the release. Verify the new run first.')
        }
    }
    return currentPr
}
