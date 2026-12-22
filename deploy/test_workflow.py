# -*- coding: utf-8 -*-
"""The CD workflow: actions pinned by commit, a read-only token, one deploy at a time, only from main, the
server's host key checked when its fingerprint is set, and no secret pasted into the remote script.

Run from the repo root: python deploy/test_workflow.py
"""
import os
import re

WORKFLOW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".github", "workflows", "main.yml")


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def main():
    text = open(WORKFLOW, encoding="utf-8").read()
    uses = re.findall(r"^\s*(?:-\s*)?uses:\s*(\S+)", text, re.M)
    _assert(uses and all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", use) for use in uses),
            "every action is pinned by its commit (a tag can be moved): %s" % uses)
    _assert(re.search(r"^permissions:\n\s+contents: read\n", text, re.M), "the token can only read the code")
    _assert(re.search(r"^concurrency:\n\s+group: .*github\.ref", text, re.M)
            and "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in text,
            "one run per branch: deploys queue, never overlap")
    _assert("if: github.ref == 'refs/heads/main' &&" in text, "the deploy runs from main only, a manual run too")
    script = text.split("script: |", 1)[1]
    _assert("${{" not in script, "no expression is pasted into the remote script (paths come as env)")
    _assert("fingerprint: ${{ secrets.SERVER_SSH_FINGERPRINT }}" in text, "the host key is checked once its fingerprint is set")
    _assert(not re.search(r"curl[^\n]*\|\s*(sudo\s+)?(ba)?sh", text), "no installer piped into a shell")
    _assert("python3 deploy/install_nginx.py" in script and not re.search(r"^\s*nginx -t", script, re.M),
            "nginx is installed whole, tested and put back by one script")
    _assert("needs: [storefront-guards, admin-web, web-app]" in text, "a page that does not build is not deployed")
    _assert(re.search(r"if python -c '[^']*config\.web_base_url[^']*'; then\n(?:[^\n]*\n){0,4}\s+cd \"\$PROJECT_PATH/web\"", script),
            "the web app is built on the server only when its address is set")
    _assert("useradd --system" in script and "/usr/sbin/nologin yourcast-web" in script
            and re.search(r"sudo env [^\n]*python3 app/web/test_sandbox\.py", text),
            "the web process has a user of its own, and what it may not do is checked as root")
    print("all workflow checks passed")


if __name__ == "__main__":
    main()
