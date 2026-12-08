"""Sănătatea celulelor: momentele salvate (final de încărcare, descărcare adâncă, salturi de curent), analiza pe
celule (abatere, de câte ori e la capăt, rezistență, scor, evoluție) și notificarea săptămânală."""
import json
import random
import statistics
import time

from amper import cell_health as ch
from amper.db import Database
from amper.models import PackReading
from amper.notify import Notifier

DAY = 86400
T0 = time.mktime((2026, 9, 7, 9, 30, 0, 0, 0, -1))           # o zi de luni


def reading(ts, cells, current, cap=None, **raw):
    return PackReading(device_id="d", ts=ts, cells=cells, current=current, capacity_ah=cap, raw=raw)


# curba de descărcare a unei celule sănătoase: tensiunea după cât s-a scos (fracțiune din capacitate)
CURVE = [(0.0, 3.34), (0.5, 3.28), (0.75, 3.22), (0.85, 3.17), (0.90, 3.133), (0.94, 3.046), (0.95, 3.00),
         (1.0, 2.80), (1.1, 2.40), (1.3, 1.60)]


def interp(pts, x):
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def shifted(deficit_ah, cap):
    """Celula slabă = curba sănătoasă cu `deficit_ah` mai devreme (capacitate mai mică cu atât)."""
    return lambda h, a: interp(CURVE, (a + deficit_ah) / cap)


def discharge(tr, dev, t, cap, weak_v=None, wi=5, n=16, amps=-20.0, dt=10.0, protect=2.70, f0=0.80,
              noise=0.0, rnd=None, stale_every=0, jitter=0.0):
    """O descărcare până la protecție (sau până la `protect` pe celula minimă), apoi repaus 20 min și încărcare.
    `weak_v(h, a)` = tensiunea celulei slabe când celelalte sunt la `h` și s-au scos `a` Ah. Întoarce ora de final."""
    off = [((i * 7) % 5 - 2) * 0.001 for i in range(n)]
    a, k = f0 * cap, 0
    while True:
        h = interp(CURVE, a / cap)
        cells = [h + off[i] + (rnd.uniform(-noise, noise) if noise else 0) for i in range(n)]
        if weak_v:
            cells[wi] = weak_v(h, a)
        k += 1
        stale = bool(stale_every and k % stale_every == 0)
        tr.observe(dev, reading(t, cells, amps, cap, **({"cells_age": 20} if stale else {})), now=t)
        if min(cells) <= protect:
            break
        step = dt + (rnd.uniform(-jitter, jitter) if jitter else 0)
        a += -amps * step / 3600
        t += step
    t += dt                                               # protecția a tăiat: 0 A
    tr.observe(dev, reading(t, cells, 0.0, cap), now=t)
    t += ch.IR_WINDOW                                     # (fără salt de tensiune la tăiere: testele de aici nu
    for j in range(120):                                  #  privesc rezistența) — celulele își revin
        t += dt
        tr.observe(dev, reading(t, [v + 0.05 for v in cells], 0.0, cap), now=t)
    for j in range(4):                                    # încărcare
        t += dt
        tr.observe(dev, reading(t, [v + 0.07 for v in cells], 20.0, cap), now=t)
    return t


def cycle(tr, dev, t, weak=None, grow=1.0, base_r=0.9):
    """O zi: încărcare până la capăt, un salt de curent și o descărcare adâncă. Celula `weak` (index) are capacitate
    mai mică: o ia înainte la încărcare și rămâne în urmă la descărcare (deficit 12 Ah × `grow` din 100 Ah)."""
    n = 16
    for k in range(4):                                    # final de încărcare (un singur episod)
        cells = [3.40 + 0.002 * k] * n
        if weak is not None:
            cells[weak] += 0.020 * grow
        tr.observe(dev, reading(t + k * 60, cells, 20.0), now=t + k * 60)
    t3 = t + 4 * 3600                                     # consumul sare între −5 A și −45 A timp de un minut
    for k in range(10):
        i = -5.0 if k % 3 == 0 else -45.0 if k % 3 == 1 else -25.0
        cells = [3.33 + i * base_r / 1000] * n
        if weak is not None:
            cells[weak] = 3.33 + i * base_r * 1.45 / 1000
        tr.observe(dev, reading(t3 + 6 * k, cells, i), now=t3 + 6 * k)
    discharge(tr, dev, t + 8 * 3600, 100.0, shifted(12.0 * grow, 100.0) if weak is not None else None,
              wi=weak or 0, amps=-30.0, dt=60.0, protect=2.50)


def fill(db, weeks=8, weak=6):
    tr = ch.Tracker(db)
    for d in range(weeks * 7):
        t = T0 + d * DAY
        cycle(tr, "daly2", t, weak=weak, grow=0.4 + 0.6 * d / (weeks * 7))
        cycle(tr, "daly1", t)
    return T0 + weeks * 7 * DAY


def test_episode_keeps_only_the_most_extreme_moment():
    db = Database(":memory:")
    tr = ch.Tracker(db)
    cycle(tr, "daly1", T0, weak=3)
    rows = db.cell_events(0)
    assert [r["kind"] for r in rows].count("chg") == 1 and [r["kind"] for r in rows].count("dis") == 1
    assert [r["kind"] for r in rows].count("ir") == 1
    # celule lipsă sau vechi (Daly prin Bluetooth): nu se folosesc
    tr.observe("daly1", reading(T0 + 9 * DAY, [3.45] * 10, 20.0, cells_age=30), now=T0 + 9 * DAY)
    assert len(db.cell_events(0)) == 3


def test_weak_cell_found_ranked_and_described():
    db = Database(":memory:")
    now = fill(db)
    res = ch.analyze(db, {"daly1": "Daly 1", "daly2": "Daly 2"}, now)
    assert res["enough"] and res["events"]["dis"] >= 20
    worst = res["cells"][0]
    assert (worst["device"], worst["cell"]) == ("daly2", 7)
    assert worst["level"] == 2 and worst["score"] < 70
    assert worst["dis_low"][0] == worst["dis_low"][1]                 # mereu cea mai jos
    assert worst["ir_rel"] >= 40
    assert worst["text"].startswith("Daly 2 · celula 7 rămâne în urmă: a ajuns la 3,00 V cu ")
    assert "cea mai jos la" in worst["text"] and "sub medie la 3,05 V" in worst["text"]
    assert "rezistența internă e cu" in worst["text"] and "a crescut" in worst["text"]
    assert len(res["cells"]) == 1 and res["ok_count"] == 31            # celelalte 31 în regulă


def test_weekly_notifies_only_when_needed():
    db = Database(":memory:")
    now = fill(db)
    n = Notifier({})
    assert ch.weekly_due(db, now)
    ch.weekly(db, n, {"daly2": "Daly 2"}, now)
    msgs = [m["message"] for m in n.sent]
    assert len(msgs) == 1 and msgs[0].startswith("🔴 Sănătatea celulelor: Daly 2 · celula 7 rămâne în urmă")
    assert n.sent[0]["url"] == "/?v=cells"                           # atinsă: deschide ecranul celulelor
    assert not ch.weekly_due(db, now + 3600)                          # o dată pe săptămână
    healthy = Database(":memory:")
    tr = ch.Tracker(healthy)
    for d in range(28):
        cycle(tr, "daly1", T0 + d * DAY)
    n2 = Notifier({})
    ch.weekly(healthy, n2, {}, T0 + 28 * DAY)
    assert n2.sent == []                                              # totul în regulă: nicio notificare


def test_not_enough_data():
    db = Database(":memory:")
    tr = ch.Tracker(db)
    cycle(tr, "daly1", T0, weak=2)
    res = ch.analyze(db, {}, T0 + DAY)
    assert not res["enough"] and res["cells"] == []


# ---------------- acuratețe (1.0.0-beta.16, cerut 2026-11-01) ----------------

def test_resistance_by_regression_over_many_readings():
    """Rezistența = panta tensiune–curent din toată fereastra, nu din două citiri: zgomotul de ±2 mV se mediază."""
    db = Database(":memory:")
    tr = ch.Tracker(db)
    rnd = random.Random(1)
    for k in range(30):
        i = rnd.uniform(-45, -5)
        cells = [3.30 + i * 0.9 / 1000 + rnd.uniform(-0.002, 0.002) for _ in range(16)]
        cells[4] = 3.30 + i * 1.8 / 1000 + rnd.uniform(-0.002, 0.002)
        tr.observe("d", reading(T0 + 4 * k, cells, i), now=T0 + 4 * k)
    ir = [r for r in db.cell_events(0) if r["kind"] == "ir"]
    assert len(ir) == 1
    v = json.loads(ir[0]["vals"])
    assert abs(v[4] / statistics.median(v) - 2.0) < 0.25          # dublă, cu tot zgomotul
    assert json.loads(ir[0]["meta"])["r2"] >= ch.IR_MIN_R2


def test_no_resistance_without_enough_current_change():
    db = Database(":memory:")
    tr = ch.Tracker(db)
    for k in range(30):
        i = -20.0 - (k % 2) * 6                                    # variază doar 6 A
        tr.observe("d", reading(T0 + 4 * k, [3.30 + i * 0.9 / 1000] * 16, i), now=T0 + 4 * k)
    assert not db.cell_events(0)


def test_episode_averages_the_most_extreme_readings():
    db = Database(":memory:")
    tr = ch.Tracker(db)
    for k in range(21):                                           # o citire „ciudată” (+45 mV, sub pragul de salt)
        cells = [3.40 + 0.005 * k] * 16
        cells[3] += 0.065 if k == 19 else 0.020
        tr.observe("d", reading(T0 + 30 * k, cells, 20.0), now=T0 + 30 * k)
    rows = db.cell_events(0)
    assert len(rows) == 1 and json.loads(rows[0]["meta"])["n"] == ch.EPISODE_TOP
    dev3 = json.loads(rows[0]["vals"])[3]
    assert 20 < dev3 < 30                                         # media celor 5: nu 60 mV din citirea ciudată


def test_balancing_readings_are_avoided_when_possible():
    db = Database(":memory:")
    tr = ch.Tracker(db)
    for k in range(12):
        bal = k % 2 == 0
        cells = [3.40 + 0.003 * k] * 16
        cells[2] += 0.005 if bal else 0.025                       # echilibrarea ascunde abaterea
        r = reading(T0 + 30 * k, cells, 20.0)
        r.balancing = bal
        tr.observe("d", r, now=T0 + 30 * k)
    row = db.cell_events(0)[0]
    assert json.loads(row["meta"])["bal"] == 0 and json.loads(row["vals"])[2] > 20


def test_noisy_cell_gets_low_confidence_and_no_notification():
    db = Database(":memory:")
    rnd = random.Random(3)
    now = T0 + 10 * DAY
    for d in range(4):                                            # 4 descărcări; celula 5 sare de la −60 la +40 mV
        vals = [0.0] * 16
        vals[5] = [-60, 40, -55, 35][d]
        db.add_cell_event(int(now - (d + 1) * DAY), "d", "dis", json.dumps(vals))
    res = ch.analyze(db, {"d": "Daly 1"}, now)
    c5 = next((c for c in res["cells"] if c["cell"] == 6), None)
    assert c5 is None or c5["confidence"] == "low"
    db2 = Database(":memory:")
    fill(db2)
    worst = ch.analyze(db2, {"daly1": "Daly 1", "daly2": "Daly 2"}, T0 + 56 * DAY)["cells"][0]
    assert worst["confidence"] == "high"


# ---------------- descărcarea la punct fix, citirile izolate, deficitul în Ah (1.1.1-beta.2, cerut 2026-12-08) ----

# Seplos 3 · celula 6 pe 30.11.2026: abaterea față de media modulului când celula trece de fiecare tensiune
S3C6 = [(3.35, -13.0), (3.20, -12.0), (3.10, -59.0), (3.00, -125.0), (2.70, -324.0)]


def table_weak(table=S3C6, n=16):
    """Celula slabă după tabelul abaterilor: dacă ea e la w, celelalte sunt la h = w − n·abatere(w)/(n − 1)."""
    pts = sorted((w - n * d / 1000 / (n - 1), w) for w, d in table)      # (h, w), crescător
    return lambda h, a: interp(pts, h)


def run_days(make, days=3, start=T0):
    """`make(tr, t)` = o descărcare pe zi, `days` zile. Întoarce baza și ora de după."""
    db = Database(":memory:")
    tr = ch.Tracker(db)
    for d in range(days):
        make(tr, start + d * DAY)
    return db, start + days * DAY


def cell(res, dev, n):
    return next((c for c in res["cells"] if c["device"] == dev and c["cell"] == n), None)


def test_s3c6_full_discharge_is_at_most_orange():
    """Datele reale: Seplos 3 · celula 6, ~4 % deficit (3,2 Ah din 80 Ah între ea la 3,00 V și protecția la 2,70 V),
    trei descărcări complete. Înainte: 🔴 „cu 276 mV sub medie”. Acum: cel mult 🟠."""
    db, now = run_days(lambda tr, t: discharge(tr, "seplos3", t, 80.0, table_weak(), wi=5, dt=2.0, f0=0.86))
    ev = [json.loads(r["meta"]) for r in db.cell_events(0) if r["kind"] == "dis"]
    assert len(ev) == 3 and all(m["weak"] == 5 and m["lower"] for m in ev)   # protecția a tăiat: limită de jos
    assert all(3.0 <= m["pct"] <= 5.0 for m in ev)
    res = ch.analyze(db, {"seplos3": "Seplos 3"}, now)
    c6 = cell(res, "seplos3", 6)
    assert c6 is None or c6["level"] <= 1
    assert c6 and -110 < c6["dis"] < -80                         # la 3,05 V, nu −276 / −324 mV (extremele)
    n = Notifier({})
    ch.weekly(db, n, {"seplos3": "Seplos 3"}, now)
    assert not any(m["message"].startswith("🔴") for m in n.sent)


def test_same_discharge_on_daly_ble():
    """Același scenariu pe un Daly prin Bluetooth: citiri la 5–10 s, zgomot ±3 mV, citiri cu celule vechi (sărite),
    capacitatea de 105 Ah raportată de driver și un salt izolat al unei celule în mijlocul descărcării."""
    rnd = random.Random(7)

    def make(tr, t):
        weak = table_weak()
        spike = {"done": False}

        def w(h, a):                                              # un salt de −120 mV o singură citire, în plină descărcare
            if not spike["done"] and h < 3.145:
                spike["done"] = True
                return weak(h, a) - 0.120
            return weak(h, a)
        discharge(tr, "daly1", t, 105.0, w, wi=5, dt=7.5, jitter=2.5, noise=0.003, rnd=rnd, stale_every=9, f0=0.86)
    db, now = run_days(make)
    ev = [json.loads(r["meta"]) for r in db.cell_events(0) if r["kind"] == "dis"]
    assert len(ev) == 3 and all(m["weak"] == 5 and 3.0 <= m["pct"] <= 5.0 for m in ev)
    c6 = cell(ch.analyze(db, {"daly1": "Daly 1"}, now), "daly1", 6)
    assert c6 is None or c6["level"] <= 1


def test_isolated_reading_makes_no_episode():
    """07.12.2026 08:03:52, Seplos 1 · celula 1: o citire de 3,091 V între 3,276 V și 3,276 V, la −0,5 A (abaterea
    salvată era −173,5 mV, adică 3,091 V față de 3,276 V la celelalte). Nu mai face un episod."""
    for dt, dev in ((2.0, "seplos1"), (8.0, "daly1")):          # Seplos pe cablu / Daly prin Bluetooth
        for low in (3.091, 3.184):
            db = Database(":memory:")
            tr = ch.Tracker(db)
            for k in range(20):
                cells = [3.276] * 16
                if k == 10:
                    cells[0] = low
                tr.observe(dev, reading(T0 + dt * k, cells, -0.5, 80.0), now=T0 + dt * k)
            assert db.cell_events(0) == []
    # chiar dacă curentul sare și saltul nu poate fi filtrat, o singură citire nu pornește un episod
    db = Database(":memory:")
    tr = ch.Tracker(db)
    for k in range(20):
        cells = [3.276] * 16
        if k == 10:
            cells[0] = 3.05
        tr.observe("d", reading(T0 + 2 * k, cells, -0.5 if k != 10 else -15.0, 80.0), now=T0 + 2 * k)
    assert db.cell_events(0) == []


def test_old_single_reading_and_extreme_events_are_ignored():
    """Episoadele salvate înainte (n = 1, sau descărcările după extreme, fără punct fix) nu mai intră în analiză."""
    db = Database(":memory:")
    now = T0 + 10 * DAY
    for d in range(5):
        vals = [0.0] * 16
        vals[5] = -276.0
        db.add_cell_event(int(now - (d + 1) * DAY), "s3", "dis", json.dumps(vals), json.dumps({"n": 5, "bal": 0}))
        db.add_cell_event(int(now - (d + 1) * DAY + 60), "s3", "chg", json.dumps(vals), json.dumps({"n": 1}))
    res = ch.analyze(db, {"s3": "Seplos 3"}, now)
    assert res["cells"] == [] and res["events"] == {"chg": 0, "dis": 0, "ir": 0}


def test_twelve_percent_deficit_in_three_discharges_is_red():
    """Deficit 12 %, măsurat până la capăt (celula slabă nu taie înainte ca mediana să ajungă la 3,00 V): 🔴 după
    trei descărcări în zile diferite."""
    db, now = run_days(lambda tr, t: discharge(tr, "s1", t, 80.0, shifted(9.6, 80.0), wi=7, protect=2.30))
    c = cell(ch.analyze(db, {"s1": "Seplos 1"}, now), "s1", 8)
    assert c and c["level"] == 2
    assert 11.5 <= c["deficit"] <= 12.5 and not c["deficit_lower"]
    assert c["text"].startswith("Seplos 1 · celula 8 rămâne în urmă: a ajuns la 3,00 V cu 9,6 Ah (12,0 % din "
                                "capacitate) înaintea celorlalte")


def test_deficit_cut_by_protection_is_a_lower_bound():
    """Același 12 %, dar BMS-ul taie la 2,70 V cât celelalte celule sunt încă la ~3,13 V: deficitul e doar o limită de
    jos (~7,5 %), iar abaterea la 3,05 V (~128 mV) contează și ea → cel puțin 🟠, cu „cel puțin” în text."""
    db, now = run_days(lambda tr, t: discharge(tr, "s1", t, 80.0, shifted(9.6, 80.0), wi=7, protect=2.70))
    c = cell(ch.analyze(db, {"s1": "Seplos 1"}, now), "s1", 8)
    assert c and c["level"] >= 1 and c["deficit_lower"] and 6 < c["deficit"] < 9
    assert "cu cel puțin 6,0 Ah (7,5 % din capacitate)" in c["text"]


def test_one_deep_discharge_is_never_red():
    """Trei descărcări în aceeași zi = o singură zi: cel mult 🟠."""
    db = Database(":memory:")
    tr = ch.Tracker(db)
    t = T0
    for k in range(3):
        t = discharge(tr, "s1", t, 80.0, shifted(9.6, 80.0), wi=7, protect=2.30) + 600
    c = cell(ch.analyze(db, {"s1": "Seplos 1"}, T0 + DAY), "s1", 8)
    assert c and c["level"] == 1


def test_deficit_growing_from_one_discharge_to_the_next_is_red():
    db = Database(":memory:")
    tr = ch.Tracker(db)
    for d, ah in enumerate((4.4, 5.2, 6.4)):                     # 5,5 → 6,5 → 8 %: încă sub 10 %, dar crește
        discharge(tr, "s1", T0 + d * DAY, 80.0, shifted(ah, 80.0), wi=2, protect=2.30)
    c = cell(ch.analyze(db, {"s1": "Seplos 1"}, T0 + 3 * DAY), "s1", 3)
    assert c["level"] == 2 and c["deficit_rising"] and "deficitul crește de la o descărcare la alta" in c["text"]


def test_weekly_names_at_most_three_cells():
    db = Database(":memory:")
    tr = ch.Tracker(db)
    for d in range(3):                                            # cinci module, fiecare cu o celulă slabă
        for m in range(5):
            discharge(tr, f"s{m}", T0 + d * DAY, 80.0, shifted(9.6, 80.0), wi=m, protect=2.30)
    n = Notifier({})
    ch.weekly(db, n, {f"s{m}": f"Seplos {m + 1}" for m in range(5)}, T0 + 3 * DAY)
    msg = n.sent[0]["message"]
    assert msg.startswith("🔴 Sănătatea celulelor: ") and msg.count(" · celula ") == 3
    assert "încă" not in msg and msg.endswith("Celelalte, în aplicație.")


def test_chemistry_defaults_to_lifepo4():
    assert ch.chem(None) == ch.chem("LiFePO4") == ch.chem("lfp") == ch.chem("necunoscută") == ch.CHEMS["lifepo4"]
