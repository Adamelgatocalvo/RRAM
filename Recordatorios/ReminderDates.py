"""Interpreta fechas y horas dichas por voz ("en 10 minutos", "manana a las 9").

El LLM tambien intenta calcularlas, pero puede equivocarse con las cuentas o con
el dia de la semana. Este modulo lo hace de forma determinista a partir del texto
del usuario y de la hora actual.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta

_UNITS = {
    "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4,
    "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9,
}
_NUMBER_WORDS = {
    **_UNITS,
    "cero": 0, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14,
    "quince": 15, "dieciseis": 16, "diecisiete": 17, "dieciocho": 18,
    "diecinueve": 19, "veinte": 20, "veintiun": 21, "veintiuno": 21,
    "veintiuna": 21, "veintidos": 22, "veintitres": 23, "veinticuatro": 24,
    "veinticinco": 25, "veintiseis": 26, "veintisiete": 27, "veintiocho": 28,
    "veintinueve": 29, "treinta": 30, "cuarenta": 40, "cincuenta": 50,
    "sesenta": 60, "noventa": 90,
}
_WEEKDAYS = {
    "lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3,
    "viernes": 4, "sabado": 5, "domingo": 6,
}
_MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}
_PM_PERIODS = {"tarde", "noche", "pm"}
_AM_PERIODS = {"manana", "madrugada", "am"}


def normalize_spoken_text(text):
    """Minusculas, sin tildes, signos fuera y numeros escritos pasados a cifras."""
    plain = unicodedata.normalize("NFKD", str(text or ""))
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch)).lower()
    plain = re.sub(r"(\d)\.(\d{2})\b", r"\1:\2", plain)  # "9.30" -> "9:30"
    plain = re.sub(r"[^\w\s:]", " ", plain)
    plain = re.sub(r"\s+", " ", plain).strip()

    # "treinta y cinco" -> "35" antes de cambiar las palabras sueltas.
    plain = re.sub(
        r"\b(treinta|cuarenta|cincuenta) y (" + "|".join(_UNITS) + r")\b",
        lambda m: str(_NUMBER_WORDS[m.group(1)] + _UNITS[m.group(2)]),
        plain,
    )
    words = sorted(_NUMBER_WORDS, key=len, reverse=True)
    return re.sub(
        r"\b(" + "|".join(words) + r")\b",
        lambda m: str(_NUMBER_WORDS[m.group(1)]),
        plain,
    )


def _relative_delta(t):
    """"en 10 minutos", "dentro de 2 horas y media", "en media hora"."""
    prefix = r"\b(?:en|dentro de) "
    if re.search(prefix + r"(?:1 )?media hora\b", t):
        return timedelta(minutes=30)
    if re.search(prefix + r"(?:1 )?cuarto de hora\b", t):
        return timedelta(minutes=15)

    m = re.search(
        prefix + r"(\d+) (?:horas?|h)\b(?: y (media|cuarto|(\d+) (?:minutos?|min)))?", t
    )
    if m:
        extra = {"media": 30, "cuarto": 15}.get(m.group(2), 0)
        if m.group(3):
            extra = int(m.group(3))
        return timedelta(hours=int(m.group(1)), minutes=extra)

    m = re.search(prefix + r"(\d+) (?:minutos?|mins?)\b", t)
    if m:
        return timedelta(minutes=int(m.group(1)))
    return None


def _safe_date(year, month, day):
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _day(t, today):
    """Devuelve (fecha | None, contexto_tarde)."""
    pm_context = bool(re.search(r"\besta (?:tarde|noche)\b", t))

    m = re.search(r"\b(\d{1,2}) de (" + "|".join(_MONTHS) + r")(?: de (\d{4}))?\b", t)
    if m:
        day, month = int(m.group(1)), _MONTHS[m.group(2)]
        if m.group(3):
            return _safe_date(int(m.group(3)), month, day), pm_context
        target = _safe_date(today.year, month, day)
        if target and target < today:
            target = _safe_date(today.year + 1, month, day)
        return target, pm_context

    m = re.search(r"\b(?:el )?dia (\d{1,2})\b", t)
    if m:
        day = int(m.group(1))
        target = _safe_date(today.year, today.month, day)
        if target and target < today:
            year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
            target = _safe_date(year, month, day)
        return target, pm_context

    if re.search(r"\bpasado manana\b", t):
        return today + timedelta(days=2), pm_context
    # "manana" como dia, no "de la manana" / "por la manana".
    if re.search(r"(?<!la )\bmanana\b", t):
        return today + timedelta(days=1), pm_context

    m = re.search(r"\b(?:en|dentro de) (\d+) dias?\b", t)
    if m:
        return today + timedelta(days=int(m.group(1))), pm_context

    if re.search(r"\b(?:hoy|esta tarde|esta noche|esta manana)\b", t):
        return today, pm_context

    m = re.search(r"\b(" + "|".join(_WEEKDAYS) + r")\b", t)
    if m:
        ahead = (_WEEKDAYS[m.group(1)] - today.weekday()) % 7 or 7
        return today + timedelta(days=ahead), pm_context

    return None, pm_context


def _time(t, pm_context):
    """Devuelve ((hora, minuto) | None, es_ambigua)."""
    if re.search(r"\b(?:a|al) mediodia\b", t):
        return (12, 0), False

    m = re.search(
        r"\ba (?:las|la) (\d{1,2})(?:(?::|h| )(\d{2}))?"
        r"(?: (y media|y cuarto|menos cuarto|en punto|y (\d{1,2})))?"
        r"(?: (?:de la |por la )?(manana|tarde|noche|madrugada|am|pm))?\b",
        t,
    )
    if not m:
        return None, False

    hour = int(m.group(1))
    minute = int(m.group(2)) if m.group(2) else 0
    extra = m.group(3) or ""
    if extra == "y media":
        minute = 30
    elif extra == "y cuarto":
        minute = 15
    elif extra == "menos cuarto":
        hour, minute = hour - 1, 45
    elif m.group(4):
        minute = int(m.group(4))

    period = m.group(5)
    if (period in _PM_PERIODS or (period is None and pm_context)) and hour < 12:
        hour += 12
    elif period in _AM_PERIODS and hour == 12:
        hour = 0

    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None, False
    ambiguous = period is None and not pm_context and 1 <= hour <= 11
    return (hour, minute), ambiguous


def parse_natural_datetime(text, now):
    """Analiza el texto del usuario.

    Devuelve None si no hay ninguna fecha ni hora, o un dict con:
    - "moment": datetime exacto (expresiones relativas como "en 10 minutos"), o
    - "date": date | None, "time": (h, m) | None y "ambiguous": bool
      (hora sin "de la tarde" que podria ser de manana o de tarde).
    """
    t = normalize_spoken_text(text)
    if not t:
        return None

    delta = _relative_delta(t)
    if delta is not None:
        return {"moment": now + delta}

    target_date, pm_context = _day(t, now.date())
    time_value, ambiguous = _time(t, pm_context)
    if target_date is None and time_value is None:
        return None
    return {"date": target_date, "time": time_value, "ambiguous": ambiguous}


def first_future(now, target_date, time_value, ambiguous, allow_next_day):
    """Elige el primer instante futuro para una hora dicha sin dia o ambigua.

    "a las 5" a las 14:00 -> hoy 17:00. "a las 9" a las 22:00 -> manana 9:00.
    """
    hour, minute = time_value
    candidates = [datetime.combine(target_date, datetime.min.time()).replace(hour=hour, minute=minute)]
    if ambiguous:
        candidates.append(candidates[0].replace(hour=hour + 12))
    if allow_next_day:
        candidates.append(candidates[0] + timedelta(days=1))
    for candidate in candidates:
        if candidate > now:
            return candidate
    return candidates[0]
