"""Motorul de alerte.

Fiecare regulă produce, la fiecare evaluare, o listă de condiții (cheie, nivel, mesaj).
O alertă se declanșează doar după ce condiția persistă `hold` secunde și se închide
(cu notificare de revenire) când condiția dispare.
"""
from __future__ import annotations

import re
import statistics
import time
from dataclasses import dataclass, field


def ro(v: float, d: int = 1) -> str:
    """Număr formatat românește (virgulă zecimală)."""
    return f"{v:.{d}f}".replace(".", ",")


@dataclass
class Condition:
    key: str                 # unic: regulă + dispozitiv
    rule: str
    device: str | None
    level: str               # "info", "warning" sau "critical"
    message: str
    hold: float = 0          # secunde de persistență înainte de alertă
    notify_clear: bool = True   # trimite și „Rezolvat” când condiția trece
    members: tuple = ()      # dispozitivele cuprinse (alerta „adaptor deconectat”, pe port)
    replaces: tuple = ()     # chei de alerte pe care le înlocuiește: se închid în tăcere
    url: str = ""            # ce se deschide în aplicație (notificare, „Vezi dispozitivul”); gol = Alerte


@dataclass
class ActiveAlert:
    cond: Condition
    first_seen: float        # ceasul duratelor (monoton în funcționare): nu sare când vine ora de pe internet
    fired: bool = False
    db_id: int | None = None
    fired_at: float | None = None      # ora de perete, doar pentru afișare și baza de date
    extra: dict = field(default_factory=dict)
    off: float | None = None           # ora de perete − ceasul monoton când s-a scris fired_at (None = nu se mută)


def mos_note(r: dict) -> str:
    """Dacă protecția raportată chiar a tăiat ceva: starea MOSFET-urilor (văzut 2026-10-29: Daly 2 a raportat
    „SOC mic (nivel 2)”, dar MOSFET-ul de descărcare a rămas pornit; Daly 1 l-a oprit)."""
    off = [w for k, w in (("charge_mos", "încărcarea"), ("discharge_mos", "descărcarea")) if r.get(k) is False]
    if off:
        return f" (BMS-ul a oprit {' și '.join(off)})"
    if r.get("charge_mos") and r.get("discharge_mos"):
        return " (MOSFET-urile sunt pornite: doar semnal de la BMS, nu a tăiat nimic)"
    return ""


# alertele păstrate cu `only_important` (implicit): cele de protecție (cerut 2026-11-01)
IMPORTANT = {"bms_protection", "charge_mos_off", "discharge_mos_off", "not_charging", "inverter_fault",
             "mos_forced_off", "comm_lost", "user", "soc_mismatch"}

# protecțiile care apar normal la încărcarea completă (BMS-ul oprește încărcarea la plin): Daly, Seplos/PACE, JK
FULL_PROT = re.compile(r"^(tensiune (celulă|totală) mare|soc mare|celulă: protecție la supratensiune"
                       r"|protecție la supratensiune totală|supratensiune (celulă|pachet|la încărcare)"
                       r"|celula \d+: tensiune prea mare|tensiune totală prea mare)\b", re.I)


def is_full(r: dict, a: dict) -> bool:
    """Pachetul e plin: SOC ≥ full_soc sau media celulelor ≥ full_cell_volts (SOC-ul BMS-ului poate rămâne în urmă)."""
    cells = r.get("cells") or []
    avg = sum(cells) / len(cells) if len(cells) >= 4 else None
    return (r.get("soc") is not None and r["soc"] >= a["full_soc"]) or \
        (avg is not None and avg >= a.get("full_cell_volts", 3.40))


def normal_at_full(r: dict, a: dict) -> bool:
    """Protecția e cea normală de la încărcarea completă: doar tensiune mare / SOC mare, cu pachetul plin.
    Aceeași protecție cu pachetul neplin (o celulă urcă singură) NU e normală și se anunță."""
    prot = r.get("protections") or []
    return bool(prot) and all(FULL_PROT.match(p) for p in prot) and is_full(r, a)


def evaluate(snapshot: dict, cfg: dict, now: float) -> list[Condition]:
    """Calculează condițiile active din starea curentă (snapshot-ul motorului)."""
    a = cfg
    out: list[Condition] = []
    devices = snapshot["devices"]
    packs = {d: v for d, v in devices.items() if v["kind"] == "pack"}
    fresh = {d: v for d, v in packs.items() if v.get("reading") and not v.get("stale")}
    names = {d: v["name"] for d, v in devices.items()}

    # --- comunicație pierdută ---
    # Adaptorul USB scos (portul nu mai există): o singură alertă pe port, nu câte una pe fiecare dispozitiv
    # (văzut 2026-10-28: 3 Seplos pe același adaptor scos → 3 alerte critice).
    lost: dict[str, float] = {}
    for d, v in devices.items():
        if not v.get("connected", True):      # nelegat încă (n-a răspuns niciodată)
            continue
        if v.get("restarting"):               # repornit din Amper (comandă Daly): cel mult 2 minute
            continue
        # vârstele vin din motor, măsurate cu ceasul monoton (Pi-ul n-are ceas cu baterie: când vine ora de pe
        # internet, ceasul sare — 2026-11-30, +2795 s → „nu mai comunică de 46 min” la 15 s după pornire).
        # Un dispozitiv care n-a răspuns încă de la pornire: după `comm_lost_seconds` de funcționare reală.
        if "ok_age" in v:
            age = v["ok_age"]
            if age is None:
                age = snapshot["uptime"] if "uptime" in snapshot else now - snapshot["started"]
        else:
            last = v.get("last_ok")
            age = now - last if last else now - snapshot["started"]
        if age > a["comm_lost_seconds"]:
            lost[d] = age
    by_port: dict[str, list[str]] = {}
    for d in lost:
        if devices[d].get("port_missing"):
            by_port.setdefault(devices[d]["port"], []).append(d)
    for port, ids in by_port.items():
        ids.sort()
        where = devices[ids[0]].get("port_label") or port.rsplit('/', 1)[-1]
        out.append(Condition(f"comm:port:{port}", "comm_lost", None, "critical",
                             f"Adaptorul din {where} nu mai e la Pi — "
                             f"{', '.join(names[d] for d in ids)} nu comunică de {int(max(lost[d] for d in ids) // 60)} min. "
                             f"Verifică dacă adaptorul a fost mutat în alt port USB",
                             members=tuple(ids), replaces=tuple(f"comm:{d}" for d in ids), url=f"/?v=device&id={ids[0]}"))
    for d, age in lost.items():
        if devices[d].get("port_missing"):
            continue
        v = devices[d]
        from .usbports import is_port
        cable = is_port(v.get("port"))
        out.append(Condition(f"comm:{d}", "comm_lost", d, "critical",
                             f"{names[d]}: nu mai comunică de {int(age // 60)} min"
                             + (f" ({v['error']})" if v.get("error") else "")
                             + (". Verifică dacă adaptorul a fost mutat în alt port USB"
                                if cable and "alt port USB" not in str(v.get("error") or "") else ""),
                             url=f"/?v=device&id={d}" if cable else ""))

    # --- MOSFET oprit din Amper și uitat așa ---
    forced_min = a.get("mos_forced_minutes", 30)
    for d, v in devices.items():
        r = v.get("reading") or {}
        for mos, since in (v.get("forced") or {}).items():
            field = "charge_mos" if mos == "chg" else "discharge_mos"
            mins = int((now - since) // 60)
            if r.get(field) is not True and mins >= forced_min:
                what = "încărcarea" if mos == "chg" else "descărcarea"
                out.append(Condition(f"forced:{d}:{mos}", "mos_forced_off", d, "warning",
                                     f"{names[d]}: {what} e oprită din Amper de {mins} min"))

    bank = snapshot.get("bank", {})
    bank_charging = (bank.get("current") or 0) > a["bank_charging_amps"]
    inv = next((v["reading"] for v in devices.values()
                if v["kind"] == "inverter" and v.get("reading") and not v.get("stale")), None)
    if inv and inv.get("battery_power") is not None and inv.get("battery_voltage"):
        bank_charging = bank_charging or inv["battery_power"] / inv["battery_voltage"] > a["bank_charging_amps"]

    for d, v in fresh.items():
        r = v["reading"]
        n = names[d]
        soc = r.get("soc")
        cur = r.get("current") or 0

        # --- modulul NU se încarcă, deși banca se încarcă (problema principală) ---
        full = is_full(r, a)
        if bank_charging and soc is not None and not full and cur < a["pack_idle_amps"]:
            out.append(Condition(f"notchg:{d}", "not_charging", d, "critical",
                                 f"{n} NU se încarcă (curent {ro(cur)} A, SOC {soc:.0f}%) "
                                 f"în timp ce restul băncii se încarcă", hold=a["not_charging_minutes"] * 60))

        # --- MOSFET încărcare / descărcare oprit ---
        if r.get("charge_mos") is False and not full:
            out.append(Condition(f"chgmos:{d}", "charge_mos_off", d, "critical",
                                 f"{n}: BMS-ul a OPRIT încărcarea (MOSFET încărcare OFF)", hold=60))
        if r.get("discharge_mos") is False and (soc is None or soc > 5):
            out.append(Condition(f"dsgmos:{d}", "discharge_mos_off", d, "critical",
                                 f"{n}: BMS-ul a OPRIT descărcarea (MOSFET descărcare OFF)", hold=60))

        # --- SOC scăzut ---
        if soc is not None:
            if soc <= a["low_soc_critical"]:
                out.append(Condition(f"soc:{d}", "low_soc", d, "critical", f"{n}: SOC critic {soc:.0f}%", hold=60))
            elif soc <= a["low_soc_warning"]:
                out.append(Condition(f"soc:{d}", "low_soc", d, "warning", f"{n}: SOC scăzut {soc:.0f}%", hold=120))

        # --- celule ---
        if r.get("cell_max") is not None and r["cell_max"] >= a["cell_high_volts"]:
            out.append(Condition(f"cellhi:{d}", "cell_high", d, "warning",
                                 f"{n}: celulă la {ro(r['cell_max'], 3)} V", hold=30))
        if r.get("cell_min") is not None and r["cell_min"] <= a["cell_low_volts"]:
            out.append(Condition(f"celllo:{d}", "cell_low", d, "critical",
                                 f"{n}: celulă la {ro(r['cell_min'], 3)} V", hold=30))
        if r.get("cell_delta") is not None and r["cell_delta"] >= a["cell_delta_volts"]:
            out.append(Condition(f"delta:{d}", "cell_delta", d, "warning",
                                 f"{n}: dezechilibru celule {r['cell_delta'] * 1000:.0f} mV", hold=300))

        # --- temperaturi ---
        if r.get("temp_max") is not None and r["temp_max"] >= a["temp_high_c"]:
            out.append(Condition(f"temphi:{d}", "temp_high", d, "critical",
                                 f"{n}: temperatură {r['temp_max']:.0f} °C", hold=60))
        if r.get("temp_min") is not None and r["temp_min"] <= a["temp_low_charge_c"] and cur > 1:
            out.append(Condition(f"templo:{d}", "temp_low_charge", d, "critical",
                                 f"{n}: se încarcă la {r['temp_min']:.0f} °C (prea rece pentru LiFePO4)", hold=60))

        # --- raportate de BMS: protecții/defecte (critice) și alarme (avertismente) ---
        # cu SOC-ul „Citit din BMS” ales, calculul Amper nu dă alerte (cerut 2026-12-07); cu „Calculat de Amper”,
        # semnalele BMS-ului despre SOC au fost scoase deja din citire (Engine.snapshot)
        info = (v.get("soc_info") or {}) if snapshot.get("soc_source", "amper") == "amper" else {}
        if r.get("protections") and not normal_at_full(r, a):
            # „SOC mic” cu SOC-ul BMS-ului dovedit greșit: se spune, cu SOC-ul calculat de Amper
            soc_note = ""
            if info.get("mismatch") and any("soc" in p.lower() for p in r["protections"]):
                soc_note = f" — SOC-ul din BMS pare greșit; după Amper are {info['soc']:.0f} %"
            out.append(Condition(f"bmsprot:{d}", "bms_protection", d, "critical",
                                 f"{n}: PROTECȚIE BMS — " + "; ".join(r["protections"][:4]) + mos_note(r) + soc_note,
                                 hold=10))
        # --- SOC-ul din BMS nu se potrivește cu curentul / tensiunea (soc_est.py) ---
        if info.get("mismatch") and info.get("soc_bms") is not None:
            out.append(Condition(f"socbms:{d}", "soc_mismatch", d, "warning",
                                 f"{n}: SOC-ul din BMS ({info['soc_bms']:.0f} %) nu se potrivește cu cel calculat de "
                                 f"Amper ({info['soc']:.0f} %): {info['mismatch']}", hold=600))
        if r.get("alarms"):
            out.append(Condition(f"bms:{d}", "bms_alarm", d, "warning",
                                 f"{n}: avertisment BMS — " + "; ".join(r["alarms"][:4]), hold=30))

    # --- SOC divergent față de celelalte module ---
    socs = {d: v["reading"]["soc"] for d, v in fresh.items() if v["reading"].get("soc") is not None}
    if len(socs) >= 3:
        for d, s in socs.items():
            others = [x for k, x in socs.items() if k != d]
            med = statistics.median(others)
            if abs(s - med) >= a["soc_divergence_percent"]:
                out.append(Condition(f"div:{d}", "soc_divergence", d, "warning",
                                     f"{names[d]}: SOC {s:.0f}% față de {med:.0f}% la celelalte module",
                                     hold=a["soc_divergence_minutes"] * 60))

    # --- invertor ---
    if inv and inv.get("fault_code"):
        out.append(Condition("invfault", "inverter_fault", inv["device_id"], "critical",
                             f"Invertor: DEFECT {inv['fault_code']:02d} — {inv.get('fault_text') or 'necunoscut'}", hold=10))
    if inv and inv.get("warnings"):
        out.append(Condition("invwarn", "inverter_warning", inv["device_id"], "warning",
                             "Invertor: avertisment — " + "; ".join(inv["warnings"][:4]), hold=60))
    return out


# ---------------- alerte proprii, setate de utilizator în aplicație ----------------
def _fresh_packs(snapshot: dict) -> list[dict]:
    return [v["reading"] for v in snapshot["devices"].values()
            if v["kind"] == "pack" and v.get("reading") and not v.get("stale")]


def _inverter(snapshot: dict) -> dict:
    return next((v["reading"] for v in snapshot["devices"].values()
                 if v["kind"] == "inverter" and v.get("reading") and not v.get("stale")), None) or {}


def _agg(fn, vals):
    vals = [v for v in vals if v is not None]
    return fn(vals) if vals else None


# metrica: (denumire, unitate, marjă de histerezis, funcție snapshot → valoare)
METRICS = {
    "bank_soc": ("SOC-ul băncii", "%", 2, lambda s: (s.get("bank") or {}).get("soc")),
    "pack_soc_min": ("SOC-ul celui mai descărcat modul", "%", 2,
                     lambda s: _agg(min, [p.get("soc") for p in _fresh_packs(s)])),
    "bank_voltage": ("Tensiunea băncii", "V", 0.3, lambda s: (s.get("bank") or {}).get("voltage")),
    "cell_max": ("Celula cea mai încărcată", "V", 0.02, lambda s: _agg(max, [p.get("cell_max") for p in _fresh_packs(s)])),
    "cell_min": ("Celula cea mai descărcată", "V", 0.02, lambda s: _agg(min, [p.get("cell_min") for p in _fresh_packs(s)])),
    "pack_temp_max": ("Temperatura maximă la module", "°C", 2,
                      lambda s: _agg(max, [p.get("temp_max") for p in _fresh_packs(s)])),
    "pv_power": ("Puterea panourilor", "W", 100, lambda s: _inverter(s).get("pv_power")),
    "load_power": ("Consumul casei", "W", 100, lambda s: _inverter(s).get("load_power")),
    "charge_power": ("Puterea de încărcare a bateriei", "W", 100, lambda s: _inverter(s).get("battery_power")),
    "grid_voltage": ("Tensiunea rețelei / generatorului", "V", 10, lambda s: _inverter(s).get("ac_in_voltage")),
    "inverter_temp": ("Temperatura invertorului", "°C", 2, lambda s: _inverter(s).get("inverter_temp")),
}


def _num(v: float, unit: str) -> str:
    d = 2 if unit == "V" and abs(v) < 10 else 1 if unit in ("V", "°C") else 0
    return f"{v:.{d}f}".replace(".", ",")


def evaluate_user(rules: list[dict], snapshot: dict, active: set[str]) -> list[Condition]:
    """Condițiile alertelor proprii. Odată pornită, o alertă rămâne activă până trece pragul cu marja de histerezis
    (ex. „sub 25%” se închide abia peste 27%), ca să nu oscileze în jurul pragului."""
    out = []
    for r in rules:
        if not r.get("enabled") or r.get("metric") not in METRICS:
            continue
        name, unit, margin, get = METRICS[r["metric"]]
        v = get(snapshot)
        if v is None:
            continue
        key = f"user:{r['id']}"
        thr = float(r["value"])
        below = r["op"] == "<"
        on = key in active
        hit = (v < (thr + margin if on else thr)) if below else (v > (thr - margin if on else thr))
        if hit:
            what = r.get("name") or f"{name} {'sub' if below else 'peste'} {_num(thr, unit)} {unit}"
            out.append(Condition(key, "user", None, r.get("level") or "warning",
                                 f"{what} (acum {_num(v, unit)} {unit})", hold=float(r.get("hold_s") or 0),
                                 notify_clear=bool(r.get("notify_clear", 1))))
    return out


class AlertManager:
    def __init__(self, cfg: dict, db, notifier):
        self.cfg = cfg
        self.db = db
        self.notifier = notifier
        self.active: dict[str, ActiveAlert] = {}

    def process(self, snapshot: dict, now: float | None = None, mono: float | None = None) -> None:
        """`now` = ora de perete (afișare, baza de date); `mono` = ceasul duratelor (hold, CLEAR_AFTER), care nu
        sare cu ora. În funcționare (fără argumente) `mono` e time.monotonic(); cu `now` dat (simulări, teste),
        duratele se măsoară cu `now`."""
        live = now is None and mono is None
        now = now or time.time()
        if mono is None:
            mono = time.monotonic() if live else now
        conds = {c.key: c for c in evaluate(snapshot, self.cfg, now)}
        fired = {k for k, a in self.active.items() if a.fired}
        conds.update({c.key: c for c in evaluate_user(self.user_rules(), snapshot, fired)})
        if self.cfg.get("only_important", True):
            # cu SOC-ul „Calculat de Amper” ales, semnalele BMS-ului despre SOC sunt ignorate, iar „SOC mic” vine
            # din valoarea Amper (praguri low_soc_warning / low_soc_critical); cu „Citit din BMS”, de la BMS
            # (cerut 2026-12-08)
            keep = IMPORTANT | ({"low_soc"} if snapshot.get("soc_source", "amper") == "amper" else set())
            conds = {k: c for k, c in conds.items() if c.rule in keep}
            for key in [k for k, a in self.active.items() if a.cond.rule not in keep]:
                act = self.active.pop(key)     # alertele de alt fel rămase deschise: închise în tăcere
                if act.fired and act.db_id:
                    self.db.close_alert(act.db_id, int(now))

        for c in list(conds.values()):
            for k in c.replaces:                # alertele înlocuite (ex. per dispozitiv → pe adaptor): fără „Rezolvat”
                old = self.active.pop(k, None)
                if old and old.fired and old.db_id:
                    self.db.close_alert(old.db_id, int(now))

        for key, c in conds.items():
            act = self.active.get(key)
            if act is None:
                act = self.active[key] = ActiveAlert(c, first_seen=mono)
            act.cond = c                       # actualizează mesajul cu valorile curente
            act.extra["last_seen"] = mono
            if not act.fired and mono - act.first_seen >= c.hold:
                act.fired, act.fired_at = True, now
                act.off = now - mono if live else None
                act.db_id = self.db.open_alert(int(now), c.device, c.rule, c.level, c.message, key=c.key)
                icon = {"critical": "🔴 ", "warning": "🟠 ", "info": "🔔 "}.get(c.level, "🟠 ")
                self.notifier.send(icon + c.message, title="Amper: alertă",
                                   priority="high" if c.level == "critical" else "default", url=c.url or None)

        # histerezis: un nor trecător sau o citire ratată nu resetează / nu închide alerta
        for key in list(self.active):
            if key in conds:
                continue
            act = self.active[key]
            gone_for = mono - act.extra.get("last_seen", act.first_seen)
            if gone_for < (self.CLEAR_AFTER if act.fired else self.PENDING_GAP):
                continue
            self.active.pop(key)
            if act.fired:
                self.db.close_alert(act.db_id, int(now))
                if act.cond.notify_clear and self._user_notify_clear(key):
                    self.notifier.send(f"✅ Rezolvat: {act.cond.message}", title="Amper: rezolvat", priority="low")

    # alertele proprii (tabela user_alerts), citite din baza de date la fiecare 10 s
    _rules_cache: tuple[float, list] = (0.0, [])

    def user_rules(self) -> list[dict]:
        t, rules = self._rules_cache
        if time.monotonic() - t > 10 and hasattr(self.db, "user_alerts"):
            rules = self.db.user_alerts()
            self._rules_cache = (time.monotonic(), rules)
        return rules

    def reload_rules(self) -> None:
        self._rules_cache = (0.0, [])

    def _user_notify_clear(self, key: str) -> bool:
        if not key.startswith("user:"):
            return True
        r = next((r for r in self.user_rules() if f"user:{r['id']}" == key), None)
        return bool(r["notify_clear"]) if r else False

    def restore(self, rows: list[dict], now: float, mono: float | None = None) -> list[dict]:
        """Preia alertele rămase deschise de la rularea anterioară, fără să le mai trimită o dată pe telefon.
        Dacă problema nu mai există, se închid după CLEAR_AFTER (cu „Rezolvat”). Întoarce rândurile fără cheie.
        `mono` = ceasul duratelor (ca la `process`); ora lor din baza de date e a rulării trecute și nu se mută."""
        mono = now if mono is None else mono
        old = []
        for r in rows:
            if not r.get("key"):
                old.append(r)
                continue
            c = Condition(r["key"], r["rule"], r["device"], r["level"], r["message"])
            self.active[r["key"]] = ActiveAlert(c, first_seen=mono, fired=True, db_id=r["id"],
                                                fired_at=r["ts_start"], extra={"last_seen": mono})
        return old

    def drop_device(self, device: str, now: float | None = None) -> int:
        """Dispozitiv deconectat din aplicație: alertele lui se închid în tăcere (fără „✅ Rezolvat”)."""
        now = now or time.time()
        n = 0
        for key, a in list(self.active.items()):    # alerta pe adaptor: rămâne cât mai are alte dispozitive
            if device in a.cond.members and len(a.cond.members) > 1:
                a.cond.members = tuple(m for m in a.cond.members if m != device)
        for key in [k for k, a in self.active.items() if a.cond.device == device or a.cond.members == (device,)]:
            act = self.active.pop(key)
            if act.fired and act.db_id:
                self.db.close_alert(act.db_id, int(now))
            n += 1
        return n

    def shift_clock(self, delta: float, offset: float | None = None) -> None:
        """Ceasul sistemului a sărit cu `delta` s (`offset` = ora de perete − ceasul monoton, cel nou). Duratele
        se măsoară cu ceasul monoton, deci nu se mută nimic la ele. Se corectează doar ora afișată (și din baza de
        date) a alertelor declanșate ÎNAINTE de salt: cele de după au deja ora bună (2026-11-30: alertele abia
        create au fost mutate cu 46 min în viitor și au rămas deschise 50 de minute)."""
        if offset is None:
            return
        for act in self.active.values():
            if act.off is None or act.fired_at is None or abs(offset - act.off) < 5:
                continue
            act.fired_at += offset - act.off
            act.off = offset
            if act.db_id and hasattr(self.db, "set_alert_start"):
                self.db.set_alert_start(act.db_id, int(act.fired_at))

    PENDING_GAP = 120    # s — întreruperi tolerate înainte ca o alertă să se declanșeze
    CLEAR_AFTER = 180     # s — cât trebuie să lipsească o condiție ca alerta să fie considerată rezolvată

    def active_list(self) -> list[dict]:
        return [dict(key=a.cond.key, rule=a.cond.rule, device=a.cond.device, level=a.cond.level,
                     message=a.cond.message, since=a.fired_at, url=a.cond.url or None)
                for a in self.active.values() if a.fired]
