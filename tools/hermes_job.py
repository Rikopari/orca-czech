"""Denní úloha Hermese: nové vydání Orcy → překlad → pull request.

Použití: python3 -I -X utf8 tools/hermes_job.py gate
         python3 -I -X utf8 tools/hermes_job.py publish --token-file SOUBOR

gate:    spouští ho cron před agentem. Zahodí rozdělanou práci v klonu, naváže na otevřený PR
         (jinak na main) a připraví dávky. Když není co dělat, vypíše {"wakeAgent": false}
         a model se vůbec nespustí. Stav se nikam neukládá: nepovedený běh se příště zopakuje.
publish: commitne výsledek release.py finish, pushne větev a založí nebo upraví PR.
         Token potřebuje jen práva Contents a Pull requests (zápis) k tomuto repozitáři.

Oba příkazy běží jen v klonu označeném souborem .git/hermes-clone, protože gate maže změny.
"""
import base64
import json
import os
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import release  # noqa: E402

REPO = "Rikopari/orca-czech"
API = f"https://api.github.com/repos/{REPO}"
BRANCH_PREFIX = "orca-update/"
PATHS = ("locales", "tools", "orca-plugin.json", "README.md")
IDENTITY = ("-c", "user.name=Hermes Agent", "-c", "user.email=hermes-agent@localhost")


def git(*args, env=None):
    done = subprocess.run(["git", *args], cwd=release.ROOT, capture_output=True, encoding="utf-8", env=env)
    if done.returncode:
        sys.exit(f"git {args[0]} selhal: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def api(url, token=None, method="GET", body=None):
    headers = {"User-Agent": "language-pack-updater", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    with urllib.request.urlopen(urllib.request.Request(url, data, headers, method=method), timeout=30) as response:
        return json.load(response)


def open_pr(token=None):
    # Jen větve přímo v repozitáři: PR z cizího forku se stejným názvem se nesmí převzít.
    found = [p for p in api(f"{API}/pulls?state=open&base=main&per_page=100", token)
             if p["head"]["ref"].startswith(BRANCH_PREFIX) and (p["head"]["repo"] or {}).get("full_name") == REPO]
    if len(found) > 1:
        sys.exit(f"víc otevřených PR s aktualizací: {[p['number'] for p in found]}")
    return found[0] if found else None


def gate():
    git("fetch", "-q", "--prune", "origin")
    tag = release.latest_tag()
    pr = open_pr()
    branch = pr["head"]["ref"] if pr else BRANCH_PREFIX + tag[1:]
    git("checkout", "-q", "-f", "-B", branch, f"origin/{branch}" if pr else "origin/main")
    if pr:
        git(*IDENTITY, "merge", "-q", "--no-edit", "origin/main")
    if not release.prepare(tag, None):
        print(json.dumps({"wakeAgent": False}))
        return
    print(f"větev {branch}" + (f", navazuje na PR #{pr['number']}" if pr else ", nový PR"))


def publish(token_file):
    with open(token_file, encoding="utf-8") as f:
        token = f.read().strip()
    if not token:
        sys.exit("soubor s tokenem je prázdný")
    branch = git("branch", "--show-current")
    if not branch.startswith(BRANCH_PREFIX):
        sys.exit(f"nečekaná větev: {branch}")
    body_path = os.path.join(release.WORK, "pr.md")
    # finish píše pr.md až po všech kontrolách; starší soubor patří k minulému běhu.
    if os.path.getmtime(body_path) < os.path.getmtime(release.STATE_PATH):
        sys.exit("work/pr.md je starší než příprava, nejdřív musí projít release.py finish")
    with open(body_path, encoding="utf-8") as f:
        body = f.read()
    manifest = release.load_json(release.MANIFEST_PATH)
    title = f"Aktualizace na Orcu {release.load_json(release.STATE_PATH)['tag'][1:]}, verze {manifest['version']}"
    if git("status", "--porcelain", "--", *PATHS):
        git("add", "--", *PATHS)
        git(*IDENTITY, "commit", "-q", "-m", title)
    # Token jde jen přes prostředí, aby nebyl v argumentech procesu ani v .git/config.
    auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
           "GIT_CONFIG_VALUE_0": f"Authorization: Basic {auth}", "GIT_TERMINAL_PROMPT": "0"}
    git("push", "-q", "origin", f"HEAD:refs/heads/{branch}", env=env)
    pr = open_pr(token)
    if pr:
        pr = api(pr["url"], token, "PATCH", {"title": title, "body": body})
    else:
        pr = api(f"{API}/pulls", token, "POST", {"title": title, "body": body, "head": branch, "base": "main"})
    print(f"{title}: {pr['html_url']}")


if __name__ == "__main__":
    args = sys.argv[1:]
    token_file = release.option(args, "--token-file")
    if not (args == ["gate"] or (args == ["publish"] and token_file)):
        sys.exit(__doc__)
    if not os.path.exists(os.path.join(release.ROOT, ".git", "hermes-clone")):
        sys.exit("tohle není klon vyhrazený pro Hermese (chybí .git/hermes-clone)")
    gate() if args == ["gate"] else publish(token_file)
