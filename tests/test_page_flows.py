"""Flussi principali della pagina in un browser vero (Chromium headless), con radio simulata.
Esecuzione:  pip install playwright && python -m playwright install chromium
             python tests/test_page_flows.py

Complementare a test_page_browser.py (che passa per tutte le schede): qui si seguono i
percorsi di un utente dall'inizio alla fine.
- login: credenziali errate, poi giuste; schede da tastiera con i ruoli ARIA;
- dispositivo: stato, menu "⋯", pausa con Annulla, cancella traccia con Annulla e senza;
- mappa: popup del punto (percorso, distanza), legenda, riproduzione, periodo personalizzato;
- conferme in stile della pagina: Annulla non fa nulla, Conferma sì;
- notifiche: gli errori restano finché non si chiudono;
- statistiche: riquadri con tendenza che portano al filtro giusto;
- stati vuoti con il pulsante per aggiungere;
- dati del server: punti con percorso, periodo con `until`, valori precedenti per le tendenze.
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from meshwatch.auth import Auth  # noqa: E402
from meshwatch.web import create_app  # noqa: E402
from tests.test_page_browser import check, launch, sample_data, start_server  # noqa: E402


def server_data(core, db):
    """Quello che la pagina riceve: senza browser, così un errore qui si capisce subito."""
    app = create_app(core, Auth(db), {"mode": "lan"})
    c = TestClient(app)
    guest = c.get("/api/state?hours=24").json()
    check(guest["trackers"][0]["track"] and all("via" not in p for p in guest["trackers"][0]["track"]),
          "server: l'ospite vede i punti ma non i ripetitori attraversati")
    c.post("/api/login", json={"username": "admin1", "password": "segreto1"})
    s = c.get("/api/state?hours=24").json()
    pts = s["trackers"][0]["track"]
    with_route = [p for p in pts if p.get("via")]
    check(with_route and with_route[0]["via"] == ["Rip-Monte", "Rip-Valle"] and with_route[0]["hops"] == 2,
          "server: ogni punto ha salti e ripetitori della risposta che l'ha portato")
    old = int(time.time()) - 30 * 86400
    s2 = c.get(f"/api/state?hours=24&until={old}").json()
    check(s2["range"]["until"] == old and not s2["trackers"][0]["track"] and not s2["repeaters"][0]["history"],
          "server: periodo personalizzato (until) senza punti né storico fuori periodo")
    mid = pts[10]["ts"]
    s3 = c.get(f"/api/state?hours=2&until={mid}").json()
    check(s3["trackers"][0]["track"] and all(mid - 7200 <= p["ts"] <= mid for p in s3["trackers"][0]["track"]),
          "server: periodo personalizzato con i soli punti dentro")
    st = c.get("/api/stats").json()
    prev = st["summary"]["prev"]
    check({"active_24h", "nodes", "new_7d", "adverts_24h", "packets_24h"} <= set(prev) and "pct_prev_7d" in st["availability"][0],
          "server: valori del periodo precedente per le tendenze dei riquadri")


def main():
    core, db = sample_data()
    server_data(core, db)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("SKIP playwright non installato (pip install playwright && python -m playwright install chromium)")
        return
    server, url = start_server(create_app(core, Auth(db), {"mode": "lan"}))
    with sync_playwright() as pw:
        browser = launch(pw)

        def page(viewport=None):
            ctx = browser.new_context(viewport=viewport or {"width": 1280, "height": 800})
            ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(url) and "/api/tiles/" not in r.request.url
                      else r.abort())
            p = ctx.new_page()
            p.errors = []
            p.on("pageerror", lambda e: p.errors.append(str(e)))
            p.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and p.errors.append(m.text))
            p.goto(url)
            p.wait_for_selector("#trackers .trk", state="attached", timeout=10000)
            return p

        # ---------- login
        p = page()
        p.click("#login-btn")
        p.fill("#login-form [name=username]", "admin1")
        p.fill("#login-form [name=password]", "sbagliata")
        p.click("#login-form .primary")
        p.wait_for_function("document.getElementById('login-err').textContent === 'Credenziali errate'")
        check(True, "login: credenziali errate segnalate")
        p.fill("#login-form [name=password]", "segreto1")
        p.click("#login-form .primary")
        p.wait_for_selector("body.admin #trackers .trk", timeout=10000)
        check(p.inner_text("#whoami") == "admin1", "login: entrato come admin")

        # ---------- schede da tastiera
        p.focus("#tab-map")
        p.keyboard.press("ArrowRight")
        p.wait_for_selector("body.tab-chat")
        check(p.get_attribute("#tab-chat", "aria-selected") == "true" and p.get_attribute("#tab-map", "aria-selected") == "false",
              "schede: frecce da tastiera e aria-selected")
        p.keyboard.press("End")
        p.wait_for_selector("body.tab-admin")
        check(p.evaluate("document.activeElement.id") == "tab-admin", "schede: Fine porta all'ultima scheda")
        p.click("#tab-map")

        # ---------- scheda del dispositivo: stato e menu
        check("aggiornato" in p.inner_text("#trackers .stbadge"), "dispositivo: stato \"aggiornato\" a colpo d'occhio")
        check(p.locator("#trackers input[type=number]").count() == 0 and p.locator("#trackers .trk-acts button").count() == 3,
              "dispositivo: scheda compatta (Chiedi posizione, Centra, ⋯), intervallo solo in Gestione")
        p.click("#trackers button.more")
        items = p.locator(".menu [role=menuitem]").all_inner_texts()
        check(items == ["Apri in Google Maps", "Metti in pausa", "Modifica (intervallo, orari, avvisi)", "Cancella traccia…"],
              "dispositivo: menu ⋯ con le azioni secondarie")
        p.keyboard.press("Escape")
        check(p.locator(".menu").count() == 0 and p.evaluate("document.activeElement.classList.contains('more')"),
              "menu: Esc chiude e rimette il fuoco sul pulsante")
        # pausa con Annulla
        p.click("#trackers button.more")
        p.click(".menu :text('Metti in pausa')")
        p.wait_for_selector("#trackers .stbadge.pause")
        check(db.tracker(1)["paused"], "pausa: applicata subito")
        p.click("#toast .undo")
        p.wait_for_selector("#trackers .stbadge.ok")
        check(not db.tracker(1)["paused"], "pausa: Annulla la toglie")
        # modifica: porta al modulo in Gestione
        p.click("#trackers button.more")
        p.click(".menu :text('Modifica')")
        p.wait_for_selector("#form-tracker:not([hidden])")
        check(p.input_value("#form-tracker [name=interval_min]") == "30", "dispositivo: Modifica apre il modulo in Gestione")
        p.click("#form-tracker .cancel")
        p.click("#tab-map")

        # ---------- mappa: popup del punto, legenda, riproduzione
        n0 = db._one("SELECT COUNT(*) AS n FROM positions")["n"]
        check(p.evaluate("document.body.classList.contains('map-net')"), "mappa: la prima volta parte dalla rete")
        p.click("#map-mode [data-mode=trk]")
        p.wait_for_function("document.getElementById('map')._mw.trackLayer.getLayers().length > 8")
        # i punti sono sul canvas: si clicca dove sta il nono punto della traccia
        xy = p.evaluate("""() => { const m = document.getElementById('map')._mw;
          const q = m.trackLayer.getLayers().filter(l => l instanceof L.CircleMarker)[8];
          const c = m.map.latLngToContainerPoint(q.getLatLng()), r = m.map.getContainer().getBoundingClientRect();
          return [r.left + c.x, r.top + c.y]; }""")
        p.mouse.click(*xy)
        p.wait_for_selector(".pt-pop")
        pop = p.inner_text(".pt-pop")
        check("Dal punto prima" in pop and "Quota" in pop and "Apri in Google Maps" in pop, "mappa: popup del punto con distanza e quota")
        p.click(".legend-btn")
        check("Escursionista" in p.inner_text("#legend-panel") and "ultima posizione" in p.inner_text("#legend-panel"),
              "mappa: legenda con i dispositivi")
        p.click(".legend-btn")
        p.click(".pb-ctl a")
        p.wait_for_selector("#pb:not([hidden])")
        p.click("#pb-play")   # pausa
        p.fill("#pb-slider", p.get_attribute("#pb-slider", "min"))
        check(p.locator("#pb-time").inner_text() != "", "riproduzione: cursore e ora del momento")
        p.keyboard.press("Escape")
        p.wait_for_selector("#pb", state="hidden")
        check(True, "riproduzione: Esc la chiude")

        # ---------- periodo personalizzato: un mese fa, nessuna posizione
        p.select_option("#range", "custom")
        p.wait_for_selector("#dlg-range[open]")
        p.fill("#form-range [name=from]", time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - 40 * 86400)))
        p.fill("#form-range [name=to]", time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - 35 * 86400)))
        p.click("#form-range .primary")
        p.wait_for_selector("#map-empty:not([hidden])")
        check("→" in p.locator("#range option[value=custom]").inner_text() and "periodo scelto" in p.inner_text("#map-empty"),
              "periodo personalizzato: nessuna posizione, con messaggio sulla mappa")
        p.click("#map-empty-btn")   # allarga: torna a un periodo fisso
        p.wait_for_selector("#map-empty", state="hidden")
        check(p.input_value("#range") == "12", "mappa vuota: \"Allarga il periodo\" mostra di nuovo le posizioni")
        p.select_option("#range", "24")

        # ---------- conferma in stile della pagina
        p.click("#tab-admin")
        p.click("#adm-nav [data-sec=rete]")
        p.click("#adm-reps button:has-text('Rimuovi')")
        p.wait_for_selector("#dlg[open]")
        check(p.inner_text("#dlg-target") == "Rip-Monte" and p.evaluate("document.activeElement.id") == "dlg-cancel",
              "conferma: mostra cosa si tocca e parte da Annulla")
        p.keyboard.press("Escape")
        p.wait_for_selector("#dlg", state="hidden")
        check(db.repeaters(), "conferma: Esc non rimuove niente")
        p.click("#adm-reps button:has-text('Rimuovi')")
        p.click("#dlg-ok")
        p.wait_for_function("!document.querySelector('#adm-reps .item')")
        check(not db.repeaters() and "Aggiungi un ripetitore" in p.inner_text("#adm-reps"),
              "conferma: Rimuovi toglie il ripetitore; al suo posto l'invito ad aggiungerne uno")
        p.click("#tab-map")
        p.wait_for_selector("#reps .empty")
        check("Aggiungi un ripetitore" in p.inner_text("#reps"), "stato vuoto: ripetitori con pulsante")

        # ---------- notifiche: gli errori restano finché non si chiudono
        p.evaluate("async () => (await import('/assets/js/core.js')).toast('Errore di prova', true)")
        p.wait_for_timeout(4500)
        check(p.locator("#toast .toast.err").count() == 1, "notifiche: l'errore resta a schermo")
        p.click("#toast .toast.err .x")
        check(p.locator("#toast .toast.err").count() == 0, "notifiche: × chiude l'errore")

        # ---------- statistiche: riquadri cliccabili con tendenza
        p.click("#tab-stats")
        p.wait_for_selector("#st-kpi .kpi")
        check(p.locator("#st-kpi .kd").count() >= 3, "statistiche: riquadri con il confronto col periodo prima")
        check(p.is_hidden("#st-reload") and "aggiornato" in p.inner_text("#st-updated"),
              "statistiche: in diretta niente pulsante Aggiorna, solo \"aggiornato …\"")
        p.click("#st-kpi .kpi:has-text('Nuovi')")
        check(p.locator("#st-nfilter .on").get_attribute("data-f") == "new", "statistiche: clic su Nuovi filtra i nodi nuovi")
        p.click("#st-kpi .kpi:has-text('Spariti')")
        check(p.locator("#st-nfilter .on").get_attribute("data-f") == "gone", "statistiche: clic su Spariti filtra i nodi spariti")
        p.click("#st-nfilter [data-f=all]")
        # nodi attivi al giorno divisi per tipo, canale e distanze
        check(p.locator("#st-trend svg g.stack").count() >= 7 and "nuovi" in p.inner_text("#st-trend .st-legend"),
              "statistiche: nodi attivi al giorno divisi in ripetitori, altri e nuovi")
        check(p.locator("#st-channel, #st-dist").count() == 2, "statistiche: riquadri canale e distanze")
        # dettaglio di un nodo: clic sul nome, grafici, chiusura
        name = p.locator("#st-nodes .st-nlink").first.inner_text().split("\n")[0]
        p.locator("#st-nodes .st-nlink").first.click()
        p.wait_for_selector("#dlg-node[open] #nd-body .st-kv")
        p.wait_for_selector("#nd-body svg.st-svg")
        check(name in p.inner_text("#nd-title") and "Advert in 30 giorni" in p.inner_text("#nd-body"),
              "dettaglio del nodo: si apre col clic sul nome")
        with p.expect_download() as dl:
            p.click("#nd-body .nd-foot button")
        check(dl.value.suggested_filename.startswith("meshwatch-nodo-"), "dettaglio del nodo: advert in CSV")
        p.click("#nd-close")
        check(not p.evaluate("document.getElementById('dlg-node').open"), "dettaglio del nodo: Chiudi")
        # CSV della tabella dei nodi: separatore ; e intestazioni in italiano
        with p.expect_download() as dl:
            p.click(".st-csv[data-csv=nodes]")
        txt = open(dl.value.path(), encoding="utf-8-sig").read()
        check(txt.startswith("Nome;Chiave;Tipo;Primo visto") and name in txt, "CSV dei nodi pronto per Excel")
        for kind in ("avail", "compare", "channel", "dist"):
            with p.expect_download() as dl:
                p.click(f".st-csv[data-csv={kind}]")
            check(dl.value.suggested_filename.endswith(".csv"), f"CSV: {kind}")
        # periodo unico: cambia tutte le parti e resta ricordato
        p.select_option("#st-days", "7")
        p.wait_for_function("document.getElementById('st-cmp-per').textContent.includes('ultimi 7 giorni')")
        check("Advert 7g" in p.inner_text("#st-nodes thead") and "ultimi 7 giorni" in p.inner_text("#st-ch-per"),
              "periodo unico: tabella dei nodi, confronto e canale seguono il periodo")
        p.reload()
        p.wait_for_selector("#trackers .trk", state="attached")
        check(p.input_value("#st-days") == "7", "periodo ricordato dopo aver ricaricato la pagina")
        p.click("#tab-map")

        # ---------- cancella traccia: Annulla e poi davvero
        p.click("#trackers button.more")
        p.click(".menu :text('Cancella traccia')")
        p.click("#dlg-ok")
        p.wait_for_selector("#toast .undo")
        p.click("#toast .undo")
        p.wait_for_timeout(300)
        check(db._one("SELECT COUNT(*) AS n FROM positions")["n"] == n0, "cancella traccia: Annulla la lascia com'era")
        p.click("#trackers button.more")
        p.click(".menu :text('Cancella traccia')")
        p.click("#dlg-ok")
        p.wait_for_function("document.getElementById('toast').textContent.includes('Eliminati')", timeout=10000)
        check(db._one("SELECT COUNT(*) AS n FROM positions")["n"] == 0, "cancella traccia: dopo qualche secondo è cancellata")
        p.wait_for_selector("#map-empty:not([hidden])")
        check(True, "mappa vuota: messaggio quando non ci sono posizioni")

        # ---------- stato vuoto dei dispositivi
        p.evaluate("() => fetch('/api/trackers/1', {method: 'DELETE'})")
        p.wait_for_selector("#trackers .empty", timeout=5000)
        p.click("#trackers .empty button")
        p.wait_for_selector("#form-tracker:not([hidden])")
        check(p.input_value("#form-tracker [name=label]") == "", "stato vuoto: \"Aggiungi un dispositivo\" apre il modulo vuoto")

        check(not p.errors, "nessun errore JavaScript" + "".join("\n     " + e for e in p.errors))
        browser.close()
    core.events.close()
    server.should_exit = True
    print("Tutti i test superati.")


if __name__ == "__main__":
    main()
