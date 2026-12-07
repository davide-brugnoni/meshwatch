# MeshWatch

[![Test](https://github.com/davide-brugnoni/meshwatch/actions/workflows/test.yml/badge.svg)](https://github.com/davide-brugnoni/meshwatch/actions/workflows/test.yml)
![Versione](https://img.shields.io/badge/versione-1.2.0-blue)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
[![Licenza MIT](https://img.shields.io/badge/licenza-MIT-green)](LICENSE)

Dashboard self-hosted per reti **MeshCore**: segue la posizione GPS di uno o più dispositivi (per esempio un SenseCAP T1000-E), monitora ripetitori e gateway, raccoglie le **statistiche di tutta la rete**, offre una **chat** dalla radio del gateway, ne **aggiorna il firmware**, fa i **backup** di configurazione e dati e, se vuoi, pubblica le statistiche su una **dashboard pubblica**. Si gestisce da una pagina web in rete locale o da un **bot Telegram** quando si è fuori casa.

Gira su un Raspberry Pi con una radio MeshCore in modalità *Companion USB* (Heltec, RAK, LilyGO, XIAO, …) collegata via USB, oppure col firmware *Companion WiFi* in rete.

*In breve: dashboard per reti MeshCore da ospitare in casa, con tracciamento GPS dei dispositivi tramite richieste di telemetria, monitoraggio dei ripetitori con terminale remoto, statistiche della rete (nodi nuovi e spariti, disponibilità, batteria, collegamenti), chat, aggiornamento del firmware del gateway, backup e ripristino dalla pagina, dashboard pubblica delle sole statistiche, pagina web in rete locale e bot Telegram. Gira su un Raspberry Pi con una radio companion collegata via USB.*

![Mappa](docs/screenshots/mappa.png)

## Indice

- [Cosa fa](#cosa-fa)
- [Novità](#novità)
- [Come funziona](#come-funziona)
- [Avvio rapido](#avvio-rapido)
- [Installazione](#installazione)
- [Configurazione](#configurazione)
- [Usare la pagina](#usare-la-pagina)
- [Bot Telegram](#bot-telegram)
- [Chat](#chat)
- [Sensori](#sensori)
- [Mappa della rete e rubrica](#mappa-della-rete-e-rubrica)
- [Statistiche della rete](#statistiche-della-rete)
- [Ripetitori solari e meteo](#ripetitori-solari-e-meteo)
- [Dashboard pubblica](#dashboard-pubblica)
- [Percorso dei pacchetti](#percorso-dei-pacchetti)
- [Mappa della copertura](#mappa-della-copertura)
- [Mappe e cache delle tessere](#mappe)
- [Tempo reale](#tempo-reale)
- [Manutenzione e backup](#manutenzione-e-backup)
- [Aggiornamenti](#aggiornamenti)
- [Firmware MeshCore](#firmware-meshcore)
- [Affidabilità: watchdog, radio, WiFi](#affidabilità-watchdog-radio-wifi)
- [Accesso da Internet](#accesso-da-internet)
- [Sicurezza](#sicurezza)
- [Dove stanno i file](#dove-stanno-i-file)
- [Comandi utili](#comandi-utili)
- [Risoluzione dei problemi](#risoluzione-dei-problemi)
- [Limiti](#limiti)
- [API](#api)
- [Database](#database)
- [Struttura del codice](#struttura-del-codice)
- [Sviluppo e test](#sviluppo-e-test)
- [Licenza](#licenza)
- [Contatti](#contatti)

## Cosa fa

- **Tracciamento GPS**: a intervalli regolari chiede la telemetria ai dispositivi scelti e salva la traccia. Più dispositivi, ognuno con il suo colore, intervallo, fascia oraria e soglie di avviso.
- **Cambio di ripetitore**: quando il dispositivo passa da un ripetitore all'altro il percorso salvato non vale più: la richiesta passa in flood (subito, se si sta spostando o la richiesta prima è andata a vuoto) e una risposta che arriva in ritardo viene accettata comunque.
- **Meno posizioni perse**: se una richiesta va a vuoto si riprova dopo 2, poi 5, poi 10 minuti invece di aspettare l'intervallo intero; se il dispositivo manda un advert mentre non rispondeva (è appena tornato in copertura) gli si chiede la posizione entro pochi secondi. Se il percorso salvato fallisce più spesso di quanto funzioni si parte direttamente in flood. L'attesa prima di ritrasmettere si adatta ai tempi di risposta misurati, e gli intervalli hanno una piccola variazione casuale per non trasmettere sempre insieme ad altro traffico periodico.
- **Posizioni dagli advert**: se il dispositivo condivide la posizione negli advert (GPS), ogni advert con una posizione nuova e recente viene salvato nella traccia senza usare la radio del gateway. Una posizione che negli advert non cambia mai (impostata a mano) viene ignorata. Va attivato sul dispositivo: firmware *sensor* con `gps advert share` (e un `advert.interval` adatto), companion con GPS acceso e condivisione della posizione negli advert. Con l'ora del dispositivo sbagliata di oltre 15 minuti la posizione dell'advert non viene usata.
- **Intervallo adattivo**: facoltativo, per dispositivo. Se tra due posizioni si è spostato più di 150 m viene interrogato più spesso; quando si ferma torna all'intervallo normale.
- **Pulizia tracce**: dal cestino sulla mappa (tutti i dispositivi) o da "Cancella traccia" (uno solo) si eliminano tutte le posizioni salvate, compresa l'ultima: sulla mappa non resta nulla. Solo admin.
- **Sensori**: tutti i valori della telemetria (temperatura, umidità, pressione, luce, tensione, …) salvati a ogni risposta, anche senza fix GPS, con grafico per sensore e **soglie di avviso** su Telegram.
- **Percorso dei pacchetti**: per ogni risposta i ripetitori attraversati (*via Rip-Monte → Rip-Valle*), disegnati sulla mappa dal gateway al dispositivo; percorso anche per ogni contatto della rubrica.
- **Mappa della copertura**: celle colorate dove il dispositivo risponde e dove no, con salti medi: mostra dove manca un ripetitore.
- **Ripetitori**: login e statistiche periodiche con tutti i dati della risposta di stato: batteria, uptime, rumore, SNR, RSSI, pacchetti ricevuti e inviati (flood e diretti), duplicati scartati, airtime TX/RX, coda di trasmissione, coda piena ed errori di ricezione (firmware 1.12+). Grafici di batteria, rumore, SNR, RSSI e del traffico: pacchetti ricevuti, inviati, inviati in flood, duplicati ed errori all'ora, airtime TX/RX in % del tempo. Dopo un riavvio del ripetitore i contatori ripartono da zero e quel tratto viene saltato.
- **Statistiche del gateway**: le stesse statistiche della radio collegata al Raspberry (senza i duplicati, che il companion non conta) salvate a ogni giro dei ripetitori, con i grafici in Gestione → Rete.
- **Chat**: messaggi privati e canali (Public e canali privati) direttamente dalla Heltec collegata al Raspberry, dalla pagina, senza accendere un altro dispositivo. Conferma di consegna, nuovi tentativi automatici, messaggi salvati anche a pagina chiusa.
- **Mappa della rete**: in alto sulla mappa si sceglie **Dispositivi** (tracce, percorsi, copertura) oppure **Rete**, così le due cose non si sovrappongono; la prima volta parte dalla **Rete**. La rete parte con i soli **nodi** che annunciano la posizione; i collegamenti si accendono a richiesta dai pulsanti **Vicini**, **Traffico** e **Percorsi** (col numero di linee di ciascuno; sul telefono stanno in basso, a portata di pollice). Sono: i collegamenti tra ripetitori vicini colorati per SNR, i tratti radio letti nei pacchetti ricevuti (chi ha ritrasmesso a chi), i nodi sentiti direttamente e i percorsi della rubrica dal gateway a ogni nodo. Compaiono anche i nodi non in rubrica, dallo storico degli advert.
- **Statistiche della rete** (scheda *Statistiche*): storico di tutti i nodi sentiti (prima e ultima volta, advert, salti, SNR, RSSI) con **nodi nuovi e spariti** e classifiche; andamento della rete (nodi attivi al giorno, pacchetti all'ora, mappa di calore giorno × ora, tipi di pacchetto); **disponibilità dei ripetitori** su 24 ore, 7 e 30 giorni con calendario; **previsione della batteria** (anche con pannello solare); **confronto tra ripetitori**; **qualità dei collegamenti** nel tempo; **occupazione del canale** e limite di trasmissione; **distanze** dei collegamenti; **dettaglio di ogni nodo**; esportazione in **CSV**. Avvisi Telegram facoltativi per i nodi nuovi e per quelli che non si sentono più, e **riepilogo settimanale** della rete.
- **Rubrica del gateway**: contatti della Heltec con salti, posizione e ultimo advert; preferiti, azzera percorso, rimuovi, aggiunta manuale dei nuovi nodi e **aggiunta automatica** per tipo (es. solo i ripetitori), con la rubrica piena e per numero di salti. **Pulizia della rubrica**, a mano o ogni notte: toglie i contatti non sentiti da N giorni e non tocca mai i preferiti né quelli usati da MeshWatch.
- **Salute dei ripetitori**: un voto da 0 a 100 per ripetitore (risposte, batteria, segnale dai vicini, rumore, errori, riavvii) con i problemi spiegati, nella scheda Statistiche e in `/rete`.
- **Punti critici della rete**: i ripetitori che, se cadono, lasciano altri nodi senza strada verso il gateway, con l'elenco dei nodi che resterebbero isolati e quanti percorsi passano da lì.
- **Ripetitori solari e meteo**: per i ripetitori a pannello solare MeshWatch impara quanto si ricarica la batteria per ogni kWh/m² di sole e, con l'irraggiamento previsto da **Open-Meteo**, stima la tensione dei prossimi 7 giorni; avviso su Telegram se scenderà sotto la soglia.
- **Mappe a scelta**: OpenStreetMap, CyclOSM, OpenTopoMap, satellite Esri (con o senza nomi). La scelta resta salvata nel browser.
- **Cache delle mappe**: il Raspberry conserva le tessere già viste, così le zone abituali si aprono subito e restano visibili anche senza Internet. Spazio massimo e pulizia dalla Gestione.
- **Firmware MeshCore**: aggiornamento del firmware della radio gateway (ESP32 e nRF52) dalla pagina o da Telegram, con controllo del file e senza perdere nome, chiavi, rubrica e canali; versione di ogni ripetitore e avviso quando ne esce una più recente, con **controllo automatico** nel giorno e all'ora che scegli (di base la domenica alle 9).
- **Terminale**: comandi CLI ai ripetitori dalla pagina o da Telegram, con conferma per i comandi che modificano o riavviano e registro di tutti i comandi inviati.
- **Gateway**: stato e configurazione della radio collegata (nome, potenza, posizione, parametri radio), advert, riavvio.
- **Sistema**: temperatura, memoria, disco, **avviso di tensione bassa**, riavvio e spegnimento del Raspberry. Se la pagina si blocca il programma si riavvia da solo; il WiFi resta sempre sveglio e si spegne da solo quando è collegato il cavo di rete.
- **Radio**: se la radio si scollega arriva un avviso su Telegram e dopo 3 minuti il programma la ricollega da solo, ritrovando la porta USB anche se è cambiata.
- **Manutenzione e backup**: pulizia automatica dei dati più vecchi di N giorni (default 180); backup divisi in **configurazione** (dispositivi, ripetitori, utenti, avvisi e `config.yaml`, pochi kB) e **dati** (tutto lo storico), oppure completo, scaricabili dalla pagina o inviati ogni settimana su Telegram, facoltativamente protetti da password; **ripristino dalla pagina** con verifica preventiva e annullamento.
- **Registro attività**: login, tentativi falliti e ogni azione di gestione, dalla pagina e da Telegram.
- **Telegram**: posizione con pin e link Google Maps, ultima posizione, traccia, **posizione in diretta**, **mappa come immagine** con la traccia, **grafici come immagine** (`/grafico`: ripetitori, gateway, dispositivi, rete), avvisi con il grafico delle ultime 48 ore, statistiche, **statistiche della rete** (`/rete`), stato del Raspberry, **riepilogo giornaliero** automatico e **settimanale della rete**, aggiornamento del programma e del firmware, avvisi (dispositivo che non risponde, batteria bassa, soglie dei sensori, ripetitore muto, radio scollegata, nodi nuovi e spariti, nuova versione del programma o del firmware). Funziona anche nei gruppi, con gli stessi permessi della pagina.
- **Avvisi batteria bassa** (Gestione → Dispositivi → Avvisi batteria bassa): ogni quanto ripeterli finché la batteria resta bassa (o una volta sola) e una fascia oraria di silenzio (es. 22:00-07:00). Vale per i dispositivi seguiti e per i ripetitori.
- **Tempo reale**: posizioni, ripetitori, stato della radio e messaggi compaiono sulla pagina appena arrivano, senza ricaricare.
- **Da telefono**: pagina pensata anche per lo smartphone (barra in basso Mappa · Nodi · Chat · Statistiche · Gestione).
- **Aggiornamento dalla pagina**: scarica l'ultima versione da GitHub e riavvia, senza togliere la SD; se la nuova versione non parte torna da sola alla precedente. Quando ne esce una nuova arriva un avviso.
- **Dashboard pubblica**: invio facoltativo delle sole statistiche della rete a un sito esterno, con le sezioni da pubblicare e le posizioni dei ripetitori approssimate. Si configura tutto dalla pagina. Le posizioni dei dispositivi seguiti, la chat e i dati personali non partono mai.
- **Accesso**: la mappa è libera in casa (sola lettura), la Gestione chiede sempre la password admin. Ruoli *admin* (gestisce tutto) e *viewer* (vede, chiede la posizione e usa la chat). Predisposto per l'accesso da Internet tramite Cloudflare Tunnel.
- **Funziona senza Internet**: pagina, radio, tracciamento e mappe già viste restano disponibili anche se la connessione di casa cade; il bot Telegram si ricollega da solo quando torna.

| Gestione | Sistema e gateway |
|---|---|
| ![Gestione](docs/screenshots/gestione.png) | ![Sistema](docs/screenshots/sistema-gateway.png) |

## Novità

Le ultime funzionalità aggiunte (si installano con l'[aggiornamento dalla pagina](#aggiornamenti) o da Telegram con `/aggiornamento`):

- **Dettaglio di ogni nodo**: un clic sul nome di un nodo nella scheda Statistiche apre il suo dettaglio: segnale (SNR e RSSI) nel tempo, advert al giorno, ore del giorno in cui si sente, salti fino al gateway, silenzio più lungo, chi lo ritrasmette, vicini e percorso dalla rubrica, con gli advert scaricabili in CSV.
- **Distanze in km**: distanza dal gateway nella tabella dei nodi, classifica dei nodi più lontani e riquadro **Distanze** con i collegamenti radio più lunghi e il grafico distanza/segnale, per trovare i tratti deboli rispetto alla loro lunghezza.
- **Occupazione del canale**: quanto è affollata la frequenza (ricezione + trasmissione del gateway) ora per ora, e per ogni radio la trasmissione nell'ora peggiore rispetto al **limite di legge** della banda (10% a 869,4–869,65 MHz, 1% nel resto della 868 MHz), con avviso in *Da controllare*; duplicati scartati dai ripetitori in tutta la rete.
- **Esportazione CSV** (si apre con Excel): nodi, disponibilità giorno per giorno, confronto tra ripetitori, occupazione del canale, distanze e advert di un nodo.
- **Periodo unico** in alto nelle Statistiche (7, 30 o 90 giorni), ricordato dal browser: andamento, tabella dei nodi, confronto tra ripetitori, canale e distanze seguono la stessa scelta. Nodi attivi al giorno divisi in **ripetitori, altri nodi e nuovi**; legenda della mappa di calore con i valori.
- **Riepilogo settimanale della rete** su Telegram: gli ultimi 7 giorni confrontati coi 7 prima (nodi, advert, pacchetti, canale, limite di trasmissione, ripetitori, collegamenti peggiorati, collegamento più lungo) con il grafico della rete, nel giorno e all'ora scelti in **Gestione → Telegram**, o quando serve con `/settimana`.
- **Pagina più chiara**: schede dei dispositivi compatte con lo stato a colpo d'occhio (in regola, in ritardo, non risponde, in pausa, fuori orario) e le azioni meno usate nel menu **⋯**; clic su un punto della traccia per ora, batteria, quota, percorso, distanza e velocità; **riproduzione della traccia**; legenda unica della mappa; **periodo personalizzato** (dal … al …, fino a 31 giorni) oltre ai periodi da poche ore a 30 giorni.
- **Statistiche con tendenza**: ogni numero in alto mostra la differenza col periodo prima e un piccolo andamento, e porta alla tabella o al grafico che lo spiega; con il tempo reale attivo si vede "aggiornato X fa" al posto del pulsante.
- **Conferme e Annulla**: finestre di conferma al posto di quelle del browser, pulsanti che mostrano l'attesa (es. *In attesa della radio…*), **Annulla** dopo pausa e cancellazione delle tracce, errori che restano finché non si chiudono, pagine vuote che spiegano cosa fare. Si usa bene anche da tastiera e con i lettori di schermo.
- **Grafici su Telegram**: `/grafico` o il pulsante **📈 Grafici** mandano come immagine batteria, rumore, RSSI, SNR e traffico di un ripetitore, il gateway, batteria, richieste e sensori di un dispositivo, oppure nodi, pacchetti e advert della rete, per 24 ore, 7 o 30 giorni. Vedi [Grafici su Telegram](#grafici-su-telegram).
- **Avvisi con il grafico**: batteria bassa, ripetitore che non risponde, sensore fuori soglia e previsione solare arrivano con il grafico delle ultime 48 ore (si spegne in **Gestione → Telegram → Grafici negli avvisi**).
- **Ripetitori solari e meteo**: previsione della batteria dei prossimi 7 giorni con l'irraggiamento di Open-Meteo, avviso se scenderà sotto la soglia. Vedi [Ripetitori solari e meteo](#ripetitori-solari-e-meteo).
- **Salute dei ripetitori** e **punti critici della rete** nella scheda Statistiche e in `/rete`. Vedi [Statistiche della rete](#statistiche-della-rete).
- **Pulizia della rubrica** in **Gestione → Rete → Rubrica del gateway**: a mano o ogni notte, toglie i contatti non sentiti da N giorni; i preferiti restano sempre.

- **Dashboard pubblica**: solo le statistiche della rete, inviate a un sito esterno (per esempio Cloudflare Pages), senza dati personali e senza aprire porte. Si configura tutto da **Gestione → Dashboard**. Vedi [Dashboard pubblica](#dashboard-pubblica).
- **Scheda Statistiche**: storico di tutti i nodi sentiti con nodi nuovi e spariti, andamento della rete, mappa di calore del traffico, disponibilità dei ripetitori, previsione della batteria, confronto e qualità dei collegamenti. Vedi [Statistiche della rete](#statistiche-della-rete).
- **`/rete` e pulsante 📶 Rete** su Telegram: il riassunto delle statistiche della rete anche fuori casa, con disponibilità e batteria dei ripetitori ben distinte (es. *risponde 100% · 🔋 4.12 V*) e dati subito disponibili anche appena dopo un riavvio; avvisi facoltativi per i nodi nuovi e per quelli che non si sentono più (**Gestione → Telegram → Avvisi nodi**).
- **Firmware MeshCore**: aggiornamento del gateway da **Gestione → Rete → Firmware MeshCore** o con `/firmware`, versioni dei ripetitori e avvisi. Il **controllo automatico** delle nuove versioni si imposta dalla pagina, separato per gateway e ripetitori (interruttore, giorno e ora; di base la domenica alle 9). Vedi [Firmware MeshCore](#firmware-meshcore).
- **Statistiche complete di ripetitori e gateway**: traffico, duplicati, airtime, coda ed errori, con grafici; quelle del gateway in **Gestione → Rete**.
- **Pulsanti sotto avvisi e risposte** su Telegram: riprova, ultima posizione, pausa, interroga il ripetitore, installa la nuova versione, altri periodi per mappa e statistiche, ⏹ Basta per la posizione in diretta, senza scrivere i comandi. Vedi [Pulsanti sotto i messaggi](#pulsanti-sotto-i-messaggi).
- **Bot Telegram più affidabile**: avvisi in parallelo a tutte le chat con nuovi tentativi, permessi come sulla pagina (*viewer* e *admin*), supporto dei gruppi con `admin_user_ids`, posizione in diretta che riprende dopo un riavvio.
- **Meno posizioni perse e posizioni dagli advert**: dopo una richiesta a vuoto si riprova dopo 2, 5 e 10 minuti, l'advert di un dispositivo che non rispondeva fa partire subito una richiesta, i percorsi che falliscono spesso partono in flood e le posizioni GPS negli advert finiscono nella traccia senza usare la radio. Vedi [Cosa fa](#cosa-fa).
- **Posizione più affidabile in movimento**: flood subito quando il dispositivo cambia ripetitore e risposte in ritardo accettate.
- **Aggiornamento del programma anche da Telegram** (`/aggiornamento`), con conferma ed esito in chat.
- **Backup divisi in configurazione e dati**: la configurazione (dispositivi, ripetitori, utenti, avvisi e `config.yaml`) sta in pochi kB e si ripristina senza toccare lo storico, anche su un Raspberry nuovo; i dati sono il database completo. Su Telegram, con **`/backup`**, si riceve subito quello che serve e si sceglie quale arriva ogni settimana. Vedi [Manutenzione e backup](#manutenzione-e-backup).

## Come funziona

```
Dispositivo GPS ─LoRa─ ripetitori ─LoRa─ Heltec (Companion USB) ─USB─ Raspberry Pi ─┬─ pagina web (rete di casa)
                                                                                  └─ bot Telegram (ovunque)
```

MeshWatch usa la [libreria Python ufficiale `meshcore`](https://pypi.org/project/meshcore/). La posizione si ottiene con richieste di **telemetria**: il dispositivo da seguire deve permettere al gateway di leggerla (nell'app MeshCore: gateway tra i *preferiti*, telemetria posizione "solo preferiti").

Il programma è un unico processo Python (asyncio) che fa girare insieme:

| Parte | Cosa fa |
|---|---|
| radio (`mesh.py`) | collegamento alla radio, coda delle richieste (una alla volta, la chat ha la precedenza), attese adattate ai tempi di risposta di ogni nodo, advert e pacchetti sentiti |
| ciclo dei dispositivi (`core.py`) | richiesta di telemetria a ogni dispositivo secondo intervallo e fascia oraria (con nuovi tentativi ravvicinati dopo una richiesta a vuoto), posizioni dagli advert, avvisi |
| ciclo dei ripetitori (`core.py`) | login e statistiche ogni `repeater_interval_min` minuti, vicini ogni 6 ore, versione del firmware una volta al giorno |
| statistiche della rete (`netstats.py`) | storico dei nodi dagli advert, pacchetti sentiti dalla radio, disponibilità, batteria, collegamenti, avvisi nodi |
| firmware (`firmware.py`) | controllo delle release di MeshCore nel giorno e all'ora scelti (di base la domenica alle 9), aggiornamento del gateway |
| pagina e API (`web/`) | FastAPI + uvicorn, porta 8080, eventi in tempo reale (SSE) |
| bot (`bot/`) | python-telegram-bot in polling: non serve aprire porte |
| manutenzione (`maintenance.py`) | pulizia giornaliera, backup settimanale |
| watchdog (`watchdog.py`) | segnale a systemd finché la pagina risponde |

Tutti i dati stanno in un file SQLite (`meshwatch.db`); le tessere delle mappe in un secondo file (`tiles.db`).

## Avvio rapido

1. Radio MeshCore con firmware **Companion USB** collegata al Raspberry.
2. Installa con il [kit SD](#metodo-1--sd-pronta-con-dietpi-consigliato-da-windows) (da Windows, senza terminale) o con [`install.sh`](#metodo-2--su-un-raspberry-pi-os-esistente).
3. Apri `http://meshwatch.local:8080` (oppure `http://IP-del-raspberry:8080`).
4. **Gestione** → imposta la password admin → **Dispositivi** → aggiungi il dispositivo da seguire con il nome del contatto MeshCore.
5. Facoltativo: token del bot Telegram nel config (vedi [Bot Telegram](#bot-telegram)).

## Installazione

### Requisiti

- Raspberry Pi 2/3/4/5 (o qualsiasi Linux con Python 3.11+) e microSD da 8 GB o più
- radio MeshCore con firmware **Companion USB**: qualsiasi scheda supportata da MeshCore (Heltec V3/V4, RAK4631/WisMesh, LilyGO T-Beam/T-Echo/T-Deck, Seeed XIAO, Station G2, …). In alternativa firmware **Companion WiFi** con `connection: wifi` e `wifi_host` nel config
- alimentatore adeguato (5,1 V 2,5 A per il Pi 3): con tensione bassa la rete e la USB diventano instabili
- Internet al primo avvio (installazione dei pacchetti); dopo serve solo per Telegram, aggiornamenti e mappe non ancora viste

Librerie Python ([`requirements.txt`](requirements.txt)): `meshcore`, `python-telegram-bot`, `fastapi`, `uvicorn`, `PyYAML`, `httpx`, `Pillow` (mappa come immagine), `pyzipper` (backup con password).

### Metodo 1 — SD pronta con DietPi (consigliato, da Windows)

Nella cartella [`sd-kit/`](sd-kit/) c'è tutto per creare una scheda che si installa da sola al primo avvio. Istruzioni passo passo in [`sd-kit/LEGGIMI.txt`](sd-kit/LEGGIMI.txt).

1. Scarica DietPi per Raspberry Pi (ARMv8 64-bit per Pi 3/4/5, ARMv7 per Pi 2) e scrivilo sulla SD con balenaEtcher (o Raspberry Pi Imager *senza* personalizzazione del sistema operativo).
2. Doppio clic su `sd-kit/PREPARA-SD.bat`: chiede nome del Raspberry in rete, password e WiFi, copia MeshWatch sulla SD e apre `meshwatch-config.yaml` nel Blocco note.
3. Inserisci la SD nel Raspberry con la radio collegata e accendi: in 10–15 minuti (20–30 su Pi 2/3) è pronto su `http://meshwatch.local:8080`.
4. Apri **Gestione**: la prima volta chiede di impostare la password admin.

Cosa fa il primo avvio ([`sd-kit/Automation_Custom_Script.sh`](sd-kit/Automation_Custom_Script.sh)):

- installa Python, avahi (per `meshwatch.local`), `iw` e i font DejaVu;
- crea l'utente di servizio `meshwatch-svc` (senza login, nel gruppo `dialout`) e l'utente SSH `meshwatch` con la password scelta; root e `dietpi` non possono più entrare via SSH;
- copia il programma in `/opt/meshwatch`, crea il venv e installa le librerie;
- configura il servizio con [`tools/configura-servizio.sh`](tools/configura-servizio.sh): a ogni avvio il config viene ricopiato dalla SD in `/var/lib/meshwatch/config.yaml`.

Se qualcosa va storto al primo avvio, sulla SD (vista da Windows) c'è `meshwatch-install.log`.

Accesso SSH con l'utente `meshwatch` (PuTTY/WinSCP, host `meshwatch.local`). Per cambiare token Telegram o impostazioni generali: spegni, modifica `meshwatch-config.yaml` sulla SD dal PC, riaccendi. Per aggiornare: dalla pagina (vedi [Aggiornamenti](#aggiornamenti)); in alternativa SD nel PC e `sd-kit/AGGIORNA-SD.bat`. Config e dati restano.

Per fare più copie: quando una scheda funziona salvane l'immagine con Win32 Disk Imager e scrivila su altre SD (attenzione: contiene config, password e token).

### Metodo 2 — su un Raspberry Pi OS esistente

```bash
git clone https://github.com/davide-brugnoni/meshwatch.git
cd meshwatch
bash install.sh
nano config.yaml
sudo systemctl start meshwatch
```

[`install.sh`](install.sh) installa i pacchetti di sistema (`python3-venv`, `python3-pip`, `fonts-dejavu-core`), crea il venv in `./venv`, aggiunge il tuo utente al gruppo `dialout`, crea `config.yaml` dall'esempio, abilita riavvio/spegnimento dalla pagina, disattiva il risparmio energetico del WiFi e installa il servizio systemd `meshwatch` (eseguito con il tuo utente, nella cartella del clone). Si può rilanciare quando si vuole: config e dati non vengono toccati.

Dopo l'aggiunta al gruppo `dialout` serve un nuovo login (o un riavvio) perché valga anche fuori dal servizio.

### Metodo 3 — a mano (qualsiasi Linux, sviluppo)

```bash
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
cp config.example.yaml config.yaml && nano config.yaml
./venv/bin/python -m meshwatch -c config.yaml
```

## Configurazione

Copia `config.example.yaml` in `config.yaml` (con il kit SD il file è `meshwatch-config.yaml` sulla scheda). Le modifiche al file valgono dal riavvio successivo del servizio.

- `serial_port: auto` trova da solo la radio, qualunque sia la scheda: se ci sono più dispositivi USB li prova uno alla volta, cominciando da quelli con i chip delle radio più diffuse. Per fissarla: `ls /dev/serial/by-id/`.
- `telegram.token`: crealo con @BotFather. `allowed_chat_ids`: chi può usare il bot e riceve gli avvisi; `admin_chat_ids`: chi può anche gestire (terminale, pausa, intervallo, aggiornamento, …). Il tuo ID te lo dà il bot stesso scrivendogli `/start` (oppure @userinfobot).
- Le sezioni `tracker` e `repeaters` vengono importate solo al primo avvio: poi dispositivi, ripetitori e utenti si gestiscono dalla pagina (scheda **Gestione**).

### Tutte le opzioni

| Chiave | Default | Descrizione |
|---|---|---|
| `serial_port` | `auto` | porta della radio USB (`auto` o es. `/dev/serial/by-id/usb-…`) |
| `baudrate` | `115200` | velocità della porta seriale |
| `connection` | `usb` | `wifi` (o `tcp`) per una radio col firmware Companion WiFi |
| `wifi_host` | — | indirizzo IP della radio WiFi (obbligatorio con `connection: wifi`) |
| `wifi_port` | `5000` | porta TCP della radio WiFi |
| `tracker.name` | — | nome del contatto MeshCore da seguire (solo primo avvio) |
| `tracker.interval_min` | `30` | ogni quanti minuti chiedere la posizione (dalla pagina: 5–720) |
| `tracker.active_hours` | vuoto | fascia oraria di interrogazione, es. `"05:00-21:00"` (vuoto = sempre) |
| `tracker.offline_alert_min` | `90` | avviso se non risponde da più di X minuti |
| `tracker.low_battery_v` | `3.5` | soglia di batteria bassa in volt |
| `repeaters` | `[]` | elenco `name` + `password` dei ripetitori (solo primo avvio) |
| `repeater_interval_min` | `60` | ogni quanti minuti interrogare i ripetitori |
| `repeater_low_battery_v` | — | soglia di batteria bassa dei ripetitori in volt; usata anche per la previsione della batteria nella scheda Statistiche (3,4 V se manca) |
| `duty_cycle_pct` | — | limite di trasmissione in % del tempo per la scheda Statistiche → Occupazione del canale; se manca si ricava dalla frequenza della radio (10% a 869,4–869,65 MHz, 1% nel resto della 868 MHz); `0` = nessun limite |
| `telegram.token` | — | token di @BotFather; vuoto o di esempio = bot disattivato |
| `telegram.allowed_chat_ids` | `[]` | chat autorizzate a usare il bot e a ricevere gli avvisi |
| `telegram.admin_chat_ids` | `[]` | chat che possono gestire: terminale, pausa, intervallo, advert, aggiornamento del programma e del firmware, riepilogo automatico (vuoto = tutte le autorizzate). Una chat admin è anche autorizzata |
| `telegram.admin_user_ids` | `[]` | nei **gruppi**: utenti che possono gestire. Vale anche chi ha la propria chat privata in `admin_chat_ids` |
| `telegram.daily_report` | — | ora del riepilogo giornaliero, es. `"21:00"` (quello impostato dalla pagina ha la precedenza) |
| `web.mode` | `lan` | `lan` (solo in casa) o `public` (dietro Cloudflare Tunnel, login obbligatorio) |
| `web.host` | `0.0.0.0` | indirizzo di ascolto; in modalità `public` usa `127.0.0.1` |
| `web.port` | `8080` | porta della pagina |
| `web.public_map` | `true` in lan, `false` in public | mappa visibile senza login (sola lettura) |
| `web.users` | — | utenti da importare al primo avvio: `username`, `password_hash` (da `meshwatch hashpw`), `role` |
| `database` | `meshwatch.db` | percorso del database SQLite (relativo alla cartella di lavoro del servizio) |
| `publish.url` · `publish.token` | — | indirizzo `https://` e token della [dashboard pubblica](#dashboard-pubblica) (solo valori di partenza: poi da Gestione → Dashboard) |
| `publish.interval_min` | `15` | ogni quanti minuti inviare le statistiche (5–1440) |
| `publish.grid_m` | `500` | precisione della posizione dei ripetitori in metri: `0` (non pubblicata), `250`, `500`, `1000`, `2000`, `5000` |
| `publish.companions` | `false` | elencare anche i companion (nome e ultimo advert, mai la posizione) |
| `publish.title` | `Rete MeshCore` | titolo mostrato sulla dashboard |
| `update.repo` | `davide-brugnoni/meshwatch` | repository GitHub per l'aggiornamento dalla pagina |
| `update.branch` | `main` | ramo da cui aggiornare |
| `update.notify` | `true` | avviso su Telegram e pallino su Gestione quando esce una nuova versione |

Le altre impostazioni (pulizia dei dati, backup, password del backup, cache delle mappe, avvisi batteria, avvisi nodi, riepilogo, aggiunta manuale dei contatti, scheda del gateway, controllo automatico del firmware e dashboard pubblica) si cambiano dalla pagina e stanno nel database.

### Riga di comando

```bash
python -m meshwatch [run|hashpw] [-c CONFIG]
```

| Comando | Cosa fa |
|---|---|
| `run` (default) | avvia il programma con il config indicato (`-c`, default `config.yaml`) |
| `hashpw` | chiede una password due volte e stampa l'hash PBKDF2 da mettere in `web.users[].password_hash` |

`hashpw` serve solo per preparare un utente senza passare dalla pagina, per esempio per partire subito in modalità `public`:

```yaml
web:
  mode: public
  host: 127.0.0.1
  users:
    - username: admin
      password_hash: "pbkdf2$200000$..."   # output di: ./venv/bin/python -m meshwatch hashpw
      role: admin
```

## Usare la pagina

### Primo accesso e ruoli

- **Primo accesso**: finché non c'è un admin, la pagina mostra la mappa e aprendo **Gestione** chiede di creare la password admin (almeno 8 caratteri). Chi aggiorna da una versione precedente senza utenti trova la stessa richiesta. In modalità `public` il programma non parte senza utenti: crea prima l'admin in modalità `lan` (o con `web.users`).
- **Mappa libera**: `web.public_map` nel config. Di default è `true` in modalità `lan` e `false` in modalità `public`. Con `false` serve il login anche per la mappa.
- Altri utenti (admin o viewer) si creano da **Gestione → Accessi**. Le sessioni durano 30 giorni.

| | Mappa e stato | Chiedere la posizione | Chat, rete, percorsi, copertura, Statistiche | Gestione (firmware, terminale, aggiornamenti) |
|---|---|---|---|---|
| senza login (in casa) | sì | no | no | no |
| utente *viewer* | sì | sì | sì | no |
| utente *admin* | sì | sì | sì | sì |

### Le schede

| Scheda | Contenuto |
|---|---|
| **Mappa** | mappa con le tracce dei dispositivi (clic su un punto per i dettagli, ▶ per riprodurla), selettore **Dispositivi / Rete** (la prima volta la rete, poi resta la scelta fatta; la rete parte con i soli nodi, collegamenti e traffico dai pulsanti Vicini, Traffico e Percorsi), livelli Percorsi e Copertura per i dispositivi, legenda, scelta della mappa e del periodo, cestino delle tracce; accanto la colonna dei **nodi**: schede dei dispositivi (posizione, batteria, sensori, percorso, grafici), ripetitori con statistiche e, per gli admin, il terminale |
| **Chat** | conversazioni private e canali dalla radio del gateway (con login) |
| **Statistiche** | dashboard della rete: nodi, andamento, disponibilità, batteria, confronto e collegamenti dei ripetitori (con login) |
| **Gestione** | tutta la configurazione (solo admin) |

Su telefono la barra in basso ha Mappa · Nodi · Chat · Statistiche · Gestione.

### La scheda Gestione

È divisa in sezioni, scelte dalla barra in alto (resta in vista mentre si scorre; l'ultima sezione aperta resta ricordata):

| Sezione | Cosa contiene |
|---|---|
| **Dispositivi** | dispositivi tracciati (nome contatto, etichetta, colore, intervallo, intervallo in movimento, fascia oraria, avvisi, soglie dei sensori), avvisi batteria bassa |
| **Rete** | ripetitori, gateway (radio collegata al Raspberry, con statistiche e grafici del traffico), firmware MeshCore (con controllo automatico), rubrica del gateway |
| **Telegram** | riepilogo giornaliero (acceso/spento, ora di invio, *Invia ora*), avvisi nodi (nuovi e spariti), backup settimanale su Telegram, comandi del bot |
| **Dashboard** | dashboard pubblica: invio delle sole statistiche a un sito esterno (indirizzo, token, intervallo, titolo, posizione dei ripetitori, sezioni, *Invia ora*, anteprima dei dati) |
| **Sistema** | Raspberry, aggiornamento programma, manutenzione, backup (configurazione e dati), ripristino, cache delle mappe |
| **Accessi** | utenti della pagina, registro attività |

Le spiegazioni più lunghe sono chiuse sotto *Come funziona*. Su computer largo le schede stanno su due colonne.

### Terminale dei ripetitori

Dalla colonna dei nodi, riquadro **Terminale ripetitori** (solo admin) o da Telegram con `/terminale`: si sceglie un ripetitore configurato e si scrivono i comandi CLI di MeshCore (`ver`, `clock`, `get radio`, `neighbors`, …). I comandi che cambiano la configurazione o riavviano chiedono conferma. Ogni comando e la sua risposta finiscono nel registro del terminale (visibile per ripetitore) e nel registro attività.

### Riavvio e spegnimento dalla pagina

Il servizio gira senza privilegi. Il kit SD e `install.sh` abilitano da soli i due soli comandi necessari; su installazioni manuali o precedenti:

```bash
echo 'meshwatch-svc ALL=(root) NOPASSWD: /usr/bin/systemctl reboot, /usr/bin/systemctl poweroff' | sudo tee /etc/sudoers.d/meshwatch && sudo chmod 440 /etc/sudoers.d/meshwatch && sudo visudo -cf /etc/sudoers.d/meshwatch
```

(con `install.sh` l'utente del servizio è il tuo utente invece di `meshwatch-svc`: lo script lo configura da solo).

## Bot Telegram

### Configurazione

1. Su Telegram scrivi a **@BotFather** → `/newbot` → copia il token in `telegram.token`.
2. Riavvia MeshWatch e scrivi `/start` al bot: risponde con il tuo **chat ID**.
3. Mettilo in `telegram.allowed_chat_ids` (e in `admin_chat_ids` se deve poter gestire: terminale, pausa, intervallo, …) e riavvia.

Il bot funziona in *polling*: non serve aprire porte né esporre il Raspberry. Senza token valido il resto del programma funziona normalmente. I comandi arrivati mentre il servizio era fermo vengono eseguiti alla ripartenza, tranne quelli più vecchi di 3 minuti.

### Comandi

| Comando | Cosa fa |
|---|---|
| `/start` · `/aiuto` (o `/help`) | tastiera del bot (e chat ID se non autorizzato) · elenco dei comandi |
| `/posizione` | chiede subito la posizione (pin + link Google Maps) |
| `/dove` · `/ultima` · `/traccia` | ultima posizione ricevuta · punti delle ultime 12 ore |
| `/segui 2` · `/basta` | posizione **in diretta** di Telegram per 2 ore (massimo 8): il pin si sposta a ogni nuova posizione, anche dopo un riavvio o un aggiornamento · la ferma |
| `/stats` · `/stats 7` | km percorsi, ore in movimento, risposte, quota e batteria delle ultime 24 ore · degli ultimi 7 giorni |
| `/sensori` · `/percorso` | ultimi valori dei sensori · ripetitori attraversati dall'ultima risposta |
| `/mappa` · `/mappa 7` | **immagine della mappa** con la traccia delle ultime 24 ore · degli ultimi 7 giorni, l'ultima posizione, gateway e ripetitori della zona |
| `/nodi` · `/aggiorna` | stato di dispositivi e ripetitori · interroga subito i ripetitori (solo chat admin) |
| `/rete` | statistiche della rete: salute dei ripetitori (voto su 100 e cosa non va), nodi attivi, nuovi e spariti, più attivi, disponibilità e batteria dei ripetitori (es. *risponde 100% · 🔋 4.12 V*, con previsione e, per i solari, il sole previsto), punti critici, collegamenti peggiorati |
| `/grafico` · `/grafico Rip-Monte 7` | **grafici come immagine**: senza nome pulsanti per scegliere ripetitore, gateway, dispositivo o rete; con il nome (anche solo l'inizio) e i giorni il grafico subito |
| `/sistema` | Raspberry (temperatura, memoria, disco, tensione bassa), radio, database, ultimo backup |
| `/riepilogo` | riepilogo della giornata con la mappa; `/riepilogo 21:00` ogni giorno a quell'ora, `/riepilogo no` lo spegne |
| `/settimana` | la settimana della rete confrontata con quella prima, con il grafico (automatico nel giorno scelto in Gestione → Telegram) |
| `/intervallo 30` · `/pausa` · `/riprendi` | gestione del tracciamento (solo chat admin) |
| `/advert` | il gateway si annuncia sulla mesh (solo chat admin) |
| `/preferiti` | preferiti del gateway: un pulsante per contatto (★ preferito, ☆ no), un tocco lo mette o lo toglie; prima i preferiti, poi i contatti sentiti di recente, 8 per pagina; `/preferiti nome` cerca nella rubrica (solo chat admin) |
| `/firmware` | versione del firmware del gateway e dei ripetitori; pulsante per aggiornare il gateway, con conferma (solo chat admin) |
| `/backup` | pulsanti ⚙️ Configurazione · 🗄️ Dati · 📦 Completo per ricevere subito il backup in questa chat, e scelta del backup automatico settimanale; anche `/backup config` o `/backup dati` (solo chat admin) |
| `/aggiornamento` · `/versione` | versione installata e, se ne è uscita una nuova, pulsante **Aggiorna ora** con conferma (solo chat admin) |
| `/terminale` · `/fine` | comandi CLI a un ripetitore (solo chat admin) · chiude il terminale |

La tastiera del bot ha i pulsanti 📍 Posizione ora, 🕓 Ultima posizione, 🗺 Mappa, 👣 Segui 2 ore, 📊 Statistiche, 📈 Grafici, 📝 Riepilogo, 📡 Nodi, 📶 Rete e 🖥 Sistema. Dopo un aggiornamento che la cambia il bot la rimanda da solo una volta; altrimenti basta /start.

Con più dispositivi si scrive il nome dopo il comando, anche solo l'inizio e senza badare alle maiuscole: `/dove escursionista`, `/stats 7 esc`, `/intervallo 15 ciclista`, `/segui 3 esc`. Senza nome il bot chiede quale con dei pulsanti. Scrivendo `/` Telegram mostra l'elenco dei comandi.

### Chi può fare cosa

Come sulla pagina: tutte le chat autorizzate vedono (posizione, mappa, statistiche, sensori, nodi, rete, sistema, riepilogo, versioni del firmware) e possono chiedere la posizione adesso o seguirla in diretta, come un *viewer*. Le azioni che cambiano qualcosa (pausa, riprendi, intervallo, interroga i ripetitori, advert, terminale, aggiornamento del programma e del firmware, orario del riepilogo) sono solo per le chat in `admin_chat_ids`; da una chat non admin il bot risponde *Solo le chat admin possono farlo*.

In un **gruppo** la chat è di tutti i membri: se il gruppo è tra le chat admin, per gestire conta anche chi scrive o preme il pulsante. Deve essere in `admin_user_ids` oppure avere la propria chat privata in `admin_chat_ids`; gli altri membri vedono soltanto. Il tuo ID utente è quello che il bot ti risponde con `/start` in chat privata.

Due richieste di posizione allo stesso dispositivo nello stesso momento (dalla pagina e da Telegram, o da due chat) diventano una sola via radio: tutti ricevono lo stesso esito.

Con `/segui` conviene attivare l'intervallo adattivo del dispositivo: in movimento le posizioni arrivano più spesso e il pin si sposta di conseguenza.

### Pulsanti sotto i messaggi

Le cose che si fanno più spesso dopo una risposta o un avviso hanno un pulsante, così dal telefono non serve scrivere il comando. Questi pulsanti restano sul messaggio e si possono premere di nuovo; quelli per scegliere il dispositivo invece spariscono dopo la scelta. Valgono le stesse regole dei comandi: i pulsanti che cambiano qualcosa (pausa, riprendi, intervallo, interroga, installa) compaiono e funzionano solo nelle chat admin, e nei gruppi solo per chi può gestire.

| Sotto | Pulsanti |
|---|---|
| una posizione (adesso o ultima) | 🔄 Di nuovo · 🗺 Mappa · 👣 Segui |
| mappa e statistiche | 📅 gli altri periodi: 24 ore · 7 giorni · 30 giorni |
| un grafico | 📅 gli altri periodi · 📈 Altri grafici |
| posizione in diretta | ⏹ Basta · altre durate (1, 2, 4, 8 ore) |
| pausa / ripresa del tracciamento | ▶️ Riprendi / ⏸ Pausa (solo admin) |
| `/nodi` | 🔄 Interroga i ripetitori (solo admin) |


### Avvisi

Arrivano a tutte le chat in `allowed_chat_ids` (e in `admin_chat_ids`), in parallelo. Se la rete cade il bot riprova per qualche minuto, se Telegram chiede di rallentare aspetta; una chat che ha bloccato il bot viene saltata senza togliere l'avviso alle altre:

- dispositivo che non risponde da più di `offline_alert_min` minuti, e quando torna;
- batteria bassa di dispositivi e ripetitori (ripetizione e fascia di silenzio in **Gestione → Dispositivi → Avvisi batteria bassa**);
- valore di un sensore fuori soglia e rientro nella norma;
- ripetitore che non risponde;
- radio scollegata e ricollegata;
- nodo nuovo sentito e nodo che non si sente più (facoltativi, in **Gestione → Telegram → Avvisi nodi**);
- nuova versione di MeshWatch disponibile (una volta per versione), esito di aggiornamenti e ripristini;
- nuovo firmware MeshCore per il gateway e ripetitori rimasti indietro (una volta per versione), avanzamento ed esito dell'aggiornamento del firmware;
- ripetitore solare che, con il meteo previsto, scenderà sotto la soglia entro 3 giorni (al massimo ogni 2 giorni, si spegne in **Gestione → Rete → Ripetitori solari e meteo**);
- contatti tolti dalla pulizia automatica della rubrica.

**Grafico nell'avviso**: batteria bassa (dispositivo e ripetitore), ripetitore che non risponde, sensore fuori soglia e previsione solare arrivano come immagine con il testo sotto: il grafico delle ultime 48 ore (per la previsione solare, la settimana con il sole previsto). I pulsanti restano. Si spegne in **Gestione → Telegram → Grafici negli avvisi**; senza Pillow arriva solo il testo.

Gli avvisi su cui si può fare qualcosa arrivano con i pulsanti:

| Avviso | Pulsanti |
|---|---|
| dispositivo che non risponde | 📍 Riprova ora · 🕓 Ultima posizione · ⏸ Pausa (solo chat admin) |
| batteria bassa del dispositivo | solo chat admin: ⏸ Pausa · ⏱ Ogni 60 min (se l'intervallo è più breve, per risparmiare batteria) |
| sensore fuori soglia | 🌡️ Sensori |
| ripetitore che non risponde | 🔄 Interroga ora (solo chat admin) |
| nuova versione | ⬆️ Installa, solo nelle chat admin: ricontrolla la versione e chiede conferma come `/aggiornamento` |

### Grafici su Telegram

`/grafico` (o il pulsante **📈 Grafici**) manda un'immagine con più pannelli che condividono l'asse del tempo; grandezze diverse stanno in pannelli diversi, mai due scale nello stesso.

| Grafico | Pannelli |
|---|---|
| 📡 ripetitore | batteria con la soglia · rumore di fondo e RSSI · SNR · traffico (ricevuti, inviati, duplicati all'ora). Per un ripetitore solare, su 7 e 30 giorni: batteria con la **previsione col meteo** (tratteggiata, dopo *adesso*) e il sole di ogni giorno, passato e previsto |
| 📻 gateway | rumore · traffico · tempo in aria in trasmissione e in ricezione |
| 📍 dispositivo | batteria con la soglia · richieste di posizione con e senza risposta · fino a 3 sensori, con la soglia se c'è |
| 📶 rete | nodi attivi (all'ora o al giorno) · pacchetti sentiti dal gateway · advert ricevuti |

Sotto il grafico ci sono i pulsanti per gli altri periodi (24 ore, 7 o 30 giorni) e **📈 Altri grafici**. Con `/grafico nome giorni` (anche `/grafico 7 nome`) si va diretti; il nome può essere solo l'inizio. I grafici sono per tutte le chat autorizzate (solo lettura). Li disegna il Raspberry con Pillow in un paio di secondi; dove mancano dati la linea si interrompe, e dopo un riavvio del ripetitore il tratto del traffico si salta.

### Mappa e riepilogo su Telegram

Servono a vedere da fuori casa quello che mostra la pagina, senza metterla su Internet. La mostra anche il pulsante **🗺 Mappa** della tastiera del bot.

- La mappa la disegna il Raspberry (libreria Pillow) in qualche secondo. Senza Pillow il bot risponde in testo e dice come installarla. Per le lettere accentate nei nomi serve il font DejaVu (`fonts-dejavu-core`, già installato dal kit SD e da `install.sh`; su schede preparate prima: `sudo apt install fonts-dejavu-core`): senza, i nomi compaiono senza accenti.
- Se all'avvio Internet non c'è ancora, pagina e radio partono lo stesso e il bot si collega a Telegram appena la rete torna (riprova da solo, con attese crescenti fino a 5 minuti).
- Le tessere OpenStreetMap passano dalla [cache delle mappe](#cache-delle-mappe-sul-raspberry), anche quando è disattivata per la pagina: le zone già viste non vengono scaricate di nuovo. Senza Internet la mappa arriva lo stesso, su fondo grigio.
- Gateway e ripetitori compaiono solo se hanno una posizione e cadono nella zona della traccia: un ripetitore lontano non rimpicciolisce la mappa.
- Con più dispositivi, **Tutti** mette le tracce di tutti in un'unica mappa, ognuna con il suo colore.
- **Riepilogo automatico**: si accende dalla pagina (**Gestione → Telegram → Riepilogo giornaliero**: interruttore, ora di invio, *Invia ora* per provarlo) oppure dal bot con `/riepilogo 21:00` (solo chat admin). Lo manda ogni giorno a tutte le chat autorizzate: km, risposte e batteria di ogni dispositivo, stato dei ripetitori e del Raspberry, mappa della giornata. Si può impostare anche nel config con `telegram.daily_report: "21:00"`; quello impostato dalla pagina o da Telegram ha la precedenza. Se a quell'ora il Raspberry era spento, arriva appena riparte, entro mezz'ora.

## Chat

Scheda **Chat** (barra in alto o in basso sul telefono). Serve il login: la usano sia gli *admin* sia i *viewer*.

- **Con chi**: i canali configurati nella Heltec (Public e quelli privati) e i contatti *companion* o *room server* della sua rubrica. Per una nuova conversazione scegli dal menu "Nuova conversazione" oppure "Scrivi" dalla rubrica.
- **Mittente**: chi riceve vede come mittente il **nome del gateway** (Gestione → Rete → Gateway), non quello del tuo telefono.
- **Stato dei messaggi privati**: *in coda* → *inviato* → *✓✓ consegnato* quando arriva la conferma. Senza conferma il gateway riprova (3 tentativi, l'ultimo in flood) e poi segna *nessuna conferma*, con il pulsante **Riprova**. Sui canali non esiste conferma: *✓ trasmesso*.
- **Precedenza**: la radio fa una cosa alla volta. Un messaggio passa davanti alle richieste di posizione e ai ripetitori in coda; se in quel momento ne è in corso una, aspetta che finisca (fino a circa 40 secondi).
- **Lunghezza**: circa 150 byte (le lettere accentate e le emoji contano di più); sui canali un po' meno, perché il nome del gateway fa parte del testo. Al massimo 10 messaggi al minuto, per rispettare il duty cycle.
- **Ricezione**: i messaggi arrivano anche a pagina chiusa e restano nel database (vengono cancellati con la pulizia dei dati vecchi). Il numero sulla scheda Chat indica i non letti. Le risposte del terminale dei ripetitori non finiscono in chat.
- **Cancellare** una conversazione: solo admin.
- Su Telegram i messaggi **non** vengono inoltrati. Nel registro attività finisce chi ha scritto e a chi, non il testo.

## Sensori

Ogni risposta alla telemetria porta, oltre alla posizione, i valori dei sensori del dispositivo in formato Cayenne LPP (per esempio il T1000-E manda temperatura e luce; un nodo sensore può mandare umidità, pressione, tensioni, …). MeshWatch li salva tutti, anche quando il GPS non ha il fix.

- Nella scheda del dispositivo compaiono gli ultimi valori e il grafico del sensore scelto per il periodo selezionato. La tensione sul canale 1 è la batteria del dispositivo.
- **Soglie** (solo admin): Gestione → Dispositivi → Dispositivi tracciati → **Soglie**. Si sceglie un sensore già ricevuto almeno una volta, *sopra* o *sotto* e il valore. Arriva un avviso su Telegram quando il valore esce dalla soglia e uno quando torna nella norma. Massimo 20 soglie per dispositivo.
- Per seguire un nodo che ha solo sensori (senza GPS) si aggiunge come un dispositivo normale: la mappa non mostra posizioni, la scheda mostra i sensori.
- Le letture vengono cancellate con la pulizia dei dati vecchi.

## Mappa della rete e rubrica

- Sulla mappa tocca **Rete**, in alto al centro (serve il login): tracce, riquadri dei dispositivi e riproduzione spariscono e restano i nodi; rombi gialli i ripetitori, cerchi blu i companion, quadrato verde il gateway. Le linee mostrano tutti i collegamenti che MeshWatch conosce: in verde, giallo e arancione i ripetitori che si sentono tra loro (SNR ≥ 5 dB, 0–5, sotto 0); tratteggiate grigie i nodi che il gateway sente direttamente (0 salti in rubrica o negli advert degli ultimi 7 giorni); in **blu pieno i tratti sentiti nei pacchetti**: ogni pacchetto in flood porta l'elenco dei ripetitori che l'hanno ritrasmesso, in ordine, quindi due ripetitori consecutivi si sentono via radio (più spessi dove passa più traffico; toccandoli si vede quanti pacchetti negli ultimi 7 giorni). Si accumulano da quando MeshWatch è acceso, quindi la mappa si riempie nel giro di qualche ora. In **viola tratteggiato i percorsi** dal gateway a ogni contatto della rubrica e ai dispositivi seguiti, tratto per tratto (gateway → ripetitore → … → nodo), più spessi dove passano più percorsi; toccando una linea si vede verso quali nodi porta. I nodi si cercano nella rubrica e nello storico degli advert (quelli non in rubrica lo dicono nel popup). Compaiono solo i nodi che annunciano la posizione: i vicini, i ripetitori dei percorsi e dei tratti sentiti che non la annunciano o che MeshWatch non conosce sono elencati nella legenda. Un percorso a puntini indica un ripetitore riconosciuto solo dal primo byte della chiave (potrebbe essere un altro con lo stesso prefisso).
- I vicini vengono chiesti ai ripetitori configurati al massimo ogni 6 ore (servono la password del ripetitore e un firmware recente). Per aggiornarli subito: **Gestione → Rete → Rubrica del gateway → Aggiorna mappa della rete**.
- **Rubrica del gateway** (solo admin): cerca, segna i preferiti (☆/★ su ogni contatto; "★ solo preferiti" nel menu dei tipi li mostra tutti insieme; da Telegram con `/preferiti`), azzera il percorso di un nodo che non risponde più, rimuovi i contatti inutili (la Heltec ne tiene un numero limitato). Con l'**aggiunta manuale** attiva i nodi nuovi restano in attesa finché non li aggiungi; la ricerca e il menu dei tipi filtrano anche loro. In **Aggiunta automatica** (firmware companion recente) scegli quali tipi entrano da soli anche con l'aggiunta manuale accesa (per esempio solo i ripetitori), se con la rubrica piena va sostituito il contatto meno recente (mai i preferiti) e, dal firmware 1.14, fino a quanti salti un nodo entra da solo; vedi anche quanti posti restano. Le impostazioni stanno nella radio. Un nodo resta in attesa anche con l'aggiunta manuale spenta quando la rubrica è piena o è oltre il limite di salti: la pagina lo spiega sopra l'elenco. Se rimuovi un contatto usato da un dispositivo o da un ripetitore, la pagina ti avvisa.

## Statistiche della rete

La scheda **Statistiche** (admin e viewer) raccoglie in una pagina quello che il gateway sa della rete. Si aggiorna da sola mentre è aperta.

![Statistiche](docs/screenshots/statistiche.png)

La pagina è divisa in quattro parti, raggiungibili dalla barra in alto che resta ferma mentre si scorre: **Panoramica**, **Nodi**, **Ripetitori**, **Rete**. Nella stessa barra si sceglie il **periodo** (7, 30 o 90 giorni, ricordato dal browser): lo seguono l'andamento, la tabella dei nodi, il confronto tra ripetitori, l'occupazione del canale e le distanze. I riquadri in alto, la disponibilità e la salute restano sui loro periodi fissi (24 ore, 7 e 30 giorni). I pulsanti **CSV** nei titoli scaricano la tabella o i dati del riquadro, pronti per Excel (separatore `;`, virgola per i decimali).

- **Da controllare** (in cima): i problemi di tutta la pagina in un elenco solo, i più gravi per primi: ripetitori che non rispondono, salute bassa, batteria che arriverà alla soglia entro una settimana (o col meteo previsto), collegamenti peggiorati di 3 dB o più, ripetitori senza alternativa, nodi spariti. Un clic porta al riquadro che li spiega. Se non c'è niente: *Tutto in ordine*.
- **Riquadri in alto**: nodi attivi nelle ultime 24 ore, nodi conosciuti, nuovi negli ultimi 7 giorni, spariti, advert e pacchetti nelle ultime 24 ore, disponibilità media dei ripetitori, canale occupato nelle ultime 24 ore.
- **Andamento della rete**: nodi attivi al giorno divisi in ripetitori, altri nodi già conosciuti e nuovi, pacchetti all'ora nelle ultime 48 ore, **mappa di calore** con i giorni e le ore più trafficati, tipi di pacchetto (messaggi nei canali, advert, ACK, …).
- **Nodi sentiti**: ogni nodo che ha mandato un advert, con prima e ultima volta, advert nel periodo e in totale, salti, SNR, RSSI e distanza dal gateway in linea d'aria (se il nodo e il gateway hanno la posizione). Filtri *Nuovi* e *Spariti*, ricerca, ordinamento per colonna, classifiche (più attivi, segnale migliore, più lontani: in km se ci sono le posizioni, altrimenti in salti).
- **Dettaglio di un nodo**: un clic sul nome (nella tabella o nelle classifiche) apre una finestra con ultimo e primo advert, advert nel periodo e ogni quanto arrivano di solito, SNR medio con minimo e massimo, salti, distanza, silenzio più lungo; grafici di SNR e RSSI nel tempo, advert al giorno, ore del giorno in cui si sente, quante volte arriva con quanti salti; chi lo ritrasmette (dai percorsi dei pacchetti; per un ripetitore i nodi prima e dopo di lui), i vicini letti dai ripetitori configurati e il percorso della rubrica. Gli advert si scaricano in CSV.
- **Disponibilità dei ripetitori**: percentuale di risposte su 24 ore, 7 e 30 giorni, un quadretto per giorno (30 giorni) e una tacca per ora (48 ore).
- **Confronto tra ripetitori**: tabella delle ultime 24 ore (gateway compreso) con rumore, SNR, RSSI, pacchetti all'ora, duplicati, errori, airtime, coda; il valore peggiore di ogni colonna è segnato.
- **Batteria dei ripetitori**: quanto scende al giorno negli ultimi 7 giorni e tra quanti giorni arriva alla soglia `repeater_low_battery_v` (3,4 V se non c'è); riconosce i ripetitori con pannello solare e dice se il bilancio giornaliero è in pari.
- **Qualità dei collegamenti**: SNR tra ripetitori vicini (letto ogni 6 ore) e dei nodi sentiti direttamente dal gateway, con il confronto con la settimana prima: in alto quelli peggiorati di più.
- **Salute dei ripetitori**: voto da 0 a 100 con barra e semaforo (sopra 80 buono, da 60 a 80 da guardare, sotto 60 da controllare) e i problemi in parole (*risponde solo al 82% delle richieste*, *riavviato 3 volte in 7 giorni (cali di tensione?)*, *rumore di fondo alto*, *sente male i vicini*, *col meteo previsto scende sotto la soglia*). Pesi: risposte 35, batteria e previsione 20, segnale dai vicini 15, rumore 10, errori e coda 10, riavvii 10; le parti senza dati non contano. Un ripetitore che adesso non risponde non supera 30.
- **Punti critici della rete**: dai collegamenti noti (vicini dei ripetitori configurati, nodi sentiti direttamente, percorsi della rubrica e dei dispositivi seguiti) MeshWatch costruisce il grafo della rete e cerca i ripetitori senza i quali qualche nodo resta isolato dal gateway. Per ognuno: quanti e quali nodi, quanti percorsi passano da lì. Segnala anche i prefissi di chiave condivisi da più ripetitori, che rendono ambigui i percorsi. Vede solo i collegamenti noti: più ripetitori configurati, più è preciso.
- **Occupazione del canale**: la parte del tempo in cui la radio del gateway riceve o trasmette (quanto è affollata la frequenza vista da casa), nelle ultime 24 ore, in media nel periodo e nell'ora peggiore, con il grafico ora per ora. Per ogni radio (gateway e ripetitori configurati) la trasmissione media e quella dell'ora peggiore, rispetto al limite di legge della banda: in Europa 10% tra 869,4 e 869,65 MHz (la banda di MeshCore), 1% nel resto della 868 MHz, 0,1% tra 868,7 e 869,2 MHz; nessun limite di tempo per le altre frequenze. Con `duty_cycle_pct` nel config si impone un altro limite (0 = nessuno). Una radio oltre l'80% del limite finisce in *Da controllare*, come il canale occupato oltre il 25%. Mostra anche i **duplicati** scartati dai ripetitori in % di quello che ricevono.
- **Distanze**: i collegamenti radio di cui si conoscono le posizioni dei due capi (nodi sentiti direttamente dal gateway, vicini dei ripetitori, tratti letti nei percorsi dei pacchetti) con la lunghezza in km, il più lungo in assoluto e il più lungo sentito direttamente dal gateway, e un grafico distanza/SNR: un collegamento corto con l'SNR basso fa pensare a un ostacolo o a un'antenna da controllare.
- **Previsione col meteo** per i ripetitori solari, dentro *Batteria dei ripetitori*: linea tratteggiata dei prossimi giorni, sole previsto giorno per giorno, minima prevista, giorni di autonomia senza sole. Vedi [Ripetitori solari e meteo](#ripetitori-solari-e-meteo).

Da dove vengono i dati: la radio del gateway passa a MeshWatch ogni pacchetto che sente, anche quelli non destinati a lei, con SNR e RSSI (firmware companion 1.7 o più recente). Se il firmware non lo fa, lo storico dei nodi si ricava comunque dalla rubrica (senza SNR e senza pacchetti all'ora). Al primo avvio, e subito dopo ogni riavvio se lo storico è vuoto, i contatti già in rubrica entrano nello storico senza contare come nuovi: `/rete` e la pagina non restano vuote nell'attesa. I ripetitori si interrogano a parte, quindi i loro dati compaiono anche con lo storico dei nodi ancora vuoto. I contatori dei pacchetti restano in memoria e vengono scritti ogni 2 minuti, per non consumare la SD.

Gli **avvisi su Telegram** sono spenti all'inizio: in **Gestione → Telegram → Avvisi nodi** si accende quello per i nodi nuovi e si sceglie se avvisare quando un nodo (solo i ripetitori o tutti) non si sente da più di N ore, e di nuovo quando torna. Nel riepilogo giornaliero c'è una riga con nodi attivi, advert, pacchetti, nuovi e spariti; il comando **/rete** (o il pulsante 📶 Rete) manda un riassunto completo quando serve.

Il **riepilogo settimanale** (Gestione → Telegram → Riepilogo giornaliero → *Riepilogo settimanale della rete*: giorno e ora, *Invia la settimana ora* per provarlo; oppure `/settimana` quando serve) confronta gli ultimi 7 giorni coi 7 prima: nodi attivi, nuovi e spariti, advert e pacchetti con la differenza, canale occupato e ora peggiore, trasmissione delle radio rispetto al limite, duplicati, disponibilità e batteria di ogni ripetitore con la variazione, collegamenti peggiorati e il collegamento più lungo. Arriva con il grafico della rete degli ultimi 7 giorni. Se a quell'ora il Raspberry era spento, arriva appena riparte (entro mezz'ora).

## Ripetitori solari e meteo

Per i ripetitori con pannello solare la batteria dipende dal tempo: una settimana di nuvole può spegnerli anche se oggi sono carichi. MeshWatch lo prevede con l'irraggiamento solare di [Open-Meteo](https://open-meteo.com/) (gratuito, senza registrazione).

- **Quali ripetitori**: quelli configurati in Gestione → Rete la cui tensione sale di giorno e scende di notte di almeno 0,08 V (mediana degli ultimi 14 giorni). Serve la posizione del ripetitore, presa dai suoi advert.
- **Cosa impara**: da una sera all'altra la batteria cambia di *consumo + guadagno × sole*. Confrontando ogni giorno degli ultimi 21 con l'irraggiamento misurato in quella zona, MeshWatch ricava quanto consuma senza sole (mV al giorno) e quanto recupera per ogni kWh/m². Con meno di 5 giorni completi usa la variazione media.
- **Cosa prevede**: la tensione dei prossimi 7 giorni con il sole previsto, la minima, il giorno in cui scenderebbe sotto la soglia `repeater_low_battery_v` e quanti giorni durerebbe senza sole. La batteria non sale oltre il massimo visto negli ultimi giorni (piena).
- **Dove si vede**: scheda Statistiche → Batteria dei ripetitori; `/rete` (riga ☀️ con il sole dei prossimi giorni); `/grafico` del ripetitore su 7 o 30 giorni; Gestione → Rete → Ripetitori solari e meteo, con lo stato di ogni ripetitore.
- **Avviso**: se la batteria scenderà sotto la soglia entro 3 giorni arriva un messaggio su Telegram con il grafico (al massimo ogni 2 giorni per ripetitore; non arriva se è già sotto la soglia, perché c'è già l'avviso di batteria bassa).
- **Privacy e rete**: parte solo la posizione del ripetitore arrotondata a 0,1° (circa 10 km), al massimo ogni 3 ore per zona. Senza Internet si usa l'ultima previsione scaricata per un giorno, poi la previsione sparisce finché la rete torna. Si spegne del tutto da Gestione → Rete.

È una stima: la regola è lineare, e batterie vecchie, freddo o pannelli sporchi la rendono meno precisa. Più giorni di storico ci sono, migliore è.

## Dashboard pubblica

Per far vedere a tutti le statistiche della rete senza aprire la pagina di casa, MeshWatch può mandare **solo le statistiche** a un sito esterno, che le mostra in una dashboard pubblica. È solo il Raspberry a parlare verso il sito, con un POST HTTPS e un token: non si apre nessuna porta e la pagina resta in rete locale.

Si configura tutto da **Gestione → Dashboard**:

- **Invia le statistiche**: accende o spegne l'invio.
- **Indirizzo del sito** (solo `https://`) e **token**. "Genera un token" ne crea uno casuale da copiare anche nel sito. Il token salvato non si rivede più e un salvataggio con il campo vuoto lo lascia com'è.
- **Ogni quanti minuti** (da 5 a 1440, di base 15).
- **Titolo** mostrato sulla dashboard.
- **Posizione dei ripetitori**: non pubblicata, oppure approssimata a 250 m, 500 m, 1, 2 o 5 km. Ogni ripetitore finisce al centro di una cella di quella misura.
- **Companion**: di base sono solo contati. Se attivi l'opzione compaiono con nome e ultimo advert, mai con la posizione.
- **Cosa pubblicare**: mappa dei ripetitori, disponibilità e batteria, storico di 7 giorni delle radio, andamento e traffico, collegamenti, confronto tra le radio, elenco dei nodi, stato del Raspberry con gateway e firmware. Le sezioni spente non partono proprio.
- **Invia ora**, **Anteprima dei dati** (il JSON esatto che parte) e l'esito dell'ultimo invio.

Cosa non parte mai: posizioni e tracce dei dispositivi seguiti (che non compaiono nemmeno tra i nodi), sensori, chat, rubrica, utenti, password, registro attività, posizione del gateway e nome in rete del Raspberry. Ogni modifica finisce nel **Registro attività**. Le impostazioni stanno nel database e viaggiano con il backup della configurazione. La sezione `publish:` di `config.yaml` (vedi [`config.example.yaml`](config.example.yaml)) dà solo i valori di partenza.

**Come parte.** Il primo invio avviene circa 90 secondi dopo l'avvio (il tempo di collegare la radio), poi ogni `interval_min` minuti. Ogni invio è un `POST` all'indirizzo scelto con `Authorization: Bearer <token>`, `Content-Type: application/json` e `User-Agent: MeshWatch/<versione>`. Se il sito non risponde o rifiuta i dati, MeshWatch riprova dopo 2, 4, 8 e 16 minuti (mai oltre l'intervallo scelto) e in Gestione → Dashboard mostra l'errore (per esempio *token non accettato dal sito (401)*). Salvando le impostazioni l'invio riparte subito.

**I dati.** Un unico JSON (versione `"v": 1`) con `title`, `generated`, `app`, `grid_m`, `sections`, `gateway` (solo nome e parametri radio; con la sezione *sistema* anche modello e firmware), `summary`, `types_24h` e `nodes` (fino a 1000, sentiti negli ultimi 30 giorni, con `pos` approssimata solo per ripetitori e room server). Secondo le sezioni accese si aggiungono `trend`, `availability` e `battery`, `compare`, `links`, `history` (7 giorni di ripetitori e gateway: batteria, rumore, SNR, RSSI, pacchetti all'ora, airtime), `firmware` e `system`. Il modo più semplice per vederlo è **Anteprima dei dati**.

**Il sito.** Va bene qualsiasi indirizzo che accetti `POST` con il token e un corpo JSON, salvi l'ultimo invio e lo mostri in una pagina: per esempio una Function di Cloudflare Pages o Workers che controlla il token (tenuto come secret) e scrive il JSON in un KV namespace, letto poi dalla pagina della dashboard. Con il piano gratuito di KV (1000 scritture al giorno) anche l'intervallo minimo di 5 minuti va bene. Il sito non fa parte di questo repository.

## Percorso dei pacchetti

Per raggiungere un nodo il gateway usa un percorso: l'elenco dei ripetitori da attraversare, imparato dalle risposte precedenti. A ogni risposta del dispositivo MeshWatch salva salti e percorso.

- Nella scheda del dispositivo: *diretto dal gateway*, *via Rip-Monte → Rip-Valle* oppure *percorso sconosciuto (flood)* quando il gateway non conosce ancora la strada e la richiesta viene diffusa da tutti.
- Sulla mappa (con login), livello **Percorsi**: linea tratteggiata dal gateway, attraverso i ripetitori, all'ultima posizione. Servono le posizioni negli advert di gateway e ripetitori; quelli senza posizione vengono saltati e la linea è approssimata.
- MeshCore identifica i ripetitori del percorso con il primo byte della chiave pubblica: se due ripetitori lo condividono viene scelto quello sentito più di recente e il nome ha un **?**.
- Nella rubrica del gateway ogni contatto mostra il percorso in uso.
- L'ospite senza login non vede i percorsi.

## Mappa della copertura

Livello **Copertura** sulla mappa (con login). Ogni richiesta di posizione viene ricordata con il punto in cui si trovava il dispositivo; le richieste vengono raggruppate in celle di circa 250 m:

| Colore | Il dispositivo ha risposto |
|---|---|
| verde | almeno l'80% delle volte |
| giallo | dal 50 all'80% |
| arancione | meno della metà delle volte |
| rosso | mai |

- Toccando una cella: risposte su richieste, salti medi, ultima richiesta. Le celle più piene sono più intense.
- Il periodo (7 giorni, 30, 90, un anno) si sceglie nella legenda.
- Quando il dispositivo **non risponde** non si sa dove sia: la richiesta va nella sua ultima posizione nota, se ha meno di un'ora (o di due intervalli). È una stima: le celle rosse indicano *dove il dispositivo era quando ha smesso di rispondere*, cioè il bordo della copertura.
- Le richieste fatte prima di questa versione compaiono solo se avevano ricevuto una posizione.

## Mappe

Tutte gratuite e senza chiave, si sceglie dal pulsante dei livelli in alto a destra sulla mappa:

| Mappa | Adatta per |
|---|---|
| OpenStreetMap — predefinita | la più dettagliata (sentieri, edifici, numeri civici) |
| Escursionismo (CyclOSM) | sentieri, piste ciclabili, rilievo |
| Topografica (OpenTopoMap) | curve di livello, montagna (zoom massimo più basso) |
| Satellite (Esri) | foto aeree |
| Satellite con nomi | foto aeree con confini e località |

La libreria della mappa (Leaflet) è inclusa in `web/vendor/`: la pagina si apre anche senza Internet.

### Cache delle mappe sul Raspberry

OpenStreetMap, CyclOSM e OpenTopoMap passano dal Raspberry (`/api/tiles/…`): la prima volta che una zona viene aperta il Raspberry scarica le tessere e le conserva, le volte dopo le dà subito dalla SD. Le zone già viste restano sulla mappa anche se Internet non c'è.

Si gestisce da **Gestione → Sistema → Cache delle mappe**:

- attiva o disattivata (disattivata: il browser carica le tessere direttamente da Internet, come prima);
- spazio massimo sulla SD (default 500 MB, circa 15–25 mila tessere): oltre, si cancellano quelle usate meno di recente;
- tessere salvate, spazio usato, percentuale servita dalla cache, pulsante **Svuota cache**.

Regole rispettate ([uso delle tessere di OpenStreetMap](https://operations.osmfoundation.org/policies/tiles/)):

- si salvano solo le tessere che qualcuno guarda: **niente scaricamento di intere regioni**, che le regole vietano;
- il Raspberry si presenta come `MeshWatch/<versione>`;
- ogni tessera vale quanto dice il server; scaduta, il Raspberry chiede se è cambiata e, se no, il server risponde senza rimandarla. Se Internet non c'è viene mostrata quella vecchia;
- al massimo 4 download contemporanei e 600 al minuto.

Le mappe satellitari Esri non passano dalla cache (le condizioni di Esri non lo prevedono): arrivano sempre direttamente da Internet al browser.

Le tessere stanno in `tiles.db`, accanto a `meshwatch.db` (sulla SD del kit: `/var/lib/meshwatch/`). Non entrano nel backup e si possono cancellare in qualsiasi momento. Sotto i 300 MB di spazio libero sulla SD non se ne salvano di nuove.

Da Internet (Cloudflare Tunnel) le tessere passano dalla connessione di casa: se la mappa risulta più lenta fuori casa, disattiva la cache.

## Tempo reale

La pagina resta collegata al Raspberry (*Server-Sent Events*, `/api/events`): quando arriva una posizione, una lettura dei ripetitori, un messaggio o la radio si scollega, il Raspberry avvisa tutte le pagine aperte e queste si aggiornano subito. Accanto allo stato della radio compare **· in diretta**.

- Se il collegamento cade (Wi‑Fi, riavvio, aggiornamento) il browser si ricollega da solo dopo pochi secondi; nel frattempo la pagina torna a chiedere le novità ogni minuto (ogni 4 secondi la chat aperta).
- Funziona anche tramite Cloudflare Tunnel: ogni 25 secondi passa un segnale che tiene aperta la connessione.
- L'ospite senza login riceve solo gli aggiornamenti della mappa, non quelli della chat. Al massimo 50 pagine collegate insieme.

## Manutenzione e backup

### Manutenzione

In **Gestione → Sistema → Manutenzione**: **conserva i dati per N giorni** (default 180, `0` = per sempre). Una volta al giorno vengono cancellati posizioni, letture dei sensori, statistiche dei ripetitori e della rete, messaggi, comandi del terminale e registro più vecchi. Restano sempre l'ultima posizione di ogni dispositivo e l'ultimo stato di ogni ripetitore; le impostazioni non vengono mai toccate. C'è anche il pulsante per pulire subito.

### Backup: configurazione e dati

In **Gestione → Sistema → Backup** ci sono due backup separati:

| | ⚙️ Backup configurazione | 🗄️ Backup dati |
|---|---|---|
| cosa contiene | `config.yaml` (token Telegram, radio, pagina web) e `impostazioni.json`: dispositivi (intervalli, fasce orarie, colori, avvisi), regole dei sensori, ripetitori con le password, utenti della pagina, avvisi batteria e nodi, riepilogo, backup, cache delle mappe, scheda e controllo automatico del firmware | `meshwatch.db`: il database completo, cioè posizioni e tracce, sensori, copertura, statistiche dei ripetitori e della rete, messaggi, registro attività (e le impostazioni della pagina com'erano in quel momento) |
| dimensione | pochi kB | da pochi MB in su, secondo i giorni conservati |
| quando farlo | dopo ogni modifica importante e prima di cambiare SD o Raspberry | quando non vuoi perdere lo storico, per esempio prima di cambiare SD |
| ripristinandolo | tornano le impostazioni; **lo storico resta** quello del Raspberry | il database torna esattamente com'era |
| nome del file | `meshwatch-configurazione-AAAAMMGG-HHMM.zip` | `meshwatch-dati-AAAAMMGG-HHMM.zip` |

C'è anche il **backup completo** (`meshwatch-backup-….zip`, database e `config.yaml` in un solo file, come nelle versioni precedenti). Ogni zip contiene `LEGGIMI.txt` con il tipo di backup e le istruzioni di ripristino.

Cosa non c'è in nessun backup: lo stato interno del programma (ultima pulizia, sessioni aperte, avvisi già mandati), la cache delle mappe (`tiles.db`) e le impostazioni salvate nella radio (nome, potenza, canali, rubrica: restano nella radio).

- **Backup su Telegram**: con **`/backup`** (solo chat admin) arrivano i pulsanti **⚙️ Configurazione**, **🗄️ Dati** e **📦 Completo**: il backup scelto arriva subito e solo nella chat che l'ha chiesto. Scorciatoie: `/backup config`, `/backup dati`, `/backup completo`. Nello stesso messaggio si sceglie il **backup automatico ogni settimana** (configurazione, dati, completo o spento), che si regola anche dalla pagina in **Gestione → Telegram → Backup su Telegram**. Quello automatico arriva alle chat in `admin_chat_ids` (o, se vuoto, a quelle in `allowed_chat_ids`). Telegram accetta file fino a 50 MB: se il backup è più grande il bot lo dice e consiglia di scaricare i dati dalla pagina; la configurazione si può mandare sempre.
- **Password del backup** (facoltativa): i file nello zip vengono cifrati con AES-256, in tutti i backup scaricati e in quello su Telegram. `LEGGIMI.txt` resta leggibile e spiega come aprirlo. Su Windows serve **7-Zip** (Esplora risorse non apre questi zip), su Linux `7z x` (pacchetto `p7zip-full`; `unzip` non li apre). La pagina non mostra mai la password e il registro segna solo che è stata impostata o tolta.

Tutti i backup contengono password (token Telegram, ripetitori, utenti) e quello dei dati anche le posizioni: conservali con cura, meglio se con la password.

**Esempi pratici**

- *SD rotta o Raspberry nuovo*: prepara la SD col kit, al primo avvio entra in Gestione e ripristina il **backup della configurazione** (spunta *Impostazioni della pagina* e *File di configurazione*): dispositivi, ripetitori, utenti, bot e avvisi tornano come prima. Se hai anche il backup dei dati, ripristina prima quello e poi la configurazione.
- *Prova di una modifica*: scarica la configurazione, cambia quello che vuoi e, se non ti piace, ripristinala: posizioni e statistiche non si toccano.

### Ripristino dalla pagina

**Gestione → Sistema → Ripristina un backup** (va bene ogni tipo di backup, anche quelli delle versioni precedenti):

1. scegli lo zip (e la password, se è protetto) e premi **Controlla il backup**: il Raspberry verifica password, integrità e che questa versione lo sappia aprire, poi mostra che tipo di backup è e cosa contiene (dispositivi, ripetitori, utenti, posizioni, bot Telegram, radio) e gli avvisi (posizioni recenti che si perderebbero, dispositivi che sparirebbero dalla mappa, bot o porta della pagina diversi). Fin qui non cambia niente;
2. spunta cosa rimettere tra quello che c'è nel backup: **Dati** (il database), **Impostazioni della pagina** (`impostazioni.json`) e **File di configurazione** (`config.yaml`), poi premi **Ripristina e riavvia**: lo stato attuale viene salvato, il servizio si riavvia (circa un minuto) e la pagina si ricarica da sola. L'esito finisce nel registro attività e arriva su Telegram;
3. se qualcosa non va: **Annulla l'ultimo ripristino** rimette lo stato di prima.

Da sapere:

- con i dati o con le impostazioni della pagina tornano anche utenti e password della pagina com'erano nel backup; un backup senza utenti admin viene rifiutato;
- ripristinando le impostazioni i dispositivi si riconoscono dal nome del contatto: quelli che ci sono già tengono le loro posizioni; quelli che non sono nel backup spariscono dalla mappa ma il loro storico resta nel database (e torna con **Annulla l'ultimo ripristino**);
- **kit SD**: il file di configurazione si ripristina dopo un'abilitazione una tantum via SSH, `sudo bash /opt/meshwatch/tools/configura-servizio.sh` (le SD preparate da questa versione in poi sono già pronte); il config precedente resta sulla SD come `meshwatch-config.prima-del-ripristino.yaml`. Dati e impostazioni della pagina si ripristinano anche senza;
- i file del ripristino stanno in `.restore/` accanto al database.

### Ripristino a mano

Via SSH: ferma il servizio, rimetti i file al loro posto e riavvia. `impostazioni.json` non si copia a mano: si ripristina solo dalla pagina.

- Con il kit SD: `meshwatch.db` in `/var/lib/meshwatch/` (poi `sudo chown meshwatch-svc: /var/lib/meshwatch/meshwatch.db`) e `config.yaml` come `/boot/firmware/meshwatch-config.yaml`, perché viene ricopiato da lì a ogni avvio.
- Con `install.sh`: entrambi nella cartella del programma.

```bash
sudo systemctl stop meshwatch
# ... copia i file ...
sudo systemctl start meshwatch
```

Se il backup è protetto da password, prima estrailo con `7z x backup.zip`.

## Aggiornamenti

Dalla pagina: **Gestione → Sistema → Aggiornamento programma → Controlla aggiornamenti → Aggiorna ora**. Il Raspberry deve raggiungere `api.github.com` e `codeload.github.com`.

Da Telegram, anche fuori casa: **`/aggiornamento`** da una chat admin (`telegram.admin_chat_ids`). Il bot controlla GitHub, mostra la versione installata e quella nuova e chiede conferma con **⬆️ Aggiorna ora** / **✖ Annulla**. Se qualcosa va storto prima del riavvio (download, controllo dei file, librerie) lo scrive in chat e la versione attuale resta com'era. Dopo il riavvio, quando la nuova versione è rimasta accesa 90 secondi, arriva **✅ MeshWatch aggiornato**; se invece non parte e `guard.sh` rimette la precedente, arriva un avviso. L'avvio finisce nel registro attività come gli aggiornamenti dalla pagina.

Cosa succede:

1. scarica l'ultimo commit del ramo `main` (con `install.sh` da un clone git: `git fetch` + `merge --ff-only`);
2. controlla che il pacchetto sia completo e che il codice Python compili;
3. se `requirements.txt` è cambiato aggiorna le librerie nel venv;
4. mette da parte la versione attuale in `.update/backup`, installa la nuova e riavvia il servizio (circa un minuto: pagina e bot non rispondono);
5. se la nuova versione non resta accesa 90 secondi per 3 avvii di fila, [`tools/guard.sh`](tools/guard.sh) (eseguito da systemd prima di ogni avvio) rimette la precedente e la pagina lo segnala.

`config.yaml`, database, utenti e venv non vengono toccati. Repository e ramo si possono cambiare con la sezione `update:` del config.

Ogni 12 ore il programma controlla se c'è una nuova versione: se sì manda un avviso su Telegram (una volta per versione, con l'invito a usare `/aggiornamento`) e mostra un pallino su **Gestione**. Si disattiva con `update.notify: false`.

Prima che un aggiornamento arrivi al Raspberry, GitHub Actions esegue tutti i [test](#test): l'esito è il bollino in cima a questo README.

### Casi particolari

- **Schede preparate prima della versione 1.1** (una volta sola): il programma era di proprietà di root e il servizio non poteva aggiornarsi. Con il Raspberry acceso e in rete, doppio clic su `sd-kit/ABILITA-AGGIORNAMENTI.bat` da Windows, oppure via SSH:

  ```bash
  curl -fsSL https://raw.githubusercontent.com/davide-brugnoni/meshwatch/main/tools/abilita-aggiornamenti.sh | sudo bash
  ```

  Installa l'ultima versione e riconfigura il servizio (`tools/configura-servizio.sh`). Da quel momento la SD non va più tolta per aggiornare.
- **`install.sh` (Metodo 2)**: l'aggiornamento dalla pagina funziona se la cartella è un clone git; rilancia `bash install.sh` una volta per aggiungere la protezione `guard.sh` al servizio. In alternativa: `git pull && ./venv/bin/pip install -r requirements.txt && sudo systemctl restart meshwatch`.
- **Senza Internet sul Raspberry**: SD nel PC e `sd-kit/AGGIORNA-SD.bat`; lascia sulla SD il file `meshwatch/AGGIORNA` e al riavvio il Raspberry copia la nuova versione.
- **Modifiche al servizio di sistema**: l'aggiornamento dalla pagina non cambia `meshwatch.service`. Quando una versione nuova lo richiede (per esempio watchdog e WiFi), una volta sola via SSH:

  ```bash
  sudo bash /opt/meshwatch/tools/configura-servizio.sh && sudo systemctl restart meshwatch
  ```

  (con `install.sh`: `sudo bash tools/configura-wifi.sh`, poi rilancia `bash install.sh`). Config e dati non vengono toccati.

## Firmware MeshCore

**Gateway** (la radio collegata via USB al Raspberry): si aggiorna da **Gestione → Rete → Firmware MeshCore** o da Telegram con **`/firmware`** (solo admin, con conferma).

1. MeshWatch legge modello e versione della radio e cerca l'ultima release stabile di MeshCore su GitHub (tag `companion-vX.Y.Z`; le pre-release sono ignorate).
2. Propone la build giusta per il modello (per la Heltec V3: `Heltec_v3`). Se il modello corrisponde a più build (es. `Heltec_v3` e `Heltec_WSL3`) o non viene riconosciuto, la scheda si sceglie dall'elenco: resta salvata.
3. Scarica il firmware *Companion USB* e lo controlla (dimensione, sha256, chip, coerenza tra file di aggiornamento e file completo).
4. Stacca la radio e la programma:
   - **ESP32** (Heltec V2/V3/V4, LilyGo T3S3/T-Beam/T-Deck, Station G2, Xiao S3/C3, RAK 3112, …) con `esptool`. Prima legge la tabella delle partizioni dalla radio: se non è uguale a quella del firmware nuovo si ferma senza scrivere nulla (serve un'installazione completa dal PC). Altrimenti scrive **solo l'applicazione** e azzera `otadata`: bootloader e partizione dei dati (nome, chiavi, rubrica, canali) restano.
   - **nRF52** (RAK 4631, T-Echo, Xiao nRF52, Heltec T114, T1000-E, …) con `adafruit-nrfutil` via seriale (pacchetto DFU `.zip`): le impostazioni restano.
   - **RP2040 e STM32**: non si aggiornano da remoto (serve il tasto BOOT o un programmatore).
5. Ricollega la radio e controlla che risponda con la versione nuova. Ogni passaggio arriva in chat e finisce nel registro attività.

`esptool` e `adafruit-nrfutil` non servono al resto del programma: vengono installati nel venv al primo aggiornamento (serve Internet). Durante la scrittura (1-3 minuti) niente posizioni, ripetitori e chat, e il watchdog della radio non interviene. La radio collegata via WiFi (`connection: wifi`) non si aggiorna: serve il cavo USB. Se la scrittura si interrompe, sulle ESP32 il bootloader non si cancella: si riprova da `/firmware` o dalla pagina.

**Ripetitori**: il firmware non passa dalla rete LoRa, che è troppo lenta. MeshWatch legge la versione di ogni ripetitore con `ver` (al massimo una volta al giorno, durante il giro), la mostra in Gestione e in `/firmware` e avvisa su Telegram quando ne esce una più recente. Per aggiornarlo, sul posto: da `/terminale` invia `start ota`, poi collegati al WiFi che il ripetitore accende (ESP32) oppure usa l'app di aggiornamento via Bluetooth (nRF52).

**Controllo automatico** (Gestione → Rete → Firmware MeshCore → *Controllo automatico*): di base ogni domenica alle 9 (ora del Raspberry) MeshWatch controlla le release e avvisa una volta per ogni versione nuova del gateway e per ogni ripetitore rimasto indietro. Gateway e ripetitori hanno ognuno il suo interruttore, giorno (un giorno della settimana oppure *ogni giorno*) e ora; la pagina mostra il prossimo controllo. Se a quell'ora la radio è scollegata o il servizio è fermo, il controllo si fa appena torna, entro la stessa giornata. *Controlla ora* funziona sempre.

## Affidabilità: watchdog, radio, WiFi

- **Watchdog**: ogni 20 secondi il programma controlla che la propria pagina risponda (`/api/health`) e lo dice a systemd. Se per 5 minuti non risponde (programma acceso ma bloccato) systemd lo riavvia da solo (`WatchdogSec=300` nel servizio). Nel registro: `journalctl -u meshwatch | grep -i watchdog`.
- **Riavvio automatico**: se il programma si chiude, systemd lo riavvia dopo 10 secondi (`Restart=always`).
- **Radio**: se la radio si scollega arriva un avviso su Telegram e dopo 3 minuti il programma la ricollega da solo, ritrovando la porta USB anche se è cambiata. Si può ricollegare subito da **Gestione → Sistema** (*Riconnetti radio*).
- **WiFi sempre sveglio**: il risparmio energetico del WiFi del Raspberry, di notte, fa smettere di rispondere il chip finché non si riavvia. L'installazione lo disattiva ([`tools/configura-wifi.sh`](tools/configura-wifi.sh)): all'avvio e a ogni riconnessione del WiFi. Verifica: `iw dev wlan0 get power_save` → `Power save: off`.
- **Cavo di rete → WiFi spento**: se il cavo è collegato e ha un indirizzo IP il WiFi si spegne da solo; staccato il cavo, entro 20 secondi si riaccende e si ricollega. Un cavo collegato senza rete non spegne il WiFi, e un WiFi spento a mano non viene riacceso. Per tenerlo sempre acceso: `sudo touch /etc/meshwatch-wifi-sempre-acceso`. Registro: `journalctl -u meshwatch-wifi-auto`.
- **Tensione bassa**: la scheda Sistema e `/sistema` su Telegram segnalano se il Raspberry ha avuto sottotensione (alimentatore o cavo inadeguati).

## Accesso da Internet

1. Imposta la password admin dalla pagina (al primo accesso a Gestione).
2. Nel config: `web.mode: public` e `web.host: 127.0.0.1`.
3. Cloudflare Zero Trust → *Tunnels* → crea un tunnel, installa `cloudflared` sul Raspberry con il comando proposto, *Public hostname* `mesh.tuodominio.it` → `http://localhost:8080`.
4. Consigliato: *Access → Applications* con policy per email, come secondo lucchetto.

In modalità `public` il login è obbligatorio (anche per la mappa, salvo `public_map: true`), i cookie viaggiano solo su HTTPS e dopo 8 tentativi errati l'IP viene bloccato per 15 minuti (il blocco resta anche se il servizio si riavvia). Accessi e tentativi falliti finiscono nel **Registro attività**. La pagina mostra la posizione di persone in tempo reale: non esporla senza login. Per far vedere la mappa a qualcuno da fuori, meglio creargli un utente *viewer* che usare `public_map: true`.

Per controllare solo da fuori casa, spesso basta il bot Telegram: non richiede di esporre niente.

## Sicurezza

- Il servizio gira con un utente senza privilegi (`meshwatch-svc` nel kit SD); può eseguire come root solo `systemctl reboot` e `systemctl poweroff`.
- Ogni endpoint dell'API dichiara il ruolo minimo (ospite, viewer, admin); un test ([`tests/test_permissions.py`](tests/test_permissions.py)) fallisce se se ne aggiunge uno senza dichiararlo.
- Cookie di sessione `HttpOnly`, `SameSite=Strict`, `Secure` in modalità `public`; intestazioni `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- Blocco dell'IP per 15 minuti dopo 8 tentativi di login errati.
- Kit SD: SSH consentito solo all'utente `meshwatch`, root disattivato via SSH.

Come sono salvate le password:

| Cosa | Dove | Come |
|---|---|---|
| utenti della pagina | database | solo hash PBKDF2-SHA256 (200.000 iterazioni, sale casuale): non si possono rileggere |
| ripetitori | database | in chiaro: MeshWatch le manda al ripetitore a ogni login. La pagina non le mostra |
| token Telegram | `config.yaml` | in chiaro: serve a ogni avvio |
| password del backup | database | in chiaro: serve per i backup automatici. Protegge le copie che escono dal Raspberry, non la SD |

Chi ha in mano la SD ha accesso a tutto: tienila al sicuro come il Raspberry.

## Dove stanno i file

| | Kit SD (DietPi) | `install.sh` |
|---|---|---|
| programma | `/opt/meshwatch` | cartella del clone |
| venv | `/opt/meshwatch/venv` | `./venv` |
| config da modificare | `meshwatch-config.yaml` sulla SD (`/boot/firmware/` o `/boot/`) | `./config.yaml` |
| config in uso | `/var/lib/meshwatch/config.yaml` (ricopiato dalla SD a ogni avvio) | `./config.yaml` |
| database | `/var/lib/meshwatch/meshwatch.db` | `./meshwatch.db` |
| cache delle mappe | `/var/lib/meshwatch/tiles.db` | `./tiles.db` |
| firmware scaricato (temporaneo) | `/tmp/meshwatch-firmware/` | idem |
| file del ripristino | `/var/lib/meshwatch/.restore/` | `./.restore/` |
| versione precedente (aggiornamento) | `/opt/meshwatch/.update/` | `./.update/` |
| servizio | `/etc/systemd/system/meshwatch.service` | idem |
| permessi riavvio/spegnimento | `/etc/sudoers.d/meshwatch` | idem |
| utente del servizio | `meshwatch-svc` | il tuo utente |
| log dell'installazione | `meshwatch-install.log` sulla SD | a schermo |

## Comandi utili

```bash
sudo systemctl status meshwatch        # stato del servizio
sudo systemctl restart meshwatch       # riavvio (dopo una modifica al config)
journalctl -u meshwatch -f             # registro in diretta
journalctl -u meshwatch --since today  # registro di oggi
ls /dev/serial/by-id/                  # radio USB collegate
iw dev wlan0 get power_save            # deve essere "off"
vcgencmd get_throttled                 # 0x0 = nessuna sottotensione
curl -s http://localhost:8080/api/health
```

## Risoluzione dei problemi

| Problema | Cosa controllare |
|---|---|
| `meshwatch.local` non si apre | usa l'IP del Raspberry (dal router o `hostname -I`); su Windows/Android il nome `.local` non sempre funziona |
| la pagina non si apre per niente | `systemctl status meshwatch` e `journalctl -u meshwatch -n 50`; con il kit SD, primo avvio non finito: guarda `meshwatch-install.log` sulla SD |
| il servizio esce subito con "web.mode è 'public' ma non ci sono utenti" | crea prima l'admin in modalità `lan`, oppure usa `web.users` con `meshwatch hashpw` |
| radio non trovata / "permission denied" sulla porta | radio con firmware **Companion USB** (non Repeater o Room Server); utente nel gruppo `dialout`; prova a fissare `serial_port` con il percorso da `/dev/serial/by-id/` |
| la radio si scollega spesso | alimentatore e cavo USB (`vcgencmd get_throttled`), cavo dati e non solo ricarica, hub USB alimentato |
| il dispositivo non risponde alla posizione | nell'app MeshCore del dispositivo: gateway tra i *preferiti* e telemetria posizione consentita; nome del contatto identico; il dispositivo deve essere raggiungibile da un ripetitore; prova *azzera percorso* nella rubrica |
| in movimento non risponde quando passa da un ripetitore all'altro | MeshWatch prova prima il percorso salvato e poi in flood (due volte per le richieste a mano), accetta anche le risposte in ritardo e, se non risponde, riprova dopo pochi minuti; se si sta spostando o la richiesta prima è andata a vuoto parte subito in flood. Nel registro (`journalctl -u meshwatch \| grep Telemetria`) si vede a quale tentativo risponde. Sul dispositivo: nell'app MeshCore azzera il percorso verso il gateway, così risponde lungo la strada nuova |
| un ripetitore si sente (sulla mappa "non in rubrica") ma non risponde | il gateway non l'ha messo in rubrica: in **Gestione → Rete → Rubrica del gateway** cercalo tra i nodi in attesa e premi **Aggiungi**; la nota sopra l'elenco e **Aggiunta automatica** dicono perché è rimasto fuori (tipo escluso, rubrica piena, troppi salti) |
| posizione arriva ma senza coordinate | il GPS non ha il fix (al chiuso): i sensori vengono salvati comunque |
| ripetitore senza statistiche | password admin o guest del ripetitore corretta; ripetitore nella rubrica del gateway |
| il bot non risponde | token corretto; chat ID in `allowed_chat_ids` (il bot lo dice scrivendogli `/start`); Internet sul Raspberry; nel registro cerca `Telegram` |
| "Solo le chat admin possono farlo" | la chat deve essere in `admin_chat_ids` (se la lista non è vuota); in un gruppo anche chi scrive deve essere in `admin_user_ids` o avere la sua chat privata in `admin_chat_ids` |
| nomi senza accenti nella mappa di Telegram | `sudo apt install fonts-dejavu-core` |
| riavvio/spegnimento dalla pagina dà "permesso mancante" | esegui il comando di [Riavvio e spegnimento](#riavvio-e-spegnimento-dalla-pagina) |
| l'aggiornamento dalla pagina non è disponibile | schede prima della 1.1: [abilita gli aggiornamenti](#casi-particolari); con `install.sh` la cartella deve essere un clone git; il Raspberry deve raggiungere GitHub |
| dopo un aggiornamento è tornata la versione vecchia | la nuova non partiva: lo segnala la pagina; guarda `journalctl -u meshwatch` e apri una issue |
| di notte la pagina smette di rispondere | WiFi in risparmio energetico: `sudo bash tools/configura-wifi.sh` (vedi [Affidabilità](#affidabilità-watchdog-radio-wifi)) |
| password admin dimenticata | via SSH: `sqlite3 /var/lib/meshwatch/meshwatch.db "UPDATE users SET password_hash='<hash>' WHERE username='admin'"` con l'hash di `meshwatch hashpw`, poi riavvia (a servizio fermo; con `install.sh` il database è nella cartella del programma) |
| la scheda Statistiche ha pochi dati o niente pacchetti all'ora | lo storico si riempie con gli advert che arrivano dopo l'installazione; pacchetti, SNR e RSSI servono un firmware companion 1.7 o più recente sul gateway |
| non arrivano gli avvisi dei nodi nuovi o spariti | sono spenti all'inizio: **Gestione → Telegram → Avvisi nodi** |
| aggiornamento del firmware non proposto o fermo | radio collegata via USB (non WiFi); scheda riconosciuta o scelta dall'elenco; RP2040 e STM32 vanno aggiornate dal PC; se le partizioni sono diverse serve un'installazione completa dal PC; il Raspberry deve raggiungere GitHub e PyPI (per `esptool`/`adafruit-nrfutil`) |
| la dashboard pubblica non si aggiorna | **Gestione → Dashboard**: invio acceso, indirizzo `https://` e token uguale a quello del sito; l'errore dell'ultimo invio dice se il token è rifiutato (401), l'indirizzo è sbagliato (404) o il sito non è raggiungibile; prova **Invia ora** |
| SD piena | **Gestione → Sistema**: riduci i giorni di conservazione, svuota o riduci la cache delle mappe |

## Limiti

- Se il dispositivo è dove nessun ripetitore lo sente, la richiesta va a vuoto: resta l'ultima posizione con l'orario.
- Ogni richiesta occupa la radio per qualche secondo: intervalli sotto i 10 minuti non sono consigliati.
- Il dispositivo tracciato deve rispondere alla telemetria anche senza telefono collegato: va verificato sul campo.
- Una sola radio gateway per istanza.
- La rubrica della radio ha un numero limitato di contatti: tienila pulita dalla Gestione.

## API

La pagina usa un'API JSON sotto `/api/` (FastAPI). L'autenticazione è con il cookie di sessione ottenuto da `POST /api/login` (`{"username": "...", "password": "..."}`). Ruolo minimo: **ospite** = senza login se la mappa è libera, **viewer**, **admin**; **libero** = sempre accessibile.

<details>
<summary>Elenco degli endpoint</summary>

| Metodo | Percorso | Ruolo | Descrizione |
|---|---|---|---|
| GET | `/` | libero | pagina |
| GET | `/api/health` | libero | il server è vivo (usato dal watchdog) |
| POST | `/api/login` · `/api/logout` | libero | accesso · uscita |
| GET | `/api/me` | libero | utente collegato, stato della configurazione iniziale |
| POST | `/api/setup` | libero (solo senza utenti, mai in `public`) | crea il primo admin |
| GET | `/api/state?hours=24` | ospite | dispositivi, posizioni, ripetitori, gateway, radio |
| GET | `/api/events` | ospite | eventi in tempo reale (Server-Sent Events) |
| GET | `/api/tiles/{layer}/{z}/{x}/{y}` | ospite | tessere della mappa dalla cache |
| GET | `/api/chat` | viewer | conversazioni |
| GET | `/api/chat/messages?kind=&peer=&before=` | viewer | messaggi di una conversazione |
| GET | `/api/chat/updates?after=` | viewer | messaggi nuovi |
| POST | `/api/chat` · `/api/chat/read` | viewer | invia un messaggio · segna come letti |
| DELETE | `/api/chat?kind=&peer=` | admin | cancella una conversazione |
| GET | `/api/network` | viewer | nodi e collegamenti della rete |
| GET | `/api/coverage?days=30&tracker=&cell=250` | viewer | celle della mappa di copertura |
| POST | `/api/network/neighbours` | admin | chiede subito i vicini ai ripetitori |
| GET | `/api/stats?days=30` | viewer | statistiche della rete (scheda Statistiche): `days` = periodo (7–90) di andamento, nodi, confronto, canale e distanze |
| GET | `/api/stats/node/{chiave}?days=30` | viewer | dettaglio di un nodo: segnale nel tempo, advert al giorno e per ora, salti, silenzi, chi lo ritrasmette, distanza |
| GET · PUT | `/api/alerts/nodes` | admin | avvisi per i nodi nuovi e spariti |
| GET · PUT | `/api/alerts/charts` | admin | grafico sotto gli avvisi di Telegram |
| GET · PUT | `/api/solar` | admin | previsione solare: impostazioni e stato di ogni ripetitore |
| POST | `/api/solar/refresh` | admin | scarica subito il meteo dei ripetitori solari |
| GET · PUT | `/api/publish` | admin | impostazioni della dashboard pubblica (il token non torna mai indietro) |
| POST | `/api/publish/send` | admin | invia subito le statistiche al sito |
| GET | `/api/publish/preview` | admin | i dati esatti che vengono inviati |
| POST | `/api/trackers/{tid}/poll` | viewer | chiede subito la posizione |
| POST · PUT · DELETE | `/api/trackers`, `/api/trackers/{tid}` | admin | aggiungi · modifica · rimuovi un dispositivo |
| DELETE | `/api/trackers/{tid}/track` · `/api/track` | admin | cancella la traccia di uno · di tutti |
| GET · POST · DELETE | `/api/trackers/{tid}/rules[/{rid}]` | admin | soglie dei sensori |
| POST | `/api/repeaters/poll` | admin | interroga subito i ripetitori |
| POST · DELETE | `/api/repeaters`, `/api/repeaters/{name}` | admin | aggiungi/modifica · rimuovi un ripetitore |
| GET | `/api/admin` | admin | dati della scheda Gestione |
| POST · PUT · DELETE | `/api/users`, `/api/users/{username}` | admin | utenti della pagina |
| GET · POST | `/api/firmware` · `/api/firmware/check` | admin | versioni di gateway e ripetitori, ultima release · controlla subito |
| GET · PUT | `/api/firmware/schedule` | admin | controllo automatico di gateway e ripetitori: interruttore, giorno, ora e prossimo controllo (le modifiche finiscono nel registro attività) |
| PUT · POST | `/api/firmware/board` · `/api/firmware/update` | admin | scheda del gateway · aggiorna il gateway (`{"board": …, "confirm": true}`) |
| POST | `/api/firmware/repeaters` | admin | rilegge la versione dei ripetitori |
| GET · POST | `/api/gateway?hours=24` | admin | stato e storico delle statistiche · configurazione della radio |
| POST | `/api/gateway/reboot` · `/api/radio/reconnect` · `/api/advert` | admin | riavvia la radio · ricollega · advert |
| GET | `/api/contacts` | admin | rubrica del gateway |
| POST | `/api/contacts/refresh` | admin | rilegge la rubrica |
| POST | `/api/contacts/{key}/reset_path` · `/favorite` | admin | azzera percorso · preferito |
| DELETE | `/api/contacts/{key}?force=` | admin | rimuove un contatto |
| POST | `/api/contacts/pending/{key}` | admin | aggiunge un nodo in attesa |
| PUT | `/api/contacts/settings` | admin | aggiunta manuale dei contatti |
| PUT | `/api/contacts/autoadd` | admin | aggiunta automatica: tipi, sostituzione con la rubrica piena, limite di salti |
| GET · PUT | `/api/contacts/cleanup` | admin | pulizia della rubrica: impostazioni e anteprima |
| POST | `/api/contacts/cleanup/run` | admin | pulisce subito la rubrica (mai i preferiti) |
| GET | `/api/system` | admin | stato del Raspberry |
| POST | `/api/system/reboot` · `/api/system/poweroff` | admin | riavvio · spegnimento |
| GET | `/api/update` | admin | stato dell'aggiornamento |
| POST | `/api/update/check` · `/api/update/apply` | admin | controlla · installa |
| GET · PUT | `/api/maintenance` | admin | conservazione dati, backup settimanale e cosa inviare (`backup_kind`), password del backup |
| POST | `/api/maintenance/purge` | admin | pulizia immediata |
| GET | `/api/backup?kind=…` | admin | scarica il backup (zip): `configurazione`, `dati` o `completo` (predefinito) |
| POST | `/api/backup/telegram?kind=…` | admin | manda subito il backup su Telegram (senza `kind`: quello scelto in Gestione) |
| GET | `/api/restore` | admin | stato del ripristino |
| POST | `/api/restore/check` · `/apply` · `/undo` | admin | verifica · applica (`data`, `settings`, `config`) · annulla un ripristino |
| GET · PUT | `/api/telegram/report` | admin | riepilogo giornaliero e settimanale (`weekly`, `weekly_day` 0 = lunedì, `weekly_time`) |
| POST | `/api/telegram/report/send?kind=day` | admin | manda subito il riepilogo (`kind=week`: quello settimanale della rete) |
| GET · PUT | `/api/alerts/battery` | admin | avvisi batteria bassa |
| GET · PUT | `/api/tilecache` | admin | cache delle mappe |
| POST | `/api/tilecache/clear` | admin | svuota la cache |
| GET | `/api/audit` | admin | registro attività |
| GET | `/api/cli/{node}` | admin | storico del terminale di un ripetitore |
| POST | `/api/cli` | admin | comando CLI a un ripetitore |

</details>

Esempio:

```bash
curl -c c.txt -H 'Content-Type: application/json' -d '{"username":"admin","password":"..."}' http://meshwatch.local:8080/api/login
curl -b c.txt http://meshwatch.local:8080/api/state
```

## Database

SQLite in `meshwatch.db`; lo schema viene creato e aggiornato da solo all'avvio ([`meshwatch/db.py`](meshwatch/db.py)).

| Tabella | Contenuto |
|---|---|
| `trackers` | dispositivi seguiti e loro impostazioni |
| `positions` | posizioni ricevute, con batteria, salti, percorso e provenienza (`src`: risposta alla telemetria o advert) |
| `tracker_polls` | ogni richiesta di posizione, riuscita o no (mappa della copertura), con l'esito del primo tentativo diretto per giudicare il percorso |
| `sensor_readings` · `sensor_rules` | letture dei sensori · soglie di avviso |
| `repeaters` · `repeater_status` | ripetitori configurati · statistiche nel tempo (con traffico, duplicati, airtime, coda ed errori) |
| `gateway_stats` | statistiche del gateway nel tempo, per i grafici |
| `neighbours` · `link_history` | vicini dei ripetitori (mappa della rete) · loro SNR nel tempo |
| `nodes` · `node_adverts` | ogni nodo sentito dal gateway · ogni advert ricevuto (salti, SNR, RSSI) |
| `rx_hourly` | pacchetti sentiti dalla radio, contati per ora e per tipo |
| `messages` | chat |
| `cli_log` | comandi del terminale e risposte |
| `users` · `login_failures` | utenti della pagina · tentativi falliti (blocco IP) |
| `audit` | registro attività |
| `settings` | impostazioni cambiate dalla pagina (comprese quelle della dashboard pubblica) |

La cache delle mappe è in un database separato, `tiles.db` (tabella `tiles`).

## Struttura del codice

```
meshwatch/            pacchetto Python
  __main__.py         avvio (python -m meshwatch -c config.yaml), comando hashpw
  mesh.py             comunicazione con la radio (libreria meshcore)
  core.py             interrogazioni periodiche, avvisi, stato
  netstats.py         statistiche della rete: storico dei nodi, pacchetti, disponibilità, batteria, collegamenti, salute
  topology.py         punti critici della rete (grafo dei collegamenti noti, punti di articolazione)
  solar.py            ripetitori solari: meteo da Open-Meteo e previsione della batteria
  addressbook.py      pulizia della rubrica del gateway (non tocca i preferiti)
  graphs.py           dati dei grafici per Telegram (/grafico e avvisi)
  publish.py          dashboard pubblica: riassunto delle sole statistiche inviato a un sito esterno
  db.py               SQLite: dispositivi, posizioni, ripetitori, utenti, impostazioni
  web/                API FastAPI e pagina, divisa per area:
    __init__.py       create_app: middleware, pagina, salute
    session.py        login, primo avvio, stato della mappa, eventi in tempo reale
    chat.py           chat
    network.py        rete, copertura, statistiche, ripetitori, gateway, rubrica, firmware, terminale
    trackers.py       dispositivi e regole dei sensori
    manage.py         utenti, dashboard, sistema, aggiornamento, manutenzione, ripristino, backup, registro
    common.py         costanti condivise
    models.py         modelli delle richieste (pydantic)
  bot/                bot Telegram, diviso per area:
    __init__.py       classe Bot: avvio, permessi, scelta del dispositivo, pulsanti
    common.py         costanti, tastiera, pulsanti e funzioni di servizio
    devices.py        posizione, traccia, statistiche, sensori, percorso, diretta, mappa
    network.py        nodi, grafici, interrogazioni, preferiti, terminale
    manage.py         sistema, riepilogo giornaliero, aggiornamento, firmware, backup
  charts.py           immagini per Telegram: mappa (traccia, gateway, ripetitori) e grafici nel tempo
  auth.py             login e sessioni
  system.py           stato del Raspberry, riavvio/spegnimento
  updater.py          aggiornamento dalla pagina (GitHub), con ripristino
  firmware.py         firmware MeshCore: aggiornamento del gateway (esptool / nrfutil), versioni dei ripetitori
  firmware_boards.py  modello dichiarato dalla scheda → build MeshCore (generato da tools/genera-schede-firmware.py)
  maintenance.py      pulizia dei dati vecchi e backup
  restore.py          ripristino di un backup dalla pagina
  events.py           notifiche in tempo reale alla pagina (Server-Sent Events)
  tiles.py            cache delle tessere delle mappe (tiles.db)
  watchdog.py         segnale a systemd finché la pagina risponde (riavvio se si blocca)
web/index.html        struttura della pagina
web/assets/app.css    stile
web/assets/js/        script della pagina, moduli ES (index.html carica solo main.js):
  core.js             stato condiviso, utilità, chiamate all'API, avvisi con Annulla, conferme, login
  map.js              mappa e livelli (tracce, rete, copertura), legenda, riproduzione della traccia
  nodes.js            colonna dei nodi: dispositivi, ripetitori, terminale
  chat.js             chat
  admin.js            scheda Gestione
  stats.js            scheda Statistiche (grafici SVG, tabelle, avvisi nodi)
  publish.js          Gestione → Dashboard (dashboard pubblica)
  main.js             avvio: schede, periodo, aggiornamento, tempo reale
web/vendor/           Leaflet
tools/
  guard.sh                  ripristino della versione precedente se un aggiornamento non parte
  configura-servizio.sh     servizio systemd del kit SD
  abilita-aggiornamenti.sh  abilita l'aggiornamento dalla pagina sulle schede prima della 1.1
  configura-wifi.sh         WiFi senza risparmio energetico, spento col cavo di rete
  genera-schede-firmware.py rigenera meshwatch/firmware_boards.py dalle build di MeshCore
sd-kit/               preparazione e aggiornamento della SD DietPi da Windows
  PREPARA-SD.bat / prepara-sd.ps1       prepara una SD nuova
  AGGIORNA-SD.bat / aggiorna-sd.ps1     aggiorna una SD dal PC
  ABILITA-AGGIORNAMENTI.bat             schede prima della 1.1
  Automation_Custom_Script.sh           installazione al primo avvio di DietPi
  LEGGIMI.txt                           istruzioni passo passo
install.sh            installazione manuale su Raspberry Pi OS / Debian
meshwatch.service     modello del servizio systemd usato da install.sh
config.example.yaml   config di esempio
tests/                test con radio simulata
docs/screenshots/     immagini di questo README
```

## Sviluppo e test

```bash
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt httpx pyflakes playwright
./venv/bin/python -m playwright install chromium   # una volta, per il test nel browser
```

```bash
for t in tests/test_*.py tests/check_page.py; do ./venv/bin/python "$t" || break; done
./venv/bin/python -m pyflakes meshwatch tests
```

I test usano una radio simulata: non serve hardware. `test_page_flows.py` prova nel browser i flussi della pagina (schede da tastiera, menu, pausa con Annulla, popup, legenda, riproduzione, periodo personalizzato, conferme, stati vuoti). Senza Playwright i test nel browser vengono saltati; `check_page.py` usa `node` per controllare la sintassi JavaScript.

### Test

A ogni push e pull request GitHub Actions ([`.github/workflows/test.yml`](.github/workflows/test.yml)) esegue i test con Python 3.11 (come DietPi / Raspberry Pi OS Bookworm) e 3.13, il controllo degli errori nel codice, la pagina in un browser vero e la sintassi degli script di shell.

| Test | Cosa controlla |
|---|---|
| `test_smoke.py` | database, ruoli, scheduler, manutenzione, intervallo adattivo, radio |
| `test_chat.py` | chat, rubrica del gateway, mappa della rete, coda della radio |
| `test_update.py` | aggiornamento dalla pagina e ripristino della versione precedente |
| `test_firmware.py` | firmware MeshCore: release, scelta della scheda, scrittura ESP32/nRF52 simulata, errori, ripetitori, pagina e bot |
| `test_features.py` | sensori e soglie, percorsi, copertura, tempo reale, comandi, permessi e pulsanti del bot, recupero rapido della posizione, posizioni dagli advert, attese adattive |
| `test_tiles.py` | cache delle mappe con un server delle mappe finto: scadenza, 304, senza Internet, spazio massimo |
| `test_restore.py` | ripristino dalla pagina: password, file non validi, avvisi, applicazione al riavvio, annullamento, kit SD |
| `test_netstats.py` | statistiche della rete: storico dei nodi, doppioni, avvisi nodi nuovi e spariti, disponibilità, previsione della batteria, confronto, collegamenti, API |
| `test_publish.py` | dashboard pubblica: niente dispositivi seguiti né companion, posizioni approssimate, sezioni, token, API |
| `test_permissions.py` | **ogni** endpoint dell'API per ospite, viewer e admin; fallisce se se ne aggiunge uno senza dichiarare chi può usarlo |
| `test_system_power.py` | stato dell'alimentazione (tensione bassa) letto da `hwmon` anche sui kernel recenti |
| `test_watchdog.py` | watchdog di systemd: segnale finché la pagina risponde, riavvio se si blocca |
| `check_page.py` | file della pagina, id usati dagli script, sintassi JavaScript (serve node) |
| `test_page_browser.py` | la pagina in Chromium su computer e telefono, tutte le schede, nessun errore JavaScript |

### Contribuire

- Testi della pagina, del bot e dei commenti sono in italiano semplice: mantieni lo stesso stile.
- Ogni nuovo endpoint dell'API va dichiarato in `tests/test_permissions.py`.
- Prima di aprire una pull request esegui i test e `pyflakes`; la CI deve essere verde.
- Segnalazioni e proposte: [issue su GitHub](https://github.com/davide-brugnoni/meshwatch/issues).

## Licenza

MIT — vedi [LICENSE](LICENSE).

## Contatti

- **Autore**: Davide Brugnoni
- **Email**: [davide.brugnoni@gmail.com](mailto:davide.brugnoni@gmail.com)
- **Sito**: [davidebrugnoni.dev](https://davidebrugnoni.dev)
