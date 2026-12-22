"""Aktualizace balíčku na nové vydání Orcy.

Použití: python3 -I -X utf8 tools/release.py prepare [vX.Y.Z] [--source SLOŽKA]
         python3 -I -X utf8 tools/release.py finish [--model NÁZEV]

prepare: stáhne podklady vydání (bez tagu nejnovějšího), promítne je do tools/ a locales/cs.json
         a do work/batch-XX.json uloží jen texty, které je potřeba přeložit.
         --source čte podklady ze složky (en.json, protected-copy-keys.json,
         plugin-translatable-chrome.ts) místo z GitHubu.
finish:  zkontroluje překlady work/out-XX-*.json, složí katalog, zvýší verzi balíčku,
         spustí lint a do work/pr.md napíše přehled změn. Nic necommituje.
Nevyřešený problém vždy skončí nenulovým návratovým kódem.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from catalog import PLURAL_RE, flatten, is_protected, load_json, unflatten  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS, WORK = os.path.join(ROOT, "tools"), os.path.join(ROOT, "work")
CS_PATH = os.path.join(ROOT, "locales", "cs.json")
EN_PATH = os.path.join(TOOLS, "en.json")
OVERRIDES_PATH = os.path.join(TOOLS, "overrides.json")
MANIFEST_PATH = os.path.join(ROOT, "orca-plugin.json")
README_PATH = os.path.join(ROOT, "README.md")
RELEASE_DIR = os.path.join(WORK, "release")
STATE_PATH = os.path.join(RELEASE_DIR, "state.json")
UPSTREAM = "stablyai/orca"
SOURCES = {
    "en.json": "src/renderer/src/i18n/locales/en.json",
    "protected-copy-keys.json": "src/shared/plugins/languages/protected-copy-keys.json",
    "plugin-translatable-chrome.ts": "src/shared/plugins/languages/plugin-translatable-chrome.ts",
}
TAG_RE = re.compile(r"v\d+\.\d+\.\d+")
BATCH_ITEMS = 150


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "language-pack-updater"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def latest_tag():
    tag = json.loads(fetch(f"https://api.github.com/repos/{UPSTREAM}/releases/latest"))["tag_name"]
    if not TAG_RE.fullmatch(tag):
        # Mobilní vydání mají vlastní tagy (android-v…); „latest“ má vždy ukazovat na desktop.
        sys.exit(f"nejnovější vydání Orcy má nečekaný tag: {tag}")
    return tag


def download(tag, target):
    os.makedirs(target, exist_ok=True)
    for name, path in SOURCES.items():
        data = fetch(f"https://raw.githubusercontent.com/{UPSTREAM}/{tag}/{path}")
        with open(os.path.join(target, name), "wb") as f:
            f.write(data)


def chrome_keys(source_dir):
    """Výjimky z chráněných klíčů; ve zdrojácích Orcy jsou jen jako TypeScript."""
    with open(os.path.join(source_dir, "plugin-translatable-chrome.ts"), encoding="utf-8") as f:
        block = re.search(r"TRANSLATABLE_PLUGIN_CHROME = new Set\(\[(.*?)\]\)", f.read(), re.S)
    keys = re.findall(r"^\s*'([^']+)'", block.group(1), re.M) if block else []
    if not keys:
        sys.exit("plugin-translatable-chrome.ts má jiný formát, seznam výjimek nejde načíst")
    return keys


def current_chrome():
    with open(os.path.join(TOOLS, "translatable-chrome.txt"), encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def differs(source_dir):
    """Liší se podklady vydání od těch, ze kterých je balíček složený?"""
    return (
        flatten(load_json(os.path.join(source_dir, "en.json"))) != flatten(load_json(EN_PATH))
        or load_json(os.path.join(source_dir, "protected-copy-keys.json"))
        != load_json(os.path.join(TOOLS, "protected-copy-keys.json"))
        or set(chrome_keys(source_dir)) != set(current_chrome())
    )


def write_json(path, data):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def run(script, *args):
    print(f"--- {script} {' '.join(args)}", flush=True)
    return subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(TOOLS, script), *args], cwd=ROOT).returncode


def must(script, *args):
    if run(script, *args):
        sys.exit(f"{script} skončil chybou")


def source_text(en, key):
    base = PLURAL_RE.sub("", key)
    return en.get(key, en.get(f"{base}_other", en.get(base)))


def missing_keys():
    en, cs = flatten(load_json(EN_PATH)), flatten(load_json(CS_PATH))
    skipped = {k for k, v in load_json(OVERRIDES_PATH).items() if v is None}
    return [k for k in en if not is_protected(k) and k not in skipped
            and k not in cs and PLURAL_RE.sub("_one", k) not in cs]


def archive_batches():
    # assemble.py skládá všechny dávky ve work/. Id se mezi vydáními opakují, takže by staré
    # překlady skončily u cizích textů.
    old = glob.glob(os.path.join(WORK, "batch-*.json")) + glob.glob(os.path.join(WORK, "out-*.json"))
    if old:
        target = os.path.join(WORK, time.strftime("archiv-%Y%m%d-%H%M%S"))
        os.makedirs(target)
        for path in old:
            shutil.move(path, target)
        print(f"staré dávky přesunuty do {target}")


def prepare(tag, source):
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "locales", "tools", "orca-plugin.json", "README.md"],
                           cwd=ROOT, capture_output=True, text=True, check=True).stdout
    if dirty:
        sys.exit(f"nejdřív ulož nebo odlož rozdělané změny:\n{dirty}")
    if source and not tag:
        sys.exit("--source vyžaduje tag")
    tag = tag or latest_tag()
    if not TAG_RE.fullmatch(tag):
        sys.exit(f"neplatný tag: {tag}")
    if not source:
        source = os.path.join(RELEASE_DIR, tag)
        download(tag, source)
    if not differs(source):
        print(f"Orca {tag}: texty beze změny, není co aktualizovat")
        return False

    archive_batches()
    os.makedirs(RELEASE_DIR, exist_ok=True)
    old_en, old_cs = os.path.join(RELEASE_DIR, "old-en.json"), os.path.join(RELEASE_DIR, "old-cs.json")
    shutil.copyfile(EN_PATH, old_en)
    shutil.copyfile(CS_PATH, old_cs)
    must("update.py", os.path.join(source, "en.json"))
    write_json(os.path.join(TOOLS, "protected-copy-keys.json"),
               load_json(os.path.join(source, "protected-copy-keys.json")))
    with open(os.path.join(TOOLS, "translatable-chrome.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(chrome_keys(source)) + "\n")

    cs = flatten(load_json(CS_PATH))
    write_json(CS_PATH, unflatten({k: v for k, v in cs.items() if not is_protected(k)}))
    # Oprava platí pro konkrétní angličtinu; po její změně by vracela zastaralý text.
    before, after = flatten(load_json(old_en)), flatten(load_json(EN_PATH))
    overrides = load_json(OVERRIDES_PATH)
    dropped = [k for k in overrides if not k.startswith("_")
               and (is_protected(k) or source_text(after, k) is None or source_text(after, k) != source_text(before, k))]
    if dropped:
        write_json(OVERRIDES_PATH, {k: v for k, v in overrides.items() if k not in dropped})
        print("zrušené overrides (změnil se zdroj):", dropped)

    must("reuse.py", old_en, old_cs)
    count = len(missing_keys())
    if count:
        must("prep.py", str(-(-count // BATCH_ITEMS)), "--missing-only")
    write_json(STATE_PATH, {"tag": tag})
    print(f"Orca {tag}: k překladu {count} klíčů, dávky work/batch-XX.json")
    return True


def base_json(path):
    """Soubor z hlavní větve: verze i přehled se počítají proti ní, i když PR vzniká na víckrát."""
    for ref in ("origin/main", "HEAD"):
        shown = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=ROOT, capture_output=True)
        if shown.returncode == 0:
            return json.loads(shown.stdout.decode("utf-8"))
    sys.exit(f"{path} nejde načíst z hlavní větve")


def replace_once(path, pattern, replacement):
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    text, n = re.subn(pattern, replacement, text)
    if n != 1:
        sys.exit(f"{os.path.basename(path)}: vzor {pattern} nalezen {n}×, čekal jsem jeden výskyt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def cell(text):
    return text.replace("|", "\\|").replace("\n", " ⏎ ").replace("<", "&lt;").replace("@", "@\u200b")


def finish(model):
    tag = load_json(STATE_PATH)["tag"]
    batches = sorted(re.search(r"batch-(\d+)", p).group(1) for p in glob.glob(os.path.join(WORK, "batch-*.json")))
    failed = [nn for nn in batches if run("check_batch.py", nn)]
    if failed:
        sys.exit(f"dávky s chybami nebo chybějícími překlady: {', '.join(failed)}")
    must("assemble.py", "--merge")
    missing = missing_keys()
    if missing:
        sys.exit(f"chybí překlad {len(missing)} klíčů: {missing[:20]}")

    major, minor, patch = base_json("orca-plugin.json")["version"].split(".")
    version = f"{major}.{minor}.{int(patch) + 1}"
    replace_once(MANIFEST_PATH, r'"version": "[^"]+"', f'"version": "{version}"')
    replace_once(MANIFEST_PATH, r'"orca": ">=[^"]+"', f'"orca": ">={tag[1:]}"')
    replace_once(README_PATH, r"odpovídají vydání Orcy `v[\d.]+`", f"odpovídají vydání Orcy `{tag}`")

    lint = subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(TOOLS, "lint.py")],
                          cwd=ROOT, capture_output=True, encoding="utf-8")
    print(lint.stdout, lint.stderr, sep="")
    if lint.returncode:
        sys.exit("lint našel chyby")

    en, cs = flatten(load_json(EN_PATH)), flatten(load_json(CS_PATH))
    old_cs = flatten(base_json("locales/cs.json"))
    dropped = sorted(set(base_json("tools/overrides.json")) - set(load_json(OVERRIDES_PATH)))
    changed = [k for k in sorted(cs) if cs[k] != old_cs.get(k)]
    rows = {}
    for k in changed:
        rows.setdefault((source_text(en, k), cs[k]), k)
    lines = [
        f"Aktualizace na Orcu {tag[1:]}, balíček {version}.", "",
        f"- Nové nebo změněné záznamy: {len(changed)}, odebrané: {sum(k not in cs for k in old_cs)}",
        f"- Překládal model: {model or 'neuvedeno'}",
        "- `check_batch`, `assemble` a `lint` prošly; `orca plugin validate` a kontrola v Orce zbývají.",
    ]
    if dropped:
        lines.append("- Zrušené overrides, změnil se zdroj: " + ", ".join(f"`{k}`" for k in dropped))
    lines += ["", "## Lint", "", "```", lint.stdout.strip(), "```", "", "## Překlady", "", "| Angličtina | Čeština | Klíč |", "|---|---|---|"]
    # GitHub omezuje popis PR na 65 536 znaků.
    size = sum(map(len, lines))
    for n, ((source, target), key) in enumerate(rows.items()):
        row = f"| {cell(source)} | {cell(target)} | `{key}` |"
        size += len(row) + 1
        if size > 60000:
            lines += ["", f"… a dalších {len(rows) - n}, viz diff `locales/cs.json`."]
            break
        lines.append(row)
    with open(os.path.join(WORK, "pr.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(f"hotovo: balíček {version} pro Orcu {tag}, přehled ve work/pr.md")


def option(args, name):
    if name not in args:
        return None
    i = args.index(name)
    if i + 1 >= len(args):
        sys.exit(__doc__)
    value = args[i + 1]
    del args[i:i + 2]
    return value


if __name__ == "__main__":
    args = sys.argv[1:]
    source, model = option(args, "--source"), option(args, "--model")
    if args[:1] == ["prepare"] and len(args) <= 2:
        prepare(args[1] if len(args) == 2 else None, source)
    elif args == ["finish"]:
        finish(model)
    else:
        sys.exit(__doc__)
