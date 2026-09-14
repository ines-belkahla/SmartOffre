"""Ollama calls for PDF transcription, extraction, and structured generation."""

import json
import os
from typing import TypeVar
import ollama
from dotenv import load_dotenv
from pydantic import BaseModel

from .paths import PROJECT_ROOT
from .telemetry import record_schema_validation, tracked_model_call

load_dotenv(PROJECT_ROOT / ".env")

TEXT_MODEL = os.getenv("OLLAMA_TEXT_MODEL", "qwen2.5:7b")
VISION_MODEL = os.getenv("OLLAMA_VISION_MODEL", "qwen2.5vl:7b")

# Ollama's default context window is much smaller than a multi-page
# document needs. Exceeding it doesn't raise an error -- Ollama silently
# drops the oldest part of the input and continues, which is why a rich
# document could come back as an almost-entirely-null JSON with no error
# at all. Set explicitly and generously here rather than trusting the
# per-model default.
CONTEXT_WINDOW_EXTRACTION = 16384   # long documents genuinely need this much room
CONTEXT_WINDOW_SMALL = 8192          # short calls: verification, transcription, generation

OPTIONS_TRANSCRIPTION = {"temperature": 0, "num_predict": 1500, "num_ctx": CONTEXT_WINDOW_SMALL}
StructuredModel = TypeVar("StructuredModel", bound=BaseModel)

PROMPT_TRANSCRIPTION = """You are a transcription tool. Your only task is to faithfully reproduce the text visible on this scanned document image, exactly as it appears, word for word.

Strict rules:
- Only transcribe what you can read clearly. If a word, name, date, or number is illegible or blurry, write [illisible] at that spot instead of guessing a plausible value.
- Never invent content, even to "complete" a sentence that looks incomplete.
- Preserve the order of the text as it appears on the page (header, body, signature, stamps).
- If a stamp contains legible text, transcribe it and prefix it with [tampon: ...]. If illegible, write [tampon illisible].
- Do not summarize or rephrase: transcribe the source text exactly as it is. The document is in French -- keep the transcription in French, do not translate it.

Respond only with the transcribed text, no comment or explanation."""

def transcrire_image(image: bytes, keep_alive: str | int = 0) -> str:
    response = tracked_model_call(
        lambda: ollama.chat(
            model=VISION_MODEL,
            options=OPTIONS_TRANSCRIPTION,
            keep_alive=keep_alive,
            messages=[
                {"role": "system", "content": PROMPT_TRANSCRIPTION},
                {"role": "user", "content": "Transcribe this page.", "images": [image]},
            ],
        )
    )
    return response["message"]["content"]

def _extraction_token_budget(text: str) -> int:
    """
    Longer documents need more room to produce a complete JSON output --
    a fixed cap (1200) truncates mid-generation on long technical annexes
    (10+ pages), producing invalid/incomplete JSON, which is why
    extraction was failing on documents like your 15-page example.
    Scales with input length, but plateaus at 3500: since long documents
    now get condensed into a summary rather than transcribed verbatim
    (see the prompt below), output length doesn't need to keep growing
    indefinitely with input length.
    """
    return min(3500, max(1200, len(text) // 4))

def extraire_json(text: str, schema: dict, type_document: str, categories_connues: list[str],
                  num_ctx: int | None = None, keep_alive: int | None = None) -> dict:
    if num_ctx is None:
        num_ctx = CONTEXT_WINDOW_EXTRACTION
    system_prompt = f"""You extract information from a French commercial document ({type_document}) into structured JSON. The document's own text is in French; keep every extracted text value (objet, contenu, etc.) in French exactly as written -- never translate anything.

Strict rules against inventing data:
- Never invent a value (name, date, reference, amount) that does not clearly appear in the provided text. Use `null` for any field that is absent, ambiguous, or marked [illisible] in the text.
- A signatory or date associated with [illisible] or [tampon illisible] must stay `null` -- never a plausible guess.

Distinction between systems, scope, and requested work:
- "systemes_concernes": only explicitly named IT products, applications, platforms, modules, and external services (examples: "UniB@nk", "Mobile Payment", "MOURABHA", "IJARA", "LDAP"). Generic phrases such as "applications internes", "plateformes digitales", "systeme d'information", and "ensemble des utilisateurs" are not named systems.
- "perimetres_concernes": generic populations, channels, or application groups affected by the work, such as "applications internes", "plateformes digitales", or "ensemble des utilisateurs".
- "solutions_cibles": generic solutions that the client wants created or acquired, such as "solution de gestion electronique des documents" or "portail de suivi des demandes clients". These are target outcomes, not existing named systems.
- "prestations_demandees": preserve EVERY explicit requested task, deliverable, constraint, integration, deadline request, test, and requested offer component as a short action phrase. This includes requests such as "Fournir une offre financiere", "Fournir une offre technique detaillee", "Proposer les delais de realisation", and every numbered annex requirement. Never collapse several distinct requirements into one generic summary and never omit one because it seems administrative.

Distinction between jours_homme and monetary amounts (montant_ht, montant_ttc, prix_unitaire_ht) -- a common source of errors:
- "jours_homme" is a count of working days (effort), a plain small number (e.g. 5, 45, 120), usually next to "jours", "JH", or "jours-homme" in the text. NEVER a monetary value.
- "montant_ht", "montant_ttc", "prix_unitaire_ht" are amounts of money in Tunisian dinars, usually next to "DT" or shown in a pricing table. NEVER a day-count.
- Decide using the unit written next to the number in the source, not the number's size.

How to write "contenu":
- Write it as normal flowing prose in complete sentences -- never reproduce the source document's bullet points, numbered lists, or nested outline structure (e.g. "3.1.1", "3.2"). Describe procedures or conditional logic (e.g. "if timeout, do X; if error code Y, do Z") in plain sentences, not as copied list structure.
- Short documents (a typical 1-2 page letter): contenu can closely follow the source text.
- Long documents (several pages, a technical annex, a detailed specification): contenu must be a thorough but CONDENSED summary covering every distinct topic and requirement, not a verbatim transcript.
- Before responding, check the source from beginning to end and ensure every explicit requirement is represented either in "prestations_demandees" or "contenu". Pay special attention to the final paragraph, annexes, deadlines, requested technical/financial offer components, named integrations such as LDAP, and requirements located after the main subject paragraph.
- Do not repeat, inside contenu, line items already captured in "lignes" -- contenu is the narrative/technical body, "lignes" is only the pricing table. Avoid duplicating the same information in both.

Other fields:
- "categorie": one of the already-known categories if one clearly matches (look especially at the document's objet), otherwise a new short label in lowercase with underscores.
- "format_offre": for an offre, use "cahier_des_charges" only when it contains detailed specifications and several sections such as architecture, acceptance criteria, responsibilities, prerequisites, or annexes; otherwise use "simple". For a demande, use "indetermine" because the application classifies the requested output separately.
- "format_offre_signals": short labels for the structural signals supporting that classification. Document length alone is not a signal.
- "objet": look after "Objet :", usually at the very start of the document.
- "reference": the document's OWN reference number. A single short string, or null if none found.
- Do not treat footer form/template codes (for example "PAP 02"), page numbers, company registration numbers, or received-stamp tracking marks as the document's own reference.
- "references_anterieures": list of plain text strings only — NEVER objects or dictionaries. Every reference to a prior contract, letter, or document, as a plain text string. If the source has structured info (date, type, parties), join them into one string.
- "lignes": ONLY for a genuine pricing/tarification table (rows with a designation and a monetary amount). Never use it for numbered procedural steps, error-handling sequences, or technical workflow descriptions -- those belong in "contenu" as prose. Leave `prix_unitaire_ht` or `montant_ht` as `null` for a row if only one grouped total covers several rows together.
- "montant_ht", "montant_ttc", "jours_homme": overall totals if present, otherwise `null`.

Already-known categories: {', '.join(categories_connues) or '(none)'}

Respond only with valid JSON matching this schema:
{json.dumps(schema, ensure_ascii=False)}"""

    if type_document == "demande":
        system_prompt += """

Validity assessment (ONLY for demandes):
Assess whether the text describes an IT or business need concrete enough to draft an offer.
- `valide: true` if it describes even briefly a system, feature, problem, or expected service.
- `valide: false` if it is an unrelated single word, a test string, or describes no identifiable need.
- `raison`: a short French explanation if valide is false, otherwise null.
Include "valide" and "raison" in the JSON output."""

    first_budget = _extraction_token_budget(text)
    for attempt, num_predict in enumerate(
        (first_budget, min(5000, max(2400, first_budget * 2)))
    ):
        response = tracked_model_call(
            lambda: ollama.chat(
                model=TEXT_MODEL,
                format="json",
                options={"temperature": 0, "num_predict": num_predict, "num_ctx": num_ctx},
                keep_alive=keep_alive,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": text},
                ],
            ),
            retry=attempt > 0,
        )
        try:
            output = json.loads(response["message"]["content"])
            if not isinstance(output, dict):
                raise ValueError("extraction output must be a JSON object")
            record_schema_validation(True)
            return output
        except (json.JSONDecodeError, ValueError):
            record_schema_validation(False)
            if num_predict != first_budget:
                raise
    raise RuntimeError("extraction failed without a valid JSON response")


def auditer_extraction(text: str, extraction: dict, type_document: str) -> dict:
    """Find source-backed facts omitted by the first extraction pass."""
    schema = {
        "type": "object",
        "properties": {
            "client": {"type": ["string", "null"]},
            "date": {"type": ["string", "null"]},
            "reference": {"type": ["string", "null"]},
            "objet": {"type": ["string", "null"]},
            "systemes_manquants": {"type": "array", "items": {"type": "string"}},
            "exigences_manquantes": {"type": "array", "items": {"type": "string"}},
            "contenu_manquant": {"type": ["string", "null"]},
        },
        "required": ["systemes_manquants", "exigences_manquantes"],
    }
    system_prompt = f"""You audit a structured extraction of a French {type_document} against its source text.

Return ONLY facts that are explicitly present in the source but missing from the extraction.
- Never infer, complete, or invent a fact.
- Scalar fields: return a value only when the extraction field is empty and the source clearly contains it; otherwise null. A footer/template code such as "PAP 02" is not a document reference.
 - systemes_manquants: explicitly named systems, applications, modules, platforms, external services, and integrations omitted from systemes_concernes. Never report generic scopes such as applications internes or plateformes digitales as systems.
- exigences_manquantes: every omitted requested task, deliverable, deadline request, requested offer component, annex item, test, constraint, or integration.
- contenu_manquant: concise source-backed information omitted from both contenu and exigences; null if none.
- Pay special attention to final paragraphs, annexes, LDAP, requested technical/financial offer components, and realization deadlines.

Respond only with JSON matching this schema:
{json.dumps(schema, ensure_ascii=False)}"""
    response = tracked_model_call(
        lambda: ollama.chat(
            model=TEXT_MODEL,
            format="json",
            options={"temperature": 0, "num_predict": 1600, "num_ctx": CONTEXT_WINDOW_EXTRACTION},
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": (
                        "SOURCE:\n" + text + "\n\nCURRENT EXTRACTION:\n"
                        + json.dumps(extraction, ensure_ascii=False)
                    ),
                },
            ],
        )
    )
    try:
        output = json.loads(response["message"]["content"])
    except json.JSONDecodeError:
        record_schema_validation(False)
        raise
    record_schema_validation(True)
    return output


def generer_modele_structure(
    prompt: str,
    system_prompt: str,
    output_type: type[StructuredModel],
    keep_alive: int | None = None,
    num_ctx: int = 8192,
    num_predict: int = 2500,
    retry_num_predict: int = 5000,
    temperature: float = 0.2,
) -> StructuredModel:
    """Generate structured output without increasing context on retry."""
    schema = output_type.model_json_schema()
    validation_feedback = ""
    for attempt, output_budget in enumerate((num_predict, retry_num_predict)):
        retry_prompt = prompt
        if validation_feedback:
            retry_prompt += (
                "\n\nThe previous response was invalid. Correct the validation error below and "
                "return only a complete JSON object matching the schema. Do not repeat the invalid "
                "formatting.\nVALIDATION ERROR:\n"
                + validation_feedback
            )
        response = tracked_model_call(
            lambda: ollama.chat(
                model=TEXT_MODEL,
                format=schema,
                options={
                    "temperature": temperature,
                    "num_predict": output_budget,
                    "num_ctx": num_ctx,
                },
                keep_alive=keep_alive,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": retry_prompt},
                ],
            ),
            retry=attempt > 0,
        )
        try:
            output = output_type.model_validate_json(response["message"]["content"])
            record_schema_validation(True)
            return output
        except Exception as error:
            record_schema_validation(False)
            if output_budget == retry_num_predict:
                raise
            validation_feedback = str(error)[:2000]
    raise RuntimeError("offer generation failed without a valid structured response")
