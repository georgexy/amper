"""Prognoza pentru următoarele 2 zile: cât produc panourile, cât se consumă, unde ajunge bateria și dacă trebuie
pornit generatorul (cerută 2026-11-19).

- Vremea: Open-Meteo (fără cont, fără cheie). Pi-ul trimite doar coordonatele localității alese de utilizator.
  `shortwave_radiation` (W/m², media orei care se termină la ora din listă), 14 zile în urmă + 3 înainte.
- Cât produc panourile la o anumită radiație NU se cere utilizatorului: Pi-ul învață din ultimele 14 zile
  (`calibrate`). Radiația de la Open-Meteo e pe orizontală, iar panourile sunt înclinate: pe cer senin, cu soarele
  jos (iarna, dimineața), ele prind mult mai mult decât orizontala, pe cer acoperit aproape la fel de puțin. Un singur
  raport PV / radiație nu merge (2026-11-29: învățat 6,8 din dimineți senine, real 1–3 pe nori → ~8 kWh prognozați,
  2,6 kWh reali). Așa că modelul e PV = a · (soarele direct pe planul panourilor) + b · (lumina difuză), cu poziția
  soarelui calculată pentru localitate și orientarea panourilor (înclinare, direcție) aleasă pe cea care explică cel
  mai bine orele trecute; a, b prin cele mai mici pătrate, zilele recente cântărind mai mult. Orele în care PV-ul a
  fost probabil tăiat (bateria nu primea, iar panourile acopereau doar consumul) nu intră. Producția pe o zi e
  plafonată la cea mai bună zi din ultimele 14 × `DAY_CAP`.
- Consumul: media fiecărei ore din zi în ultimele 14 zile (`load_profile`).
- Simularea (`project`): oră cu oră, de acum 48 de ore înainte, plecând de la energia din bancă (kWh, pe tensiunea
  nominală, ca pe ecranul principal). Consumul trece prin invertor (randament `INV_EFF`), surplusul se încarcă în
  bancă (`CHG_EFF`) până la plin.
- Punctul de plecare: energia după SOC-ul calculat de Amper (nu cel din BMS, care poate rămâne sus când modulul e
  aproape gol), iar la o nepotrivire BMS–Amper cel mai mic dintre ele; pe capacitatea reală (învățată), deci pragul
  e din energia utilizabilă reală (`Engine.forecast_bank`).
- Notificarea (`check`): când bateria ar coborî sub prag în următoarele 24 de ore, cât mai devreme (nu în orele de
  liniște); din nou doar dacă se agravează (mai devreme cu cel puțin o oră sau lipsesc mult mai mulți kWh).
"""
from __future__ import annotations

import json
import logging
import math
import statistics
import time
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

API = "https://api.open-meteo.com/v1/forecast"
GEO = "https://geocoding-api.open-meteo.com/v1/search"
META = "forecast"                   # setările: localitatea, pragul, notificarea (JSON în tabela meta)
CACHE = "forecast_weather"          # ultima prognoză descărcată
NOTIFIED = "forecast_notified"      # ultima avertizare (JSON: când, pentru ce oră, câți kWh lipseau)
LOG = "forecast_log"                # prognoza pentru fiecare zi, făcută cu o zi înainte: {zi: kWh}
REFRESH_S = 2 * 3600                # vremea se cere din nou după 2 ore
STALE_S = 24 * 3600                 # peste atât, prognoza veche nu mai e folosită
PAST_DAYS = 14
HORIZON_H = 48
MIN_SUN = 150                       # W/m²: ore cu soare destul pentru estimarea aproximativă de început
MIN_RAD = 50                        # W/m²: orele folosite la învățare (și cele cu nori, nu doar cele senine)
FULL_SOC = 95                       # fără puterea bateriei: peste atât, PV-ul poate fi tăiat → ora nu intră
MIN_CAL_HOURS = 12                  # sub atâtea ore bune, nu avem încă o estimare a panourilor
HALF_LIFE_D = 7                     # zilele de acum 7 zile cântăresc pe jumătate la învățare
DAY_CAP = 1.2                       # producția pe o zi: cel mult cea mai bună zi din ultimele 14 × atât
TILTS = (15, 25, 35, 45, 55, 65)    # orientările încercate (grade; direcția: 90 = est, 180 = sud, 270 = vest)
AZIMUTHS = (90, 120, 150, 180, 210, 240, 270)
TOL_KWH = 0.1                       # sub atâta lipsă, bateria „atinge” doar pragul (fără „îi lipsesc 0,0 kWh”)
QUIET = (22, 7)                     # orele de liniște implicite: fără avertizări între 22 și 7
REPEAT_S = 2 * 3600                 # o avertizare nouă pentru aceeași situație: doar dacă s-a agravat și după 2 h
EPISODE_S = 18 * 3600               # după atât, o situație nouă (altă noapte)
INV_EFF = 0.92                      # consumul casei, văzut din baterie (pierderile invertorului)
CHG_EFF = 0.97
# enabled = „Prognoză producție solară” pornită; notify = „Alerte generator” (cerute 2026-11-23: nu toată lumea are
# generator; cine are rețea nu are nevoie de ele). Ambele oprite pe un Pi nou.
DEFAULTS = {"enabled": False, "place": None, "lat": None, "lon": None, "min_soc": 20, "notify": False,
            "quiet_from": QUIET[0], "quiet_to": QUIET[1]}


def _fetch(url: str, timeout: float = 20) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "amper"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(data.get("reason") or "eroare")
    return data


# ---------------- setări ----------------
def settings(db) -> dict:
    try:
        s = json.loads(db.get_meta(META) or "{}")
    except ValueError:
        s = {}
    out = {**DEFAULTS, **{k: v for k, v in s.items() if k in DEFAULTS}}
    if "enabled" not in s and s.get("lat") is not None:      # configurată înainte de 1.0.0-beta.28: rămâne cum era
        out["enabled"] = True
        out["notify"] = bool(s.get("notify", True))
    return out


def save_settings(db, upd: dict) -> dict:
    s = settings(db)
    if "lat" in upd or "lon" in upd:
        lat, lon = float(upd.get("lat")), float(upd.get("lon"))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Coordonate greșite.")
        s.update(lat=round(lat, 3), lon=round(lon, 3), place=str(upd.get("place") or "")[:80] or None)
    if "min_soc" in upd:
        v = int(upd["min_soc"])
        if not 5 <= v <= 80:
            raise ValueError("Pragul trebuie să fie între 5 și 80 %.")
        s["min_soc"] = v
    if "notify" in upd:
        s["notify"] = bool(upd["notify"])
    if "enabled" in upd:
        s["enabled"] = bool(upd["enabled"])
    for k in ("quiet_from", "quiet_to"):             # orele de liniște (egale = fără)
        if k in upd:
            v = int(upd[k])
            if not 0 <= v <= 23:
                raise ValueError("Ora trebuie să fie între 0 și 23.")
            s[k] = v
    db.set_meta(META, json.dumps(s))
    return s


def places(query: str, fetch=_fetch, lang: str = "ro") -> list[dict]:
    """Căutarea localității (Open-Meteo geocoding): primele 6 potriviri."""
    q = (query or "").strip()
    if len(q) < 2:
        return []
    d = fetch(f"{GEO}?{urllib.parse.urlencode({'name': q, 'count': 6, 'language': lang, 'format': 'json'})}")
    out = []
    for r in d.get("results") or []:
        region = ", ".join(x for x in (r.get("admin1"), r.get("country")) if x)
        out.append(dict(name=r.get("name"), region=region, lat=r.get("latitude"), lon=r.get("longitude")))
    return out


# ---------------- vremea ----------------
def weather(db, s: dict, fetch=_fetch, now: float | None = None, allow_fetch: bool = True) -> dict:
    """Radiația pe ore {ora (secunde, sfârșitul orei): W/m²}, din cache dacă e proaspătă. Ridică eroare doar dacă
    nu există nici o prognoză folosibilă. `allow_fetch=False`: doar din cache (graficele, casa 3D)."""
    now = now or time.time()
    try:
        c = json.loads(db.get_meta(CACHE) or "{}")
    except ValueError:
        c = {}
    same = c.get("lat") == s["lat"] and c.get("lon") == s["lon"]
    # "code": prognoza cu ploaie/ninsoare (beta.25); "dni": cu soarele direct și lumina difuză (beta.30)
    if same and "code" in c and "dni" in c and now - c.get("at", 0) < REFRESH_S:
        return c
    if not allow_fetch:
        if same and now - c.get("at", 0) < STALE_S:
            return c
        raise RuntimeError("fără prognoză descărcată")
    q = dict(latitude=s["lat"], longitude=s["lon"],
             hourly="shortwave_radiation,direct_normal_irradiance,diffuse_radiation,cloud_cover,weather_code,"
                    "precipitation,snowfall,snow_depth",
             past_days=PAST_DAYS, forecast_days=3, timezone="GMT", timeformat="unixtime")
    try:
        d = fetch(f"{API}?{urllib.parse.urlencode(q)}")
        h = d["hourly"]
        none = [None] * len(h["time"])
        c = dict(lat=s["lat"], lon=s["lon"], at=now, time=h["time"], rad=h["shortwave_radiation"],
                 cloud=h.get("cloud_cover") or none, code=h.get("weather_code") or none,
                 precip=h.get("precipitation") or none, snowfall=h.get("snowfall") or none,
                 snow_depth=h.get("snow_depth") or none, dni=h.get("direct_normal_irradiance") or none,
                 dhi=h.get("diffuse_radiation") or none)
        db.set_meta(CACHE, json.dumps(c))
        return c
    except Exception as e:
        log.warning("prognoza: vremea nu s-a putut descărca (%s)", e)
        if same and now - c.get("at", 0) < STALE_S:
            return dict(c, stale=str(e))
        raise RuntimeError(f"Prognoza meteo nu s-a putut descărca ({e}).")


def _by_hour(w: dict) -> dict[int, dict]:
    """{începutul orei: {ghi, dni, dhi, cloud}}. Open-Meteo dă media orei care SE TERMINĂ la ora din listă."""
    n = len(w["time"])
    col = lambda k: w.get(k) or [None] * n
    return {int(t) - 3600: dict(ghi=r, cloud=c, dni=dn, dhi=df)
            for t, r, c, dn, df in zip(w["time"], w["rad"], col("cloud"), col("dni"), col("dhi")) if r is not None}


# ---------------- soarele ----------------
def sun_vec(ts: float, lat: float, lon: float) -> tuple[float, float, float]:
    """Direcția soarelui (est, nord, sus), vector unitar, la momentul `ts` (UTC), pentru localitate. Formulele
    aproximative ale almanahului (precizie ~0,01°), destul pentru o oră de producție."""
    d = ts / 86400 - 10957.5                                    # zile de la J2000
    g = math.radians((357.529 + 0.98560028 * d) % 360)
    q = (280.459 + 0.98564736 * d) % 360
    lam = math.radians(q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    eps = math.radians(23.439 - 0.00000036 * d)
    ra = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    dec = math.asin(math.sin(eps) * math.sin(lam))
    gmst = (18.697374558 + 24.06570982441908 * d) % 24
    ha = math.radians(gmst * 15 + lon) - ra
    la = math.radians(lat)
    east = -math.cos(dec) * math.sin(ha)
    north = math.sin(dec) * math.cos(la) - math.cos(dec) * math.cos(ha) * math.sin(la)
    up = math.sin(dec) * math.sin(la) + math.cos(dec) * math.cos(ha) * math.cos(la)
    return east, north, up


def _beam_factor(sv: tuple, tilt: float, az: float) -> float:
    """cos(unghiul dintre soare și normala panoului), 0 dacă soarele e sub orizont sau în spatele panoului."""
    e, n, u = sv
    if u <= 0.02:
        return 0.0
    t, a = math.radians(tilt), math.radians(az)
    return max(0.0, e * math.sin(t) * math.sin(a) + n * math.sin(t) * math.cos(a) + u * math.cos(t))


def _suns(hours, lat, lon) -> dict[int, tuple]:
    return {h: sun_vec(h + 1800, lat, lon) for h in hours}


# ---------------- ce am învățat din ultimele zile ----------------
def _limited(o: dict) -> bool:
    """Ora în care PV-ul a fost probabil tăiat de invertor: bateria nu primea și panourile acopereau doar consumul.
    Fără puterea bateriei: după SOC (≥ 95 %; SOC-ul din BMS e însă nesigur, de aceea puterea e preferată)."""
    pv, bat, load = o.get("pv") or 0.0, o.get("bat"), o.get("load")
    if bat is not None:
        if bat > max(150.0, 0.1 * pv):                       # bateria se încarcă: PV-ul e folosit tot
            return False
        if load is not None and pv < 0.8 * load:             # casa ia tot ce produc panourile (și mai mult)
            return False
        return True
    return o.get("soc") is not None and o["soc"] >= FULL_SOC


def _fit2(rows: list[tuple]) -> tuple[float, float, float]:
    """y ≈ a·B + b·D, a, b ≥ 0, cu ponderi: (a, b, eroarea pătratică ponderată). rows = (B, D, y, w)."""
    sbb = sum(w * x * x for x, _, _, w in rows)
    sdd = sum(w * d * d for _, d, _, w in rows)
    sbd = sum(w * x * d for x, d, _, w in rows)
    sby = sum(w * x * y for x, _, y, w in rows)
    sdy = sum(w * d * y for _, d, y, w in rows)
    sse = lambda a, b: sum(w * (y - a * x - b * d) ** 2 for x, d, y, w in rows)
    cands = []
    det = sbb * sdd - sbd * sbd
    if det > 1e-9 * max(1.0, sbb * sdd):
        a, b = (sby * sdd - sdy * sbd) / det, (sdy * sbb - sby * sbd) / det
        if a >= 0 and b >= 0:
            cands.append((a, b))
    if sbb > 0:
        cands.append((max(0.0, sby / sbb), 0.0))
    if sdd > 0:
        cands.append((0.0, max(0.0, sdy / sdd)))
    if not cands:
        return 0.0, 0.0, float("inf")
    return min(((a, b, sse(a, b)) for a, b in cands), key=lambda x: x[2])


def calibrate(hist: dict[int, dict], rad: dict[int, dict], lat: float | None = None, lon: float | None = None) -> dict:
    """Cât produc panourile (W) la vremea dată, învățat din istoric (vezi docstring-ul modulului).

    `mode` = "split" (soare direct + difuz, cu orientarea învățată) sau "ghi" (un singur raport pe radiația
    totală, când prognoza nu are componentele). `k` = W de PV la 1 W/m² în medie pe orele învățate (afișare).
    Până sunt destule ore (`MIN_CAL_HOURS`), o estimare aproximativă din orele cu soare (percentila 90 a raportului),
    marcată `approx`. `pv_max` = cel mai mare PV văzut pe o oră; `day_max` = cea mai bună zi (kWh)."""
    pv_max = max((o.get("pv") or 0 for o in hist.values()), default=0)
    out = dict(k=None, mode="ghi", a=None, b=None, tilt=None, az=None, hours=0, pv_max=pv_max, day_max=None,
               approx=False)
    ref = max(hist, default=0)
    train, every = [], []
    for h, o in hist.items():
        x = rad.get(h)
        if not x or x["ghi"] is None or x["ghi"] < MIN_RAD or o.get("pv") is None:
            continue
        if x["ghi"] >= MIN_SUN:
            every.append(o["pv"] / x["ghi"])
        if not _limited(o):
            train.append((h, x, o["pv"], 0.5 ** ((ref - h) / (HALF_LIFE_D * 86400))))
    out["hours"] = len(train)
    if len(train) < MIN_CAL_HOURS:
        if len(every) >= MIN_CAL_HOURS // 2:
            every.sort()
            out.update(k=every[int(0.9 * (len(every) - 1))], approx=True)
        return out
    split = lat is not None and lon is not None and all(x["dni"] is not None and x["dhi"] is not None
                                                        for _, x, _, _ in train)
    if split:
        suns = _suns([h for h, *_ in train], lat, lon)
        best = None
        for tilt in TILTS:
            for az in AZIMUTHS:
                rows = [(x["dni"] * _beam_factor(suns[h], tilt, az), x["dhi"], y, w) for h, x, y, w in train]
                a, b, err = _fit2(rows)
                if best is None or err < best[2]:
                    best = (a, b, err, tilt, az)
        a, b, _, tilt, az = best
        out.update(mode="split", a=a, b=b, tilt=tilt, az=az)
    else:
        sw = sum(w * x["ghi"] ** 2 for _, x, _, w in train)
        out["b"] = sum(w * x["ghi"] * y for _, x, y, w in train) / sw if sw else 0.0
    pred = sum(_raw_pv(out, h, x, lat, lon) for h, x, _, _ in train)
    out["k"] = pred / sum(x["ghi"] for _, x, _, _ in train)
    out["day_max"] = _best_day(hist, rad, out, lat, lon)
    return out


def _best_day(hist: dict[int, dict], rad: dict[int, dict], cal: dict, lat, lon) -> float | None:
    """Cea mai bună zi din istoric (kWh), ca plafon al prognozei. Orele cu PV tăiat (bateria plină) se socotesc
    cu cât ar fi putut da panourile după model: altfel o zi senină cu bateria plină (5,5 kWh văzuți, 2026-11) ar
    plafona și ziua senină în care bateria e goală și ia tot. Doar zilele cu cel puțin 20 de ore de date; cel
    puțin 3 zile."""
    days: dict[str, list] = {}
    for h, o in hist.items():
        if o.get("pv") is None:
            continue
        v = o["pv"]
        if _limited(o) and rad.get(h):
            v = max(v, _raw_pv(cal, h, rad[h], lat, lon))
        days.setdefault(_day_key(h), []).append(v)
    full = [sum(v) / 1000 for v in days.values() if len(v) >= 20]
    return max(full) if len(full) >= 3 else None


def _raw_pv(cal: dict, h: int, x: dict, lat, lon, sun=None) -> float:
    """PV-ul modelului pentru o oră (W), fără plafoane."""
    if x.get("ghi") is None:
        return 0.0
    if cal["mode"] == "split" and x.get("dni") is not None and x.get("dhi") is not None:
        sv = sun or sun_vec(h + 1800, lat, lon)
        return cal["a"] * x["dni"] * _beam_factor(sv, cal["tilt"], cal["az"]) + cal["b"] * x["dhi"]
    if cal["mode"] == "ghi" and cal.get("b") is not None and not cal["approx"]:
        return cal["b"] * x["ghi"]
    return (cal["k"] or 0.0) * x["ghi"]


def pv_hours(cal: dict, rad: dict[int, dict], lat=None, lon=None) -> dict[int, float]:
    """Producția prognozată pe fiecare oră din `rad` (W): modelul, plafonat pe oră (cel mai mare PV văzut × 1,15)
    și pe zi (cea mai bună zi din ultimele 14 × `DAY_CAP`)."""
    if cal["k"] is None:
        return {}
    cap_h = cal["pv_max"] * 1.15 if cal["pv_max"] else None
    out = {}
    for h, x in rad.items():
        pv = _raw_pv(cal, h, x, lat, lon)
        out[h] = min(pv, cap_h) if cap_h else pv
    if cal.get("day_max"):
        tot: dict[str, float] = {}
        for h, pv in out.items():
            tot[_day_key(h)] = tot.get(_day_key(h), 0.0) + pv / 1000
        lim = cal["day_max"] * DAY_CAP
        for h in out:
            t = tot[_day_key(h)]
            if t > lim:
                out[h] *= lim / t
    return out


def load_profile(hist: dict[int, dict]) -> dict:
    """Consumul mediu (W) pe fiecare oră din zi (ora locală) și câte zile de date sunt."""
    by: dict[int, list] = {}
    days = set()
    for h, o in hist.items():
        if o.get("load") is None:
            continue
        lt = time.localtime(h)
        by.setdefault(lt.tm_hour, []).append(o["load"])
        days.add((lt.tm_year, lt.tm_yday))
    if not by:
        return dict(w={}, days=0, avg=None)
    avg = statistics.mean(v for vals in by.values() for v in vals)
    return dict(w={hr: statistics.mean(v) for hr, v in by.items()}, days=len(days), avg=avg)


# ---------------- simularea ----------------
def project(now: float, kwh: float, cap_kwh: float, pv: dict[int, float], prof: dict, rad: dict[int, dict],
            hours: int = HORIZON_H) -> list[dict]:
    """Ora cu ora: energia din bancă (kWh) și SOC-ul. Primul punct = acum, apoi sfârșitul fiecărei ore.
    `pv` = producția prognozată pe ore (`pv_hours`)."""
    e = max(0.0, min(kwh, cap_kwh))
    soc = lambda: round(e / cap_kwh * 100, 1) if cap_kwh else None
    pts = [dict(ts=int(now), pv=None, load=None, cloud=None, kwh=round(e, 3), soc=soc())]
    h0 = int(now // 3600 * 3600)
    for i in range(hours):
        start, end = h0 + i * 3600, h0 + (i + 1) * 3600
        frac = (end - max(now, start)) / 3600
        p = pv.get(start, 0.0)
        cloud = (rad.get(start) or {}).get("cloud")
        load = prof["w"].get(time.localtime(start).tm_hour, prof["avg"] or 0.0)
        net = (p - load / INV_EFF) * frac / 1000          # kWh în ora asta (sau partea rămasă din ea)
        e = min(cap_kwh, e + net * CHG_EFF) if net > 0 else max(0.0, e + net)
        pts.append(dict(ts=end, pv=round(p), load=round(load), cloud=cloud, kwh=round(e, 3), soc=soc()))
    return pts


def _day_key(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def summarize(now: float, pts: list[dict], min_soc: float, cap_kwh: float) -> dict:
    """Pe zile (azi, mâine, poimâine) + sfatul pentru generator."""
    days: dict[str, dict] = {}
    prev = now
    for p in pts:
        hours = (p["ts"] - prev) / 3600
        prev = p["ts"]
        d = days.setdefault(_day_key(p["ts"] - 1), dict(pv_kwh=0.0, load_kwh=0.0, min_soc=None, min_at=None,
                                                         end_soc=None))
        if p["pv"] is not None:
            d["pv_kwh"] += p["pv"] * hours / 1000
            d["load_kwh"] += p["load"] * hours / 1000
        if p["soc"] is not None and (d["min_soc"] is None or p["soc"] < d["min_soc"]):
            d.update(min_soc=p["soc"], min_at=p["ts"])
        d["end_soc"] = p["soc"]
    out_days = []
    for k, d in sorted(days.items())[:3]:
        out_days.append(dict(day=k, pv_kwh=round(d["pv_kwh"], 1), load_kwh=round(d["load_kwh"], 1),
                             min_soc=d["min_soc"], min_at=d["min_at"], end_soc=d["end_soc"]))
    # sub prag = lipsesc cel puțin TOL_KWH (2026-11-29: „îi lipsesc cam 0,0 kWh” când bateria doar atingea pragul)
    if cap_kwh:
        floor = min_soc / 100 * cap_kwh
        low = next((p for p in pts if p["kwh"] is not None and p["kwh"] < floor - TOL_KWH), None)
    else:
        low = next((p for p in pts if p["soc"] is not None and p["soc"] < min_soc), None)
    lowest = min((p for p in pts if p["soc"] is not None), key=lambda p: p["soc"], default=None)
    need = 0.0
    if low and cap_kwh:
        need = max(min_soc / 100 * cap_kwh - p["kwh"] for p in pts)
    return dict(days=out_days, low=low, lowest=lowest, need_kwh=round(max(TOL_KWH, need), 1) if low else 0.0)


def _when(ts: float, now: float) -> tuple[str, str]:
    """(„azi” / „mâine” / „poimâine” / data, „HH:MM”)."""
    day = lambda x: time.mktime(time.strptime(_day_key(x), "%Y-%m-%d"))
    word = {0: "azi", 1: "mâine", 2: "poimâine"}.get(round((day(ts) - day(now)) / 86400),
                                                     time.strftime("%d.%m", time.localtime(ts)))
    return word, time.strftime("%H:%M", time.localtime(ts))


def _kwh(v: float) -> str:
    return f"{v:.1f}".replace(".", ",")


def advice(sm: dict, min_soc: float, now: float, pts: list[dict], generator: bool = True) -> dict:
    low, lowest = sm["low"], sm["lowest"]
    if not generator:                         # fără generator (rețea / nimic): doar unde ajunge bateria
        if lowest:
            w, hm = _when(lowest["ts"], now)
            return dict(level="info", at=lowest["ts"], text=f"În următoarele 48 de ore bateria coboară cel mai jos "
                                                            f"la {lowest['soc']:.0f} %, {w} la {hm}.")
        return dict(level="none", text="Nu sunt date despre baterie.", at=None)
    if low and low is pts[0]:
        return dict(level="need", at=low["ts"], text=f"Bateria e sub {min_soc:.0f} % acum. Pornește generatorul: ca să "
                                                     f"rămână peste prag îi lipsesc cam {_kwh(sm['need_kwh'])} kWh.")
    if low:
        w, hm = _when(low["ts"], now)
        sw, shm = _when(max(now, low["ts"] - 3600), now)
        go = "acum" if low["ts"] - 3600 <= now else f"până la ora {shm}" + (f" {sw}" if sw != "azi" else "")
        return dict(level="need", at=low["ts"],
                    text=f"Bateria ajunge sub {min_soc:.0f} % {w} la {hm}. Pornește generatorul {go}: "
                         f"îi lipsesc cam {_kwh(sm['need_kwh'])} kWh.")
    if lowest:
        w, hm = _when(lowest["ts"], now)
        return dict(level="ok", at=lowest["ts"], text=f"Nu e nevoie de generator în următoarele 48 de ore. "
                                                      f"Cel mai jos: {lowest['soc']:.0f} %, {w} la {hm}.")
    return dict(level="none", text="Nu sunt date despre baterie.", at=None)


# ---------------- cât de bine a nimerit ----------------
def _log(db) -> dict:
    try:
        v = json.loads(db.get_meta(LOG) or "{}")
    except ValueError:
        v = {}
    return v if isinstance(v, dict) else {}


def _record_ahead(db, pvh: dict[int, float], now: float) -> None:
    """Prognoza pentru mâine (kWh), păstrată cu o zi înainte: se suprascrie până la miezul nopții."""
    day = _day_key(now + 86400)
    vals = [v for h, v in pvh.items() if _day_key(h) == day]
    if len(vals) < 23:
        return
    log_ = _log(db)
    log_[day] = round(sum(vals) / 1000, 1)
    db.set_meta(LOG, json.dumps(dict(sorted(log_.items())[-40:])))


def _real_days(db, day_from: str, day_to: str, hist: dict[int, dict]) -> dict[str, float]:
    """Producția reală pe zile (kWh): din energia zilnică a invertoarelor, altfel din mediile pe ore."""
    out: dict[str, float] = {}
    try:
        with db.lock:
            for day, kwh in db.conn.execute("SELECT day, SUM(pv_kwh) FROM energy_daily WHERE day BETWEEN ? AND ? "
                                            "GROUP BY day", (day_from, day_to)).fetchall():
                if kwh is not None:
                    out[day] = kwh
    except Exception:
        pass
    by: dict[str, list] = {}
    for h, o in hist.items():
        if o.get("pv") is not None:
            by.setdefault(_day_key(h), []).append(o["pv"])
    for day, v in by.items():
        if day_from <= day <= day_to and day not in out and len(v) >= 20:
            out[day] = sum(v) / 1000
    return out


def accuracy(db, hist: dict[int, dict], pvh: dict[int, float], now: float, days: int = 7) -> list[dict]:
    """Zilele trecute: ce prognozase Pi-ul cu o zi înainte (`ahead`, dacă a fost pornit atunci), ce dă modelul de
    acum pe vremea care a fost (`model`) și ce s-a produs (`real`), kWh."""
    today = _day_key(now)
    want = [_day_key(now - i * 86400) for i in range(days, 0, -1)]
    real = _real_days(db, want[0], want[-1], hist)
    model: dict[str, list] = {}
    for h, v in pvh.items():
        model.setdefault(_day_key(h), []).append(v)
    log_ = _log(db)
    out = []
    for d in want:
        if d >= today or d not in real:
            continue
        m = model.get(d) or []
        out.append(dict(day=d, real=round(real[d], 1), ahead=log_.get(d),
                        model=round(sum(m) / 1000, 1) if len(m) >= 23 else None))
    return out


# ---------------- tot ----------------
def build(db, bank: dict, fetch=_fetch, now: float | None = None) -> dict:
    now = now or time.time()
    s = settings(db)
    out = dict(settings=s, ready=False)
    if not s["enabled"]:
        out["disabled"] = True
        return out
    if s["lat"] is None:
        out["missing"] = "location"
        return out
    try:
        w = weather(db, s, fetch, now)
    except RuntimeError as e:
        out["error"] = str(e)
        return out
    rad = _by_hour(w)
    hist = db.hourly(int(now - PAST_DAYS * 86400), int(now // 3600 * 3600))
    cal = calibrate(hist, rad, s["lat"], s["lon"])
    pvh = pv_hours(cal, rad, s["lat"], s["lon"])
    prof = load_profile(hist)
    if pvh and not w.get("stale"):
        _record_ahead(db, pvh, now)
    out.update(calibration=dict(hours=cal["hours"], k=round(cal["k"], 2) if cal["k"] else None,
                                pv_max=round(cal["pv_max"]), approx=cal["approx"], mode=cal["mode"],
                                tilt=cal["tilt"], az=cal["az"],
                                day_max=round(cal["day_max"], 1) if cal["day_max"] else None),
               profile_days=prof["days"], weather_at=w.get("at"), weather_stale=w.get("stale"),
               accuracy=accuracy(db, hist, pvh, now) if pvh else [])
    if not bank or bank.get("capacity_kwh") is None or bank.get("kwh") is None:
        out["missing"] = "battery"
        return out
    if prof["avg"] is None:
        out["missing"] = "history"
        return out
    pts = project(now, bank["kwh"], bank["capacity_kwh"], pvh, prof, rad)
    sm = summarize(now, pts, s["min_soc"], bank["capacity_kwh"])
    out.update(ready=True, learning=cal["k"] is None or cal["approx"], no_pv=cal["k"] is None, points=pts, days=sm["days"],
               advice=advice(sm, s["min_soc"], now, pts, s["notify"]), need_kwh=sm["need_kwh"],
               soc_now=bank.get("soc"), capacity_kwh=bank["capacity_kwh"], basis=bank.get("basis"))
    return out


def quiet(now: float, s: dict) -> bool:
    """În orele de liniște (ex. 22–7) nu pleacă avertizări; de-aia se trimit cât mai devreme, înaintea lor."""
    a, b = s.get("quiet_from", QUIET[0]), s.get("quiet_to", QUIET[1])
    if a == b:
        return False
    h = time.localtime(now).tm_hour
    return a <= h < b if a < b else (h >= a or h < b)


def _last_warning(db) -> dict | None:
    try:
        v = json.loads(db.get_meta(NOTIFIED) or "null")
    except ValueError:                         # înainte de 1.0.0-beta.30: doar data („2026-11-29”)
        return None
    return v if isinstance(v, dict) and "at" in v else None


def check(db, notifier, bank: dict, fetch=_fetch, now: float | None = None) -> dict | None:
    """Din maintenance_loop (la oră): vremea ținută la zi (graficele și casa 3D o citesc din cache), prognoza pentru
    mâine păstrată (cât de bine a nimerit) și, cu alertele de generator pornite, avertizarea: dacă bateria ar coborî
    sub prag în următoarele 24 de ore, cât mai devreme (nu în orele de liniște). Pentru aceeași situație din nou doar
    dacă s-a agravat (pragul atins cu cel puțin o oră mai devreme sau lipsesc mult mai mulți kWh), după cel puțin
    `REPEAT_S`. Nu mai e legată de ziua calendaristică (2026-11-29: consumată la 03:19, deci avertizarea pentru
    noaptea următoare a plecat abia la 00:24)."""
    now = now or time.time()
    s = settings(db)
    if not s["enabled"] or s["lat"] is None:
        return None
    try:
        weather(db, s, fetch, now)
    except RuntimeError:
        return None
    rep = build(db, bank, fetch, now)
    if not s["notify"]:
        return None
    a = rep.get("advice") or {}
    if not rep.get("ready") or rep.get("no_pv") or a.get("level") != "need" or a["at"] - now > 24 * 3600:
        return None
    if quiet(now, s):
        return None
    last = _last_warning(db)
    same = last is not None and now - last["at"] < EPISODE_S and last.get("low_ts", 0) >= now - 2 * 3600
    if same:
        worse = a["at"] <= last["low_ts"] - 3600 or \
            rep["need_kwh"] >= last.get("need", 0) + max(0.5, 0.3 * last.get("need", 0))
        if not worse or now - last["at"] < REPEAT_S:
            return None
    db.set_meta(NOTIFIED, json.dumps(dict(at=now, low_ts=a["at"], need=rep["need_kwh"])))
    prefix = f"Mai rău decât la avertizarea de la {time.strftime('%H:%M', time.localtime(last['at']))}: " if same else ""
    notifier.send("⛅ " + prefix + a["text"], title="Amper: prognoză", priority="high", url="/?v=forecast")
    return rep


# ---------------- preconizarea pe grafice și vremea pentru casa 3D (doar din cache, fără internet) ----------------
_MODEL: dict = {}


def pv_model(db, now: float | None = None) -> tuple[dict, dict] | None:
    """(calibrarea, producția prognozată pe ore) din prognoza salvată; ținută în memorie cât nu se schimbă ora sau
    prognoza."""
    now = now or time.time()
    s = settings(db)
    if not s["enabled"] or s["lat"] is None:
        return None
    try:
        w = weather(db, s, now=now, allow_fetch=False)
    except RuntimeError:
        return None
    key = (id(db), w.get("at"), int(now // 3600))
    if _MODEL.get("key") != key:
        rad = _by_hour(w)
        hist = db.hourly(int(now - PAST_DAYS * 86400), int(now // 3600 * 3600))
        cal = calibrate(hist, rad, s["lat"], s["lon"])
        _MODEL.update(key=key, val=(cal, pv_hours(cal, rad, s["lat"], s["lon"])))
    return _MODEL["val"]


def pv_series(db, start: float, end: float, now: float | None = None) -> dict | None:
    """Producția preconizată pe ore între `start` și `end` (poate fi și în viitor): [[mijlocul orei, W], …]."""
    m = pv_model(db, now)
    if not m or m[0]["k"] is None:
        return None
    cal, pvh = m
    pts = [[h + 1800, round(v)] for h, v in sorted(pvh.items()) if start - 3600 <= h <= end]
    return dict(points=pts, approx=cal["approx"])


def pv_days(db, day_from: str, day_to: str, now: float | None = None) -> dict | None:
    """kWh preconizați pe zile (AAAA-LL-ZZ), doar zilele acoperite în întregime de prognoză."""
    m = pv_model(db, now)
    if not m or m[0]["k"] is None:
        return None
    cal, pvh = m
    days: dict[str, list] = {}
    for h, v in pvh.items():
        d = _day_key(h)
        if day_from <= d <= day_to:
            days.setdefault(d, []).append(v)
    return dict(days={d: round(sum(v) / 1000, 1) for d, v in days.items() if len(v) >= 23},
                approx=cal["approx"])


# codurile WMO ale Open-Meteo → ce se vede în casa 3D
FOG_CODES = {45, 48}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82}
STORM_CODES = {95, 96, 99}


def _ramp(v: float, pts: list[tuple]) -> float:
    """Interpolare liniară pe puncte (x, y), plafonată la capete."""
    if v <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if v <= x1:
            return y0 + (y1 - y0) * (v - x0) / (x1 - x0)
    return pts[-1][1]


def sky_now(db, now: float | None = None) -> dict:
    """Vremea de acum pentru casa 3D: nori (%), radiație, `kind` (clear | rain | snow | fog | storm), `intensity`
    0–1 (după mm/h sau cm/h), zăpada depusă (cm). Fără localitate sau prognoză: {}."""
    now = now or time.time()
    s = settings(db)
    if not s["enabled"] or s["lat"] is None:
        return {}
    try:
        w = weather(db, s, now=now, allow_fetch=False)
    except RuntimeError:
        return {}
    end = int(now // 3600 * 3600) + 3600                 # valorile orei în curs (Open-Meteo: ora care se termină)
    try:
        i = w["time"].index(end)
    except ValueError:
        return {}
    get = lambda k: (w.get(k) or [None] * len(w["time"]))[i]
    code, precip, snowfall, depth = get("code"), get("precip") or 0, get("snowfall") or 0, get("snow_depth") or 0
    kind, inten = "clear", 0.0
    if code in STORM_CODES:
        kind, inten = "storm", max(0.6, _ramp(precip, [(0, 0.6), (5, 0.9), (10, 1)]))
    elif code in SNOW_CODES or (snowfall > 0.05 and code not in RAIN_CODES):
        kind, inten = "snow", _ramp(snowfall, [(0, 0.2), (0.3, 0.35), (1, 0.65), (2.5, 1)])
    elif code in RAIN_CODES or precip >= 0.1:
        kind, inten = "rain", _ramp(precip, [(0, 0.15), (0.5, 0.3), (2, 0.55), (5, 0.85), (10, 1)])
    elif code in FOG_CODES:
        kind, inten = "fog", 1.0
    return dict(cloud=get("cloud"), rad=get("rad"), code=code, kind=kind, intensity=round(inten, 2),
                precip=precip, snow_cm=round(depth * 100, 1))
