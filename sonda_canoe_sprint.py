# -*- coding: utf-8 -*-
"""
sonda_canoe_sprint.py · versione 0.1 (28/12/2026)
Progetto LA28 · Canoa sprint · scheda 94, sessione 1

COSA FA
-------
Controlla che dai server di GitHub si possano leggere i risultati della canoa
sprint (10 prove olimpiche, Senior, dal 01/01/2025), gara per gara.
NON usa segreti e NON scrive in Notion.

  1. per ogni gara dell'elenco GARE scarica le pagine del cronometrista;
  2. le legge con lettori_canoe_sprint.py (una riga per equipaggio e per gara);
  3. fa i controlli: numero di gare atteso, equipaggi completi, tempi in ordine,
     righe doppie, confronto con le classifiche di Paddle Worldwide;
  4. scarica i libri dei risultati in PDF (Szeged 2025, Mondiali 2025) e ne salva
     il testo: serve per scrivere il loro lettore nella prossima sessione;
  5. prova alcuni siti che dal computer di Gualtiero non rispondevano.

File prodotti: rapporto_sonda.txt, prova_sonda.csv, cartella pagine/

Uso sul computer:  python sonda_canoe_sprint.py            (tutte le gare)
                   python sonda_canoe_sprint.py --solo MTL26  (una gara sola)
"""
import argparse
import csv
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests

import lettori_canoe_sprint as L

# ---------------------------------------------------------------------------
# 1. LE GARE DA LEGGERE
#    attese = numero di gare (batterie + semifinali + finali) delle prove
#    olimpiche contate sul sito il 28/12/2026; None = non ancora contate.
# ---------------------------------------------------------------------------
PW = "https://paddleworldwide.com/competitions/"
SPOT = "https://memosoft.spotfokus.com/timetable/"
EUR = "https://timetable.europecanoeevents.com/"
GARE = [
    # sigla, nome, livello, lettore, indirizzo, parametro, gare attese, pagina Paddle Worldwide (controllo)
    ("POZ25", "2025 ICF Canoe Sprint World Cup Poznan (POL)", "Coppa del Mondo", "domtel",
     "https://wc25.domtel-sport.pl/", "6", 80, None),
    ("ECH25", "2025 ECA Canoe Sprint European Championships Racice (CZE)", "Campionati continentali", "memosoft",
     SPOT + "eventdetail/2025-129/ECA", "2025/129", 40, None),
    ("AFR25", "2025 CAC African Canoe Sprint Championships Luanda (ANG)", "Campionati continentali", "memosoft",
     SPOT + "eventdetail/2025-133/CAC", "2025/133", 11, None),
    ("SEA25", "2025 SEA Games Canoeing (THA)", "Giochi multisport", "imas",
     "https://results.imas-sport.com/results/100000160", "", 2, None),
    ("SZE26", "2026 ICF Canoe Sprint World Cup Szeged (HUN)", "Coppa del Mondo", "digicorp",
     "https://results.szeged2026.com/competitions/2026-icf-canoe-sprint-world-cup/races", "", 109,
     PW + "2026-icf-canoe-sprint-world-cup-szeged-2494"),
    ("BRA26", "2026 ICF Canoe Sprint World Cup Brandenburg (GER)", "Coppa del Mondo", "imas",
     "https://results.imas-sport.com/results/100000033", "", 108, None),
    ("ECH26", "2026 Paddle Europe Sprint Championships Montemor-o-Velho (POR)", "Campionati continentali", "memosoft",
     EUR + "index.php?gmt=1&gmt2=-60", "139", 55, None),
    ("MTL26", "2026 ICF Canoe Sprint World Cup Montreal (CAN)", "Coppa del Mondo", "memosoft",
     SPOT + "eventdetail/147/ICF", "147", 92, PW + "2026-icf-canoe-sprint-paracanoe-world-cup-montreal-2718"),
    ("PAN26", "2026 COPAC Pan American Sprint Championships Montreal (CAN)", "Campionati continentali", "memosoft",
     SPOT + "eventdetail/149/COPAC", "149", 19, None),
    ("MED26", "2026 Mediterranean Games Taranto (ITA)", "Giochi multisport", "microplus",
     "https://crs-ta2026-api.microplustimingservices.com/api/v2/", "GDM2026", 18, None),
    ("WCH26", "2026 Canoe Sprint World Championships Poznan (POL)", "Campionati del Mondo", "domtel",
     "https://wc26.domtel-sport.pl/", "6", 89, PW + "2026-icf-canoe-sprint-and-paracanoe-world-championships-2390"),
    ("AFR26", "2026 CAC African Canoe Sprint Championships Boumerdes (ALG)", "Campionati continentali", "memosoft",
     SPOT + "eventdetail/157/CAC", "157", 8, None),
]

# Libri dei risultati in PDF: per ora si scaricano e si salva il testo
LIBRI = [
    ("SZE25", "2025 ICF Canoe Sprint World Cup Szeged (copia della federazione spagnola)",
     "https://rfep.es/download/3172/sprint/60370/canoe-sprint-world-cup-szeged-2025.pdf"),
    ("WCH25", "2025 ICF Canoe Sprint World Championships Milano",
     "https://cdn.paddleworldwide.com/media/results_cspwch2025.pdf"),
    ("ACH26", "2026 ACC Asian Championships Hefei",
     "https://cdn.paddleworldwide.com/media/2026_acc_canoe_sprint_championships_results_book.pdf"),
]

# Siti che il 28/12/2026 non si aprivano dal browser di Gualtiero
DA_PROVARE = [
    ("infoicf (archivio ICF, usato per lo slalom)", "https://infoicf.mev.atos.net/webICF/searcherOneSport?page=ZZS100R_@@@@@@@@@@@@@@@@@@@@@ENG"),
    ("Szeged 2025", "https://results.szeged2025.com/results/competition/1/races"),
    ("Mondiali 2025 Milano (Microplus)", "https://canoemilan2025-ws.microplustimingservices.com/"),
    ("Asiatici 2026 Hefei (rocklaps)", "https://www.rocklaps.com/h5/"),
]

PAUSA = 1.0                                   # secondi tra una richiesta e l'altra (cortesia)
INTESTAZIONI = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/120 Safari/537.36 (LA28 sonda canoa sprint; uso personale)",
                "Accept-Language": "en"}
CARTELLA = "pagine"

# ---------------------------------------------------------------------------
# 2. SCARICARE LE PAGINE
# ---------------------------------------------------------------------------
sessione = requests.Session()
sessione.headers.update(INTESTAZIONI)
# MemoSoft chiede il fuso orario in un cookie, che nel browser scrive JavaScript.
# Senza, risponde con una pagina vuota.
for dominio in ("memosoft.spotfokus.com", "timetable.europecanoeevents.com"):
    sessione.cookies.set("_gmt_eca_", "1", domain=dominio)
conta, rapporto = Counter(), []


def scrivi(testo=""):
    print(testo, flush=True)
    rapporto.append(testo)


def salva(nome, contenuto):
    os.makedirs(CARTELLA, exist_ok=True)
    modo = {"mode": "wb"} if isinstance(contenuto, bytes) else {"mode": "w", "encoding": "utf-8"}
    with open(os.path.join(CARTELLA, nome), **modo) as f:
        f.write(contenuto)


def scarica(url, tentativi=3):
    """Restituisce la risposta, oppure None dopo 3 tentativi falliti."""
    for n in range(1, tentativi + 1):
        time.sleep(PAUSA)
        conta["richieste"] += 1
        try:
            r = sessione.get(url, timeout=90)
            if r.status_code == 200:
                if "charset" not in r.headers.get("content-type", "").lower():
                    r.encoding = "utf-8"
                return r
            errore = f"risposta {r.status_code}"
            if r.status_code == 404:
                break
        except requests.RequestException as e:
            errore = type(e).__name__
        if n < tentativi:
            time.sleep(3 * n)
    conta["pagine_fallite"] += 1
    scrivi(f"     ! {errore}: {url}")
    return None


def html(url):
    r = scarica(url)
    return r.text if r else ""


# ---------------------------------------------------------------------------
# 3. UNA FUNZIONE PER OGNI SITO: restituisce l'elenco delle gare lette
#    [{"nr", "prova", "turno", "data", "url", "righe"}, ...]
# ---------------------------------------------------------------------------
def leggi_domtel(g):
    base, impreza = g["indirizzo"], g["parametro"]
    prima = html(base)
    if not prima:
        return []
    date = {}                                              # (prova, fase) -> giorno
    for giorno in L.domtel_giorni(prima):
        m = re.search(r'href="(\?[^"]*dzien=' + giorno + r'[^"]*)"[^>]*>\s*(?:<[^>]+>\s*)*DAY', prima)
        pagina = html(urljoin(base, (m.group(1).replace("&amp;", "&") if m else f"?dzien={giorno}&impreza={impreza}")))
        for codice, fase, dzien in L.domtel_programma(pagina):
            if dzien == giorno:
                date[(codice, fase)] = giorno
    out = []
    for codice, prova in sorted(L.DOMTEL_PROVE.items()):
        giorno = date.get((codice, "1")) or next(iter(L.domtel_giorni(prima)), "")
        def indirizzo(fase, serie):
            return f"{base}?seria={serie}&runda={fase}&konkurencja={codice}&dzien={giorno}&impreza={impreza}"
        # l'elenco dei turni e' scritto in ogni pagina della prova; se la prova ha
        # solo la finale, la pagina della batteria e' vuota ma l'elenco c'e' lo stesso
        for nome, fase, serie in L.domtel_turni(html(indirizzo(1, 1)), codice):
            url = indirizzo(fase, serie)
            pagina = html(url)
            m = re.search(r"START:\s*(20\d\d-\d\d-\d\d)", pagina)      # c'e' solo nel sito 2025
            out.append({"nr": None, "prova": prova, "turno": nome, "url": url, "righe": L.domtel_gara(pagina),
                        "data": m.group(1) if m else date.get((codice, fase), "")})
            if len(out) == 1:
                salva(f"{g['sigla']}_esempio.html", pagina)
    return out


def leggi_memosoft(g):
    elenco = html(g["indirizzo"])
    gare = L.memosoft_elenco(elenco, g["parametro"])
    if not gare:                                           # a volte serve una seconda richiesta
        elenco = html(g["indirizzo"])
        gare = L.memosoft_elenco(elenco, g["parametro"])
    if not gare:
        salva(f"{g['sigla']}_elenco.html", elenco)
    base = SPOT if "spotfokus" in g["indirizzo"] else EUR
    for i, x in enumerate(gare):
        x["url"] = urljoin(base, x["url"]).replace("http://", "https://")
        pagina = html(x["url"])
        x["righe"] = L.memosoft_gara(pagina)
        if i == 0:
            salva(f"{g['sigla']}_esempio.html", pagina)
    return gare


def leggi_imas(g):
    out = []
    for giorno in L.imas_giorni(html(g["indirizzo"] + "?day=all")):
        url = f"{g['indirizzo']}?day={giorno}"
        for x in L.imas_gare(html(url), giorno):
            x["url"] = url
            out.append(x)
    return out


def leggi_digicorp(g):
    gare = L.digicorp_elenco(html(g["indirizzo"]))
    for i, x in enumerate(gare):
        x["url"] = urljoin(g["indirizzo"], x["url"])
        pagina = html(x["url"])
        x["righe"] = L.digicorp_gara(pagina)
        if i == 0:
            salva(f"{g['sigla']}_esempio.html", pagina)
    return gare


def leggi_microplus(g):
    comune = f"competitionCode={g['parametro']}&disciplineCode=CSP&languageCode=ENG"
    r = scarica(f"{g['indirizzo']}schedules/startList?{comune}")
    gare = L.microplus_elenco(r.json()) if r else []
    for x in gare:
        x["nr"] = None
        x["url"] = (f"{g['indirizzo']}results?{comune}&genderCode={x['genere']}&eventCode={x['evento']}"
                    f"&phaseCode={x['fase']}&eventUnitCode={x['unita']}")
        r = scarica(x["url"])
        x["righe"] = L.microplus_gara(r.json()) if r else []
    return gare


LETTORI = {"domtel": leggi_domtel, "memosoft": leggi_memosoft, "imas": leggi_imas,
           "digicorp": leggi_digicorp, "microplus": leggi_microplus}


# ---------------------------------------------------------------------------
# 4. CONTROLLI
# ---------------------------------------------------------------------------
def nome_prova(p):
    return f"{p[0]} {p[1]} {p[2]}m"


def chiave_barca(r):
    """Riconosce lo stesso equipaggio in siti diversi: nazione + primi cognomi, senza accenti."""
    cognomi = sorted(L.senza_accenti(a["nome"]).split()[0] for a in r["atleti"] if a["nome"])
    return r["noc"][:3] + "|" + "/".join(cognomi)


def controlla(gare):
    """Elenco dei problemi trovati nelle gare di un evento."""
    problemi, visti = [], set()
    for x in gare:
        dove = f"{nome_prova(x['prova'])} · {x['turno']}"
        turno = L.riconosci_turno(x["turno"])
        if (x["prova"], turno) in visti:
            problemi.append(f"gara doppia: {dove}")
        visti.add((x["prova"], turno))
        if not re.match(r"Heat|Semifinal|Final [A-F]$", turno[0]):
            problemi.append(f"turno non riconosciuto: {dove}")
        if not x["righe"]:
            problemi.append(f"nessun equipaggio letto: {dove}")
        if not x["data"]:
            problemi.append(f"data mancante: {dove}")
        corsie = [r["corsia"] for r in x["righe"]]
        if len(set(corsie)) != len(corsie):
            problemi.append(f"corsia ripetuta: {dove}")
        posti = int(x["prova"][0][1])                      # K4 -> 4 atleti
        for r in x["righe"]:
            chi = f"{r['noc']} corsia {r['corsia']}"
            if len(r["atleti"]) != posti:
                problemi.append(f"equipaggio di {len(r['atleti'])} invece di {posti}: {dove} · {chi}")
            if not r["noc"]:
                problemi.append(f"nazione mancante: {dove} · {chi}")
            if not r["stato"] and not (r["tempo"] and r["pos"]):
                problemi.append(f"senza tempo o posizione e senza stato: {dove} · {chi}")
        tempi = [L.secondi(r["tempo"]) for r in sorted((r for r in x["righe"] if r["pos"] and r["tempo"]),
                                                       key=lambda r: r["pos"])]
        if tempi != sorted(tempi):
            problemi.append(f"tempi non in ordine di arrivo: {dove}")
    return problemi


def confronta_con_paddle(g, gare):
    """Le barche viste nelle gare devono essere le stesse della classifica finale."""
    classifiche = L.paddle_classifiche(html(g["controllo"]))
    if not classifiche:
        scrivi("     confronto con Paddle Worldwide: pagina senza classifiche")
        return
    uguali = diverse = 0
    for prova in sorted(L.PROVE):
        a = {chiave_barca(r) for x in gare if x["prova"] == prova for r in x["righe"]}
        b = {chiave_barca(r) for r in classifiche.get(prova, [])}
        # 1° della Final A nelle gare = 1° della classifica finale
        finale = [r for x in gare if x["prova"] == prova and L.riconosci_turno(x["turno"])[0] == "Final A"
                  for r in x["righe"] if r["pos"] == 1]
        primo = [r for r in classifiche.get(prova, []) if r["pos"] == 1]
        stesso = bool(finale and primo) and chiave_barca(finale[0]) == chiave_barca(primo[0])
        if a == b and stesso:
            uguali += 1
        else:
            diverse += 1
            scrivi(f"     ≠ {nome_prova(prova)}: barche {len(a)} nelle gare, {len(b)} su Paddle Worldwide"
                   f" · solo gare {sorted(a - b)[:4]} · solo PW {sorted(b - a)[:4]}"
                   + ("" if stesso else " · VINCITORE DIVERSO"))
    scrivi(f"     confronto con Paddle Worldwide: {uguali} prove uguali, {diverse} da guardare")


# ---------------------------------------------------------------------------
# 5. LIBRI IN PDF
# ---------------------------------------------------------------------------
def leggi_libro(sigla, nome, url):
    import io
    import pdfplumber
    r = scarica(url)
    if not r or not r.content.startswith(b"%PDF"):
        scrivi(f"  {sigla} · {nome}: NON scaricato")
        return
    with pdfplumber.open(io.BytesIO(r.content)) as pdf:
        pagine = [p.extract_text() or "" for p in pdf.pages]
    salva(f"{sigla}_libro.txt", "\n\n=== PAGINA ===\n".join(pagine))
    numeri = {int(n) for t in pagine for n in re.findall(r"\bRace\s+(\d{1,3})\b", t)}
    scrivi(f"  {sigla} · {nome}: ok, {len(pagine)} pagine, {len(numeri)} numeri di gara diversi "
           f"(testo in pagine/{sigla}_libro.txt)")


# ---------------------------------------------------------------------------
# 6. GIRO COMPLETO
# ---------------------------------------------------------------------------
COLONNE = ["sigla", "torneo", "livello", "data", "gara_n", "barca", "gender", "distanza", "turno", "batteria",
           "posizione", "corsia", "noc", "equipaggio", "id_icf", "anni", "tempo", "stato", "id_univoco", "fonte"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--solo", default="", help="sigla di una gara sola, es. MTL26")
    solo = p.parse_args().solo.strip().upper()
    inizio = time.time()
    scrivi(f"SONDA CANOA SPRINT 0.1 · {datetime.now(timezone.utc):%d/%m/%Y %H:%M} UTC" + (f" · solo {solo}" if solo else ""))
    tutte, codici, esiti = [], defaultdict(set), {}

    for voce in GARE:
        g = dict(zip(("sigla", "nome", "livello", "lettore", "indirizzo", "parametro", "attese", "controllo"), voce))
        if solo and g["sigla"] != solo:
            continue
        scrivi(f"\n== {g['sigla']} · {g['nome']} · {g['livello']} · lettore {g['lettore']}")
        try:
            gare = LETTORI[g["lettore"]](g)
        except Exception as e:                             # un sito rotto non ferma gli altri
            scrivi(f"     ERRORE nel lettore: {type(e).__name__}: {e}")
            gare = []
        righe = 0
        for x in gare:
            turno, batteria = L.riconosci_turno(x["turno"])
            for r in x["righe"]:
                righe += 1
                for a in r["atleti"]:
                    if a["id"]:
                        codici[a["id"]].add(a["nome"])
                tutte.append({
                    "sigla": g["sigla"], "torneo": g["nome"], "livello": g["livello"], "data": x["data"],
                    "gara_n": x.get("nr") or "", "barca": x["prova"][0], "gender": x["prova"][1], "distanza": x["prova"][2],
                    "turno": turno, "batteria": batteria or "", "posizione": r["pos"] or "", "corsia": r["corsia"],
                    "noc": r["noc"], "equipaggio": " / ".join(a["nome"] for a in r["atleti"]),
                    "id_icf": ",".join(a["id"] for a in r["atleti"]) if any(a["id"] for a in r["atleti"]) else "",
                    "anni": ",".join(a["anno"] for a in r["atleti"]) if any(a["anno"] for a in r["atleti"]) else "",
                    "tempo": r["tempo"], "stato": r["stato"], "fonte": x["url"],
                    "id_univoco": f"CSP|{g['sigla']}|{x['prova'][0]}-{x['prova'][2]}|{x['prova'][1]}|"
                                  f"{turno}{' ' + str(batteria) if batteria else ''}|{r['corsia']}"})
        prove = Counter(nome_prova(x["prova"]) for x in gare)
        scrivi(f"     gare lette: {len(gare)}" + (f" (attese {g['attese']})" if g["attese"] else "")
               + f" · prove olimpiche: {len(prove)} su 10 · righe: {righe}")
        if prove:
            scrivi("     " + " · ".join(f"{k} {v}" for k, v in sorted(prove.items())))
        mancano = [nome_prova(q) for q in sorted(L.PROVE) if nome_prova(q) not in prove]
        if mancano:
            scrivi("     prove non disputate o non trovate: " + ", ".join(mancano))
        problemi = controlla(gare)
        if g["attese"] and len(gare) != g["attese"]:
            problemi.insert(0, f"gare {len(gare)} invece di {g['attese']}")
        for t in problemi[:15]:
            scrivi("     ⚠ " + t)
        if len(problemi) > 15:
            scrivi(f"     ⚠ ... e altri {len(problemi) - 15}")
        if g["controllo"] and gare:
            confronta_con_paddle(g, gare)
        esiti[g["sigla"]] = "NO" if not righe else ("con avvisi" if problemi else "ok")

    if not solo:
        scrivi("\n== LIBRI DEI RISULTATI IN PDF")
        for libro in LIBRI:
            try:
                leggi_libro(*libro)
            except Exception as e:
                scrivi(f"  {libro[0]}: ERRORE {type(e).__name__}: {e}")
        scrivi("\n== SITI DA PROVARE")
        for nome, url in DA_PROVARE:
            r = scarica(url, tentativi=1)
            if r:
                salva("prova_" + re.sub(r"\W+", "_", nome)[:30] + ".html", r.text)
            scrivi(f"  {nome}: " + (f"risponde ({len(r.content)} byte)" if r else "non risponde"))

    scrivi("\n== RIEPILOGO")
    scrivi("Esito per gara: " + " · ".join(f"{k} {v}" for k, v in esiti.items()))
    scrivi(f"Righe: {len(tutte)} · " + " · ".join(f"{k} {v}" for k, v in Counter(r["gender"] for r in tutte).items()))
    scrivi("Turni: " + " · ".join(f"{k} {v}" for k, v in Counter(r["turno"] for r in tutte).most_common()))
    scrivi("Stati: " + (" · ".join(f"{k} {v}" for k, v in Counter(r["stato"] for r in tutte if r["stato"]).items()) or "nessuno"))
    con_id = sum(1 for r in tutte if r["id_icf"] and "" not in r["id_icf"].split(","))
    scrivi(f"Righe con il codice ICF di tutto l'equipaggio: {con_id} · codici diversi: {len(codici)}")
    grafie = {k: v for k, v in codici.items() if len({L.senza_accenti(n) for n in v}) > 1}
    scrivi(f"Codici ICF con piu' grafie del nome: {len(grafie)}")
    for k, v in list(grafie.items())[:15]:
        scrivi(f"   {k}: {' | '.join(sorted(v))}")
    doppi = [k for k, v in Counter(r["id_univoco"] for r in tutte).items() if v > 1]
    scrivi(f"ID univoci ripetuti: {len(doppi)} (deve essere 0) {doppi[:5] if doppi else ''}")
    italia = [r for r in tutte if r["noc"] == "ITA"]
    scrivi(f"Italia: {len(italia)} righe, di cui podi in Final A: "
           f"{sum(1 for r in italia if r['turno'] == 'Final A' and r['posizione'] in (1, 2, 3))}")
    for r in italia:
        if r["turno"] == "Final A" and r["posizione"] in (1, 2, 3):
            scrivi(f"   {r['posizione']}° {r['barca']} {r['distanza']}m {r['gender']} · {r['equipaggio']} · {r['torneo']}")
    scrivi(f"Richieste: {conta['richieste']} · pagine fallite: {conta['pagine_fallite']} · "
           f"durata: {(time.time() - inizio) / 60:.1f} minuti")

    with open("rapporto_sonda.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(rapporto) + "\n")
    with open("prova_sonda.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLONNE, delimiter=";")
        w.writeheader()
        w.writerows(tutte)
    sys.exit(0 if tutte else 1)                            # rosso solo se non si e' letto niente


if __name__ == "__main__":
    main()
