"""Motorul: citește dispozitivele, ține starea curentă, salvează în baza de date, rulează alertele."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor

from .alerts import AlertManager
from .db import Database
from .drivers import DriverError, make_driver
from .models import InverterReading, PackReading
from .notify import Notifier

log = logging.getLogger(__name__)
NOTIFICATIONS_DAYS = 365              # cât se păstrează notificările în Alerte → Notificări
CELL_NOMINAL_V = 3.2      # V — celulă LiFePO4
PACK_NOMINAL_V = 51.2     # V — pachet de 48 V (16 celule) când nu se știe numărul de celule


# dispozitiv care nu răspunde: (secunde fără răspuns, pauza minimă între încercări)
RETRY_STEPS = ((2 * 3600, 0), (6 * 3600, 30), (float("inf"), 120))

BULK_META = "charge_voltage"         # tensiunea de încărcare (bulk) citită din invertor, V

class DeviceState:
    def __init__(self, cfg: dict, driver):
        self.cfg = cfg
        self.driver = driver
        self.reading = None
        self.last_ok: float | None = None         # ora de perete a ultimului răspuns (afișare)
        self.last_ok_mono: float | None = None    # același moment pe ceasul monoton (vârsta, fără salturi de oră)
        self.error: str | None = None
        self.errors = 0
        # a răspuns în ultimele `connected_days` zile (acum sau în istoric); cele nelegate nu se afișează
        self.connected = False
        self.seen_at: float | None = None    # ultimul răspuns (ora sistemului), pentru deconectarea automată
        self.gen = 0          # crește la deconectare: o citire pornită înainte nu mai e luată în seamă
        self.restart_until: float | None = None   # repornit din Amper: fără „nu comunică” până atunci (max. 2 min)
        self.forced: dict[str, float] = {}       # MOSFET oprit din Amper: {"chg"|"dsg": momentul opririi}
        self.cells_n: int | None = None          # ultimul număr de celule văzut (Bluetooth-ul pierde uneori celule)
        self.relinked_mono: float | None = None  # mutat pe alt port USB („Caută din nou”): de acolo se numără tăcerea
        self.kick: asyncio.Event | None = None   # trezește bucla de citire (după mutare se citește imediat)

    def port_missing(self) -> bool:
        """Portul serial din config nu mai există (adaptorul USB scos din Pi)."""
        port = str(self.cfg.get("port") or "")
        from .usbports import is_port
        return is_port(port) and not os.path.exists(port)

    def port_label(self) -> str | None:
        """Mufa USB pe înțeles („portul USB 1.4 · CH340”), pentru alerte și ecrane; None la Bluetooth/simulare."""
        port = str(self.cfg.get("port") or "")
        from .usbports import is_port, label
        if not is_port(port):
            return None
        return label(port, self.cfg)

    def nominal_voltage(self) -> float:
        """Tensiunea nominală a pachetului, pentru kWh: `nominal_voltage` din config, altfel celule × 3,2 V (LiFePO4),
        altfel 51,2 V. Energia stocată nu se calculează cu tensiunea de moment (la plin ~55 V ar ieși prea mare)."""
        if self.cfg.get("nominal_voltage"):
            return float(self.cfg["nominal_voltage"])
        cells = getattr(self.reading, "cells", None) or []
        if len(cells) >= 4:
            self.cells_n = len(cells)
        n = self.cells_n or getattr(getattr(self.driver, "proto", None), "cell_count", None) \
            or getattr(self.driver, "cell_count", None)
        return round(n * CELL_NOMINAL_V, 2) if isinstance(n, int) and n >= 4 else PACK_NOMINAL_V

    def mark_ok(self, reading, now: float | None = None, mono: float | None = None) -> None:
        """O citire reușită: ora ei pe ceasul de perete și pe cel monoton."""
        self.reading, self.error, self.errors = reading, None, 0
        self.last_ok = time.time() if now is None else now
        self.last_ok_mono = time.monotonic() if mono is None else mono
        self.seen_at = self.last_ok

    def retry_delay(self, interval: float, mono: float, started_mono: float) -> float:
        """Cât se așteaptă până la următoarea încercare. Un dispozitiv care nu răspunde e citit tot pe legătura lui
        (nu e căutat în altă parte), dar din ce în ce mai rar, ca să nu umple jurnalul: la `interval` în primele
        2 ore fără răspuns, apoi la 30 s, iar după 6 ore la 2 minute."""
        if self.error is None:
            return interval
        since = self.last_ok_mono if self.last_ok_mono is not None else started_mono
        if self.relinked_mono is not None:
            since = max(since, self.relinked_mono)
        silent = mono - since
        for limit, delay in RETRY_STEPS:
            if silent < limit:
                return max(interval, delay)
        return max(interval, RETRY_STEPS[-1][1])

    def ok_age(self, now: float, mono: float | None = None) -> float | None:
        """De cât timp n-a mai răspuns (s); None = n-a răspuns în rularea asta. Cu `mono`, pe ceasul monoton."""
        if mono is not None and self.last_ok_mono is not None:
            return mono - self.last_ok_mono
        return None if self.last_ok is None else now - self.last_ok

    def to_dict(self, now: float, stale_after: float, mono: float | None = None) -> dict:
        r = self.reading.to_dict() if self.reading else None
        if r:
            r.get("raw", {}).pop("regs", None)
        age = self.ok_age(now, mono)
        return dict(id=self.cfg["id"], name=self.cfg.get("name", self.cfg["id"]), type=self.cfg["type"],
                    kind=self.driver.kind, reading=r, last_ok=self.last_ok, error=self.error, ok_age=age,
                    connected=self.connected, port=self.cfg.get("port"), port_missing=self.port_missing(),
                    port_label=self.port_label(),
                    stale=age is None or age > stale_after,
                    capacity_ah=self.cfg.get("capacity_ah") or (r or {}).get("capacity_ah"),
                    restarting=bool(self.restart_until and now < self.restart_until), forced=dict(self.forced),
                    nominal_voltage=self.nominal_voltage() if self.driver.kind == "pack" else None)


class Engine:
    def __init__(self, cfg: dict, db: Database | None = None, notifier: Notifier | None = None):
        self.cfg = cfg
        self.db = db or Database(cfg["database"])
        self.notifier = notifier or Notifier(cfg["notify"])
        if self.notifier.db is None:
            self.notifier.db = self.db                # fiecare notificare rămâne în Alerte → Notificări
        self.alerts = AlertManager(cfg["alerts"], self.db, self.notifier)
        self.devices: dict[str, DeviceState] = {}
        from . import links
        if cfg["database"] != ":memory:":
            state_dir = os.path.dirname(os.path.abspath(cfg["database"]))
            links.set_state_dir(state_dir)
            # actualizare de la căutarea automată Daly: legăturile găsite (daly-auto.json) devin fixe în config
            moved = links.migrate_auto_links(cfg["devices"], state_dir)
            if moved is not None:
                cfg["devices"] = moved
                try:
                    from .config import save_overlay
                    save_overlay(cfg, {"devices": [d for d in moved if not d["type"].startswith("sim_")]})
                except Exception as e:
                    log.warning("legăturile mutate nu s-au putut salva: %s", e)
            # porturile pe cablu: din /dev/serial/by-id în mufa fizică /dev/serial/by-path (cerut 2026-12-05)
            self._migrate_ports_at_start(cfg, state_dir)
            if self.notifier.webpush is None:
                try:
                    from .webpush import WebPush, public_url
                    # Apple respinge („BadJwtToken”) o adresă de contact inventată: folosim adresa https reală
                    self.notifier.webpush = WebPush(self.db, state_dir, subject=public_url(cfg))
                except ImportError:
                    log.warning("Web Push indisponibil: lipsește python3-cryptography")
        # Fără legătură (port „auto”/REPLACE, fără modul Bluetooth) = neconfigurat: nu se citește, nu se afișează,
        # nu dă alerte. Amper caută dispozitive doar la cerere (ghidul, „Adaugă dispozitiv”), cerut 2026-12-05.
        self.unconfigured = [d["id"] for d in cfg["devices"] if links.is_unlinked(d)]
        if self.unconfigured:
            log.info("neconfigurate (fără legătură, nu se citesc): %s", ", ".join(self.unconfigured))
        for d in cfg["devices"]:
            if d["id"] not in self.unconfigured:
                self.devices[d["id"]] = DeviceState(d, make_driver(d, cfg["devices"]))
        self.started = time.time()
        self.started_mono = time.monotonic()      # pornirea pe ceasul monoton: cât merge de fapt serviciul
        # pentru „Pi-ul a pornit”: ultima citire de dinainte de pornire (ora reală) și unde încep citirile rulării
        # de acum (cele scrise înainte de sincronizarea orei se mută cu saltul ceasului, vezi check_clock)
        self.boot_last_sample = self.db.last_sample_ts()
        self._rowids0 = self.db.sample_rowids()
        from .presence import clock_synced
        self._synced_at_start = clock_synced()
        self._clock_fixed = False
        seen = self.db.last_seen(int(self.started - self.connected_days() * 86400))
        for k, st in self.devices.items():
            st.connected, st.seen_at = k in seen, seen.get(k)
        # alertele deschise rămân deschise peste o repornire (nu se mai trimit o dată);
        # cele vechi, fără cheie, se închid ca înainte
        for r in self.alerts.restore(self.db.open_alerts(), self.started, self.started_mono):
            self.db.close_alert(r["id"], int(self.started))
        self._load_forced()
        from .cell_health import Tracker
        self.cells = Tracker(self.db)            # sănătatea celulelor: momentele utile, analizate săptămânal
        from .soc_est import SocEstimator
        from .capacity import full_cfg
        self.full_cfg = full_cfg(cfg)            # „plin” = coada încărcării (praguri din config, `soc_est`)
        self.soc = SocEstimator(self.db, fc=self.full_cfg)   # SOC-ul calculat de Amper (Ah de la plin / capacitate)
        try:
            self._bulk_v = float(self.db.get_meta(BULK_META) or 0) or None   # bulk-ul citit ultima dată din invertor
        except ValueError:
            self._bulk_v = None
        self.soc_source = self.db.get_meta("soc_source") or "amper"     # ce SOC se afișează: amper | bms
        from . import capacity
        self.capacity_report = capacity.cached_report(self.db)     # „Capacitatea reală”, calculată în fundal
        self._cap_lock = asyncio.Lock()
        if self.capacity_report:
            self.soc.set_caps({m["id"]: m.get("learned") for m in self.capacity_report.get("modules", [])})
        self.subscribers: set[asyncio.Queue] = set()
        self._tasks: dict[str, asyncio.Task] = {}
        self._energy_t: dict[str, float] = {}
        self._energy_acc: dict[tuple, dict] = {}
        self._clock_offset = time.time() - time.monotonic()
        from . import i18n                         # limba notificărilor, alertelor și rapoartelor
        i18n.set_lang(cfg.get("language"))
        i18n.set_names(self.device_names().values())

    # ---------------- MOSFET-uri oprite din Amper (comenzile Daly) ----------------
    FORCED_META = "daly_forced"

    def _load_forced(self) -> None:
        import json
        try:
            data = json.loads(self.db.get_meta(self.FORCED_META) or "{}")
        except ValueError:
            data = {}
        for k, st in self.devices.items():
            st.forced = {m: float(t) for m, t in (data.get(k) or {}).items()}

    def _save_forced(self) -> None:
        import json
        self.db.set_meta(self.FORCED_META, json.dumps({k: st.forced for k, st in self.devices.items() if st.forced}))

    def set_forced(self, dev_id: str, mos: str, off: bool, now: float | None = None) -> None:
        """Ține minte (și peste reporniri) că MOSFET-ul `mos` a fost oprit din Amper, ca să nu rămână uitat."""
        st = self.devices[dev_id]
        if off:
            st.forced[mos] = now or time.time()
        else:
            st.forced.pop(mos, None)
        self._save_forced()

    def _clear_forced(self, st: DeviceState, r) -> None:
        """MOSFET-ul pornit la loc (din Amper, din aplicația Daly sau de BMS): nu mai e „oprit din Amper”."""
        if not st.forced or not isinstance(r, PackReading):
            return
        on = {"chg": r.charge_mos, "dsg": r.discharge_mos}
        gone = [m for m in st.forced if on.get(m)]
        for m in gone:
            st.forced.pop(m)
        if gone:
            self._save_forced()

    # ---------------- ceas ----------------
    def check_clock(self) -> float:
        """Pi-ul nu are ceas cu baterie: la pornire ora e cea salvată la ultima oprire, iar când vine ora
        de pe internet ceasul sare. Mutăm momentele memorate cu același salt, ca să nu apară alerte false."""
        offset = time.time() - time.monotonic()
        delta = offset - self._clock_offset
        self._clock_offset = offset
        if abs(delta) < 5:
            return 0.0
        log.info("ceasul sistemului s-a corectat cu %+.0f s", delta)
        # citirile scrise de la pornire cu ora veche (ceasul încă nesincronizat): mutate cu același salt, ca să
        # nu strice graficele și intervalul penei. O singură dată, la prima sincronizare după pornire.
        if (delta > 60 and not self._clock_fixed and self._synced_at_start is not True
                and time.monotonic() - self.started_mono < 6 * 3600):
            self._clock_fixed = True
            try:
                n = self.db.shift_samples(self._rowids0, time.time() - delta, delta)
                if n:
                    log.info("%d citiri salvate înainte de sincronizarea orei au fost mutate cu %+.0f s", n, delta)
            except Exception:
                log.exception("citirile de dinainte de sincronizarea orei")
        self.started += delta
        for st in self.devices.values():
            if st.last_ok is not None:
                st.last_ok += delta
                st.seen_at = st.last_ok          # răspuns în rularea asta: aceeași oră greșită, același salt
            if st.reading is not None:
                st.reading.ts += delta
            if st.restart_until:
                st.restart_until += delta
            for m in st.forced:
                st.forced[m] += delta
        for k in self._energy_t:
            self._energy_t[k] += delta
        self.alerts.shift_clock(delta, offset)
        return delta

    # ---------------- stare ----------------
    def snapshot(self, now: float | None = None) -> dict:
        """Starea de acum. În funcționare (fără `now`), vârstele citirilor și cât merge serviciul (`uptime`) se
        măsoară cu ceasul monoton; cu `now` dat (simulări, teste), cu ora dată."""
        mono = time.monotonic() if now is None else None
        now = now or time.time()
        stale_after = max(30, self.cfg["poll_interval"] * 6)
        devs = {k: v.to_dict(now, stale_after, mono) for k, v in self.devices.items()}
        # SOC-ul calculat de Amper lângă cel din BMS; cu sursa „amper”, el ia locul SOC-ului în citire (deci în bancă,
        # pe ecrane, în prognoză și în alerte), iar al BMS-ului rămâne în `soc_bms`
        for k, d in devs.items():
            st = self.devices[k]
            if d["kind"] != "pack" or not d.get("reading"):
                continue
            r = d["reading"]
            info = self.soc.info(k, self._rated(st), r.get("soc"))
            d["soc_info"] = info
            d["soc_bms"] = r.get("soc")
            if info and self.soc_source == "amper" and info["soc"] is not None:
                r["soc"] = info["soc"]
                cap = info["cap"] if info["cap_kind"] in ("measured", "relative") else d.get("capacity_ah")
                if cap:
                    d["capacity_ah"] = cap
                    r["remaining_ah"] = round(float(cap) * info["soc"] / 100, 1)
        uptime = mono - self.started_mono if mono is not None else now - self.started
        bank = self._bank(devs)
        if bank:
            bank["charge_voltage"] = self.charge_voltage()     # bulk, V (None = necunoscut); cerut 2026-12-06
        return dict(ts=now, started=self.started, uptime=uptime, devices=devs, bank=bank,
                    soc_source=self.soc_source,
                    alerts=self.alerts.active_list(), notifications=self.notifier.enabled,
                    app_version=self.app_version() if self.app_version else None)

    app_version = None      # funcție setată de serverul web: versiunea fișierelor aplicației (pentru reîncărcare)

    @staticmethod
    def _bank(devs: dict) -> dict:
        packs = [d for d in devs.values() if d["kind"] == "pack" and d["reading"] and not d["stale"]]
        if not packs:
            return {}
        cap = sum(float(d["capacity_ah"] or 0) for d in packs)
        rem = sum(d["reading"].get("remaining_ah") or 0 for d in packs)
        cur = sum(d["reading"].get("current") or 0 for d in packs)
        volt = sum(d["reading"].get("voltage") or 0 for d in packs) / len(packs)
        soc = (sum((d["reading"].get("soc") or 0) * float(d["capacity_ah"] or 0) for d in packs) / cap) if cap else None
        if soc is not None:
            rem = cap * soc / 100
        # energia (kWh) pe fiecare pachet cu tensiunea lui nominală, apoi adunată (bănci mixte Daly + Seplos)
        kwh = cap_kwh = 0.0
        for d in packs:
            r, c, vn = d["reading"], float(d["capacity_ah"] or 0), d.get("nominal_voltage") or PACK_NOMINAL_V
            left = c * r["soc"] / 100 if c and r.get("soc") is not None else r.get("remaining_ah") or 0
            kwh += left * vn / 1000
            cap_kwh += c * vn / 1000
        hours = None
        if cur < -0.5:
            hours = rem / -cur
        elif cur > 0.5 and cap:
            hours = (cap - rem) / cur
        return dict(soc=round(soc, 1) if soc is not None else None, capacity_ah=round(cap, 1),
                    remaining_ah=round(rem, 1), current=round(cur, 1), voltage=round(volt, 2),
                    power=round(cur * volt), packs=len(packs), hours=round(hours, 1) if hours else None,
                    kwh=round(kwh, 2), capacity_kwh=round(cap_kwh, 2) if cap_kwh else None)

    # ---------------- bucle ----------------
    async def poll_device(self, st: DeviceState) -> None:
        interval = self.cfg["poll_interval"]
        # Fiecare dispozitiv are firul lui de citire, iar o citire nouă pornește doar după ce s-a terminat cea veche.
        # Altfel, un dispozitiv care nu răspunde (ex. Bluetooth) ocupa pe rând toate firele comune și bloca citirea
        # tuturor celorlalte — invertorul inclus (văzut pe hardware, 2026-10-26).
        loop = asyncio.get_running_loop()
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"citire-{st.cfg['id']}")
        pending = None
        st.kick = asyncio.Event()
        while True:
            t0 = time.monotonic()
            try:
                if pending is None:
                    gen = st.gen
                    pending = loop.run_in_executor(executor, st.driver.read)
                    # eroarea unei citiri abandonate (ex. la oprire) nu mai e raportată ca „neprelucrată”
                    pending.add_done_callback(lambda f: f.cancelled() or f.exception())
                try:
                    r = await asyncio.wait_for(asyncio.shield(pending), timeout=interval * 3 + 5)
                finally:
                    if pending.done():
                        pending = None
                if st.gen != gen:                # deconectat cât timp citirea era în curs
                    continue
                st.mark_ok(r)
                if not st.connected:             # prima citire de la un dispozitiv nou (ex. un Daly abia legat)
                    how = getattr(st.driver, "link_desc", "")
                    log.info("%s: conectat%s", st.cfg["id"], f" ({how})" if how else "")
                    self.notifier.send(f"🔌 {st.cfg.get('name', st.cfg['id'])}: conectat" + (f" ({how})" if how else ""),
                                       title="Amper: modul nou", priority="default")
                st.connected = True
                self._clear_forced(st, r)
                if isinstance(r, PackReading):
                    try:
                        self.cells.observe(st.cfg["id"], r)
                    except Exception:
                        log.exception("sănătatea celulelor: %s", st.cfg["id"])
                    try:
                        self.soc.observe(st.cfg["id"], r, self._rated(st), bulk=self.charge_voltage())
                    except Exception:
                        log.exception("SOC calculat: %s", st.cfg["id"])
                if isinstance(r, InverterReading):
                    self._integrate_energy(r)
                self._push(self.snapshot())      # pe ecran imediat, nu la următorul tick
            except (DriverError, asyncio.TimeoutError, OSError) as e:
                st.errors += 1
                st.error = str(e) or e.__class__.__name__
                if st.errors in (1, 10) or st.errors % 100 == 0:
                    log.warning("%s: %s (eroarea #%d)", st.cfg["id"], st.error, st.errors)
            except Exception as e:     # bug în driver: nu oprim restul sistemului
                st.errors += 1
                st.error = f"eroare internă: {e}"
                log.exception("%s: eroare neașteptată", st.cfg["id"])
            delay = st.retry_delay(interval, time.monotonic(), self.started_mono)
            if delay != getattr(st, "_delay", interval) and delay > interval:
                log.info("%s: nu răspunde; încerc din nou la %d s, pe aceeași legătură", st.cfg["id"], delay)
            st._delay = delay
            try:                                    # mutat pe alt port: citire imediată, nu după pauza lungă
                await asyncio.wait_for(st.kick.wait(), timeout=max(0.2, delay - (time.monotonic() - t0)))
            except asyncio.TimeoutError:
                pass
            st.kick.clear()

    async def tick_loop(self) -> None:
        """Evaluează alertele și trimite starea către aplicații (WebSocket)."""
        while True:
            await asyncio.sleep(self.cfg["poll_interval"])
            self.check_clock()
            self.expire_devices()
            self.migrate_ports()
            try:
                self.soc.save()
                from . import capacity
                packs = self.pack_info()
                if packs:
                    t = capacity.test_tick(self.db, self.soc, packs,
                                           {d: self.devices[d].reading for d in packs if self.devices[d].reading},
                                           self.notifier)
                    if t and t.get("state") != "running":      # testul s-a terminat: capacitățile noi, imediat
                        asyncio.create_task(self.refresh_capacity())
            except Exception:
                log.exception("SOC calculat / testul de capacitate")
            snap = self.snapshot()
            if self.check_clock():       # ora a venit chiar acum (bucla e lentă la pornire): starea, din nou
                snap = self.snapshot()
            try:
                self.alerts.process(snap)
            except Exception:
                log.exception("eroare la evaluarea alertelor")
            snap["alerts"] = self.alerts.active_list()
            self._push(snap)

    def device_names(self) -> dict[str, str]:
        return {k: st.cfg.get("name", k) for k, st in self.devices.items()}

    @staticmethod
    def _rated(st) -> float | None:
        """Capacitatea din config sau din BMS (Ah)."""
        v = st.cfg.get("capacity_ah") or getattr(st.reading, "capacity_ah", None)
        return float(v) if v else None

    def set_soc_source(self, source: str) -> None:
        if source not in ("amper", "bms"):
            raise ValueError("Sursă necunoscută.")
        self.soc_source = source
        self.db.set_meta("soc_source", source)

    def charge_voltage(self) -> float | None:
        """Tensiunea de încărcare (bulk) a invertorului, V: din config (`soc_est.bulk_v`), altfel cea citită din
        invertor (Growatt, registrul de bulk, o dată pe oră). None = necunoscută (atunci „plin” se judecă după celule)."""
        v = (self.cfg.get("soc_est") or {}).get("bulk_v")
        return float(v) if v else self._bulk_v

    def read_bulk(self) -> float | None:
        """Citește bulk-ul din primul invertor Growatt care răspunde (un singur bloc de registre)."""
        from .drivers import growatt_spf
        spec = next(d for d in growatt_spf.SETTINGS if d["key"] == "bulk_voltage")
        for st in self.devices.values():
            if not isinstance(st.driver, growatt_spf.GrowattSPFDriver):
                continue
            try:
                raw = st.driver.read_holding([spec["reg"]]).get(spec["reg"])
            except Exception as e:
                log.warning("tensiunea de încărcare (bulk) nu s-a putut citi: %s", e)
                continue
            if raw is not None and spec["min"] <= raw <= spec["max"]:
                v = round(raw * spec["scale"], 2)
                if v != self._bulk_v:
                    log.info("tensiunea de încărcare (bulk) a invertorului: %.1f V", v)
                    self.db.set_meta(BULK_META, str(v))
                self._bulk_v = v
                return v
        return None

    def pack_info(self) -> dict[str, dict]:
        """Modulele legate: nume, capacitatea din config/BMS (Ah) și numărul de celule (capacitatea reală)."""
        out = {}
        for k, st in self.devices.items():
            if st.driver.kind != "pack" or not st.connected:
                continue
            rated = st.cfg.get("capacity_ah") or getattr(st.reading, "capacity_ah", None)
            out[k] = dict(name=st.cfg.get("name", k), rated=float(rated) if rated else None,
                          cells=round(st.nominal_voltage() / CELL_NOMINAL_V), bulk_v=self.charge_voltage())
        return out

    def bank(self) -> dict:
        return self.snapshot()["bank"]

    def forecast_bank(self) -> dict:
        """Banca pentru prognoză: SOC-ul calculat de Amper pe fiecare modul, oricare ar fi cel afișat, iar la o
        nepotrivire BMS–Amper cel mai mic dintre ele; capacitatea reală (învățată) unde există. Pragul prognozei e
        astfel din energia utilizabilă reală (2026-11-30: cu SOC-ul din BMS, Seplos 2 arăta 9 % și Seplos 3 19 %
        când banca s-a oprit). Fără estimarea Amper (încă neînvățată), SOC-ul din BMS."""
        devs = self.snapshot()["devices"]
        used = []
        for d in devs.values():
            if d["kind"] != "pack" or not d.get("reading"):
                continue
            info, bms = d.get("soc_info") or {}, d.get("soc_bms")
            # SOC-ul Amper doar după un plin adevărat (coada încărcării); până atunci, cel din BMS
            mine = info.get("soc") if info.get("anchored") or bms is None else None
            if mine is None:
                soc = d["reading"].get("soc") if bms is None else bms
            elif info.get("mismatch") and bms is not None:
                soc = min(mine, bms)
            else:
                soc = mine
            if soc is None:
                continue
            if info.get("cap") and info.get("cap_kind") in ("measured", "relative"):
                d["capacity_ah"] = info["cap"]
            d["reading"] = dict(d["reading"], soc=soc)
            if d.get("capacity_ah"):
                d["reading"]["remaining_ah"] = round(float(d["capacity_ah"]) * soc / 100, 1)
            used.append("amper" if mine is not None and soc == mine else "bms" if mine is None else "min")
        b = self._bank(devs)
        if b:
            b["basis"] = "amper" if used and all(u == "amper" for u in used) else \
                "bms" if used and all(u == "bms" for u in used) else "mixed"
        return b

    def connected_days(self) -> float:
        return float(self.cfg.get("connected_days") or 5)

    def expire_devices(self, now: float | None = None) -> list[str]:
        """Dispozitivele care n-au răspuns `connected_days` zile se deconectează singure: nu se mai afișează,
        nu mai dau `comm_lost`, iar alertele lor se închid fără „Rezolvat”. Dacă răspund din nou, revin singure
        (rămân în configurare; citirea continuă). Cerut de utilizator 2026-10-28."""
        now = now or time.time()
        limit = self.connected_days() * 86400
        out = []
        for k, st in self.devices.items():
            if not st.connected:
                continue
            seen = st.seen_at if st.seen_at is not None else self.started
            if now - seen <= limit:
                continue
            st.connected, st.reading = False, None
            self.alerts.drop_device(k, now)
            name = st.cfg.get("name", k)
            log.info("%s: deconectat automat (fără răspuns de %d zile)", k, self.connected_days())
            self.notifier.send(f"🔌 {name}: deconectat automat — n-a mai răspuns de {self.connected_days():g} zile. "
                               "Dacă răspunde din nou, revine singur.", title="Amper", priority="default")
            out.append(k)
        return out

    def _push(self, snap: dict) -> None:
        for q in list(self.subscribers):
            if q.qsize() < 3:
                q.put_nowait(snap)

    async def store_loop(self) -> None:
        while True:
            await asyncio.sleep(self.cfg["store_interval"])
            try:
                self.store_once()
            except Exception:
                log.exception("eroare la scrierea în baza de date")

    def store_once(self, now: float | None = None) -> None:
        mono = time.monotonic() if now is None else None
        now = now or time.time()
        stale_after = max(30, self.cfg["poll_interval"] * 6)
        for st in self.devices.values():
            age = st.ok_age(now, mono)
            if st.reading is None or age is None or age > stale_after:
                continue
            if isinstance(st.reading, PackReading):
                self.db.insert_pack(st.reading, ts=int(now), soc_amper=self.soc.soc(st.cfg["id"], self._rated(st)))
            else:
                self.db.insert_inverter(st.reading, ts=int(now))
        self._flush_energy()

    async def refresh_capacity(self) -> dict | None:
        """Recalculează „Capacitatea reală” (în fundal: la fiecare oră, după test, după resetarea rapoartelor)."""
        from . import capacity
        async with self._cap_lock:
            try:
                rep = await asyncio.to_thread(capacity.report, self.db, self.pack_info(), None, self.full_cfg)
            except Exception:
                log.exception("eroare la măsurarea capacității")
                return self.capacity_report
            self.capacity_report = rep
            self.soc.set_caps({m["id"]: m.get("learned") for m in rep["modules"]})
            return rep

    async def maintenance_loop(self) -> None:
        while True:
            try:                                      # bulk-ul invertorului, pentru „plin” (o dată pe oră)
                await asyncio.to_thread(self.read_bulk)
            except Exception:
                log.exception("tensiunea de încărcare a invertorului")
            try:
                await asyncio.to_thread(self.db.rollup, self.cfg["raw_retention_days"])
            except Exception:
                log.exception("eroare la agregarea datelor")
            try:                                      # notificările salvate: un an (sunt puține rânduri)
                await asyncio.to_thread(self.db.purge_notifications, int(time.time() - NOTIFICATIONS_DAYS * 86400))
            except Exception:
                log.exception("eroare la curățarea notificărilor")
            try:
                from . import cell_health
                if cell_health.weekly_due(self.db):
                    await asyncio.to_thread(cell_health.weekly, self.db, self.notifier, self.device_names())
            except Exception:
                log.exception("eroare la analiza săptămânală a celulelor")
            await self.refresh_capacity()
            try:
                from . import forecast
                await asyncio.to_thread(forecast.check, self.db, self.notifier, self.forecast_bank())
            except Exception:
                log.exception("eroare la prognoză")
            try:
                from . import night_report
                packs = {k: n for k, n in self.device_names().items() if self.devices[k].driver.kind == "pack"}
                await asyncio.to_thread(night_report.morning, self.db, self.notifier, packs)
            except Exception:
                log.exception("eroare la raportul nopții")
            await asyncio.sleep(3600)

    # ---------------- energie ----------------
    def _integrate_energy(self, r: InverterReading, now: float | None = None) -> None:
        now = now or r.ts
        last = self._energy_t.get(r.device_id)
        self._energy_t[r.device_id] = now
        if last is None:
            return
        dt = now - last
        if dt <= 0 or dt > 120:
            return
        h = dt / 3600 / 1000
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        acc = self._energy_acc.setdefault((day, r.device_id), dict(pv_kwh=0.0, load_kwh=0.0, charge_kwh=0.0,
                                                                  discharge_kwh=0.0, ac_in_kwh=0.0))
        acc["pv_kwh"] += (r.pv_power or 0) * h
        acc["load_kwh"] += (r.load_power or 0) * h
        acc["ac_in_kwh"] += (r.ac_in_power or 0) * h
        bp = r.battery_power or 0
        acc["charge_kwh" if bp > 0 else "discharge_kwh"] += abs(bp) * h

    def _flush_energy(self) -> None:
        for (day, dev), acc in list(self._energy_acc.items()):
            self.db.add_energy(day, dev, **acc)
        self._energy_acc.clear()

    async def run(self) -> None:
        self._tasks = {k: asyncio.create_task(self.poll_device(st), name=f"poll:{k}") for k, st in self.devices.items()}
        tasks = list(self._tasks.values())
        tasks += [asyncio.create_task(c) for c in (self.tick_loop(), self.store_loop(),
                                                   self.maintenance_loop(), self.notifier.run())]
        if self.cfg["database"] != ":memory:":
            from .presence import Presence          # pornire / revenire online / semnal de viață
            tasks.append(asyncio.create_task(Presence(self, self.cfg).run()))
        await asyncio.gather(*tasks)

    # ---------------- deconectare din aplicație ----------------
    # ---------------- porturile pe cablu: mufa USB fizică (cerut 2026-12-05) ----------------
    def _migrate_ports_at_start(self, cfg: dict, state_dir: str) -> None:
        """La pornire (deci și după actualizare): porturile /dev/serial/by-id din config → mufa /dev/serial/by-path
        unde e acum fiecare adaptor, cu o copie a config-ului vechi. Adaptorul nelegat acum rămâne by-id; by-id cu mai
        multe adaptoare identice nu se mută (vezi usbports.migrate)."""
        from . import usbports
        new, notes = usbports.migrate([d for d in cfg["devices"]])
        for n in notes:
            log.info("porturi USB: %s", n)
        if new is None:
            return
        self._backup_config(cfg, state_dir)
        cfg["devices"] = new
        self._save_devices(cfg)

    def _backup_config(self, cfg: dict, state_dir: str) -> None:
        import shutil
        from .config import overlay_path
        dest = os.path.join(state_dir, "config-backup", time.strftime("by-path-%Y%m%d-%H%M%S"))
        try:
            os.makedirs(dest, exist_ok=True)
            for src in (overlay_path(cfg), "/etc/amper/config.yaml"):
                if src and os.path.isfile(src) and os.access(src, os.R_OK):
                    shutil.copy2(src, os.path.join(dest, os.path.basename(src)))
            log.info("porturi USB: copia config-ului vechi în %s", dest)
        except OSError as e:
            log.warning("porturi USB: copia config-ului nu s-a putut face: %s", e)

    @staticmethod
    def _save_devices(cfg: dict) -> None:
        try:
            from .config import save_overlay
            real = [d for d in cfg["devices"] if not d["type"].startswith("sim_")]
            if real:
                save_overlay(cfg, {"devices": real})
        except Exception as e:
            log.warning("dispozitivele nu s-au putut salva: %s", e)

    def migrate_ports(self, force: bool = False) -> list[str]:
        """În timpul funcționării: un adaptor by-id care apare abia acum se mută în mufa lui (la cel mult 30 s)."""
        from . import usbports
        if not any(usbports.is_by_id(d.get("port")) for d in self.cfg["devices"]):
            return []
        now = time.monotonic()
        if not force and now - getattr(self, "_ports_checked", 0) < 30:
            return []
        self._ports_checked = now
        new, notes = usbports.migrate([dict(d) for d in self.cfg["devices"]])
        if new is None:
            return []
        old = {d["id"]: d for d in self.cfg["devices"]}
        moved = {}
        for d in new:
            if d.get("port") != old[d["id"]].get("port") or d.get("usb_id") != old[d["id"]].get("usb_id"):
                moved[d["id"]] = {k: d[k] for k in ("port", "usb_id", "usb_serial") if d.get(k)}
        if self.cfg["database"] != ":memory:":
            self._backup_config(self.cfg, os.path.dirname(os.path.abspath(self.cfg["database"])))
        self.relink(moved)
        for n in notes:
            log.info("porturi USB: %s", n)
        return list(moved)

    def relink(self, changes: dict[str, dict], save: bool = True) -> None:
        """Mută dispozitivele pe alt port (cu identitatea adaptorului), fără repornirea serviciului. Id-ul, numele,
        istoricul, alertele și setările rămân; doar legătura se schimbă. `changes` = {id: {port, usb_id, usb_serial}}."""
        from .drivers import make_driver
        for dev_id, upd in changes.items():
            d = next((x for x in self.cfg["devices"] if x["id"] == dev_id), None)
            if d is None:
                continue
            for k in ("usb_id", "usb_serial"):
                d.pop(k, None)
            d.update(upd)
            st = self.devices.get(dev_id)
            if st is None:
                continue
            st.gen += 1                          # o citire pornită pe portul vechi nu mai contează
            try:
                st.driver.close()
            except Exception:
                pass
            st.cfg = d
            st.driver = make_driver(d, self.cfg["devices"])
            st.error, st.errors = None, 0
            st.relinked_mono = time.monotonic()
            if st.kick is not None:
                st.kick.set()
        if save:
            self._save_devices(self.cfg)
        self._push(self.snapshot())

    def disconnect_device(self, dev_id: str, reason: str = "deconectat din aplicație") -> dict:
        """Amper nu mai citește BMS-ul și nu mai dă alerte pentru el, fără repornirea serviciului: dispozitivul e scos
        din config (orice tip). Nu se caută nimic în locul lui; istoricul rămâne în baza de date. Se poate adăuga din
        nou din „Adaugă dispozitiv”. Întoarce {name, link, action: removed, devices: lista nouă pentru config}."""
        st = self.devices[dev_id]
        name = st.cfg.get("name", dev_id)
        link = getattr(st.driver, "link_desc", "") or ""
        st.gen += 1
        task = getattr(self, "_tasks", {}).pop(dev_id, None)
        if task:
            task.cancel()
        st.driver.close()
        del self.devices[dev_id]
        self.cfg["devices"] = [d for d in self.cfg["devices"] if d["id"] != dev_id]
        new_devices = self.cfg["devices"]
        action = "removed"
        self.alerts.drop_device(dev_id)
        self.db.log_setting(int(time.time()), dev_id, "conexiune", link or None, reason, True, None, "aplicație")
        log.warning("%s (%s): %s", dev_id, link, reason)
        self.notifier.send(f"🔌 {name} a fost deconectat{f' ({link})' if link else ''}. Amper nu-l mai citește.",
                           title="Amper", priority="default")
        self._push(self.snapshot())
        return {"name": name, "link": link, "action": action, "devices": new_devices}

    def close(self) -> None:
        self._flush_energy()
        for st in self.devices.values():
            st.driver.close()
