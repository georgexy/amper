"""Sănătatea celulelor: urmărește fiecare celulă și anunță o dată pe săptămână dacă una rămâne mereu în urmă sau o ia
mereu înainte (semnul timpuriu al unei celule care se degradează).

La LiFePO4 diferențele dintre celule se văd doar la capete: în zona de mijloc (~3,25–3,35 V) curba e plată și toate
celulele arată la fel, oricât de diferite ar fi. De aceea se salvează doar momentele care spun ceva:
  - „chg”: final de încărcare (se încarcă și o celulă a trecut de KNEE_HI): cine o ia înainte = capacitate mai mică;
  - „dis”: descărcare adâncă (o celulă sub KNEE_LO): cine rămâne în urmă = cea mai slabă;
  - „ir”: curentul modulului variază (≥ IR_RANGE_A într-o fereastră de IR_WINDOW s): rezistența fiecărei celule =
    panta dreptei tensiune–curent, din toate citirile ferestrei (regresie), în mΩ, cu tot cu legăturile — utilă la
    comparat celulele între ele, nu ca valoare absolută.
Un „episod” chg/dis (condiția ținută, cu pauze sub EPISODE_GAP) dă un singur rând: media abaterilor din cele
EPISODE_TOP citiri cele mai extreme (nu una singură — o citire Bluetooth are zgomot). Cât se poate, se folosesc
citirile fără echilibrare: echilibrorul trage în jos tocmai celulele care o iau înainte.
Rândurile se țin în tabela `cell_events` (abaterile față de media modulului, în mV, sau rezistențele, în mΩ), cu
`meta` = câte citiri, echilibrare, calitatea regresiei.
"""
from __future__ import annotations

import json
import logging
import statistics
import time

log = logging.getLogger("amper.cell_health")

# Praguri pe chimie (V pe celulă). Amper nu află chimia de la BMS; `chemistry` din config o poate spune, altfel LiFePO4.
#   knee_hi / knee_lo = de unde celulele se despart (încărcare / descărcare);
#   dis_mark = punctul fix al curbei la descărcare: abaterile se iau când celula minimă trece prima dată de el;
#   deficit_v = pragul pentru deficitul în Ah (celula slabă îl trece → mediana celulelor îl trece).
CHEMS = {"lifepo4": dict(knee_hi=3.40, knee_lo=3.10, dis_mark=3.05, deficit_v=3.00)}
CHEM_ALIASES = {"lfp": "lifepo4"}
KNEE_HI = CHEMS["lifepo4"]["knee_hi"]
KNEE_LO = CHEMS["lifepo4"]["knee_lo"]
CHG_MIN_A = 1.0         # A — „se încarcă”
EPISODE_GAP = 3600      # s — pauză după care începe un episod nou
EPISODE_TOP = 5         # citirile cele mai extreme dintr-un episod „chg”, mediate
RUN = 3                 # un episod pornește doar după atâtea citiri la rând (ale aceluiași modul) cu condiția ținută
MIN_N = 3               # episoadele cu mai puține citiri nu se salvează și nu intră în analiză
SPIKE_V = 0.050         # V — saltul unei celule față de citirea dinainte ȘI de după = citire izolată
SPIKE_FLAT_A = 2.0      # A — … dacă între timp curentul modulului a rămas aproape același
MARK_BEFORE = 2         # citirile din jurul punctului fix: 2 înainte, cea de la trecere și 2 după
MARK_AFTER = 2
AH_GAP = 300            # s — peste atâta între două citiri, curentul nu se integrează (nu se știe ce a fost)
IR_WINDOW = 120         # s — fereastra pentru regresia tensiune–curent
IR_RANGE_A = 10.0       # A — cât trebuie să varieze curentul modulului în fereastră
IR_MIN_SAMPLES = 6      # citiri complete în fereastră
IR_MIN_R2 = 0.8         # calitatea minimă a dreptei (mediana pe celule)
IR_EVERY = 300          # s — cel mult o măsurătoare de rezistență la 5 min, pe modul
WINDOW_DAYS = 28        # analiza: ultimele 4 săptămâni
TREND_WEEKS = 8
MIN_EVENTS = 3          # sub atât, metrica nu contează (date insuficiente); și zilele diferite cerute pentru „roșu”
SURE_EVENTS = 8         # de la atâtea momente, o abatere clară e „sigură”
KEEP_DAYS = 120
WEEK = 7 * 86400
# scorul la descărcare: deficitul în Ah (% din capacitate) sau, fără el, abaterea la punctul fix (mV)
DEFICIT_OK = 5.0        # % — sub atât, normal
DEFICIT_RED = 10.0      # % — peste atât, de urmărit (roșu)
DEFICIT_RISE = 0.5      # puncte — „în creștere de la o descărcare la alta” (ultimele MIN_EVENTS, fiecare cu atât mai mare)
DIS_MV_OK = 60.0        # mV la punctul fix — sub atât, normal
DIS_MV_RED = 150.0      # mV la punctul fix — peste atât, roșu
NOTIFY_CELLS = 3        # notificarea săptămânală numește cel mult atâtea celule


def chem(name=None) -> dict:
    """Pragurile chimiei modulului (`chemistry` din config); necunoscută sau lipsă → LiFePO4."""
    k = str(name or "").strip().lower().replace(" ", "").replace("-", "")
    return CHEMS.get(CHEM_ALIASES.get(k, k), CHEMS["lifepo4"])


def fit(xs: list[float], ys: list[float]) -> tuple[float, float]:
    """Dreapta celor mai mici pătrate: (panta, r²)."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    syy = sum((y - my) ** 2 for y in ys)
    slope = sxy / sxx if sxx else 0.0
    r2 = sxy * sxy / (sxx * syy) if sxx and syy else 0.0
    return slope, r2


def despike(prev: dict | None, cur: dict, nxt: dict | None) -> list[float]:
    """Celulele citirii `cur`, fără salturile izolate: o celulă care sare cu > SPIKE_V față de citirea dinainte ȘI de
    după (în același sens), cu curentul modulului aproape același, primește media celor două citiri vecine (saltul e
    ignorat). „Dinainte / după” = citirile consecutive ale aceluiași modul, oricât de rar vin."""
    cells = list(cur["cells"])
    if not prev or not nxt or len(prev["cells"]) != len(cells) or len(nxt["cells"]) != len(cells):
        return cells
    amps = (prev["cur"], cur["cur"], nxt["cur"])
    if max(amps) - min(amps) >= SPIKE_FLAT_A:
        return cells
    for i, v in enumerate(cells):
        a, c = prev["cells"][i], nxt["cells"][i]
        d1, d2 = v - a, v - c
        if abs(d1) > SPIKE_V and abs(d2) > SPIKE_V and d1 * d2 > 0:
            cells[i] = (a + c) / 2
    return cells


class Tracker:
    """Primește citirile modulelor (din Engine) și salvează momentele utile.

    Fiecare citire se folosește cu o citire întârziere: abia când vine următoarea se poate spune dacă o celulă a sărit
    izolat (`despike`). Un episod chg/dis pornește doar după RUN citiri la rând cu condiția ținută."""

    def __init__(self, db):
        self.db = db
        self.episode: dict[tuple[str, str], dict] = {}     # (device, kind) → starea episodului
        self.run: dict[tuple[str, str], list[dict]] = {}   # (device, kind) → citirile la rând cu condiția ținută
        self.hold: dict[str, dict] = {}                     # device → citirea care își așteaptă vecina de după
        self.prev: dict[str, dict] = {}                     # device → citirea dinaintea ei (brută)
        self.buf: dict[str, list[tuple[float, float, list[float]]]] = {}   # device → [(ts, curent, celule)]
        self.last_ir: dict[str, float] = {}

    def observe(self, device: str, r, now: float | None = None, chemistry: str | None = None) -> None:
        cells = list(r.cells or [])
        if len(cells) < 4 or (r.raw or {}).get("cells_age") is not None:
            return                                   # celule lipsă sau vechi: nu se folosesc
        now = now or r.ts or time.time()
        x = dict(ts=now, cur=r.current or 0.0, cells=cells, bal=bool(getattr(r, "balancing", None)),
                 cap=getattr(r, "capacity_ah", None), p=chem(chemistry))
        self._ir(device, now, x["cur"], cells)
        held = self.hold.get(device)
        if held and (len(held["cells"]) != len(cells) or now <= held["ts"]):
            self._use(device, held, None)            # alt număr de celule / ceasul a sărit: fără vecina de după
            self.prev.pop(device, None)
            held = None
        if held:
            self._use(device, held, x)
        self.hold[device] = x

    def _use(self, device: str, x: dict, nxt: dict | None) -> None:
        prev = self.prev.get(device)
        self.prev[device] = x
        cells = despike(prev, x, nxt)
        avg = sum(cells) / len(cells)
        y = dict(x, cells=cells, dev=[round((v - avg) * 1000, 1) for v in cells], lo=min(cells), hi=max(cells))
        p = x["p"]
        self._step(device, "chg", y, y["cur"] > CHG_MIN_A and y["hi"] >= p["knee_hi"])
        self._step(device, "dis", y, y["lo"] <= p["knee_lo"] and y["cur"] <= CHG_MIN_A)

    def _step(self, device: str, kind: str, y: dict, ok: bool) -> None:
        key = (device, kind)
        ep = self.episode.get(key)
        if ep and (y["ts"] - ep["last"] > EPISODE_GAP or ep["ncell"] != len(y["dev"])
                   or (ep.get("ended") and ok)):
            self._close(key)                         # pauză lungă / alt modul / o descărcare nouă după încărcare
            ep = None
            self.run.pop(key, None)                  # șirul nou începe de acum
        run = self.run.setdefault(key, [])
        if ok:
            run.append(y)
        else:
            run.clear()
        if kind == "dis" and ep:                     # descărcarea deja pornită: fiecare citire contează pentru Ah
            del run[:-RUN]
            if ok:
                ep["last"] = y["ts"]
            self._dis_track(ep, y)
            self._dis_save(device, ep)
            return
        if len(run) < RUN:
            return
        new = run[:] if len(run) == RUN else [y]     # episodul primește tot șirul, apoi câte o citire
        del run[:-RUN]
        if ep is None:
            ep = self.episode[key] = {"id": None, "last": y["ts"], "ncell": len(y["dev"]), "top": [], "pre": [],
                                      "mark": [], "at": None, "after": None, "ah": 0.0, "t": None, "c": None,
                                      "weak": None, "ah_weak": None, "deficit": None, "final": False,
                                      "ended": False, "cap": None, "saved": None}
        for z in new:
            ep["last"] = z["ts"]
            if kind == "chg":
                self._chg(device, ep, z)
            else:
                self._dis_track(ep, z)
        if kind == "dis":
            self._dis_save(device, ep)

    def _close(self, key: tuple[str, str]) -> None:
        ep = self.episode.pop(key, None)
        if ep and key[1] == "dis" and not ep["ended"]:
            ep["ended"] = True
            self._dis_save(key[0], ep)

    def _chg(self, device: str, ep: dict, z: dict) -> None:
        """Final de încărcare: media abaterilor din cele EPISODE_TOP citiri cele mai extreme (fără echilibrare, cât se
        poate: echilibrorul trage în jos tocmai celulele care o iau înainte)."""
        item = (z["hi"], z["dev"], z["bal"])
        top = ep["top"]
        top.append(item)
        clean = [t for t in top if not t[2]]
        keep = sorted(clean if len(clean) >= EPISODE_TOP else top, key=lambda t: -t[0])[:EPISODE_TOP]
        ep["top"] = keep
        if len(keep) < MIN_N or (item not in keep and ep["id"] is not None):
            return                                   # prea puține citiri / citirea nu schimbă media
        mean = [round(statistics.fmean(t[1][i] for t in keep), 1) for i in range(len(z["dev"]))]
        meta = json.dumps({"n": len(keep), "bal": sum(1 for t in keep if t[2])})
        if ep["id"] is None:
            ep["id"] = self.db.add_cell_event(int(z["ts"]), device, "chg", json.dumps(mean), meta)
        else:
            self.db.update_cell_event(ep["id"], int(z["ts"]), json.dumps(mean), meta)

    def _dis_track(self, ep: dict, z: dict) -> None:
        """Descărcarea: abaterile la punctul fix (celula minimă trece prima dată de `dis_mark`) și deficitul în Ah al
        celei mai slabe celule = Ah ieșiți din modul (curentul raportat de BMS) între trecerea ei de `deficit_v` și
        trecerea medianei celulelor; dacă descărcarea se oprește înainte, valoarea e doar o limită de jos."""
        if ep["ended"]:
            return
        p = z["p"]
        if z["cur"] > CHG_MIN_A:                     # se încarcă din nou: descărcarea s-a terminat
            ep["ended"] = True
            return
        if ep["t"] is not None and 0 < z["ts"] - ep["t"] <= AH_GAP:
            ep["ah"] += -(z["cur"] + ep["c"]) / 2 * (z["ts"] - ep["t"]) / 3600     # + = Ah ieșiți
        ep["t"], ep["c"] = z["ts"], z["cur"]
        if z.get("cap"):
            ep["cap"] = z["cap"]                     # capacitatea modulului, cum o raportează driverul
        if ep["after"] is None:                      # înainte de punctul fix
            if z["lo"] <= p["dis_mark"]:
                ep["mark"] = ep["pre"][-MARK_BEFORE:] + [z["dev"]]
                ep["at"], ep["after"] = p["dis_mark"], 0
            else:
                ep["pre"] = (ep["pre"] + [z["dev"]])[-MARK_BEFORE:]
        elif ep["after"] < MARK_AFTER:
            ep["mark"].append(z["dev"])
            ep["after"] += 1
        if ep["final"]:
            return
        if ep["weak"] is None and z["lo"] <= p["deficit_v"]:
            ep["weak"] = z["dev"].index(min(z["dev"]))
            ep["ah_weak"], ep["dv"] = ep["ah"], p["deficit_v"]
        if ep["weak"] is not None:
            ep["deficit"] = max(0.0, ep["ah"] - ep["ah_weak"])
            if statistics.median(z["cells"]) <= p["deficit_v"]:
                ep["final"] = True

    def _dis_save(self, device: str, ep: dict) -> None:
        mark = ep["mark"]
        if len(mark) < MIN_N:
            return                                   # punctul fix neatins sau prea puține citiri în jurul lui
        vals = json.dumps([round(statistics.fmean(m[i] for m in mark), 1) for i in range(len(mark[0]))])
        meta = {"n": len(mark), "at": ep["at"]}
        if ep["weak"] is not None:
            d = round(ep["deficit"] or 0.0, 2)
            meta.update(weak=ep["weak"], ah=d, lower=not ep["final"], dv=ep["dv"],
                        pct=round(d / ep["cap"] * 100, 1) if ep["cap"] else None)
        if ep["saved"]:
            old_vals, old = ep["saved"]
            if old_vals == vals and old == meta:
                return
            if (old_vals == vals and old.get("lower") == meta.get("lower") and not ep["ended"]
                    and abs((meta.get("ah") or 0) - (old.get("ah") or 0)) < 0.05):
                return                               # deficitul abia s-a mișcat: nu scrie pe card la fiecare citire
        ep["saved"] = (vals, meta)
        ts = int(ep["t"] or time.time())
        if ep["id"] is None:
            ep["id"] = self.db.add_cell_event(ts, device, "dis", vals, json.dumps(meta))
        else:
            self.db.update_cell_event(ep["id"], ts, vals, json.dumps(meta))

    def _ir(self, device: str, now: float, cur: float, cells: list[float]) -> None:
        buf = self.buf.setdefault(device, [])
        if buf and (len(buf[-1][2]) != len(cells) or now <= buf[-1][0]):    # alt număr de celule / ceasul a sărit
            buf.clear()
        buf.append((now, cur, cells))
        while buf and now - buf[0][0] > IR_WINDOW:
            buf.pop(0)
        if len(buf) < IR_MIN_SAMPLES or now - self.last_ir.get(device, 0) < IR_EVERY:
            return
        cs = [b[1] for b in buf]
        if max(cs) - min(cs) < IR_RANGE_A:
            return
        fits = [fit(cs, [b[2][i] for b in buf]) for i in range(len(cells))]
        r2 = statistics.median(f[1] for f in fits)
        ir = [round(f[0] * 1000, 3) for f in fits]           # V/A → mΩ; + = rezistență (+ curent = încărcare)
        if r2 < IR_MIN_R2 or not all(x > 0 for x in ir):
            return
        meta = json.dumps({"n": len(buf), "di": round(max(cs) - min(cs), 1), "r2": round(r2, 3)})
        self.db.add_cell_event(int(now), device, "ir", json.dumps(ir), meta)
        self.last_ir[device] = now
        buf.clear()


def reset(db, tracker=None) -> None:
    """„Resetează sănătatea celulelor” (Pi mutat la altă instalație): toate momentele salvate se șterg."""
    db.purge_cell_events(2 ** 62)
    if tracker is not None:
        tracker.episode.clear()
        tracker.run.clear()
        tracker.hold.clear()
        tracker.prev.clear()
        tracker.buf.clear()
        tracker.last_ir.clear()


# ---------------- analiza ----------------
def _num(v: float, d: int = 0) -> str:
    return f"{v:.{d}f}".replace(".", ",")


def _de(n: int) -> str:
    """„28 de descărcări”, dar „10 descărcări” (româna cere „de” de la 20 în sus, mai puțin la 101–119 etc.)."""
    return f"{n} de" if n >= 20 and not 1 <= n % 100 <= 19 else str(n)


def _day(t: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(t))


def _usable(kind: str, meta: dict) -> bool:
    """Episoadele cu mai puțin de MIN_N citiri (o citire izolată) nu contează; nici descărcările salvate înainte de
    1.1.1-beta.2 (extremele, nu punctul fix: exagerau abaterile la o descărcare completă)."""
    if kind == "ir":
        return True
    if "n" in meta and meta["n"] < MIN_N:
        return False
    return kind != "dis" or bool(meta.get("at"))


def analyze(db, names: dict[str, str], now: float | None = None) -> dict:
    """Pe fiecare celulă: abaterea mediană la final de încărcare și la punctul fix al descărcării (mV), deficitul în Ah
    al celei mai slabe, de câte ori a fost cea mai sus / cea mai jos, rezistența față de celelalte (%), scorul 0–100 și
    evoluția pe săptămâni. Celulele cu scor sub 90, cele mai slabe primele, în `cells`; restul numărate în `ok_count`."""
    now = now or time.time()
    since = now - TREND_WEEKS * WEEK
    rows = db.cell_events(int(since))
    by: dict[str, dict[str, list]] = {}
    balanced: set[tuple] = set()                      # episoadele măsurate doar cu echilibrarea pornită
    for r in rows:
        v = json.loads(r["vals"])
        meta = json.loads(r["meta"]) if r.get("meta") else {}
        if not _usable(r["kind"], meta):
            continue
        if meta.get("bal") and meta.get("bal") == meta.get("n"):
            balanced.add((r["device"], r["kind"], r["ts"]))
        by.setdefault(r["device"], {}).setdefault(r["kind"], []).append((r["ts"], v, meta))
    out, ok_scores, totals = [], [], {"chg": 0, "dis": 0, "ir": 0}
    win = now - WINDOW_DAYS * 86400
    for dev, kinds in by.items():
        n = max((len(v) for evs in kinds.values() for _, v, _m in evs), default=0)
        recent = {}
        for k, evs in kinds.items():
            got = [e for e in evs if e[0] >= win and len(e[1]) == n]
            clean = [e for e in got if (dev, k, e[0]) not in balanced]
            # fără echilibrare, dacă sunt destule momente; altfel toate (echilibrarea micșorează abaterile)
            recent[k] = clean if len(clean) >= MIN_EVENTS else got
        for k in totals:
            totals[k] += len(recent.get(k, []))
        chg = [v for _, v, _m in recent.get("chg", [])]
        dis_ev = recent.get("dis", [])
        dis = [v for _, v, _m in dis_ev]
        ir = [v for _, v, _m in recent.get("ir", [])]
        dis_days = len({_day(t) for t, _v, _m in dis_ev})
        defs = [(t, m) for t, _v, m in dis_ev if m.get("weak") is not None and m.get("pct") is not None]
        # deficitul celei mai slabe, măsurat până la capăt, mărginește deficitul celorlalte celule ale modulului
        bound = max((m["pct"] for _, m in defs if not m.get("lower")), default=None)
        # rezistența relativă pe fiecare măsurătoare (față de mediana modulului atunci), apoi mediana lor
        ir_rel = [[x / statistics.median(e) * 100 - 100 for x in e] for e in ir if statistics.median(e) > 0]
        for i in range(n):
            c = dict(device=dev, name=names.get(dev, dev), cell=i + 1, chg=None, dis=None, chg_top=None,
                     dis_low=None, ir_rel=None, dis_at=None, dis_days=dis_days, deficit=None, deficit_ah=None,
                     deficit_v=None, deficit_n=0, deficit_days=0, deficit_lower=False, deficit_rising=None,
                     deficit_bound=bound)
            conf = {}
            if len(chg) >= MIN_EVENTS:
                c["chg"] = statistics.median(e[i] for e in chg)
                c["chg_top"] = [sum(1 for e in chg if e[i] == max(e)), len(chg)]
                conf["chg"] = confidence([e[i] for e in chg], 5)
            if len(dis) >= MIN_EVENTS:
                c["dis"] = statistics.median(e[i] for e in dis)
                c["dis_low"] = [sum(1 for e in dis if e[i] == min(e)), len(dis)]
                c["dis_at"] = dis_ev[-1][2].get("at")
                conf["dis"] = confidence([e[i] for e in dis], DIS_MV_OK)
            if len(ir_rel) >= MIN_EVENTS:
                c["ir_rel"] = round(statistics.median(e[i] for e in ir_rel))
                conf["ir"] = confidence([e[i] for e in ir_rel], 5)
            mine = [(t, m) for t, m in defs if m["weak"] == i] if len(dis) >= MIN_EVENTS else []
            if mine:
                pcts = [m["pct"] for _, m in mine]
                c.update(deficit=statistics.median(pcts), deficit_ah=statistics.median(m["ah"] for _, m in mine),
                         deficit_v=mine[-1][1].get("dv"), deficit_n=len(mine),
                         deficit_days=len({_day(t) for t, _ in mine}),
                         deficit_lower=any(m.get("lower") for _, m in mine), deficit_rising=rising(mine))
                conf["dis"] = confidence(pcts, DEFICIT_OK)
            c["score"] = score(c)
            # încrederea = a măsurătorii care scade cel mai mult scorul
            pens = {"chg": max(0.0, abs(c["chg"] or 0) - 5) * 0.6, "dis": dis_penalty(c),
                    "ir": max(0.0, (c["ir_rel"] or 0) - 5) * 0.4}
            main = max((k for k in conf), key=lambda k: pens[k], default=None)
            c["confidence"] = conf.get(main, "low") if main else "low"
            c["level"] = 2 if c["score"] < 70 else 1 if c["score"] < 90 else 0
            c["trend"] = trend(kinds, i, n, now)
            if c["level"]:
                out.append(c)
            elif c["chg"] is not None or c["dis"] is not None or c["ir_rel"] is not None:
                ok_scores.append(c["score"])
    out.sort(key=lambda c: c["score"])
    for c in out:
        c["text"] = describe(c)
    return dict(cells=out, ok_count=len(ok_scores), ok_range=[min(ok_scores), max(ok_scores)] if ok_scores else None,
                events=totals, window_days=WINDOW_DAYS, ts=int(now),
                enough=totals["chg"] >= MIN_EVENTS or totals["dis"] >= MIN_EVENTS)


def rising(mine: list[tuple[float, dict]]) -> list[float] | None:
    """Deficitul „în creștere de la o descărcare la alta”: ultimele MIN_EVENTS descărcări (în zile diferite), fiecare cu
    cel puțin DEFICIT_RISE puncte peste cea dinainte, iar ultima peste DEFICIT_OK → valorile, altfel None."""
    per_day: dict[str, float] = {}
    for t, m in sorted(mine, key=lambda x: x[0]):
        per_day[_day(t)] = m["pct"]                   # ultima descărcare din fiecare zi
    last = list(per_day.values())[-MIN_EVENTS:]
    if len(last) < MIN_EVENTS or last[-1] < DEFICIT_OK:
        return None
    return last if all(b - a >= DEFICIT_RISE for a, b in zip(last, last[1:])) else None


def confidence(vals: list[float], floor: float) -> str:
    """Cât de sigură e abaterea: „high” = multe momente și abaterea mult peste împrăștierea lor, „medium” = clară
    dar cu puține momente sau împrăștiată, „low” = se poate datora zgomotului. `floor` = abaterea sub care nu contează."""
    n = len(vals)
    med = statistics.median(vals)
    if abs(med) <= floor:
        return "high" if n >= SURE_EVENTS else "medium"      # „în regulă” e și el un rezultat
    mad = statistics.median(abs(v - med) for v in vals) * 1.4826
    se = mad / n ** 0.5 if mad else 0.0
    if n >= SURE_EVENTS and (abs(med) - floor) >= 3 * se:
        return "high"
    if (abs(med) - floor) >= 1.5 * se:
        return "medium"
    return "low"


def _band(x: float, ok: float, red: float, slope: float) -> float:
    """Penalizarea pe benzi: sub `ok` nimic, între `ok` și `red` 11–30 (scor 89–70, „de urmărit”), peste `red` ≥ 31."""
    if x < ok:
        return 0.0
    if x <= red:
        return 11 + (x - ok) / (red - ok) * 19
    return 31 + (x - red) * slope


def dis_penalty(c: dict) -> float:
    """Descărcarea: după deficitul în Ah (% din capacitate) dacă e măsurat (dacă e doar o limită de jos, și după abaterea
    la punctul fix), altfel după abaterea la punctul fix (mV).
    Roșu doar cu cel puțin MIN_EVENTS descărcări în zile diferite: una singură, oricât de adâncă, nu ajunge."""
    if c.get("deficit") is not None:
        pen = _band(c["deficit"], DEFICIT_OK, DEFICIT_RED, 3.0)
        if c.get("deficit_rising"):
            pen = max(pen, 31.0)
        if c.get("deficit_lower") and c.get("dis") is not None:
            # protecția a oprit descărcarea înainte ca celelalte să ajungă la prag: deficitul e doar o limită de jos
            # (la o celulă foarte slabă, aproape zero), deci contează și abaterea la punctul fix
            pen = max(pen, _band(abs(c["dis"]), DIS_MV_OK, DIS_MV_RED, 0.2))
        days = c.get("deficit_days") or 0
    elif c.get("dis") is not None:
        b = c.get("deficit_bound")
        if b is not None and b < DEFICIT_OK:
            return 0.0                                # rămâne în urma celei mai slabe, care e și ea în regulă
        pen = _band(abs(c["dis"]), DIS_MV_OK, DIS_MV_RED, 0.2)
        days = c.get("dis_days") or 0
    else:
        return 0.0
    return pen if days >= MIN_EVENTS else min(pen, 30.0)


def score(c: dict) -> int:
    """100 = la fel ca celelalte. Abaterea la încărcare (mV, peste 5 mV), descărcarea (`dis_penalty`) și rezistența
    mai mare (%, peste 5%) scad scorul."""
    pen = max(max(0.0, abs(c["chg"] or 0) - 5) * 0.6, dis_penalty(c)) + max(0.0, (c["ir_rel"] or 0) - 5) * 0.4
    if c["chg_top"] and c["chg_top"][1] >= MIN_EVENTS and c["chg_top"][0] / c["chg_top"][1] >= 0.7 \
            and abs(c["chg"] or 0) >= 10:
        pen += 5                                      # mereu aceeași celulă la capăt: semn mai sigur
    days = c.get("deficit_days") if c.get("deficit") is not None else c.get("dis_days")
    if c["dis_low"] and c["dis_low"][1] >= MIN_EVENTS and c["dis_low"][0] / c["dis_low"][1] >= 0.7 \
            and dis_penalty(c) > 0 and (days or 0) >= MIN_EVENTS:
        pen += 5                                      # (la descărcare doar din zile diferite: una adâncă nu ajunge)
    return max(0, min(100, round(100 - pen)))


def trend(kinds: dict, i: int, n: int, now: float) -> list[float | None]:
    """Abaterea (mV, în valoare absolută) a celulei în fiecare din ultimele TREND_WEEKS săptămâni."""
    out = []
    for w in range(TREND_WEEKS, 0, -1):
        lo, hi = now - w * WEEK, now - (w - 1) * WEEK
        vals = [abs(v[i]) for k in ("chg", "dis") for t, v, _m in kinds.get(k, []) if lo <= t < hi and len(v) == n]
        out.append(round(statistics.median(vals), 1) if vals else None)
    return out


def describe(c: dict) -> str:
    """„Daly 2 · celula 7 rămâne în urmă: a ajuns la 3,00 V cu 9,8 Ah (9,3 % din capacitate) înaintea celorlalte;
    cea mai jos la 9 din ultimele 10 descărcări, cu 96 mV sub medie la 3,05 V…”"""
    parts = []
    behind = (c["dis"] or 0) <= -abs(c["chg"] or 0) or c.get("deficit") is not None
    if c.get("deficit") is not None:
        least = "cel puțin " if c.get("deficit_lower") else ""
        at = f"la {_num(c['deficit_v'], 2)} V " if c.get("deficit_v") else ""
        parts.append(f"a ajuns {at}cu {least}{_num(c['deficit_ah'], 1)} Ah ({_num(c['deficit'], 1)} % din capacitate) "
                     "înaintea celorlalte")
        if c.get("deficit_rising"):
            parts.append("deficitul crește de la o descărcare la alta: "
                         + " → ".join(f"{_num(x, 1)} %" for x in c["deficit_rising"]))
    if c["dis"] is not None and c["dis"] < -5:
        low = c["dis_low"]
        at = f" la {_num(c['dis_at'], 2)} V" if c.get("dis_at") else ""
        parts.append((f"cea mai jos la {low[0]} din ultimele {_de(low[1])} descărcări, " if low and low[0] else "la descărcare ")
                     + f"cu {_num(-c['dis'])} mV sub medie{at}")
    if c["chg"] is not None and c["chg"] > 5:
        top = c["chg_top"]
        parts.append((f"cea mai sus la {top[0]} din ultimele {_de(top[1])} încărcări complete, " if top and top[0]
                      else "la final de încărcare ") + f"cu {_num(c['chg'])} mV peste medie")
    tr = [x for x in c["trend"] if x is not None]
    if len(tr) >= 4 and tr[-1] - tr[0] >= 10:
        parts.append(f"diferența a crescut de la {_num(tr[0])} la {_num(tr[-1])} mV")
    if c["ir_rel"] is not None and c["ir_rel"] >= 15:
        parts.append(f"rezistența internă e cu {c['ir_rel']}% mai mare decât a celorlalte")
    what = "rămâne în urmă" if behind else "o ia înainte" if (c["chg"] or 0) > 5 else "se abate de la celelalte"
    return f"{c['name']} · celula {c['cell']} {what}" + (": " + "; ".join(parts) if parts else "") + "."


# ---------------- notificarea săptămânală ----------------
META = "cell_health_last"


def weekly_due(db, now: float | None = None) -> bool:
    """O dată pe săptămână, luni după ora 9 (ora Pi-ului)."""
    now = now or time.time()
    last = float(db.get_meta(META) or 0)
    t = time.localtime(now)
    return now - last >= 6 * 86400 and t.tm_wday == 0 and t.tm_hour >= 9


def weekly(db, notifier, names: dict[str, str], now: float | None = None) -> dict:
    """Analiza săptămânală: notifică doar dacă o celulă e de urmărit, sau ușor diferită dar mereu aceeași la capăt."""
    now = now or time.time()
    res = analyze(db, names, now)
    db.set_meta(META, str(int(now)))
    db.purge_cell_events(int(now - KEEP_DAYS * 86400))
    worth = [c for c in res["cells"] if c.get("confidence") != "low" and (c["level"] == 2 or any(
        h and h[1] >= MIN_EVENTS and h[0] / h[1] >= 0.7 for h in (c["chg_top"], c["dis_low"])))]
    if worth:
        # cel mult NOTIFY_CELLS celule numite, cele mai slabe primele; restul doar în aplicație
        icon = "🔴" if worth[0]["level"] == 2 else "🟠"
        from . import i18n                            # fiecare celulă tradusă separat: fraza întreagă n-are cheie
        text = " ".join(i18n.tr(c["text"]) for c in worth[:NOTIFY_CELLS])
        more = " " + i18n.tr("Celelalte, în aplicație.") if len(worth) > NOTIFY_CELLS else ""
        notifier.send(f"{icon} Sănătatea celulelor: {text}{more}", title="Amper: celule",
                      priority="default", url="/?v=cells")
        log.info("sănătatea celulelor: %d celule de urmărit", len(worth))
    return res
