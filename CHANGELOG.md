# Noutăți în Amper

Fiecare versiune are o secțiune `## <versiune> — <dată>`; textul ei apare în aplicație, la Setări → Actualizări.

## 1.1.1-beta.2 — în pregătire
- Reparat: pe iPhone, după introducerea parolei la o setare (BMS, invertor, SOC), câmpul valorii se completa singur
  cu „1”. Era completarea automată a parolei salvate, care punea numele de utilizator în câmpul valorii.
- Reparat: pe iPhone, după ce scriai o setare, bara de jos (Istoric · bateria · Alerte) putea rămâne în mijlocul
  ecranului, la înălțimea tastaturii. Acum tastatura se închide înaintea ferestrei de editare.
- Sănătatea celulelor, mai puține alarme false (pentru orice BMS):
  - o citire izolată nu mai contează: un moment de încărcare/descărcare începe doar după 3 citiri la rând, iar o
    celulă care sare cu peste 50 mV față de citirea dinainte și de după (la curent aproape constant) e ignorată;
  - la descărcare, celulele se compară într-un punct fix al curbei (când cea mai slabă trece de 3,05 V), nu la
    capătul descărcării, unde orice diferență mică pare uriașă;
  - nou: câți Ah mai dă modulul după ce celula cea mai slabă ajunge la 3,00 V, până ajung și celelalte. Sub 5 % din
    capacitate e normal, 5–10 % de urmărit, peste 10 % (sau în creștere de la o descărcare la alta) e o problemă;
  - roșu doar după cel puțin 3 descărcări în zile diferite; o singură descărcare completă nu ajunge;
  - notificarea săptămânală numește cel mult 3 celule; restul se văd în aplicație;
  - descărcările salvate înainte de această versiune nu mai intră în calcul (se adună din nou).
- Capacitatea reală a modulelor se măsoară acum ca la BMS-urile care o învață (Seplos, PACE, JBD, Pylontech):
  dintr-o descărcare de la plin până la gol (o celulă la 2,95 V cel puțin un minut). Capacitatea = Ah scoși.
  - nu se mai ghicește cât a rămas din tensiunea de „repaus” (într-un sistem off-grid nu există repaus) și nu se mai
    estimează capacitatea comparând modulele între ele (măsura și rezistența legăturilor);
  - până la prima măsurătoare se folosește capacitatea din BMS; măsurătorile vechi se refac din istoric cu regula nouă;
  - SOC-ul calculat de Amper ajunge la 0 % la același gol (3 citiri la rând, nu o sarcină mare de o clipă);
  - testul de capacitate merge până la gol; la modulele care nu au ajuns încă acolo arată „cel puțin … Ah”.

## 1.1.1-beta.1 — 2026-12-08
- SOC-ul ales în Bateriile („Calculat de Amper” sau „Citit din BMS”) se folosește acum peste tot: alerte, prognoză,
  raportul nopții și raportul pe perioadă. Cu „Calculat de Amper”, semnalele BMS-ului despre SOC (ex. „SOC mic” de la
  Daly) nu mai dau alerte. Un MOSFET oprit de BMS se anunță în continuare, oricare ar fi SOC-ul ales.
- Cu „Calculat de Amper”, alerta de SOC mic vine din valoarea calculată de Amper, pe fiecare modul: avertisment sub
  25 %, critică sub 12 %. Cu „Citit din BMS”, alerta vine de la BMS, ca înainte.
- Alerta „SOC-ul din BMS nu se potrivește cu cel calculat de Amper” a fost scoasă; diferența se vede în continuare pe
  cardul bateriei (procentul celălalt, evidențiat).

## 1.1.0 — 2026-12-06
Versiune stabilă (aceeași cu 1.1.0-beta.4, testată pe instalația de referință).
- Versiunile noi vin dintr-un loc nou. Pi-ul trece singur acolo după această actualizare, fără nicio setare de schimbat.
  Fără ea, Pi-ul nu va mai găsi versiunile următoare.
- Amper caută BMS-uri și invertoare doar când îi ceri: în ghidul de configurare și la Setări → „Adaugă dispozitiv”.
  Un dispozitiv adăugat rămâne legat de portul sau modulul Bluetooth al lui; „Nu atinge” la porturile USB pe care
  Amper nu trebuie să le deschidă (de ex. un Arduino).
- Dispozitivele pe cablu sunt legate de mufa USB („portul USB 1.4 · CH340”), nu de numele adaptorului. Un adaptor
  mutat în altă mufă se regăsește cu „Caută din nou”, fără să pierzi istoricul sau setările.
- SOC-ul calculat de Amper pornește mai bine la modulele fără o încărcare completă („~”), iar o actualizare nu mai
  șterge încărcarea completă ținută minte.
- Puterea luată acum din rețea, pe fiecare temă.
- Amper poate sta pe același Pi cu alte aplicații fără să le strice accesul de oriunde sau copia de siguranță.

## 1.1.0-beta.4 — 2026-12-06
- Oprirea „accesului de oriunde” nu mai șterge și adresele publice ale altor aplicații de pe Pi; starea „pornit/oprit”
  se referă doar la Amper.
- Copia de siguranță (clona săptămânală) poate lăsa deoparte fișierele altor aplicații de pe Pi, dacă acestea cer asta.

## 1.1.0-beta.3 — 2026-12-06
- SOC-ul calculat de Amper, pentru modulele care n-au avut încă o încărcare completă („~”): nu mai pornește orbește de
  la SOC-ul din BMS. Dacă alte module din aceeași bancă au avut încărcarea completă, pornește de la ele; dacă SOC-ul
  din BMS e departe de al celorlalte module la aceeași tensiune, pornește de la al lor; altfel după tensiune.
  Atingerea lui „~” spune de unde a pornit.
- O actualizare nu mai șterge „încărcarea completă” ținută minte de Amper pentru fiecare modul (la 1.0.0 se ștersese,
  așa că modulele au rămas cu „~” până la următoarea încărcare completă).

## 1.1.0-beta.2 — 2026-12-05
- Versiunile noi vin dintr-un loc nou (georgexy/amper-releases). Pi-ul trece singur acolo după această actualizare,
  fără nicio setare de schimbat.
- Setări → Actualizări: eticheta „beta” de lângă versiunea instalată apare doar dacă versiunea chiar e de test; înainte
  apărea și la o versiune stabilă, dacă era bifat „Primește versiunile de test (beta)”.
- Dispozitivele pe cablu sunt legate de mufa USB în care e băgat adaptorul, nu de numele adaptorului. Două adaptoare
  fără număr de serie (de ex. RS485-ul unui Seplos și un Arduino Uno clonă, ambele CH340) aveau același nume, iar Amper
  putea deschide Arduino-ul în locul bateriei.
- La fiecare dispozitiv pe cablu se vede mufa: „portul USB 1.4 · CH340”. Dacă în mufa lui e băgat alt adaptor, Amper nu
  îl deschide.
- Un adaptor mutat în altă mufă: alerta de comunicare spune „verifică dacă adaptorul a fost mutat în alt port USB” și
  are „Vezi dispozitivul”.
- Setări → Dispozitive → „Caută din nou” la fiecare dispozitiv pe cablu: îl caută doar pe el (același tip, la adresele
  lui), doar pe porturile USB libere, fără cele marcate „nu atinge”. Dacă îl găsește, întreabă „Îl mut acolo?”; se
  schimbă doar legătura (numele, istoricul, alertele și setările rămân). Bateriile de pe același adaptor (de ex. 3 Seplos
  pe un RS485) se mută împreună.
- La actualizare, porturile vechi trec singure pe mufa unde e acum adaptorul (cu o copie a configurării vechi). Un
  adaptor scos rămâne cum era și trece când apare; dacă sunt mai multe adaptoare cu același nume, Amper nu ghicește:
  dispozitivul cere „Caută din nou”.
- Ghidul de configurare și „Adaugă dispozitiv” salvează direct mufa.

## 1.1.0-beta.1 — 2026-12-05
- Căutarea dispozitivelor doar la cerere: Amper caută BMS-uri și invertoare numai în ghidul de configurare și la
  Setări → „Adaugă dispozitiv” (pe cablu, toate tipurile cunoscute pe porturile USB libere; prin Bluetooth, Daly și JK).
  În rest nu mai deschide niciun port serial și nu mai caută prin Bluetooth. Căutarea Daly din fundal a fost scoasă;
  „Caută acum” duce la „Adaugă dispozitiv”.
- Un dispozitiv adăugat rămâne legat de portul sau modulul lui. Dacă nu răspunde, e încercat doar acolo: la fiecare
  citire în primele 2 ore, apoi la 30 s, iar după 6 ore la 2 minute.
- „Deconectează” scoate dispozitivul din configurare (istoricul rămâne) și nu mai pornește nicio căutare în locul lui;
  se poate adăuga din nou din „Adaugă dispozitiv”.
- O poziție fără legătură (`port: auto` sau REPLACE-…) e neconfigurată: nu se citește, nu se afișează, fără alerte.
- Legăturile Daly găsite până acum se păstrează: la prima pornire trec din daly-auto.json în configurare (modulul
  Bluetooth sau portul, cu adresa BMS-ului); pozițiile fără legătură rămân neconfigurate.
- „Adaugă dispozitiv” spune că se vor încerca porturile USB libere (un Arduino, de exemplu, se resetează când i se
  deschide portul) și are „Nu atinge” la fiecare port liber. „Excluse de la căutare” cuprinde porturile marcate așa și
  modulele respinse; căutarea nu le încearcă.
- Puterea luată acum din rețea, pe fiecare temă (W sub 1000, kW peste): Cadrane pe rândul invertorului, Flux lângă
  „Rețea”, Carduri sub „Rețea” („din rețea acum”); Casă 3D o avea deja pe eticheta „Rețea”.

## 1.0.0 — 2026-12-03
Prima versiune stabilă (aceeași cu 1.0.0-beta.31, testată pe instalația de referință).
- Bateriile în timp real: SOC-ul și starea fiecărui modul, celulele, temperaturile, MOSFET-urile; SOC calculat și de
  Amper (din curentul măsurat), separat de cel din BMS. BMS-uri: Daly (cablu și Bluetooth), Seplos V2, JK, PACE/Daren.
- Invertor: Growatt SPF (cu setări și ceas), Deye, Voltronic/PI30, SRNE/SMG (citire); mai multe invertoare în paralel.
- Alerte pe telefon (notificări în aplicație, ntfy, Telegram) când un BMS oprește încărcarea sau descărcarea, când un
  modul nu se mai încarcă, la defecte ale invertorului, la pierderea legăturii; alerte proprii.
- Istoric, raportul nopții și al bateriilor, capacitatea reală a modulelor, sănătatea celulelor, prognoza producției
  solare și alerte pentru generator.
- Teme: Cadrane, Flux, Carduri, Casă 3D; limba română sau engleză.
- Ghid de configurare, căutare automată a dispozitivelor, WiFi cu hotspot „Amper-Setup”, acces de oriunde, copie de
  siguranță, export pentru diagnostic, actualizări semnate cu revenire automată.

## 1.0.0-beta.31 — 2026-12-03
- Prognoză producție: scoase tabelul „Cât de bine a nimerit” și notele adăugate în 1.0.0-beta.30 (orientarea
  panourilor, plafonul zilnic, de unde pornește încărcarea). Calculul prognozei rămâne cel din 1.0.0-beta.30.
- SOC-ul calculat de Amper: un modul e „plin” abia la sfârșitul încărcării — cel puțin 10 minute la rând cu curentul
  sub 1 A (cel mult 5 % din capacitate; după plin e tolerată și o descărcare mică, până la 1 A) și tensiunea aproape de
  cea de încărcare a invertorului (bulk − 0,4 V; bulk-ul se citește din Growatt). Fiecare modul separat. Înainte,
  „plin” era celula cea mai încărcată peste 3,44 V, ceea ce la bulk-ul de 55,0 V se întâmpla cu 20 A încă intrând
  (Seplos la 77–92 % în BMS primeau 100 %).
  - De ce 1 A și nu 4 A: Seplos termină încărcarea cu o coadă lentă sub 4 A. Pe exportul din 18.11–02.12, la 4 A
    „plinul” venea cu 10–15 minute prea devreme în zilele obișnuite, iar pe 02.12 la 91–94 % în BMS, cu 2–2,6 A încă
    intrând. Cu 1 A, plinul vine când curentul a ajuns la ~0 A.
  - Curentul e netezit (medie pe ~1 minut), ca o citire izolată de 1,1–1,7 A sau o scurtă descărcare să nu ia
    socoteala de la capăt.
  - Plinul dinainte de actualizare nu mai e crezut: cifra apare cu „~” până la următoarea încărcare completă, iar
    prognoza pornește până atunci de la SOC-ul din BMS.
  - Capacitățile reale măsurate de la plinuri false se șterg și se refac din istoric cu regula nouă (sau la
    următoarea descărcare adâncă de la un plin adevărat).
  - Pragurile (1 A, 10 minute, 0,4 V) și tensiunea de încărcare se pot schimba din config (`soc_est`).

## 1.0.0-beta.30 — 2026-12-01
- Export pentru diagnostic: bară de progres. Cât Pi-ul pregătește fișierul, bara curge și arată secundele; la
  descărcare arată cât din cât („Descărcat 1,3 MB din 2,2 MB”) și procentul.
- Frecvența rețelei (sau a generatorului), pe toate temele: Cadrane (rândul invertorului), Flux (sub Rețea),
  Carduri (sub tensiunea rețelei), Casă 3D (eticheta și fișa Rețelei). Apare doar când e tensiune la intrare.
  Citită din invertor: Growatt registrul 21; Voltronic/Easun din QPIGS; Deye registrul 79 (de confirmat).
- Ceasul Pi-ului după o pană (Pi-ul n-are ceas cu baterie; ora vine de pe internet abia după câteva minute):
  - fără alerte false „nu mai comunică” la pornire: duratele alertelor se măsoară acum cu un ceas care nu sare
    când vine ora, iar un dispozitiv care n-a răspuns încă e anunțat abia după 2 minute de funcționare reală;
  - alertele nu mai rămân deschise zeci de minute după ce dispozitivele răspund din nou;
  - „Pi-ul a pornit” se trimite după ce vine ora corectă, cu durata reală a penei (înainte: „între 05:48 și 05:48,
    1 min” după 8 ore fără curent). Fără internet în 10 minute, mesajul spune că durata nu se știe;
  - citirile salvate înainte să vină ora sunt mutate la ora lor reală (graficele nu mai au bucăți în trecut).
- Prognoza producției:
  - panourile se învață pe soare direct și lumină difuză, cu orientarea lor (înclinare, direcție) dedusă din
    producție; înainte, un singur raport învățat din dimineți senine supraestima de câteva ori zilele noroase;
  - orele în care PV-ul a fost tăiat (bateria plină) se recunosc după puterea bateriei, nu după SOC-ul din BMS;
  - o zi nu mai poate fi prognozată peste cea mai bună zi din ultimele 14 (+20 %);
  - pornește de la SOC-ul calculat de Amper (oricare ar fi cel afișat); la o nepotrivire cu BMS-ul, de la cel mai
    mic dintre ele;
  - „Cât de bine a nimerit”: pe zilele trecute, ce prognozase Pi-ul cu o zi înainte, ce dă modelul de acum și cât
    s-a produs de fapt.
- Alerte generator: avertizarea vine din timp, de cum se vede că bateria ajunge sub prag în următoarele 24 de ore
  (seara, pentru noapte), nu o dată pe zi calendaristică; din nou doar dacă situația se agravează. „Ore de liniște”
  (implicit 22–7) în care nu vine nicio avertizare. Nu mai apare „îi lipsesc cam 0,0 kWh”.

## 1.0.0-beta.29 — 2026-11-25
- Istoric: aplicația aduce graficele în fundal de la pornire (toate intervalele) și le ține la zi cât e deschisă, așa
  că ecranul Istoric le arată imediat, fără să mai aștepte Pi-ul.
- Graficul „Putere”: linia „Preconizat” nu se vedea cu date reale (punctele ei, din oră în oră, erau luate drept
  pauze în date); acum apare, și în trecut, și în viitor.
- „Încărcare module”: unde istoricul nu are SOC calculat de Amper (înainte de 1.0.0-beta.27), se arată SOC-ul din BMS,
  nu mai rămâne gol.

## 1.0.0-beta.28 — 2026-11-24
- Bateriile: tot ce era sub module (prognoza, raportul, capacitatea reală, sănătatea celulelor) e acum sub un singur
  rând, „Setări și rapoarte”.
- „Prognoză și generator” devine „Prognoză producție”: se pornește dintr-un glisor („Prognoză producție solară”), iar
  alertele pentru generator au glisorul lor, separat — cine are rețea, nu generator, nu are nevoie de ele. Fără
  alerte de generator, prognoza spune doar cât de jos coboară bateria. Oprită, prognoza nu mai cere vremea (nici
  pentru grafice și casa 3D). Pe Pi-urile care aveau deja localitatea aleasă, rămâne pornită ca până acum.
- „Capacitatea reală” se calculează în fundal (în fiecare oră, imediat după un test de capacitate și după resetarea
  rapoartelor) și se păstrează gata făcută, și peste o repornire: ecranul se deschide imediat, fără „Analizez…”.
- Istoric mai rapid, mai ales prin 4G: Pi-ul trimite doar ce se desenează, comprimat (de ~30–50 de ori mai puține
  date: 24 de ore ≈ 15 KB în loc de ~740 KB), și ține graficele cerute recent gata calculate, refăcute singur în fundal.

## 1.0.0-beta.27 — 2026-11-23
- SOC calculat de Amper, pe fiecare modul: numără Ah-ii ieșiți de la ultima încărcare completă (recunoscută după
  tensiunea celulelor, nu după BMS) și îi împarte la capacitatea învățată. Nu mai crede un BMS care coboară singur
  la 0 % fără curent. În Bateriile alegi ce SOC se afișează: „Calculat de Amper” sau „Citit din BMS”; când diferă
  mult, pe cardul modulului apare și cealaltă cifră. Dacă SOC-ul din BMS nu se potrivește cu curentul sau cu
  tensiunea, primești o alertă.
- Capacitatea reală: comparația dintre module în fiecare noapte (cât dă fiecare față de celelalte, raportat la
  capacitatea din BMS) și un test de capacitate ghidat — îl pornești cu bateria plină, iar Amper îți spune când
  celulele ajung la pragul ales și notează capacitatea fiecărui modul.

## 1.0.0-beta.26 — 2026-11-22
- Tema „Casă 3D” pe iPhone: atingerea cu un deget nu mai mărește (zoom). Pagina nu se mai mărește la dublă atingere,
  iar scena nu mai rămâne cu un „deget fantomă” după o atingere pierdută (de aceea un deget părea două).

## 1.0.0-beta.25 — 2026-11-19
- Tema „Casă 3D” urmează vremea de afară: plouă (drumul se udă), ninge (iarba și acoperișurile se albesc după cât
  zăpadă e depusă), e ceață sau furtună cu fulgere — după prognoza Open-Meteo pentru localitatea aleasă. Norii acoperă
  tot cerul (se văd când rotești casa spre orizont), iar ploaia și ninsoarea cad peste tot în jur.

## 1.0.0-beta.24 — 2026-11-19
- Bateriile → „Prognoză și generator”: pe baza vremii (Open-Meteo, fără cont) și a ultimelor 14 zile, Amper estimează
  cât produc panourile mâine și poimâine, cât se consumă și unde ajunge bateria oră cu oră. Dacă bateria ar coborî
  sub pragul ales (implicit 20 %), îți spune până la ce oră să pornești generatorul și câți kWh lipsesc, cu o
  notificare pe zi. Alegi localitatea o dată; cât produc panourile învață singur.
- Bateriile → „Capacitatea reală”: câți Ah dă fiecare modul de la plin până aproape de gol, măsurat de Amper (nu cât
  scrie în BMS), cu procentul din capacitatea din BMS și evoluția lună de lună. Se măsoară singur la descărcările
  adânci (sub ~12 % rămas).
- Istoric: producția preconizată din prognoza meteo apare pe grafice: linie punctată „Preconizat” pe graficul
  Putere (și câteva ore înainte, după „acum”) și contur punctat peste bara „Produs” la Energie pe zi, inclusiv
  pentru mâine.
- Tema „Casă 3D”: cerul urmează vremea de afară (din prognoză): pe senin rămâne albastru, cu nori se adună nori în
  jurul casei, iar pe cer acoperit lumina e cenușie și fără umbre tari.
- Tema „Casă 3D”: casa nu mai stă pe o insulă plutitoare, ci pe un câmp care se pierde în zare (nu se mai vede sub
  pământ). Împrejur: strada cu trotuare și felinare în față, o mașină pe aleea garajului, case vecine peste drum și
  pădure în spate. Norii stau sus, deasupra pădurii, iar peste curte trec umbrele lor.

## 1.0.0-beta.23 — 2026-11-17
- Setări → Despre → „Export pentru diagnostic”: alegi perioada (ultima oră, ultima zi, 3 zile, 7 zile sau aleasă de tine)
  și descarci un fișier .zip cu citirile bateriilor și ale invertorului, alertele, notificările, setările schimbate,
  jurnalele Pi-ului și un rezumat (inclusiv golurile din date). Îl poți trimite celui care te ajută la depanare.
  Parolele, cheile, adresa Tailscale și numele rețelelor WiFi nu intră în fișier.
- Setări → Conectare → „Copia de siguranță”: legi Pi-ul direct din aplicație la Google Drive, OneDrive, Dropbox,
  pCloud, Nextcloud (WebDAV) sau un NAS din casă (folder partajat SMB); vezi când a fost ultima copie și dacă a
  reușit, faci o copie pe loc sau oprești copia.
- Tema „Casă 3D”: indicația de jos nu mai iese din ecran pe telefon (se rupe pe două rânduri); reflexia soarelui pe
  panouri e mai blândă.

## 1.0.0-beta.22 — 2026-11-09
- Tema „Casă 3D”: casa se rotește cu un deget și se apropie / se mută cu două (ca o piesă într-un program CAD);
  butonul ⟲ din dreapta jos o aduce la vederea de la început.
- Tema „Casă 3D”: mesajul „Tema 3D nu merge pe acest ecran” nu mai apare la întâmplare. Scena se reface singură
  dacă iPhone-ul a oprit grafica 3D (aplicația în fundal, memorie puțină), încearcă de câteva ori înainte de mesaj,
  iar mesajul are acum butonul „Reîncearcă”.
- Tema „Casă 3D”: cablurile merg acum pe pereți și pe acoperiș, cu colțuri rotunjite, nu prin acoperișul garajului:
  de la panouri peste atic, între ferestrele etajului, pe acoperișul garajului și în jos în invertor; spre casă pe sub
  streașina garajului, deasupra ușii; spre baterie pe perete, în lateralul modulelor.

## 1.0.0-beta.21 — 2026-11-09
- Tema „Casă 3D”: pe celelalte ecrane (Bateriile, Setări etc.) pagina se poate derula din nou până jos, ca bara de
  meniu să nu mai acopere ultimele rânduri (de exemplu „Sănătatea celulelor”).
- Alerte → „Toate notificările”: fiecare notificare trimisă pe telefon rămâne aici, și după ce ai închis-o
  (alerte, copia de siguranță, actualizări, setări schimbate, pornirea Pi-ului, raportul nopții…), cele mai noi
  sus, cu ora și nivelul; „Mai vechi” aduce restul. Atinsă, deschide același ecran ca notificarea. Se păstrează un an.
- Jurnalul Pi-ului se păstrează acum pe card (cel mult 200 MB, o lună), nu se mai pierde la repornire.
- Copia de siguranță: când eșuează, notificarea spune pasul și eroarea (ex. „clona: încărcarea în Drive a eșuat:
  …”); încărcarea în Drive se reîncearcă de 3 ori, la 5 minute, dacă internetul cade. Jurnalul fiecărei rulări
  rămâne în /var/log/amper/backup.log, iar al actualizărilor în /var/log/amper/update.log.

## 1.0.0-beta.20 — 2026-11-08
- Tema „Casă 3D”: pe etichetele bateriei, panourilor și invertorului e un „i” mic, lângă valoare. Atingerea lui
  deschide ecranul complet: Bateriile (fiecare modul cu SOC-ul lui), respectiv ecranul invertorului (cu setările).
  Atingerea elementului sau a etichetei deschide în continuare fișa cu detalii. Bilele care arată curentul pe fire
  strălucesc mai puțin.

## 1.0.0-beta.19 — 2026-11-08
- Temă nouă „Casă 3D” (Setări → Teme): casa ta în 3D, pe tot ecranul, cu panourile, invertorul, bateria și rețeaua,
  iar energia curge pe cabluri în timp real. Noaptea se aprind luminile. Atinge panourile, bateria, casa, invertorul
  sau stâlpul (ori eticheta lor) și jos apare o fișă cu detaliile (producția de azi, SOC, celule, consum, stare).
  Tema e gândită pentru telefon; pe ecranul Pi-ului (HDMI) e mai bine să rămână o temă obișnuită.

## 1.0.0-beta.18 — 2026-11-04
- Seplos V2: rotița ⚙ apare și la pachetele Seplos (Amper Pro). Arată parametrii citiți din BMS (comanda 0x47) și
  modelul pachetului. Pragurile de tensiune ale celulelor, pornirea echilibrării, pragurile de tensiune mare ale
  pachetului și capacitatea nominală sunt verificate cu programul Seplos; restul sunt marcate „neconfirmat”.
  Deocamdată doar citire: scrierea nu e încă verificată pe hardware și e oprită.
- Butoane de resetare, pentru un Pi mutat la altă instalație: „Resetează sănătatea celulelor” (șterge măsurătorile
  strânse, analiza o ia de la capăt) și „Resetează rapoartele” (raportul nopții și Raport baterii pornesc de acum;
  istoricul și graficele rămân). Amândouă cer parola aplicației.
- Setări → Info → Bluetooth: apar doar modulele conectate acum, nu și cele rămase în config de la altă instalație.

## 1.0.0-beta.17 — 2026-11-01
- Sus, în aplicație, scrie acum **AmperPro** sau **AmperLite**, după ediție. Numele instalației (din ghid) apare pe
  rândul de dedesubt, cu 📍.
- Setări → Limbă: română și engleză arată acum ca alegerea temei, cu steagul în față.
- Setări → Teme: scos textul de jos (despre tema pe fiecare telefon și adresa pentru ecranul HDMI).

## 1.0.0-beta.16 — 2026-11-01
- Sănătatea celulelor, calcul mai precis:
  - rezistența internă se calculează din toate citirile unui minut-două în care curentul modulului variază cu cel
    puțin 10 A (dreapta tensiune–curent a fiecărei celule), nu din două citiri la un salt de 15 A — mai puțin zgomot
    și mai multe măsurători, inclusiv pe modulele cu salturi mai mici; măsurătorile cu dreapta neclară se aruncă;
  - la fiecare încărcare completă și descărcare adâncă se face media celor mai extreme 5 citiri, nu se ține una
    singură;
  - citirile cu echilibrarea pornită se ocolesc cât se poate (echilibrorul ascunde tocmai celulele care o iau înainte);
  - fiecare celulă are acum „sigur”, „probabil” sau „incert”, după câte momente are și cât de mult diferă între ele;
    notificarea săptămânală nu mai pleacă pentru rezultatele incerte.
  Măsurătorile vechi rămân și se folosesc în continuare; cele noi se adaugă de la instalare.

## 1.0.0-beta.15 — 2026-11-01
- Alerte: rămân doar cele importante, de protecție — protecțiile raportate de BMS, BMS care oprește încărcarea sau
  descărcarea, modulul care nu se încarcă cât restul băncii se încarcă, defectul invertorului și MOSFET-ul oprit din
  Amper și uitat așa, modulul / invertorul care nu mai comunică. Plus alertele tale din „Alertele mele”. Nu mai
  apar: SOC scăzut, celule, dezechilibru, temperaturi, avertismentele BMS și ale invertorului, SOC diferit între module. Alertele de acest fel
  rămase deschise se închid fără notificare.
- Protecția normală de la încărcarea completă nu mai e alertă: tensiune mare / SOC mare cu pachetul plin (SOC ≥ 97 %
  sau media celulelor ≥ 3,40 V), și MOSFET-ul de încărcare oprit la plin. Aceeași protecție cu pachetul neplin (o
  celulă urcă singură) se anunță în continuare.
- Corectură: capacitatea și energia rămasă a băncii (kWh) se calculează cu tensiunea nominală a fiecărui pachet
  (celule × 3,2 V la LiFePO4, de ex. 51,2 V la 16 celule), nu cu tensiunea de moment. Banca de 3 × 105 Ah arată
  acum 16,1 kWh, nu 17,3 kWh când e plină; energia rămasă și autonomia nu mai cresc / scad odată cu tensiunea.
  Tensiunea nominală se poate da și în config (`nominal_voltage`).
- Sănătatea celulelor: celulele care ies în evidență sunt grupate pe module — un singur cartonaș pe BMS, cu numele
  modulului sus și dedesubt celulele lui, cele mai slabe primele. Fiecare celulă e pe un rând: celula, valorile
  (ex. rezistență +65%), starea și, în dreapta, scorul.

## 1.0.0-beta.14 — 2026-10-30
- Tema Cadrane: bateria e acum sub cele patru cadrane, deasupra graficului zilei, și arată ca o baterie (ca în
  iconiță: se umple de jos în sus, pe segmente), cu procentul scris alb cu contur închis, ca să se citească bine.
- Teme Cadrane și Carduri: sub Panouri scrie cât s-a produs azi, iar sub Consum cât s-a consumat azi.
- Setări → **Limbă · Language**: română sau engleză, aceeași pe toate telefoanele legate la Pi. Deocamdată sunt
  traduse ecranele aplicației și, în engleză, și textele scrise pe Pi: notificările, alertele, Raport baterii și
  raportul nopții, sănătatea celulelor, stările și defectele BMS-urilor și ale invertoarelor, setările și comenzile
  BMS, mesajele de eroare, actualizările și schimbarea WiFi. Rămân în română: notele versiunilor și pagina de
  conectare WiFi a hotspotului „Amper-Setup”.

## 1.0.0-beta.13 — 2026-10-30
- **Raport baterii** (Bateriile → „Raport baterii”): la deschidere arată raportul ultimei nopți (cu ‹ › pentru
  nopțile anterioare, până la 14), iar din taburi alegi altă perioadă: 2, 3, 7, 30 de zile sau „Aleg eu” (de la – până
  la). Raportul nopții: un text despre noapte și un tabel pe module (SOC la început și la final, scădere, curent mediu,
  citiri cu 0 A, cel mai mic curent văzut) — protecții, MOSFET-uri oprite, pene, dacă fiecare BMS numără corect, dacă
  vreunul nu vede curenții mici, cum își împart modulele consumul, echilibrul celulelor, starea băncii dimineața.
  Raportul pe perioadă: tabel cu SOC minim–maxim, Ah descărcați și încărcați, cicluri, diferența maximă a celulelor și
  temperatura maximă; în text: ce probleme au fost (de câte ori, ultima dată), în câte nopți a numărat greșit sau n-a
  văzut curenții mici fiecare BMS, cum își împart consumul, de câte ori s-a încărcat banca complet și cât de jos a
  coborât, cum a evoluat diferența dintre celule, energia produsă și consumată.
- Dimineața vine o notificare scurtă cu raportul nopții; se poate opri din ecranul raportului.
- Două (sau mai multe) invertoare în paralel, de ex. două Growatt SPF 5000 pe aceeași casă și aceeași baterie, fiecare
  cu stringul lui: ecranul principal adună panourile, consumul și rețeaua, energia zilei și graficele din Istoric
  sunt sumele lor, iar butonul ⓘ de la Panouri arată tensiunea și curentul fiecărui string (String 1, String 2…).
- Ecranul invertorului are taburi: „Toate” (doar vizualizare: sumele și starea fiecăruia), „Invertor 1”, „Invertor 2”…
  (fiecare cu setările lui; numele nu mai depind de marcă) și „Setări comune”.
- „Setări comune” (când toate invertoarele sunt de același tip, ex. două Growatt SPF): fiecare setare cu valoarea din
  fiecare invertor; cele care nu sunt la fel apar „diferite”, cu valorile alături. „Modifică” scrie în toate, pe rând,
  verificând fiecare; dacă la unul nu reușește, aplicația spune exact unde. Ceasul se potrivește la toate deodată.

## 1.0.0-beta.12 — 2026-10-29
- Setări → Dispozitive conectate → „+” (Adaugă dispozitiv): la fel ca ghidul — „Configurare automată” (cablu și
  Bluetooth, rezultatele pe Invertor / BMS) sau „Configurare manuală” (ce adaugi → modelul → conexiunea), cu „‹ Înapoi”.
- BMS-urile PACE apar în aplicație ca „PACE / Daren” (nu mai scrie PowerCube).
- Invertoare noi (doar citire, încă neverificate pe un aparat real):
  - **Deye** hibrid monofazat (și Sunsynk, Sol-Ark), pe RS485 (Modbus);
  - **Easun ISolar / SMH** și celelalte Voltronic / Axpert (MPP Solar, PowMr vechi), pe RS232 (protocolul PI30);
  - **Easun SMG / SMG-II** (PowMr nou, Anenji, SRNE), pe RS485 (Modbus); Amper alege singur harta de registre.
  Se găsesc la detectarea automată și se pot alege din listă în ghid. Setările lor (ca la Growatt) vin după ce citirea
  e confirmată pe un invertor real.
- Ghid de configurare → Dispozitivele: două variante, una sub alta. „Configurare automată”: îți spune ce să legi
  și ce să pornești, caută singur și arată separat invertorul găsit și BMS-urile găsite. „Configurare manuală”: întâi
  invertorul (modelul din listă și tipul conexiunii), apoi acumulatorii (BMS); Amper caută doar ce ai ales, în câteva
  secunde. „‹ Înapoi” te duce un pas înapoi (alt model, înapoi la invertor, altă variantă). La fiecare dispozitiv găsit
  vezi valori citite din el („… — corect?”). În listă apar deja Deye și Easun (ISolar/SMH și SMG), „în curând”.
  Butonul „+ Daly (se găsește singur)” a fost scos.
- Reparat: la „Setează SOC”, butonul „Scrie în BMS” rămânea dezactivat când în câmp era SOC-ul sugerat (aplicația
  credea că e aceeași valoare ca acum). Câmpul pornește tot de la sugestie, dar se compară cu SOC-ul real.
- Spații între butoane și cardurile vecine: „Confirmă” (parola), „Instalează acum”, „Caută actualizări” și notele
  versiunii nu se mai lipesc unele de altele.

## 1.0.0-beta.11 — 2026-10-29
- Reparat: butonul „Scrie” din fereastra de modificare nu făcea nimic (setări BMS, setări invertor, „Setează SOC”)
  și scria „Scrie în invertor” și la BMS. Cauza: butonul „Activează Pro” (de la 1.0.0-beta.6) avea același nume
  intern și îi „lua” apăsarea.

## 1.0.0-beta.10 — 2026-10-29
- Comenzi pentru BMS-urile Daly (Pro; Bateriile → ⚙ → Comenzi): pornește/oprește încărcarea și descărcarea,
  setează SOC-ul (cu o sugestie după tensiunea celulelor) și repornește BMS-ul. Fiecare cere confirmare și parola,
  iar rezultatul se citește înapoi din BMS; dacă BMS-ul ține un MOSFET oprit, aplicația spune de ce.
- Siguranță: dacă restul băncii nu poate duce curentul de acum (cu rezervă de 30%) sau n-ar mai rămâne niciun
  modul, oprirea încărcării/descărcării arată avertismentul și cere o a doua confirmare — se poate face totuși
  (ex. pentru o intervenție la conexiunile unui modul). Repornirea e refuzată dacă alt BMS repornește sau restul
  băncii nu e complet pornit. Pornirea e mereu permisă.
- Alertă nouă: un MOSFET oprit din Amper și uitat așa mai mult de 30 de minute. Cât un BMS repornește din Amper,
  nu apare „nu comunică”.
- Comenzile la care un BMS nu răspunde de 2 ori la rând sunt ascunse pentru acel firmware, cu „Încearcă din nou”.
- Sănătatea celulelor: Amper urmărește fiecare celulă în momentele în care diferențele se văd (final de
  încărcare, descărcare adâncă, salturi de curent) și, o dată pe săptămână (luni), te anunță dacă o celulă rămâne
  mereu în urmă sau o ia mereu înainte, sau dacă are rezistența mai mare. Ecranul nou „Sănătatea celulelor”
  (ultimul rând din Bateriile) arată celulele care se abat, cele mai slabe primele, cu scor și evoluția pe 8 săptămâni.

## 1.0.0-beta.9 — 2026-10-29
- Tema Flux: în stânga bateriei, puterea e verde când se încarcă și roșie când se descarcă.
- Tema Flux: pe telefoanele înalte (ex. iPhone 15) bateria nu mai ajunge sub bara de jos și linia spre baterie
  nu se mai întinde pe jumătate de ecran: totul stă centrat, cu spații egale sus și jos.

## 1.0.0-beta.8 — 2026-10-29
- Actualizări: istoricul și „Revino la versiunea anterioară” s-au mutat într-un ecran separat, „Istoric versiuni”.
- Mesajele de la Actualizări spun „server” în loc de GitHub.
- Tema Flux: ecranul principal încape pe telefon fără glisare (și pe ecrane mici, ca iPhone SE). Căsuțele de jos
  au dispărut: „produs azi” e sub panouri, „consumat azi” sub consumul casei, „din rețea azi” sub rețea, iar
  autonomia rămâne sub baterie. Sub baterie nu mai apar erorile modulelor (se văd în ecranul Bateriile), iar
  textul cu energia rămasă e mai mic. Starea invertorului e lângă invertor, iar diagrama și bateria se
  întind pe toată înălțimea ecranului. Bateria stă jos: în stânga ei, dacă se încarcă sau se descarcă, cu ce putere
  și în cât timp se încarcă/descarcă complet; în dreapta, capacitatea totală și energia actuală.
- Setările BMS Daly: rolul pragurilor se ia după poziție, cum s-a dovedit pe hardware: primul din pereche e
  avertismentul (nivel 1), al doilea e protecția (nivel 2, taie). Înainte rolul se ghicea după valori și ieșea pe dos
  la valorile din fabrică. Dacă protecția e mai puțin severă decât avertismentul, ecranul o semnalează (fără să
  blocheze scrierea). La curent și temperaturi, ordinea e marcată „neconfirmat pe hardware”.
- Daly prin Bluetooth: când se pierd tensiuni de celule (ex. 10 din 16), citirea se reîncearcă o dată, apoi se
  păstrează ultimele complete (cel mult 2 minute, cu „de acum N s”). Nu se mai calculează minim/maxim/diferență din
  celule lipsă; tensiunea, curentul și SOC-ul rămân valide. La fel pe cablu.
- Alerte: când adaptorul USB al unor dispozitive e scos din Pi (portul nu mai există), apare o singură alertă
  „Adaptorul … e deconectat”, nu câte una pentru fiecare dispozitiv. Cu „Deconectează” pe fiecare dispozitiv,
  alerta dispare după ultimul.
- Protecții BMS: alerta și fișa modulului spun dacă BMS-ul chiar a oprit încărcarea/descărcarea (MOSFET oprit)
  sau doar semnalează protecția, cu MOSFET-urile încă pornite.

## 1.0.0-beta.7 — 2026-10-29
- Reparat: la setările de echilibrare ale BMS-ului Daly, aplicația spunea „BMS-ul arată altceva decât s-a trimis”
  deși valoarea se schimbase. Unele Daly modifică singure alți octeți din același bloc; acum se verifică doar
  valoarea scrisă.
- Setări → Despre: ediția, versiunea și ID-ul Pi-ului stau într-un card mic, sub butoane; textul de jos (versiunea
  și „citire la fiecare 2 s”) a fost scos.
- Bara de jos nouă: Istoric în stânga, Alerte în dreapta, iar la mijloc un cerc mare care arată SOC-ul băncii.
  Inelul se umple cât bateria și își schimbă culoarea: verde cu fulger când se încarcă, albastru cu o căsuță
  când alimentează casa, gri în repaus, roșu cu „!” la avarie. Atins, te duce pe ecranul principal.

## 1.0.0-beta.6 — 2026-10-28
- Două ediții, același program: **Amper Lite** (supraveghere: tot, mai puțin setările BMS și ale invertorului) și
  **Amper Pro** (și setările). Pi-urile care au deja Amper rămân Pro; o instalare nouă de pe card pornește Lite.
- Setări → Despre arată ediția și „ID Pi”. Pro se activează cu un cod primit pentru acel Pi (merge doar pe el și se
  verifică fără internet): lipești codul și apeși „Activează Pro”.

## 1.0.0-beta.5 — 2026-10-28
- Un BMS sau invertor care n-a mai răspuns 5 zile se deconectează singur: nu mai apare pe ecran, alertele lui
  „nu mai comunică” se închid (fără notificări „Rezolvat”) și primești o singură notificare. Rămâne în listă: dacă
  răspunde din nou (ex. ai legat la loc cablul), revine singur. Până acum aștepta 14 zile.

## 1.0.0-beta.4 — 2026-10-28
- Istoric → „Energie pe zi”: a treia bară, „Din rețea” (energia intrată în invertor din rețea sau generator, din
  puterea de intrare AC citită din invertor), și totalul ei pe intervalul ales (7 zile, 30 de zile, un an, de la–până
  la; peste două luni, pe lună).
- Pe ecranul principal, lângă „Produs azi”: „Din rețea azi”, în toate temele (Cadrane: în rândul „Azi”; Flux: o a
  patra căsuță, cele patru pe două rânduri; Carduri: în banda de sus).
- Conține și repararea din 1.0.0-beta.3 (în fereastra „Confirmă cu parola” se poate scrie din nou).

## 1.0.0-beta.3 — 2026-10-28
- Reparat: în fereastra „Confirmă cu parola” (la actualizare, setările BMS și ale invertorului, WiFi) nu se putea
  scrie parola de la tastatură. Cu câmpul gol, „Confirmă” cere acum parola, în loc să spună „Parola nu e corectă”.

## 1.0.0-beta.2 — 2026-10-28
- Baterii cu BMS PACE pe RS485 sau RS232, încă netestat pe o baterie reală: Ecobat PowerCube (BMS Daren) și multe
  baterii de rack sau de perete care vorbesc „Pylon”. Amper citește SOC-ul, celulele, temperaturile, curentul,
  ciclurile, MOSFET-urile, echilibrarea, alarmele și protecțiile; nu scrie nimic în BMS. Pe cablu e găsit singur
  (adresele 0–15 din DIP switch, versiunea protocolului se află singură); fiecare modul apare separat.

## 1.0.0-beta.1 — 2026-10-27
- Setări arată ca pe iPhone: o listă grupată, cu iconițe colorate care se mișcă puțin (clopoțelul se leagănă,
  bateria se umple, globul se rotește…), fără explicații sub butoane.
- „Deconectează” pentru orice BMS: în fișa bateriei (atingi bateria în ecranul Bateriile) și la „Dispozitive
  inactive”. Cere parola și o confirmare. Amper nu-l mai citește și nu mai dă alerte pentru el (alertele lui
  deschise se închid fără notificare), fără repornire; modificarea apare în jurnal și primești o notificare.
  Istoricul lui rămâne.
- La Daly, poziția (ex. „Daly 2”) rămâne liberă, iar căutarea automată poate găsi alt modul; cel deconectat intră
  pe lista „Module excluse” (Setări → Dispozitive conectate), de unde îl poți „Permite din nou”. La o poziție
  liberă: „Caută din nou”. Seplos și celelalte se scot din configurare.
- BMS JK (Jikong), încă netestat pe un JK real: prin Bluetooth (JK cu hardware 10.x, 24 de celule, și 11 sau mai nou,
  32 de celule; protocolul se alege singur după versiunea BMS-ului) și pe cablu, prin modulul RS485/UART al JK.
  La „Adaugă dispozitiv” → „Caută prin Bluetooth” un JK apare ca „pare JK”; pe cablu e găsit singur. JK-urile foarte
  vechi (hardware 3.x, protocolul JK04) nu sunt încă suportate.
- Egalizatoarele active (module Bluetooth tot „DL-…”) nu mai sunt luate drept BMS Daly: un modul se leagă doar dacă
  răspunde ca un BMS (capacitate validă sau SOC și Ah rămași). La „Caută acum” și în ghidul de configurare vezi ce
  s-a găsit, cu valorile citite, și poți „Respinge” un modul greșit (intră pe lista de excluse).

## 0.3.0-beta.10 — 2026-10-27
- Actualizări: comutatorul „versiunile de test (beta)” e primul, sus; butonul se numește „Caută actualizări”;
  „Descarcă” stă în dreapta titlului „Versiune nouă”, iar bara și „Instalează acum” apar imediat sub el.
- Notificarea pentru o versiune nouă e scurtă: titlul „Amper”, textul „Versiune nouă detectată. Atinge pentru a
  actualiza.” Atinsă, deschide direct Setări → Actualizări.

## 0.3.0-beta.9 — 2026-10-27
- Bateriile pe Bluetooth au pe card numele modulului (ex. „DL-A1B2C3D4E5F6”, același ca în aplicația Daly de pe
  telefon) și adresa, ca să știi care baterie e Daly 1, 2, 3. Apar și în Setări → Dispozitive conectate.
- „Dispozitive conectate”: butonul de adăugare e acum un „+” mic, sus în dreapta. Deschide ecranul „Adaugă
  dispozitiv”: ce e nou pe cablu (căutat singur) și „Caută prin Bluetooth”; alegi modulul, apoi ce BMS este (Daly;
  JK, JBD, ANT apar, dar nu sunt suportate încă), numele și capacitatea. Amper repornește câteva secunde și îl citește.
- Ecranul de actualizare: în loc de cerc, bateria din iconița Amper se umple pe măsură ce avansează actualizarea.

## 0.3.0-beta.8 — 2026-10-27
- Imaginea SD Amper: se scrie pe card cu Raspberry Pi Imager („Use custom”) și Pi-ul pornește direct cu hotspotul
  „Amper-Setup”, apoi ghidul de configurare. Imaginea e aceeași pentru toți; ce trebuie să fie unic (topicul de
  notificări, cheile, baza de date) se face la prima pornire. SSH e oprit, numele în rețea e „amper”.
- Hotspotul deblochează singur WiFi-ul la pornire (pe un card nou Raspberry Pi OS îl ține blocat).
- Parola uitată: pui pe card (partiția „bootfs”, din calculator) un fișier `resetare-parola.txt` și pornești Pi-ul;
  parola se șterge, primești notificare, iar aplicația cere una nouă — doar din rețeaua de acasă, nu prin adresa
  de oriunde.
- Paznic pe Pi: dacă Amper nu răspunde 5 minute, e repornit; dacă nici așa nu merge și a fost actualizat în ultima
  săptămână, Pi-ul revine singur la versiunea anterioară (cu datele) și te anunță.
- În loc de ecran negru, aplicația scrie „Amper nu răspunde” și ce se întâmplă.
- Revenire de pe card: fișierul `revenire.txt` pus pe partiția „bootfs” → la pornire, versiunea anterioară.
- Actualizări urgente: o versiune marcată „urgentă” se instalează singură pe toate Pi-urile (în câteva ore), cu
  aceleași verificări și revenire automată. Pi-ul caută versiuni noi la 6 ore (anunță tot o singură dată).
- Istoric: graficele apar imediat din ultima încărcare (ținută și pe telefon) și se actualizează în fundal.
- „Dispozitive conectate” arată doar dispozitivele care comunică acum; cele configurate dar tăcute sunt în meniul
  „Dispozitive inactive”.
- Rețeaua WiFi s-a mutat în Setări → Despre → Info: atingi rândul „WiFi” (sau „neconectat”) și se deschide
  schimbarea rețelei. Info nu mai arată nodurile tehnice „funnel-ingress-node”; aparatele tale legate la server au
  secțiunea lor.
- La „Panouri”, pe toate temele: un buton mic „i” arată tensiunea și curentul PV de acum (pe fiecare intrare, dacă
  invertorul are două), citite din invertor.
- Documentație nouă, simplă, pentru cei care primesc Amper (README): ce trebuie cumpărat, scrierea cardului,
  prima pornire, ce faci dacă nu apare „Amper-Setup”. Instalarea manuală a trecut în docs/instalare-avansata.md.

## 0.3.0-beta.7 — 2026-10-27
- Hotspotul de configurare arată adresa în nume: „Amper-Setup 10.42.0.1”; după ce Pi-ul s-a conectat la WiFi-ul
  ales, timp de 3 minute „Amper gata 192.168.x.y” — adresa de acasă se citește direct din lista de rețele.
- Instalările noi folosesc parola comună „amper-setup” pentru hotspot (cele existente își păstrează parola).
- Comutatoare ca pe iPhone (glisoare) în loc de bife: canalul beta, notificările pe acest telefon, automatizările
  (pornit/oprit), ghidul de configurare, confirmările.
- Reparat: după o actualizare, iPhone-ul putea folosi încă fișierele vechi ale aplicației (de ex. alertele își
  arătau încă detaliile). Acum pagina cere fișierele cu versiunea în adresă, iar telefonul verifică mereu dacă
  s-au schimbat.
- Același motiv făcea ca butonul „Descarcă și verifică” să nu reacționeze până la redeschiderea aplicației: pagina
  nouă cu codul vechi. Acum pagina și codul vin mereu împreună; butonul arată imediat „Pornesc descărcarea…”.
- Cale de rezervă fără aplicație (prin SSH): `sudo amper update --install` / `--rollback` / `--check`.
- Istoric mai rapid: peste 6 ore, graficele folosesc mediile la 5 minute (de ~12 ori mai puțin de citit de pe
  card), iar toate graficele vin într-o singură cerere; „Se încarcă…” până sosesc datele.
- Reparat: pe 7 și 30 de zile, cu puține zile de date, liniile nu se desenau deloc (erau rupte după fiecare punct).
- Setări → Despre → „Partajează Amper”: adresa de oriunde și cea de acasă, cu „Trimite” (WhatsApp, Mesaje…) și
  „Copiază”, ca s-o dai celor din casă.
- În aplicație, conexiunea pentru accesul de oriunde se numește „server” (ex. „Conectare la server”).
- Setări → „Dispozitive conectate” (în loc de „Module Daly”): invertorul și toate BMS-urile, grupate după tip și
  ordonate după adresă, cu legătura (Bluetooth, cablu, RS485), viteza, capacitatea și dacă comunică acum. Butonul
  „+ Adaugă dispozitiv” deschide ghidul direct la căutarea dispozitivelor.
- Setări reorganizate: meniul „Conectare” (Acces de oriunde, Partajează Amper, Rețeaua WiFi); „Ghid de configurare”
  în Despre, lângă Actualizări și Info.

## 0.3.0-beta.6 — 2026-10-27
- Setări: meniul nou „Despre” cuprinde Actualizări și Info.
- Acces de oriunde: în loc de pagină goală, „Verific starea Tailscale…” și un mesaj clar dacă Pi-ul nu răspunde;
  fiecare comandă Tailscale are o limită de 10 secunde.
- Prima pornire: după ce Pi-ul se conectează la WiFi-ul ales, „Amper-Setup” reapare 3 minute cu adresa Pi-ului
  din rețeaua de acasă (http://192.168.x.y:8080), ca telefonul s-o găsească.

## 0.3.0-beta.5 — 2026-10-27
- Alerte: doar textul scurt; detaliile (ce era în paranteză) apar când atingi alerta.
- „Alertele mele” s-au mutat în Setări → Automatizări („+ Adaugă automatizare”).

## 0.3.0-beta.4 — 2026-10-27
- Actualizare în doi pași: „Descarcă și verifică”, cu bară de progres și procente pentru descărcare și verificare,
  apoi butonul „Instalează acum”. Arhiva descărcată se verifică din nou la instalare.
- În timpul instalării apare un ecran cu un cerc care se umple pas cu pas; când versiunea nouă răspunde,
  aplicația se reîncarcă singură.
- Reparat: după actualizare, aplicația putea rămâne cu ecranul negru (pagina de eroare a Tailscale din timpul
  repornirii era afișată și ținută minte). Acum se folosește ultima versiune bună până răspunde Pi-ul.
- Acces de oriunde fără Tailscale pe telefon (Setări → Acces de oriunde, și în ghidul de configurare):
  „Conectează-te la Tailscale” (logare cu Google, contul tău) și „Pornește accesul de oriunde” (Tailscale Funnel);
  adresa https merge apoi pe orice telefon. Pornirea/oprirea cere parola și trimite notificare. Cererile venite
  prin Funnel cer întotdeauna parola.

## 0.3.0-beta.3 — 2026-10-27
- Sigla Amper (bateria cu fulger) sus, înaintea numelui.
- Notificările pe telefon arată doar textul principal; atingerea lor deschide Alerte, unde apar și detaliile
  (ce era în paranteză).
- Alertele nu mai apar ca benzi pe ecranul principal, doar la Alerte (cifra roșie de pe buton).
- Bara de jos: o capsulă mai mică, cu iconițe colorate; butonul activ se colorează și își arată numele. La fel pe
  toate temele.

## 0.3.0-beta.2 — 2026-10-27
- Modulele Daly prin Bluetooth: prima căutare se face imediat și când Amper pornește în primele 30 de secunde
  după alimentarea Pi-ului (înainte se amâna).

## 0.3.0-beta.1 — 2026-10-27
- Ghid de configurare la prima pornire: numele instalației, parola aplicației, căutarea dispozitivelor (cablu USB
  și Daly prin Bluetooth), capacitățile modulelor, notificările pe telefon. Se poate relua din Setări.
- Securitate: după 5 parole greșite de la aceeași adresă, încercările sunt încetinite și primești notificare;
  notificare „Dispozitiv nou conectat” la fiecare telefon sau calculator nou; Setări → Securitate arată
  dispozitivele și ultimele încercări de logare.
- Schimbarea setărilor bateriilor, ale invertorului, a rețelei WiFi și actualizarea cer parola din nou (ținută
  minte 5 minute) — și de pe ecranul HDMI.
- Parola se poate schimba din aplicație; se păstrează criptată (scrypt), iar schimbarea deloghează celelalte
  dispozitive.
- Setări → Actualizări: „Primește versiunile de test (beta)”.

## 0.2.0 — 2026-10-27
- Actualizări din aplicație: Setări → Actualizări arată versiunea instalată, caută versiuni noi pe GitHub
  (singur, o dată pe săptămână, sau la cerere) și le instalează cu un buton.
- Fiecare versiune e semnată digital; Pi-ul refuză orice arhivă nesemnată sau modificată.
- Înainte de fiecare actualizare se face o copie a datelor (istoric, alerte, config). Dacă versiunea nouă nu
  pornește, Pi-ul revine singur la cea veche, cu datele de dinainte.
- Buton „Revino la versiunea anterioară”.
- Copia în Google Drive devine opțională (pornește doar dacă e configurată).

## 0.1.0 — 2026-10-26
- Prima versiune: monitorizare Daly (cablu și Bluetooth), Seplos V2, Growatt SPF; alerte, notificări în aplicație,
  ntfy, hotspot „Amper-Setup”, ecran HDMI.
