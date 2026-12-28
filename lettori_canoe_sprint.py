# -*- coding: utf-8 -*-
"""
lettori_canoe_sprint.py · versione 0.3 (28/12/2026)
  0.3: Szeged 2025, i tempi intermedi dei 1000 m non finiscono piu' tra i nomi; Milano 2025, posti a pari merito
  0.2: lettori dei tre libri PDF, semifinali A e B, nazione del Kosovo sul sito IMAS
Progetto LA28 · Canoa sprint · scheda 94

COSA CONTIENE
-------------
Un "lettore" per ogni sito che pubblica i risultati della canoa sprint.
Ogni Coppa del Mondo ha un cronometrista diverso, quindi un sito diverso:

  lettore      sito                                   gare
  ----------   ------------------------------------   ---------------------------------
  domtel       wc25 / wc26.domtel-sport.pl            Poznan 2025, Mondiali 2026
  memosoft     memosoft.spotfokus.com                 Europei 2025, Montreal 2026, Africani,
               timetable.europecanoeevents.com        Panamericani 2026, Europei 2026
  imas         results.imas-sport.com                 Brandeburgo 2026, SEA Games 2025
  digicorp     results.szeged2026.com                 Szeged 2026
  microplus    crs-ta2026-api.microplustiming...      Giochi del Mediterraneo 2026
  paddle       paddleworldwide.com                    classifiche finali 2026 (solo controllo)
  libro_*      cdn.paddleworldwide.com (PDF)          Szeged 2025, Mondiali 2025, Asiatici 2026

Tutti i lettori restituiscono le stesse cose, cosi' l'agente non deve sapere
da quale sito arrivano i dati. Una RIGA = un equipaggio in una gara:

  {"pos": 1, "corsia": 5, "noc": "ITA", "stato": "", "tempo": "1:27.57",
   "atleti": [{"nome": "COGNOME Nome", "id": "64506", "anno": "1999"}, ...]}

Questo file NON scarica niente: riceve l'HTML gia' scaricato e lo legge.
Cosi' si puo' collaudare senza rete.
"""
import re
import unicodedata

from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# 1. LE 10 PROVE OLIMPICHE DI LA28 (5 uomini, 5 donne)
#    Stesse prove della simulazione "LA28 Canoe" (Appendice, scrape_canoa.py).
# ---------------------------------------------------------------------------
PROVE = {
    ("K1", "Men", "1000"), ("K2", "Men", "500"), ("K4", "Men", "500"),
    ("C1", "Men", "1000"), ("C2", "Men", "500"),
    ("K1", "Women", "500"), ("K2", "Women", "500"), ("K4", "Women", "500"),
    ("C1", "Women", "200"), ("C2", "Women", "500"),
}
STATI = ("DNS", "DNF", "DSQ", "DQB", "WD")          # WD = ritirato prima della gara ("Withdrawn", IMAS)


# ---------------------------------------------------------------------------
# 2. PICCOLI AIUTI, usati da tutti i lettori
# ---------------------------------------------------------------------------
def pulisci(testo):
    """Toglie spazi doppi, a capo e spazi "invisibili"."""
    return re.sub(r"\s+", " ", (testo or "").replace("\xa0", " ")).strip()


def riconosci_prova(testo):
    """Da un testo qualsiasi ("K4 M 500", "Men's Kayak Double 500 m",
    "C1 Senior Women 200") ricava (barca, genere, distanza).
    Restituisce None se la prova non e' una delle 10 olimpiche o non e' Senior."""
    t = pulisci(testo)
    # categorie da escludere: giovanili, master, miste, paracanoa
    if re.search(r"\b(Junior|Jun|U-?23|Under|U-?18|Masters?|Mix(ed)?|Paracanoe|KL\d|VL\d|"
                 r"SO|II|KT|Unified|J[MW][KC]\d|U23[MW][KC]\d)\b", t, flags=re.I):
        return None
    m = re.search(r"\b([KC])([124])\b", t)
    if m:
        barca = m.group(1).upper() + m.group(2)
    else:                                             # nomi lunghi: "Kayak Double"
        m = re.search(r"\b(Kayak|Canoe)\s+(Single|Double|Four)\b", t, flags=re.I)
        if not m:
            return None
        barca = m.group(1)[0].upper() + {"single": "1", "double": "2", "four": "4"}[m.group(2).lower()]
    if re.search(r"\b(Women|Women's|Female|W)\b", t, flags=re.I):
        genere = "Women"
    elif re.search(r"\b(Men|Men's|Male|M)\b", t):
        genere = "Men"
    else:
        return None
    m = re.search(r"\b(200|500|1000|5000)\s*m?\b", t)
    if not m:
        return None
    prova = (barca, genere, m.group(1))
    return prova if prova in PROVE else None


ROMANI = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9}


def riconosci_turno(testo):
    """"Heat IV" -> ("Heat", 4) · "Semi - Final 2" -> ("Semifinal", 2) ·
    "FINAL A" -> ("Final A", None) · "Final" -> ("Final A", None).
    Nel K1 1000 uomini del 2025 le semifinali sono di due livelli:
    "Semifinal A 3" oppure "Semifinal A3" -> ("Semifinal A", 3).
    I nomi sono gli stessi del db Agente Rowing. Se non lo capisce: (testo, None)."""
    t = pulisci(testo)
    m = re.search(r"\b(Heat|Round)\b\s*([IVX]+|\d+)?", t, flags=re.I)
    if m:
        n = m.group(2)
        return "Heat", (int(n) if n and n.isdigit() else ROMANI.get((n or "").upper(), 1))
    m = re.search(r"semi\s*-?\s*finals?\s*-?\s*(?:([AB])(?![A-Za-z]))?\s*(\d+)?", t, flags=re.I)
    if m:
        return "Semifinal" + (f" {m.group(1).upper()}" if m.group(1) else ""), int(m.group(2) or 1)
    m = re.search(r"\bfinal\b\s*-?\s*([A-F])?\b", t, flags=re.I)
    if m:
        return "Final " + (m.group(1) or "A").upper(), None
    return t, None


def nome_standard(nome):
    """"Jacob SCHOPF" oppure "SCHOPF, Jacob" -> "SCHOPF Jacob"
    (COGNOME Nome, come negli altri database). Riconosce il cognome perche'
    e' scritto TUTTO MAIUSCOLO."""
    nome = pulisci(nome)
    if "," in nome:
        cognome, _, resto = nome.partition(",")
        return pulisci(cognome.upper() + " " + resto)
    parole = nome.split()
    cognome = [p for p in parole if len(p) > 1 and p == p.upper() and re.search(r"[^\W\d_]", p) and not p.endswith(".")]
    resto = [p for p in parole if p not in cognome]
    return " ".join(cognome + resto) if cognome and resto else nome


def tempo_standard(testo):
    """"00:42.53" -> "42.53" · "01:24.83" -> "1:24.83" · "1:21.340" resta cosi'.
    Restituisce "" se nel testo non c'e' un tempo."""
    m = re.search(r"(?<![\d:+.])(\d{1,2}:)?(\d{1,2}[.,]\d{1,3})(?!\d)", testo or "")
    if not m:
        return ""
    minuti = int(m.group(1)[:-1]) if m.group(1) else 0
    secondi = m.group(2).replace(",", ".")
    return f"{minuti}:{secondi.zfill(len(secondi.split('.')[1]) + 3)}" if minuti else secondi.lstrip("0") or secondi


def secondi(tempo):
    """"1:24.83" -> 84.83 (serve per i controlli e, in futuro, per l'ELO)."""
    if not tempo:
        return None
    minuti, _, resto = tempo.rpartition(":")
    return round((int(minuti) if minuti else 0) * 60 + float(resto), 3)


def trova_stato(testo):
    testo = re.sub(r"Withdrawn", "WD", testo or "", flags=re.I)
    m = re.search(r"\b(" + "|".join(STATI) + r")\b", testo)
    return m.group(1) if m else ""


def intero(testo):
    m = re.search(r"\d+", testo or "")
    return int(m.group()) if m else None


def noc_standard(testo):
    """Codice a 3 lettere. Per i neutrali tiene la sigla del sito, "AIN-A" o "AIN-B":
    sono due squadre diverse; come scriverle in Notion e' la decisione D6 (scheda 94)."""
    m = re.match(r"AIN-[AB]|[A-Z]{3}", pulisci(testo).upper())
    return m.group() if m else ""


def id_da_link(url):
    """Il codice ICF dell'atleta e' dentro il link del nome, con forme diverse."""
    m = re.search(r"(?:athleteprofile/|/athletes?/|[?&]atleta=)(\d+)", url or "")
    return m.group(1) if m else ""


def riga(pos, corsia, noc, atleti, testo_risultato):
    """Costruisce una riga uguale per tutti i lettori.
    Con uno stato (DNS, DNF, DSQ) posizione e tempo restano vuoti."""
    stato = trova_stato(testo_risultato)
    return {"pos": None if stato else pos, "corsia": corsia, "noc": noc, "stato": stato,
            "tempo": "" if stato else tempo_standard(testo_risultato), "atleti": atleti}


def senza_accenti(testo):
    t = unicodedata.normalize("NFKD", testo or "")
    return "".join(c for c in t if not unicodedata.combining(c)).upper()


# ---------------------------------------------------------------------------
# 3. DOMTEL (Poznan)
# ---------------------------------------------------------------------------
# Codici delle prove nell'indirizzo: M = uomini, K = donne ("kobiety" in polacco)
DOMTEL_PROVE = {("K" if g == "Women" else "M") + b + "_" + d: (b, g, d) for b, g, d in PROVE}


def domtel_giorni(html):
    """Date dei giorni di gara, dai pulsanti DAY 1, DAY 2..."""
    return sorted(set(re.findall(r"DAY\s*\d\s*(20\d\d-\d\d-\d\d)", BeautifulSoup(html, "lxml").get_text(" "))))


def domtel_programma(html):
    """Dal programma di un giorno: {(codice prova, fase)}. Le voci del programma
    hanno la forma "[90]-[94] K2 Men 500m [H]"; fase 1 = Heat, 2 = Semifinal, 3 = Final."""
    trovate = set()
    for a in BeautifulSoup(html, "lxml").select('a[href*="konkurencja="]'):
        if re.search(r"\[\d+\]", re.sub(r"\s+", "", a.get_text())) and "Heat" not in a.get_text():
            m = re.search(r"runda=(\d).*?konkurencja=(\w+).*?dzien=([\d-]+)", a["href"])
            if m and m.group(2) in DOMTEL_PROVE:
                trovate.add((m.group(2), m.group(1), m.group(3)))
    return trovate


def domtel_turni(html, codice):
    """Dalla pagina di una prova: elenco (nome turno, fase, serie)."""
    out = []
    for a in BeautifulSoup(html, "lxml").select(f'a[href*="konkurencja={codice}&"]'):
        testo = pulisci(a.get_text())
        if re.fullmatch(r"(Heat \d+|Semifinal(-\d+)?|FINAL( [A-F])?)", testo, flags=re.I) and "rank=" not in a["href"]:
            s = re.search(r"seria=(\d+)", a["href"]).group(1)
            r = re.search(r"runda=(\d+)", a["href"]).group(1)
            if (testo, r, s) not in out:
                out.append((testo, r, s))
    return out


def domtel_gara(html):
    """Righe di una gara. Il sito 2025 usa una tabella, quello 2026 dei riquadri."""
    zuppa = BeautifulSoup(html, "lxml")
    righe = []
    # --- versione 2026: <details><summary> con 8 riquadri <div> per ogni equipaggio
    for s in zuppa.select("#lista details > summary"):
        d = s.find_all("div", recursive=False)
        if len(d) < 5:
            continue
        atleti = []
        for a in d[3].select('a[href*="/athlete/"]'):
            anno = a.find("span")
            anno_txt = pulisci(anno.get_text()) if anno else ""
            if anno:
                anno.extract()
            atleti.append({"nome": nome_standard(a.get_text(" ")), "id": id_da_link(a["href"]), "anno": anno_txt})
        img = d[3].find("img", src=re.compile("flagi/"))
        noc = noc_standard(img["src"].split("flagi/")[1]) if img else ""
        for span in d[4].select("span"):                    # toglie il distacco (+0.54)
            span.extract()
        righe.append(riga(intero(d[0].get_text()), intero(d[1].get_text()), noc, atleti, d[4].get_text(" ")))
    if righe:
        return righe
    # --- versione 2025: tabella con Pos, Lane, bandiera, NF, Athlete, YOB, Mark
    for tr in zuppa.find_all("tr"):
        td = tr.find_all("td", recursive=False)
        if len(td) < 8 or tr.find("tr"):
            continue
        link = td[4].select('a[href*="athleteprofile"]')
        if not link:
            continue
        anni = [pulisci(x) for x in td[5].get_text("|").split("|") if pulisci(x)]
        atleti = [{"nome": nome_standard(a.get_text(" ")), "id": id_da_link(a["href"]),
                   "anno": anni[i] if i < len(anni) else ""} for i, a in enumerate(link)]
        righe.append(riga(intero(td[0].get_text()), intero(td[1].get_text()),
                          noc_standard(td[3].get_text()), atleti, td[6].get_text(" ")))
    return righe


# ---------------------------------------------------------------------------
# 4. MEMOSOFT (Europei, Africani, Panamericani, Montreal)
# ---------------------------------------------------------------------------
def memosoft_elenco(html, pasta):
    """Dal programma: elenco delle gare olimpiche Senior di un evento.
    "pasta" e' la cartella dell'evento sul sito (es. 147 oppure 2025/129)."""
    out, visti = [], set()
    for tr in BeautifulSoup(html, "lxml").find_all("tr"):
        if tr.find("tr"):
            continue
        a = tr.find("a", href=re.compile(r"regata\w*\.php\?nr=\d+.*pasta=" + re.escape(pasta) + r"(&|$)"))
        if not a:
            continue
        nr = re.search(r"nr=(\d+)", a["href"]).group(1)
        celle = []
        for td in tr.find_all("td", recursive=False):
            for span in td.find_all("span"):               # testo nascosto usato dai filtri
                span.extract()
            celle.append(pulisci(td.get_text(" ")))
        if len(celle) < 5 or nr in visti:
            continue
        visti.add(nr)
        prova = riconosci_prova(celle[3] + " " + celle[4])
        if prova:
            m = re.search(r"(\d\d)/(\d\d)/(\d{4})", celle[1])
            out.append({"nr": int(nr), "url": a["href"], "prova": prova, "turno": celle[2],
                        "data": f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else ""})
    return out


def memosoft_gara(html):
    """RANK | LANE | BIB(s) | bandiera | NF | NAMES | marca | TIME | DIF. | qual. | RACE | stato"""
    righe = []
    for tr in BeautifulSoup(html, "lxml").find_all("tr"):
        td = tr.find_all("td", recursive=False)
        if len(td) < 11 or tr.find("tr"):
            continue
        corsia, noc = intero(td[1].get_text()), noc_standard(td[4].get_text())
        if corsia is None or not noc:
            continue
        link = td[5].find_all("a")
        if link:
            atleti = [{"nome": nome_standard(a.get_text(" ")), "id": id_da_link(a.get("href")), "anno": ""}
                      for a in link if pulisci(a.get_text())]
        else:                                              # nomi senza link: divisi da <br>
            atleti = [{"nome": nome_standard(x), "id": "", "anno": ""}
                      for x in td[5].get_text("|").split("|") if pulisci(x)]
        risultato = td[7].get_text(" ") + " " + td[-1].get_text(" ")
        righe.append(riga(intero(td[0].get_text()), corsia, noc, atleti, risultato))
    return righe


# ---------------------------------------------------------------------------
# 5. IMAS (Brandeburgo, SEA Games)
# ---------------------------------------------------------------------------
def imas_giorni(html):
    return sorted(set(re.findall(r"\?day=(20\d\d-\d\d-\d\d)", html)))


def imas_gare(html, data):
    """Una pagina = tutte le gare di un giorno, gia' con i risultati."""
    out = []
    for d in BeautifulSoup(html, "lxml").select('details[id^="race-"]'):
        testata = pulisci(d.find("summary").get_text(" "))
        turno = d.select_one('[data-testid="public-race-stage"]')
        prova = riconosci_prova(re.sub(r"^.*?\d\d:\d\d", "", testata).split("·")[0])
        if not prova or not turno:
            continue
        righe = []
        for tr in d.select("tbody tr"):
            def cella(nome):
                x = tr.select_one(f'[data-testid="public-lane-{nome}"]')
                return pulisci(x.get_text(" ")) if x else ""
            atleti = []
            for li in tr.select('[data-testid="public-lane-crew-member"]'):
                m = re.match(r"(?:\d+\s*-\s*)?(.*?)\s*(?:\((\d{4})\))?$", pulisci(li.get_text(" ")))
                atleti.append({"nome": nome_standard(m.group(1)), "id": "", "anno": m.group(2) or ""})
            stato = trova_stato(tr.get_text(" "))
            nazione = tr.select_one('[data-testid="public-lane-nation"] abbr')
            noc = noc_standard(nazione.get_text()) if nazione else noc_standard(cella("nation"))
            if not noc:                                    # il Kosovo non ha bandiera: la sigla e' un testo semplice
                sigla = tr.select_one("td div span.font-medium")
                noc = noc_standard(sigla.get_text()) if sigla else ""
            noc = {"SIN": "SGP"}.get(noc, noc)             # codice vecchio di Singapore
            if noc == "AIN":                               # la lettera A o B sta nel nome della barca
                m = re.search(r"AIN-[AB]", tr.get_text(" "))
                noc = m.group() if m else noc
            righe.append(riga(intero(cella("rank")), intero(cella("number")), noc,
                              atleti, stato or cella("time")))
        out.append({"nr": intero(re.search(r"Race no\.\s*(\d+)", testata).group(1)) if "Race no." in testata else None,
                    "prova": prova, "turno": pulisci(turno.get_text()), "data": data, "righe": righe})
    return out


# ---------------------------------------------------------------------------
# 6. DIGICORP (Szeged)
# ---------------------------------------------------------------------------
def digicorp_elenco(html):
    """Programma: le righe "Day 1 - 2026-05-08" danno la data alle gare che seguono."""
    out, data = [], ""
    for tr in BeautifulSoup(html, "lxml").find_all("tr"):
        m = re.search(r"Day \d+ - (20\d\d-\d\d-\d\d)", pulisci(tr.get_text(" ")))
        if m:
            data = m.group(1)
        link = [a for a in tr.select('a[href*="/races/"]')]
        if len(link) >= 4 and not tr.find("tr"):
            prova = riconosci_prova(link[2].get_text(" "))
            if prova:
                out.append({"nr": intero(link[0].get_text()), "url": link[0]["href"], "prova": prova,
                            "turno": pulisci(link[3].get_text()), "data": data})
    return out


def digicorp_gara(html):
    righe = []
    blocco = BeautifulSoup(html, "lxml").select_one("[data-race-id] table")
    for tr in (blocco.find_all("tr") if blocco else []):
        td = tr.find_all("td", recursive=False)
        if len(td) < 4:
            continue
        atleti = []
        for a in td[2].select('a[href*="/athletes/"]'):
            img, anno = a.find("img"), a.find("span")
            atleti.append({"nome": nome_standard(img["alt"] if img else a.get_text(" ")),
                           "id": id_da_link(a["href"]), "anno": pulisci(anno.get_text()) if anno else ""})
        if not atleti:
            continue
        corsia, _, noc = pulisci(td[1].get_text(" ")).lstrip("#").partition(" ")
        righe.append(riga(intero(td[0].get_text()), intero(corsia), noc_standard(noc), atleti, td[-1].get_text(" ")))
    return righe


# ---------------------------------------------------------------------------
# 7. MICROPLUS (Giochi del Mediterraneo 2026): qui i dati arrivano in JSON
# ---------------------------------------------------------------------------
def microplus_elenco(dati):
    out = []
    for u in dati.get("Data") or []:
        prova = riconosci_prova(u.get("EventDescription"))
        if prova:
            out.append({"prova": prova, "turno": u.get("UnitPrintDescription") or "", "data": (u.get("StartDate") or "")[:10],
                        "genere": u["GenderCode"], "evento": u["EventCode"], "fase": u["PhaseCode"], "unita": u["UnitCode"]})
    return out


def microplus_gara(dati):
    righe = []
    for r in dati.get("Data") or []:
        atleti = []
        for a in (r.get("Composition") or {}).get("Athlete") or []:
            d = a.get("Description") or {}
            atleti.append({"nome": pulisci((d.get("FamilyName") or "").upper() + " " + (d.get("GivenName") or "")),
                           "id": "", "anno": (d.get("BirthDate") or "")[:4]})     # il codice e' dei Giochi, non ICF
        righe.append(riga(intero(r.get("Rank")), intero(r.get("StartCode")), noc_standard(r.get("OrganisationCode")),
                          atleti, r.get("IRM") or r.get("Result") or ""))
    return righe


# ---------------------------------------------------------------------------
# 8. PADDLE WORLDWIDE: classifica finale di ogni prova (per i controlli)
# ---------------------------------------------------------------------------
def paddle_classifiche(html):
    """{prova: [ {pos, sezione, atleti, noc, tempo, stato} ]} dalle pagine 2026."""
    out = {}
    for h in BeautifulSoup(html, "lxml").select('h3[id^="results-title"]'):
        prova = riconosci_prova(h.get_text())
        blocco = h.find_parent("div", id=re.compile("^results-"))
        if not prova or not blocco:
            continue
        sezione, righe = "", []
        for tr in blocco.select("tbody tr"):
            td = tr.find_all("td")
            if not td:
                sezione = pulisci(tr.get_text())           # "Final A", "Heat", "Did not start"
                continue
            atleti = [{"nome": nome_standard(a.get_text()), "id": "", "pw": a["href"].rsplit("/", 1)[-1], "anno": ""}
                      for a in td[1].select('a[href*="/athlete/"]')]
            r = riga(intero(td[0].get_text()), None, noc_standard(td[2].get_text(" ")), atleti, td[3].get_text())
            r["sezione"] = sezione
            righe.append(r)
        out[prova] = righe
    return out


# ---------------------------------------------------------------------------
# 9. LIBRI DEI RISULTATI IN PDF (Szeged 2025, Mondiali 2025, Asiatici 2026)
#    Le funzioni ricevono "pagine": per ogni pagina l'elenco delle parole con la
#    loro posizione, come le da' pdfplumber: {"text", "x0", "top"} (top = distanza
#    dall'alto). Restituiscono le gare gia' nella forma degli altri lettori.
# ---------------------------------------------------------------------------
TEMPO = r"(?:\d+:)?\d+\.\d+"
STATO = r"\b(" + "|".join(STATI) + r")\b"


def ripara_pari_merito(righe):
    """Nei pari merito del libro di Milano il posto (o il tempo) della seconda barca puo' stare su un'altra
    riga del PDF. Si ricava dall'altra barca: stesso tempo = stesso posto."""
    for r in righe:
        if r["stato"]:
            continue
        if r["tempo"] and not r["pos"]:
            r["pos"] = 1 + sum(1 for q in righe if q["tempo"] and secondi(q["tempo"]) < secondi(r["tempo"]))
        elif r["pos"] and not r["tempo"]:
            r["tempo"] = next((q["tempo"] for q in righe if q["tempo"] and q["pos"] == r["pos"]), "")


def righe_di_testo(parole):
    """Mette insieme le parole alla stessa altezza: una stringa per ogni riga della pagina."""
    righe = []
    for p in sorted(parole, key=lambda p: (p["top"], p["x0"])):
        if righe and abs(righe[-1]["top"] - p["top"]) <= 3:
            righe[-1]["parole"].append(p)
        else:
            righe.append({"top": p["top"], "parole": [p]})
    return [pulisci(" ".join(p["text"] for p in sorted(r["parole"], key=lambda p: p["x0"]))) for r in righe]


def libro_milano(pagine):
    """Mondiali 2025 (Microplus): una gara per pagina. Righe come
       "1 5 ESP 98909 DEL RIO Adrian 2002 38.68 (1) 1:21.33 FA"   = posto, corsia, nazione, codice ICF, nome, anno
       "111009 GRANERI Alex 2003 42.65 (2)"                       = altri componenti dell'equipaggio
    I tempi seguiti da "(n)" sono intermedi; il tempo finale non ha la parentesi."""
    out = []
    for parole in pagine:
        testo = righe_di_testo(parole)
        prova = next((riconosci_prova(t) for t in testo[:5] if re.fullmatch(r"[KC][124] (Men|Women) \d+m", t)), None)
        turno = next((t[8:] for t in testo if re.match(r"Results (Heat|Semifinal|Final)", t)), "")
        gara = next((m for m in (re.match(r"Race (\d+) (\d\d)/(\d\d)/(\d{4})", t) for t in testo) if m), None)
        if not prova or not turno or not gara:
            continue
        righe = []
        for t in testo:
            if t.startswith("Issued"):
                break
            m = re.match(r"(?:(\d+) )?(\d+) ([A-Z]{3}) (\d+) (.+?) ((?:19|20)\d\d)(?: (.*))?$", t)
            if m:
                resto = m.group(7) or ""
                finali = re.findall(rf"(?<![\d:.])({TEMPO})(?![\d.])(?! ?\()", resto)
                righe.append(riga(intero(m.group(1)), int(m.group(2)), m.group(3),
                                  [{"nome": nome_standard(m.group(5)), "id": m.group(4), "anno": m.group(6)}],
                                  trova_stato(resto) or (finali[0] if finali else "")))
                continue
            m = re.match(r"(\d{3,}) ([^\d(].*?) ((?:19|20)\d\d)\b", t)
            if m and righe:
                righe[-1]["atleti"].append({"nome": nome_standard(m.group(2)), "id": m.group(1), "anno": m.group(3)})
        ripara_pari_merito(righe)
        out.append({"nr": int(gara.group(1)), "prova": prova, "turno": turno, "righe": righe,
                    "data": f"{gara.group(4)}-{gara.group(3)}-{gara.group(2)}"})
    return out


def libro_hefei(pagine, primo_giorno="2026-04-24"):
    """Asiatici 2026: una gara per pagina. Il numero prima del nome e' il pettorale, NON il codice ICF.
    La pagina non dice il giorno: quando l'ora di partenza torna indietro, e' cominciato il giorno dopo."""
    out, giorno, ora_prima = [], int(primo_giorno[-2:]), 0
    for parole in pagine:
        testo = righe_di_testo(parole)
        via = next((m for m in (re.search(r"Start Time: (\d\d):(\d\d) Race (\d+)", t) for t in testo) if m), None)
        if not via:
            continue
        ora = int(via.group(1)) * 60 + int(via.group(2))
        giorno += ora < ora_prima
        ora_prima = ora
        prova = next((p for p in (riconosci_prova(t) for t in testo[:6]
                                  if re.match(r"(Men|Women)'s (Kayak|Canoe) (Single|Double|Four) \d+m", t)) if p), None)
        turno = next((m.group(1) for m in (re.search(r"Center (Heat \d+|Semifinal(?: \d)?|Final(?: [A-F])?)", t)
                                           for t in testo) if m), "")
        if not prova or not turno:
            continue
        righe, dentro = [], False
        for t in testo:
            if t.startswith("Rank Lane"):
                dentro = True
                continue
            if not dentro:
                continue
            if re.match(r"Progression|Chief", t):
                break
            m = re.match(r"(?:(\d+) )?(\d+) ([A-Z]{3}) (\d+) ([^\d]+?)(?= (?:\d|" + "|".join(STATI) + r")|$)(.*)$", t)
            if m:
                tempi = re.findall(rf"({TEMPO}) \( ?\d+ ?\)", m.group(6))         # l'ultimo e' il tempo finale
                righe.append(riga(intero(m.group(1)), int(m.group(2)), m.group(3),
                                  [{"nome": nome_standard(m.group(5)), "id": "", "anno": ""}],
                                  trova_stato(m.group(6)) or (tempi[-1] if tempi else "")))
                continue
            m = re.match(r"(\d+) ([A-Z][^\d]+?)(?= \d|$)", t)
            if m and righe:
                righe[-1]["atleti"].append({"nome": nome_standard(m.group(2)), "id": "", "anno": ""})
        out.append({"nr": int(via.group(3)), "prova": prova, "turno": turno, "righe": righe,
                    "data": f"{primo_giorno[:8]}{giorno:02d}"})
    return out


def libro_szeged(pagine):
    """Szeged 2025 (Digicorp): piu' gare per pagina, e una gara puo' continuare nella pagina dopo.
    Qui il testo da solo non basta (i nomi stanno sopra e sotto la nazione), quindi si usano le
    posizioni: la sigla della nazione e' il centro di ogni equipaggio; nomi e tempi piu' vicini a
    quel centro sono i suoi. Colonne (x): posto 33-50, corsia 58-75, nazione 105-140,
    nomi da 149, tempo 453-496, distacco da 496. Il libro non riporta i codici ICF."""
    gare = {}
    for parole in pagine:
        righe_pag = []                                     # parole raccolte per altezza (nomi: stessa riga)
        for p in sorted(parole, key=lambda p: (round(p["top"], 1), p["x0"])):
            righe_pag.append(p)
        titoli = []
        for p in parole:                                   # titolo: "K4 Men 500m – Heat I ... Race 5 ... 16/05/2025"
            if p["x0"] < 34 and re.fullmatch(r"[KC][124]", p["text"]):
                testo = pulisci(" ".join(q["text"] for q in sorted((q for q in parole if abs(q["top"] - p["top"]) <= 2.5),
                                                                   key=lambda q: q["x0"])))
                m = re.match(r"([KC][124] (?:Men|Women) \d+m) \S+ (.+?) Race (\d+) .*?(\d\d)/(\d\d)/(\d{4})$", testo)
                if m:
                    titoli.append((p["top"], m))
        titoli.sort(key=lambda x: x[0])
        for i, (alto, m) in enumerate(titoli):
            basso = titoli[i + 1][0] - 1 if i + 1 < len(titoli) else 1e9
            corpo = [p for p in righe_pag if alto + 24 < p["top"] < basso]
            # le note in fondo cominciano tutte a sinistra (x < 34) con un testo che non e' un posto
            fine = min((p["top"] for p in corpo if p["x0"] < 34.5 and (not p["text"].isdigit() or any(
                q["x0"] < 58 and q is not p and abs(q["top"] - p["top"]) < 1 for q in corpo))), default=1e9)
            corpo = [p for p in corpo if p["top"] < fine - 0.5]
            g = gare.setdefault(int(m.group(3)), {"nr": int(m.group(3)), "prova": riconosci_prova(m.group(1)), "righe": [],
                                                  "turno": m.group(2), "data": f"{m.group(6)}-{m.group(5)}-{m.group(4)}"})
            centri = sorted((p for p in corpo if 105 < p["x0"] < 140 and re.fullmatch(r"[A-Z]{3}", p["text"])),
                            key=lambda p: p["top"])
            for j, c in enumerate(centri):
                su = (centri[j - 1]["top"] + c["top"]) / 2 if j else -1
                giu = (centri[j + 1]["top"] + c["top"]) / 2 if j + 1 < len(centri) else 1e9
                suoi = [p for p in corpo if su < p["top"] <= giu]
                accanto = [p for p in suoi if abs(p["top"] - c["top"]) < 4]
                posto = next((p["text"] for p in accanto if p["x0"] < 50 and p["text"].isdigit()), "")
                corsia = next((p["text"] for p in accanto if 58 < p["x0"] < 75), "")
                # nei 1000 m gli intermedi (750 e 500 m) stanno tra i nomi e il tempo: via tutto cio' che e' un tempo
                nomi = righe_di_testo([p for p in suoi if 149 < p["x0"] < 410 and not re.fullmatch(TEMPO, p["text"])])
                destra = sorted((p for p in suoi if p["x0"] > 453), key=lambda p: (p["top"], p["x0"]))
                stato = next((p["text"] for p in destra if p["text"] in STATI), "")
                tempi = [p["text"] for p in destra if p["x0"] < 496 and re.fullmatch(TEMPO, p["text"])]
                g["righe"].append(riga(intero(posto), intero(corsia), c["text"],
                                       [{"nome": nome_standard(re.sub(r"\xad|\(cid:\d+\)", "-", n)), "id": "", "anno": ""}
                                        for n in nomi], stato or (tempi[0] if tempi else "")))
    return [g for g in sorted(gare.values(), key=lambda g: g["nr"]) if g["prova"]]
