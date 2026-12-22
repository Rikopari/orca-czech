"""Doplní chybějící klíče překladem, který už stejný anglický text jinde má.

Použití: python3 -I -X utf8 tools/reuse.py STARY_en.json STARY_cs.json
Spouští se po tools/update.py a před tools/prep.py. Použije se jen jednoznačný
překlad: pokud má stejná angličtina v katalogu víc českých podob, klíč zůstane
k ručnímu překladu, protože o správném tvaru rozhoduje kontext.
"""
import collections
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from catalog import PLURAL_RE, flatten, is_protected, load_json, unflatten  # noqa: E402

if len(sys.argv) != 3:
    sys.exit(__doc__)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CS_PATH = os.path.join(ROOT, "locales", "cs.json")
old_en, old_cs = flatten(load_json(sys.argv[1])), flatten(load_json(sys.argv[2]))
en, cs = flatten(load_json(os.path.join(ROOT, "tools", "en.json"))), flatten(load_json(CS_PATH))

memory = collections.defaultdict(set)
for source, target in ((old_en, old_cs), (en, cs)):
    for k, v in target.items():
        if k in source and not PLURAL_RE.search(k):
            memory[source[k]].add(v)

reused = ambiguous = 0
for k, v in en.items():
    if k in cs or is_protected(k) or PLURAL_RE.search(k):
        continue
    found = memory.get(v, ())
    if len(found) == 1:
        cs[k] = next(iter(found))
        reused += 1
    elif found:
        ambiguous += 1
with open(CS_PATH, "w", encoding="utf-8", newline="\n") as f:
    json.dump(unflatten(cs), f, ensure_ascii=False, indent=2)
    f.write("\n")
print(f"znovu použito {reused}, nejednoznačných {ambiguous}")
