# CLAUDE.md — context pentru continuarea proiectului

> Repo pentru distribuție (vezi `BRIEF-amper-distributie.md`). **Nimic personal în fișierele urmărite de git**:
> IP-uri, nume tailnet, e-mailuri, topic ntfy, parole, MAC-uri, rețele WiFi, utilizatori Linux stau în `LOCAL.md`
> (ignorat de git, doar pe laptopul autorului). „Instalația de referință” mai jos = instalația autorului.

## Ce este
`amper` înlocuiește SolarAssistant pe un Raspberry Pi 4 (Raspberry Pi OS Lite 64-bit) al unei instalații off-grid.
Utilizatorul (autorul proiectului, inginer mecanic, vorbește română — răspunde în română) vrea în primul rând să vadă SOC-ul și
starea fiecărui modul în timp real și să fie alertat pe telefon când un BMS oprește încărcarea fără să semnaleze
(i s-a întâmplat cu un Daly și a rămas fără curent).

## Hardware la locație
- 3 module LiFePO4 48 V (16S), **105 Ah** fiecare, cu **BMS Daly**, fiecare pe câte un cablu **USB-UART** propriu (UART nu se
  poate pune în paralel) sau prin modulul Bluetooth al BMS-ului (toate trei au nume „DL-…”). Încă neaduse la locație.
- **3 pachete Seplos V2** în paralel pe același **RS485**, adresele **1, 2, 3**, la **19200** baud, prin adaptor
  USB **CH340** (`usb-1a86_USB_Serial-if00-port0`). Confirmat pe hardware 2026-10-25: răspund la CID2 0x42.
  Măsurat: o citire (0x42 + 0x44) ≈ 0,19 s; **fără pauză între tranzacții, pachetul întrebat imediat după altul nu
  răspunde** (50 ms ajung) → `SeplosDriver.bus_gap = 0.1` (`_Bus.last_end`). Growatt: o citire ≈ 0,33 s.
  Driverele de pe același port își împart portul (`drivers/base.py`, `get_bus`). BMS-ul nu are ecran.
- Invertor **Growatt SPF 5000 ES** (off-grid), Modbus RTU pe portul USB/RS232, prin adaptor **Exar XR21V1410**
  (`usb-04e2_1410-if00-port0`) — confirmat că răspunde la 9600, adresa 1. A avut o problemă: citirile PV rămân
  „înghețate” după deconectarea panourilor. Utilizatorul plănuiește să-l înlocuiască cu un **Deye 8 kW monofazat** —
  atunci va fi nevoie de un driver Deye nou (Modbus, registre holding).
- Posibil în viitor: acumulator Ecobat PowerCube P15A (BMS Daren Hi-Tec, RS485/CAN, protocol Pylon/Victron/Growatt).
  Notele din manual (porturi, pini, DIP, 9600 bps, ipoteza PACE/Pylon): `docs/powercube-p15a.md`; driverul: `pace.py`.

## Arhitectură
- `amper/drivers/` — câte un driver pe tip (`daly.py`, `seplos.py`, `growatt_spf.py`, `simulator.py`); `read()` e
  blocant și rulează în thread. Convenție: curentul/puterea bateriei **pozitive = încărcare**.
- `engine.py` — buclă de citire pe dispozitiv (`poll_interval` 2 s), stare curentă, salvare în SQLite la 10 s,
  integrare energie zilnică. Starea se trimite pe WebSocket imediat după fiecare citire reușită (`_push`), nu doar la tick.
- `alerts.py` — reguli + histerezis (o condiție trebuie să persiste `hold` s; se închide după 180 s de absență).
  Regula cheie: `not_charging` (banca se încarcă, modulul are I ≈ 0, SOC < 97%, 10 min).
  2026-11-01 (cerut: „foarte multe și inutile”): `alerts.only_important` (implicit true) → `AlertManager.process` ține
  doar `IMPORTANT` (bms_protection, charge/discharge_mos_off, not_charging, inverter_fault, mos_forced_off, comm_lost, user);
  celelalte deschise se închid în tăcere. `normal_at_full`: protecțiile toate din `FULL_PROT` (tensiune/SOC mare) +
  `is_full` (SOC ≥ full_soc sau media celulelor ≥ `full_cell_volts` 3,40) → fără alertă; `is_full` scutește și
  charge_mos_off / not_charging. Testele vechi ale regulilor folosesc `only_important: False`.
- Ceasul: Pi-ul n-are RTC; la boot ora e cea din `/var/lib/systemd/timesync/clock`, apoi NTP o face să sară
  (2026-10-25: +4 min → alerte false `comm_lost`). `Engine.check_clock()` (la fiecare tick) detectează saltul
  (diferența time.time − monotonic > 5 s) și mută `started`, `last_ok` și momentele alertelor cu același salt.
- Energia stocată (kWh, 2026-11-01): `DeviceState.nominal_voltage()` = config `nominal_voltage`, altfel celule × 3,2 V
  (`cells_n` = ultimul număr complet de celule), altfel 51,2 V; `Engine._bank` dă `kwh` și `capacity_kwh` adunate pe
  pachete (Ah × V nominală al fiecăruia). NU tensiunea de moment (la plin ieșea 17,3 în loc de 16,1 kWh).
  `app.js` `capKwh` = `bank.capacity_kwh`. Integrările de energie (curent × tensiune de moment) rămân cum sunt.
- `notify.py` — ntfy (JSON publish) și Telegram, cu coadă de reîncercare.
- `db.py` — `pack_samples` / `inverter_samples` (brute, 14 zile) + `*_5m` (agregate permanente), `energy_daily`, `alerts`.
- `web.py` (aiohttp) + `web/` — PWA în vanilla JS, fără CDN (fonturi Barlow locale), WebSocket `/api/ws`.
  Parola (`web.password` sau `web.password_hash`, vezi `auth.py`) protejează `/api/*` cu un cookie; cererile de pe
  127.0.0.1/::1 (kiosk-ul) sunt scutite de cookie, dar scrierile cer parola din nou.
- Teme (`app.js`, `LOOKS`: `cadrane`, `flux`, `carduri`), toate întunecate (tema luminoasă a fost scoasă): fiecare
  are `html()` (schelet, desenat o dată) și `update(root, homeData())`. Alegerea e în localStorage (`look`), din
  Setări (rotița); `?tema=<nume>` în adresă o impune (pentru kiosk). Bateria deschide ecranul `view-packs`.
- Dispozitive „conectate”: `DeviceState.connected` = a răspuns în ultimele `connected_days` (5) zile, la pornire
  după DB (`Database.last_seen`), apoi după `seen_at`. Cele neconectate nu se afișează (`app.js`, `connected()`) și
  nu dau `comm_lost`. `Engine.expire_devices` (la fiecare tick): după 5 zile fără răspuns → deconectat automat
  (`alerts.drop_device`, o notificare), rămâne în config și revine singur dacă răspunde (cerut 2026-10-28, după
  alertele Seplos rămase din 26.10 cu adaptorul scos). `check_clock` mută și `seen_at`.
- `deploy/install.sh` — instalare/actualizare idempotentă, cu `autoconfig` (scanare porturi → completează config).
- `deploy/kiosk.sh` — kiosk pe HDMI: utilizator `kiosk`, serviciul `amper-kiosk` (cage + Chromium `--kiosk` la
  `http://localhost:8080`, PAM pe tty1, `Conflicts=getty@tty1`), `graphical.target`; `--remove` revine la consolă.
  Lansatorul `/usr/local/bin/amper-kiosk-browser` așteaptă serverul (max. 90 s) înainte de Chromium.

## Ce e verificat și ce NU
Verificat: teste unitare pe cadrele de protocol (Daly checksum, cadrul publicat Seplos `~20004642E00200FD37`,
lungimea răspunsului Seplos de 75 de octeți, CRC Modbus), alertele în simulare, instalarea pe Ubuntu (systemd simulat).

**De verificat pe hardware** (încă nu s-a rulat pe dispozitivele reale):
1. Daly: adresa gazdei (0x40 vs 0x80), semnul curentului (`invert_current`), BMS-ul care adoarme, Bluetooth pe același UART.
2. Seplos: baudrate (19200/9600); în `decode_status` (CID2 0x44), poziția octetului de stare a comutatoarelor
   (`custom[6]`, bit0 = descărcare, bit1 = încărcare) e după documentația V2 — de confirmat cu afișajul BMS-ului.
3. Growatt: semnul lui `Bat_Watt` 77–78 (`battery_power_sign`). `GET /api/debug/inverter` arată registrele brute.

## Daly: cablu, Bluetooth, detectare automată (adăugat 2026-10-25, netestat pe module reale)
- `daly.py`: `DalyProtocol` (comenzi/decodare) + `DalyDriver` (UART, `port:`) + `DalyBleDriver` (`ble:` MAC/nume,
  adresa gazdei implicită 0x80). `ble.py`: bleak (python3-bleak) într-o buclă asyncio proprie; serviciul 0xFFF0,
  notificări 0xFFF1, scriere 0xFFF2 — UUID-uri DE VERIFICAT pe modulele reale (există fallback pe orice
  notify+write din 0xFFF0). Modulele Daly „noi” cu protocol Modbus prin BLE NU sunt suportate.
- (2026-12-05) `daly_auto.py` (căutarea din fundal) SCOS; vezi „Căutarea dispozitivelor doar la cerere”.
  `daly_probe.py` = `make/check_bms/probe` (încercarea unui modul găsit, la cerere). Engine-ul trimite notificare la
  prima conectare a unui dispozitiv.
- Pe Pi: Bluetooth era blocat din rfkill; `amper.service` face `rfkill unblock bluetooth` + `bluetoothctl power on`
  la pornire (ExecStartPre cu „+”). WiFi rămâne blocat (Pi-ul e pe Ethernet). Politica D-Bus BlueZ permite oricărui
  utilizator, deci `amper` nu are nevoie de grupul bluetooth. La 2026-10-25 nu era niciun dispozitiv BLE în raza Pi-ului.
- Atenție la editarea fișierelor cu Python pe Windows: `open(p, "w")` scrie CRLF — a stricat `install.sh` o dată.
  Folosește `newline="\n"` sau convertește după.

## WiFi și mutarea Pi-ului (2026-10-25)
- Cardul va fi mutat într-un Pi nou, la locația modulelor Daly, unde e doar WiFi (fără cablu); monitorul vine luna
  următoare. WiFi-ul era blocat din rfkill → deblocat (și `amper.service` face `rfkill unblock wifi` la pornire).
- `amper/wifi_setup.py` + `amper-wifi.service` (root): fără internet `wifi_setup.offline_minutes` (2) → hotspot NM
  „Amper-Setup” (mode ap, ipv4 shared, 10.42.0.1), DNS-ul hotspotului trimite totul la 10.42.0.1
  (`/etc/NetworkManager/dnsmasq-shared.d/amper-portal.conf`), pagina pe portul 80 cu rețelele scanate înainte.
  Conectarea salvează profilul `wifi-<SSID>` (prioritate 10); la eșec îl șterge și repornește hotspotul.
  `--test-ap N` = test forțat N secunde (testat pe Pi, cu cablul băgat: rețea, pagină, DNS, oprire curată).
  NETESTAT: conectarea efectivă a unui telefon și a Pi-ului la o rețea aleasă din pagină.
- Kiosk: `ExecStartPre` verifică `/sys/class/drm/card*-HDMI-A-*/status`; fără monitor reîncearcă la 30 s.

## Copia de siguranță (2026-10-25)
- `deploy/backup.sh` (rulat ca root de `amper-backup.timer`, zilnic 00:00, Persistent): datele (`sqlite3 .backup`,
  /etc/amper, daly-auto.json, /var/lib/tailscale) → `gdrive:back-up/back-up` (14); clona = imagine nouă cât spațiul
  folosit +30% +1 GB, aceleași partiții și același label-id (PARTUUID), rsync din sistemul viu, DB prin `.backup`,
  `pigz | rclone rcat` → `gdrive:back-up/clona`, săptămânal (luni 00:00, sau dacă nu există nicio clonă), se păstrează 1, cea veche ștearsă definitiv (`--drive-use-trash=false`, cerut de utilizator). `amper-grow-root.service` extinde rădăcina la pornire.
- rclone: `/etc/amper/rclone.conf` (root 600), remote `gdrive`, scope `drive.file`. Autorizat de utilizator prin
  link Google + adresa 127.0.0.1:53682 de după redirect, trimisă la `rclone config create` care aștepta pe Pi.
- `install.sh --restore <tar.gz>` pune datele la loc pe o instalare nouă. `amper notify "mesaj"` = notificare din scripturi.

## Planificat: Pi-ul ca „BMS al băncii” (de pornit după ce Daly sunt conectate)
Aprobat de utilizator pe 2026-10-25, încă neînceput. Pi-ul coordonează banca mixtă prin invertor:
(1) pachet care nu mai acceptă încărcare → scade curentul maxim de încărcare (holding 34); (2) celulă aproape de
limită în orice pachet → scade curentul la final; (3) decizii după SOC-ul real, nu după tensiune; (4) reset SOC Daly
la 100% la bancă plină. Etapa 1: doar Modbus, puține scrieri (uzura memoriei invertorului), întâi „mod observare”.
Etapa 2: emulare BMS (Pylontech?) pe portul BMS al invertorului — adaptor nou + manualul SPF 5000 ES.
Reguli: nu se ating protecțiile BMS, limitele invertorului rămân plasa de siguranță, watchdog, activare doar de utilizator.

## Idee ținută minte (2026-10-29, „deocamdată nu integra”): dispozitive necunoscute
- „Raport de dispozitiv necunoscut”: la căutare, ce răspunde dar nu se potrivește → adaptorul USB, vitezele, cererile
  și răspunsurile brute (doar comenzi de CITIRE; Modbus: registrele uzuale; BLE: nume, servicii, notificări).
- Asistent „Compară cu ecranul aparatului”: utilizatorul scrie 3–4 valori de pe afișaj, Amper caută în răspunsurile brute
  registrul + scara (ex. 52,8 V = registrul 183 × 0,01) → harta se completează din 2–3 rapoarte.
- Trimitere: (a) fișier trimis de utilizator (e-mail/WhatsApp, fără server) — recomandat; (b) server propriu, cu acord
  și date personale șterse (serie, MAC). Utilizatorul nu vrea conturi externe. Nicio scriere spre un aparat necunoscut.

## Alerte proprii + cifra de pe Alerte (2026-10-26)
- Tabela `user_alerts`; `alerts.METRICS` (SOC bancă, SOC minim modul, tensiune, celule min/max, temperatură module,
  PV, consum, încărcare, rețea, temperatură invertor); `evaluate_user` cu histerezis (marjă per metrică), durată
  minimă (`hold_s`), nivel info/warning/critical, `notify_clear`. API `/api/user-alerts` (GET/POST, POST/DELETE /<id>).
  În aplicație: Alerte → „Alertele mele” → „+ Adaugă alertă” cu șabloane. Nivelul info nu apare ca banner.
- Cifra roșie de pe Alerte = alertele active nevăzute (văzute = deschis tabul Alerte; în localStorage, per telefon).

## Setări → Info (2026-10-26)
- `amper/sysinfo.py` (ca utilizatorul amper; grupul video pentru `vcgencmd get_throttled`) → `GET /api/system`.
- Schimbarea WiFi: `amper-wifi` (root) are un API local 127.0.0.1:8091 cu token în `/run/amper-wifi/token`
  (grup amper): `/scan`, `/status`, `POST /connect`. `WifiSetup.switch`: profil nou `wifi-<SSID>` prioritate 20;
  dacă nu se conectează sau nu are internet în 40 s → șterge profilul și reactivează rețeaua veche.
  Web: `/api/wifi/scan|status`, `POST /api/wifi/connect` (cere parola+cookie, ca setările invertorului).
- Lecție (2026-10-26): o rețea WiFi aleasă și-a pierdut internetul imediat după schimbare. De atunci: fără internet `offline_minutes` → `try_known_networks` încearcă pe rând rețelele salvate din zonă
  (cea curentă ultima); cea cu internet devine prioritate 20, restul 10; hotspotul pornește doar dacă niciuna nu merge.
- Utilizatorul NU vrea conturi externe (healthchecks.io refuzat); `notify.heartbeat_url` rămâne gol.

## Prezență / pene (2026-10-26)
- După o pană de curent, routerul (4G) a pornit fără internet ~30 min; amper-wifi a pornit hotspotul și a revenit
  singur pe WiFi când a revenit internetul.
- `amper/presence.py` (pornit din `Engine.run`): „🔌 a pornit” (uptime < 5 min sau date lipsă > 5 min, cu intervalul
  din `db.last_sample_ts`), „🌐 a revenit online” (întrerupere > 2 min), semnal de viață GET la 60 s către
  `notify.heartbeat_url` (opțional; utilizatorul nu vrea conturi externe, deci gol).

## Actualizare automată a aplicației (2026-10-26)
`web.py` calculează `app_version` (amprenta fișierelor din web/, cache 30 s) și o pune în fiecare snapshot; `app.js`
(`checkVersion`) se reîncarcă singur când se schimbă — nu în timpul unei editări, cel mult o dată pe minut.
Ecranul principal ascunde „comm_lost” (doar notificare + Alerte) și arată doar pachetele care comunică (`packs()`).
Alertele deschise supraviețuiesc repornirii (coloana `alerts.key`, `AlertManager.restore`): înainte, fiecare
repornire le închidea și le retrimitea pe telefon — utilizatorul a primit aceleași alerte de mai multe ori pe 2026-10-26.

## Notificări în aplicație — Web Push (2026-10-25)
- `amper/webpush.py`: RFC 8291 (aes128gcm) + VAPID ES256, cu python3-cryptography; cheile în
  `/var/lib/amper/vapid.json` (și în backup); abonamentele în tabela `push_subs` (404/410 → șterse).
  API: `GET /api/push/key`, `POST /api/push/subscribe|unsubscribe`; `sw.js` afișează notificarea la `push`.
- Apple respinge VAPID cu `sub` inventat (`https://amper.local` → 403 BadJwtToken); `sub` = `web.public_url`
  (pus în config pe Pi) sau numele Tailscale al Pi-ului (`webpush.public_url`). Cu adresa reală, Apple acceptă.
- `Notifier._deliver` trimite pe fiecare canal (webpush, ntfy, telegram) și reîncearcă doar canalele eșuate.
- HTTPS: utilizatorul a activat „HTTPS Certificates” în Tailscale; pe Pi `tailscale serve --bg --https=443
  http://127.0.0.1:8080` → https://amper.<tailnet>.ts.net (config-ul serve stă în starea tailscaled).
  Cererile prin proxy au `X-Forwarded-For`/`Tailscale-User-Login` → `local()` le tratează ca externe (cer parola).
- ntfy (topic aleator `baterii-<hex>`, generat de install.sh) rămâne ca rezervă.

## Defecte și avertismente (2026-10-25)
- Growatt: după V0.17, registrul de intrare 40 = codul defectului (`FAULTS`), 41/42 = biții de avertisment
  (`WARNINGS`, cu flag dacă se notifică; 0x8000 „PV insuficient” doar informativ). Înainte se citeau greșit 42/43.
- Seplos: `ALARM_EVENTS` = custom[0..5] din 0x44, după documentația V2 (DE VERIFICAT), împărțite în
  `protections` (critic, regula `bms_protection`) și `alarms` (avertisment, `bms_alarm`).
- Daly: `split_faults` — „(nivel 1)” = avertisment, restul (nivel 2, hardware) = protecție.

## Daly pe hardware (2026-10-26) — instalația de referință, Pi pe WiFi
- Toate 3 găsite automat prin Bluetooth (protocolul vechi, adresa gazdei 0x80), nume `DL-<12 hex>`
  (legăturile în `/var/lib/amper/daly-auto.json`; din 1.1.0 mutate în config). Semnul curentului e corect
  (negativ la descărcare). Daly 2 NU e legat la bancă (utilizatorul nu are cablu) — dă SOC 0/0 cicluri/MOSFET 0 sau
  dispare din Bluetooth (probabil BMS adormit).
- Daly 1 răspundea la jumătate din citiri cu starea „goală” (SOC 0, rămas 0, 0 cicluri, MOSFET-uri 0) → alerte false.
  `DalyProtocol._check_glitch` respinge o astfel de citire dacă vine la <10 min după una bună.
- BLE: răspunsuri întârziate de la comanda anterioară → `exchange(..., done=)` așteaptă cadrele comenzii cerute.
  La oprirea serviciului modulele rămâneau „conectate” în BlueZ și nu se mai anunțau → SIGTERM face oprire curată
  (închide legăturile) și `_resolve` face `bluetoothctl disconnect` + caută iar.
- GRAV, reparat: citirile BLE blocate ocupau firele comune `asyncio.to_thread` → se oprea citirea tuturor
  dispozitivelor, inclusiv a invertorului. Acum fiecare dispozitiv are `ThreadPoolExecutor(max_workers=1)` propriu și
  nu pornește o citire nouă peste una în curs (`Engine.poll_device`).
- Seplos: adaptorul CH340 nu mai e legat la Pi după mutare.
- Parametri Daly citiți 2026-10-26 (`GET /api/daly/<id>/params`, comenzile 0x50–0x63, doar citire), interpretare:
  0x50 105 Ah, 3,2 V nominal; 0x51 16 celule; 0x59 celulă 3,65/3,60 V (sus) și 2,30/2,80 V (jos);
  0x5A pachet 58,4/58,0 V și 36,8/48,0 V; 0x5B curent ±180/±100 A (Daly 3: ±144/±100); 0x5C temperaturi
  încărcare 55/65 °C sus, -35/-40 °C jos (protecția la frig practic dezactivată!), descărcare 65/70 și -35/-40;
  0x5D SOC 100/102 % și 20/10 %; 0x5E 500 și 20 (mV?), 10/15 °C (neclar); 0x5F echilibrare de la 3,20 V, la
  diferență 50 mV; 0x60 scurtcircuit 1500 A (Daly 3: 1200 A); 0x53 somn după 3600 s; firmware 31_2306 / 31_2207,
  hardware „BMS-GD2…”. Nimic schimbat în BMS-uri.
- Setări BMS în aplicație (Bateriile → ⚙ pe fiecare Daly): `amper/daly_params.py` (`FIELDS`, limite LiFePO4 16S),
  `GET/POST /api/daly/<id>/settings` (scriere: parolă+cookie, jurnal `settings_log`, notificare). Scrierea = comanda
  de citire − 0x40 cu blocul întreg de 8 octeți, apoi citire înapoi și comparare — regula protocolului, NEVERIFICATĂ
  — utilizatorul a confirmat pe 2026-10-26 că scrierea FUNCȚIONEAZĂ pe BMS-ul real. Rolul pragurilor = POZIȚIA
  (1.0.0-beta.8, dovedit 2026-10-29: cell_lo_b 2,95 V → Daly 3 „celulă mică (nivel 2)” și a tăiat la 2,93–2,95 V):
  [sus nivel 1, sus nivel 2, jos nivel 1, jos nivel 2], nivel 2 = protecție (taie). `CONFIRMED` = {0x59, 0x5A};
  0x5B/0x5C „neconfirmat pe hardware”. `describe` dă `level`, `role_text`, `alert` (protecție mai puțin severă).
  Valorile din fabrică Daly 1/3 (3,65/3,60, 2,30/2,80) sunt „inversate”. Setările actuale (toate 3): 0x59 =
  3,55/3,60/2,95/2,85 V, 0x5A = 57,0/57,5/47,0/45,6 V.
- Celule lipsă la 0x95 (Daly 3 BLE, 2026-10-29: 15/12/10 din 16): `DalyProtocol._read_cells` reîncearcă o dată, apoi
  ultimele complete ≤ `CELLS_KEEP_S` (120 s) cu `raw.cells_age`/`cells_missing`, altfel `cells = []`.
- Adaptor scos (1.0.0-beta.8): `DeviceState.port_missing()` (port /dev/… inexistent) → `alerts.evaluate` dă o singură
  condiție `comm:port:<port>` (rule comm_lost, device None, `members`, `replaces` = cheile comm:<id>, închise în
  tăcere). `drop_device` scoate dispozitivul din `members`; alerta se închide în tăcere la ultimul.
- `alerts.mos_note`: la `bms_protection` se spune dacă MOSFET-ul e chiar oprit sau e doar semnal (Daly 2, 2026-10-29).
- Comenzi Daly (1.0.0-beta.10, cerute 2026-10-29; NEVERIFICATE pe hardware — se testează cu utilizatorul, pas cu
  pas, la consum mic, câte un BMS): `amper/daly_actions.py` (`ACTIONS`): 0x00 repornire, 0xD9 descărcare, 0xDA
  încărcare (data[0] 01/00), 0x21 SOC ([an−2000, lună, zi, oră, min, s, SOC×10 BE], ora locală). `execute` verifică
  citind înapoi: MOSFET → 0x93 după 1 s (dacă rămâne oprit, motivul din 0x98); SOC → 0x90 ±0,5 %; repornire →
  așteaptă ≤ 60 s, ciclurile (0x94) și capacitatea (0x50) trebuie să fie aceleași, altfel `critical` (notificare 🔴).
  `precheck` (pe server): oprire dsg refuzată dacă celelalte cu dsg pornit nu duc `load_power / V` (sau curentul
  băncii) × 1,3 cu limitele 0x5B nivel 1 (dis_a / chg_a, cache 1 h în web.py) ori dacă n-ar rămâne niciunul; chg la
  fel cu curentul de încărcare; repornire: un singur BMS odată și restul cu ambele MOSFET-uri pornite. La MOSFET-uri
  refuzul e doar avertisment: cu `force: true` (a doua confirmare în aplicație) oprirea se face oricum — cerut
  2026-10-29 („indiferent de celelalte”, pentru intervenții la conexiuni); repornirea nu se poate forța. `Support`
  (tabela meta, cheia firmware 0x62 + adresa): 2 eșecuri la rând fără motiv raportat → nesuportată.
  API: `GET /api/daly/<id>/actions`, `POST …/action {action, value?, app_password}` (confirm „comandă BMS”, daly_lock,
  409 dacă e ocupat/refuzat), `POST …/actions/retry`; în PRO_ONLY. `settings_log` „comandă: …”, notificare ⚙️.
  Engine: `DeviceState.restart_until` (fără comm_lost, card „Repornește…”), `forced` {chg|dsg: ts} în meta
  `daly_forced`, șters când citirea arată MOSFET-ul pornit; alerta `mos_forced_off` (warning) după
  `alerts.mos_forced_minutes` (30). UI: `loadCmds/renderCmds/runCmd` în app.js, `#bms-cmds` în view-bms.
  Plan de test pe hardware (cu George): Daly 1 dsg off/on, chg off/on, repornire (durată, setări, cicluri, BLE),
  MOSFET oprit rămâne după repornire?, SOC la Daly 3 după tensiune, apoi Daly 2 (fw 11_2506, 0x40).
- Sănătatea celulelor (1.0.0-beta.10, cerută 2026-10-29; varianta C aleasă din 3 machete, rândul ULTIMUL în
  Bateriile): `amper/cell_health.py`. `Tracker.observe` (din Engine, la fiecare citire de pachet cu toate celulele,
  nu `cells_age`): episoade „chg” (I > 1 A și max ≥ 3,40 V) / „dis” (min ≤ 3,10 V) → un rând pe episod (momentul cel
  mai extrem, `EPISODE_GAP` 1 h), abaterile față de media modulului în mV; „ir” = ΔV celulă / ΔI la salt ≥ 15 A în
  ≤ 30 s (mΩ, max 1/5 min). Tabela `cell_events` (120 de zile). `analyze` (28 de zile): mediane chg/dis, de câte ori
  e la capăt, rezistența relativă, `score` (100 − 0,6·(mV−5) − 0,4·(%R−5) − 5 dacă mereu aceeași), nivel <70 de
  urmărit, <90 ușor diferită, `trend` 8 săptămâni, `describe` (text). `weekly` luni ≥ 9:00 (meta `cell_health_last`,
  din maintenance_loop): notificare doar pentru nivel 2 sau ușor diferită dar mereu la capăt (≥ 70%), url `/?v=cells`.
  API `GET /api/cells/health` (ambele ediții). UI: `#ch-row` (după lista din Bateriile), `view-cells`, `loadCells`.
  `loadCells`: un cartonaș `.rk-grp` pe modul (titlul `.rk-h`), cu rândurile `.rk` pe o linie: „Celula N” · valorile · starea, scorul în dreapta; fără graficul pe 8
  săptămâni (cerut 2026-10-31).
  1.0.0-beta.16 (cerut 2026-11-01, „acuratețe mai mare”; utilizatorul a verificat prin SSH că modulul „lipsă” era
  în regulă): „ir” = regresie V–I pe fereastra `IR_WINDOW` 120 s (≥ `IR_MIN_SAMPLES` 6, variație ≥ `IR_RANGE_A`
  10 A, r² median ≥ 0,8, buffer golit la salt de ceas); episoadele = media celor `EPISODE_TOP` 5 citiri cele mai
  extreme (fără echilibrare dacă sunt destule); `cell_events.meta` (coloană nouă, JSON n/bal/di/r2); analiza ocolește
  episoadele doar cu echilibrare, rezistența relativă pe fiecare măsurătoare, `confidence` high/medium/low (MAD,
  `SURE_EVENTS` 8) → UI „sigur/probabil/incert” sub scor; `weekly` nu notifică pentru „low”.
  NEVERIFICAT pe date reale: pragurile (3,40/3,10 V, 10 A, scorul) se pot ajusta după primele săptămâni.
  1.1.1-beta.2 (cerut 2026-12-08, după descărcarea completă din 30.11 pe 3 Seplos: 🔴 „celula 6 … cu 276 mV sub medie
  (și încă 25)”; general, pentru orice BMS): `Tracker.observe(..., chemistry=)` folosește fiecare citire cu una
  întârziere (`hold`/`prev`): `despike` = o celulă care sare > `SPIKE_V` 50 mV față de citirea dinainte ȘI de după
  (același sens, curentul variază < `SPIKE_FLAT_A` 2 A) primește media vecinelor; „la rând” = citirile consecutive ale
  modulului, oricât de rare. Un episod chg/dis pornește după `RUN` 3 citiri la rând cu condiția ținută (`run`); se
  salvează doar cu ≥ `MIN_N` 3 citiri. „dis” = abaterile la PUNCTUL FIX (`dis_mark` 3,05 V, prima trecere a celulei
  minime; media a 2 citiri înainte + ea + 2 după), meta `at`; deficitul în Ah (`_dis_track`, curentul raportat de
  BMS, trapez, pauze > `AH_GAP` 300 s sărite): Ah ieșiți între celula minimă la `deficit_v` 3,00 V (`weak`) și mediana
  celulelor la 3,00 V; încărcarea / pauza > 1 h înainte → `lower` (limită de jos, „cel puțin”); `pct` = Ah /
  `capacity_ah` din citire. Pragurile din `CHEMS` după `chemistry` din config (lipsă / necunoscută → LiFePO4; Amper nu
  află chimia de la BMS). `analyze`: ignoră episoadele cu n < 3 și „dis” fără `at` (vechile extreme); `dis_penalty`:
  deficit < `DEFICIT_OK` 5 % normal, 5–10 % 🟠, > 10 % sau `rising` (ultimele 3 zile, +0,5 puncte fiecare, ultima ≥ 5 %)
  🔴; deficit `lower` → și mV-ul la punctul fix; fără deficit → mV (< `DIS_MV_OK` 60 normal, > `DIS_MV_RED` 150 🔴),
  iar celulele unui modul a cărui cea mai slabă are deficit măsurat < 5 % sunt normale (`deficit_bound`); deficitul
  contează doar cu ≥ 3 descărcări ale modulului; 🔴 (și +5 „mereu la capăt”) doar cu ≥ `MIN_EVENTS` zile diferite.
  `weekly`: cel mult `NOTIFY_CELLS` 3 celule (fiecare tradusă separat), „Celelalte, în aplicație.”. Teste:
  `tests/test_cell_health.py` (S3 c6 → 🟠, același pe Daly BLE la 5–10 s cu zgomot/celule vechi/salt, citirea izolată
  din 07.12, deficit 12 % → 🔴, limita de jos, creșterea, o zi = fără roșu, 3 celule în notificare).
  NEVERIFICAT pe date reale; DE DISCUTAT (spuse utilizatorului): pragul de 60 mV la 3,05 V (celulele lui cu ~4 % dau
  ~92–101 mV), punctul fix și la „chg” (3,45 V), rezistența măsurată la tăierea protecției (celula slabă la cot →
  +50–70 % în teste).
- 2026-10-28 (1.0.0-beta.7): la 0x5F octeții 4..7 se schimbă singuri între citiri (Daly 1: `…00014b32` →
  `…700c7232`); `write_field` compară acum doar octeții câmpului (restul → doar avertisment în jurnal). Scrierea
  bal_start 3,40 V / bal_diff 20 mV s-a aplicat pe 3 Daly (firmware 31_2306, 31_2207, 11_2506).

## Parametrii Seplos V2 (1.0.0-beta.18, în pregătire; citire verificată pe hardware 2026-11-03)
- `SeplosDriver.read_params()` = 0x47 (INFO = adresa), prin `transact`/`bus_gap`, doar la cerere; `decode_params`:
  adresa, n (60), valorile u16 BE, octeți de stare/comutatoare (structură necunoscută, `extra`), modelul ASCII de la
  coadă („1101-LB03”, „1101-NY01”). 0x51 = model + „CAN:…”; 0x4F = fără date. Cadrele reale în `tests/test_seplos_params.py`.
- `amper/seplos_params.py`: `FIELDS` (idx = „Num” din BatteryMonitor V16.4 → Parameter Manage). CONFIRMATE: 0–11
  (celule mV, 8 = pornire echilibrare, schimbată de utilizator și recitită; 10/11 pachet 10 mV) și 58 (capacitate
  0,01 Ah). Restul PROBABILE, `locked` (12–17 pachet, 20–49 temperaturi 0,1 K −273,1, 50–56 curenți s16 0,01 A).
- API: `GET /api/seplos/<id>/params` (cadru brut + valori), `GET/POST /api/seplos/<id>/settings` (PRO_ONLY).
  UI: ⚙ și la `seplos`; `loadBms` după `bmsKind()`, comenzile doar la Daly; câmpurile `locked` = „neconfirmat”.
- Scrierea 0x49: NEVERIFICATĂ, format INFO ipotetic (`write_info`: adresa, index 1 o., valoare u16); oprită implicit
  (`seplos.allow_write: false`); doar confirmate, limite LiFePO4 16S, parolă, 0x47 → 0x49 → 0x47 și compararea TUTUROR
  valorilor, `settings_log`, notificare. Primul test doar cu utilizatorul: câmpul 8, un pachet, ±10 mV și înapoi.

## Setările invertorului (Growatt)
- Protocolul de referință: „OffGrid Modbus RS485&RS232 RTU Protocol V0.17” (în Google Drive-ul utilizatorului,
  folderul Amper/Growatt docs). Cere ≥850 ms între comenzi (`GrowattSPFDriver.bus_gap = 0.85`) și blocuri de cel mult
  45 de registre aliniate la 45 (`BLOCKS = (0,45),(45,45)`; înainte erau 2×40 la 50 ms).
- `growatt_spf.SETTINGS` = setările modificabile (cerute de utilizator: toate din tabelul lui + orele și ceasul), cu
  limitele din protocol; `inverter_settings.py` = descriere, scriere (funcția 06) cu citire înapoi, ceas (funcția 16).
  API: `GET/POST /api/inverter/settings`, `POST /api/inverter/clock`; scrierea cere parola și cookie chiar și de pe
  localhost; jurnal în tabela `settings_log`, notificare la fiecare schimbare.
- Valori citite pe 2026-10-25: UTI First, PV+UTI, intrare AC GEN, tip USE, 75 A / 35 A, bulk/float 54,5 V, pe rețea
  sub 46,0 V, înapoi peste 54,0 V, oprire 42,0 V, 230 V / 50 Hz, buzzer pornit. Ceasul invertorului e cu 1 h înainte
  (n-a trecut la ora de iarnă). **Nicio setare n-a fost scrisă în invertor de Claude** — decizia e a utilizatorului.

## Actualizări semnate din GitHub (0.2.0, 2026-10-27)
- `amper/update.py` = serviciul `amper-update` (root): API local 127.0.0.1:8092, token `/run/amper-update/token`
  (`GET /status`, `POST /check|install|rollback`); stare în `/var/lib/amper-update/state.json`. Caută singur la
  `update.check_days` (7) zile, notifică o dată pe versiune, NU instalează singur.
- Pe Pi: `/opt/amper` = legătură → `/opt/amper-<ver>` (`install.sh` o creează; o instalare veche, folder, e
  convertită). Se păstrează 3 versiuni în /opt și 3 copii în `/var/lib/amper/pre-update/<ver>/`
  (DB prin API-ul sqlite3 backup, /etc/amper, /var/lib/amper/*.json).
- Instalare: manifest + `.sig` (Ed25519, cheile din `amper/update_key.py`) → spațiu → arhivă (sha256) → stop amper →
  copia datelor → despachetare sigură → legătura → `deploy/post-update.sh` (unități systemd noi) → restart →
  `/api/health` (fără parolă) trebuie să raporteze versiunea nouă în 60 s, altfel revenire cod + date. După
  succes `amper-update` iese și systemd îl repornește cu codul nou. Revenirea la cerere păstrează datele
  (schimbările DB/config sunt DOAR adăugiri, deci versiunea veche le citește).
- Web: `/api/update/status|check`, `POST /api/update/install|rollback` cer parola reintrodusă în corpul cererii
  (merge și de pe HDMI; de pe telefon middleware-ul cere și cookie). `app_version` include `__version__`.
- Lansare: `tools/release.py` (keygen/build/verify/notes) + `.github/workflows/release.yml` (workflow_dispatch sau
  tag `v*`; versiunea din `amper/__init__.py`, notele din `CHANGELOG.md`; `-beta` → pre-release).
  `tests.yml` rulează testele la push/PR. Cheia publică e în `amper/update_key.py` (2026-10-27); privata e doar
  secretul repo-ului `AMPER_SIGNING_KEY` (pus de utilizator) și copia lui personală.

## Versiunile publice în georgexy/amper-releases (1.1.0-beta.2, 2026-12-05)
- Motiv: georgexy/amper (sursa) devine PRIVAT; Pi-urile caută actualizările anonim prin API-ul GitHub Releases, deci
  versiunile, imaginea SD și site-ul stau în repo-ul PUBLIC `georgexy/amper-releases` (fără sursă: doar README pe
  `main`, versiunile ca Releases, site-ul pe ramura `gh-pages`). Atenție: arhiva `amper-<ver>.tar.gz` și imaginea SD
  conțin programul (Python + web/), deci codul aplicației rămâne citibil; privat devin istoricul, testele, uneltele,
  CLAUDE.md, docs/.
- `update.release_repo`: implicit `update.RELEASES_REPO` = „georgexy/amper-releases”; „georgexy/amper” scris explicit
  în config (orice majuscule, „/” la capăt) → același; alt repo (fork) rămâne. `config.DEFAULTS` la fel.
- Secretul `RELEASES_TOKEN` în georgexy/amper: token fine-grained DOAR pentru amper-releases, Contents: Read and write,
  FĂRĂ dată de expirare (pus de utilizator 2026-12-05). Fiecare workflow îl verifică întâi (lipsă / 401 = expirat sau
  revocat / alt cod) și pică cu mesaj clar.
- `release.yml`: publică în amper-releases (tag pe `main` de acolo, fără `--target`), apoi TRANZIȚIE: și în
  georgexy/amper (pasul „Publicare și în georgexy/amper (tranziție)” + verificarea „deja publicată” de acolo).
  `image.yml`: imaginea doar în amper-releases. `site.yml`: `site/` + `.nojekyll` → commit unic, `--force` pe
  `gh-pages` din amper-releases → https://georgexy.github.io/amper-releases/ (Pages: „Deploy from a branch”,
  gh-pages, / (root) — activat de utilizator). `copy-release.yml` (Run workflow, tag): copiază o versiune publicată
  din georgexy/amper în amper-releases, fișierele neschimbate (semnătura originală); folosit pentru v1.0.0.
  Sesiunea lui Claude NU poate crea release-uri direct (403), doar prin workflow-uri.
- Revenirea (`Updater.rollback`, paznicul, `revenire*` de pe card) folosește doar `/opt/amper-<ver>` și copiile
  locale; nu descarcă nimic, deci versiunile vechi nu trebuie copiate pentru ea.
- Aplicația de coduri Pro (`site/coduri`) nu cere nimic de la GitHub (semnează local, WebCrypto); `pro-code.yml`
  merge și pe repo privat. Adresa nouă …/amper-releases/coduri/; localStorage e pe originea georgexy.github.io, dar
  aplicația pusă pe ecranul iPhone-ului are adresa veche → se pune din nou pe ecran și se lipește din nou cheia.
- 1.1.0 stabilă (= 1.1.0-beta.4) publicată 2026-12-06 ca URGENTĂ (cerut „publică urgent”), dublu (amper + amper-releases):
  Pi-urile pe 1.0.0 (caută în georgexy/amper) o instalează singure și trec pe amper-releases. Trecerea pe privat doar
  după ce cunoscuții au 1.1.0; site-ul vechi georgexy.github.io/amper se oprește la privat (Pages gratuit doar public);
  imaginea (`ubuntu-24.04-arm`) de verificat la prima rulare pe privat.
- Pașii rămași (în ordine): (1) utilizatorul instalează 1.1.0-beta.2 pe Pi și verifică (Setări → Actualizări →
  „Caută actualizări” găsește versiunile din amper-releases); (2) Pi-urile cunoscuților (canal stabil, caută în
  georgexy/amper) trec doar instalând o versiune STABILĂ care conține mutarea → o stabilă (1.1.0) publicată dublu
  și instalată de ei ÎNAINTE de trecerea pe privat (altfel rămân fără actualizări: „Nu există încă nicio versiune
  publicată”, doar reinstalare de pe imagine); (3) utilizatorul trece georgexy/amper pe privat; (4) Claude scoate
  publicarea dublă din `release.yml` (pasul de tranziție + verificarea din „Versiunea”) și `copy-release.yml`
  rămâne doar dacă mai trebuie.

## Cum lucrăm (stabilit cu utilizatorul 2026-10-27)
- Utilizatorul cere modificările; Claude le face, le verifică (teste + simulator/browser), face PR-ul, îl include
  (merge) când testele trec și **lansează singur** versiunea: întâi **beta** (`x.y.z-beta.N`, pre-release), pe care
  utilizatorul o testează pe Pi-ul lui (canalul beta, Setări → Actualizări); când spune că merge, aceeași versiune se
  lansează ca stabilă (`x.y.z`) — abia atunci o primesc cunoscuții. Lansare: workflow-ul `release.yml`
  (`actions_run_trigger`, `run_workflow`, ref `main`); verificare: `Updater.check()` real pe GitHub.
- Utilizatorul nu lucrează cu git/PR; explică-i pe scurt, în română, ce s-a schimbat.
- Lansare urgentă (`release.yml` cu input `urgent: true` → `release.py build --urgent` → `"urgent": true` în
  manifestul semnat): Pi-urile o instalează SINGURE. Doar pentru reparații care nu pot aștepta, doar stabile testate
  pe beta, și tot doar după „publică”. Dacă după o urgentă vine repede altă versiune, marcheaz-o și pe ea urgentă
  (un Pi offline la momentul urgentei vede doar ultima versiune).
- Numerotare (stabilit 2026-10-27): după 0.3.0-beta.10 urmează 1.0.0-beta.N; 0.3.0 stabilă nu se mai lansează.
  **1.0.0** stabilă (prima pentru cunoscuți) publicată 2026-12-03 = 1.0.0-beta.31, la cererea utilizatorului FĂRĂ
  testul imaginii beta.31 pe un card (nu are alt Pi; imaginea a fost testată doar cu o beta din 19.11). Următoarele:
  1.0.1-beta.N / 1.1.0-beta.N → stabilă după „merge” + „publică”.
- **NU publica (merge + release) până nu spune explicit „publică”** (cerut 2026-10-27, după ce beta.5 a ieșit prea
  devreme). Lucrul se adună pe ramură; CHANGELOG are secțiunea „— în pregătire” până la publicare.
- **GREȘEALĂ de evitat (2026-12-01, cerut „să nu se mai întâmple”):** după o repornire a mediului, copia locală era pe
  `main`, iar `git push` simplu a trimis 3 commit-uri direct în `main` (fără PR, înainte de „publică”). Reguli:
  (1) la începutul fiecărei sesiuni și ÎNAINTE de orice commit: `git branch --show-current` trebuie să fie ramura de
  lucru (`claude/...`); dacă e `main`: `git fetch origin <ramura> && git checkout -B <ramura> origin/<ramura>`;
  (2) push DOAR explicit: `git push origin HEAD:<ramura-de-lucru>` (niciodată `git push` simplu); (3) în `main`
  ajunge cod numai prin PR + merge, după „publică”.

## Ghid de configurare + securitate (0.3.0, 2026-10-27)
- Setările din aplicație stau în `/var/lib/amper/settings.yaml` (scris de serviciul amper, 600), aplicat peste
  `/etc/amper/config.yaml` (`config.overlay_path/read_overlay/save_overlay`; listele, ex. `devices`, se înlocuiesc).
  Chei: `site_name`, `setup_done`, `web.password_hash`, `devices`. Intră în copia pre-update și în backup.sh.
- `config.setup_needed`: ghidul apare doar fără parolă și fără `setup_done` (instalările existente nu-l văd).
  `amper simulate --ghid` îl arată în demo. API `/api/setup*` (nume, parolă, căutare în fundal cu
  `setup_scan.scan`, `devices` → `build_devices`, `finish` → repornire prin SIGTERM dacă s-au schimbat dispozitivele).
- `amper/auth.py`: scrypt; cookie = HMAC(`cookie.key`, amprenta parolei), `HttpOnly`, `SameSite=Strict`, `Secure`
  pe https; blocare 5 greșeli/IP (30 s, dublu, max 1 h) + global 20/15 min; tabelele `login_log`, `login_devices`;
  notificări la blocare, dispozitiv nou, parolă schimbată. IP-ul real prin proxy = primul `X-Forwarded-For`.
- Scrierile (BMS, invertor, WiFi, actualizare) cer `app_password` în corp (`web.confirm`); în pagină `securePost`
  + dialogul `#pwask`, parola ținută 5 min în memorie. Antete: CSP, X-Frame-Options, nosniff, Referrer-Policy.
- Roluri admin/vizualizare: NEFĂCUTE (opționale în brief).
- `web.local()` (scutirea kiosk-ului de parolă) e falsă la orice antet de proxy, inclusiv `Tailscale-Funnel-Request`
  și `X-Forwarded-*` — condiție pentru Funnel (adresa publică, telefoane fără Tailscale).

## Actualizare în doi pași + acces de oriunde (0.3.0-beta.4, 2026-10-27)
- `Updater.download()` → arhiva verificată în `state_dir/staged` (+ `state.staged`); `install()` o reverifică.
  Progres: `_fetch(progress=)`, `_check_sha`; job `{step, progress}`. UI: „Descarcă și verifică” → bară → „Instalează
  acum”; în timpul instalării, ecranul `#upov` (cerc), reîncărcare când `/api/health` dă versiunea nouă.
- Ecranul negru după actualizare (raportat de utilizator): cât Amper repornește, `tailscale serve` dă 502 cu
  pagină goală; `sw.js` o afișa și o salva în cache. Acum răspunsurile !ok nu se afișează/salvează (v16).
- `amper/remote.py` (în amper-update, root; API `/remote`, `/remote/login`, `/remote/funnel`): `tailscale up
  --hostname=amper` și `tailscale funnel --bg --https=443 http://127.0.0.1:<port>`, rulate în fundal; linkurile
  de logare/aprobare (orice `https://login.tailscale.com/...`) apar în aplicație. Oprit = `funnel --https=443 off` +
  `serve` (din 1.1.0-beta.4; înainte `funnel reset`, care ștergea și porturile altor aplicații).
  Web: `/api/remote*` (funnel cere `app_password`), actualizează `webpush.subject` cu adresa Tailscale.
  install.sh instalează mereu pachetul Tailscale (fără logare). NEVERIFICAT pe un cont Tailscale nou.

## Alte aplicații pe același Pi — Querencia (1.1.0-beta.4, publicată 2026-12-06, cerut 2026-12-06)
- Querencia (proiect separat al utilizatorului: asistentul casei, ușa beciului, AC pe surplus) poate sta pe același Pi.
  Lista cererilor ei către Amper e în sesiunea Querencia (`docs/amper-de-adaptat.md` acolo); făcute aici: 3, 4, 5, 6, 10.
  Deja făcute înainte: 1 (by-path, 1.1.0-beta.2), 2 (căutare doar la cerere + „Nu atinge”; portul ușii se marchează de
  utilizator după ce e legată). Rămâne: două CH340 fără serie sunt identice → adaptorul Seplos rămâne mereu în aceeași mufă.
- REGULĂ: Amper atinge doar serve/funnel-ul lui (443). `remote.funnel(False)` = `tailscale funnel --https=443 off` +
  `serve --bg --https=443` (NU `funnel reset`); `funnel_on()` citește doar cheile `<nume>:443` din `AllowFunnel`.
  NEVERIFICAT pe Pi (Tailscale 1.104): sintaxa `funnel --https=443 off` și că 8443 rămâne după oprire.
- Clona (`backup.sh`): `--exclude-from` din `/etc/backup-exclude.d/*.conf` (`AMPER_BACKUP_EXCLUDE_DIR`; loc NEUTRU,
  nu /etc/amper: Querencia nu scrie nimic în /etc/amper, regulă comună), doar rândurile care încep cu „/” (căi absolute,
  `*` permis). Amper nu știe numele Querencia: fișierul îl pune Querencia (`querencia.conf`: /opt/querencia*, /etc/querencia, /var/lib/querencia*, /var/log/querencia,
  /etc/systemd/system/querencia*, /etc/systemd/system/*.wants/querencia* — unitățile excluse, cerut). Utilizatorul
  Linux `querencia` rămâne în clonă (inofensiv). Testat cu rsync pe căi false, nu pe Pi.
- `/api/live` (fără parolă doar de pe 127.0.0.1): `api_version` (`web.LIVE_API_VERSION` = 1) și `bank.charge_voltage`
  (= `Engine.charge_voltage()`, bulk V sau null; doar când `bank` nu e gol). CONTRACT: câmpurile din `web.LIVE_FIELDS`
  (bank: soc, current, voltage, power, charge_voltage; inverter.reading: pv_power, load_power, battery_power,
  battery_voltage, status; pe fiecare dispozitiv: stale, connected) NU se redenumesc/scot fără a crește
  `LIVE_API_VERSION` și fără anunț (`tests/test_live_api.py`). `bank.soc` = SOC-ul ales (`soc_source`, implicit Amper).
- PORTURI REZERVATE pentru Querencia pe același Pi (Amper nu le folosește): 8100 (web), 127.0.0.1:8102 (actualizările
  Querencia, propus), 8443 (Funnel). Amper: 8080, 127.0.0.1:8091 (amper-wifi), 127.0.0.1:8092 (amper-update), 80 (doar
  cât e pornit hotspotul), 443 (Tailscale serve/Funnel).
- NEFĂCUTE (de discutat): 7 cod de legătură „doar citire”, 8 anunț mDNS `_amper._tcp`, 9 instalarea Querencia pe un Pi
  cu Amper (fără buton în Amper).

## Lucru pe Pi
- Datele de acces la Pi-ul autorului (utilizator, IP-uri, Tailscale): în `LOCAL.md`.
- Serviciu: `systemctl status amper`, jurnal `journalctl -u amper -f`, config `/etc/amper/config.yaml`.
- Capacitate Seplos (instalația de referință): 85 Ah în config; un pachet are în BMS capacitatea nominală 100 Ah
  (`rated_capacity_ah`), deci SOC-ul lui calculat de BMS e pe 100 Ah. Driverul nu are comandă de scriere a
  parametrilor Seplos (CID2 0x47/0x49 neimplementate/neverificate), așa că nu s-a scris nimic în BMS.
- Parola aplicației e în `/etc/amper/config.yaml` (`web.password`); nu o trece în fișierele proiectului.
- Înainte de `amper scan` / `amper read <id>`, oprește serviciul (portul serial e exclusiv).
- Actualizare cod (până la actualizările din GitHub): copiezi folderul `amper` pe Pi, apoi
  `sudo bash ~/amper/deploy/install.sh` (păstrează config-ul și baza de date; autoconfig doar pentru porturile REPLACE).
- Copia de siguranță (`deploy/backup.sh`) e opțională: timerul pornește doar dacă există `/etc/amper/rclone.conf`;
  folderul se schimbă cu `AMPER_BACKUP_REMOTE` în `/etc/amper/backup.env` (implicit `gdrive:back-up`).
- Teste: `python -m pytest`; demo: `python -m amper simulate --hours 48`.
- Preferință utilizator: nu face modificări nesolicitate. Propune-le și aplică doar ce cere.

## Imaginea SD (3.3, 0.3.0-beta.8, 2026-10-27)
- `tools/build-image.sh` (root): Raspberry Pi OS Lite 64-bit oficial → chroot (nativ pe arm64, altfel qemu-user-static)
  → Tailscale din depozitul oficial → `deploy/install.sh --image` (nu pornește nimic, fără autoconfig, `devices: []`,
  topicul rămâne REPLACE-TOPIC, marcaj `/etc/amper/.firstboot`) → hostname `amper`, SSH oprit, `userconfig` mascat,
  `pi`/root blocați, țara WiFi (`COUNTRY`, implicit RO) în cmdline.txt → curățenie (machine-id gol, fără chei SSH,
  /var/lib/amper și /var/lib/tailscale goale) → verificări → `resize2fs -M` + sfdisk (PARTUUID păstrat) → `.img.xz`.
  Ales chroot, nu pi-gen: rulează exact install.sh, durează minute.
- Baza (2026-10): Raspberry Pi OS 13 Trixie, cu cloud-init: `/boot/firmware/user-data` e înlocuit cu `users: []`
  (fără cont de logare). Imaginea comprimată ≈ 640 MB. cmdline.txt are `resize` (extindere la prima pornire).
- README.md = ghidul simplu pentru cunoscuți (imaginea); instalarea manuală și detaliile în `docs/instalare-avansata.md`.
- `deploy/firstboot.sh` + `amper-firstboot.service` (înaintea amper/amper-wifi/amper-update): topicul ntfy, cheile SSH,
  machine-id. Cheile VAPID, cookie.key și DB le face amper la pornire.
- `.github/workflows/image.yml`: pe `ubuntu-24.04-arm`; la PR doar construiește + verifică (Artifacts 3 zile);
  „Run workflow” o adaugă la versiunea publicată v<ver>. NEVERIFICAT: pornirea imaginii pe un Pi real.

## Parola uitată (0.3.0-beta.8, 2026-10-27)
- `amper/password_reset.py` + `amper-password-reset.service` (root, la fiecare pornire, înaintea amper): fișier
  `resetare-parola*` (orice extensie/majuscule) în /boot/firmware → overlay `web.password=""`, `password_hash=""`,
  `password_reset=<ts>` (settings.yaml dat înapoi lui amper), fișierul șters. `post-update.sh` instalează și activează
  unitatea pe Pi-urile existente.
- `web.py`: `reset_pending()` → `/api/info.password_reset`, notificare la pornire; cât e în așteptare, cererile prin
  proxy (Tailscale serve/Funnel) la /api/* primesc 403 `reset_local`. Parola nouă (`/api/setup/password`) șterge
  `password_reset`. `app.js`: `openSetup(false, "password", true)` = doar ecranul „Parolă nouă”; `showResetLocal`.
- Utilizatorul NU vrea (deocamdată) butonul de feedback din 3.7.

## Siguranță la actualizări: paznic, revenire de pe card, urgente (0.3.0-beta.8, 2026-10-27)
- Motiv: utilizatorul a avut „ecran negru” (Pi online în Tailscale, Amper nu răspundea; cauza neaflată, fără SSH).
- `Updater.watchdog_tick` (fir în amper-update, la 60 s, după 120 s de la pornire): `systemctl is-active amper` +
  `/api/health`; „inactive” = oprit de mână → ignorat; 5 min fără răspuns → `systemctl restart amper` (o notificare
  pe incident; după 3 reporniri, la 30 min); încă 5 min și instalarea e din ultimele 7 zile cu versiune anterioară
  păstrată → `rollback()`, `state.bad_version`, notificare, amper-update se repornește.
- `card_rollback()` la pornirea amper-update: `revenire*`/`rollback*` în /boot/firmware → șters, `rollback()`.
  `password_reset.find_files(boot_dirs, names)` e comun.
- Urgente: `state.latest.urgent`; `due()` = la 6 ore (`URGENT_EVERY`); `urgent_pending()` (mai nouă, nu
  `bad_version`) → `install()` singur în `loop`. Notificare „⬆️ Actualizare urgentă…”.
- `app.js` `showDown()`: după 5 s fără /api/info, mesaj „Amper nu răspunde…” în locul ecranului negru.
- ATENȚIE: protecțiile ajută doar Pi-urile care le au instalate (de la beta.8). Pi-ul utilizatorului pe beta.7 nu le are.

## UI 2026-10-27 (seara, beta.8)
- Istoric: `histCache` (memorie + localStorage `hist:<ore>|<ids>`) → desenat instant, apoi `/api/history/all`;
  serverul întoarce `ms` și scrie în jurnal peste 1,5 s (durata NU se afișează: utilizatorul n-o vrea).
  Măsurat local (14 zile × 7 dispozitive, 185 MB): <0,1 s pe orice interval; fără medii 5 min, 7 zile ≈ 0,9 s.
  Cauza lentorii la utilizator: conexiunea 4G (trafic limitat), aflată de el printr-un test local. Nu schimba
  graficele până nu cere.
- Dispozitive: `renderDaly` = doar cele care comunică (`connected && !stale`); restul în panoul `devoff`.
- WiFi: panoul `wifi` se deschide din Info (`#info-wifi`, „înapoi” → info); scos din Conectare.
- `sysinfo`: peer-ii `funnel-ingress-node*` / `ShareeNode` nu se mai listează.
- Panouri: `InverterReading.pv_current` / `pv2_current` = registrele de intrare 7/8 (Buck1Curr/Buck2Curr, ×0,1 A),
  CITITE din invertor (utilizatorul nu vrea valori calculate). DE CONFIRMAT pe Pi cu afișajul invertorului. Butonul `PV_I` (`data-pvinfo`) în toate temele → `#pvpop` (`pvInfoHtml`, actualizat
  la fiecare citire, se deschide deasupra dacă nu are loc deasupra barei de jos).

## Identificarea BMS-urilor Bluetooth (0.3.0-beta.9, în pregătire)
- `BleLink.name/address` (aflate la `_resolve`); `DalyBleDriver.link_desc` = proprietate „Bluetooth <nume> · <MAC>”
  (MAC-ul doar dacă nu e deja în nume); `ble_name` vine din config (`ble_name`, scris la adăugare/migrare).
  `raw.ble_name/ble_mac` → `bleId()` pe cardurile din
  Bateriile.

## Adaugă dispozitiv (0.3.0-beta.9, în pregătire)
- „+” din Dispozitive conectate → panoul `devadd` (nu mai e ghidul). `POST /api/devices/scan {what: cable|ble}` (job
  comun `dev_job`, `GET` pentru stare): `setup_scan.scan_cable` (doar porturi libere) / `scan_ble` (toate modulele cu
  nume, fără cele din config și cele excluse; `guess` = daly după nume; `types` = `BLE_TYPES`).
  `POST /api/devices/add {device}` → `setup_scan.add_device` (id/nume unice, `ble_name`), overlay `devices` = cele
  reale + cel nou, notificare, repornire (nu în simulator). Doar Daly e suportat; JK/JBD/ANT = `supported: False`.

## Actualizări: ecran și notificare (0.3.0-beta.10, în pregătire)
- `Notifier.send(..., url=)` → `item.url` → Web Push `url` (implicit `/?v=alerts`); `amper notify --url`.
  `Updater._notify(msg, url="/?v=update")`, titlul „Amper”; versiune nouă = „Versiune nouă detectată. Atinge pentru a
  actualiza.” `app.js`: `?v=update` și mesajul SW deschid Setări → Actualizări.
- Ecran: beta sus, `#up-check` „Caută actualizări”, `.up-new-head` (titlu + „Descarcă”), bara/instalarea înaintea notelor.

## Conectare: automat sau din listă (1.0.0-beta.12, cerut 2026-10-29)
- Ghid → Dispozitivele (forma cerută de utilizator 2026-10-29): întâi două butoane UNUL SUB ALTUL „Configurare
  automată” / „Configurare manuală” (`su.mode` null → auto | manual; alegerea golește `su.found`/`su.pick`). Automat:
  card „Înainte de căutare” + „Caută”, rezultatele în DOUĂ liste (Invertor / BMS, `suKind` după catalog). Manual:
  `su.man.stage` inverter → bms (Mai departe trece la BMS), în fiecare: model din listă → tipul conexiunii (+ adresa
  DIP) → „Caută”; BMS-urile se pot căuta de mai multe ori (se adună). „‹ Înapoi” = un sub-pas înapoi. Butonul
  „+ Daly (se găsește singur)” SCOS (cerut).
- `amper/catalog.py` (`CATALOG`: id, kind inverter|bms, brand, model, driver, links, supported, address, hint) →
  `GET /api/setup/catalog`. `POST /api/setup/scan {model, link, address}` → `setup_scan.scan(..., model, link,
  address)`: `__main__.probe(port, only={driver}, addresses)` sau `scan_ble_model` (nume DL-/JK-). Fiecare găsit pe
  cablu are `check` din `live_check` (o citire: BMS → V/SOC/celule; invertor → out_v/bat_v/pv_w/load_w).
- Invertoare noi (1.0.0-beta.12, DOAR CITIRE, NEVERIFICATE pe aparat; setările după confirmare):
  - `drivers/modbus.py` (`ModbusDriver.read_regs/read_map`, funcția 03, `s16`) — comun Deye/SRNE.
  - `drivers/deye.py`: holding 0–7 (tip 2–6 + seria ASCII 3–7 → `looks_like_deye` la căutare), 59 stare, 70–112
    (energii zilnice ×0,1 kWh, 90/91 temperaturi (v−1000)×0,1, 109–112 PV), 150–193 (150 rețea V, 154 ieșire V,
    169 putere rețea s16, 178 consum, 183 baterie ×0,01 V, 184 SOC, 186/187 PV W, 190 putere baterie s16 + = descărcare
    → `battery_power_sign` −1, 193 frecvență). De confirmat semnele 169/190 și 178.
  - `drivers/voltronic.py`: PI30 la 2400, CRC XMODEM cu 0x28/0x0D/0x0A +1 (verificat cu cadrele publicate QPIGS
    B7A9, QMOD 49C1, QPIWS B4DA, QPI BEAC); QPIGS (câmpurile 0–20), QMOD, QPIWS (biți → `WARNINGS`). USB HID nesuportat.
  - `drivers/srne.py`: două hărți, `detect()` (sau `map` în config): „smg” 201–230 (SMG-II/PowMr/Anenji), „srne”
    0x0100–0x0109 + 0x0210–0x0221 (SRNE HF/HES). `battery_power_sign` +1 implicit — DE VERIFICAT.
  - `__main__.probe`: după Growatt → Deye → SMG/SRNE → Voltronic. Tipuri în `KNOWN_TYPES`, `REAL`, `setup_scan`
    (`INVERTERS`, `BASE`), catalog `supported=True`; `app.js` `INV_TYPES`. Fără `read_settings` → ecranul invertorului
    spune „deocamdată doar citește” (`no_settings`) și ascunde ceasul.
  - „Adaugă dispozitiv” (Setări, 1.0.0-beta.12): ca ghidul, câte un dispozitiv — `da.mode` auto | manual, `da.man`
    {kind, model, link, address}, `devRender/devScan/devPoll`; `POST /api/devices/scan {mode: auto}` (cablu + `ble`) sau
    `{model, link, address}` (`setup_scan.scan`); vechiul `{what}` rămâne. Alegerea → `devForm` → `/api/devices/add`.

## Deconectare BMS, module excluse, egalizatoare (1.0.0-beta.1, în pregătire)
- Pe Pi-ul utilizatorului, căutarea a legat un EGALIZATOR ACTIV (BLE „DL-…”, adresa în LOCAL.md) ca daly2: răspunde la 0x90 cu
  tensiuni reale, SOC 0, 0 cicluri, MOSFET 0. Utilizatorul a scos modulele BLE de pe egalizatoare și va deconecta daly2.
- `daly_probe.check_bms(drv)` (până la 1.1.0 în `daly_auto`): 0x90 (+0x50 capacitate, 0x93 Ah rămași, 0x94 celule/cicluri); BMS = 5–100 V, SOC 0–100
  și (capacitate 1–2000 Ah sau SOC>0 și Ah rămași>0). `daly_probe.probe` pune valorile în `b["check"]` și adresa
  gazdei găsită în `b["address"]`.
- Excluse (1.1.0: `amper/links.py`, `<state>/excluded.json`, migrat o dată din `daly-excluded.json`) =
  [{keys: ["ble:MAC","name:DL-…"|"uart:/dev/…"], label, reason, at, kind rejected|untouch}];
  `exclude/unexclude/is_excluded/allow_again(index|None)/untouched_ports`; sărite la orice căutare (ghid, „Adaugă
  dispozitiv”, install.sh). În backup.sh și în copia pre-update (*.json).
- `Engine.disconnect_device(id)` (1.1.0): `st.gen += 1`, task anulat, driverul închis, scos din `devices` și din config
  (overlay) pentru orice tip; NU adaugă excludere și NU pornește căutare. `AlertManager.drop_device` (închide în DB,
  fără „Rezolvat”), `settings_log` („conexiune”), notificare. Istoricul rămâne în DB.
- API: `POST /api/devices/<id>/disconnect` (app_password), `GET /api/devices/excluded`, `POST .../excluded/allow`,
  `POST /api/daly/reject` (binding din ghid; app_password). `/api/daly/found` și `/api/daly/search` SCOASE (1.1.0).
- UI: `#sh-disc` în fișa bateriei; `devoff`: „Deconectează”; panoul `excl` („Excluse de la căutare”); ghid: valorile
  citite, nebifat dacă `ok:false`, „Respinge”.

## Căutarea dispozitivelor doar la cerere (1.1.0-beta.1, publicată 2026-12-05)
- Amper caută BMS-uri/invertoare NUMAI în: (1) ghidul de configurare (`/api/setup/scan`, `setup_scan`); (2) Setări →
  „Adaugă dispozitiv” (`/api/devices/scan` + `/add`). Plus `install.sh` (`amper autoconfig`, doar porturile REPLACE și
  pozițiile Daly `port: auto`, cablu + BLE prin `_autoconfig_daly_ble`). În rest serviciul nu deschide niciun port
  serial nou și nu face scanare BLE. Citirea unui modul BLE fix își caută doar MAC-ul lui (`BleLink._resolve`).
- La cerere: cablu = porturile libere din /dev/serial/by-id, toate protocoalele; BLE = Daly și JK (`daly_probe.probe`).
  Utilizatorul alege ce se adaugă. Excluse (`links.py`) sărite peste tot.
- `links.is_unlinked(cfg)`: fără `ble` și `port` gol/`auto`/`REPLACE-` → `make_driver` refuză („neconfigurat”);
  Engine îl pune în `self.unconfigured` (nu se citește, nu apare în `/api/info` și în lista ghidului, fără alerte).
  `build_devices`/`add_device`: Daly fără ble/port → `ValueError`.
- Fără răspuns: `DeviceState.retry_delay` după `RETRY_STEPS` (engine.py): tăcere < 2 h → `poll_interval`, < 6 h →
  30 s, apoi 120 s; doar pe legătura lui. Jurnal la schimbarea pasului.
- Migrare (`links.migrate_auto_links`, în `Engine.__init__`): legăturile din `daly-auto.json` → config fix (`ble` +
  `ble_name` sau `port`, + `address` 0x80/0x40), overlay `devices`, fișierul → `daly-auto.json.migrated`. Pozițiile
  fără legătură rămân neconfigurate. Pe Pi-ul utilizatorului cele 3 Daly nu sunt legate fizic → doar nu răspund.
- „Adaugă dispozitiv”: cartonașul „Porturile USB libere” (`daPortsHtml`, avertisment Arduino) cu „Nu atinge” pe fiecare
  port liber → `GET /api/devices/ports` (doar lista, niciun port deschis: port, short, used_by, untouch) și
  `POST /api/devices/untouch {port, on}` (excludere `kind: untouch`, „nu atinge (marcat din aplicație)”).
  „Caută acum” din „Dispozitive inactive” → `showPanel("devadd")`.
- Teste: `tests/test_daly_links.py` (niciun port/BLE în afara cazurilor 1–2, port USB nou neatins, deconectare fără
  căutare, migrarea, reîncercarea rară pe aceeași legătură, excluse la căutare, API).

## Dispozitivele pe cablu legate de mufa USB (1.1.0-beta.2, publicată 2026-12-05, cerut 2026-12-05)
- Motiv: RS485-ul Seplos e CH340 (1a86:7523) fără număr de serie → by-id `usb-1a86_USB_Serial-if00-port0`; un Arduino
  Uno clonă (tot CH340) primește același nume → Amper putea deschide Arduino-ul (care se resetează). Pe Pi-ul de
  referință: Seplos pe `…-usb-0:1.4:1.0-port0`, Growatt (Exar 04e2:1410) pe `…-usb-0:1.1:1.0-port0`.
- `amper/usbports.py` (`DEV`/`SYS` schimbate în teste): `list_ports` = /dev/serial/by-path fără „usbv2-” (varianta
  aleasă: „usb-”); `location` („1.4”), `info` (din /sys: usb_id vendor:product, serie, produs, interfață), `identity`
  → config `usb_id` (+ `usb_serial`), `place`/`label` („portul USB 1.4 · CH340”, `ADAPTERS`), `same_name`
  (adaptoare identice = același by-id), `resolve_by_id` ok|missing|ambiguous, `check` (înainte de deschidere, în
  `SerialDriver._open`: alt usb_id/serie în mufă sau by-id ambiguu → DriverError, portul NU se deschide), `migrate`,
  `lookup` (by-id și by-path ale aceluiași tty = același port, pentru „folosit”/„nu atinge”), `is_port`.
- Mufa fizică (albastră/neagră): NEVERIFICAT → `SOCKETS = {}` (nu se ghicește; căutare web fără sursă sigură).
  Se completează după ce utilizatorul confirmă ce mufă e 1.1 / 1.4 (apoi 1.2 / 1.3).
- Migrare: `Engine._migrate_ports_at_start` (la pornire, deci și după actualizare): by-id → by-path + identitate,
  copia `settings.yaml` și `/etc/amper/config.yaml` în `<state>/config-backup/by-path-<dată>/`, overlay `devices`.
  Nelegat → rămâne by-id; `Engine.migrate_ports` (din tick, la 30 s, doar dacă mai e vreun by-id) îl mută când apare
  (`relink`, fără repornire). Ambiguu → rămâne by-id, `check` refuză deschiderea („apasă Caută din nou”).
- `Engine.relink({id: {port, usb_id, usb_serial}})`: `st.gen += 1`, driver închis și refăcut, `relinked_mono` (tăcerea
  pentru `retry_delay` se numără de acolo), `st.kick` (citire imediată), overlay salvat. Id/nume/istoric/alerte rămân.
- Alerte: `Condition.url` (notificare + `active_list`); comm_lost pe cablu: „Verifică dacă adaptorul a fost mutat în
  alt port USB”, url `/?v=device&id=<id>`; pe port lipsă: „Adaptorul din <portul USB 1.4 · CH340> nu mai e la Pi — …”.
  `DeviceState.port_label()` în snapshot. app.js: `.al-go` „Vezi dispozitivul ›”, `openDevice(id)` (Setări →
  Dispozitive conectate sau inactive, rândul evidențiat `.focus` 4 s), `?v=device&id=`.
- „Caută din nou”: `setup_scan.research(cfg, id)` = grupul de pe același port, tipurile lui, adresele Seplos/PACE,
  doar porturi libere (nu cel vechi, nu folosite, nu „nu atinge”), primul port cu răspuns. API `POST/GET
  /api/devices/<id>/research` (job `re_jobs`), `POST /api/devices/<id>/move {port, app_password}` (doar portul găsit,
  409 altfel) → `relink`, `settings_log` „conexiune”, notificare 🔌. UI: `devRow` (butonul la orice dispozitiv pe
  cablu, ambele liste), `devResearch`, `reState`, confirmarea „Găsit pe … Îl mut acolo?”, `securePost`.
- `/api/info` devices: `port_label`; `devLink` îl arată. `sysinfo.ports` și `/api/devices/ports` pe by-path, `short` = label.
- Teste: `tests/test_usb_ports.py` (Pi fals în tmp: by-path, by-id, /sys): etichete, migrare (+ adaptor apărut mai
  târziu), două CH340 cu același by-id, alt adaptor în mufă, mutat → alertă → Caută din nou → 3 Seplos mutate, API.
  NEVERIFICAT pe Pi: căile reale din /sys pe Raspberry Pi OS (structura e cea standard Linux).

## BMS JK (1.0.0-beta.1, în pregătire; NETESTAT pe un JK real)
- Cerut 2026-10-27: „configurare pentru majoritatea BMS-urilor” (JK vechi/noi, Daly vechi/noi; cablu și BT). Ordinea:
  JK (prietenii utilizatorului au JK cu modul pe cablu + Bluetooth), apoi PowerCube (BMS Daren, Pylontech RS485;
  prietenul la care e Pi-ul acum vrea unul), apoi Daly nou (Modbus). Pi-ul utilizatorului e acum la un prieten cu Daly.
- `amper/drivers/jk.py`, după documentația publică esphome-jk-bms (syssi, Apache-2.0; cadrele din `tests/test_jk.py`
  sunt capturi reale de acolo). BLE: 0xFFE0/0xFFE1 (`BleLink(target, service, notify, write)`, caracteristicile alese
  după proprietăți), cerere 20 o. `AA 55 90 EB cmd …`, 0x97 → cadru 0x03 (model/hw/sw) → `protocol_for(hw)`:
  ≥11 JK02_32S, 10 JK02_24S, <10 JK04 (refuzat, „încă nesuportat”); 0x96 → cadru 0x02 (300 o., sumă la 299) →
  `decode_jk02` (offset +16/+32 la 32S; curent s32/1000, + = încărcare; erori → `JK02_ERRORS` protecții/alarme).
- Cablu (modulul RS485/UART, „NW”, 115200): `UART_READ_ALL`, `uart_frame_ok` (sumă u16 la [n]), `parse_tlv`
  (`TLV_LEN`), curent 0x84 = bitul 15 încărcare, temperaturi >100 → negative. `__main__.probe` încearcă JK după Daly.
- Tip config `jk` (`ble:` sau `port:`); `BLE_TYPES` jk suportat; `scan_ble` ghicește „jk” după nume (`JK_NAME`).
- NEFĂCUTE: JK04, JK-PB pe RS485 Modbus (seria nouă „inverter BMS”), detectarea automată JK.

## BMS PACE / PowerCube (1.0.0-beta.2, 2026-10-28; NETESTAT pe o baterie reală)
- Cerut 2026-10-28 („Da, începe”), după notele din manual (`docs/powercube-p15a.md`, PR #15).
- `amper/drivers/pace.py`, tip config `pace` (`port`, `address` 0–15 = DIP, `baudrate` 9600, `protocol` 25/20/auto).
  Cadrul e cel Seplos (`length_field`, `frame_checksum` din `seplos.py`) cu VER variabil. Formatul răspunsurilor după
  documentația publică esphome-pace-bms (nkinnan; repo fără licență → doar faptele protocolului, cod scris de noi);
  cadrele 0x25 din `tests/test_pace.py` sunt exemplele de acolo (BMS PACE real).
- `_analog`: fără `protocol` încearcă 0x25 apoi 0x20 și ține minte (`self.ver`). 0x42: flag, pachet, celule (mV),
  temperaturi (4 celule + MOSFET + mediu), curent /100, tensiune (mV la 0x25, 10 mV la Pylon → scara aleasă după
  suma celulelor), rămas /100, UD (3 = PACE, 2/4 = Pylon, 4 = capacități pe 3 octeți în mAh, 10 = Seplos →
  `seplos.decode_telemetry`), total /100, cicluri, proiectat /100 (doar 0x25). SOC = rămas/total (BMS-ul nu-l dă).
  0x44 la 0x25: avertismente pe celule/temperaturi/curent/tensiune, protecții 1/2, stare (bit1 MOSFET încărcare,
  bit2 descărcare, bit5/3 încarcă/descarcă), defecte, echilibrare u16, avertismente 1/2 (`PROTECT1/2`, `FAULTS`,
  `WARN1/2`); la Pylon stările 1–5 (`PYLON_S1`, MOSFET în starea 2, celule defecte în 4/5). 0xC1 = modelul plăcii.
- `__main__.probe`: după Growatt, PACE 0x25 la 9600 pe adresele 0–15 (`PROBE_WAIT` 0,8 s), apoi bucla Seplos (0x20,
  19200/9600) separă Seplos de Pylon cu `pace.is_seplos`. Ghid/„Adaugă dispozitiv”: `setup_scan` (NAMES „PowerCube”,
  `protocol` păstrat), `app.js` (DEV_TYPE „PowerCube / PACE (RS485)”).
- În aplicație NU apare „PowerCube” (cerut 2026-10-29): numele afișat e „PACE / Daren” (`NAMES`, catalog, `DEV_TYPE`).
- DE VERIFICAT la PowerCube: dacă răspunde la 0x25 sau 0x20 (programul lui e „BMS_Monitor”, nu PbmsTools), adresa
  (master 0 pentru toate modulele?), semnul curentului, ordinea temperaturilor, biții de stare. Doar citire.

## Ediții Lite / Pro (1.0.0-beta.6, 2026-10-28)
- Cerut 2026-10-28: AmperLite (supraveghere) și AmperPro (cu setări), Pro va fi cu bani (încă nimic stabilit: fără
  firmă; licența rămâne PolyForm Noncommercial până atunci). Un singur program, două moduri.
- Lite = tot, mai puțin: setările BMS Daly (⚙ în Bateriile), setările și ceasul invertorului, `/api/daly/*/params`,
  `/api/debug/*`. Ghidul, adăugarea/deconectarea dispozitivelor, alertele, WiFi, actualizările: în ambele.
- `amper/edition.py`: `init_base` (o dată, `edition_base` în settings.yaml): instalare existentă (parolă, `setup_done`
  sau citiri în DB) → pro, nouă → lite; simulatorul pro (`simulate --lite`). `pi_id()` = 8 caractere din sha256
  (`/etc/machine-id`), ex. `7K3F-Q9PA`. Cod = Ed25519 (cheia actualizărilor) peste `amper-pro:v1:<ID>`, base64url;
  `pro_code` în settings.yaml. `web.py`: middleware `pro_only` (403 `pro_required`), `/api/info.edition/pi_id`,
  `POST /api/pro/activate {code, app_password}`. `app.js`: `isPro()`, `renderEdition()`, `#ed-card`, `#iv-pro/#iv-lite`.
- Antetul (2026-11-01): „Amper” + `#hd-ed` „Pro” (culoarea temei) / „Lite” (gri), din `renderEdition()` la pornire;
  `site_name` pe rândul `#site-line` („📍 nume”, varianta C aleasă din 3 machete) și în `document.title`.
- Coduri: `.github/workflows/pro-code.yml` (Actions → „Cod Pro” → ID; codul în rezumatul rulării — public, dar
  merge doar pe acel Pi) sau `AMPER_SIGNING_KEY=… python tools/release.py pro <ID>`.
- Aplicația de coduri (cerută 2026-10-28): `site/coduri/index.html` → https://georgexy.github.io/amper-releases/coduri/ (până la 2026-12: …/amper/coduri/)
  (noindex, fără link de pe site). Cheia privată se lipește o dată, se verifică cu `PUBLIC_KEYS` (copiate din
  `update_key.py` — țin-le sincron!) și se ține doar în localStorage; semnează cu WebCrypto Ed25519 (PKCS#8 din seed),
  același cod ca `edition.make_code` (verificat în test cu Chromium). Evidența codurilor date: localStorage.
- GREȘEALĂ (1.0.0-beta.6 → reparată în beta.11): butonul de activare Pro avea `id="ed-go"`, ca butonul „Scrie” din
  `#edit`; `$("#ed-go")` lua primul element → „Scrie” nu mai făcea nimic (BMS, invertor, SOC). Acum `#pro-go`;
  testul `test_page_ids_are_unique` verifică id-urile din index.html.
- 1.0.0-beta.7: „Versiunea” în `#ed-card`, mutat sub meniul Despre, scris 14 px; scoase `#version` și
  `#about-version` (cu „citire la fiecare 2 s”). `site/coduri/` are manifest + iconițe (se pune pe ecranul principal;
  pe iPhone aplicația de pe ecran are alt localStorage decât Safari → cheia se lipește din nou acolo).
- 1.0.0-beta.7: bara de jos = model „J” ales de utilizator (2026-10-28): `nav.tabs` Istoric | `.nav-now` | Alerte;
  `.nav-now` = inel SVG (r 34, `#nav-arc` dasharray = SOC bancă) + `#nav-soc`; `navState(homeData())` la fiecare
  randare: `data-st` charging (verde, fulger mare) / discharging (albastru, căsuță) / idle (gri) / fault
  (`health.cls === "fault"`, roșu, „!”). Pe alte ecrane cercul e la 78% opacitate; tabul activ = pastilă colorată.
  `body` padding jos 104 px (cercul iese ~24 px peste bară).
- Site (2026-10-29): utilizatorul NU vrea nicio legătură spre GitHub pe site (scoase: ghidul README, licența, Întrebări,
  Codul sursă, suma de control, fallback-ul butonului). Butonul de descărcare e inactiv („vine în curând”) până când
  API-ul GitHub găsește `.img.xz` în ultima versiune stabilă; atunci duce direct la fișier (descărcare, nu pagină).
  Sub el (2026-11-03): `.dlbeta` „Versiune de test: imaginea <ver>” = imaginea celei mai noi pre-versiuni, doar dacă
  e mai nouă decât stabila (până la testul imaginii pe un Pi real).
- 1.0.0-beta.8 (în pregătire): în aplicație NU apare cuvântul GitHub (mesajele `UpdateError` din `update.py` spun
  „server”/„serverul de actualizări”). Actualizări: buton „Istoric versiuni” → panoul `set-uphist` (`#up-prev` +
  `#up-hist`, înapoi → update).
- 1.0.0-beta.8: Flux compact (cerut 2026-10-29). Prima variantă (bateria cu text alături + 4 căsuțe pe
  un rând) și alte 4 machete au fost respinse: utilizatorul a cerut FĂRĂ căsuțe, fiecare valoare la nodul ei —
  `.f-node .t` (`tpv` sub Panouri, `tld` sub Consum casă, `tgr` sub Rețea); autonomia = `eta` sub baterie. Bateria
  rămâne centrată (96×112). Liniile pv/load pornesc de la y 156 (sub textul nou). Încape pe 390×664 și, cu
  `@media (max-height: 620px)`, pe 320×568 (iPhone SE). Măsurat cu Playwright (scrollHeight = innerHeight).
  Sub baterie NU se afișează `health` (erorile; cerut 2026-10-29: se văd în Bateriile); `.k` 14 px, `.s` 12 px.
  `.f-inv` (starea invertorului) e în `.f-diag`, lângă invertor (left 62%, top 71%; pe SE 78%). `.f-wrap` = coloană
  flex `space-evenly` cu min-height 100dvh − 54 (antet) − 112 (bara de jos); `.f-diag` lățime
  min(100%, 400px, (100dvh − 340px) × 1,09) → diagrama crește cu ecranul.
  Bateria (cerut 2026-10-29): `.f-batt` = grilă `.f-bl` („Se descarcă:”/„Se încarcă:”/„Stare:” + `bw`;
  „Descărcare/Încărcare completă:” + durata; etichete șterse, valori albe, ca dreapta; fără tensiune) | `.f-bico` | `.f-br`
  („Total:” `capKwh`, „Actual:” `b.kwh`); `flex: 1` o împinge jos, iar `.f-link` (bară cu puncte animate, `--lc`)
  continuă linia invertor → baterie. `.f-blabel` (puterea pe linie, left 53% top 87%; SE 93%) pus înapoi în
  1.0.0-beta.9 (cerut 2026-10-29): puterea apare și pe linie, și în stânga bateriei.
  1.0.0-beta.9: pe iPhone-ul real (PWA, zone sigure ~59/34 px) bateria intra sub bară și `.f-link` (flex: 1) se
  întindea ~300 px. Acum `.f-wrap` = `justify-content: center` cu min-height minus `env(safe-area-inset-*)`,
  `.f-batt` flex none, `.f-link` = clamp(14px, 100dvh − 660px, 70px). Verificat 390×664, 320×568, 393×759.
  Puterea din stânga (`bw`): clasa `chg` verde / `dis` roșu. Eticheta de pe linie (`.f-blabel`) SCOASĂ definitiv
  (cerut 2026-10-29: „scrisul de pe linie îl eliminăm, rămâne doar cel din stânga”).

## Invertoare în paralel (1.0.0-beta.13, cerut 2026-10-30)
- Caz: două Growatt SPF 5000 cu cablu de paralel, aceeași casă și aceeași baterie, fiecare cu stringul lui; fiecare pe
  cablul lui USB (id-uri `inverter`, `inverter2`…). `app.js`: `inverters()` + `combineInverters` → `inverter()` dă
  obiectul `_all` (sume PV/consum/rețea/baterie, media tensiunii, temperatura maximă, `strings`, `parts`); `sumRows`
  adună zilele/istoricul. `web.py`: energia = `sum_energy(parts)`; `settings_driver(dev_id)`, `?device=` / `device`
  la setări și scriere; notificarea poartă numele invertorului. Ecranul invertorului: `#iv-tabs` (`inv.sel`),
  „Toate” = doar vizualizare (ascunde `#iv-more`). Nume: „Invertor N” după ordinea din config (`invLabel` în app.js,
  `inv_label` în web.py, și în notificări), cerut 2026-10-30 (nu numele mărcii).
- Tabul „Setări comune” (`inv.sel = "_common"`, doar Pro): `device=_common` la GET/POST setări și ceas; `common_drivers`
  (≥ 2, toate cu `read_settings`, aceeași clasă de driver, altfel 404 `no_settings`); `combine_settings` = descrierea
  primului + `values` [{name, text, raw}] și `same` (altfel `text` „diferite”); scrierea (`write_one`) pe rând în toate,
  un eșec nu le oprește pe celelalte → 502 cu `partial` și „Scris în … EȘUAT la …”; jurnalul combinat cu prefixul
  invertorului. Editorul: „Acum” = valorile fiecăruia, câmpul pornește de la primul (`preselect`/`initial`), după
  scriere (și după eșec) se recitește. NEVERIFICAT cu două aparate reale.

## Raportul nopții (1.0.0-beta.13, cerut 2026-10-30)
- Cerut după o analiză făcută de mână a unei nopți (text + tabel). `amper/night_report.py`: `find_night` = ultima
  perioadă continuă cu PV < 50 W (≥ 3 h, max 15 h; găurile de date nu o rup), fără invertor 21:30 → 07:00;
  `build(db, names, now)` din `db.samples` (brute) → `rows` (SOC început/final, scădere, curent mediu, % citiri 0 A,
  curent minim, și aceleași pentru noaptea dinainte), `headline` (protecții `bms_protection`, MOSFET oprit ≥ 1 min,
  module fără citiri > 120 s, Pi fără date > 5 min), `commands` (`settings_log` cu 3 h înainte), `period`,
  `points` (numără corect = scăderea SOC ≈ Ah/capacitate, toleranță max(3 %, 30 %); 0 A ≥ 20 % = nu vede curenții
  mici, iar modulul e scos din celelalte comparații; SOC-uri la final ≤ 6 puncte; împărțirea curentului raportată
  la capacitate, ≥ 1,3× = verifică bornele/cablurile; diferența celulelor p10–p90 și vârful), `bank`, `watch` (fără
  încărcare completă în 7 zile, `samples_max_since`). Textul are `**bold**` (aplicația escapează, apoi `md()`).
- `morning` (din maintenance_loop, la oră): o dată pe zi, după noapte, după 06:00 (fără invertor după 08:00),
  notificare 🌙 `summary`, url `/?v=night`; meta `night_report_last`, oprită cu meta `night_report_off` = "1".
- API `GET /api/night-report?ago=N` (ambele ediții), `POST /api/night-report/notify {on}`.
- „Raport baterii” (cerut 2026-10-30: „la baterii, la deschidere ultimul raport al nopții, de acolo altă perioadă”):
  rândul `#rep-row` în Bateriile (înaintea `#ch-row`, care rămâne ultimul) → `view-report`: taburi `#rep-range`
  (night | 2 | 3 | 7 | 30 | pick cu `#rep-from/#rep-to`), `openReport/setRange/loadNight/loadRange`, `#nr-notify`;
  `/?v=night` deschide ecranul. `amper/battery_report.py` → `GET /api/battery-report?start=&end=` (≥ 1 h, max 400
  zile): totaluri din `db.pack_series` (medii 5 min + coada brută; Ah încărcați/descărcați, SOC min/max, cicluri =
  Ah descărcați / capacitate, temp, zile cu SOC ≥ 99 la toate), detalii din brute `db.pack_detail` (Δ celule max +
  ora, MOSFET oprit, pauze per modul, pene = goluri > 5 min), nopțile din perioadă (`nights_in`, max 31) cu
  `night_report.pack_stats`/`counts_right` → în câte nopți numără greșit / 0 A, împărțirea medie, trendul p90;
  energia din `energy_daily` (toate invertoarele); `note` când perioada iese din cele 14 zile brute.
  NEVERIFICAT pe date reale.
- Resetare (1.0.0-beta.18, cerută 2026-11-04: Pi mutat la altă instalație): meta `reports_since`
  (`night_report.SINCE`, `reports_since(db)`) → `night_report.build` și `battery_report.build` ignoră datele de dinainte
  (graficele/istoricul NU se șterg); `POST /api/reports/reset`. `cell_health.reset` șterge `cell_events` și golește
  `Tracker` (episode/buf/last_ir); `POST /api/cells/health/reset`. Ambele cer `app_password`; UI `#rep-reset`,
  `#ch-reset` (`.reset-box`, jos în ecrane), `resetData()` în app.js.

## Teme: Cadrane și Carduri (1.0.0-beta.14, în pregătire, cerut 2026-10-30)
- Cadrane: ordinea = `.k-gauges` (4 cadrane) → `.k-hero` (bateria) → `.k-day` → `inv-line`. Inelul `.k-ring` înlocuit
  cu `.k-batt` (baterie verticală ca iconița: `.cap`, `.body` cu 3 linii `i`, `.fill` cu înălțimea = SOC %, `--mc`);
  procentul alb cu contur `-webkit-text-stroke: 2px #0E1A22` (varianta D aleasă din 8 machete; utilizatorul a respins
  bateria din Flux și scrisul alb cu umbră pe verde: „nu e foarte bine vizibil”).
- Sub Panouri / Consum: `produs azi` / `consumat azi` (`h.today`) — `.k-g .sub` (`s-pv`, `s-load`) în Cadrane și
  `.c-it .s` în Carduri.


## Tema „Casă 3D” (1.0.0-beta.19, cerută 2026-11-07, „similar cu FusionSolar”)
- Scena: `tools/casa3d/scene.js` (three.js 0.169 + RoundedBox, RoomEnvironment, bloom), construită cu
  `tools/casa3d/build.sh` (esbuild, `npm install` în tools/casa3d; node_modules ignorat) → `web/casa3d.js` (un singur
  fișier, licența three la coadă). API: `supported()`, `mount(host, {onPick, onFrame})` → `set({night, flows, soc})`,
  `anchors()`, `dispose()`; atingerea = raycast pe `userData.kind` (pv/bat/load/inv/grid).
- `app.js`: obiectul `casa` (`LOOKS.casa`), `import("./casa3d.js")` doar pentru tema asta; etichetele HTML urmăresc
  scena (`casaFrame`), fișa de jos `#cs-sheet` (`casaInfo`); hook nou `leave()` în `LOOKS`, apelat în `renderNow` la
  schimbarea temei (eliberează WebGL). Noaptea = PV < 30 W și ora 18–7. Fără WebGL → `.cs-fail`.
- Cerut explicit: NU trebuie să meargă pe Pi (kiosk); ținta e telefonul. Captură headless: Chromium cu
  `--use-gl=angle --use-angle=swiftshader --enable-unsafe-swiftshader`.
- 1.0.0-beta.21: `body[data-view]` (setat în `show()`, implicit „now” în index.html); `padding-bottom: 0` doar pe
  `body[data-look=casa][data-view=now]` — înainte era pe toate ecranele și bara de jos acoperea „Sănătatea celulelor”.
- 1.0.0-beta.20 (cerut 2026-11-08): atingerea elementului/etichetei = fișa (ca înainte); `.cs-i` („i” pe etichetă,
  `CASA_GO`: bat → `packs`, pv și inv → `inverter`) deschide ecranul complet (a doua variantă a utilizatorului, după
  ce navigarea directă de la atingere a scos fișele). Fișa deschisă acoperă eticheta bateriei: „i” merge cu fișa închisă. Bilele fluxurilor: rază 0,12, culoare ×1,8 (sub pragul
  bloom-ului noaptea; ziua doar o strălucire slabă) — înainte ×5, „prea strălucitoare”.
- 1.0.0-beta.22 (cerut 2026-11-09): eroarea „Tema 3D nu merge” apărea la întâmplare pe iPhone. Cauze reparate:
  `supported()` lăsa deschis contextul WebGL de test (acum `WEBGL_lose_context`), `dispose()` nu elibera contextul
  (acum `renderer.forceContextLoss()`), contextul pierdut în fundal nu se refăcea (`webglcontextlost` → `onLost` →
  `casaLost` reface scena), iar orice eșec al `import()`/WebGL era definitiv. Acum `casaMount` reîncearcă la
  `CASA_RETRY` 1/3/8 s, apoi `.cs-fail` cu `.cs-retry`; `visibilitychange` → `casaRetry`; `leave()` golește starea.
  Rotire ca în CAD: `OrbitControls` (un deget rotește, două = zoom + mutare; min 10, max 120, `maxPolarAngle`
  0,47π, ținta limitată la insulă, damping); `onMove(true)` → butonul `.cs-reset` (⟲, `resetView()`); vederea
  aleasă rămâne la redimensionare; indicația (cheia `casaHint2`) spune și de rotire. Atingerea rămâne „tap” (< 8 px).
  Cablurile (cerut: „firul intră în acoperișul garajului”): `conduit(pts, r)` = segmente drepte + colțuri Bézier,
  la ~10 cm de suprafețe (coordonatele garajului/invertorului/bateriei în comentariul din scene.js); PV pe la
  z 0,35 (între ferestrele laterale), load pe sub streașină (y 2,8) până deasupra intrării, bat la y 0,92.
- 1.0.0-beta.23: `.cs-hint` se rupe pe rânduri (ieșea din ecran în beta.22); `panelMat` mai mat. Cinci modele noi
  de casă (hambar, pavilion, cuburi în consolă, casă cu curte, cabană în A, alese din Setări → Teme) au fost făcute
  și RESPINSE de utilizator pe 2026-11-09 („nu îmi place niciuna, nu te mai chinui”) → scoase (commit db38798, anulat).
  Nu mai propune modele de casă noi dacă nu cere.

## Export pentru diagnostic + copia de siguranță din aplicație (1.0.0-beta.23, cerute 2026-11-17)
- `amper/diag_export.py` → `GET /api/export?start=&end=` (ambele ediții, cookie; 60 s … `MAX_DAYS` 14 zile): un .zip
  construit în fișier temporar și trimis pe bucăți: `CITESTE-MA.txt` (perioadă, dispozitive, rânduri, golurile > 5 min,
  cele comune tuturor pe un rând), `date/baterii.csv` (+ `celule_V` „3.301;3.305;…”) și `invertor.csv` (brute;
  `*_medii_5min.csv` dacă perioada e mai veche decât `raw_retention_days`), `evenimente/` (alerte, notificări,
  setări schimbate, energie pe zile, cell_events), `stare/` (snapshot, config curățat, `sysinfo.gather`),
  `jurnale/sistem.txt` (`journalctl` pe perioadă pentru unitățile Amper, bluetooth, NetworkManager, tailscaled + `-k`;
  amper e în grupul `systemd-journal`, pus de install.sh și post-update.sh) și `/var/log/amper/*.log`. Ascunse
  (`redact`): valorile cheilor care conțin pass/token/secret/topic/key/… din config, gazda din `public_url`, `*.ts.net`,
  e-mailuri, numele rețelelor WiFi (profilurile nmcli + SSID-ul curent). MAC-urile BMS rămân (cerut).
  UI: Setări → Despre → `#set-export` (`ex`, `exRender`, descărcare prin fetch → blob → `<a download>`).
  Bara (1.0.0-beta.30, cerută 2026-11-30): `#ex-prog` (stilul `.up-bar` de la actualizări): `.wait` = bară care
  curge + secundele cât Pi-ul face arhiva; apoi `r.body.getReader()` cu `Content-Length` → „Descărcat X MB din Y MB”
  și procentul (fără Content-Length: doar MB descărcați).
- Frecvența rețelei (1.0.0-beta.30, cerută 2026-11-30, „pe toate temele”): `InverterReading.ac_in_freq` — Growatt
  input 21 „Line Freq” ×0,01 Hz (verificat în V0.17), Voltronic QPIGS câmpul 1, Deye holding 79 ×0,01 (NEVERIFICAT),
  SRNE nimic; simulatorul dă 231 V / ~50 Hz la intrare. app.js `gridHz(ir)` (gol fără tensiune > 50 V): `invLine`
  (Cadrane), nodul Rețea (Flux), `v-grid` + `small.hz` (Carduri), `cl-grid` și fișa Rețea (Casă 3D).
- Puterea din rețea acum (1.1.0-beta.1, cerută 2026-12-05, „la fiecare temă”; utilizatorul a ales puterea, nu energia):
  `watts(ac_in_power)` (W < 1000 ≤ kW): `invLine` „rețea X W · V · Hz” (Cadrane), `Rețea <b>X W</b>` în `data-k="grid"`
  (Flux; pe același rând, un rând în plus se suprapunea pe 320×568), `s-grid` „din rețea acum” (Carduri), `ct-grid`
  (Casă 3D, exista deja).

## Ceasul fără RTC: alerte, pornire, citiri (1.0.0-beta.30, cerut 2026-12-01, după pana din 29→30.11)
- Ce s-a întâmplat: a doua pornire cu ora salvată (14:16:52); timesyncd a sărit +2795 s la 15:04:01, între
  `check_clock` și `alerts.process` (bucla lentă la pornire) → 4 × comm_lost „de 46 min” (age = now − started vechi),
  apoi `shift_clock` a mutat și alertele abia create cu 46 min în viitor → deschise până la 15:53; presence:
  „între 05:48 și 05:48 (1 min)” (pana reală ~8 h 15 min).
- Acum: `DeviceState.mark_ok/ok_age`, `last_ok_mono`; `snapshot()` fără `now` dă `ok_age` (monoton) pe dispozitiv
  și `uptime` (`started_mono`); `alerts.evaluate` le folosește (fallback pe ora de perete când lipsesc, pentru
  simulări/teste). `AlertManager.process(snap, now, mono)`: hold/CLEAR_AFTER/`first_seen`/`last_seen` pe `mono`
  (live = time.monotonic(); cu `now` dat = `now`), `fired_at` = ora de perete + `off` (ora − monoton la declanșare;
  None la `restore` și în simulări). `shift_clock(delta, offset)` corectează doar `fired_at` (și `alerts.ts_start`,
  `db.set_alert_start`) la alertele cu `off` vechi. `tick_loop`: `check_clock` și după snapshot (refăcut la salt).
- `check_clock` la prima sincronizare (salt > 60 s, < 6 h de la pornire, ceasul nesincronizat la pornire):
  `db.shift_samples(rowid-urile de la pornire, ora veche, salt)` mută citirile brute ale rulării de acum cu ora
  veche și șterge mediile 5 min din intervalul lor (refăcute la `rollup`). `Engine.boot_last_sample` = ultima
  citire de dinainte de pornire.
- `presence.clock_synced()` (`/run/systemd/timesync/synchronized`, altfel `timedatectl NTPSynchronized`, None fără
  systemd); `Presence.run` așteaptă ora (`SYNC_WAIT` 600 s), apoi `startup_message(pornirea pe ora sincronizată,
  boot_last_sample, uptime-ul de la pornire, synced)`; nesincronizat → „Ora Pi-ului nu e încă sincronizată…”.
  Dacă intervalul trece de o zi, data apare lângă oră. Teste: `tests/test_clock.py`.

## Prognoza după pana din 29→30.11 (1.0.0-beta.30, cerut 2026-12-01)
- Vremea fusese bună (radiația ±25 %); greșeala era în Amper: k = 6,82 învățat din dimineți senine 09–10 (restul
  zilei PV tăiat la 98 %), real 1–3 pe nori → 29.11: ~8 kWh prognozați, 2,6 reali; prognoza pornea din SOC-ul BMS
  (soc_source „bms”, Seplos supraestimat); avertizarea o dată pe zi calendaristică → 00:24 pentru noaptea 29→30;
  „îi lipsesc cam 0,0 kWh”.
- `forecast.py`: vremea cere și `direct_normal_irradiance`, `diffuse_radiation` (cache-ul fără `dni` se reîmprospătează);
  `_by_hour` → {h: {ghi, dni, dhi, cloud}}. `sun_vec` (poziția soarelui, almanah), `_beam_factor(tilt, az)`.
  `calibrate(hist, rad, lat, lon)`: ore cu ghi ≥ `MIN_RAD` 50, fără `_limited` (bateria — `db.hourly` dă acum `bat` =
  Σ AVG(power) pachete, + = încărcare — nu primea > max(150 W, 10 % PV) și PV ≥ 80 % din consum; fără `bat`: SOC ≥ 95),
  ponderi 0,5^(vechime/`HALF_LIFE_D` 7 zile), grilă `TILTS` × `AZIMUTHS`, `_fit2` (a, b ≥ 0, cele mai mici pătrate);
  `mode` split | ghi (fără componente: un raport pe ghi), `k` = raportul mediu (afișare), `approx` ca înainte.
  `_best_day` = `day_max` cu orele tăiate socotite după model (altfel zilele senine cu bateria plină, 5,5 kWh văzuți,
  plafonau și ziua senină cu bateria goală — abatere conștientă de la „maximul văzut × 1,2” propus de utilizator).
  `pv_hours` = modelul plafonat pe oră (pv_max × 1,15) și pe zi (day_max × `DAY_CAP` 1,2); folosit de `project`,
  `pv_series`, `pv_days`, `accuracy`.
- `Engine.forecast_bank()` (web `/api/forecast` și `check`): SOC Amper pe modul (`soc_info`), la `mismatch` min(Amper,
  BMS), capacitatea învățată; `basis` amper | bms | mixed. `summarize`: sub prag = lipsesc ≥ `TOL_KWH` 0,1 kWh.
- `check` (la oră): mereu `build` (păstrează `forecast_log` = prognoza de mâine, suprascrisă până la miezul nopții);
  avertizare dacă `need` în ≤ 24 h, nu în `quiet` (setări `quiet_from`/`quiet_to`, implicit 22/7, egale = fără);
  meta `forecast_notified` = {at, low_ts, need} (vechiul format „zi” ignorat); aceeași situație (< `EPISODE_S` 18 h și
  low_ts ≥ acum − 2 h) din nou doar dacă pragul vine cu ≥ 1 h mai devreme sau need ≥ +max(0,5; 30 %), după
  `REPEAT_S` 2 h, cu „Mai rău decât la avertizarea de la HH:MM: …”.
- `accuracy` → `build.accuracy` [{day, ahead, model, real}] (real din `energy_daily`, altfel din ore). UI: `fcAccuracy`
  („Cât de bine a nimerit”), `#fc-q-from/#fc-q-to` (ore de liniște, „fără”), nota cu orientarea, plafonul și baza SOC.
  Teste: `tests/test_forecast_model.py` (dimineți senine tăiate + zile noroase ca datele reale, plafon, precizie,
  avertizări, SOC Amper). NEVERIFICAT pe date reale: orientarea învățată, pragul pentru orele tăiate.
- RESPINS de utilizator (2026-12-01, „nu am cerut să apară asemenea informații”, 1.0.0-beta.31): tabelul „Cât de bine
  a nimerit” (`accuracy`, `forecast_log`, `fcAccuracy`) și notele cu orientarea / plafonul / baza SOC — scoase.
  Nota „Estimare: …” de dinainte rămâne. Nu le pune la loc și nu adăuga texte explicative în ecrane nesolicitate.

## „Plin” = coada încărcării, toate modulele (1.0.0-beta.31, cerut 2026-12-02)
- Motiv: 02.12, 3 Seplos „plini” (SOC Amper 100 %) la 11:06–11:09 cu 21–24 A încă intrând: celula max > `FULL_CELL`
  3,44 V la bulk 55,0 V (= 3,44 V/celulă); la 11:18 încă 9–16 A la 55,09 V (BMS 92/87/77 %) → SOC-ul nopții +~10 %.
- `capacity.tail_ok(cur, volt, avg, rated, bulk, fc)`: −`FULL_TAIL_NEG` 1 ≤ I ≤ min(`FULL_TAIL_A` 1, 5 % × capacitatea
  din BMS/config) ȘI (volt ≥ bulk − `FULL_V_MARGIN` 0,4, sau fără bulk media celulelor ≥ `FULL_AVG` 3,40).
  `capacity.Tail` (comun soc_est / scan_device / full_times): curentul netezit exponențial (`FULL_TAU_S` 60 s) trece prin
  `tail_ok`, ținut `FULL_HOLD_S` 600 s fără întrerupere (o citire netezită în afară sau o pauză > `gap` resetează;
  soc_est: `GAP_S` 120, capacitatea: `MAX_GAP`). Prima variantă (4 A, fără netezire) RESPINSĂ de utilizator: „Seplos face
  o încărcare lentă până la 100 %, sub 4 A”. Verificat pe exportul lui (18.11–02.12, 3 Seplos, bulk = float 55,4 V):
  la 4 A plin cu 10–15 min înainte ca I să ajungă la ~0; pe 02.12 la 91–94 % BMS cu 2–2,6 A încă intrând. Cu 1 A
  netezit: plin la I ≈ 0,0–0,6 A în toate zilele; 02.12 (exportul se oprește la 11:46, 2,6 A) nu e plin. Citirile brute
  au vârfuri izolate 1,02–1,72 A și −2,9 A după plin → de aici netezirea și toleranța negativă. `RULE` = „tail1-2026-12”. `full_cfg(cfg)` = pragurile din config
  `soc_est` (full_tail_a, full_hold_s, full_v_margin, bulk_v). Regula veche (celula ≥ 3,44 V) scoasă peste tot:
  `soc_est.observe(..., bulk=)` (`SocEstimator.tails`, pe modul, nesalvat), `capacity.scan_device(..., bulk, fc)` (durata cozii din `dt`),
  `capacity.full_times`/`progress` (ultima încărcare completă), textul „Cum se măsoară” (`rules.full_tail_a`).
- Bulk: `Engine.read_bulk()` (maintenance_loop, la oră; Growatt `read_holding([35])` × 0,1, un bloc) → meta
  `charge_voltage`; `Engine.charge_voltage()` = config `soc_est.bulk_v` sau cea citită; `pack_info()[...]["bulk_v"]`.
- Migrare: `soc_est` salvează `rule`; starea fără `rule` = `capacity.RULE` → `anchored` False, `full_ts` None („~”).
  SCOS în 1.1.0-beta.3 (cerut 2026-12-06): ancora rămâne după orice actualizare; `rule` se salvează doar pentru revenirea
  la versiuni vechi.
  `capacity.scan`: meta `capacity_rule` ≠ `RULE` → `clear_capacity()` (și „test”: și el pornea de la plinul vechi) +
  `capacity_scan` = 0 → refăcute din tot istoricul. `forecast_bank`: SOC Amper doar cu `anchored`, altfel BMS.
- Teste: `tests/test_full_tail.py` (20 A cu celula 3,45 V nu e plin; 1 A la 52,6 V nu; 0,5 A la 55,3 V 10 min da;
  coada lentă 4 → 2 A (02.12) nu, apoi la ~0 A da; vârfuri izolate nu rup coada; 5 min + nor nu; module separate;
  limite / 5 % la module mici; config; capacitatea; migrarea; bulk din Growatt).
  NEVERIFICAT pe Pi: Daly/JK/PACE la sfârșitul încărcării (BMS-uri care nu văd curenții mici sub 1 A?); capacitatea din
  istoricul real.
  Utilizatorul a respins încărcarea automată în GitHub/Drive: doar descărcare pe telefon.
- `amper/backup_link.py` (în amper-update, root; `up.backup`, API `/backup`, `/backup/link|form|code|now|unlink`;
  web `/api/backup`, POST `/api/backup/{action}`, link/form/unlink cer `app_password`). `PROVIDERS` (cerut 2026-11-17,
  „toate”): OAuth drive (secțiunea `gdrive`, scope drive.file), onedrive (+ `drive_id/drive_type` din Graph /me/drive),
  dropbox, pcloud (+ `hostname` din adresa lipită, conturile UE); formular webdav (url/user/pass, vendor nextcloud după
  `/remote.php/dav`, remote `cloud:amper-back-up`) și smb (host/share/user/pass/domain, `cloud:<share>/amper-back-up`);
  parolele prin `rclone obscure`. Remote-ul ales → `/etc/amper/backup.env` (`AMPER_BACKUP_REMOTE`); dacă `mkdir` pică,
  conf + env vechi puse la loc. backup.sh: onedrive/pcloud/webdav nu au rcat → clona comprimată întâi pe card
  (+60% spațiu), apoi `copyto`. iCloud imposibil (fără API). Fluxul OAuth: `rclone authorize <tip> [base64url
  fără „=” {"scope":"drive.file"}] --auth-no-open-browser` → linkul `http://127.0.0.1:53682/auth?state=…`, cerut pe Pi
  fără redirecționare → adresa Google (307) deschisă pe telefon; după „Permite” telefonul nu poate deschide
  `http://127.0.0.1:53682/?state=&code=` → utilizatorul lipește adresa → Pi-ul o cere local → rclone dă cheia între
  `--->` și `<---End paste` → `/etc/amper/rclone.conf` (600, cel vechi → `.old`) → `rclone mkdir <remote>` (test) →
  `systemctl enable --now amper-backup.timer`. Starea: `last_run` din `/var/log/amper/backup.log`. Verificat cu rclone
  1.60.1 real până la pagina de logare a celor 4 servicii OAuth (și un cod greșit → „invalid_grant”); NEVERIFICAT:
  consimțământul cu un cont real pe iPhone, OneDrive Graph, pCloud UE, un server WebDAV/SMB real.
  UI: Setări → Conectare → `#set-backup` (`loadBackup/renderBackup`). Notificare ☁️ la legare/oprire.

## Prognoză și generator + capacitatea reală (1.0.0-beta.24, în pregătire, cerute 2026-11-19)
- Imaginea SD a fost testată de utilizator pe un Pi nou (beta, 2026-11-19): „a mers foarte bine”.
- `amper/forecast.py`: setări în meta `forecast` (place/lat/lon/min_soc 20/notify), cache vreme în meta
  `forecast_weather` (2 h, folosit încă 24 h la eroare). Open-Meteo `shortwave_radiation` (medie pe ora care SE
  TERMINĂ la ora din listă; `timeformat=unixtime`, `past_days=14`, `forecast_days=3`); geocoding pentru localitate.
  `db.hourly` = PV/consum adunate pe invertoare + SOC mediu pe ore. `calibrate`: mediana PV/radiație în orele cu
  ≥ 150 W/m² și SOC < 95 % (cu bateria plină PV-ul e tăiat); < 12 ore → `approx` (p90 din toate orele cu soare),
  nimic → `no_pv` (prognoza fără panouri, fără notificare). `load_profile` = media pe ora din zi. `project` 48 h
  (INV_EFF 0,92 consumul, CHG_EFF 0,97, PV plafonat la max văzut × 1,15) de la `bank.kwh`/`capacity_kwh`.
  `advice` (need/ok) + `need_kwh`; `check` din maintenance_loop: o notificare ⛅ pe zi dacă sub prag în 24 h,
  url `/?v=forecast`. API `GET /api/forecast`, `GET /api/forecast/places?q=`, `POST /api/forecast/settings` (doar
  cookie). UI: `#fc-row` (Bateriile, primul rând), `view-forecast` (`loadForecast`, `fcChart` SVG, `#fc-set`).
  Mediul de lucru al lui Claude: hosturile Open-Meteo adăugate în rețea; IP-ul comun dă uneori „Daily API request
  limit exceeded” (pe Pi nu, fiecare are IP-ul lui).
- `amper/capacity.py`: plin (celula max ≥ 3,44 V sau SOC ≥ 99,5 cu max ≥ 3,40) → Ah scoși (net) pe `pack_series`
  (5 min + brute) → ancora de jos din TENSIUNE: „rest” (|I| ≤ 5 % C și media celulelor ≤ 3,21 V → `OCV` tabel)
  sau „knee” (celula min ≤ 2,95 V → 2 %); cap = Ah / (1 − SOC rămas); doar ≥ 50 % din capacitate, 40–130 %
  plauzibil, fără pauze > 15 min, fără BMS cu ≥ 20 % citiri 0 A. Tabela `capacity_events` (PRIMARY KEY device,
  t_full). `scan` incremental (meta `capacity_scan`, 3 zile suprapunere) din maintenance_loop și la GET; respectă
  `reports_since`. `analyze` (mediana ultimelor 3, pe luni, % din capacitatea din BMS), `progress` (ultima încărcare
  completă, cel mai jos de atunci). `Engine.pack_info()`. API `GET /api/capacity`. UI `#cap-row`, `view-capacity`.
  NEVERIFICATE pe date reale: pragurile și tabelul OCV, calibrarea PV (panouri înclinate vs. radiație orizontală).
- Cerute tot pe 2026-11-19: preconizarea pe grafice + vremea în Casă 3D. Doar din cache (`weather(...,
  allow_fetch=False)`; `check` din maintenance_loop ține vremea la zi și cu notificarea oprită). `pv_model` (ținut în
  `_MODEL` pe oră), `pv_series` → `/api/history/all.pv_forecast` (+3 h / +12 h / +24 h în viitor pentru 6 h / 24 h /
  7 zile), `pv_days` → `/api/energy.forecast` (zile întregi; mâine adăugată în grafic dacă intervalul ține până azi),
  `sky_now` → `GET /api/sky` {cloud, rad}. `lineChart`: seriile `dash` + `fill: false`, linia „acum”, legenda dă
  valoarea de acum; `barChart`: seriile `outline` (contur punctat peste bara seriei `of`).
  Casă 3D: `set({cloud})` 0–100 → `applySky(night, cloud)` (cer/ceață amestecate senin→cenușiu peste 20 %, soarele
  ×(1−0,72·acoperire), umbre moi, stele ascunse peste 60 %); 14 nori (`SPOTS` = locuri goale de pe ecranul de la
  început, puși pe raza camerei la 58–86 m, adică dincolo de insulă), câți apar = 2 + acoperire × 12, plutesc
  sinusoidal. `app.js` cere `/api/sky` la 10 min (`casa.cloud`).
- Tot 2026-11-19 („să nu văd sub pământ”, „stradă în față, pădure în spate”): insula (rbox de pământ) înlocuită cu
  `CircleGeometry(260)` (`mat.field`), gazonul curții rămâne; strada la z 14,6 (asfalt 6,2 m, trotuare, linie punctată
  instanțiată), alei până la trotuar, mașină pe aleea garajului, 4 felinare (x −34/−14/18/38, lumini doar la −14 și 18),
  4 case vecine peste drum (z ~27, acoperiș = prismă `CylinderGeometry(…,3)` cu `roofBasis`), pădure instanțiată
  (`InstancedMesh` conifere/foioase/trunchiuri, ~340, z < −13, fără umbre) pe `mat.forest`; `maxDistance` 95.
  Norii: doar `SPOTS` din partea de sus a ecranului, la înălțimea `Y` pe raza camerei (mai jos acopereau casa); fiecare
  cu materialul lui, estompat când ajunge pe ecran în dreptul casei (camera rotită). Umbrele norilor: 8 pete negre
  transparente pe pământ, trec spre dreapta, doar ziua și sub cer acoperit de tot. Ceața urmează distanța camerei
  (`fog.near = dist + 10`), altfel la depărtare se spăla imaginea.
- 1.0.0-beta.25 (cerut 2026-11-19: „dacă afară plouă, să plouă și aici”, „fă tot”, „norii pe tot cerul”): vremea
  cere și `weather_code,precipitation,snowfall,snow_depth` (cache-ul vechi fără `code` se reîmprospătează);
  `sky_now` → {cloud, rad, code, kind clear|rain|snow|fog|storm (`FOG/SNOW/RAIN/STORM_CODES`, WMO), intensity 0–1
  (`_ramp` pe mm/h sau cm/h), precip, snow_cm}. Scena: `set({weather})` → `applySky(night, cloud, wx)`: cer mai
  închis (`SKY.*[2]`) la ploaie/furtună, `WET` (culori mai închise, asfaltul lucios), `SNOWY` (albire după
  snow_cm/6), ceața (`fogDense`; la „fog” și casa învăluită ușor). Norii = forme unite (`mergeGeometries`, 8 forme):
  `field` 46 sus (30–46 m, până la 170 m), `ring` 18 spre orizont, `spots` 10 din vederea de început; câți apar
  = acoperire × grup; vânt spre +x; estompați în dreptul casei sau la < 30 m de cameră. Ploaia/ninsoarea =
  `THREE.Points` cu ShaderMaterial (cutie 120 × 50 × 120 m în jurul țintei, poziția împachetată în shader;
  ploaia = dâră verticală desenată în punct, pentru că liniile de 1 px dispăreau pe ecrane dense; `vSize` ca
  varying — `gl_PointSize` nu există în fragment shader), număr după intensitate (`setDrawRange`). Furtuna:
  `strike()` (trăsnet `TubeGeometry` în zare) + licărire dublă prin `hemiBase + flash`. app.js: `casa.wx`.
- 1.0.0-beta.26 (raportat 2026-11-19 pe iPhone: „dă zoom când ating doar cu un deget”): OrbitControls ascultă
  `pointerup` doar pe canvas; o ridicare pierdută lasă un deget în `controls._pointers`, iar următorul deget devine
  gestul cu două degete (DOLLY_PAN). În scene.js: `pointerdown` în captură cu `isPrimary` → degetele vechi uitate
  (`forget`), `pointerup/pointercancel` pe window + `lostpointercapture` → `_onPointerUp`. Plus: `html, body
  { touch-action: manipulation }` (fără zoom la dublă atingere), `.cs-host` și canvasul `touch-action: none`,
  `gesturestart/gesturechange/dblclick` și a doua atingere rapidă (`touchend` < 350 ms) cu preventDefault pe `.cs-host`.
  `api._controls` expus pentru testul Playwright cu atingeri CDP (`Input.dispatchTouchEvent`).

## SOC calculat de Amper + comparația modulelor + testul de capacitate (1.0.0-beta.27, cerute 2026-11-22)
- Motiv: exportul din 22.11: daly3 (BLE) a coborât în BMS de la 99 % la 0 % între 11:28 și 17:00 cu ~0 A măsurat,
  celulele la 3,30 V ca la celelalte; dimineața urcase 74 → 99,8 % cu doar ~10 Ah intrați. Alarma BMS „SOC mic
  (nivel 2)” (MOSFET-uri pornite) și notificarea de prognoză de la 14:07 au venit din SOC-ul greșit. Repornirea BMS-ului
  din Amper (20:17) a mers pe hardware (cicluri/capacitate identice), dar SOC-ul a rămas 0.
- `amper/soc_est.py` `SocEstimator` (Engine.soc): `ah_out` = Ah net ieșiți de la plin, din curentul citit (pauze
  > 120 s nu se adună, `gap`); plin = celula max ≥ 3,44 V (I > −1 A) sau media ≥ 3,40 V cu I ≤ 5 % C → `ah_out` 0,
  `anchored`; jos: cot ≤ 2,95 V → 2 %, repaus ≤ 3,21 V → `capacity.ocv_soc`. Fără plin văzut: pornește din SOC-ul
  BMS (`anchored` false → „~” pe card). `mismatch`: ΔSOC BMS vs ΔSOC Amper > 15 puncte în fereastra de 2 h, sau
  BMS ≤ 5 % cu media ≥ 3,27 V / ≥ 97 % cu media ≤ 3,30 V în repaus; se șterge la diferență ≤ 8 sau după 6 h.
  Stare în meta `soc_est` (la 5 min). Capacitatea: `capacity.learned` (measured / relative), altfel din BMS/config.
- Engine: `soc_source` (meta `soc_source`, implicit „amper”), `set_soc_source`; `snapshot` pune `soc_info`,
  `soc_bms`, iar cu „amper” înlocuiește `reading.soc`/`remaining_ah` (și `capacity_ah` dacă e învățată) → banca,
  ecranele, prognoza și alertele folosesc SOC-ul ales. Raportul nopții/perioadei rămâne pe SOC-ul BMS (coloana `soc`).
  `pack_samples`/`pack_5m` au coloana nouă `soc_amper` (ALTER la pornire); graficul „Încărcare module” o folosește
  cu sursa „amper”. Alerta `soc_mismatch` (warning, hold 10 min, în IMPORTANT); `bms_protection` cu „soc” și
  mismatch primește „SOC-ul din BMS pare greșit; după Amper are X %”.
- `capacity.relative`: nopțile din ultimele 14 zile (`battery_report.nights_in`, `night_report.pack_stats`), toate
  modulele cu ≥ 3 Ah și < 20 % citiri 0 A; `rel` = mediana (Ah/capacitatea din BMS) / media modulelor (≥ 3 nopți).
  `learned`: măsurată (analyze) sau `cap_ref × rated·rel / (rated_ref·rel_ref)`.
- Testul (`capacity.test_start/stop/tick`, meta `capacity_test`): pornit doar cu toate modulele `anchored` și plin
  în ultimele 3 h; pragul 3,10/3,05/3,00/2,95 V; `test_tick` din tick-ul motorului: 3 citiri la rând cu celula min ≤
  prag → `ah_out` + `ocv_soc` (max 8 %) → `capacity_events` method „test”, notificare 🔋 (url `/?v=capacity`);
  anulat dacă bateria se încarcă din nou complet sau după 36 h. Amper NU comandă invertorul sau BMS-urile.
- API: `GET /api/soc`, `POST /api/soc/source {source}`, `POST /api/capacity/test {action, threshold}`;
  `GET /api/capacity` + `learned`, `full_ago`, `test`. UI: `#soc-src` (Bateriile), `socOther`/`socApprox` pe carduri,
  `capRel`/`capTest` în view-capacity.

## SOC fără ancoră: punctul de plecare (1.1.0-beta.3, publicată 2026-12-06)
- Motiv: exportul 05–06.12 (3 × Daly 105 Ah în paralel, BLE, toate neancorate): la 06:00 media celulelor
  3,255/3,261/3,258 V, |I| < 2 A, SOC BMS 0/38/56 %, SOC Amper 20/30/29 % (Daly 1 moștenea decalajul BMS-ului).
  Numărarea Ah era corectă (29,0/25,7/22,9 Ah peste noapte). Capacitățile învățate 91,8 m / 76,1 r / 69,8 m Ah.
- `soc_est._start` (prima citire a unui modul): (a) mediana SOC-ului Amper al modulelor ANCORATE din bancă dacă banca
  e aproape în repaus (|I| ≤ 5 % C, `NEAR_REST_C`); (b) SOC-ul BMS dacă e plauzibil (`_bms_bad`: aceleași reguli de
  tensiune ca nepotrivirea, + cel mult `BAND` 15 puncte de mediana BMS a celorlalte); (c) mediana BMS a celorlalte
  (toate la ≤ 15 de ea și plauzibilă), altfel `volt_soc(avg)` (sub 3,21 V `ocv_soc`, deasupra mijlocul benzii
  `VOLT_BANDS` 25/50/75/92 % la ≤3,27/3,31/3,34/peste — NEVERIFICAT, aproximativ). „Aceeași bancă” = citit în ultimele
  `GAP_S` și tensiunea pachetului la ± `BANK_DV` 0,05 V (`_peers`, din `self.last`, nesalvat). `start_until` =
  `START_WAIT` 120 s: un modul care apare abia acum (pornirea serviciului) reface plecarea (deplasare a lui `ah_out`).
  `start_from` (bms | module | tensiune; None pentru stările vechi) în `soc_info` (doar neancorat) și salvat.
  app.js: `socApprox` → `data-tip` (`socApproxText`, `SOC_START`), atingerea lui „~” = toast (nu deschide cardul).
- Constrângerea de paralel (`_bank`: banca în repaus 30 min, |I| < 2 % C, tensiunile în 0,05 V → modulele neancorate
  trase spre mediana băncii) a fost făcută și SCOASĂ în aceeași zi (cerut 2026-12-06, „să nu complicăm”, calcul valabil
  pe orice instalație): pe exportul real nu pornea niciodată (Daly dă tensiunea pachetului din 0,1 în 0,1 V, citirile
  BLE pe rând → ΔV ≤ 0,05 V doar 35 % din timp). Nu o pune la loc fără cerere.
- Ancorele șterse de schimbarea regulii „plin”: `RULE` și salvarea lui au apărut în 8a7286f (02.12) → 1.0.0-beta.31 /
  1.0.0 (03.12). La prima pornire cu ele, ORICE stare salvată fără `rule` → `anchored` False, `full_ts` None (toate
  modulele care aveau stare). De atunci un modul se ancorează doar cu coada încărcării (`capacity.Tail`). Din 1.1.0-beta.3 o actualizare nu mai
  șterge ancorele.
- Teste: `tests/test_soc_est.py` (14 % față de 54/65 la 3,275 V; module apărute la pornire; din ancorate și din
  tensiune); `tests/test_full_tail.py::test_anchor_survives_an_update`. Verificat pe exportul 05–06.12: Daly 1 (BMS 14 %)
  pornește de la 59 % („module”). Limită: „aceeași bancă” = tensiunea pachetului ± 0,05 V, iar la Daly (0,1 V) asta
  ține doar ~35 % din timp → la pornire vecinii pot lipsi și modulul pleacă din BMS-ul lui.

## SOC-ul ales decide tot ce ține de SOC (1.1.1-beta.1, publicată 2026-12-08, cerut 2026-12-07)
- Cerut după alertele „SOC mic (nivel 2)” ale lui Daly 1 (BMS 0–16 % la 3,27 V, nu revine la 100 % la plin: bulk
  55,0 V nu atinge pragul lui de 3,55 V): „alertele, prognozele și toate datele care țin de SOC se calculează cu
  valoarea bifată” (Bateriile → `#soc-src`, meta `soc_source`).
- `soc_est`: `source(db)`, `is_soc_flag` (`SOC_FLAG`: „SOC …”, „capacitate rămasă/scăzută”, „Protecție: capacitate
  rămasă…”), `pick_rows(rows, src)` (`soc` = `soc_amper` unde există, `soc_bms` = cel din BMS).
- „amper”: `Engine.snapshot` scoate semnalele BMS despre SOC din `protections`/`alarms` → `reading.bms_soc_flags`
  (nici alertă, nici defect pe ecran). „bms”: `alerts.evaluate` ignoră `soc_info` (fără `soc_mismatch`, fără nota
  „după Amper are…”). MOSFET oprit (`charge/discharge_mos_off`) rămâne alertă oricum.
- `forecast_bank` = SOC-ul ales (și „~” neancorat), capacitatea învățată; `basis` = sursa. Înainte: Amper doar ancorat,
  minimul la nepotrivire (decizie din 02.12, înlocuită de cererea asta).
- Rapoartele (`night_report.build`, `battery_report.build`, `samples_max_since`): SOC-ul ales; capacitatea din BMS
  (rămas / SOC) tot din `soc_bms`; „numără corect” doar cu sursa „bms”.
- 2026-12-08 (cerut: „alerte și pentru valorile citite din Amper”): `AlertManager.process` cu `only_important` ține și
  `low_soc` când `snapshot.soc_source` e „amper” (pe `reading.soc` = SOC-ul Amper, per modul, `low_soc_warning` 25 /
  `low_soc_critical` 12 din config, fără UI); cu „bms”, `low_soc` rămâne filtrată (alerta vine din semnalul BMS-ului).
  Pragurile de la Daly (0x5D: 20/10 %) NU sunt folosite. Alerta `soc_mismatch` SCOASĂ (cerut 2026-12-08:
  „nu o văd utilă”, cu orice sursă); nepotrivirea rămâne doar pe cardul bateriei (`socOther`, `.soc-alt.bad` + title). `db.hourly` (prognoza, orele tăiate) folosește încă `soc` din BMS.
- Teste: `tests/test_soc_source.py`; `fill(..., source, amper_bias)` în test_night_report.

## Capacitatea ca la BMS-uri (1.1.1-beta.2, cerut 2026-12-11: „calibrare cât mai corectă, fără să încurcăm”)
- Metoda BMS-urilor care învață „capacitatea la încărcare completă” (Seplos/PACE/JBD/Pylontech): ciclu curat de la plin
  (`Tail`) până la gol = celula minimă ≤ `KNEE_CELL` 2,95 V ținută `KNEE_HOLD_S` 60 s la ≤ `KNEE_LOAD_C` 0,5 C (pe medii
  5 min = un rând). Capacitatea = Ah scoși (soc_low 0, method „knee”), prima atingere a golului; `RULE` „knee1-2026-12”
  → măsurătorile vechi șterse și refăcute din istoric. SCOASE: ancora „repaus” (OCV ≤ 3,21 V; utilizatorul: off-grid,
  nu există repaus nici noaptea — exporturile 30.11–07.12: noaptea 1–2 A/modul, media celulelor niciodată < 3,22 V) și
  `capacity.relative` (nopțile, în zona plată măsura și rezistența legăturilor). `learned` = doar „measured”, altfel
  capacitatea din BMS / config. `ocv_soc`/`REST_MAX` rămân doar pentru punctul de plecare neancorat (`volt_soc`).
- `soc_est`: gol = 0 % după `KNEE_HOLD` 3 citiri la rând cu celula ≤ 2,95 V la ≤ 0,5 C (`self.knee`, nesalvat).
- Testul: `TEST_THRESHOLDS` = (2,95,) (UI fără select); la final capacitatea = `ah_out` doar la modulele cu celula
  minimă ≤ prag + `TEST_TOL` 0,05 V, celelalte `lower: True` („cel puțin”, nesalvate).
- Discutat, NEFĂCUT: corecția I×R, calibrarea senzorilor de curent din bilanțul plin → plin, media ponderată.

## Bateriile → „Setări și rapoarte”; prognoza pornită/oprită, alerte generator separate (1.0.0-beta.28, cerut 2026-11-23)
- `view-batmore` (rândul `#bm-row` sub module) conține `#fc-row`, `#rep-row`, `#cap-row`, `#ch-row`; „înapoi” din
  prognoză/raport/capacitate/celule duce la `batmore`; rândurile se încarcă la `show("batmore")`.
- forecast `DEFAULTS`: `enabled` (glisorul „Prognoză producție solară”) și `notify` (= „Alerte generator”) ambele
  false pe un Pi nou; meta veche fără `enabled` dar cu localitate → enabled true, notify cum era. Oprită: `build`
  → `disabled`, `check`/`pv_model`/`sky_now` nu fac nimic (nici vremea pentru grafice/casă). `advice(..., generator)`:
  fără alerte → `level` „info”, „În următoarele 48 de ore bateria coboară cel mai jos la X %, …”; pragul pe grafic
  și roșul din tabel doar cu alertele. UI: `#fc-on`, `#fc-content`, `#fc-gen`, `#fc-gen-set` (pragul).
- Capacitatea în fundal (cerut 2026-11-24): `capacity.report` (scan + analyze + progress + learned, `at`, `packs`) în
  meta `capacity_report`; `Engine.refresh_capacity` (lock) din maintenance_loop (la oră), după `test_tick` terminat
  și după `/api/reports/reset`; la pornire `Engine.capacity_report` din meta (+ `soc.set_caps`). `/api/capacity`
  dă raportul păstrat (calcul doar dacă lipsește sau s-au schimbat modulele) + câmpurile vii (`full_ago`, `test`).
  app.js: `capLast` + `renderCapacity` (desenat imediat, apoi împrospătat), nota „Calculat de Pi la …".
- Istoricul (cerut 2026-11-24, „se încarcă foarte greu”): cauza = ~0,7–1 MB JSON necomprimat pe interval (toate
  coloanele, float-uri întregi), calculul e < 0,1 s. Acum `/api/history/all` dă `series[id] = {kind, cols, data:
  [[t, …]]}` doar cu `HIST_COLS` (pack: soc, soc_amper, current; invertor: pv/load/ac_in), `_rnd` (2 zecimale, întregi
  ≥ 100); `_json` comprimă (gzip) răspunsurile > 2 KB. `hist_cache` (cheia dispozitive/ore/puncte) + `hist_refresher`
  (la 10 s reface ce s-a cerut în ultimele 2 zile, `hist_ttl` 30 s/1/5/15 min după interval). app.js: `rowsOf`
  desface `cols`/`data` (`histRows` WeakMap); datele vechi din `histCache` (cu `rows`) merg în continuare.
- 1.0.0-beta.29 (cerut 2026-11-25, „să se încarce mereu în Pi, Amper doar să-l afișeze, instant”): app.js
  `histWhat/fetchHistory/histBackground`: la `boot` (după 1,5 s) toate intervalele (cel ales primul), apoi la 60 s cel
  ales și la `visibilitychange`; `loadHistory` desenează din `histCache` și cere doar dacă e mai vechi decât
  `HIST_FRESH` (ca `hist_ttl`). `lineChart`: pragul de rupere a liniei e pe serie (`gapOf`) — cu cel comun,
  preconizarea (un punct pe oră) se rupea la fiecare punct pe 24 h și nu se vedea. `ser`: `soc_amper ?? soc`.

## Jurnalul pe card, copia de siguranță explicată, toate notificările (1.0.0-beta.21, cerut 2026-11-09)
- Motiv: pe 09.11 clona (00:17, după ~17 min, prin 4G) a eșuat, iar jurnalul era doar în RAM (Raspberry Pi OS:
  `/usr/lib/systemd/journald.conf.d/40-rpi-volatile-storage.conf`, Storage=volatile; fără rsyslog) → cauza pierdută.
- `deploy/journald-amper.conf` → `/etc/systemd/journald.conf.d/50-amper.conf` (Storage=persistent, SystemMaxUse=200M,
  SystemKeepFree=1G, MaxRetentionSec=1month; SyncIntervalSec neatins) prin `deploy/persistent-journal.sh` (idempotent;
  /var/log/journal + /var/log/amper; restart journald + `journalctl --flush` doar la schimbare; `--no-restart` în
  imagine). Apelat din install.sh și post-update.sh (Pi-urile existente îl primesc la actualizare);
  build-image.sh verifică fișierul.
- `deploy/backup.sh`: `log()` și stderr (exec + tee) → `/var/log/amper/backup.log` (rotație la pornire: ultimele 2000
  de rânduri; `AMPER_LOG_DIR`). `run "pas" cmd…` (erorile comenzii în jurnal; la eșec `fail` scrie în `$REASONF`
  „pas a eșuat: ultima linie de eroare”, fără data rclone; merge și din subshell-ul clonei), `retry` = `UPLOAD_TRIES`
  (3) × `UPLOAD_WAIT` (300 s) pentru încărcările în Drive; rclone cu `--low-level-retries 30`. Notificarea de eșec =
  „Copia de siguranță din <zi> a EȘUAT. <motive; …>. Jurnalul: …”, trimisă prin `runuser -u amper` (proprietarul
  bazei). Textele în `amper/lang/en.json`. Testat cu comenzi simulate (rclone/sfdisk care pică), nu pe Pi.
- `amper/update.py`: `_file_log("update.log")` (RotatingFileHandler 1 MB × 3, în main); `_run` și `_notify` scriu în
  jurnal codul și stderr-ul comenzilor eșuate (înainte se pierdeau); notificările cu `--source update`.
- Tabela `notifications` (ts, title, message, priority, url, source, channels): `Notifier.record` în `send` (textul deja
  tradus; și fără niciun canal), `channels` actualizat în `_deliver`; `Notifier.db` legat de Engine. `cmd_notify`
  (`--source`) scrie direct în bază (WAL, în paralel cu serviciul) doar dacă baza există; ca root, `_keep_db_owner`
  dă înapoi fișierele -wal/-shm proprietarului. `cmd_notify` traduce acum textul (`i18n.tr`), ca `send` — înainte
  mesajele copiei/actualizărilor plecau netraduse. Curățare în `maintenance_loop` (`NOTIFICATIONS_DAYS` 365).
  API `GET /api/notifications?limit=&before=` (id) → `{items, more}`. UI: `#al-tabs` (Alerte | Toate notificările),
  `#al-pane-notif`, `loadNotifs/renderNotifs`, „Mai vechi” (`#al-more`); atingerea = `openNotifUrl(url)` (comun cu
  mesajul service worker-ului). Teste: `tests/test_notifications.py`.

## Limba aplicației (1.0.0-beta.14, în pregătire, cerut 2026-10-30; etapa 1 = ecranele)
- Una pe Pi (decizia utilizatorului): overlay `language` (ro | en), `POST /api/language {lang}`, `/api/info.lang`.
  Telefonul o ține și în localStorage `lang` (ca pagina să pornească direct în limba bună); la boot, dacă diferă de
  a Pi-ului → o salvează și reîncarcă. Setări → „Limbă · Language” (`#set-lang`, `.lang-opt` = cartonașe `.card.look` cu steag `.sw.flag`, ca
  la Teme, `aria-pressed`; `renderLang`). La Teme nu mai e nota despre `?tema=` (cerut 2026-11-01).
- Mecanism (`web/i18n.js`, încărcat după `web/lang-en.js` și înaintea `app.js`): codul scrie textele în ROMÂNĂ; în
  engleză un MutationObserver traduce fiecare nod de text și `aria-label`/`title`/`placeholder` după dicționarul `EN`
  (cheia = textul românesc cu spațiile normalizate). Numerele din text se potrivesc cu „#” (inclusiv cu minus) și se pun
  la loc în ordine. `LOC` (ro-RO / en-GB) formatează numerele și datele (în engleză cu punct zecimal). Pentru
  confirm/alert și textele care conțin nume sau date: `t("…")` și `tf("… {0} …", x)` în app.js.
- REGULĂ: orice text nou din aplicație se adaugă și în `web/lang-en.js` (`tests/test_i18n.py` verifică toate
  apelurile `t()`/`tf()`; pentru restul textelor: crawl în simulator cu limba en și căutarea cuvintelor românești).
- Etapa 2 (făcută, beta.14): textele scrise pe Pi rămân în ROMÂNĂ în cod și în DB; `amper/i18n.py` `tr()` le traduce
  după `amper/lang/en.json` (cheia = textul românesc: „#” număr, „@” nume de dispozitiv din config, „{}” orice text
  dintr-o frază, „{...}” orice text; ce e prins se traduce și el; emoji-ul din față rămâne; mesajele compuse se
  traduc pe bucăți la „: ”, „; ”, „ · ”, „ — ”, „. ”, „, ”). Unde: `Notifier.send` (și `amper notify`, pentru
  amper-update), `web._json` (cheile `error/message/warning/why/detail`, 2 niveluri), `i18n.report` (rapoartele,
  sănătatea celulelor). Aplicația primește același dicționar (`/lang-en-srv.js`, peste `EN`) și traduce cu el
  alertele, stările, setările BMS etc. afișate. Netraduse: notele versiunilor (CHANGELOG, de la stabilă), pagina
  hotspotului (`wifi_setup.py`), mesajele din linia de comandă.
- REGULĂ (etapa 2): orice text nou scris pe Pi și văzut de utilizator → intrare în `amper/lang/en.json`.
