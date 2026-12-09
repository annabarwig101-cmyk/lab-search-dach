# Lab Search DACH

Karte von Praxen und Laboren in Deutschland, Österreich und der Schweiz mit
- **DEXA Body Composition Scan** (nicht nur Knochendichte) und/oder
- **Blutuntersuchung als Selbstzahler** (ohne Überweisung).

Datenbasis: [OpenStreetMap](https://www.openstreetmap.org) (Abfrage via [Overpass turbo](https://overpass-turbo.eu)). <br><br>
Die Webseiten der Anbieter wurden gescrapt und mit einem lokalen LM ([granite4.1:3b](https://ollama.com/library/granite4.1:3b)) ausgewertet. Um die Datenqualität zu erhöhen und Halluzinationen entgegenzuwirken, wurden pro Leistung Seitentexte als Nachweis zitiert und ad-hoc mit einem Regex überprüft. Dies hat zur Folge, dass nur ein geringfügiger Datenbestand Praxen und Labore in der Kartenansicht auflistet, die DEXA Body Composition und Blutuntersuchung als Selbstzahler anbieten. 

## Quick Start

```bash
pip install -r requirements.txt
streamlit run app.py --server.address 0.0.0.0

# Alternativ: alle Einträge anzeigen - dies listet alle Standorte auf, die im Rahmen der Datenbeschaffung erfasst worden sind
streamlit run app.py --server.address 0.0.0.0 -- --all
```

**Mobile Version:** `http://<IP-ADDRESSE>:8501` 


## API (optional)

```bash
uvicorn api:app --host 0.0.0.0 --port 8000 
streamlit run app.py --server.address 0.0.0.0 -- --api-url "http://localhost:8000"
```

Testen im Browser: <http://localhost:8000/docs> <br>
(außerdem: `/health`, `/providers`)



## Datenbeschaffung

Voraussetzung: Overpass-Exporte liegen in `data/` (oder einem eigenen definierten Pfad -d). Exporte sind Kategorie-spezifisch. 

Um die Suche nach möglichen Standorten in Overpass zu erleichtern, ist bewusst die Entscheidung getroffen worden, den Fokus auf radiologische Einrichtungen (für DEXA) und Labore (für Blutuntersuchungen) zu richten. Einträge ohne URLs werden vorab rausgefiltert. Queries s. unten. 

`preprocess.py` erstellt / erweitert eine GeoJSON-Datei, die alle relevanten Informationen zur Darstellung der Karte erfasst. Mit `--discover` wird eine Lookup-Datei erstellt, die Standorte mit relevanten URLs auf deren Webseite matcht (Relevanz basiert auf Word-Häufigkeit). 

```bash

# Beispiel-Aufruf 
python3 preprocess.py dexa_export.geojson -c dexa -d data/ --discover
# Update: Erweiterung um eine neue Kategorie z.B. Blutlabor
python3 preprocess.py lab_export.geojson -c lab -d data/ --discover

# Klassifikation 
ollama serve
ollama pull granite4.1:3b
python3 classify.py -d data/
```

Nützliche Optionen für `classify.py`:

```bash
--limit 5                      # nur die ersten 5 Einträge
--ids node/123 way/456         # nur bestimmte Einträge
--force                        # bereits klassifizierte Einträge wiederholen
--model qwen3:8b               # anderes Modell
```

Jede Kategorie wird pro Leistung bewertet (DEXA nach Knochenmessung und Body Composition, Labor nach Blutuntersuchung). 

### Beispiel-Output: 
```bash
#id: "node/4957016732"
"website": "https://www.synlab.at",
    "services": {
     "blood_test": {
      "offered": {
       "value": true,
       "currency": null,          
       "evidence": "Wir bieten ein umfassendes Spektrum an medizinisch-diagnostischen Dienstleistungen, zu denen auch Blutuntersuchung gehört.",
       "source_url": null, 
       "confidence": "low"
      },
      "self_pay": {
       "value": true,
       "currency": null,
       "evidence": "Für Privatleistungen, die von der Krankenkasse nicht übernommen werden, stehen Ihnen folgende Zahlungsmöglichkeiten zur Verfügung: Bar, Bankomat (Maestro), Kreditkarte (Visa, Mastercard).",
       "source_url": "https://www.synlab.at/leistungen/patienten/faq-fuer-patienten/",
       "confidence": "high"
      },
      "price": {
       "value": null,
       "currency": null,
       "evidence": null,
       "source_url": null,
       "confidence": null
      }
     }
...
```



Jeder Einträg ist zusätzlich mit einem Status versehen, der zur Glaubwürdigkeit der zitierten Nachweise herangezogen werden kann:<br>
- `raw`: Klassifikation fehlgeschlagen
- `auto`: Überprüfung nicht nötig
- `needs_review`: menschlichen Überprüfung empfehlenswert
- `verified`: manuelle Nachtragung durch Human Intervention

## Overpass-Queries

DEXA:
```text
[out:json][timeout:60];
area["ISO3166-1"~"^(DE|AT|CH)$"]->.dach;
nwr["healthcare:speciality"~"radiology"][~"^(website|contact:website|url)$"~"."](area.dach);
out center;
```

Blutlabor:
```text
[out:json][timeout:60];
area["ISO3166-1"~"^(DE|AT|CH)$"]->.dach;
nwr["healthcare"="laboratory"][~"^(website|contact:website|url)$"~"."](area.dach);
out center;
```

## Ordnerstruktur

```text
├── api.py          
├── app.py         
├── classify.py    
├── preprocess.py   
├── registry.py     
├── schema.py      
├── scraper.py     
├── utils.py       
├── requirements.txt
└── data/
    ├── dexa_export.geojson   
    ├── lab_export.geojson    
    ├── map.geojson          
    └── id2urls.json          
```



## Limitations und Future Work 

- Das Projekt basiert auf die frei zugängliche Geodatenbank **OpenStreetMap**, wo Informationen fehlen (z.B. Webseiten-Link) oder veraltet sind. Zudem wurde aufgrund des Rate-Limits keine API verwendet. Zum Zwecke der Automatisierung empfielt es sich eine kostenpflichtige API zu verwenden. 
- Um die Datenqualität zu erhöhen, wurden evtl. mögliche Kandidaten, die Blutuntersuchungen und/oder DEXA anbieten, rausgefiltert. Optimierungen bestehen in der Query-Pool-Auswahl, URL-Scrapping, der Verwendung eines leistungsstärkeres Models, Prompt Engineering sowie der Regex-Filterung.
- Evaluation gegen manuell geprüftes Referenz-Set.


## Lizenz & Quellen

© 2026 Anna Barwig. Alle Rechte vorbehalten. Dieser Code darf für den persönlichen, nicht-kommerziellen Gebrauch angesehen, ausgeführt und angepasst sowie zu Evaluationszwecken gelesen und getestet werden. Jede kommerzielle Nutzung bedarf meiner vorherigen schriftlichen Zustimmung.

© Daten [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), [ODbL](https://opendatacommons.org/licenses/odbl/).