"""Kontrola a vydání PR s aktualizací překladu (PR zakládá tools/hermes_job.py).

Použití: python3 -I -X utf8 tools/publish_pr.py PŘÍKAZ
  find              vypíše číslo PR ke kontrole; když žádné není, skončí kódem 1 (precheck automatizace)
  check N           ověří PR a vypíše změněné překlady k posouzení
  fix N SOUBOR      opraví překlady v PR; SOUBOR je JSON {"plný.klíč": "nový překlad"}
  hold N SOUBOR     nechá PR člověku a důvod ze SOUBORU napíše do komentáře
  publish N SHA     znovu ověří PR, sloučí ho a vytvoří tag vX.Y.Z; SHA vypisuje check

Pravidla vynucuje tenhle skript z větve main, ne agent: PR smí měnit jen datové soubory, anglické
podklady musí souhlasit s vydáním Orcy a verze se smí zvýšit o jedna. Kód z PR se nespouští.
Vyžaduje přihlášené gh a CLI Orcy (cesta jde zadat v ORCA_CLI).
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from catalog import flatten, unflatten  # noqa: E402
from release import ROOT, WORK, source_text  # noqa: E402

REPO = "Rikopari/orca-czech"
AUTHOR = "Karel-Bot-Her"
BRANCH_PREFIX = "orca-update/"
CS, EN, OVERRIDES = "locales/cs.json", "tools/en.json", "tools/overrides.json"
MANIFEST, README = "orca-plugin.json", "README.md"
DATA_FILES = {CS, EN, OVERRIDES, MANIFEST, README, "tools/protected-copy-keys.json", "tools/translatable-chrome.txt"}
REVIEW = os.path.join(WORK, "review")
README_TAG = re.compile(r"odpovídají vydání Orcy `v[\d.]+`")


class Rejected(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Rejected(message)


def run(*cmd, cwd=ROOT, text=True, stdin=None):
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, input=stdin, encoding="utf-8" if text else None)
    if done.returncode:
        err = done.stderr if text else done.stderr.decode("utf-8", "replace")
        sys.exit(f"{' '.join(cmd[:3])} selhal: {err.strip() or done.stdout}")
    return done.stdout


def api(path, method="GET", body=None):
    cmd = ["gh", "api", "-X", method, f"repos/{REPO}/{path}"]
    out = run(*cmd, *(["--input", "-"] if body is not None else []), stdin=json.dumps(body) if body is not None else None)
    return json.loads(out) if out.strip() else None


def show(sha, path):
    return run("git", "show", f"{sha}:{path}")


def eligible(pr):
    return (pr["state"] == "open" and not pr["draft"] and pr["base"]["ref"] == "main" and pr["user"]["login"] == AUTHOR
            and pr["head"]["ref"].startswith(BRANCH_PREFIX) and (pr["head"]["repo"] or {}).get("full_name") == REPO)


def marker(sha):
    return f"<!-- publish_pr: {sha} -->"


def find():
    for pr in api("pulls?state=open&base=main&per_page=100"):
        if not eligible(pr):
            continue
        # Odložený PR se znovu nekontroluje, dokud v něm nepřibude commit.
        comments = api(f"issues/{pr['number']}/comments?per_page=100")
        if not any(marker(pr["head"]["sha"]) in c["body"] for c in comments):
            return pr["number"]
    return None


def load_pr(number):
    pr = api(f"pulls/{number}")
    require(eligible(pr), f"PR #{number} není otevřená aktualizace překladu od {AUTHOR}")
    run("git", "fetch", "-q", "origin", "main", f"pull/{number}/head")
    sha = pr["head"]["sha"]
    run("git", "cat-file", "-e", f"{sha}^{{commit}}")
    return pr, sha


def check_data(before, after, readme_before, readme_after):
    """Pravidla pro obsah datových souborů. before/after: cesta -> načtený JSON."""
    old, new = before[MANIFEST], after[MANIFEST]
    require({**old, "version": 0, "engines": 0} == {**new, "version": 0, "engines": 0},
            "manifest mění i něco jiného než version a engines")
    major, minor, patch = old["version"].split(".")
    require(new["version"] == f"{major}.{minor}.{int(patch) + 1}", f"nečekaná verze {new['version']}, v main je {old['version']}")
    require(set(new["engines"]) == {"orca"}, "engines smí obsahovat jen orca")
    versions = [re.fullmatch(r">=(\d+)\.(\d+)\.(\d+)", m["engines"]["orca"]) for m in (old, new)]
    require(all(versions), "nečekaný formát engines.orca")
    require([int(x) for x in versions[1].groups()] >= [int(x) for x in versions[0].groups()], "PR vrací starší Orcu")
    require(README_TAG.sub("", readme_before) == README_TAG.sub("", readme_after), "README mění i něco jiného než verzi Orcy")
    require(after[OVERRIDES].items() <= before[OVERRIDES].items(), "overrides smí PR jen odebírat")
    return "v" + ".".join(versions[1].groups())


INSPECT = """
import sys
sys.path.insert(0, "tools")
import release
release.download(sys.argv[1], "work/upstream")
if release.differs("work/upstream"):
    sys.exit("anglické podklady nesouhlasí s vydáním Orcy " + sys.argv[1])
missing = release.missing_keys()
if missing:
    sys.exit(f"chybí překlad {len(missing)} klíčů: {missing[:10]}")
"""


def verify(number):
    pr, sha = load_pr(number)
    # Posuzuje se výsledek sloučení, do main mohl od založení PR přibýt nezávislý commit.
    merged = subprocess.run(["git", "merge-tree", "--write-tree", "origin/main", sha], cwd=ROOT, capture_output=True, encoding="utf-8")
    require(merged.returncode == 0, f"PR nejde sloučit s main bez konfliktu: {merged.stdout[-500:]}{merged.stderr}")
    tree = merged.stdout.strip()
    entries = run("git", "diff-tree", "-r", "--no-renames", "--raw", "origin/main^{tree}", tree).splitlines()
    extra = [e.split("\t")[1] for e in entries if e.split("\t")[1] not in DATA_FILES]
    require(not extra, f"PR mění nepovolené soubory: {extra[:10]}")
    require(all(e.split()[:2] == [":100644", "100644"] for e in entries), "PR maže soubor nebo mění jeho typ")
    before = {p: json.loads(show("origin/main", p)) for p in (CS, EN, OVERRIDES, MANIFEST)}
    after = {p: json.loads(show(tree, p)) for p in before}
    tag = check_data(before, after, show("origin/main", README), show(tree, README))
    version = "v" + after[MANIFEST]["version"]
    require(not run("git", "ls-remote", "origin", f"refs/tags/{version}").strip(), f"tag {version} už existuje")

    # Skripty z main, data z PR.
    shutil.rmtree(REVIEW, ignore_errors=True)
    os.makedirs(REVIEW)
    with tarfile.open(fileobj=io.BytesIO(run("git", "archive", "origin/main", text=False))) as tar:
        tar.extractall(REVIEW, filter="data")
    for path in DATA_FILES:
        with open(os.path.join(REVIEW, path), "w", encoding="utf-8", newline="") as f:
            f.write(show(tree, path))
    python = [sys.executable, "-I", "-X", "utf8"]
    orca = os.environ.get("ORCA_CLI") or shutil.which("orca")
    require(orca, "CLI Orcy nenalezeno, validátor nejde spustit")
    report = {}
    for name, cmd in (("podklady", [*python, "-c", INSPECT, tag]), ("lint", [*python, "tools/lint.py", "--verbose"]),
                      ("orca plugin validate", [orca, "plugin", "validate", "."])):
        done = subprocess.run(cmd, cwd=REVIEW, capture_output=True, encoding="utf-8")
        report[name] = (done.stdout + done.stderr).strip()
        require(done.returncode == 0, f"{name}: {report[name]}")
    return {"pr": pr, "sha": sha, "tag": tag, "version": version, "lint": report["lint"],
            "en": flatten(after[EN]), "cs": flatten(after[CS]), "old_cs": flatten(before[CS])}


def check(number):
    r = verify(number)
    rows = {}
    for key in sorted(r["cs"]):
        if r["cs"][key] != r["old_cs"].get(key):
            rows.setdefault((source_text(r["en"], key), r["cs"][key]), []).append(key)
    path = os.path.join(WORK, f"review-{number}.jsonl")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for (en, cs), keys in rows.items():
            f.write(json.dumps({"en": en, "cs": cs, "keys": keys}, ensure_ascii=False) + "\n")
    print(r["lint"])
    print(f"PR #{number}: Orca {r['tag']}, balíček {r['version']}, pravidla splněna")
    print(f"překlady k posouzení: {len(rows)} řádků v {path}")
    print(f"SHA: {r['sha']}")


def fix(number, path):
    pr, sha = load_pr(number)
    with open(path, encoding="utf-8") as f:
        fixes = json.load(f)
    cs, old = flatten(json.loads(show(sha, CS))), flatten(json.loads(show("origin/main", CS)))
    for key, value in fixes.items():
        require(isinstance(value, str) and key in cs, f"neznámý klíč nebo hodnota není text: {key}")
        require(cs[key] != old.get(key), f"{key} tento PR nemění")
    cs.update(fixes)
    data = json.dumps(unflatten(cs), ensure_ascii=False, indent=2) + "\n"
    require(data != show(sha, CS), "opravy nic nemění")
    # Commit bez checkoutu: pracovní složka zůstává na main a skripty z PR se do ní nedostanou.
    index = {**os.environ, "GIT_INDEX_FILE": os.path.join(WORK, "fix.index")}
    blob = run("git", "hash-object", "-w", "--stdin", stdin=data).strip()
    for cmd in (["read-tree", sha], ["update-index", "--cacheinfo", f"100644,{blob},{CS}"]):
        subprocess.run(["git", *cmd], cwd=ROOT, env=index, check=True)
    tree = subprocess.run(["git", "write-tree"], cwd=ROOT, env=index, check=True, capture_output=True, encoding="utf-8").stdout.strip()
    os.remove(index["GIT_INDEX_FILE"])
    commit = run("git", "commit-tree", tree, "-p", sha, "-m", f"Opravit překlady při kontrole ({len(fixes)})").strip()
    run("git", "push", "-q", "origin", f"{commit}:refs/heads/{pr['head']['ref']}")
    print(f"opraveno {len(fixes)} překladů, spusť znovu check {number}")


def hold(number, path):
    pr = api(f"pulls/{number}")
    require(eligible(pr), f"PR #{number} není otevřená aktualizace překladu od {AUTHOR}")
    with open(path, encoding="utf-8") as f:
        reason = f.read().strip()
    require(reason, "chybí důvod")
    # Zavináč by v komentáři upozornil cizí účet.
    body = f"Automatická kontrola PR nevydala:\n\n{reason.replace('@', '@' + chr(0x200B))}\n\n{marker(pr['head']['sha'])}"
    print("odloženo:", api(f"issues/{number}/comments", "POST", {"body": body})["html_url"])


def publish(number, sha):
    r = verify(number)
    require(r["sha"] == sha, f"PR se od kontroly změnil ({r['sha']}), posuď ho znovu")
    title = f"Aktualizace na Orcu {r['tag'][1:]}, verze {r['version'][1:]} (#{number})"
    merged = api(f"pulls/{number}/merge", "PUT", {"sha": sha, "merge_method": "squash", "commit_title": title,
                                               "commit_message": "Přeložil Hermes, před vydáním zkontroloval Claude."})
    print(f"sloučeno: {merged['sha']}")
    # Bez tagu se verze k uživatelům nedostane, proto víc pokusů.
    for attempt in range(3):
        done = subprocess.run(["gh", "api", f"repos/{REPO}/git/refs", "-f", f"ref=refs/tags/{r['version']}",
                               "-f", f"sha={merged['sha']}"], capture_output=True, encoding="utf-8")
        if done.returncode == 0:
            break
        time.sleep(5)
    else:
        sys.exit(f"PR JE SLOUČENÝ, ALE TAG CHYBÍ. Vytvoř ručně {r['version']} na {merged['sha']}: {done.stderr}")
    api(f"git/refs/heads/{r['pr']['head']['ref']}", "DELETE")
    print(f"vydáno: {r['version']} pro Orcu {r['tag']}, https://github.com/{REPO}/releases/tag/{r['version']}")


if __name__ == "__main__":
    command, args = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    os.makedirs(WORK, exist_ok=True)
    if command == "find" and not args:
        found = find()
        print(f"PR ke kontrole: {found}" if found else "žádný PR ke kontrole")
        sys.exit(0 if found else 1)
    commands = {"check": (check, 1), "fix": (fix, 2), "hold": (hold, 2), "publish": (publish, 2)}
    if command not in commands or len(args) != commands[command][1] or not args[0].isdigit():
        sys.exit(__doc__)
    try:
        commands[command][0](int(args[0]), *args[1:])
    except Rejected as e:
        sys.exit(f"ZAMÍTNUTO: {e}")
