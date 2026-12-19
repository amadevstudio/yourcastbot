# -*- coding: utf-8 -*-
"""Install the admin and payment snippets and their includes in the live site, then `nginx -t`.

Each file is written whole or not at all (a temporary file moved over it; a symlinked site config keeps
its link, the file it points to is replaced), and when `nginx -t` refuses the result every file goes back
as it was: a deploy never leaves nginx with a config it cannot load at its next reload or reboot.
Run by CD from the repo root: python3 deploy/install_nginx.py, then systemctl reload nginx.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ensure_nginx_admin  # noqa: E402
import ensure_nginx_php  # noqa: E402

SITE = "/etc/nginx/sites-enabled/yourcast"
SNIPPETS = {  # in the repository: where nginx reads it
    "deploy/nginx-yourcast-admin.conf": "/etc/nginx/snippets/yourcast-admin.conf",
    "deploy/nginx-yourcast-php.conf": "/etc/nginx/snippets/yourcast-php.conf",
}


def write_atomic(path: str, text: str) -> None:
    real = os.path.realpath(path)
    os.makedirs(os.path.dirname(real), exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(real), prefix=".yourcast-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(temporary, os.stat(real).st_mode & 0o777 if os.path.exists(real) else 0o644)
        os.replace(temporary, real)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


def nginx_test() -> tuple[bool, str]:
    done = subprocess.run(["nginx", "-t"], capture_output=True, text=True)
    return done.returncode == 0, (done.stdout + done.stderr).strip()


def install(repo=".", site=SITE, snippets=None, test=nginx_test) -> bool:
    snippets = SNIPPETS if snippets is None else snippets
    planned = {}
    for source, target in snippets.items():
        planned[target] = open(os.path.join(repo, source), encoding="utf-8").read()
    text = open(site, encoding="utf-8").read()
    text = ensure_nginx_admin.updated(text) or text
    text = ensure_nginx_php.updated(text) or text
    planned[site] = text

    before = {}
    for path in planned:
        real = os.path.realpath(path)
        before[path] = open(real, encoding="utf-8").read() if os.path.exists(real) else None
    changed = [path for path, text in planned.items() if before[path] != text]
    try:
        for path in changed:
            write_atomic(path, planned[path])
        ok, output = test()
        if ok:
            print("nginx: %d file(s) changed, nginx -t ok" % len(changed))
            return True
        print("nginx -t refused the new config, every file put back:\n" + output, file=sys.stderr)
    except Exception as e:
        print("nginx install failed, every file put back: %s" % e, file=sys.stderr)
    for path in changed:
        if before[path] is None:
            if os.path.exists(os.path.realpath(path)):
                os.unlink(os.path.realpath(path))
        else:
            write_atomic(path, before[path])
    return False


if __name__ == "__main__":
    sys.exit(0 if install(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) else 1)
