"""Deterministic delivery-delay calculation from total effort."""


def calculate_delivery_days(jours_homme: float) -> int:
    if jours_homme <= 0:
        raise ValueError("jours_homme must be positive")
    if jours_homme <= 10:
        return 15
    if jours_homme <= 30:
        return 45
    return 90


def delivery_delay_label(jours_homme: float) -> str:
    days = calculate_delivery_days(jours_homme)
    unit = "jour calendaire" if days == 1 else "jours calendaires"
    return f"{days} {unit}"
