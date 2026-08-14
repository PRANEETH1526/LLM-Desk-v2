"""End-to-end test harness (functional, zero design).

Drives the whole backend over HTTP the way a mobile client would:

    register -> add BYOK keys -> start a session on a repo (sandbox + clone) ->
    send a message -> stream the agent's tokens + tool-call events -> show the
    proposed diff -> approve -> commit + push -> resume after destroy.

Defaults to the fully-offline demo (pair with `python -m harness.demo_setup` and
a server started with MODEL_ROUTER=mock + DEMO_REPO_URL). For a real run, pass
--llm-key / --github-token / --repo / --provider / --model.

Requires: httpx (already a project dependency).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid

import httpx

# Windows terminals often default to cp1252; force UTF-8 so output never crashes.
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


def _c(text, color):
    codes = {"green": 32, "cyan": 36, "yellow": 33, "red": 31, "grey": 90}
    return f"\033[{codes[color]}m{text}\033[0m"


def step(msg):
    print(_c(f"\n>> {msg}", "cyan"))


def ok(msg):
    print(_c(f"  [ok] {msg}", "green"))


def info(msg):
    print(_c(f"  {msg}", "grey"))


async def run(args) -> int:
    base = args.base_url.rstrip("/")
    email = args.email or f"harness+{uuid.uuid4().hex[:8]}@example.com"
    password = "harness-password-123"

    async with httpx.AsyncClient(base_url=base, timeout=60.0) as client:
        # health
        step("Checking server health")
        r = await client.get("/healthz")
        r.raise_for_status()
        ok(f"server up: {r.json()}")

        # register
        step("Registering user")
        r = await client.post("/auth/register", json={"email": email, "password": password})
        if r.status_code == 409:
            r = await client.post("/auth/login", json={"email": email, "password": password})
        r.raise_for_status()
        token = r.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        ok(f"authenticated as {email}")

        # credentials (BYOK)
        step("Storing BYOK credentials (encrypted at rest)")
        await client.post("/credentials", headers=headers, json={
            "kind": "llm_provider", "provider_name": args.provider, "secret": args.llm_key})
        await client.post("/credentials", headers=headers, json={
            "kind": "git_host", "provider_name": "github", "secret": args.github_token})
        ok("stored LLM provider key + GitHub token")

        # session (creates sandbox + clones repo)
        step(f"Starting session on {args.repo} ({args.provider}/{args.model})")
        r = await client.post("/sessions", headers=headers, json={
            "repo_full_name": args.repo, "branch": args.branch,
            "model_provider": args.provider, "model_name": args.model})
        if r.status_code != 201:
            print(_c(f"  [x] session create failed: {r.status_code} {r.text}", "red"))
            return 1
        session = r.json()
        sid = session["id"]
        ok(f"session {sid} — repo cloned at {session['last_commit_sha'][:8]}")

        # optional attachment
        attachment_ids = []
        if args.attach_demo_image:
            step("Uploading a demo image attachment")
            import base64
            png = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
            a = (await client.post("/attachments", headers=headers, json={
                "filename": "demo.png", "mime_type": "image/png", "kind": "image"})).json()
            await client.put(a["upload_url"], headers=headers, content=png)
            attachment_ids.append(a["id"])
            ok("uploaded demo.png")

        # send message + stream events
        step(f"Sending message: {args.message!r}")
        r = await client.post(f"/sessions/{sid}/messages", headers=headers, json={
            "content": args.message, "attachment_ids": attachment_ids})
        r.raise_for_status()
        info("streaming agent events (SSE):")
        await _stream(client, headers, sid)

        # show diffs
        step("Fetching proposed diff")
        diffs = (await client.get(f"/sessions/{sid}/diffs?applied=false", headers=headers)).json()
        if not diffs:
            print(_c("  (no changes proposed by the agent)", "yellow"))
        for d in diffs:
            print(_c(f"  ~ {d['file_path']}", "yellow"))
            _print_diff(d)

        if not diffs:
            ok("done (nothing to approve)")
            return 0

        # approve -> commit + push
        step("Approving changes -> commit + push")
        r = await client.post(f"/sessions/{sid}/approve", headers=headers, json={
            "message": args.commit_message, "push": not args.no_push})
        r.raise_for_status()
        res = r.json()
        if res["committed"]:
            ok(f"committed {res['commit_sha'][:8]}"
               + (" and pushed" if res.get("pushed") else " (push skipped/failed)"))
            if res.get("detail"):
                info(f"note: {res['detail']}")

        # resume after destroy
        step("Simulating idle destroy + resume")
        await client.post(f"/sessions/{sid}/close", headers=headers)
        r = await client.post(f"/sessions/{sid}/resume", headers=headers)
        r.raise_for_status()
        ok(f"session resumed (sandbox {r.json().get('sandbox_id')})")

        print(_c("\n[DONE] Full flow completed successfully.\n", "green"))
        return 0


async def _stream(client, headers, sid, last_event_id=None):
    hdrs = dict(headers)
    if last_event_id is not None:
        hdrs["Last-Event-ID"] = str(last_event_id)
    cur = {}
    async with client.stream("GET", f"/sessions/{sid}/events", headers=hdrs) as resp:
        async for line in resp.aiter_lines():
            if line.startswith("id:"):
                cur["id"] = line[3:].strip()
            elif line.startswith("event:"):
                cur["event"] = line[6:].strip()
            elif line.startswith("data:"):
                cur["data"] = line[5:].strip()
            elif line == "":
                if cur.get("event"):
                    _render_event(cur)
                    if cur["event"] == "done":
                        return
                cur = {}


def _render_event(ev):
    et = ev["event"]
    try:
        data = json.loads(ev.get("data", "{}"))
    except json.JSONDecodeError:
        data = {}
    if et == "token":
        sys.stdout.write(data.get("text", ""))
        sys.stdout.flush()
    elif et == "tool.start":
        print(_c(f"\n    -> tool: {data.get('name')}({json.dumps(data.get('arguments', {}))[:120]})", "grey"))
    elif et == "tool.end":
        mark = "ok" if data.get("ok") else "ERR"
        print(_c(f"    <- {data.get('name')} [{mark}] {data.get('display', '')}", "grey"))
    elif et == "message.complete":
        print(_c(f"\n  [ok] final: {data.get('content', '')}", "green"))
    elif et == "error":
        print(_c(f"\n  [x] error: {data.get('message')}", "red"))


def _print_diff(d):
    before = (d.get("before") or "").splitlines()
    after = (d.get("after") or "").splitlines()
    import difflib
    for line in difflib.unified_diff(before, after, lineterm="", n=2,
                                     fromfile="before", tofile="after"):
        color = "green" if line.startswith("+") else "red" if line.startswith("-") else "grey"
        print("    " + _c(line, color))


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="End-to-end harness for the coding-agent backend")
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--email", default=None)
    p.add_argument("--provider", default="openai", help="LLM provider (openai, anthropic, ...)")
    p.add_argument("--model", default="gpt-4o", help="model name")
    p.add_argument("--repo", default="demo/repo", help="owner/repo (ignored in demo mode)")
    p.add_argument("--branch", default="main")
    p.add_argument("--llm-key", default="demo-llm-key", help="your provider API key (BYOK)")
    p.add_argument("--github-token", default="demo-github-token", help="your GitHub PAT")
    p.add_argument("--message", default="Please note my request into a file.")
    p.add_argument("--commit-message", default="Apply agent changes")
    p.add_argument("--no-push", action="store_true")
    p.add_argument("--attach-demo-image", action="store_true", help="upload a tiny PNG with the message")
    return p.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
