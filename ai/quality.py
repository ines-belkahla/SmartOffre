"""Deterministic quality checks for the current prototype pipeline."""
from __future__ import annotations

import math
import re

from .offer_format import validate_offer_format_structure
import unicodedata


def _normalize(text: object) -> str:
    value = unicodedata.normalize("NFKD", str(text or "").lower())
    value = "".join(char for char in value if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^a-z0-9@]+", " ", value).split())


def _parse_number(value: str) -> float:
    value = value.replace(" ", "").replace("\u00a0", "")
    if "," in value and "." in value:
        if value.rfind(",") > value.rfind("."):
            value = value.replace(".", "").replace(",", ".")
        else:
            value = value.replace(",", "")
    elif "," in value:
        value = value.replace(",", ".")
    return float(value)


_PAYMENT_LABEL = re.compile(
    r"\b(?:conditions?|modalites?|delais?|echeances?|echeancier)\s+de\s+"
    r"(?:paiement|reglement)\b"
)
_PAYMENT_SCHEDULE = re.compile(
    r"\b(?:paiement|reglement)\s+(?:est\s+)?(?:a|sous|dans|en)\s+"
    r"(?:\d+\s+jours?|(?:la\s+)?(?:commande|livraison|reception|signature)|comptant)\b"
)
_PAYMENT_INSTALLMENT = re.compile(r"\b(?:acompte|solde)\s+(?:de\s+)?\d+\b")
_PAYMENT_PERCENT_SCHEDULE = re.compile(
    r"\b\d+\s+(?:a|a\s+la|a\s+l)\s+"
    r"(?:commande|livraison|reception|signature)\b"
)
_NEGATED_PAYMENT = re.compile(
    r"\b(?:aucune?s?|sans|pas\s+de|"
    r"(?:ne\s+pas|pas)\s+(?:inclure|ajouter|prevoir)\s+(?:de\s+)?)\s*"
    r"(?:conditions?|modalites?|echeances?|echeancier)\s+de\s+"
    r"(?:paiement|reglement)\b"
)


def text_mentions_payment_conditions(text: object) -> bool:
    """Detect commercial payment terms without confusing delivery deadlines."""
    normalized = _normalize(text)
    return bool(
        _PAYMENT_LABEL.search(normalized)
        or _PAYMENT_SCHEDULE.search(normalized)
        or _PAYMENT_INSTALLMENT.search(normalized)
        or _PAYMENT_PERCENT_SCHEDULE.search(normalized)
    )


def demand_has_explicit_payment_terms(demande: dict) -> bool:
    """Authorize payment output only when concrete terms exist in source fields."""
    source = " ".join(
        str(demande.get(field) or "")
        for field in (
            "objet",
            "contenu",
            "prestations_demandees",
            "perimetres_concernes",
            "solutions_cibles",
        )
    )
    normalized = _normalize(source)
    if _NEGATED_PAYMENT.search(normalized):
        return False
    concrete_terms = bool(
        _PAYMENT_SCHEDULE.search(normalized)
        or _PAYMENT_INSTALLMENT.search(normalized)
        or _PAYMENT_PERCENT_SCHEDULE.search(normalized)
        or (
            _PAYMENT_LABEL.search(normalized)
            and re.search(
                r"\b(?:\d+|commande|livraison|reception|signature|comptant)\b",
                normalized,
            )
        )
    )
    return concrete_terms


def validate_draft(
    draft: str,
    demande: dict,
    offer_structure: dict | None = None,
    requirement_coverage: dict | None = None,
) -> dict:
    """Return explainable checks and warnings for one generated draft."""
    normalized = _normalize(draft)
    demande_text = " ".join(
        str(demande.get(field) or "")
        for field in ("objet", "contenu", "prestations_demandees", "systemes_concernes")
    )
    normalized_demande = _normalize(demande_text)
    engineer_authorized = bool(
        requirement_coverage
        and requirement_coverage.get("engineer_authorized_revision")
    )

    structure = {
        "objet": bool(re.search(r"(?im)^\s*(?:#{1,6}\s*)?objet\s*:", draft)),
        "table": all(
            header in normalized
            for header in ("designation", "nombre de jours homme", "delais de realisation")
        ),
        "closing": "veuillez agreer" in normalized,
    }
    if demande.get("format_offre") == "cahier_des_charges":
        excluded_headers = {
            "systemes concernes", "offre financiere", "conditions de paiement",
            "estimation des charges et delais",
        }
        if offer_structure is not None:
            detailed_titles = {
                _normalize(section.get("title") or section.get("type"))
                for section in offer_structure.get("sections") or []
                if _normalize(section.get("title") or section.get("type"))
                not in excluded_headers
            }
        else:
            rendered_headers = re.findall(r"(?im)^\s*#{2,6}\s+(.+)$", draft)
            detailed_titles = {
                re.sub(r"^\d+(?:\s+|(?:\.\d+)*\s+)", "", _normalize(header))
                for header in rendered_headers
                if re.sub(r"^\d+(?:\s+|(?:\.\d+)*\s+)", "", _normalize(header))
                not in excluded_headers
            }
        structure["format cahier des charges"] = len(detailed_titles) >= 2

    systems = [str(value) for value in demande.get("systemes_concernes") or []]
    missing_systems = [system for system in systems if _normalize(system) not in normalized]

    multiplications = re.findall(
        r"(\d[\d\s.,]*)\s*J\s*/?\s*H\s*[x×*]\s*(\d[\d\s.,]*)\s*DT\s*/?\s*jour",
        draft,
        flags=re.IGNORECASE,
    )
    displayed_totals = re.findall(r"=\s*(\d[\d\s.,]*)\s*DT", draft, flags=re.IGNORECASE)
    arithmetic_checked = bool(multiplications and displayed_totals)
    arithmetic_passed = True
    arithmetic_expected = arithmetic_displayed = None
    if arithmetic_checked:
        arithmetic_expected = sum(_parse_number(days) * _parse_number(rate) for days, rate in multiplications)
        arithmetic_displayed = _parse_number(displayed_totals[-1])
        arithmetic_passed = math.isclose(
            arithmetic_expected,
            arithmetic_displayed,
            abs_tol=max(0.01, arithmetic_expected * 0.001),
        )

    risk_flags = []
    if "taux journalier" in normalized:
        risk_flags.append("Le taux journalier interne est visible dans l'offre.")
    if "annexe" in normalized and "annexe" not in normalized_demande:
        risk_flags.append("L'offre mentionne une annexe absente de la demande.")
    payment_in_draft = text_mentions_payment_conditions(draft)
    payment_in_demande = demand_has_explicit_payment_terms(demande)
    if payment_in_draft and not payment_in_demande:
        risk_flags.append("Des conditions de paiement ont ete ajoutees sans source dans la demande.")
    internal_detail_pattern = re.compile(
        r"(?i)\b(?:profile_code|profile_explanation|estimation_basis|"
        r"estimation_explanation|precedent_document_id|task_id)\b|"
        r"\b(?:profil|profile)\s+(?:DEV|METIER|DBE|INFRA|INTEGRATION|SECURITY|"
        r"QA|DEVOPS|ARCH|PM)\b|\bestimation interne\b|"
        r"\bdecomposition (?:interne|des travaux)\b"
    )
    if internal_detail_pattern.search(draft):
        risk_flags.append("Des donnees d'estimation internes sont visibles dans l'offre.")

    currency_lines = [
        line.strip()
        for line in draft.splitlines()
        if re.search(
            r"(?i)(?:€|\$|\b(?:eur|euros?|usd|dollars?|dt|tnd|dinars?)\b)",
            line,
        )
    ]
    foreign_currency_lines = [
        line for line in currency_lines
        if re.search(r"(?i)(?:€|\$|\b(?:eur|euros?|usd|dollars?)\b)", line)
    ]
    if foreign_currency_lines:
        risk_flags.append("Une devise etrangere a ete ajoutee dans l'offre.")
    if (
        offer_structure is not None
        and offer_structure.get("resolved_offer_type") == "commercial"
        and (
            currency_lines
            or "offre financiere" in normalized
            or payment_in_draft
            or re.search(
                r"\b(?:prix|montant|budget|tarif|cout|devis|total ht|tva|remise|"
                r"honoraires|facturation|acompte)\b",
                normalized,
            )
        )
    ):
        risk_flags.append(
            "Une offre commerciale ne peut contenir aucun element financier."
        )
    unauthorized_amount_lines = [
        line for line in currency_lines
        if not re.match(r"(?i)^Montant total HT\s*:", line)
        and not (
            line.startswith("|")
            and "prix ht" not in _normalize(line)
            and re.search(r"(?i)\b(?:dt|tnd|dinars?)\b", line)
        )
    ]
    if unauthorized_amount_lines:
        risk_flags.append(
            "Des montants ont ete ajoutes hors de la section financiere controlee."
        )

    warnings = []
    blocking_warnings = []
    for name, passed in structure.items():
        if not passed:
            warning = f"Structure manquante : {name}."
            warnings.append(warning)
            blocking_warnings.append(warning)
    if missing_systems:
        warning = "Systemes de la demande absents : " + ", ".join(missing_systems) + "."
        warnings.append(warning)
        if not engineer_authorized:
            blocking_warnings.append(warning)
    if arithmetic_checked and not arithmetic_passed:
        warning = (
            f"Calcul financier incorrect : {arithmetic_displayed:.2f} DT affiche, "
            f"{arithmetic_expected:.2f} DT calcule."
        )
        warnings.append(warning)
        blocking_warnings.append(warning)
    warnings.extend(risk_flags)
    if engineer_authorized:
        blocking_warnings.extend(
            warning
            for warning in risk_flags
            if any(
                protected_risk in warning
                for protected_risk in (
                    "taux journalier interne",
                    "conditions de paiement",
                    "devise etrangere",
                    "montants ont ete ajoutes",
                    "aucun element financier",
                    "donnees d'estimation internes",
                )
            )
        )
    else:
        blocking_warnings.extend(risk_flags)

    format_validation = None
    if offer_structure is not None:
        format_validation = validate_offer_format_structure(
            offer_structure, demande.get("format_offre", "simple")
        )
        warnings.extend(format_validation["warnings"])
        if (
            offer_structure.get("resolved_offer_type") == "technical"
            and not format_validation["passed"]
        ):
            blocking_warnings.extend(format_validation["warnings"])

    if requirement_coverage is not None:
        missing_ids = requirement_coverage.get("missing_ids") or []
        unsupported_claims = requirement_coverage.get("unsupported_claims") or []
        if missing_ids:
            warning = (
                "Exigences non couvertes apres verification : "
                + ", ".join(missing_ids)
                + "."
            )
            warnings.append(warning)
            if not engineer_authorized:
                blocking_warnings.append(warning)
        if unsupported_claims:
            warning = (
                "Affirmations non appuyees detectees : "
                + "; ".join(unsupported_claims)
                + "."
            )
            warnings.append(warning)
            if not engineer_authorized:
                blocking_warnings.append(warning)
        decomposition_issues = requirement_coverage.get("decomposition_issues") or []
        estimation_issues = requirement_coverage.get("estimation_issues") or []
        if decomposition_issues:
            warning = (
                "Decomposition technique invalide : "
                + "; ".join(decomposition_issues)
                + "."
            )
            warnings.append(warning)
            if not engineer_authorized:
                blocking_warnings.append(warning)
        if estimation_issues:
            warning = "Estimation incomplete : " + "; ".join(estimation_issues) + "."
            warnings.append(warning)
            if not engineer_authorized:
                blocking_warnings.append(warning)

    checks = list(structure.values()) + [not missing_systems, not risk_flags]
    if format_validation is not None:
        checks.append(format_validation["passed"])
    if requirement_coverage is not None:
        checks.append(not requirement_coverage.get("missing_ids"))
        checks.append(not requirement_coverage.get("unsupported_claims"))
        checks.append(not requirement_coverage.get("decomposition_issues"))
        checks.append(not requirement_coverage.get("estimation_issues"))
    if arithmetic_checked:
        checks.append(arithmetic_passed)
    compliance_rate = sum(checks) / len(checks) if checks else 0.0
    return {
        "passed": not warnings,
        "compliance_rate": compliance_rate,
        "structure": structure,
        "systems_total": len(systems),
        "systems_preserved": len(systems) - len(missing_systems),
        "missing_systems": missing_systems,
        "arithmetic_checked": arithmetic_checked,
        "arithmetic_passed": arithmetic_passed if arithmetic_checked else None,
        "arithmetic_expected": arithmetic_expected,
        "arithmetic_displayed": arithmetic_displayed,
        "risk_flags": risk_flags,
        "format_validation": format_validation,
        "requirement_coverage": requirement_coverage,
        "warnings": warnings,
        "blocking_warnings": blocking_warnings,
    }
