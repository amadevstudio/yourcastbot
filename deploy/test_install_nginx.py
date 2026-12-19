# -*- coding: utf-8 -*-
"""CD installs nginx's snippets whole and puts every file back when `nginx -t` refuses the result.

Run from the repo root: python deploy/test_install_nginx.py
"""
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import install_nginx  # noqa: E402

SITE = ("server {\n    root /home/yourcast/server;\n    location ~ \\.php$ {\n"
        "        include snippets/fastcgi-php.conf;\n"
        "        fastcgi_pass unix:/run/php/php7.4-fpm.sock;\n    }\n}\n")


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _tree(tmp):
    available = os.path.join(tmp, "sites-available")
    enabled = os.path.join(tmp, "sites-enabled")
    os.makedirs(available)
    os.makedirs(enabled)
    with open(os.path.join(available, "yourcast"), "w") as f:
        f.write(SITE)
    site = os.path.join(enabled, "yourcast")
    os.symlink(os.path.join(available, "yourcast"), site)
    snippets = {"deploy/nginx-yourcast-admin.conf": os.path.join(tmp, "snippets", "yourcast-admin.conf"),
                "deploy/nginx-yourcast-php.conf": os.path.join(tmp, "snippets", "yourcast-php.conf")}
    os.makedirs(os.path.join(tmp, "snippets"))
    with open(snippets["deploy/nginx-yourcast-admin.conf"], "w") as f:
        f.write("# the admin snippet as it was\n")
    return site, snippets


def main():
    repo = os.path.dirname(_HERE)
    with tempfile.TemporaryDirectory() as tmp:
        site, snippets = _tree(tmp)
        admin, php = snippets.values()
        _assert(not install_nginx.install(repo, site, snippets, test=lambda: (False, "emerg: unknown directive")),
                "nginx -t refusing: the install fails")
        _assert(open(site).read() == SITE and open(admin).read() == "# the admin snippet as it was\n"
                and not os.path.exists(php), "and every file is as it was, a new one gone")
        _assert(os.path.islink(site), "the site config is still a link")
        _assert(not [n for n in os.listdir(os.path.dirname(admin)) if n.startswith(".yourcast-")],
                "no temporary file is left")

        _assert(install_nginx.install(repo, site, snippets, test=lambda: (True, "")), "nginx -t ok: installed")
        text = open(site).read()
        _assert(os.path.islink(site) and install_nginx.ensure_nginx_admin.MARKER in text
                and install_nginx.ensure_nginx_php.MARKER in text and "fastcgi_pass" not in text,
                "the link's file has both includes, nothing passes to php-fpm")
        _assert(open(php).read() == open(os.path.join(repo, "deploy", "nginx-yourcast-php.conf")).read(),
                "the snippets are the repository's")
        _assert(install_nginx.install(repo, site, snippets, test=lambda: (True, "")) and open(site).read() == text,
                "a second run changes nothing")
    print("all nginx install checks passed")


if __name__ == "__main__":
    main()
