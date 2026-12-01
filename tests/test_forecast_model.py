"""Prognoza după pana din 29→30.11.2026: panourile înclinate (soare direct + difuz), plafonul zilnic, pornirea din
SOC-ul calculat de Amper, avertizarea din timp (nu o dată pe zi calendaristică), fără „îi lipsesc 0,0 kWh”."""
import json
import math
import time

import pytest

from amper import forecast
from amper.db import Database

LAT, LON = 45.45, 28.0
A_BEAM, B_DIFF = 4.0, 2.0          # panourile „adevărate”: W la 1 W/m² soare direct pe plan / lumină difuză
TILT, AZ = 35, 180
LOAD = 400.0
DAY = 86400
NOW = time.mktime(time.strptime("2026-12-01 08:00", "%Y-%m-%d %H:%M"))
H0 = int(NOW // 3600 * 3600)
CLEAR_DAYS = 9                     # primele 9 din cele 14 zile: senine; restul și viitorul: înnorate


def sky(h: int):
    """(ghi, dni, dhi) pentru ora care începe la h: senin în primele zile, acoperit după."""
    u = forecast.sun_vec(h + 1800, LAT, LON)[2]
    if u <= 0.02:
        return 0.0, 0.0, 0.0
    if h < H0 - (14 - CLEAR_DAYS) * DAY:
        dni, dhi = 900 * math.exp(-0.2 / u), 60 + 40 * u
    else:
        dni, dhi = 0.0, 300 * u
    return dni * u + dhi, dni, dhi


def true_pv(h: int) -> float:
    ghi, dni, dhi = sky(h)
    sv = forecast.sun_vec(h + 1800, LAT, LON)
    return A_BEAM * dni * forecast._beam_factor(sv, TILT, AZ) + B_DIFF * dhi


def make_db(tmp_path):
    """Zilele senine: bateria plină la amiază → PV tăiat la consum, bateria nu primește (ca 17–25.11)."""
    db = Database(str(tmp_path / "a.db"))
    for t in range(H0 - 14 * DAY, H0, 300):
        h = t // 3600 * 3600
        pv, u = true_pv(h), forecast.sun_vec(h + 1800, LAT, LON)[2]
        clipped = h < H0 - (14 - CLEAR_DAYS) * DAY and u > 0.3
        seen = min(pv, LOAD) if clipped else pv
        bat = 0.0 if clipped else seen - LOAD
        db.conn.execute("INSERT INTO inverter_5m (ts, device, pv_power, load_power) VALUES (?,?,?,?)",
                        (t, "inv", seen, LOAD))
        db.conn.execute("INSERT INTO pack_5m (ts, device, soc, power) VALUES (?,?,?,?)",
                        (t, "p1", 98 if clipped else 70, bat))
    return db


def fetch(url):
    times = list(range(H0 - 14 * DAY + 3600, H0 + 3 * DAY, 3600))
    rows = [sky(t - 3600) for t in times]
    return {"hourly": {"time": times, "shortwave_radiation": [r[0] for r in rows],
                       "direct_normal_irradiance": [r[1] for r in rows], "diffuse_radiation": [r[2] for r in rows],
                       "cloud_cover": [90] * len(times)}}


def setup(tmp_path, **kw):
    db = make_db(tmp_path)
    forecast.save_settings(db, {"enabled": True, "notify": True, "lat": LAT, "lon": LON, **kw})
    return db


def day_true(day: str) -> float:
    return sum(true_pv(h) for h in range(H0 - 14 * DAY, H0 + 3 * DAY, 3600) if forecast._day_key(h) == day) / 1000


def test_sun_position_at_noon():
    # amiaza solară la 28° E ≈ 10:08 UTC; înălțimea ≈ 90 − 45,45 − 21,7 ≈ 22,9°
    e, n, u = forecast.sun_vec(1796033280, LAT, LON)        # 2026-11-30 10:08 UTC
    assert math.degrees(math.asin(u)) == pytest.approx(22.9, abs=0.6)
    assert abs(e) < 0.05 and n < 0                               # spre sud


def test_clear_mornings_do_not_inflate_a_cloudy_day(tmp_path):
    db = setup(tmp_path)
    rep = forecast.build(db, {"kwh": 8, "capacity_kwh": 16, "soc": 50}, fetch, NOW)
    cal = rep["calibration"]
    assert cal["mode"] == "split" and cal["hours"] >= 12
    tomorrow = forecast._day_key(NOW + DAY)
    pred = next(d for d in rep["days"] if d["day"] == tomorrow)["pv_kwh"]
    real = day_true(tomorrow)
    assert pred == pytest.approx(real, rel=0.25), (pred, real)
    # vechiul model (un raport învățat din diminețile senine, pe radiația totală) dădea de câteva ori mai mult
    old = [o["pv"] / sky(h)[0] for h, o in db.hourly(H0 - 14 * DAY, H0).items()
           if sky(h)[0] >= 150 and o.get("soc", 0) < 95]
    old_k = sorted(old)[len(old) // 2]
    old_pred = sum(old_k * sky(h)[0] for h in range(H0, H0 + 3 * DAY, 3600)
                   if forecast._day_key(h) == tomorrow) / 1000
    assert old_pred > 2 * real


def test_clipped_hours_are_left_out_even_with_a_wrong_soc(tmp_path):
    """Orele cu PV tăiat se recunosc după puterea bateriei, nu după SOC-ul din BMS (nesigur)."""
    db = make_db(tmp_path)
    db.conn.execute("UPDATE pack_5m SET soc = 60")              # BMS-ul crede că bateria e la 60 %
    forecast.save_settings(db, {"enabled": True, "lat": LAT, "lon": LON})
    hist = db.hourly(H0 - 14 * DAY, H0)
    rad = forecast._by_hour(_cache(fetch))
    cal = forecast.calibrate(hist, rad, LAT, LON)
    clear_noon = [h for h in hist if h < H0 - 5 * DAY and forecast.sun_vec(h + 1800, LAT, LON)[2] > 0.3]
    pv = forecast.pv_hours(cal, rad, LAT, LON)
    assert sum(pv[h] for h in clear_noon) == pytest.approx(sum(true_pv(h) for h in clear_noon), rel=0.2)


def _cache(f):
    h = f("")["hourly"]
    return dict(time=h["time"], rad=h["shortwave_radiation"], cloud=h["cloud_cover"],
                dni=h["direct_normal_irradiance"], dhi=h["diffuse_radiation"])


def test_day_is_capped_at_the_best_recent_day(tmp_path):
    db = setup(tmp_path)
    hist = db.hourly(H0 - 14 * DAY, H0)
    rad = forecast._by_hour(_cache(fetch))
    cal = forecast.calibrate(hist, rad, LAT, LON)
    assert cal["day_max"]
    for h in rad:                                                # un viitor imposibil de senin și luminos
        if h >= H0:
            rad[h] = dict(ghi=1000, dni=1000, dhi=200, cloud=0)
    pv = forecast.pv_hours(cal, rad, LAT, LON)
    for d in {forecast._day_key(h) for h in rad if h >= H0 + DAY}:
        tot = sum(v for h, v in pv.items() if forecast._day_key(h) == d) / 1000
        assert tot <= cal["day_max"] * forecast.DAY_CAP + 0.01


def test_accuracy_of_the_past_days(tmp_path):
    db = setup(tmp_path)
    yesterday = forecast._day_key(NOW - DAY)
    db.set_meta(forecast.LOG, json.dumps({yesterday: 9.9}))      # ce prognozase Pi-ul cu o zi înainte
    db.conn.execute("INSERT INTO energy_daily (day, device, pv_kwh) VALUES (?, 'inv', 2.6)", (yesterday,))
    rep = forecast.build(db, {"kwh": 8, "capacity_kwh": 16, "soc": 50}, fetch, NOW)
    row = next(r for r in rep["accuracy"] if r["day"] == yesterday)
    assert row["ahead"] == 9.9 and row["real"] == 2.6 and row["model"] == pytest.approx(day_true(yesterday), rel=0.25)
    assert json.loads(db.get_meta(forecast.LOG))[forecast._day_key(NOW + DAY)] > 0   # mâine, păstrată


# ---------------- avertizarea ----------------
class N:
    def __init__(self):
        self.sent = []

    def send(self, msg, **k):
        self.sent.append(msg)


def at(day, hm):
    return time.mktime(time.strptime(f"2026-{day} {hm}", "%Y-%m-%d %H:%M"))


T18 = int(at("11-29", "18:00"))


def cloudy(h: int, scale: float = 1.0) -> float:
    """Lumina difuză a unei zile acoperite (W/m²); `scale` < 1 = și mai întunecat."""
    u = forecast.sun_vec(h + 1800, LAT, LON)[2]
    return 300 * u * scale if u > 0.02 else 0.0


def night_db(tmp_path, name="n.db", **kw):
    """Istoric cu zile acoperite (PV = 2 × lumina difuză, consum 400 W, nimic tăiat)."""
    db = Database(str(tmp_path / name))
    for t in range(T18 - 14 * DAY, T18, 300):
        pv = B_DIFF * cloudy(t // 3600 * 3600)
        db.conn.execute("INSERT INTO inverter_5m (ts, device, pv_power, load_power) VALUES (?,?,?,?)",
                        (t, "inv", pv, LOAD))
        db.conn.execute("INSERT INTO pack_5m (ts, device, soc, power) VALUES (?,?,?,?)", (t, "p1", 50, pv - LOAD))
    forecast.save_settings(db, {"enabled": True, "notify": True, "lat": LAT, "lon": LON, "min_soc": 20, **kw})
    return db


def dark(url):
    """Vremea: istoricul ca mai sus, viitorul aproape fără lumină."""
    times = list(range(T18 - 14 * DAY + 3600, T18 + 6 * DAY, 3600))
    dhi = [cloudy(t - 3600, 1.0 if t <= T18 else 0.05) for t in times]
    return {"hourly": {"time": times, "shortwave_radiation": dhi, "direct_normal_irradiance": [0.0] * len(times),
                       "diffuse_radiation": dhi, "cloud_cover": [100] * len(times)}}


def bank(kwh):
    return {"kwh": kwh, "capacity_kwh": 16, "soc": kwh / 16 * 100}


def test_warning_in_the_evening_for_the_night(tmp_path, monkeypatch):
    db = night_db(tmp_path)
    n = N()
    # 18:00, 6 kWh: cu 0,43 kWh/h ajunge la prag (3,2 kWh) pe la 00:30 — avertizarea pleacă acum, nu la miezul nopții
    rep = forecast.check(db, n, bank(6.0), dark, at("11-29", "18:00"))
    assert rep and len(n.sent) == 1 and "sub 20 %" in n.sent[0] and "0,0 kWh" not in n.sent[0]
    # aceeași situație la 19:00: nimic nou
    assert forecast.check(db, n, bank(5.6), dark, at("11-29", "19:00")) is None and len(n.sent) == 1
    # mai rău (lipsesc mult mai mulți kWh, prag mai devreme), la 21:00: încă o avertizare, spusă ca atare
    assert forecast.check(db, n, bank(3.6), dark, at("11-29", "21:00"))
    assert len(n.sent) == 2 and n.sent[1].startswith("⛅ Mai rău decât la avertizarea de la 18:00")


def test_quiet_hours_and_a_new_night(tmp_path):
    db = night_db(tmp_path)
    n = N()
    assert forecast.check(db, n, bank(6.0), dark, at("11-29", "23:00")) is None and n.sent == []   # 22–7: liniște
    db2 = night_db(tmp_path, name="q.db", quiet_from=0, quiet_to=0)
    assert forecast.quiet(at("11-29", "23:00"), forecast.settings(db2)) is False
    # avertizarea de la 03:19 (ca pe 29.11) nu oprește avertizarea de seară pentru noaptea următoare
    db.set_meta(forecast.NOTIFIED, json.dumps(dict(at=at("11-29", "03:19"), low_ts=at("11-29", "03:19"), need=0.4)))
    assert forecast.check(db, n, bank(6.0), dark, at("11-29", "18:00")) and len(n.sent) == 1


def test_old_notified_day_is_ignored(tmp_path):
    db = night_db(tmp_path)
    db.set_meta(forecast.NOTIFIED, "2026-11-29")                 # formatul de dinainte (doar ziua)
    n = N()
    assert forecast.check(db, n, bank(6.0), dark, at("11-29", "18:00")) and len(n.sent) == 1


def test_touching_the_threshold_is_not_a_shortage():
    """Coborârea doar până la prag (lipsă < 0,1 kWh) nu mai dă „îi lipsesc cam 0,0 kWh”."""
    now = at("11-29", "03:00")
    pts = [dict(ts=now + i * 3600, pv=0, load=400, kwh=3.25 - 0.02 * i, soc=(3.25 - 0.02 * i) / 16 * 100)
           for i in range(5)]
    sm = forecast.summarize(now, pts, 20, 16)
    assert sm["low"] is None and sm["need_kwh"] == 0.0
    pts.append(dict(ts=now + 6 * 3600, pv=0, load=400, kwh=3.0, soc=18.75))
    sm = forecast.summarize(now, pts, 20, 16)
    assert sm["low"] is pts[-1] and sm["need_kwh"] == 0.2
    a = forecast.advice(sm, 20, now, pts)
    assert "0,2 kWh" in a["text"]


def test_quiet_hours_are_checked(tmp_path):
    db = night_db(tmp_path)
    with pytest.raises(ValueError):
        forecast.save_settings(db, {"quiet_from": 24})
    s = forecast.save_settings(db, {"quiet_from": 23, "quiet_to": 6})
    assert forecast.quiet(at("11-29", "23:30"), s) and forecast.quiet(at("11-29", "05:59"), s)
    assert not forecast.quiet(at("11-29", "06:00"), s) and not forecast.quiet(at("11-29", "22:59"), s)


# ---------------- punctul de pornire ----------------
def test_forecast_starts_from_the_amper_soc():
    from amper.config import DEFAULTS, _merge
    from amper.drivers.simulator import SimWorld
    from amper.engine import Engine
    from amper.notify import Notifier
    SimWorld._instance = None
    eng = Engine(_merge(DEFAULTS, {"database": ":memory:", "devices": [
        {"id": "s2", "name": "Seplos 2", "type": "sim_daly", "capacity_ah": 100, "nominal_voltage": 51.2}]}),
        Database(":memory:"), Notifier({}))
    st = eng.devices["s2"]
    st.mark_ok(st.driver.read())
    st.reading.soc = 38.0                                       # BMS-ul: 38 %
    eng.set_soc_source("bms")                                   # pe ecran: SOC-ul din BMS
    eng.soc.st["s2"] = dict(ah_out=88.0, anchored=True)         # Amper: 12 %
    b = eng.forecast_bank()
    assert b["soc"] == pytest.approx(12, abs=0.5) and b["basis"] == "amper"
    assert eng.bank()["soc"] == pytest.approx(38, abs=0.5)      # ecranul rămâne cum l-a ales utilizatorul
    eng.soc.st["s2"].update(ah_out=20.0, mismatch={"why": "test"})   # Amper 80 %, BMS 38 %, nepotrivire: minimul
    b = eng.forecast_bank()
    assert b["soc"] == pytest.approx(38, abs=0.5) and b["basis"] == "mixed"
