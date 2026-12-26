# Čeština pro Orcu

Komunitní jazykový balíček, který přeloží rozhraní [Orcy](https://onorca.dev) do češtiny. Balíček obsahuje jen data (`"execution": "data"`), nespouští žádný kód.

## Instalace z GitHubu

```bash
orca plugin install Rikopari/orca-czech
```

Nebo v Orce: **Settings → Plugins → Add plugin**, zvol instalaci z Gitu a zadej `Rikopari/orca-czech`. Orca nainstaluje nejnovější označenou verzi (tag `vX.Y.Z`). Balíček obsahuje jen překlady, takže se zapne bez schvalování. Pak v **Settings → Appearance → Language** vyber **čeština**.

## Instalace pro vývoj (ze složky)

1. Naklonuj repozitář na disk: `git clone https://github.com/Rikopari/orca-czech.git`.
2. V Orce otevři **Settings → Plugins → Development** (Vývoj).
3. Klikni na **Add path** a zadej cestu ke složce `orca-czech` (tu, ve které je `orca-plugin.json`).
4. Potvrď kontrolu pluginu a zapni ho.
5. V nastavení jazyka Orcy vyber **Čeština**.

Klíče, které v balíčku chybí, Orca zobrazí anglicky. Bezpečnostní dialogy (instalace pluginů, potvrzení mazání apod.) Orca záměrně vždy zobrazuje v originále. Tyto texty balíček obsahovat nesmí, takže zůstanou anglicky.

## Obsah

| Soubor | Popis |
|---|---|
| `orca-plugin.json` | Manifest pluginu |
| `locales/cs.json` | Český katalog (stejná struktura jako anglický katalog Orcy) |
| `STYLE.md` | Styl překladu a slovník pojmů – závazné pro další úpravy |
| `tools/` | Skripty pro přípravu, kontrolu a aktualizaci překladu |

## Kontrola

```bash
python3 -I -X utf8 tools/assemble.py
```

Skript složí přeložené dávky z `work/`, zapíše `locales/cs.json` a zkontroluje pravidla Orcy: zachování proměnných `{{…}}` a značek `<…>`, délkový limit (max(64, 4× angličtina)), žádné přidané řádky, žádné řídicí znaky ani chráněné klíče, velikost do 5 MB.

Ruční opravy jednotlivých klíčů patří do `tools/overrides.json` (hodnota `null` klíč vynechá). Po úpravě spusť `python3 -I -X utf8 tools/assemble.py --merge`.

```bash
python3 -I -X utf8 tools/lint.py            # --verbose vypíše všechna varování
```

Lint kontroluje hotový `locales/cs.json`. **Chyby** (blokují commit): pravidla Orcy, chráněné klíče, vykání, trojtečka jinak než v angličtině, neúplný plurál, záměna Remove/Delete („Odebrat“/„Smazat“), override neprojevený v `cs.json`. **Varování** (k ruční kontrole): klíče chráněné v nainstalované Orce, stejný překlad pro různé texty v jedné komponentě, předložka před názvem aplikace nebo služby („v {{app}}“), víceslovný text shodný s angličtinou.

Prověřená varování, která jsou v pořádku, jsou v `tools/lint-allow.json` a lint je už nehlásí. Po aktualizaci Orcy se tak ukážou jen nová. Když nová varování projdeš a jsou v pořádku, ulož je přes `python3 -I -X utf8 tools/lint.py --write-allow`.

### Git hook

Před každým commitem se spustí lint a `orca plugin validate`. Po naklonování ho zapni jednou příkazem:

```bash
git config core.hooksPath tools/hooks
```

### Ruční kontrola v Orce

Automaticky nejde poznat, jestli je text tlačítko, nebo stav („Otevřít“ × „Otevřený“), ani jestli se vejde. Po každé aktualizaci proto balíček načti (`orca plugin dev load .`), přepni Orcu do češtiny a projdi aspoň: hlavní okno a postranní panel, Úlohy (filtry), detail PR a issue, Automatizace, nastavení (Vzhled, Obecné, Agenti, Integrace), menu nové karty, prohlížeč a jeho menu, menu „…“ v průzkumníku a nativní menu aplikace. Hledej useknuté texty, slovesa na místě stavů a zbylou angličtinu mimo chráněné texty.

## Aktualizace po nové verzi Orcy

1. `python3 -I -X utf8 tools/release.py prepare`: stáhne podklady nejnovějšího vydání (nebo zadaného tagu, např. `prepare v1.4.319`), odebere zastaralé a nově chráněné překlady, znovu použije jednoznačné a do `work/batch-XX.json` uloží jen texty k překladu. Staré dávky přesune do `work/archiv-…`. Overrides, kterým se změnila angličtina, zruší a vypíše.
2. Přelož každou `work/batch-XX.json` do `work/out-XX-01.json` podle `STYLE.md` (formát popisuje `tools/check_batch.py`).
3. `python3 -I -X utf8 tools/release.py finish`: zkontroluje dávky, složí katalog, zvýší verzi, spustí lint a do `work/pr.md` napíše přehled překladů.
4. Ruční kontrola v Orce (viz výše), commit a tag `vX.Y.Z`. Orca instaluje podle tagu, bez něj se nová verze k uživatelům nedostane.

Texty z větve main jde překládat dopředu přes `tools/merge_en.py` a `prepare vX.Y.Z --source SLOŽKA`.

### Automaticky přes Hermes

`tools/hermes_job.py` je denní úloha pro agenta [Hermes](https://github.com/NousResearch/hermes-agent): `gate` zjistí nové vydání a připraví dávky (když není co překládat, model se nespustí), agent je přeloží a `publish` založí PR z větve `orca-update/…`. Další vydání doplní do stejného PR, dokud není sloučený.

`tools/publish_pr.py` pak PR zkontroluje a vydá: `find` hledá PR ke kontrole, `check` ověří pravidla (jen datové soubory, anglické podklady shodné s vydáním Orcy, verze o jedna vyšší, lint, validátor) a vypíše změněné překlady, agent je posoudí a buď opraví (`fix`), nechá člověku (`hold`), nebo vydá (`publish`: sloučení a tag). Skript běží vždy z `main`, kód z PR se nespouští.

Testy skriptů: `python3 -I -X utf8 tools/test_release.py` a `python3 -I -X utf8 tools/test_publish_pr.py`.

Ve Windows použij `python` místo `python3`.

## Zdroj překladu

Projekt navazuje na [tomasmarik-sys/orca-czech](https://github.com/tomasmarik-sys/orca-czech) od Tomáše Maříka (verze 0.1.2 pro Orcu 1.4.263): přebírá jeho překlad, styl i nástroje včetně historie repozitáře. Verze 0.2.0 doplňuje a aktualizuje texty pro Orcu 1.4.319.

Anglický katalog `tools/en.json` a seznam `tools/protected-copy-keys.json` odpovídají vydání Orcy `v1.4.323`. Nové překlady vznikly strojově podle `STYLE.md` a zatím neprošly úplnou lidskou revizí. Chyby hlas v [issues](https://github.com/Rikopari/orca-czech/issues).

## Licence

MIT
