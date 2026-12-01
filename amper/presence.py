"""Prezența Pi-ului pe internet: notificări la pornire și la revenirea internetului, plus semnal de viață.

- La pornirea serviciului, dacă Pi-ul abia a pornit (sau datele au lipsit mult), trimite „🔌 Amper a pornit”,
  cu cât timp a lipsit (după ultima citire salvată) — util după o pană de curent. Pi-ul n-are ceas cu baterie: la
  pornire ora e cea salvată la oprire, deci mesajul pleacă abia după ce ora vine de pe internet (cel mult
  `SYNC_WAIT` s); fără ea, spune că durata nu se știe (2026-11-30: „între 05:48 și 05:48 (1 min)” după 8 h de pană).
- La fiecare 30 s verifică internetul. Când revine după o întrerupere de cel puțin `min_outage_s`, trimite
  „🌐 Amper a revenit online”, cu intervalul. (În timpul întreruperii nu are cum să anunțe: alertele așteaptă în coadă.)
- Semnal de viață (opțional, `notify.heartbeat_url`, ex. healthchecks.io): un GET la 60 s cât timp internetul merge.
  Serviciul extern te anunță el când semnalele se opresc — singurul fel de a afla că Pi-ul a căzut de tot.
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import subprocess
import time

log = logging.getLogger(__name__)

CHECK_HOSTS = [("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 443)]
SYNC_FILE = "/run/systemd/timesync/synchronized"     # îl face systemd-timesyncd la prima sincronizare după pornire
SYNC_WAIT = 600                                       # s: cât așteaptă mesajul de pornire ora de pe internet


def clock_synced() -> bool | None:
    """Ora sistemului e luată de pe internet? None = nu se poate ști (fără systemd)."""
    if os.path.exists(SYNC_FILE):
        return True
    try:
        r = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 or r.stdout.strip() not in ("yes", "no"):
        return None
    return r.stdout.strip() == "yes"


def has_internet(timeout: float = 4) -> bool:
    for host, port in CHECK_HOSTS:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def system_uptime() -> float | None:
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except (OSError, ValueError):
        return None


def hhmm(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


def when(ts: float, other: float) -> str:
    """„HH:MM”, cu ziua în față dacă cele două momente nu sunt în aceeași zi."""
    if time.strftime("%Y%m%d", time.localtime(ts)) == time.strftime("%Y%m%d", time.localtime(other)):
        return hhmm(ts)
    return time.strftime("%d.%m %H:%M", time.localtime(ts))


def duration(seconds: float) -> str:
    m = int(seconds // 60)
    if m < 60:
        return f"{max(1, m)} min"
    h, m = divmod(m, 60)
    if h < 48:
        return f"{h} h {m} min" if m else f"{h} h"
    return f"{h // 24} zile {h % 24} h"


class Presence:
    def __init__(self, engine, cfg: dict):
        self.engine = engine
        self.heartbeat_url = (cfg.get("notify") or {}).get("heartbeat_url") or ""
        self.min_outage = 120            # s: sub atât nu anunțăm (o sughițare a routerului)
        self.offline_since: float | None = None
        self.last_hb = 0.0

    def startup_message(self, now: float, last_sample: float | None, uptime: float | None,
                        synced: bool = True) -> str | None:
        """Mesajul de la pornire, sau None dacă a fost doar o repornire scurtă a serviciului. `now` = momentul
        pornirii serviciului (cu ora sincronizată), `uptime` = de cât timp mergea Pi-ul atunci, `last_sample` =
        ultima citire salvată înainte de pornire. Fără ora de pe internet (`synced` False) durata nu se poate ști."""
        booted = uptime is not None and uptime < 300
        what = "Pi-ul a pornit" if booted else "Amper a pornit din nou"
        if not synced:
            if not booted:
                return None
            last = f" Ultimele date salvate sunt de la {time.strftime('%d.%m %H:%M', time.localtime(last_sample))}." \
                if last_sample else ""
            return f"🔌 {what}. Ora Pi-ului nu e încă sincronizată (fără internet?), deci nu știu cât a lipsit.{last}"
        gap = now - last_sample if last_sample else None
        if not booted and (gap is None or gap < 300):
            return None
        if gap and gap > 0:
            return f"🔌 {what}. Nu au fost date între {when(last_sample, now)} și {hhmm(now)} ({duration(gap)})" + \
                   (" — probabil o pană de curent." if booted else ".")
        return f"🔌 {what}."

    async def wait_synced(self, limit: float = SYNC_WAIT, step: float = 5) -> bool | None:
        """Așteaptă ora de pe internet (cel mult `limit` s). True / False (n-a venit) / None (nu se poate ști)."""
        t0 = time.monotonic()
        while True:
            ok = await asyncio.to_thread(clock_synced)
            if ok is not False or time.monotonic() - t0 >= limit:
                return ok
            await asyncio.sleep(step)

    def on_check(self, online: bool, now: float) -> str | None:
        """Starea internetului la o verificare; întoarce mesajul de revenire, dacă e cazul."""
        if not online:
            if self.offline_since is None:
                self.offline_since = now
                log.warning("fără internet")
            return None
        if self.offline_since is None:
            return None
        since, self.offline_since = self.offline_since, None
        log.info("internetul a revenit (lipsă %.0f s)", now - since)
        if now - since < self.min_outage:
            return None
        return f"🌐 Amper a revenit online. Fără internet între {hhmm(since)} și {hhmm(now)} ({duration(now - since)})."

    async def run(self) -> None:
        eng = self.engine
        synced = await self.wait_synced()
        # momentul pornirii serviciului și cât mergea Pi-ul atunci, pe ceasul de acum (sincronizat, dacă se poate);
        # ultima citire = cea de dinainte de pornire (citirile scrise cu ora veche nu strică intervalul)
        ran = time.monotonic() - getattr(eng, "started_mono", time.monotonic())
        up = system_uptime()
        last = getattr(eng, "boot_last_sample", None)
        if last is None and not hasattr(eng, "boot_last_sample"):
            last = await asyncio.to_thread(eng.db.last_sample_ts)
        msg = self.startup_message(time.time() - ran, last, None if up is None else up - ran,
                                   synced=synced is not False)
        if msg:
            eng.notifier.send(msg, title="Amper: pornit", priority="default")
        http = None
        try:
            import aiohttp
            http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
            while True:
                now = time.time()
                online = await asyncio.to_thread(has_internet)
                msg = self.on_check(online, now)
                if msg:
                    eng.notifier.send(msg, title="Amper: online", priority="default")
                if online and self.heartbeat_url and now - self.last_hb >= 60:
                    try:
                        async with http.get(self.heartbeat_url) as r:
                            r.raise_for_status()
                        self.last_hb = now
                    except Exception as e:
                        log.warning("semnal de viață nelivrat: %s", e)
                await asyncio.sleep(30)
        finally:
            if http:
                await http.close()
