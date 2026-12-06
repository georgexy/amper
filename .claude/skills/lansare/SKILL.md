---
name: lansare
description: Lansarea unei versiuni Amper (beta, stabilă, urgentă) și a imaginii SD — PR, merge, workflow-urile release.yml și image.yml, verificarea în amper-releases și cu Updater.check. Folosește-l DOAR după ce utilizatorul spune explicit „publică” (sau „publică urgent”), ori când întreabă cum se face o lansare sau o imagine.
---

# Lansare Amper: versiune + imagine SD

## Reguli care nu se negociază
- **Nimic nu se publică (merge + lansare) până nu spune utilizatorul explicit „publică”.** Până atunci lucrul se adună
  pe ramura `claude/...`, iar CHANGELOG are secțiunea „## <ver> — în pregătire”.
- Întâi **beta** (`x.y.z-beta.N`, pre-release, o primește doar canalul beta). Stabila (`x.y.z`) = aceeași beta, după ce
  utilizatorul spune că merge pe Pi-ul lui și apoi „publică”.
- **Urgentă** (`urgent: true` în manifestul semnat → Pi-urile o instalează SINGURE în ≤ 6 h): doar la „publică urgent”,
  doar stabile testate pe beta. Dacă imediat după o urgentă vine altă versiune, marcheaz-o și pe ea urgentă.
- Ramura: `git branch --show-current` trebuie să fie `claude/...`. Push DOAR `git push origin HEAD:<ramura>`.
  În `main` intră cod numai prin PR + merge.
- Sesiunea NU poate crea release-uri sau împinge tag-uri (403). Totul merge prin `gh api` REST (porcelain-ul `gh pr`,
  `gh release` nu merge în cloud) și prin workflow-uri, care folosesc secretele repo-ului:
  `AMPER_SIGNING_KEY` (cheia privată Ed25519) și `RELEASES_TOKEN` (token fine-grained doar pentru
  georgexy/amper-releases, Contents: Read and write, fără expirare). Nu le citi, nu le cere, nu le scrie nicăieri.
- Fără ID-uri de model în commit-uri/PR-uri; fără date personale în fișierele urmărite (doar în LOCAL.md).

## Unde ajung lucrurile
| Ce | Unde |
|---|---|
| Sursa | georgexy/amper (devine privat) |
| Versiunile (tar.gz + manifest.json + .sig), imaginea SD | Releases în **georgexy/amper-releases** (public) |
| Site-ul | ramura `gh-pages` din amper-releases → https://georgexy.github.io/amper-releases/ |
| TRANZIȚIE | `release.yml` publică și în georgexy/amper (pentru Pi-urile pe 1.0.0). Se scoate după ce sursa e privată. |

## Pașii, după „publică”
Variabile: `R=georgexy/amper`, `B=claude/<ramura-de-lucru>`, `VER=<versiunea nouă>`.

1. **Pregătire pe ramură**
   - `amper/__init__.py`: `__version__ = "<VER>"` (beta: `x.y.z-beta.N`, următorul N liber; verifică ce există deja:
     `gh api repos/georgexy/amper-releases/releases --jq '.[].tag_name' | head`).
   - `CHANGELOG.md`: „## <VER> — în pregătire” → „## <VER> — <AAAA-LL-ZZ>”. La o stabilă: o secțiune nouă
     „## x.y.z — <data>” cu rezumatul pe înțelesul cunoscuților (ce e nou față de stabila anterioară), deasupra betelor.
     `python tools/release.py notes <VER>` trebuie să dea text (altfel workflow-ul pică).
   - CLAUDE.md: notează versiunea și data („publicată AAAA-LL-ZZ”).
   - Verifică local: `python -m pytest -q` (tot), apoi commit (cu trailerele cerute) și
     `git push origin HEAD:$B`.
2. **PR** (corpul într-un fișier din scratchpad; se termină cu linia „🤖 Generated with [Claude Code](…)” + linkul sesiunii):
   `gh api repos/$R/pulls -f title="Amper <VER>" -f head=$B -f base=main -F body=@<fișier> --jq '.number,.html_url'`
3. **Testele PR-ului**: `gh api repos/$R/commits/<sha-ul capului>/check-runs --jq '.check_runs[]|[.name,.status,.conclusion]|@tsv'`
   până sunt toate `completed success` (la PR-uri care ating instalarea rulează și „Imaginea SD” doar ca verificare,
   ~15–20 min). Dacă pică: repară pe ramură, nu face merge.
4. **Merge**: `gh api -X PUT repos/$R/pulls/<N>/merge -f merge_method=merge --jq '.sha'`
5. **Lansarea** (pe `main`):
   - normală: `gh api -X POST repos/$R/actions/workflows/release.yml/dispatches -f ref=main`
   - urgentă: același + `-F 'inputs[urgent]=true'`
   - urmărește: `gh api "repos/$R/actions/workflows/release.yml/runs?per_page=1" --jq '.workflow_runs[0]|[.id,.status,.conclusion]|@tsv'`
     (~2–3 min; workflow-ul verifică tokenul, versiunea nepublicată, rulează testele, construiește + semnează, publică).
6. **Imaginea SD** — DUPĂ ce release-ul e publicat (altfel pică: „Versiunea v<VER> nu e publicată încă”):
   `gh api -X POST repos/$R/actions/workflows/image.yml/dispatches -f ref=main`
   (rulează pe `ubuntu-24.04-arm`, ~20–30 min; adaugă `amper-<VER>.img.xz` + `.sha256` la release-ul din amper-releases).
   Se face la fiecare versiune (beta și stabilă): site-ul arată butonul de descărcare pentru ultima stabilă cu `.img.xz`
   și „Versiune de test” pentru o beta mai nouă.
7. **Verificare**
   - `gh api repos/georgexy/amper-releases/releases/tags/v<VER> --jq '{prerelease,assets:[.assets[].name]}'`
     → `amper-<VER>.tar.gz`, `manifest.json`, `manifest.json.sig` (+ imaginea după pasul 6); `prerelease` true doar la beta.
     În tranziție, la fel pentru `repos/georgexy/amper/releases/tags/v<VER>`.
   - Urgentă: `gh api repos/georgexy/amper-releases/releases/assets/<id manifest> -H 'Accept: application/octet-stream' | python3 -c 'import json,sys; print(json.load(sys.stdin).get("urgent"))'` → `True`.
   - Ce vede un Pi real: `python3 .claude/skills/lansare/scripts/verifica_update.py` (din rădăcina repo-ului) — rulează
     `Updater.check()` real, de pe o instalare falsă 1.0.0, pe canalele beta și stabil (și cu repo-ul vechi scris în config).
8. **Sincronizare** ramura de lucru cu main: `git fetch origin main && git merge --ff-only origin/main && git push origin HEAD:$B`.
9. **Spune-i utilizatorului**, pe scurt, în română: versiunea, ce conține, că e beta (Setări → Actualizări → canalul beta)
   sau stabilă (o primesc cunoscuții), linkul PR-ului, și când e gata imaginea.

## Imaginea SD — cum se face
- `tools/build-image.sh` (root): Raspberry Pi OS Lite 64-bit oficial → chroot → Tailscale din depozitul oficial →
  `deploy/install.sh --image` (fără autoconfig, `devices: []`, topic REPLACE-TOPIC, marcaj `/etc/amper/.firstboot`) →
  hostname `amper`, SSH oprit, `userconfig` mascat, fără utilizator de logare, țara WiFi (`COUNTRY`, implicit RO) →
  curățenie (machine-id, chei SSH, /var/lib/amper, /var/lib/tailscale goale) → verificări (`fail` oprește construirea) →
  `resize2fs -M` + sfdisk (PARTUUID păstrat) → `dist/amper-<ver>.img.xz` + `.sha256` (~640 MB).
- Unicul lucru generat la prima pornire: `deploy/firstboot.sh` (topic ntfy, chei SSH, machine-id); cheile VAPID,
  cookie.key și DB le face amper.
- Local (rar, doar pentru depanare): `sudo OUT=$PWD/dist WORK=/tmp/build bash tools/build-image.sh` — pe arm64 nativ,
  altfel cu qemu-user-static (binfmt); cere curl, xz, parted/sfdisk, e2fsprogs, losetup.
- La un PR care schimbă `tools/build-image.sh`, `deploy/install.sh`, `deploy/firstboot.sh`, `deploy/*.service` sau
  `image.yml`, workflow-ul doar construiește și verifică (Artifacts 3 zile), nu publică.
- NEVERIFICAT încă: runner-ul `ubuntu-24.04-arm` după ce georgexy/amper devine privat (urmărește prima rulare).

## Alte workflow-uri
- `site.yml`: la push pe `main` în `site/**` (sau Run workflow) → `gh-pages` din amper-releases.
- `copy-release.yml` (Run workflow, input tag): copiază o versiune deja publicată din georgexy/amper în amper-releases,
  fișierele neschimbate.
- `pro-code.yml`: cod Pro pentru un ID de Pi (nu ține de lansare).
- `tests.yml`: testele la push/PR.

## Când ceva pică
- „Lipsește secretul RELEASES_TOKEN” / 401: tokenul a expirat sau a fost revocat → utilizatorul face unul nou (doar
  amper-releases, Contents: Read and write) și îl pune în secretul `RELEASES_TOKEN` din georgexy/amper.
- „Versiunea v<VER> e deja publicată”: mărește `__version__` (nu șterge release-uri fără cererea utilizatorului).
- Testele din workflow pică: repară pe ramură → PR nou → merge → dispatch din nou.
- Imaginea pică: citește jurnalul (`gh api repos/$R/actions/jobs/<job>/logs`), de obicei o verificare `fail` din
  build-image.sh sau imaginea de bază nouă; release-ul rămâne valabil fără imagine, se reia doar image.yml.
