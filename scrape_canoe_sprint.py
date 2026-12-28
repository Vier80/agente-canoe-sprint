#!/usr/bin/env python3
"""Agente Canoe Sprint – risultati della canoa sprint (cronometristi -> Notion) (scheda 94)

Versione 0.2 (28/12/2026) · corregge i nomi dei 1000 m di Szeged 2025, unisce i doppi codici ICF, riconosce i nomi
    con la sola iniziale (Oceania 2026), non scrive le competizioni lette male
Versione 0.1 (28/12/2026) · prima versione
---------------------------------------------------------------------------
Legge dal 01/01/2025 i risultati Senior delle 10 prove olimpiche di LA28 e li scrive nel database
Notion «Agente Canoe Sprint»: UNA RIGA PER EQUIPAGGIO E PER GARA (batteria, semifinale, finale).

Da dove arrivano i dati (ogni gara ha un cronometrista diverso):
- siti dei cronometristi e libri PDF: elenco GARE qui sotto, letti con «lettori_canoe_sprint.py»;
- «integrazioni_canoe_sprint.csv»: gare che da GitHub non si possono leggere (Giochi del Mediterraneo),
  Giochi conclusi trascritti dai siti ufficiali e gare di cui esistono solo i podi.
Una gara nuova va aggiunta a mano a GARE (o al CSV): non c'è un elenco unico da cui prenderla.

Regole:
- scrive SOLO righe nuove: non modifica e non cancella mai (regola 10 del README);
- «ID univoco» = CSP|<sigla>|<barca-distanza>|<genere>|<turno [n]>|<corsia>, es.
  CSP|WCH26|K2-500|Men|Heat 1|5. Se la fonte non dà la corsia: nazione + posto, es. …|Final A|KOR1.
  NON va mai cambiato: creerebbe doppioni;
- se di una competizione si leggono meno gare di quelle attese (sito lento o cambiato), NON scrive niente
  di quella competizione e lo segnala: basta rilanciare;
- neutrali: AIN-A -> RUS, AIN-B -> BLR. Dove la fonte scrive solo AIN, la squadra si ricava dagli atleti;
- «ID ICF»: dove la fonte non lo dà, l'atleta si cerca per nazione, nome e anno di nascita tra quelli delle
  altre gare. Se resta il dubbio il codice resta vuoto (posto vuoto tra le virgole, es. «,58790»).

Variabili (Secrets del repository): NOTION_TOKEN, NOTION_DATABASE_ID.
    In prova (DRY_RUN = true) possono mancare: l'agente legge i siti e prepara solo il rapporto.
Variabili del workflow:
    DRY_RUN          "true" = prova, non scrive
    DATA_INIZIO      AAAA-MM-GG
    SOLO_GARA        facoltativo: una sigla (es. WCH26) oppure un pezzo del nome (es. Montreal)
    SCRIVI_MANCANTI  "true" = scrive anche le righe «da controllare» (dopo un lancio interrotto) e le gare
                     con atleti senza codice ICF anche se un'altra gara non si è letta
Risultati del lancio: rapporto_canoe_sprint.txt e prova_canoe_sprint.csv (punto e virgola, si apre con Excel).
"""

import csv
import io
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests

import lettori_canoe_sprint as L

# ====================================================================== IMPOSTAZIONI
VERSIONE = "0.2"
CARTELLA = Path(".")
INTEGRAZIONI = Path(__file__).with_name("integrazioni_canoe_sprint.csv")
PAUSA = 1.0                 # secondi tra una richiesta e l'altra ai siti (cortesia)
PAUSA_NOTION = 0.35         # secondi tra una scrittura e l'altra su Notion
TEMPO_MAX_MINUTI = float(os.getenv("TEMPO_MAX_MINUTI", "").strip() or 330)


def valore_campo(nome, predefinito=""):
    """Legge un campo del workflow. Nel campo va scritto solo il valore; tolgo comunque
    «solo_gara =» e le virgolette (errore già capitato con altri agenti, README §5)."""
    v = os.getenv(nome, "") or ""
    v = re.sub(rf"^\s*{nome}\s*[:=]\s*", "", v, flags=re.I).strip().strip("'\"").strip()
    return v or predefinito


NOTION_TOKEN = os.getenv("NOTION_TOKEN", "").strip()
_grezzo = os.getenv("NOTION_DATABASE_ID", "").strip().replace("-", "")
_trovato = re.search(r"[0-9a-fA-F]{32}", _grezzo)      # accetta anche il link completo
DATABASE_ID = _trovato.group(0) if _trovato else _grezzo
DRY_RUN = valore_campo("DRY_RUN", "true").lower() != "false"
DATA_INIZIO = valore_campo("DATA_INIZIO", "2025-01-01")
SOLO_GARA = valore_campo("SOLO_GARA")
SCRIVI_MANCANTI = valore_campo("SCRIVI_MANCANTI", "false").lower() == "true"

SPOT = "https://memosoft.spotfokus.com/timetable/"
EUR = "https://timetable.europecanoeevents.com/"
CDN = "https://cdn.paddleworldwide.com/media/"
CDM, MONDIALI, CONTINENTALI, GIOCHI = ("Coppa del Mondo", "Campionati del Mondo", "Campionati continentali",
                                       "Giochi multisport")
CAMPI_GARA = ("sigla", "nome", "livello", "lettore", "indirizzo", "parametro", "attese", "ultimo_giorno")
# «attese» = quante gare (batterie + semifinali + finali) delle 10 prove ci sono, contate il 28/12/2026.
# Per aggiungere una gara nuova: una riga in più, con una sigla mai usata.
GARE = [dict(zip(CAMPI_GARA, x)) for x in [
    ("SZE25", "2025 ICF Canoe Sprint World Cup Szeged (HUN)", CDM, "libro_szeged", CDN + "2025_wc_full_results.pdf",
     "", 94, "2025-05-18"),
    ("POZ25", "2025 ICF Canoe Sprint World Cup Poznan (POL)", CDM, "domtel", "https://wc25.domtel-sport.pl/",
     "6", 80, "2025-05-25"),
    ("ECH25", "2025 ECA Canoe Sprint European Championships Racice (CZE)", CONTINENTALI, "memosoft",
     SPOT + "eventdetail/2025-129/ECA", "2025/129", 40, "2025-06-22"),
    ("WCH25", "2025 ICF Canoe Sprint World Championships Milano (ITA)", MONDIALI, "libro_milano",
     CDN + "results_cspwch2025.pdf", "", 90, "2025-08-24"),
    ("AFR25", "2025 CAC African Canoe Sprint Championships Luanda (ANG)", CONTINENTALI, "memosoft",
     SPOT + "eventdetail/2025-133/CAC", "2025/133", 11, "2025-11-30"),
    ("SEA25", "2025 SEA Games Rayong (THA)", GIOCHI, "imas",
     "https://results.imas-sport.com/results/100000160", "", 2, "2025-12-12"),
    ("ACH26", "2026 ACC Canoe Sprint Asian Championships Hefei (CHN)", CONTINENTALI, "libro_hefei",
     CDN + "2026_acc_canoe_sprint_championships_results_book.pdf", "", 34, "2026-04-26"),
    ("SZE26", "2026 ICF Canoe Sprint World Cup Szeged (HUN)", CDM, "digicorp",
     "https://results.szeged2026.com/competitions/2026-icf-canoe-sprint-world-cup/races", "", 109, "2026-05-10"),
    ("BRA26", "2026 ICF Canoe Sprint World Cup Brandenburg (GER)", CDM, "imas",
     "https://results.imas-sport.com/results/100000033", "", 108, "2026-05-17"),
    ("ECH26", "2026 Paddle Europe Sprint Championships Montemor-o-Velho (POR)", CONTINENTALI, "memosoft",
     EUR + "index.php?gmt=1&gmt2=-60", "139", 55, "2026-06-14"),
    ("MTL26", "2026 ICF Canoe Sprint World Cup Montreal (CAN)", CDM, "memosoft",
     SPOT + "eventdetail/147/ICF", "147", 92, "2026-07-12"),
    ("PAN26", "2026 COPAC Pan American Sprint Championships Montreal (CAN)", CONTINENTALI, "memosoft",
     SPOT + "eventdetail/149/COPAC", "149", 19, "2026-07-15"),
    ("WCH26", "2026 Canoe Sprint World Championships Poznan (POL)", MONDIALI, "domtel",
     "https://wc26.domtel-sport.pl/", "6", 89, "2026-08-30"),
    ("AFR26", "2026 CAC African Canoe Sprint Championships Boumerdes (ALG)", CONTINENTALI, "memosoft",
     SPOT + "eventdetail/157/CAC", "157", 8, "2026-10-12"),
]]
GENERI = ("Men", "Women")
STATI_NOTI = set(L.STATI)
NEUTRALI = {"AIN-A": "RUS", "AIN-B": "BLR"}        # deciso da Gualtiero il 28/12/2026
# Stesso atleta con due codici: provvisorio -> definitivo. Controllati uno per uno il 28/12/2026 (stesso nome,
# nazione e anno di nascita): scheda 94 §4. Il codice «0» vale «nessun codice».
CODICI_DOPPI = {"999614": "64604",     # ROU CHIRILA Catalin
                "999963": "118712",    # ROU NUTA Oleg
                "999636": "130418",    # ROU SPRINCEAN Ilie
                "104985": "84272"}     # HUN UJFALVI Laura
# La pagina dell'Oceania dà solo l'iniziale del nome. Se l'anno di nascita non basta a riconoscere l'atleta, provo
# questi nomi completi (dai comunicati delle federazioni); l'ultimo è quello che scrivo se manca il codice.
NOMI_COMPLETI = {
    ("AUS", "BUCK A"): ["BULL Alyssa", "BUCK Aly"], ("AUS", "CLARKE A"): ["CLARKE Ally"],
    ("AUS", "DROBOT N"): ["DROBOT Natalia"], ("AUS", "GREEN T"): ["GREEN Thomas"], ("AUS", "HARLEN K"): ["HARLEN Kailey"],
    ("AUS", "HAVARD N"): ["HAVARD Noah"], ("AUS", "REID M"): ["REID Maguire"], ("NZL", "BRETT O"): ["BRETT Olivia"],
    ("NZL", "CLANCY G"): ["CLANCY Grant"], ("NZL", "FISHER A"): ["FISHER Aimee"],
    ("NZL", "KENNEDY J"): ["KENNEDY Jacqueline"], ("NZL", "LEGARTH H"): ["LEGARTH Hamish"],
    ("NZL", "MATEHAERE L"): ["MATEHAERE Lucy"], ("NZL", "MUNRO J"): ["MUNRO James"], ("NZL", "NGATAKI K"): ["NGATAKI Kacey"],
    ("NZL", "TATE C"): ["TATE Christy"], ("NZL", "THOMPSON Q"): ["THOMPSON Quaid"],
}
# Problemi di lettura che impediscono di scrivere una competizione
GRAVI = ("equipaggio di", "nazione mancante", "corsia mancante", "turno non riconosciuto", "gara doppia")
ARCHIVIO_MINIMO = 500       # sotto questi codici ICF noti, gli atleti senza codice non si possono riconoscere

# Nomi ESATTI delle colonne del database (scheda 94 §7)
COLONNE = {
    "titolo": "Riga", "equipaggio": "Equipaggio", "noc": "NOC", "idicf": "ID ICF",
    "gender": "Gender", "specialita": "Specialità", "turno": "Turno", "batteria": "Batteria", "corsia": "Corsia",
    "posizione": "Posizione", "stato": "Stato", "tempo": "Tempo", "partenti": "Partenti",
    "finale": "Piazzamento finale", "torneo": "Torneo", "livello": "Livello", "data": "Data", "fonte": "Fonte",
    "uid": "ID univoco",
}

NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",          # stessa versione degli altri agenti dei risultati
    "Content-Type": "application/json",
}

INIZIO_LANCIO = time.time()
righe_rapporto = []
sessione = requests.Session()
sessione.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                                       "Chrome/120 Safari/537.36 (agente-canoe-sprint LA28; "
                                       "+https://github.com/vier80/agente-canoe-sprint)",
                         "Accept-Language": "en"})
# MemoSoft chiede il fuso orario in un cookie, che nel browser scrive JavaScript. Senza, la pagina è vuota.
for dominio in ("memosoft.spotfokus.com", "timetable.europecanoeevents.com"):
    sessione.cookies.set("_gmt_eca_", "1", domain=dominio)
richieste_fatte = 0
errori_sito = []


# ====================================================================== PICCOLI AIUTI
def log(testo=""):
    """Stampa nel log di GitHub e conserva la riga per il rapporto."""
    print(testo, flush=True)
    righe_rapporto.append(str(testo))


def minuti():
    return (time.time() - INIZIO_LANCIO) / 60


def scarica(url, tentativi=3):
    """Scarica una pagina con 3 tentativi. Restituisce la risposta, oppure None."""
    global richieste_fatte
    errore = ""
    for n in range(1, tentativi + 1):
        time.sleep(PAUSA)
        richieste_fatte += 1
        try:
            r = sessione.get(url, timeout=120)
            if r.status_code == 200:
                if "charset" not in r.headers.get("content-type", "").lower():
                    r.encoding = "utf-8"
                return r
            errore = f"risposta {r.status_code}"
            if r.status_code in (401, 403, 404):           # inutile insistere
                break
        except requests.RequestException as e:
            errore = type(e).__name__
        if n < tentativi:
            time.sleep(3 * n)
    errori_sito.append(f"{errore}: {url}")
    return None


def html(url):
    r = scarica(url)
    return r.text if r else ""


# ====================================================================== LETTORI DEI SITI
# Una funzione per ogni sito: [{"prova", "turno", "data", "url", "righe"}, ...]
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
    return out


def leggi_memosoft(g):
    elenco = html(g["indirizzo"])
    gare = L.memosoft_elenco(elenco, g["parametro"])
    if not gare:                                           # a volte serve una seconda richiesta
        elenco = html(g["indirizzo"])
        gare = L.memosoft_elenco(elenco, g["parametro"])
    if not gare:
        return []
    base = SPOT if "spotfokus" in g["indirizzo"] else EUR
    for x in gare:
        x["url"] = urljoin(base, x["url"]).replace("http://", "https://")
        pagina = html(x["url"])
        x["righe"] = L.memosoft_gara(pagina)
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
    for x in gare:
        x["url"] = urljoin(g["indirizzo"], x["url"])
        pagina = html(x["url"])
        x["righe"] = L.digicorp_gara(pagina)
    return gare


def leggi_libro(g):
    """Libri dei risultati in PDF. Le parole si staccano in modo diverso da un PDF all'altro: provo tre
    distanze («tolleranza») e tengo la prima lettura senza problemi, oppure la migliore."""
    import pdfplumber
    r = scarica(g["indirizzo"])
    if not r or not r.content.startswith(b"%PDF"):
        return []
    lettore, migliore = getattr(L, g["lettore"]), None
    for tolleranza in (3, 1.5, 1):
        pagine = []
        with pdfplumber.open(io.BytesIO(r.content)) as pdf:
            for p in pdf.pages:
                pagine.append(p.extract_words(x_tolerance=tolleranza))
                p.close()                                  # libera la memoria: il libro di Hefei pesa 34 MB
        gare = lettore(pagine)
        voto = abs(len(gare) - g["attese"]) * 10 + len(controlla(gare))
        if migliore is None or voto < migliore[0]:
            migliore = (voto, gare)
        if voto == 0:
            break
    for x in migliore[1]:
        x["url"] = g["indirizzo"]
    return migliore[1]


LETTORI = {"domtel": leggi_domtel, "memosoft": leggi_memosoft, "imas": leggi_imas, "digicorp": leggi_digicorp,
           "libro_szeged": leggi_libro, "libro_milano": leggi_libro, "libro_hefei": leggi_libro}


def controlla(gare):
    """Problemi nelle gare lette da un sito (equipaggi incompleti, corsie doppie, tempi fuori ordine…)."""
    problemi, viste = [], set()
    for x in gare:
        dove = f"{specialita_di(x['prova'])} {x['turno']}"
        chiave = (x["prova"], L.riconosci_turno(x["turno"]))
        if chiave in viste:
            problemi.append(f"gara doppia: {dove}")
        viste.add(chiave)
        if not re.fullmatch(r"Heat|Semifinal( [AB])?|Final [A-F]", chiave[1][0]):
            problemi.append(f"turno non riconosciuto: {dove}")
        if not x["data"]:
            problemi.append(f"data mancante: {dove}")
        if not x["righe"]:
            problemi.append(f"nessun equipaggio letto: {dove}")
        corsie = [r["corsia"] for r in x["righe"]]
        if len(set(corsie)) != len(corsie) or None in corsie:
            problemi.append(f"corsia mancante o ripetuta: {dove}")
        for r in x["righe"]:
            if len(r["atleti"]) != int(x["prova"][0][1]):
                problemi.append(f"equipaggio di {len(r['atleti'])}: {dove} · {r['noc']} corsia {r['corsia']}")
            if not r["noc"]:
                problemi.append(f"nazione mancante: {dove} · corsia {r['corsia']}")
            if not r["stato"] and not (r["tempo"] and r["pos"]):
                problemi.append(f"senza tempo o posto e senza stato: {dove} · {r['noc']} corsia {r['corsia']}")
        tempi = [L.secondi(r["tempo"]) for r in sorted((r for r in x["righe"] if r["pos"] and r["tempo"]),
                                                       key=lambda r: r["pos"])]
        if tempi != sorted(tempi):
            problemi.append(f"tempi non in ordine di arrivo: {dove}")
    return problemi


# ====================================================================== DALLE GARE ALLE RIGHE
def specialita_di(prova):
    """("K2", "Men", "500") -> "Men's K2 500", identico a «Disciplina» di Athletes."""
    return f"{prova[1]}'s {prova[0]} {prova[2]}"


def prepara(sigla, torneo, livello, gare, complete=True):
    """Trasforma le gare di una competizione nelle righe del database (atleti ancora da riconoscere)."""
    posti = {}                                             # (prova, corsia o nazione, turno) -> piazzamento
    for prova in {x["prova"] for x in gare}:
        base = 0
        finali = sorted((x for x in gare if x["prova"] == prova and L.riconosci_turno(x["turno"])[0].startswith("Final")),
                        key=lambda x: L.riconosci_turno(x["turno"])[0])
        for x in finali:                                   # finale A = posti 1-9, finale B dal 10° in poi, ecc.
            for r in x["righe"]:
                if r["pos"]:
                    posti[id(r)] = base + r["pos"]
            base += len(x["righe"])
    righe = []
    for x in gare:
        turno, batteria = L.riconosci_turno(x["turno"])
        nome_turno = f"{turno} {batteria}" if batteria else turno
        barca, genere, distanza = x["prova"]
        for r in x["righe"]:
            posto_id = r["corsia"] if r["corsia"] is not None else f"{r['noc']}{r['pos'] or ''}"
            righe.append({
                "Gender": genere, "Specialità": specialita_di(x["prova"]), "Turno": turno, "Batteria": batteria,
                "Corsia": r["corsia"], "Posizione": r["pos"], "Stato": r["stato"], "Tempo": r["tempo"],
                "Partenti": len(x["righe"]) if complete else None,     # nei soli podi non si sa quanti erano
                "Piazzamento finale": posti.get(id(r)),
                "Torneo": torneo, "Livello": livello, "Data": x["data"], "Fonte": x["url"],
                # ID univoco: NON va mai cambiato (creerebbe doppioni)
                "ID univoco": f"CSP|{sigla}|{barca}-{distanza}|{genere}|{nome_turno}|{posto_id}",
                "sigla": sigla, "nome_turno": nome_turno, "noc_sito": r["noc"], "atleti": r["atleti"],
            })
    return righe


def leggi_integrazioni():
    """integrazioni_canoe_sprint.csv -> {sigla: (torneo, livello, ultimo giorno, righe)}."""
    if not INTEGRAZIONI.exists():
        errori_sito.append("file integrazioni_canoe_sprint.csv assente")
        return {}
    per_gara = defaultdict(list)
    with open(INTEGRAZIONI, encoding="utf-8-sig", newline="") as f:
        for x in csv.DictReader(f, delimiter=";"):
            per_gara[x["sigla"]].append(x)
    out = {}
    for sigla, voci in per_gara.items():
        gare = {}
        for x in voci:
            prova = (x["barca"], x["gender"], x["distanza"])
            turno = f"{x['turno']} {x['batteria']}".strip()
            anni = x["anni"].split(",") if x["anni"] else []
            nomi = [n for n in x["equipaggio"].split(" / ") if n]
            g = gare.setdefault((prova, turno), {"prova": prova, "turno": turno, "data": x["data"],
                                                 "url": x["fonte"], "righe": []})
            g["righe"].append({"pos": int(x["posizione"]) if x["posizione"] else None,
                               "corsia": int(x["corsia"]) if x["corsia"] else None,
                               "noc": x["noc"], "stato": x["stato"], "tempo": x["tempo"],
                               "atleti": [{"nome": n, "id": "", "anno": anni[i] if i < len(anni) else ""}
                                          for i, n in enumerate(nomi)]})
        out[sigla] = (voci[0]["torneo"], voci[0]["livello"], max(x["data"] for x in voci),
                      prepara(sigla, voci[0]["torneo"], voci[0]["livello"], list(gare.values()),
                              voci[0]["completa"] == "si"))
    return out


# ====================================================================== RICONOSCERE GLI ATLETI
def parole(nome):
    """'PEÑA Rynjie-Gaquit' -> {'PENA', 'RYNJIE', 'GAQUIT'}: senza accenti, ordine e trattini."""
    n = nome.replace("ø", "o").replace("Ø", "O").replace("ł", "l").replace("Ł", "L").replace("đ", "d").replace("Đ", "D")
    return re.findall(r"[A-Z]+", L.senza_accenti(n))


class Archivio:
    """Atleti con il codice ICF, raccolti dalle gare che lo pubblicano e dalle righe già in Notion."""

    def __init__(self):
        self.nomi = defaultdict(dict)       # codice -> {nome: ultima data in cui è stato visto}
        self.anni = defaultdict(set)        # codice -> anni di nascita
        self.noc = defaultdict(set)         # codice -> nazioni
        self.per_noc = defaultdict(set)     # nazione -> codici
        self.risposte = {}

    def aggiungi(self, codice, nome, noc, data, anno=""):
        noc = NEUTRALI.get(noc, noc)
        self.nomi[codice][nome] = max(data, self.nomi[codice].get(nome, ""))
        if anno:
            self.anni[codice].add(anno)
        if noc:
            self.noc[codice].add(noc)
            self.per_noc[noc].add(codice)

    def nome(self, codice):
        """La grafia più completa del nome (MemoSoft accorcia i cognomi doppi); a parità, la più recente."""
        return max(self.nomi[codice].items(), key=lambda x: (len(parole(x[0])), x[1]))[0]

    def squadra(self, codice):
        """RUS o BLR per un atleta neutrale, se in un'altra gara il sito ha scritto la lettera."""
        s = self.noc.get(codice, set()) & {"RUS", "BLR"}
        return next(iter(s)) if len(s) == 1 else ""

    def cerca(self, nome, noc, anno=""):
        """Codice dell'atleta con quel nome in quella nazione: (codice, motivo). Prove, dalla più sicura:
        stesse parole; stesse lettere di fila (i PDF perdono i trattini); un nome più corto dell'altro con
        almeno due parole in comune; ultima parola troncata (Taranto taglia i nomi lunghi).
        Se i candidati sono più di uno decide l'anno di nascita; se il dubbio resta, nessuno."""
        chiave = (nome, noc, anno)
        if chiave in self.risposte:
            return self.risposte[chiave]
        lista = parole(nome)
        p, unito = frozenset(lista), "".join(lista)
        nazioni = ("RUS", "BLR", "AIN") if noc in ("AIN", "RUS", "BLR") else (noc,)
        candidati = [(c, frozenset(q), "".join(q)) for n in nazioni for c in self.per_noc.get(n, ())
                     for q in map(parole, self.nomi[c])]
        prove = [lambda q, u: q == p, lambda q, u: u == unito,
                 lambda q, u: len(q & p) >= 2 and (q <= p or p <= q),
                 lambda q, u: len(lista) >= 3 and set(lista[:-1]) <= q and any(w.startswith(lista[-1]) for w in q)]
        iniziale = len(lista) >= 2 and len(lista[-1]) == 1  # «GREEN T» 1999: serve anche l'anno di nascita
        if iniziale:
            prove = [lambda q, u: set(lista[:-1]) <= q and any(w[0] == lista[-1] for w in q - set(lista[:-1]))]
        if noc == "VIE":                                   # «LE Thi Hien» e «LE Thi Thu Hien» sono due persone
            prove = prove[:2]
        esito = ("", "non trovato")
        for i, prova in enumerate(prove):
            trovati = {c for c, q, u in candidati if prova(q, u)}
            if iniziale:
                trovati = {c for c in trovati if anno and anno in self.anni[c]}
            elif anno and i >= 2:                          # nome non identico: l'anno, se noto, deve coincidere
                trovati = {c for c in trovati if not self.anni[c] or anno in self.anni[c]}
            if len(trovati) > 1 and anno:
                trovati = {c for c in trovati if anno in self.anni[c]} or trovati
            if len(trovati) == 1:
                esito = (next(iter(trovati)), "")
                break
            if trovati:
                esito = ("", "dubbio: " + ", ".join(sorted(f"{self.nome(c)} [{c}]" for c in trovati)))
                break
        self.risposte[chiave] = esito
        return esito


def completa(righe, archivio):
    """Scrive NOC, Equipaggio, ID ICF e Riga. Restituisce gli atleti non riconosciuti {(noc, nome): motivo}."""
    persi = {}
    for r in righe:
        noc = NEUTRALI.get(r["noc_sito"], r["noc_sito"])
        nomi, codici = [], []
        nazioni = noc.split("/")                           # barca mista «AUS/TAH»: una nazione per atleta
        for n, a in enumerate(r["atleti"]):
            sua = nazioni[n] if len(nazioni) == len(r["atleti"]) else noc
            codice, motivo = (a["id"], "") if a["id"] else archivio.cerca(a["nome"], sua, a["anno"])
            noto = a["nome"]
            for noto in [] if codice else NOMI_COMPLETI.get((sua, a["nome"]), []):
                codice, motivo = archivio.cerca(noto, sua, a["anno"])
                if codice:
                    break
            nomi.append(archivio.nome(codice) if codice else noto)
            codici.append(codice)
            if not codice:
                persi[(noc, a["nome"])] = motivo
        if noc == "AIN":                                   # la squadra si ricava dagli atleti (basta uno)
            squadre = {archivio.squadra(c) for c in codici if c} - {""}
            noc = next(iter(squadre)) if len(squadre) == 1 else noc
        r["NOC"], r["Equipaggio"] = noc, " / ".join(nomi)
        r["ID ICF"] = ",".join(codici) if any(codici) else ""
        chi = f"{nomi[0]} ({noc})" if len(nomi) == 1 else noc
        r["Riga"] = " · ".join((chi, r["Specialità"], r["nome_turno"], r["Torneo"]))
    return persi


# ====================================================================== NOTION
class ErroreServer(RuntimeError):
    """Notion non ha risposto bene a una scrittura: non si sa se la riga è stata creata."""


def notion(metodo, percorso, **kwargs):
    """Chiamata all'API di Notion; riprova se Notion è occupato (429) o in errore (5xx).
    Una scrittura finita in errore 5xx NON si ripete qui: la riga potrebbe esserci già (vedi crea_riga)."""
    scrittura = percorso == "/pages"
    r = None
    for tentativo in range(5):
        r = requests.request(metodo, "https://api.notion.com/v1" + percorso,
                             headers=NOTION_HEADERS, timeout=60, **kwargs)
        if r.status_code >= 500 and scrittura:
            raise ErroreServer(f"Notion ha risposto {r.status_code}")
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(float(r.headers.get("Retry-After", 2)) + tentativo)
            continue
        break
    if r.status_code == 404:
        raise RuntimeError("Notion non trova il database: aprilo, ••• → Connessioni, "
                           "aggiungi la connessione «Agente Squash».")
    if not r.ok:
        raise RuntimeError(f"Notion ha risposto {r.status_code}: {r.text[:400]}")
    return r.json()


def controlla_colonne():
    """Si ferma se nel database manca una colonna con il nome esatto della scheda 94."""
    props = notion("GET", f"/databases/{DATABASE_ID}")["properties"]
    mancanti = [c for c in COLONNE.values() if c not in props]
    if mancanti:
        sys.exit("ERRORE: nel database non trovo le colonne: " + ", ".join(mancanti)
                 + ". Colonne presenti: " + ", ".join(props))


LIMITE_NOTION = 10000   # una ricerca dell'API restituisce al massimo 10.000 righe (regola 11 del README)


def mesi(inizio, fine):
    """Coppie (primo giorno del mese, primo giorno del mese dopo) da «inizio» a «fine»."""
    anno, mese = int(inizio[:4]), int(inizio[5:7])
    while f"{anno}-{mese:02d}" <= fine[:7]:
        dopo = (anno + mese // 12, mese % 12 + 1)
        yield f"{anno}-{mese:02d}-01", f"{dopo[0]}-{dopo[1]:02d}-01"
        anno, mese = dopo


def testo_di(props, chiave):
    """Testo di una colonna di una riga letta da Notion."""
    parti = (props.get(COLONNE[chiave]) or {}).get("rich_text") or []
    return "".join(x.get("plain_text", "") for x in parti)


def righe_notion(filtro, ordine):
    """Tutte le righe di una ricerca, una alla volta. L'ordine fisso serve: senza, Notion può
    rimescolare le righe tra una pagina e l'altra (scheda 61 §12). Salta le righe nel cestino."""
    n, cursore = 0, None
    while True:
        corpo = {"page_size": 100, "filter": filtro, "sorts": [ordine]}
        if cursore:
            corpo["start_cursor"] = cursore
        dati = notion("POST", f"/databases/{DATABASE_ID}/query", json=corpo)
        for pagina in dati["results"]:
            n += 1
            if not (pagina.get("archived") or pagina.get("in_trash")):
                yield pagina["properties"]
        if not dati.get("has_more"):
            break
        cursore = dati["next_cursor"]
    if n >= LIMITE_NOTION:
        sys.exit(f"ERRORE: una lettura ha {n} righe, il limite di Notion. Va divisa ancora.")


PER_ID = {"property": COLONNE["uid"], "direction": "ascending"}
PER_CREAZIONE = {"timestamp": "created_time", "direction": "ascending"}


def gia_in_notion():
    """Righe già scritte: insieme degli «ID univoco» e, per riconoscere gli atleti, l'elenco di
    (NOC, equipaggio, ID ICF, data). Legge un mese e un genere alla volta (così nessuna lettura supera le
    10.000 righe) e ogni blocco DUE volte, in due ordini diversi: Notion a volte nasconde qualche riga, e
    quali dipende dall'ordine (README, regola 12)."""
    ids, equipaggi = set(), []
    for da, a in mesi(DATA_INIZIO, date.today().isoformat()):
        for gender in GENERI:
            filtro = {"and": [{"property": COLONNE["data"], "date": {"on_or_after": da}},
                              {"property": COLONNE["data"], "date": {"before": a}},
                              {"property": COLONNE["gender"], "select": {"equals": gender}}]}
            for ordine in (PER_ID, PER_CREAZIONE):
                for props in righe_notion(filtro, ordine):
                    uid = testo_di(props, "uid")
                    if uid and uid not in ids:
                        ids.add(uid)
                        equipaggi.append((testo_di(props, "noc"), testo_di(props, "equipaggio"),
                                          testo_di(props, "idicf"), da))
    return ids, equipaggi


def rileggi_gara(prefisso):
    """«ID univoco» delle righe di UNA gara (stesso inizio dell'ID): ultimo controllo prima di scrivere."""
    filtro = {"property": COLONNE["uid"], "rich_text": {"starts_with": prefisso}}
    return {testo_di(props, "uid") for props in righe_notion(filtro, PER_CREAZIONE)}


def gara_di(r):
    """Inizio dell'ID univoco, uguale per tutte le barche della stessa gara."""
    return r["ID univoco"].rsplit("|", 1)[0] + "|"


def testo(v):
    return {"rich_text": [{"text": {"content": str(v)[:2000]}}] if v else []}


def scelta(v):
    return {"select": {"name": str(v).replace(",", " ")[:100]} if v else None}


def numero(v):
    return {"number": v}


def crea_riga(r):
    """Scrive una riga nuova (non modifica e non cancella mai righe esistenti)."""
    props = {COLONNE["titolo"]: {"title": [{"text": {"content": r["Riga"][:2000]}}]},
             COLONNE["data"]: {"date": {"start": r["Data"]}}, COLONNE["fonte"]: {"url": r["Fonte"]}}
    for chiave in ("equipaggio", "noc", "idicf", "tempo", "uid"):
        props[COLONNE[chiave]] = testo(r[COLONNE[chiave]])
    for chiave in ("gender", "specialita", "turno", "stato", "torneo", "livello"):
        props[COLONNE[chiave]] = scelta(r[COLONNE[chiave]])
    for chiave in ("batteria", "corsia", "posizione", "partenti", "finale"):
        props[COLONNE[chiave]] = numero(r[COLONNE[chiave]])
    for tentativo in range(1, 5):
        try:
            notion("POST", "/pages", json={"parent": {"database_id": DATABASE_ID}, "properties": props})
            return
        except (ErroreServer, requests.ConnectionError, requests.Timeout) as e:
            time.sleep(5 * tentativo)
            filtro = {"property": COLONNE["uid"], "rich_text": {"equals": r["ID univoco"]}}
            if any(True for _ in righe_notion(filtro, PER_CREAZIONE)):
                return                                         # era stata scritta lo stesso
            if tentativo == 4:
                raise RuntimeError(f"riga non scritta dopo 4 tentativi: {e}") from e


# ====================================================================== GIRO COMPLETO
COLONNE_CSV = ["ID univoco", "Torneo", "Livello", "Data", "Gender", "Specialità", "Turno", "Batteria", "Corsia",
               "Posizione", "Stato", "NOC", "Equipaggio", "ID ICF", "Tempo", "Partenti", "Piazzamento finale",
               "Riga", "Fonte", "Esito"]


def scelta_da_solo_gara(sigla, nome):
    return not SOLO_GARA or SOLO_GARA.upper() == sigla or (SOLO_GARA.upper() not in SIGLE
                                                          and SOLO_GARA.lower() in nome.lower())


SIGLE = {g["sigla"] for g in GARE}


def main():
    log(f"Agente Canoe Sprint {VERSIONE} · {datetime.now(timezone.utc):%d/%m/%Y %H:%M} UTC · "
        f"{'PROVA (non scrive su Notion)' if DRY_RUN else 'LANCIO VERO'} · dal {DATA_INIZIO}"
        + (f" · solo gara «{SOLO_GARA}»" if SOLO_GARA else ""))
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", DATA_INIZIO):
        sys.exit(f"ERRORE: DATA_INIZIO deve essere AAAA-MM-GG (ho ricevuto «{DATA_INIZIO}»).")

    # 1. Notion: controllo delle colonne e lettura delle righe già scritte
    ids, archivio = set(), Archivio()
    if NOTION_TOKEN and DATABASE_ID:
        controlla_colonne()
        ids, equipaggi = gia_in_notion()
        for noc, nomi, codici, data in equipaggi:          # gli atleti già scritti servono a riconoscere gli altri
            nomi, codici = nomi.split(" / "), codici.split(",")
            if len(nomi) == len(codici):
                for nome, codice in zip(nomi, codici):
                    if codice.isdigit():
                        archivio.aggiungi(codice, nome, noc, data)
        log(f"Righe già in Notion: {len(ids):,}")
    elif not DRY_RUN:
        sys.exit("ERRORE: mancano NOTION_TOKEN o NOTION_DATABASE_ID (Secrets del repository).")
    else:
        log("Notion non letto (prova senza Secrets): tutte le righe risultano nuove.")

    # 2. Lettura di tutte le gare. Prima si legge TUTTO e poi si scrive: per riconoscere un atleta di una
    #    gara senza codici ICF servono anche le gare successive
    competizioni, incomplete = [], []                      # (ultimo giorno, sigla, torneo, righe, note)
    extra = leggi_integrazioni()
    SIGLE.update(extra)
    oggi = date.today().isoformat()
    for g in GARE:
        if g["ultimo_giorno"] < DATA_INIZIO or g["ultimo_giorno"] >= oggi or not scelta_da_solo_gara(g["sigla"], g["nome"]):
            continue
        try:
            gare = LETTORI[g["lettore"]](g)
        except Exception as e:                             # un sito rotto non ferma gli altri
            errori_sito.append(f"{g['sigla']}: errore nel lettore, {type(e).__name__}: {e}")
            gare = []
        note = controlla(gare)
        vuote = sum(not x["righe"] for x in gare)
        if len(gare) != g["attese"] or vuote:
            errori_sito.append(f"{g['sigla']} {g['nome']}: lette {len(gare)} gare ({vuote} vuote) invece di "
                               f"{g['attese']}. Non scrivo niente di questa competizione: rilancia")
            incomplete.append(g["sigla"])
            log(f"  {g['sigla']}: INCOMPLETA, {len(gare)} gare su {g['attese']}, {vuote} vuote")
            continue
        gravi = [n for n in note if n.startswith(GRAVI)]
        if gravi:
            incomplete.append(g["sigla"])
            errori_sito.append(f"{g['sigla']} {g['nome']}: {len(gravi)} equipaggi o gare letti male (es. {gravi[0]}). "
                               "Non scrivo niente di questa competizione")
            log(f"  {g['sigla']}: LETTA MALE, {len(gravi)} problemi, es. {gravi[0]}")
            continue
        for x in gare:                                     # codici «0» e codici doppi
            for a in (a for r in x["righe"] for a in r["atleti"]):
                a["id"] = "" if a["id"] == "0" else CODICI_DOPPI.get(a["id"], a["id"])
        righe = prepara(g["sigla"], g["nome"], g["livello"], gare)
        for r in righe:
            for a in r["atleti"]:
                if a["id"]:
                    archivio.aggiungi(a["id"], a["nome"], r["noc_sito"] if r["noc_sito"] != "AIN" else "", r["Data"], a["anno"])
                    if r["noc_sito"] == "AIN":
                        archivio.per_noc["AIN"].add(a["id"])
        competizioni.append((g["ultimo_giorno"], g["sigla"], g["nome"], righe, note))
        log(f"  {g['sigla']}: {len(gare)} gare, {len(righe)} righe ({minuti():.0f} min)")
    for sigla, (torneo, _, fine, righe) in extra.items():
        if fine >= DATA_INIZIO and scelta_da_solo_gara(sigla, torneo):
            competizioni.append((fine, sigla, torneo, righe, []))
            log(f"  {sigla}: {len(righe)} righe dal file delle integrazioni")
    competizioni.sort(key=lambda c: c[:2])
    if not competizioni:
        log("Nessuna gara letta: controlla DATA_INIZIO e SOLO_GARA.")
    log(f"Atleti con codice ICF conosciuti: {len(archivio.nomi):,}")

    # 3. Riconoscimento degli atleti e scrittura delle righe nuove
    tutte, visti, scritte, errori_notion, fermato, persi = [], Counter(), 0, 0, False, {}
    pieno, ritrovate = bool(ids), 0
    for fine, sigla, torneo, righe, note in competizioni:
        if minuti() > TEMPO_MAX_MINUTI:
            log(f"\n⏱ Limite di {TEMPO_MAX_MINUTI:.0f} minuti: mi fermo, il prossimo lancio riprende da qui.")
            fermato = True
            break
        righe = [r for r in righe if r["Data"] >= DATA_INIZIO]
        nuovi_persi = completa(righe, archivio)
        persi.update(nuovi_persi)
        # Se mancano atleti con codice i posti resterebbero vuoti per sempre (l'agente non modifica le righe):
        # succede se si conoscono pochi atleti o se una competizione non si è letta tutta
        bloccata = bool(nuovi_persi) and not SCRIVI_MANCANTI and (len(archivio.nomi) < ARCHIVIO_MINIMO or bool(incomplete))
        if bloccata:
            note.append("non scritta: per riconoscere i suoi atleti "
                        + (f"servono prima le gare incomplete ({', '.join(incomplete)}): rilancia" if incomplete else
                           f"ne servono di più (conosciuti: {len(archivio.nomi)}): lancia prima senza SOLO_GARA"))
        # Prima di scrivere rileggo da Notion le gare che hanno righe «nuove» (inutile se il db era vuoto)
        if pieno and not DRY_RUN and not bloccata:
            for prefisso in {gara_di(r) for r in righe if r["ID univoco"] not in ids}:
                trovati = rileggi_gara(prefisso) - ids
                ritrovate += len(trovati)
                ids |= trovati
        # Gara già in Notion a cui manca qualche barca: di solito è Notion che la nasconde. Non scrivo e
        # segnalo. Se invece un lancio si è interrotto a metà gara: SCRIVI_MANCANTI = true.
        gia_presenti = {gara_di(r) for r in righe if r["ID univoco"] in ids}
        for r in righe:
            uid = r["ID univoco"]
            visti[uid] += 1
            if visti[uid] > 1:
                r["Esito"] = "ripetuta nel lancio (non scritta)"
            elif uid in ids:
                r["Esito"] = "già in Notion"
            elif bloccata:
                r["Esito"] = "atleti da riconoscere (non scritta)"
            elif gara_di(r) in gia_presenti and not SCRIVI_MANCANTI:
                r["Esito"] = "da controllare (non scritta)"
                note.append(f"{r['Riga']}: manca in Notion ma la sua gara c'è già: non scritta, da controllare")
            else:
                r["Esito"] = "nuova"
                if not DRY_RUN:
                    try:
                        crea_riga(r)
                        scritte += 1
                        r["Esito"] = "scritta"
                        time.sleep(PAUSA_NOTION)
                    except (RuntimeError, requests.RequestException) as e:
                        errori_notion += 1
                        r["Esito"] = f"ERRORE: {e}"[:200]
                        log(f"      Errore Notion: {e}")
        tutte.extend(righe)
        log(f"\n· {fine} {torneo} [{sigla}] · gare {len({gara_di(r) for r in righe})} · righe {len(righe)}, "
            f"nuove {sum(r['Esito'] in ('nuova', 'scritta') for r in righe)}")
        for specialita in dict.fromkeys(r["Specialità"] for r in righe):       # podio di ogni specialità
            podio = sorted((r for r in righe if r["Specialità"] == specialita and r["Turno"] == "Final A"
                            and r["Posizione"] and r["Posizione"] <= 3), key=lambda r: r["Posizione"])
            log(f"    {specialita}: " + (", ".join(f"{r['Posizione']} {r['NOC']} {r['Tempo']}".strip() for r in podio)
                                         or "nessuna finale A"))
        for n in note[:20]:
            log(f"    nota: {n}")
        if len(note) > 20:
            log(f"    … e altre {len(note) - 20} note")

    # 4. Rapporto
    with open(CARTELLA / "prova_canoe_sprint.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=COLONNE_CSV, delimiter=";", extrasaction="ignore")
        w.writeheader()
        w.writerows(tutte)

    def conta(chiave):
        return " · ".join(f"{k} {v:,}" for k, v in Counter(r[chiave] for r in tutte if r[chiave]).most_common())

    def codici_di(righe):
        return {k for r in righe for k in r["ID ICF"].split(",") if k}

    log("\n" + "=" * 70)
    log(f"Competizioni: {len({r['sigla'] for r in tutte})} · gare: {len({gara_di(r) for r in tutte}):,} · righe: {len(tutte):,}"
        f" · atleti con codice ICF: {len(codici_di(tutte)):,}"
        f" · nuove: {sum(r['Esito'] in ('nuova', 'scritta') for r in tutte):,} · scritte: {scritte:,}"
        f" · errori Notion: {errori_notion}")
    for chiave in ("Livello", "Gender", "Specialità", "Turno"):
        log(f"Per {chiave.lower()}: {conta(chiave)}")
    log(f"Stati: {conta('Stato') or 'nessuno'}")
    stati_nuovi = sorted({r["Stato"] for r in tutte if r["Stato"]} - STATI_NOTI)
    if stati_nuovi:
        log(f"  ⚠ stati mai visti prima: {', '.join(stati_nuovi)} (Notion crea l'opzione da solo)")
    posti = sum(len(r["atleti"]) for r in tutte)
    con = sum(1 for r in tutte for k in r["ID ICF"].split(",") if k)
    log(f"Posti in barca: {posti:,}, con codice ICF {con:,} ({100 * con / max(posti, 1):.0f}%) · atleti senza codice: {len(persi)}")
    for (noc, nome), motivo in sorted(x for x in persi.items() if x[1].startswith("dubbio"))[:40]:
        log(f"    {noc} {nome}: {motivo}")
    log(f"Righe senza NOC: {sum(not r['NOC'] for r in tutte)} · rimaste AIN: {sum(r['NOC'].startswith('AIN') for r in tutte)}"
        f" · senza equipaggio: {sum(not r['Equipaggio'] for r in tutte)}"
        f" · con Piazzamento finale: {sum(bool(r['Piazzamento finale']) for r in tutte):,}")
    for r in tutte:
        if r["NOC"].startswith("AIN"):
            log(f"    AIN: {r['Equipaggio']} · {r['ID univoco']}")
    log(f"ID univoci ripetuti nel lancio: {sum(v > 1 for v in visti.values())} (deve essere 0)")
    log(f"Righe da controllare a mano (gara già in Notion, non scritte): "
        f"{sum(r['Esito'].startswith('da controllare') for r in tutte)}")
    log(f"Righe che Notion aveva nascosto, ritrovate al controllo prima di scrivere: {ritrovate}")
    italiane = [r for r in tutte if r["NOC"] == "ITA"]
    log(f"Italia: {len(italiane)} righe, {len(codici_di(italiane))} atleti · podi:")
    for r in sorted((r for r in italiane if r["Turno"] == "Final A" and r["Posizione"] and r["Posizione"] <= 3),
                    key=lambda r: (r["Posizione"], r["Data"])):
        log(f"  {r['Posizione']} · {r['Specialità']} · {r['Equipaggio']} · {r['Torneo']}")
    log(f"\nRichieste ai siti: {richieste_fatte} · errori: {len(errori_sito)}")
    for e in errori_sito[:20]:
        log(f"  ✗ {e}")
    log(f"Durata: {minuti():.1f} minuti" + (" (fermato per il limite di tempo)" if fermato else ""))


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if isinstance(e.code, str):      # errore spiegato a parole: lo metto anche nel rapporto
            log(e.code)
            e.code = 1
        raise
    finally:
        (CARTELLA / "rapporto_canoe_sprint.txt").write_text("\n".join(righe_rapporto) + "\n", encoding="utf-8")
    # lancio «rosso» su GitHub se c'è qualcosa da guardare nel rapporto
    if errori_sito or any("Errore Notion" in r for r in righe_rapporto):
        sys.exit(1)
