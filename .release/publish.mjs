import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { verifyVersionCommit } from './branches.mjs'
import { config, git, isMain, planRelease, preparedNotes } from './release.mjs'

const assetName = 'sonnenbatterie.zip'

function githubApi(repository, token) {
    const path = `/repos/${repository}`
    return async (method, endpoint, body, binary = false) => {
        const host = binary ? 'uploads.github.com' : 'api.github.com'
        const response = await fetch(`https://${host}${path}${endpoint}`, {
            method,
            redirect: 'error',
            signal: AbortSignal.timeout(30000),
            headers: {
                Authorization: `Bearer ${token}`,
                Accept: 'application/vnd.github+json',
                'Content-Type': binary ? 'application/zip' : 'application/json',
            },
            body: body === undefined || binary ? body : JSON.stringify(body),
        })
        if (method === 'GET' && response.status === 404) return null
        if (!response.ok) throw new Error(`GitHub ${method} ${endpoint} failed (HTTP ${response.status}).`)
        return response.json()
    }
}

async function tagCommit(api, tag) {
    const ref = await api('GET', `/git/ref/tags/${tag}`)
    if (!ref) return null
    const object = ref.object
    if (object.type === 'commit') return object.sha
    if (object.type === 'tag') {
        const annotated = await api('GET', `/git/tags/${object.sha}`)
        if (annotated?.object?.type === 'commit') return annotated.object.sha
    }
    throw new Error(`Tag ${tag} does not resolve directly to a commit.`)
}

export async function publishRelease(api, { version, tag, sha, body, archive }) {
    const digest = 'sha256:' + createHash('sha256').update(archive).digest('hex')
    const name = `sonnenBatterie ${version}`
    const validAsset = asset => asset?.name === assetName && asset.state === 'uploaded'
        && asset.size === archive.length && asset.digest === digest
    const validAssets = release => release.assets?.length === 1 && validAsset(release.assets[0])
    const validRelease = release => release?.tag_name === tag && release.name === name
        && release.body === body && release.prerelease === false

    const tagged = await tagCommit(api, tag)
    if (tagged && tagged !== sha) throw new Error(`Tag ${tag} already points to a different commit.`)
    const published = await api('GET', `/releases/tags/${tag}`)
    if (published && !published.draft) {
        if (tagged !== sha || !validRelease(published) || !validAssets(published)) {
            throw new Error(`Published release ${tag} differs from the verified release content.`)
        }
        return published
    }
    const requireCurrentMain = async () => {
        const main = await api('GET', '/git/ref/heads/main')
        if (main?.object?.sha !== sha) throw new Error('The validated release merge is no longer the tip of main.')
    }
    await requireCurrentMain()

    const releases = published ? [published] : await api('GET', '/releases?per_page=100')
    const drafts = releases.filter(release => release.tag_name === tag)
    if (drafts.length > 1) throw new Error(`More than one release exists for ${tag}.`)
    const draft = drafts[0] ?? await api('POST', '/releases', {
        tag_name: tag, target_commitish: sha, name, body,
        draft: true, prerelease: false, generate_release_notes: false,
    })
    if (!draft.draft || !validRelease(draft) || (!tagged && draft.target_commitish !== sha)) {
        throw new Error(`Existing release draft for ${tag} differs from the verified release content.`)
    }
    if (draft.assets.length && !validAssets(draft)) {
        throw new Error(`Existing assets for ${tag} differ from the verified ZIP.`)
    }
    const asset = draft.assets[0] ?? await api('POST', `/releases/${draft.id}/assets?name=${assetName}`, archive, true)
    if (!validAsset(asset)) throw new Error(`Release asset ${assetName} failed verification.`)

    const endpoint = `/releases/${draft.id}`
    const requireVerifiedDraft = async () => {
        const currentDraft = await api('GET', endpoint)
        if (!currentDraft?.draft || !validRelease(currentDraft) || !validAssets(currentDraft)) {
            throw new Error(`Release draft or ZIP for ${tag} changed before publication.`)
        }
    }
    await requireCurrentMain()
    await requireVerifiedDraft()
    if (!tagged) await api('POST', '/git/refs', { ref: `refs/tags/${tag}`, sha })
    if (await tagCommit(api, tag) !== sha) throw new Error(`Tag ${tag} does not match the validated merge.`)
    await requireVerifiedDraft()
    const release = await api('PATCH', endpoint, {
        tag_name: tag, target_commitish: sha, name, body,
        draft: false, prerelease: false, make_latest: 'true',
    })
    if (release.draft || !release.published_at || !validRelease(release) || !validAssets(release)) {
        throw new Error(`GitHub did not confirm the expected publication for ${tag}.`)
    }
    return release
}

export function releaseRequest(settings, env, event, sha) {
    const repository = settings.branch_workflow.prepare_ci.repository
    if (env.GITHUB_REPOSITORY !== repository || event.repository?.full_name !== repository
        || env.GITHUB_REF !== 'refs/heads/main' || !env.GH_TOKEN || !/^[a-f0-9]{40}$/.test(sha)) {
        throw new Error('Publication must run from main in the configured repository.')
    }
    if (env.GITHUB_EVENT_NAME === 'workflow_dispatch') {
        const version = event.inputs?.version
        if (env.GITHUB_SHA !== sha || !/^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/.test(version ?? '')) {
            throw new Error('Manual publication requires an exact release version at the selected main commit.')
        }
        return { mode: 'manual', version }
    }

    const run = event.workflow_run
    if (env.GITHUB_EVENT_NAME !== 'workflow_run' || event.action !== 'completed'
        || !validMainRun(run, repository, settings.publish_ci.workflow, sha)) {
        throw new Error('Automatic publication requires successful push CI from main in this repository.')
    }
    return { mode: 'push', version: '', run }
}

function successful(item) {
    return item?.status === 'completed' && item.conclusion === 'success'
}

function validMainRun(run, repository, workflow, sha) {
    return successful(run) && run.event === 'push' && run.head_branch === 'main'
        && run.head_sha === sha && run.path === `.github/workflows/${workflow}`
        && run.repository?.full_name === repository && run.head_repository?.full_name === repository
        && Number.isSafeInteger(run.id) && Number.isSafeInteger(run.run_attempt)
}

export async function requireMainValidation(api, settings, sha, triggeringRun) {
    const repository = settings.branch_workflow.prepare_ci.repository
    const { workflow, job, steps } = settings.publish_ci
    const query = new URLSearchParams({ branch: 'main', event: 'push', head_sha: sha, per_page: '1' })
    const path = `/actions/workflows/${encodeURIComponent(workflow)}/runs?${query}`
    const currentRun = async () => (await api('GET', path))?.workflow_runs?.[0]
    const latest = await currentRun()
    if (!validMainRun(latest, repository, workflow, sha)
        || (triggeringRun && (latest.id !== triggeringRun.id || latest.run_attempt !== triggeringRun.run_attempt))) {
        throw new Error('Publication requires the latest successful Validate push run for the exact main commit.')
    }
    const result = await api('GET', `/actions/runs/${latest.id}/attempts/${latest.run_attempt}/jobs?per_page=100`)
    const matching = result?.jobs?.filter(item => item.name === job)
    const proof = matching?.[0]
    if (matching?.length !== 1 || !successful(proof) || proof.head_sha !== sha
        || proof.run_id !== latest.id || proof.run_attempt !== latest.run_attempt
        || !steps.length || !steps.every(name => {
            const matches = proof.steps?.filter(step => step.name === name)
            return matches?.length === 1 && successful(matches[0])
        })) {
        throw new Error('Publication requires all full Validate checks for the exact main commit.')
    }
    const current = await currentRun()
    if (!validMainRun(current, repository, workflow, sha)
        || current.id !== latest.id || current.run_attempt !== latest.run_attempt) {
        throw new Error('Main CI changed during verification. Check the latest run before publishing.')
    }
}

async function main(env) {
    const settings = config()
    const repository = settings.branch_workflow.prepare_ci.repository
    const sha = git('rev-parse', 'HEAD')
    const event = JSON.parse(readFileSync(env.GITHUB_EVENT_PATH, 'utf8'))
    const request = releaseRequest(settings, env, event, sha)
    const plan = planRelease(request.mode, 'patch', request.version, sha)
    if (plan.should_release !== 'true') return
    verifyVersionCommit(settings, git('rev-parse', `${sha}^2`), plan.version)

    const api = githubApi(repository, env.GH_TOKEN)
    await requireMainValidation(api, settings, sha, request.run)
    const archive = execFileSync('git', ['archive', '--format=zip', sha, 'custom_components/sonnenbatterie'])
    const body = preparedNotes(sha, plan.version) + '\n'
    const release = await publishRelease(api, {
        version: plan.version, tag: plan.tag, sha, body, archive,
    })
    console.log(`Published ${release.tag_name}: ${release.html_url}`)
}

if (isMain(import.meta.url)) {
    try { await main(process.env) } catch (error) {
        console.error(error.message)
        process.exitCode = 1
    }
}
