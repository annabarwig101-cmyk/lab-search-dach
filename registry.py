import re
from dataclasses import dataclass
from typing import Literal

# --- Classes ---

@dataclass(frozen=True)
class Category:
    """
    Medical domain used to group related diagnostic services.

    Attributes:
        key: Unique identifier for the category (e.g., 'dexa', 'lab').
        name: Human-readable display name.
        color: Hex color code used for UI representation.
    """
    key: str 
    name: str # prev: label
    color: str

@dataclass(frozen=True)
class Service:
    """
    Diagnostic service that is offered under a specific category.

    Attributes:
        key: Unique identifier for the service (e.g., 'body_composition').
        name: Human-readable service name.
        category: Key referencing the parent `Category`.
        description: Detailed scope and exclusion criteria for the service.
        regex: Compiled pattern used to detect mentions of this service in text.
        questions: Optional tuple of `Question` keys applicable to this service.
    """
    key: str
    name: str 
    category: str 
    description: str      
    regex: re.Pattern  
    questions: tuple[str, ...] = ()  

@dataclass(frozen=True)
class Question:
    """
    Question to be answered for a service via language model.

    Attributes:
        key: Unique identifier for the question (e.g., 'offered', 'self_pay').
        type: Expected answer format ('bool' for yes/no, 'price' for numeric price).
        prompt: Question template.
        regex: Optional compiled pattern to extract relevant text snippets.
    """
    key: str
    type: Literal["bool", "price"] 
    prompt: str                       
    regex: re.Pattern | None = None  

# --- Regional Settings --- Only countries and currencies of the DACH region are listed. German is assumed as primary language. 

COUNTRIES = {"DE": "Deutschland", "AT": "Österreich", "CH": "Schweiz"}
PRICE = re.compile(r"\d{1,4}(?:[.,]\d{1,2})?\s?(?:€|eur|chf)|(?:€|chf)\s?\d{1,4}", re.I)
CURRENCY = {"€": "EUR", "euro": "EUR", "eur": "EUR", "fr.": "CHF", "sfr": "CHF", "sfr.": "CHF",
            "franken": "CHF", "chf": "CHF"}
LANGUAGE = "de"

# --- Registry Data ---

CATEGORIES = {c.key: c for c in [
    Category("dexa", "DEXA 🔵", "#0275d8"),
    Category("lab", "Blutlabor 🔴", "#d9534f")
]}

SERVICES = {s.key: s for s in [
    Service("body_composition", "Body Composition Scan", "dexa",
            "Ganzkörper-DEXA-Analyse der Körperzusammensetzung (Körperfettanteil, Muskelmasse, Fettmasse). "
            "WICHTIG: Eine normale Knochendichtemessung (Osteodensitometrie, Osteoporose) oder das bloße Wort 'DEXA' ohne Hinweis auf Körperfett/Muskelmasse/Körperzusammensetzung zählt NICHT (dann value=null setzen).",
            re.compile(r"body[-_]?comp|muskelmasse|(?:ganz)?k(?:oe|ö)rper(?:zusammensetzung|fett|analyse|[-_]?(?:(?<![a-z])d(?:e)?xa(?![a-z])|scan|messung))", re.I)
            ),
    Service(
            "bone_density", "Knochendichtemessung", "dexa",
            "Medizinische Knochendichtemessung (Osteodensitometrie, Osteoporose-Diagnostik, DEXA/DXA der Knochen). "
            "Eine reine Fitness-Analyse von Körperfett und Muskelmasse ohne Knochendichtemessung zählt NICHT.",
            re.compile(r"knochendicht|osteodensi|osteoporose|(?<![a-z])d(?:e)?xa(?![a-z]|scan|messung)", re.I)
            ),
    Service(
            "blood_test", "Blutuntersuchung", "lab",
            "Blutabnahme direkt vor Ort beim Patienten mit anschließender Laboranalyse (z. B. Blutbild, Blutwerte). "
            "WICHTIG: Allgemeine Aussagen wie 'Laboranalytik' und 'labormedizinische Diagnostik' ohne ausdrückliche Erwähnung von Blutabnahme, Blutentnahme, Blutbild oder Blutwerten zählen NICHT (dann value=null setzen).",
            re.compile(r"blut(?:untersuchung|abnahme|entnahme|test|bild|wert)", re.I)
            ),
]}

QUESTIONS = {q.key: q for q in [
    Question("offered", "bool", "Wird „{name}“ angeboten?"),
    Question("self_pay", "bool",
             "Kann man „{name}“ ohne ärztliche Überweisung als Selbstzahler (privat) buchen?",
             re.compile(r"selbstzahl|privatleistung|(?:ohne|keine)\s(?:\w+\s){0,2}(?:ü|ue)?(?:berweis|zuweis)", re.I)),
    Question("price", "price",
             "Welcher Preis wird für „{name}“ genannt? Nur eine Zahl für DIESE Leistung; "
             "bei Preisspanne der niedrigste Preis; ohne eindeutigen Preis: null.",
             PRICE)
]}

REGISTRY_MAP = {
    "categories": (CATEGORIES, "categories"),
    "services": (SERVICES, "services"),
}

# --- URL Matching ---

PATH_HINT = re.compile(
    "|".join(s.regex.pattern for s in SERVICES.values())
    + r"|preis|kosten|leistung|angebot|selbstzahler|faq|verzeichnis|patient|info|labor(?:diagnostik|test|analyse)?",
    re.I,
)

# --- Lookups ---

def services_for(categories: list[str]) -> list[Service]:
    return [s for s in SERVICES.values() if s.category in categories]

def questions_for(svc: Service) -> list[Question]:
    return [QUESTIONS[k] for k in (svc.questions or QUESTIONS)]

# --- Model Prompts ---


SYSTEM_PROMPT = """Du extrahierst Fakten aus Webseitentexten medizinischer Praxen und Labore.
Strenge Regeln:
- value=true NUR, wenn die gefragte Leistung im Text ausdrücklich mit ihren Merkmalen genannt wird.
- value=false NUR, wenn ausdrücklich steht, dass die Leistung NICHT angeboten wird.
- Wenn die Leistung nicht eindeutig erwähnt wird oder nur eine ähnliche Leistung genannt ist: value=null, quote=null.
- Übertrage NIEMALS Informationen oder Preise von einer anderen Leistung.
- quote = kurzes, EXAKT WÖRTLICHES Zitat aus dem Text (max. 200 Zeichen), sonst null.
- Ein Preis belegt self_pay nur, wenn Begriffe wie Selbstzahler, Privatleistung oder ohne Überweisung dabeistehen.
- Antworte ausschließlich im vorgegebenen JSON-Format."""

USER_PROMPT = """Prüfe AUSSCHLIESSLICH diese eine Leistung: „{name}“
Definition & Abgrenzung: {description}

{distinct}Fragen zu „{name}“:
{questions}

Webseitentext:
{context}"""

DISTINCT_PROMPT = "WICHTIGE ABGRENZUNG – Verwechsle die gesuchte Leistung NICHT mit folgenden anderen Leistungen:\n{items}\n\n"

