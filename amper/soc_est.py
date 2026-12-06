"""SOC-ul calculat de Amper, pe fiecare modul (cerut 2026-11-22, după ce un Daly a coborât de la 99 % la 0 % fără
curent: celulele rămăseseră la 3,30 V, ca la celelalte module).

Două lucruri separate:
- `ah_out` = Ah ieșiți de la ultima încărcare completă (net: ce intră se scade). Se numără din curentul raportat de BMS
  la fiecare citire și NU depinde de capacitate. „Plin” = sfârșitul cozii încărcării, pe fiecare modul separat (cerut
  2026-12-02): cel puțin `FULL_HOLD_S` (10 min) fără întrerupere curentul netezit între −1 A și min(1 A, 5 % din
  capacitate) și tensiunea modulului ≥ tensiunea de încărcare a invertorului (bulk) − 0,4 V, sau, fără bulk cunoscut,
  media celulelor ≥ 3,40 V (`capacity.Tail`). Nu după celula maximă: la bulk-ul de 55,0 V ea trece de 3,44 V cu 20 A
  încă intrând (Seplos 77–92 % în BMS au primit 100 %); nici la 4 A: Seplos termină cu o coadă lentă sub 4 A.
  La plin, `ah_out` = 0.
- capacitatea (Ah): cea învățată de `capacity.learned` (descărcări adânci, testul de capacitate, comparația dintre
  module), altfel cea din BMS / config.

SOC Amper = 100 − ah_out / capacitate × 100. Jos se corectează după tensiune (cot / repaus sub 3,21 V, ca în
capacity.py). Până la prima încărcare completă (modul nou, Pi repornit fără stare salvată) e marcat
`anchored = False` și pornește (cerut 2026-12-06, după banca de 3 Daly cu SOC-ul BMS 0 / 38 / 56 % la aceeași
tensiune): (a) de la SOC-ul Amper al modulelor ancorate din aceeași bancă, dacă banca e aproape în repaus; (b) de la
SOC-ul BMS-ului, dacă e plauzibil (fără nepotrivire cu tensiunea și la cel mult 15 puncte de mediana SOC-ului BMS al
celorlalte module la aceeași tensiune); (c) de la mediana SOC-ului BMS al celorlalte module, sau din tensiune (benzi
largi). Sursa = `start_from` („module” / „bms” / „tensiune”). Modulele care apar în primele `START_WAIT` secunde
(pornirea serviciului) pot schimba punctul de plecare.

Constrângerea de paralel (`_bank`): modulele unei bănci în paralel stau la aceeași tensiune, deci în zona plată nu pot
avea SOC-uri foarte diferite. După `REST_BANK_S` (30 min) de repaus al băncii (|I| < 2 % C pe fiecare modul,
tensiunile modulelor la cel mult 0,05 V una de alta), cu celulele în zona plată (3,24–3,34 V), un modul NEancorat
mai departe de `BAND` (15 puncte) de mediana băncii e tras spre bandă cu jumătate din cât iese (o dată pe perioadă
de repaus; se schimbă `ah_out`, nu capacitatea). Modulele ancorate nu se mută; peste `DRIFT` (20 de puncte) se notează
(`drift`, posibilă derivă a senzorului de curent). Corecția de jos (sub 3,21 V) și „plinul” rămân cum sunt.

Verificarea BMS-ului (`mismatch`): SOC-ul din BMS se schimbă mult mai mult decât arată Ah-ii măsurați (fereastră de
2 ore), sau nu se potrivește cu tensiunea în repaus (≤ 5 % cu celulele ≥ 3,27 V; ≥ 97 % cu celulele ≤ 3,30 V).
"""
from __future__ import annotations

import json
import time

from statistics import median

from .capacity import KNEE_CELL, REST_C, REST_MAX, RULE, Tail, full_cfg, ocv_soc

TAIL_C = 0.05            # curent mic: sub 5 % din capacitate (verificarea SOC-ului din BMS la plin)
GAP_S = 120              # peste atât între citiri, curentul nu se mai adună (lipsă de date)
META = "soc_est"
SAVE_EVERY = 300
WINDOW_S = 2 * 3600      # fereastra în care se compară SOC-ul BMS-ului cu Ah-ii măsurați
HIST_EVERY = 300
COUNT_DIFF = 15          # puncte de SOC peste care BMS-ul „numără altfel” decât curentul
SHOW_DIFF = 8            # diferența BMS ↔ Amper de la care se afișează și cealaltă cifră
MISMATCH_KEEP = 6 * 3600
# punctul de plecare fără ancoră și constrângerea de paralel (cerute 2026-12-06)
START_WAIT = 120         # cât timp după prima citire poate schimba punctul de plecare un modul care apare abia acum
BANK_DV = 0.05           # V: modulele la cel mult atât una de alta = aceeași bancă, aceleași bare
NEAR_REST_C = 0.05       # „aproape în repaus” la plecare (ca REST_C)
REST_BANK_C = 0.02       # repausul băncii: |I| sub 2 % din capacitate pe fiecare modul
REST_BANK_S = 1800       # … ținut cel puțin 30 de minute
FLAT = (3.24, 3.34)      # zona plată (media celulelor): acolo tensiunea nu spune SOC-ul, dar e aceeași în bancă
BAND = 15                # puncte de SOC față de mediana băncii
DRIFT = 20               # un modul ancorat mai departe de atât: notat, nu mutat
PULL = 0.5               # cât din ieșirea din bandă se corectează la o perioadă de repaus
# SOC-ul din tensiune, pe benzi largi (media celulelor, aproximativ în repaus): sub 3,21 V curba `capacity.OCV`,
# deasupra mijlocul benzii (zona plată LiFePO4: tensiunea spune doar „pe acolo”)
VOLT_BANDS = ((3.27, 25.0), (3.31, 50.0), (3.34, 75.0), (99.0, 92.0))


class SocEstimator:
    def __init__(self, db=None, clock=time.time, fc: dict | None = None):
        self.db = db
        self.clock = clock
        self.fc = fc or full_cfg()                # pragurile pentru „plin” (capacity.full_cfg, din config)
        self.st: dict[str, dict] = {}
        self.tails: dict[str, Tail] = {}            # sfârșitul încărcării, pe modul (nu se salvează)
        self.caps: dict[str, dict] = {}          # dev → {cap, kind, rel, nights}
        self.saved_at = 0.0
        self.last: dict[str, dict] = {}          # ultima citire a fiecărui modul (pentru bancă; nesalvată)
        self.rest: dict | None = None           # repausul băncii în curs: {since, members, done}
        if db is not None:
            try:
                for dev, s in json.loads(db.get_meta(META) or "{}").items():
                    # ancora rămâne și după o actualizare (și după o schimbare a regulii „plin”); `rule` se mai
                    # salvează doar pentru versiunile vechi, la o revenire
                    self.st[dev] = {**s, "hist": [], "last_ts": None}
            except ValueError:
                pass

    # ---------------- capacitatea ----------------
    def set_caps(self, caps: dict[str, dict]) -> None:
        self.caps = caps or {}

    def cap(self, dev: str, rated: float | None) -> tuple[float | None, str]:
        c = self.caps.get(dev) or {}
        if c.get("cap"):
            return float(c["cap"]), c.get("kind", "measured")
        return (float(rated), "rated") if rated else (None, "none")

    # ---------------- citirile ----------------
    def observe(self, dev: str, r, rated: float | None, now: float | None = None, bulk: float | None = None) -> None:
        """O citire a modulului `dev`. `bulk` = tensiunea de încărcare a invertorului (V), dacă e cunoscută."""
        now = now or self.clock()
        cap, _kind = self.cap(dev, rated)
        if not cap:
            return
        cells = [c for c in (getattr(r, "cells", None) or []) if c]
        cmin = min(cells) if cells else None
        avg = sum(cells) / len(cells) if len(cells) >= 4 else None
        cur, soc_bms = r.current, r.soc
        s = self.st.get(dev)
        peers = self._peers(dev, now, r.voltage)
        if s is None:                                     # prima citire: punctul de plecare (fără ancoră)
            start, src = self._start(soc_bms, avg, cur, cap, peers)
            s = self.st[dev] = dict(ah_out=cap * (1 - start / 100), anchored=False, full_ts=None, last_ts=None,
                                    hist=[], mismatch=None, start_from=src, start_soc=start,
                                    start_until=now + START_WAIT, start_peers=len(peers))
        elif not s.get("anchored") and s.get("start_until") and now <= s["start_until"] \
                and len(peers) > s.get("start_peers", 0):
            # pornirea serviciului: un modul din bancă a apărut abia acum → punctul de plecare se reface
            start, src = self._start(soc_bms, avg, cur, cap, peers)
            s["ah_out"] += cap * (s["start_soc"] - start) / 100
            s.update(start_from=src, start_soc=start, start_peers=len(peers))
        elif s.get("start_until") and now > s["start_until"]:
            s["start_until"] = None
        last = s.get("last_ts")
        steady = last is not None and 0 < now - last <= GAP_S
        if cur is not None and steady:
            s["ah_out"] -= cur * (now - last) / 3600       # + = încărcare → ah_out scade
        elif last is not None and now - last > GAP_S:
            s["gap"] = True
        s["last_ts"] = now
        # plin = sfârșitul cozii încărcării, ținut `hold_s` fără întrerupere (SOC-ul BMS-ului poate fi greșit tocmai
        # de aceea)
        tail = self.tails.get(dev) or self.tails.setdefault(dev, Tail(self.fc, gap=GAP_S))
        full = tail.step(now - last if last is not None else None, cur, r.voltage, avg, rated or cap, bulk)
        if full:
            s.update(ah_out=0.0, anchored=True, full_ts=now, gap=False, start_from=None, start_until=None, drift=None)
        else:
            s["ah_out"] = min(max(s["ah_out"], 0.0), cap)
            low = None
            if cmin is not None and cmin <= KNEE_CELL:
                low = 2.0
            elif avg is not None and cur is not None and abs(cur) <= REST_C * cap and avg <= REST_MAX:
                low = ocv_soc(avg)
            if low is not None and abs((100 - s["ah_out"] / cap * 100) - low) > 5:
                s["ah_out"] = cap * (1 - low / 100)       # jos, tensiunea e mai sigură decât numărătoarea
                s["start_until"] = None
        self._check(dev, s, cap, soc_bms, avg, cur, now)
        self.last[dev] = dict(ts=now, v=r.voltage, i=cur, avg=avg, cap=cap, bms=soc_bms,
                              bms_ok=not s.get("mismatch"), anchored=bool(s.get("anchored")),
                              soc=100 - s["ah_out"] / cap * 100)
        self._bank(now)

    # ---------------- punctul de plecare fără ancoră ----------------
    def _peers(self, dev: str, now: float, volt: float | None) -> list[dict]:
        """Celelalte module din aceeași bancă: citite de curând și la aceeași tensiune (± `BANK_DV`)."""
        if volt is None:
            return []
        return [p for d, p in self.last.items() if d != dev and now - p["ts"] <= GAP_S and p["v"] is not None
                and abs(p["v"] - volt) <= BANK_DV]

    @staticmethod
    def _bms_bad(soc, avg, cur, cap) -> bool:
        """SOC-ul BMS-ului nu se potrivește cu tensiunea (aceleași reguli ca nepotrivirea din `_check`)."""
        if soc is None or not 0 <= soc <= 100:
            return True
        if avg is None or cur is None or abs(cur) > 0.1 * cap:
            return False
        return (soc <= 5 and avg >= 3.27) or (soc >= 97 and avg <= 3.30 and abs(cur) <= TAIL_C * cap)

    def _start(self, soc_bms, avg, cur, cap, peers) -> tuple[float, str | None]:
        """De unde pornește un modul fără ancoră: (SOC, „module” / „bms” / „tensiune”)."""
        rest = cur is not None and abs(cur) <= NEAR_REST_C * cap \
            and all(p["i"] is not None and abs(p["i"]) <= NEAR_REST_C * p["cap"] for p in peers)
        anchored = [p["soc"] for p in peers if p["anchored"]]
        if anchored and rest:                                          # (a) modulele ancorate din bancă
            return round(median(anchored), 1), "module"
        others = [p["bms"] for p in peers
                  if p["bms_ok"] and not self._bms_bad(p["bms"], p["avg"], p["i"], p["cap"])]
        mid = median(others) if others else None
        if not self._bms_bad(soc_bms, avg, cur, cap) and (mid is None or abs(soc_bms - mid) <= BAND):
            return float(soc_bms), "bms"                               # (b) BMS-ul lui, plauzibil
        if mid is not None and all(abs(x - mid) <= BAND for x in others) and not self._bms_bad(mid, avg, cur, cap):
            return round(mid, 1), "module"                             # (c) mediana BMS-urilor celorlalte
        if avg is not None:
            return volt_soc(avg), "tensiune"
        return (float(soc_bms), "bms") if soc_bms is not None and 0 <= soc_bms <= 100 else (50.0, None)

    # ---------------- constrângerea de paralel, la repaus ----------------
    def _bank(self, now: float) -> None:
        """Banca în repaus ≥ 30 min, în zona plată: modulele neancorate ieșite din bandă se trag spre ea."""
        mods = {d: p for d, p in self.last.items() if now - p["ts"] <= GAP_S and d in self.st}
        volts = [p["v"] for p in mods.values() if p["v"] is not None]
        ok = len(mods) >= 2 and len(volts) == len(mods) and max(volts) - min(volts) <= BANK_DV \
            and all(p["i"] is not None and abs(p["i"]) < REST_BANK_C * p["cap"] for p in mods.values())
        members = sorted(mods)
        if not ok:
            self.rest = None
            return
        if not self.rest or self.rest["members"] != members:
            self.rest = {"since": now, "members": members, "done": False}
            return
        if self.rest["done"] or now - self.rest["since"] < REST_BANK_S:
            return
        self.rest["done"] = True                         # o singură corecție pe perioadă de repaus
        if not all(p["avg"] is not None and FLAT[0] <= p["avg"] <= FLAT[1] for p in mods.values()):
            return
        socs = {d: 100 - self.st[d]["ah_out"] / p["cap"] * 100 for d, p in mods.items()}
        mid = median(socs.values())
        for d, soc in socs.items():
            s, cap, off = self.st[d], mods[d]["cap"], soc - mid
            if s.get("anchored"):
                s["drift"] = ({"at": now, "soc": round(soc, 1), "bank": round(mid, 1)}
                              if abs(off) > DRIFT else None)       # doar notat: ancora rămâne încărcarea completă
                continue
            if abs(off) <= BAND:
                continue
            new = soc - PULL * (abs(off) - BAND) * (1 if off > 0 else -1)
            s["ah_out"] = min(max(cap * (1 - new / 100), 0.0), cap)
            s["pulled"] = {"at": now, "from": round(soc, 1), "to": round(new, 1), "bank": round(mid, 1)}

    def _check(self, dev, s, cap, soc_bms, avg, cur, now) -> None:
        """SOC-ul din BMS se potrivește cu curentul măsurat și cu tensiunea?"""
        mine = 100 - s["ah_out"] / cap * 100
        hist = s.setdefault("hist", [])
        if soc_bms is not None and (not hist or now - hist[-1][0] >= HIST_EVERY):
            hist.append((now, soc_bms, mine))
            while hist and now - hist[0][0] > WINDOW_S:
                hist.pop(0)
        why = None
        if soc_bms is not None and hist and now - hist[0][0] >= WINDOW_S * 0.75:
            t0, b0, m0 = hist[0]
            db_, dm = soc_bms - b0, mine - m0
            if abs(db_ - dm) > COUNT_DIFF:
                why = (f"BMS-ul și-a schimbat SOC-ul cu {db_:+.0f} % în {int((now - t0) // 60)} min, "
                       f"dar curentul măsurat arată {dm:+.0f} %")
        rest = cur is not None and abs(cur) <= 0.1 * cap
        if why is None and soc_bms is not None and avg is not None and rest:
            if soc_bms <= 5 and avg >= 3.27:
                why = f"BMS-ul arată {soc_bms:.0f} %, dar celulele au {avg:.2f} V (nu e gol)".replace(".", ",")
            elif soc_bms >= 97 and avg <= 3.30 and abs(cur) <= TAIL_C * cap:
                why = f"BMS-ul arată {soc_bms:.0f} %, dar celulele au doar {avg:.2f} V (nu e plin)".replace(".", ",")
        if why and soc_bms is not None and abs(soc_bms - mine) > COUNT_DIFF:
            s["mismatch"] = {"since": (s.get("mismatch") or {}).get("since", now), "at": now, "why": why}
        elif s.get("mismatch") and (now - s["mismatch"]["at"] > MISMATCH_KEEP
                                    or (soc_bms is not None and abs(soc_bms - mine) <= SHOW_DIFF)):
            s["mismatch"] = None

    # ---------------- rezultatul ----------------
    def soc(self, dev: str, rated: float | None = None) -> float | None:
        s = self.st.get(dev)
        cap, _ = self.cap(dev, rated)
        if not s or not cap:
            return None
        return round(max(0.0, min(100.0, 100 - s["ah_out"] / cap * 100)), 1)

    def info(self, dev: str, rated: float | None, soc_bms: float | None) -> dict | None:
        s = self.st.get(dev)
        cap, kind = self.cap(dev, rated)
        if not s or not cap:
            return None
        c = self.caps.get(dev) or {}
        mine = self.soc(dev, rated)
        return dict(soc=mine, soc_bms=soc_bms, ah_out=round(s["ah_out"], 1), cap=round(cap, 1), cap_kind=kind,
                    rel=c.get("rel"), anchored=bool(s.get("anchored")), full_ts=s.get("full_ts"),
                    gap=bool(s.get("gap")), mismatch=(s.get("mismatch") or {}).get("why"),
                    differs=soc_bms is not None and mine is not None and abs(soc_bms - mine) > SHOW_DIFF,
                    start_from=None if s.get("anchored") else s.get("start_from"),
                    pulled=s.get("pulled"), drift=s.get("drift"))

    def save(self, force: bool = False) -> None:
        now = self.clock()
        if self.db is None or (not force and now - self.saved_at < SAVE_EVERY):
            return
        self.saved_at = now
        keep = {d: {**{k: s.get(k) for k in ("ah_out", "anchored", "full_ts", "gap", "start_from", "pulled",
                                             "drift")}, "rule": RULE}
                for d, s in self.st.items()}
        self.db.set_meta(META, json.dumps(keep))

    def forget(self, dev: str) -> None:
        self.st.pop(dev, None)
        self.tails.pop(dev, None)
        self.last.pop(dev, None)


def volt_soc(avg: float) -> float:
    """SOC-ul din media celulelor (aproximativ în repaus), pe benzi largi: sub 3,21 V curba de repaus, deasupra
    mijlocul benzii."""
    if avg <= REST_MAX:
        return round(ocv_soc(avg), 1)
    for top, mid in VOLT_BANDS:
        if avg <= top:
            return mid
    return VOLT_BANDS[-1][1]
