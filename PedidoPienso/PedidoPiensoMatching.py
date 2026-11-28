import re
import unicodedata
from difflib import SequenceMatcher

try:
    from rapidfuzz import fuzz as _rapidfuzz
except ImportError:  # Fallback sin dependencias externas si rapidfuzz no esta instalado.
    _rapidfuzz = None


_SPANISH_NUMBERS = {
    "cero": "0",
    "uno": "1",
    "una": "1",
    "un": "1",
    "dos": "2",
    "tres": "3",
    "cuatro": "4",
    "cinco": "5",
    "seis": "6",
    "siete": "7",
    "ocho": "8",
    "nueve": "9",
    "diez": "10",
    "once": "11",
    "doce": "12",
    "trece": "13",
    "catorce": "14",
    "quince": "15",
    "dieciseis": "16",
    "diecisiete": "17",
    "dieciocho": "18",
    "diecinueve": "19",
    "veinte": "20",
}

_FARM_FILLER_WORDS = {"granja", "finca", "explotacion", "nave", "la", "el", "los", "las", "de"}
_PIENSO_FILLER_WORDS = {"pienso", "piensos", "alimento", "comida", "de", "para", "el", "la"}
_SILO_FILLER_WORDS = {"silo", "silos", "deposito", "tolva", "numero", "num", "n", "el", "la", "al", "en"}


def _strip_accents(text):
    normalized = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def _normalize_text(text):
    plain = _strip_accents(text).lower().strip()
    plain = re.sub(r"[^\w\s-]", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


def _replace_spanish_numbers(text):
    tokens = _normalize_text(text).split()
    converted = [_SPANISH_NUMBERS.get(tok, tok) for tok in tokens]
    return " ".join(converted)


def _remove_filler_words(text, fillers):
    tokens = _replace_spanish_numbers(text).split()
    kept = [tok for tok in tokens if tok not in fillers]
    return " ".join(kept) if kept else " ".join(tokens)


def _alnum_compact(text):
    return re.sub(r"[^a-z0-9]", "", _strip_accents(text).lower())


def _similarity_score(query, candidate):
    q = _normalize_text(query)
    c = _normalize_text(candidate)
    if not q or not c:
        return 0.0
    if q == c:
        return 100.0

    if _rapidfuzz is not None:
        return float(
            max(
                _rapidfuzz.WRatio(q, c),
                _rapidfuzz.token_set_ratio(q, c),
            )
        )

    seq_score = SequenceMatcher(None, q, c).ratio() * 100.0
    q_tokens = set(q.split())
    c_tokens = set(c.split())
    if q_tokens and c_tokens:
        overlap = len(q_tokens & c_tokens) / len(q_tokens)
        token_score = overlap * 95.0
    else:
        token_score = 0.0

    substring_score = 0.0
    if len(q) >= 3 and q in c:
        substring_score = 88.0

    return max(seq_score, token_score, substring_score)


def _extract_numeric_id(text):
    clean = _remove_filler_words(text, _FARM_FILLER_WORDS | _SILO_FILLER_WORDS)
    if re.fullmatch(r"\d+", clean):
        return str(int(clean))
    return None


def _looks_like_multiple_farms_query(raw_granja):
    text = _normalize_text(raw_granja)
    if not text:
        return False
    parts = [p.strip() for p in re.split(r"\s*(?:,|;|\by\b|\be\b)\s*", text) if p.strip()]
    if len(parts) < 2:
        return False
    # Evita falsos positivos como "san juan y pablo": solo marca si parece enumerar dos granjas.
    farm_hints = sum(
        1 for p in parts if "granja" in p or re.search(r"\b\d+\b", p)
    )
    return farm_hints >= 2


def _fetch_all_farms(brain_api):
    get_farms_fn = brain_api["get_farms"]
    try:
        result = get_farms_fn(vigente_only=False)
    except TypeError:
        result = get_farms_fn()
    return (result or {}).get("farms") or []


def match_farm(raw_granja, brain_api):
    """Resuelve una granja contra get_farms(vigente_only=False).

    Devuelve (farm_dict | None, error_msg | None).
    """
    if _looks_like_multiple_farms_query(raw_granja):
        return None, "Solo se puede hacer un pedido para una única granja."

    farms = _fetch_all_farms(brain_api)
    if not farms:
        return None, "No hay granjas disponibles en el sistema."

    query_clean = _remove_filler_words(raw_granja, _FARM_FILLER_WORDS)
    query_compact = _alnum_compact(query_clean)
    query_num = _extract_numeric_id(raw_granja)

    # 1. Coincidencia exacta por codigo oficial, numero o nombre completo.
    exact_matches = []
    for farm in farms:
        code = str(farm.get("Granja") or "").strip()
        name = str(farm.get("Nombre") or "").strip()
        if _alnum_compact(code) == query_compact and query_compact:
            exact_matches.append(farm)
            continue
        if query_num is not None and code.isdigit() and str(int(code)) == query_num:
            exact_matches.append(farm)
            continue
        if _normalize_text(name) == _normalize_text(query_clean) and query_clean:
            exact_matches.append(farm)

    if len(exact_matches) == 1:
        return exact_matches[0], None
    if len(exact_matches) > 1:
        opciones = ", ".join(
            f"{f.get('Granja')} ({f.get('Nombre')})" for f in exact_matches[:4]
        )
        return None, f"He encontrado varias granjas: {opciones}. ¿Cuál quieres?"

    # 2. Matching difuso sobre codigo + nombre (+ localidad).
    scored = []
    for farm in farms:
        code = str(farm.get("Granja") or "").strip()
        name = str(farm.get("Nombre") or "").strip()
        localidad = str(farm.get("Localidad") or "").strip()
        combined = f"{code} - {name}"
        score = max(
            _similarity_score(query_clean, name),
            _similarity_score(query_clean, combined),
            _similarity_score(raw_granja, combined),
            _similarity_score(query_clean, f"{name} {localidad}".strip()) * 0.95,
        )
        # Penaliza ligeramente granjas no vigentes solo si hay empate con una vigente.
        scored.append((score, farm))

    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_farm = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0

    if best_score < 60.0:
        return (
            None,
            f"No encuentro la granja '{raw_granja}'. Indica el código o nombre exacto.",
        )

    close_candidates = [
        farm for score, farm in scored[:4] if score >= 60.0 and (best_score - score) < 8.0
    ]
    # Si hay empate (p. ej. "Can" -> Can Rovira y Can Ferrer) preguntamos aunque la
    # puntuacion sea alta: la regla 7 obliga a pedir aclaracion con varios candidatos.
    if len(close_candidates) > 1 and (best_score < 92.0 or best_score - second_score < 3.0):
        opciones = ", ".join(
            f"{f.get('Granja')} ({f.get('Nombre')})" for f in close_candidates
        )
        return None, f"Hay varias granjas parecidas: {opciones}. ¿Cuál eliges?"

    if best_score - second_score < 8.0 and best_score < 92.0 and len(scored) > 1:
        opciones = ", ".join(
            f"{f.get('Granja')} ({f.get('Nombre')})" for _, f in scored[:3]
        )
        return None, f"No estoy seguro de la granja: {opciones}. ¿Cuál es?"

    return best_farm, None


def resolve_farm_lot(granja_code, raw_lote, brain_api):
    """Aplica la regla 4 de lotes activos (0 -> rechazar, 1 -> usar, >1 -> preguntar)."""
    result = brain_api["get_farm_lots"](granja_code) or {}
    lots = result.get("lots") or []
    active_lots = [lot for lot in lots if lot.get("Estado") is True]

    if not active_lots:
        return "", f"La granja {granja_code} no tiene ningún lote activo."

    if len(active_lots) == 1:
        only_code = str(active_lots[0].get("Lote") or "").strip()
        if raw_lote:
            raw_clean = _remove_filler_words(raw_lote, {"lote", "el", "la", "numero", "n"})
            if _alnum_compact(raw_clean) != _alnum_compact(only_code) and not (
                raw_clean.isdigit() and only_code.isdigit() and int(raw_clean) == int(only_code)
            ):
                return (
                    "",
                    f"El lote '{raw_lote}' no está activo en la granja {granja_code}. "
                    f"El único lote activo es {only_code}. ¿Lo usamos?",
                )
        return only_code, None

    # Varios lotes activos: no decidir por el usuario.
    available_codes = [str(l.get("Lote") or "").strip() for l in active_lots]
    if not raw_lote:
        return (
            "",
            f"La granja {granja_code} tiene varios lotes activos: {', '.join(available_codes)}. "
            "¿Cuál quieres usar?",
        )

    raw_clean = _remove_filler_words(raw_lote, {"lote", "el", "la", "numero", "n"})
    matches = []
    for code in available_codes:
        if _alnum_compact(raw_clean) == _alnum_compact(code):
            matches.append(code)
        elif raw_clean.isdigit() and code.isdigit() and int(raw_clean) == int(code):
            matches.append(code)

    if len(matches) == 1:
        return matches[0], None

    return (
        "",
        f"El lote '{raw_lote}' no coincide con los lotes activos ({', '.join(available_codes)}). "
        "¿Cuál quieres usar?",
    )


def match_pienso(raw_pienso, piensos_catalog):
    """Resuelve un pienso contra get_piensos(). Devuelve (pienso_code | None, error | None)."""
    if not piensos_catalog:
        return None, "No hay piensos disponibles en el catálogo."

    query_clean = _remove_filler_words(raw_pienso, _PIENSO_FILLER_WORDS)
    query_compact = _alnum_compact(query_clean)
    raw_compact = _alnum_compact(raw_pienso)

    # 1. Coincidencia exacta por codigo (ej: "CC-31", "cc 31", "cc31").
    for item in piensos_catalog:
        code = str(item.get("Pienso") or "").strip()
        code_compact = _alnum_compact(code)
        if code_compact and (code_compact == query_compact or code_compact == raw_compact):
            return code, None

    # 2. Matching difuso sobre "codigo - descripcion".
    scored = []
    for item in piensos_catalog:
        code = str(item.get("Pienso") or "").strip()
        desc = str(item.get("Descripcion") or "").strip()
        combined = f"{code} - {desc}" if desc else code
        score = max(
            _similarity_score(query_clean, code),
            _similarity_score(query_clean, desc),
            _similarity_score(query_clean, combined),
            _similarity_score(raw_pienso, combined),
        )
        # Bonus si coinciden numeros exactos (ej. "crecimiento 31" vs "CC-31").
        q_nums = set(re.findall(r"\d+", query_clean))
        c_nums = set(re.findall(r"\d+", combined))
        if q_nums and q_nums.issubset(c_nums):
            score = min(100.0, score + 10.0)
        scored.append((score, item))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    # El catalogo repite codigos (CL-01 y CL-03 aparecen en dos etapas): un codigo, un candidato.
    unique_scored, seen_codes = [], set()
    for score, item in scored:
        code = str(item.get("Pienso") or "").strip()
        if code not in seen_codes:
            seen_codes.add(code)
            unique_scored.append((score, item))
    scored = unique_scored
    best_score, best_item = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0

    if best_score < 58.0:
        return (
            None,
            f"No encuentro el pienso '{raw_pienso}'. Indica el código o nombre del pienso.",
        )

    close_candidates = [
        item for score, item in scored[:4] if score >= 58.0 and (best_score - score) < 7.0
    ]
    if len(close_candidates) > 1 and (best_score < 92.0 or best_score - second_score < 3.0):
        opciones = ", ".join(
            f"{p.get('Pienso')} ({p.get('Descripcion')})" for p in close_candidates
        )
        return None, f"Hay varios piensos posibles: {opciones}. ¿Cuál quieres?"

    if best_score - second_score < 7.0 and best_score < 92.0 and len(scored) > 1:
        opciones = ", ".join(
            f"{p.get('Pienso')} ({p.get('Descripcion')})" for _, p in scored[:3]
        )
        return None, f"Aclara el pienso: {opciones}."

    return str(best_item.get("Pienso") or "").strip(), None


def match_silo(raw_silo, granja_code, farm_silos):
    """Resuelve un silo contra get_farm_silos(granja). Devuelve (silo_str | None, error | None)."""
    if not farm_silos:
        return None, f"La granja {granja_code} no tiene silos disponibles."

    available = [str(s.get("Silo")).strip() for s in farm_silos if s.get("Silo") is not None]
    query_clean = _remove_filler_words(raw_silo, _SILO_FILLER_WORDS)
    query_compact = _alnum_compact(query_clean)
    query_num = _extract_numeric_id(raw_silo)

    for silo_code in available:
        if _alnum_compact(silo_code) == query_compact and query_compact:
            return silo_code, None
        if query_num is not None and silo_code.isdigit() and str(int(silo_code)) == query_num:
            return silo_code, None

    # Si no coincide exactamente, intentamos fuzzy por si los silos tienen nombre texto.
    scored = [(_similarity_score(query_clean, f"Silo {s}"), s) for s in available]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    if scored and scored[0][0] >= 85.0:
        return scored[0][1], None

    return (
        None,
        f"El silo '{raw_silo}' no pertenece a la granja {granja_code}. "
        f"Silos disponibles: {', '.join(available)}.",
    )


def resolve_pedido(pedido, brain_api):
    """Resuelve Granja, LoteGranja, Pienso y Silo a valores oficiales (Reglas 1, 3, 4 y 7).

    Devuelve (pedido_resuelto, lista_errores_o_aclaraciones).
    """
    resolved = dict(pedido)
    errors = []

    raw_granja = str(resolved.get("Granja") or "").strip()
    if not raw_granja:
        return resolved, []

    try:
        farm, farm_err = match_farm(raw_granja, brain_api)
    except Exception as exc:
        return resolved, [f"Error consultando granjas en Brain: {exc}"]

    if farm_err:
        return resolved, [farm_err]

    granja_code = str(farm.get("Granja") or "").strip()
    farm_name = str(farm.get("Nombre") or "").strip()
    resolved["Granja"] = granja_code

    # Regla 3: la granja debe estar vigente.
    if farm.get("Vigente") is not True:
        return resolved, [
            f"La granja {granja_code} ({farm_name}) no está vigente. Indica otra granja."
        ]

    # Regla 4: resolver lote activo.
    try:
        lote_code, lote_err = resolve_farm_lot(
            granja_code, str(resolved.get("LoteGranja") or "").strip(), brain_api
        )
    except Exception as exc:
        return resolved, [f"Error consultando lotes de la granja {granja_code}: {exc}"]

    if lote_code:
        resolved["LoteGranja"] = lote_code
    if lote_err:
        errors.append(lote_err)

    # Regla 7: resolver piensos y silos si ya hay lineas en el pedido.
    lineas = resolved.get("Lineas") or []
    if lineas:
        piensos_catalog = None
        farm_silos = None

        needs_pienso = any(str(l.get("Pienso") or "").strip() for l in lineas)
        needs_silo = any(
            str(lp.get("Silo") or "").strip()
            for l in lineas
            for lp in (l.get("LineasPienso") or [])
        )

        if needs_pienso:
            try:
                piensos_catalog = (brain_api["get_piensos"]() or {}).get("piensos") or []
            except Exception as exc:
                errors.append(f"Error consultando el catálogo de piensos: {exc}")
                return resolved, errors

        if needs_silo:
            try:
                farm_silos = (brain_api["get_farm_silos"](granja_code) or {}).get("silos") or []
            except Exception as exc:
                errors.append(f"Error consultando los silos de la granja {granja_code}: {exc}")
                return resolved, errors

        new_lineas = []
        for linea in lineas:
            new_linea = dict(linea)
            raw_pienso = str(new_linea.get("Pienso") or "").strip()
            if raw_pienso and piensos_catalog is not None:
                pienso_code, pienso_err = match_pienso(raw_pienso, piensos_catalog)
                if pienso_code:
                    new_linea["Pienso"] = pienso_code
                if pienso_err:
                    errors.append(pienso_err)

            new_silo_lines = []
            for lp in new_linea.get("LineasPienso") or []:
                new_lp = dict(lp)
                raw_silo = str(new_lp.get("Silo") or "").strip()
                if raw_silo and farm_silos is not None:
                    silo_code, silo_err = match_silo(raw_silo, granja_code, farm_silos)
                    if silo_code:
                        new_lp["Silo"] = silo_code
                    if silo_err:
                        errors.append(silo_err)
                new_silo_lines.append(new_lp)

            new_linea["LineasPienso"] = new_silo_lines
            new_lineas.append(new_linea)

        resolved["Lineas"] = new_lineas

    return resolved, errors
