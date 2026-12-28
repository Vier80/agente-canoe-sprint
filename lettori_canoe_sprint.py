# -*- coding: utf-8 -*-
"""
lettori_canoe_sprint.py · versione 0.1 (28/12/2026)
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
    I nomi sono gli stessi del db Agente Rowing. Se non lo capisce: (testo, None)."""
    t = pulisci(testo)
    m = re.search(r"\b(Heat|Round)\b\s*([IVX]+|\d+)?", t, flags=re.I)
    if m:
        n = m.group(2)
        return "Heat", (int(n) if n and n.isdigit() else ROMANI.get((n or "").upper(), 1))
    m = re.search(r"semi\s*-?\s*finals?\s*-?\s*(\d+)?", t, flags=re.I)
    if m:
        return "Semifinal", int(m.group(1) or 1)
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
