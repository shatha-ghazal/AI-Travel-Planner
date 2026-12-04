"""Fail-closed release commands. Provider response bodies are never logged."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


GITHUB = "https://api.github.com"
RENDER = "https://api.render.com/v1"
VERCEL = "https://api.vercel.com"
CHECKS = {"Application regression", "Docker image builds", "Release eligibility"}
PLACEHOLDER = "https://render-backend-placeholder.invalid"


class ReleaseError(Exception):
    pass


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def setting(name, pattern=None):
    value = os.environ.get(name, "")
    if not value or (pattern and not re.fullmatch(pattern, value)):
        raise ReleaseError(f"Missing or invalid release setting: {name}.")
    return value


def request(url, *, token=None, payload=None, expected=(200,)):
    headers = {"Accept": "application/json", "User-Agent": "AI-Travel-Planner-release"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload).encode() if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        with build_opener(NoRedirects()).open(Request(url, data=data, headers=headers), timeout=20) as reply:
            if reply.status not in expected:
                raise ReleaseError(f"Unexpected HTTP status {reply.status}.")
            content = reply.read(1_000_001)
    except HTTPError as error:
        if error.code not in expected:
            raise ReleaseError(f"HTTP request failed with status {error.code}.") from None
        with error:
            content = error.read(1_000_001)
    except (URLError, TimeoutError) as error:
        raise ReleaseError(f"HTTP transport failed ({type(error).__name__}).") from None
    if len(content) > 1_000_000:
        raise ReleaseError("Response exceeded the verification size limit.")
    return content


def api(url, token, payload=None, expected=(200,)):
    try:
        return json.loads(request(url, token=token, payload=payload, expected=expected))
    except (ValueError, TypeError):
        raise ReleaseError("Provider returned invalid JSON.") from None


def approved_sha():
    return setting("RELEASE_SHA", r"[a-f0-9]{40}")


def verify_ci():
    sha = approved_sha()
    repo = setting("GITHUB_REPOSITORY", r"[\w.-]+/[\w.-]+")
    if os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise ReleaseError("Dispatch the release workflow from main.")
    token = setting("GH_TOKEN")
    root = f"{GITHUB}/repos/{repo}/actions"
    filters = urlencode({"head_sha": sha, "event": "push", "branch": "main", "per_page": 10})
    response = api(f"{root}/workflows/ci.yml/runs?{filters}", token)
    runs = [run for run in response["workflow_runs"] if run.get("head_sha") == sha
            and run.get("event") == "push" and run.get("head_branch") == "main"]
    if not runs or (run := max(runs, key=lambda item: item["id"])).get("conclusion") != "success" or run["status"] != "completed":
        raise ReleaseError("Latest main push CI for the selected commit did not succeed.")
    run_id, attempt = int(run["id"]), int(run["run_attempt"])
    result = api(f"{root}/runs/{run_id}/attempts/{attempt}/jobs?per_page=100", token)
    relevant = [job for job in result["jobs"] if job.get("name") in CHECKS]
    if (len(relevant) != len(CHECKS) or {job["name"] for job in relevant} != CHECKS
            or any((job.get("head_sha"), job.get("status"), job.get("conclusion")) != (sha, "completed", "success")
                   for job in relevant)):
        raise ReleaseError("A required check for the same CI attempt was missing or unsuccessful.")
    print(f"Approved SHA {sha} passed CI run {run_id}, attempt {attempt}.")


def render_service():
    service_id = setting("RENDER_SERVICE_ID", r"srv-[a-z0-9]+")
    token = setting("RENDER_API_KEY")
    endpoint = f"{RENDER}/services/{service_id}"
    service = api(endpoint, token)
    details = service["serviceDetails"]
    repo = setting("GITHUB_REPOSITORY", r"[\w.-]+/[\w.-]+")
    origin = details.get("url", "")
    if (service.get("id") != service_id or service.get("autoDeployTrigger") != "off"
            or service.get("branch") != "main" or service.get("type") != "web_service"
            or str(service.get("repo", "")).removesuffix(".git").casefold() != f"https://github.com/{repo}".casefold()
            or details.get("plan") != "free" or details.get("healthCheckPath") != "/health/ready"
            or not re.fullmatch(r"https://[a-z0-9-]+\.onrender\.com", origin)):
        raise ReleaseError("Render service must match this repository, Free plan, manual deploy and readiness settings.")
    return endpoint, origin, token


def vercel_project():
    project_id = setting("VERCEL_PROJECT_ID", r"prj_[A-Za-z0-9]+")
    team_id = setting("VERCEL_TEAM_ID", r"team_[A-Za-z0-9]+")
    origin = setting("VERCEL_ORIGIN", r"https://[a-z0-9-]+\.vercel\.app")
    token = setting("VERCEL_TOKEN")
    query = urlencode({"teamId": team_id})
    team = api(f"{VERCEL}/v2/teams/{team_id}", token)
    project = api(f"{VERCEL}/v9/projects/{project_id}?{query}", token)
    domain = api(f"{VERCEL}/v9/projects/{project_id}/domains/{origin.removeprefix('https://')}?{query}", token)
    if (team.get("billing", {}).get("plan") != "hobby" or project.get("id") != project_id
            or project.get("link") or domain.get("name") != origin.removeprefix("https://")
            or domain.get("verified") is not True
            or not re.fullmatch(r"[a-z0-9-]+", project.get("name", ""))):
        raise ReleaseError("Require an unlinked Vercel Hobby project and its verified production domain.")
    return project, query, origin, token


def verify_targets():
    _, origin, _ = render_service()
    vercel_project()
    output = Path(setting("GITHUB_OUTPUT"))
    with output.open("a", encoding="utf-8") as file:
        file.write(f"render_origin={origin}\n")
    print("Free Render and unlinked Hobby Vercel targets verified.")


def poll(fetch, states, success, label, *, timeout=600):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        data, state = fetch()
        if state == success:
            return data
        if state not in states:
            raise ReleaseError(f"{label} reached a failed or unexpected state.")
        sleep(8)
    raise ReleaseError(f"{label} did not complete before the polling deadline.")


def render_frontend_config(origin):
    config = json.loads(Path("frontend/vercel.json").read_text(encoding="utf-8"))
    if config["rewrites"][0]["destination"] != f"{PLACEHOLDER}/api/:path*":
        raise ReleaseError("Vercel API rewrite template does not match the release configuration.")
    config["rewrites"][0]["destination"] = origin + "/api/:path*"
    return json.dumps(config).encode()


def deploy_backend():
    endpoint, origin, token = render_service()
    sha = approved_sha()
    if origin != setting("RENDER_ORIGIN"):
        raise ReleaseError("Render origin changed since target verification.")
    deploy = api(f"{endpoint}/deploys", token, {"commitId": sha}, expected=(201, 202))
    deploy_id = deploy["id"]
    if not re.fullmatch(r"dep-[a-z0-9]+", deploy_id):
        raise ReleaseError("Invalid Render deployment ID.")
    print(f"Render deployment requested: {deploy_id}.")

    def state():
        data = api(f"{endpoint}/deploys/{deploy_id}", token)
        return data, data["status"]

    final = poll(state, {"created", "queued", "build_in_progress", "update_in_progress"}, "live", "Render")
    if final.get("commit", {}).get("id") != sha:
        raise ReleaseError("Live Render deployment does not match the approved commit.")
    if json.loads(request(origin + "/health/ready")) != {"status": "ready"}:
        raise ReleaseError("Render backend readiness failed.")
    print(f"Render backend ready at approved commit {sha}.")


def frontend_files(render_origin, sha):
    folder = Path("frontend/dist")
    files = {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*")
             if path.is_file() and not path.is_symlink()
             and path.suffix in {".js", ".css", ".woff2", ".html", ".svg", ".ico", ".png", ".webp"}}
    if "index.html" not in files:
        raise ReleaseError("The approved frontend build output is missing.")
    files["vercel.json"] = render_frontend_config(render_origin)
    files["release.json"] = json.dumps({"commit": sha}).encode()
    return [{"file": name, "encoding": "base64", "data": base64.b64encode(data).decode()}
            for name, data in sorted(files.items())]


def deploy_frontend():
    project, query, origin, token = vercel_project()
    sha = approved_sha()
    render_origin = setting("RENDER_ORIGIN", r"https://[a-z0-9-]+\.onrender\.com")
    result = api(f"{VERCEL}/v13/deployments?{query}", token, {
        "name": project["name"], "project": project["id"], "target": "production",
        "projectSettings": {"framework": None, "buildCommand": "", "installCommand": "", "outputDirectory": "."},
        "files": frontend_files(render_origin, sha), "meta": {"releaseSha": sha},
    })
    deploy_id = result["id"]
    if not re.fullmatch(r"dpl_[A-Za-z0-9]+", deploy_id):
        raise ReleaseError("Invalid Vercel deployment ID.")
    print(f"Vercel deployment requested: {deploy_id}.")

    def state():
        data = api(f"{VERCEL}/v13/deployments/{deploy_id}?{query}", token)
        return data, data["readyState"]

    final = poll(state, {"QUEUED", "INITIALIZING", "BUILDING"}, "READY", "Vercel")
    if (final.get("projectId") != project["id"] or final.get("target") != "production"
            or final.get("meta", {}).get("releaseSha") != sha):
        raise ReleaseError("Vercel deployment does not match the approved project and commit.")
    def production_marker():
        content = request(origin + "/release.json", expected=(200, 404))
        try:
            current = json.loads(content)
        except ValueError:
            current = None
        return current, "ready" if current == {"commit": sha} else "pending"

    poll(production_marker, {"pending"}, "ready", "Vercel production alias", timeout=60)
    if request(origin + "/trips") != request(origin + "/"):
        raise ReleaseError("Production SPA deep-link verification failed.")
    if json.loads(request(origin + "/api/v1/trips", expected=(401,))) != {"detail": "Authentication required"}:
        raise ReleaseError("Production API rewrite did not return the protected API response.")
    print(f"Vercel production serves approved commit {sha}; SPA and API routing passed.")


if __name__ == "__main__":
    commands = {"ci": verify_ci, "targets": verify_targets, "backend": deploy_backend, "frontend": deploy_frontend}
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=commands)
    try:
        commands[parser.parse_args().command]()
    except ReleaseError as error:
        raise SystemExit(str(error)) from None
    except (KeyError, TypeError, ValueError, OSError):
        raise SystemExit("Release aborted due to invalid configuration or unexpected provider data.") from None
