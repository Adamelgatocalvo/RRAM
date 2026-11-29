import copy
import math
import re
from datetime import datetime, timedelta

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

from PedidoPienso.PedidoPiensoMatching import match_farm, resolve_pedido

MIN_PEDIDO_KG = 5000.0
MAX_PEDIDO_KG = 27000.0
_MONTH_NAMES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
    "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)


def _fail(error_text, error_voice=None, normalized_pedido=None, farm_info=None):
    return {
        "valid": False,
        "error_text": error_text,
        "error_voice": error_voice or error_text,
        "normalized_pedido": normalized_pedido,
        "flat_lines": [],
        "total_kilos": 0.0,
        "farm_info": farm_info or {},
    }


def _parse_kilos_number(raw):
    """Convierte texto de kilos a float: '10000', '10.000', '10,000', '10 000 kg', '7,5'.

    En espanol el punto separa miles ("10.000"), asi que no lo leemos como decimal.
    Devuelve None si no es un numero.
    """
    text = str(raw).strip().lower()
    text = re.sub(r"\s*(kg|kgs|kilos?|kilogramos?)\.?$", "", text).strip()
    compact = text.replace(" ", "")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", compact):
        return float(re.sub(r"[.,]", "", compact))
    try:
        return float(compact.replace(",", "."))
    except ValueError:
        return None


def _parse_positive_kilos(raw_kilos):
    if isinstance(raw_kilos, bool) or raw_kilos is None:
        return None
    if isinstance(raw_kilos, (int, float)):
        value = float(raw_kilos)
    elif isinstance(raw_kilos, str):
        if not raw_kilos.strip():
            return None
        value = _parse_kilos_number(raw_kilos)
        if value is None:
            return None
    else:
        return None

    if not math.isfinite(value) or value <= 0:
        return None
    return value


def _normalize_silo_id(raw_silo):
    if raw_silo is None:
        return ""
    silo = str(raw_silo).strip()
    if silo.isdigit():
        return str(int(silo))
    return silo


def _format_kg(value):
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def _parse_and_normalize_lines(pedido):
    """Valida la estructura Lineas / LineasPienso (Regla 2) y normaliza tipos."""
    if not isinstance(pedido, dict):
        return None, None, _fail("El pedido no tiene un formato valido.")

    granja = str(pedido.get("Granja") or "").strip()
    if not granja:
        return None, None, _fail(
            "Falta indicar la granja del pedido.",
            "Indica la granja del pedido.",
        )

    raw_lineas = pedido.get("Lineas")
    if not isinstance(raw_lineas, list) or not raw_lineas:
        return None, None, _fail(
            "El pedido debe incluir al menos una linea de pienso.",
            "Indica el pienso, los kilos y el silo.",
        )

    normalized_lineas = []
    flat_lines = []

    for linea in raw_lineas:
        if not isinstance(linea, dict):
            return None, None, _fail("Formato invalido en una linea de pienso.")

        pienso = str(linea.get("Pienso") or "").strip()
        if not pienso:
            return None, None, _fail(
                "Falta indicar el codigo de pienso en una linea.",
                "Indica que pienso quieres pedir.",
            )

        sublineas = linea.get("LineasPienso")
        if not isinstance(sublineas, list) or not sublineas:
            return None, None, _fail(
                f"Falta indicar kilos y silo para el pienso {pienso}.",
                f"Indica kilos y silo para {pienso}.",
            )

        normalized_sublineas = []
        for sub in sublineas:
            if not isinstance(sub, dict):
                return None, None, _fail(
                    f"Formato invalido de kilos o silo en el pienso {pienso}."
                )

            kilos = _parse_positive_kilos(sub.get("Kilos"))
            if kilos is None:
                return None, None, _fail(
                    f"Los kilos de {pienso} deben ser un numero positivo.",
                    "Los kilos deben ser mayores que cero.",
                )

            silo = _normalize_silo_id(sub.get("Silo"))
            if not silo:
                return None, None, _fail(
                    f"Falta indicar el silo para los {_format_kg(kilos)} kg de {pienso}.",
                    f"Indica el silo para {pienso}.",
                )

            normalized_sublineas.append({"Kilos": kilos, "Silo": silo})
            flat_lines.append({"pienso": pienso, "kilos": kilos, "silo": silo})

        normalized_lineas.append(
            {"Pienso": pienso, "LineasPienso": normalized_sublineas}
        )

    normalized_pedido = {
        "Granja": granja,
        "FechaPedido": str(pedido.get("FechaPedido") or "").strip(),
        "LoteGranja": str(pedido.get("LoteGranja") or "").strip(),
        "Lineas": normalized_lineas,
        "Observaciones": str(pedido.get("Observaciones") or "").strip(),
    }
    return normalized_pedido, flat_lines, None


def _validate_total_kilos(flat_lines):
    """Valida la Regla 8: total entre 5000 y 27000 kg."""
    total_kilos = sum(line["kilos"] for line in flat_lines)
    if total_kilos < MIN_PEDIDO_KG:
        return total_kilos, (
            f"Total {_format_kg(total_kilos)} kg.\nMínimo 5000 kg.",
            f"El total son {_format_kg(total_kilos)} kilos y el mínimo es 5000.",
        )
    if total_kilos > MAX_PEDIDO_KG:
        return total_kilos, (
            f"Total {_format_kg(total_kilos)} kg.\nMáximo 27000 kg.",
            "El total supera el máximo de 27000 kilos por pedido.",
        )
    return total_kilos, None


def _validate_silos(granja, flat_lines, brain_api):
    """Valida la Regla 5: existencia de silos y suma por silo <= Capacidad."""
    silos_resp = brain_api["get_farm_silos"](granja)
    silos = silos_resp.get("silos") or []
    capacity_by_silo = {
        _normalize_silo_id(s.get("Silo")): float(s.get("Capacidad") or 0)
        for s in silos
        if _normalize_silo_id(s.get("Silo"))
    }

    if not capacity_by_silo:
        return (
            f"La granja {granja}\nno tiene silos.",
            "Esa granja no tiene silos disponibles.",
        )

    kilos_by_silo = {}
    for line in flat_lines:
        silo = line["silo"]
        kilos_by_silo[silo] = kilos_by_silo.get(silo, 0.0) + line["kilos"]

    for silo, total_silo_kg in kilos_by_silo.items():
        if silo not in capacity_by_silo:
            return (
                f"El silo {silo} no es\nde la granja {granja}.",
                f"El silo {silo} no existe en esa granja.",
            )
        capacidad = capacity_by_silo[silo]
        if total_silo_kg > capacidad:
            return (
                f"Silo {silo}: caben\n{_format_kg(capacidad)} kg y pides\n{_format_kg(total_silo_kg)} kg.",
                f"El silo {silo} supera su capacidad de {_format_kg(capacidad)} kilos.",
            )
    return None


def _validate_madres_program(granja, flat_lines, rows, piensos_by_code):
    """Valida la Regla 6 para circuito MADRES: cada (Pienso, Silo) permitido."""
    allowed_pairs = {
        (str(r.get("Pienso") or "").strip(), _normalize_silo_id(r.get("Silo")))
        for r in rows
        if r.get("Pienso") is not None and _normalize_silo_id(r.get("Silo"))
    }

    for line in flat_lines:
        pienso = line["pienso"]
        silo = line["silo"]
        pienso_info = piensos_by_code[pienso]
        if pienso_info.get("Etapa") is not None:
            return (
                f"{pienso} es de\nengorde. Granja\nde madres.",
                "Ese pienso no corresponde a una granja de madres.",
            )
        if (pienso, silo) not in allowed_pairs:
            return (
                f"{pienso} no va en\nel silo {silo}.",
                f"El pienso {pienso} no corresponde al silo {silo}.",
            )
    return None


def _compute_engorde_current_stage(stage_rows):
    """Etapa actual: la mas alta con Real > 0; si todas son 0, etapa 1."""
    stages_sorted = sorted(stage_rows.keys())
    for etapa in reversed(stages_sorted):
        if float(stage_rows[etapa].get("Real", 0)) > 0:
            return etapa, stages_sorted
    return (1 if 1 in stage_rows else stages_sorted[0]), stages_sorted


def _validate_engorde_program(granja, flat_lines, rows, piensos_by_code):
    """Valida la Regla 6 para circuito ENGORDE."""
    stage_rows = {}
    pienso_to_stage = {}

    for row in rows:
        if row.get("Etapa") is None:
            continue
        etapa = int(row["Etapa"])
        stage_rows[etapa] = row
        pienso_code = str(row.get("Pienso") or "").strip()
        if pienso_code:
            pienso_to_stage[pienso_code] = etapa

    if not stage_rows:
        return None, (
            f"La granja {granja}\nno tiene programa.",
            "La granja no tiene programa de engorde disponible.",
        )

    current_stage, stages_sorted = _compute_engorde_current_stage(stage_rows)
    last_stage = stages_sorted[-1]

    kilos_by_stage = {}
    for line in flat_lines:
        pienso = line["pienso"]
        pienso_info = piensos_by_code[pienso]

        if pienso_info.get("Etapa") is None:
            return None, (
                f"{pienso} es de\nmadres. Granja\nde engorde.",
                "Ese pienso no corresponde a una granja de engorde.",
            )

        if pienso not in pienso_to_stage:
            return None, (
                "Este pienso no\nestá disponible\nen la granja-\netapa actual.",
                "Este pienso no está disponible en la etapa actual.",
            )

        line_stage = pienso_to_stage[pienso]
        if line_stage < current_stage:
            return None, (
                "Este pienso no\nestá disponible\nen la granja-\netapa actual.",
                f"La granja ya va por la etapa {current_stage}.",
            )

        if pienso_info.get("Medicado") is True and (
            current_stage == last_stage or line_stage == last_stage
        ):
            return None, (
                f"Última etapa:\nno se permite\nmedicado ({pienso}).",
                "En la última etapa no se permite pienso medicado.",
            )

        kilos_by_stage[line_stage] = kilos_by_stage.get(line_stage, 0.0) + line["kilos"]

    max_requested_stage = max(kilos_by_stage.keys())

    for etapa in range(current_stage, max_requested_stage + 1):
        if etapa not in stage_rows:
            return None, (
                f"No existe la\netapa {etapa}.",
                "Etapa no disponible en el programa.",
            )

        row = stage_rows[etapa]
        prevista = float(row.get("Prevista", 0))
        real = float(row.get("Real", 0))
        desvio_inf = float(row.get("DesvioInf", 0))
        desvio = float(row.get("Desvio", 0))

        minimo = round(prevista * (100.0 - desvio_inf) / 100.0, 6)
        maximo = round(prevista * (100.0 + desvio) / 100.0, 6)

        pedidas_etapa = kilos_by_stage.get(etapa, 0.0)
        consumo_proyectado = real + pedidas_etapa

        if pedidas_etapa > 0 and consumo_proyectado > maximo:
            disponible = max(0.0, maximo - real)
            return None, (
                f"Etapa {etapa}: supera\nel máximo. Quedan\n{_format_kg(disponible)} kg.",
                f"La etapa {etapa} supera su máximo. Solo quedan {_format_kg(disponible)} kilos.",
            )

        if etapa < max_requested_stage and consumo_proyectado < minimo:
            faltan = minimo - consumo_proyectado
            return None, (
                f"Faltan {_format_kg(faltan)} kg\nen etapa {etapa} para\npasar a la {etapa + 1}.",
                f"Faltan {_format_kg(faltan)} kilos en la etapa {etapa} para pasar de etapa.",
            )

    current_row = stage_rows[current_stage]
    farm_info = {
        "program_type": "ENGORDE",
        "current_stage": current_stage,
        "last_stage": last_stage,
        "main_pienso": current_row.get("Pienso"),
        "pending_kg": float(current_row.get("Prevista", 0))
        - float(current_row.get("Real", 0)),
    }
    return farm_info, None


def _clean_kg(value):
    value = round(float(value), 3)
    return int(value) if value.is_integer() else value


def _split_sizes(total):
    """Kilos de cada pedido: todos entre 5000 y 27000, redondeados a 1000 si se puede."""
    count = math.ceil(total / MAX_PEDIDO_KG)
    base = min(MAX_PEDIDO_KG, math.ceil(total / count / 1000.0) * 1000.0)
    sizes = [base] * (count - 1) + [round(total - base * (count - 1), 3)]
    if all(MIN_PEDIDO_KG <= size <= MAX_PEDIDO_KG for size in sizes):
        return sizes
    even = round(total / count, 3)
    return [even] * (count - 1) + [round(total - even * (count - 1), 3)]


def _fill_parts_in_order(flat_lines, sizes):
    """Llena los pedidos uno detras de otro; una linea puede repartirse entre dos."""
    parts = [[] for _ in sizes]
    index, room = 0, sizes[0]
    for line in flat_lines:
        left = line["kilos"]
        while left > 0.0005:
            last = index == len(sizes) - 1
            take = left if last else min(left, room)
            parts[index].append({"pienso": line["pienso"], "silo": line["silo"], "kilos": round(take, 3)})
            left = round(left - take, 3)
            room = round(room - take, 3)
            if room <= 0.0005 and not last:
                index += 1
                room = sizes[index]
    return parts


def _fill_parts_proportional(flat_lines, sizes):
    """Cada pedido lleva la misma parte de cada linea (mismo reparto entre etapas)."""
    total = sum(sizes)
    parts = [[] for _ in sizes]
    for line in flat_lines:
        left = line["kilos"]
        for index, size in enumerate(sizes):
            if index == len(sizes) - 1:
                take = left
            else:
                take = min(left, float(round(line["kilos"] * size / total)))
            left = round(left - take, 3)
            if take > 0:
                parts[index].append({"pienso": line["pienso"], "silo": line["silo"], "kilos": round(take, 3)})
    return parts


def _part_to_pedido(base_pedido, lines):
    """Convierte lineas planas en un pedido con Lineas / LineasPienso."""
    lineas, by_pienso = [], {}
    for line in lines:
        entry = by_pienso.get(line["pienso"])
        if entry is None:
            entry = {"Pienso": line["pienso"], "LineasPienso": []}
            by_pienso[line["pienso"]] = entry
            lineas.append(entry)
        for sub in entry["LineasPienso"]:
            if sub["Silo"] == line["silo"]:
                sub["Kilos"] = _clean_kg(sub["Kilos"] + line["kilos"])
                break
        else:
            entry["LineasPienso"].append({"Kilos": _clean_kg(line["kilos"]), "Silo": line["silo"]})
    part = copy.deepcopy(base_pedido)
    part["Lineas"] = lineas
    return part


def _split_pedido(normalized_pedido, flat_lines, brain_api):
    """Regla opcional 2: divide una peticion de mas de 27000 kg en varios pedidos.

    Cada pedido generado se valida por separado con todas las reglas obligatorias
    (minimo y maximo de kilos, silos, programa). Devuelve None si no se puede.
    """
    sizes = _split_sizes(sum(line["kilos"] for line in flat_lines))
    for fill in (_fill_parts_in_order, _fill_parts_proportional):
        parts = [_part_to_pedido(normalized_pedido, lines) for lines in fill(flat_lines, sizes)]
        if all(
            validate_pedido_business_rules(part, brain_api, allow_split=False)["valid"]
            for part in parts
        ):
            return parts
    return None


def validate_pedido_business_rules(pedido, brain_api, allow_split=True):
    """Ejecuta las validaciones de negocio del Bloque 3 sobre un pedido.

    Si el total pasa de 27000 kg y allow_split es True, el resto de reglas se
    comprueban sobre el total (silos y etapas reciben todos los kilos) y el
    resultado incluye "parts": los pedidos en que se divide.
    """
    normalized_pedido, flat_lines, err = _parse_and_normalize_lines(pedido)
    if err is not None:
        return err

    granja = normalized_pedido["Granja"]

    total_kilos, err_total = _validate_total_kilos(flat_lines)
    split_needed = allow_split and err_total is not None and total_kilos > MAX_PEDIDO_KG
    if err_total is not None and not split_needed:
        return _fail(err_total[0], err_total[1], normalized_pedido=normalized_pedido)

    try:
        err_silos = _validate_silos(granja, flat_lines, brain_api)
    except Exception:
        return _fail(
            "No pude consultar\nlos silos.",
            "No pude consultar los silos de esa granja.",
            normalized_pedido=normalized_pedido,
        )
    if err_silos is not None:
        return _fail(err_silos[0], err_silos[1], normalized_pedido=normalized_pedido)

    try:
        program_resp = brain_api["get_farm_program"](granja)
        piensos_resp = brain_api["get_piensos"]()
    except Exception:
        return _fail(
            "No pude consultar\nel programa.",
            "No pude consultar el programa de la granja.",
            normalized_pedido=normalized_pedido,
        )

    program = program_resp.get("program") or {}
    program_type = str(program.get("program_type") or "").strip().upper()
    rows = program.get("rows") or []

    piensos_list = piensos_resp.get("piensos") or []
    piensos_by_code = {
        str(p.get("Pienso") or "").strip(): p
        for p in piensos_list
        if p.get("Pienso") is not None
    }

    for line in flat_lines:
        if line["pienso"] not in piensos_by_code:
            return _fail(
                f"El pienso\n{line['pienso']} no existe.",
                f"El pienso {line['pienso']} no existe.",
                normalized_pedido=normalized_pedido,
            )

    if program_type == "MADRES":
        err_madres = _validate_madres_program(granja, flat_lines, rows, piensos_by_code)
        if err_madres is not None:
            return _fail(
                err_madres[0], err_madres[1], normalized_pedido=normalized_pedido
            )
        farm_info = {"program_type": "MADRES"}
    elif program_type == "ENGORDE":
        farm_info, err_engorde = _validate_engorde_program(
            granja, flat_lines, rows, piensos_by_code
        )
        if err_engorde is not None:
            return _fail(
                err_engorde[0], err_engorde[1], normalized_pedido=normalized_pedido
            )
    else:
        return _fail(
            "Programa de la\ngranja desconocido.",
            "No se pudo determinar el tipo de programa de la granja.",
            normalized_pedido=normalized_pedido,
        )

    result = {
        "valid": True,
        "error_text": "",
        "error_voice": "",
        "normalized_pedido": normalized_pedido,
        "flat_lines": flat_lines,
        "total_kilos": total_kilos,
        "farm_info": farm_info,
        "parts": [],
    }
    if split_needed:
        parts = _split_pedido(normalized_pedido, flat_lines, brain_api)
        if not parts:
            return _fail(
                f"Total {_format_kg(total_kilos)} kg.\nNo puedo dividir\nen pedidos de\n5000 a 27000 kg.",
                "Pasa de 27000 kilos y no puedo dividirlo en pedidos válidos. Reduce la cantidad.",
                normalized_pedido=normalized_pedido,
            )
        result["parts"] = parts
    return result


class PedidoPiensoAgent:
    AGENT_NAME = "PedidoPienso"
    EXIT_STATES = {"PP_EXIT"}
    INFO_STATES = {
        "PP_INFO_FARMS",
        "PP_INFO_SILOS",
        "PP_INFO_PROGRAM",
        "PP_INFO_PEDIDO",
    }
    VALID_STATES = {
        "PP_WAITING_REQUEST",
        "PP_CAPTURE",
        "PP_CONFIRM",
        "PP_CREATE",
        "PP_INFO_FARMS",
        "PP_INFO_SILOS",
        "PP_INFO_PROGRAM",
        "PP_INFO_PEDIDO",
        "PP_EXIT",
    }

    _AUX_PARMS_KEYS = (
        "AuxData",
        "FarmInfo",
        "MatchedFarm",
        "PendingOptions",
        "LastCreatedPedidoId",
    )
    _CONFIRM_WORDS = {
        "si",
        "sí",
        "confirmo",
        "confirmar",
        "confirmado",
        "vale",
        "ok",
        "adelante",
        "perfecto",
        "correcto",
        "de acuerdo",
        "claro",
        "acepto",
        "hazlo",
        "crealo",
        "créalo",
    }
    _REJECT_WORDS = {
        "no",
        "espera",
        "cancela",
        "cancelar",
        "cambiar",
        "modifica",
        "modificar",
        "corregir",
        "mal",
    }
    _EXIT_EXACT = {
        "salir",
        "sal",
        "exit",
        "adios",
        "adiós",
        "terminar",
        "acabar",
        "abandonar",
        "cerrar",
        "volver",
        "cancelar todo",
        "cancelar",
        "cancela",
        "cancelar pedido",
        "cancelar el pedido",
        "cancela el pedido",
        "dejalo",
        "déjalo",
        "olvidalo",
        "olvídalo",
        "salir del agente",
        "salir de pedidos",
        "quiero salir",
    }

    # Frases que empiezan asi tambien son salida aunque el LLM no ponga PP_EXIT.
    _EXIT_PREFIXES = (
        "salir",
        "quiero salir",
        "sal del",
        "cancela el pedido",
        "cancelar el pedido",
        "cancela todo",
        "cancelar todo",
        "olvidalo",
        "olvídalo",
        # "dejalo"/"déjalo" solo como frase exacta (_EXIT_EXACT): "déjalo así" en el
        # resumen significa mantener el pedido, no salir.
    )

    def __init__(self, payload, brain_api, logger=None):
        self.payload = payload or {}
        self.brain_api = brain_api
        self.logger = logger

        self.userMessageText = (self.payload.get("user_text") or "").strip()
        self.prevState = self.load_previous_state()
        self.chatGPTResponse = copy.deepcopy(self.prevState)
        self.delete_conversation_requested = False
        self._multiple_farms_error = ""
        # Texto de voz del ultimo error de validatePedido (la lista solo lleva el de pantalla).
        self._last_validation_voice = ""
        # Pedidos en que se divide una peticion de mas de 27000 kg (vacio si cabe en uno).
        self._split_parts = []

    def run(self):
        raise NotImplementedError("app.py debe orquestar el flujo del agente.")

    def end_conversation(self):
        """Solicita a Brain que elimine el contexto al terminar esta respuesta."""
        self.delete_conversation_requested = True

    def build_default_pedido(self):
        return {
            "Granja": "",
            "FechaPedido": "",
            "LoteGranja": "",
            "Lineas": [],
            "Observaciones": "",
        }

    def build_default_state(self):
        return {
            "ModelName": self.AGENT_NAME,
            "ModelParms": {
                "Pedido": [],
                "Estado": "PP_WAITING_REQUEST",
                "Validado": "No",
            },
            "Message_text": "Hola. ¿Qué pedido de pienso quieres?",
            "Message_voice": "Hola. ¿Qué pedido de pienso quieres?",
        }

    def load_previous_state(self):
        previous_state = self.payload.get("previous_state")
        if not isinstance(previous_state, dict):
            return self.build_default_state()

        if str(previous_state.get("ModelName") or "").strip() != self.AGENT_NAME:
            return self.build_default_state()

        return previous_state

    def set_llm_response(self, llm_response):
        self.chatGPTResponse = llm_response

    # ------------------------------------------------------------------
    # Normalizacion y recuperacion de prevState (Fases 2 y 3)
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_str(value):
        if value is None:
            return ""
        return str(value).strip()

    @staticmethod
    def _normalize_text_token(text):
        cleaned = re.sub(r"[^\w\sáéíóúüñ]", " ", (text or "").lower()).strip()
        return re.sub(r"\s+", " ", cleaned)

    def _is_explicit_exit_text(self):
        norm = self._normalize_text_token(self.userMessageText)
        if norm in self._EXIT_EXACT:
            return True
        # Por palabras completas: "salir ya" si, "salirse" o "dejalo asi" no.
        return any(norm == p or norm.startswith(p + " ") for p in self._EXIT_PREFIXES)

    def _is_explicit_confirm_text(self):
        norm = self._normalize_text_token(self.userMessageText)
        if not norm:
            return False
        if norm in self._CONFIRM_WORDS:
            return True
        if any(neg in norm.split() for neg in ("no", "espera", "cambiar", "cancela")):
            return False
        return norm.startswith(("si ", "sí ", "confirmo", "vale ", "adelante"))

    def _is_explicit_reject_text(self):
        norm = self._normalize_text_token(self.userMessageText)
        if not norm:
            return False
        first_word = norm.split()[0]
        return norm in self._REJECT_WORDS or first_word in {"no", "espera"}

    @staticmethod
    def _normalize_kilos_value(raw_kilos):
        if raw_kilos is None or raw_kilos == "":
            return ""
        if isinstance(raw_kilos, (int, float)) and not isinstance(raw_kilos, bool):
            return int(raw_kilos) if float(raw_kilos).is_integer() else float(raw_kilos)
        parsed = _parse_kilos_number(raw_kilos)
        if parsed is not None:
            return int(parsed) if parsed.is_integer() else parsed
        text = str(raw_kilos).strip().replace(",", ".")
        match = re.search(r"-?\d+(?:\.\d+)?", text)
        if not match:
            return text
        num = float(match.group(0))
        return int(num) if num.is_integer() else num

    @staticmethod
    def _normalize_fecha(raw_fecha):
        text = str(raw_fecha or "").strip()
        if not text:
            return ""
        digits = re.sub(r"\D", "", text)
        if len(digits) == 8:
            return digits
        return text

    def _normalize_pedido(self, raw_pedido):
        base = self.build_default_pedido()
        if not isinstance(raw_pedido, dict):
            return base

        base["Granja"] = self._clean_str(raw_pedido.get("Granja"))
        base["FechaPedido"] = self._normalize_fecha(raw_pedido.get("FechaPedido"))
        base["LoteGranja"] = self._clean_str(raw_pedido.get("LoteGranja"))
        base["Observaciones"] = self._clean_str(raw_pedido.get("Observaciones"))

        normalized_lines = []
        raw_lines = raw_pedido.get("Lineas")
        if isinstance(raw_lines, list):
            for linea in raw_lines:
                if not isinstance(linea, dict):
                    continue
                pienso = self._clean_str(linea.get("Pienso"))
                raw_silo_lines = linea.get("LineasPienso")
                silo_lines = []
                if isinstance(raw_silo_lines, list):
                    for lp in raw_silo_lines:
                        if not isinstance(lp, dict):
                            continue
                        kilos = self._normalize_kilos_value(lp.get("Kilos"))
                        silo = self._clean_str(lp.get("Silo"))
                        if kilos != "" or silo:
                            silo_lines.append({"Kilos": kilos, "Silo": silo})
                if pienso or silo_lines:
                    normalized_lines.append(
                        {"Pienso": pienso, "LineasPienso": silo_lines}
                    )
        base["Lineas"] = normalized_lines
        return base

    def _merge_same_farm_pedidos(self, raw_pedidos):
        merged, seen = None, set()
        for raw in raw_pedidos:
            pedido = self._normalize_pedido(raw)
            snapshot = self._canonical_pedido_snapshot(pedido)
            if snapshot in seen:
                continue  # El mismo pedido repetido no suma kilos.
            seen.add(snapshot)
            if merged is None:
                merged = pedido
                continue
            for key in ("Granja", "FechaPedido", "LoteGranja", "Observaciones"):
                if not merged[key]:
                    merged[key] = pedido[key]
            merged["Lineas"].extend(pedido["Lineas"])
        return merged or self.build_default_pedido()

    def _has_pedido_data(self, pedido):
        if not isinstance(pedido, dict):
            return False
        return bool(
            pedido.get("Granja")
            or pedido.get("LoteGranja")
            or pedido.get("FechaPedido")
            or pedido.get("Lineas")
            or pedido.get("Observaciones")
        )

    def _merge_with_previous_pedido(self, current_pedido, prev_pedido):
        """Conserva campos capturados previamente si el LLM los omite en un turno parcial."""
        if not prev_pedido or not self._has_pedido_data(prev_pedido):
            return current_pedido
        if not self._has_pedido_data(current_pedido):
            return copy.deepcopy(prev_pedido)

        merged = copy.deepcopy(current_pedido)
        granja_changed = bool(
            merged["Granja"]
            and prev_pedido.get("Granja")
            and merged["Granja"].lower() != prev_pedido["Granja"].lower()
        )

        if not merged["Granja"]:
            merged["Granja"] = prev_pedido.get("Granja", "")
        if not merged["FechaPedido"]:
            merged["FechaPedido"] = prev_pedido.get("FechaPedido", "")
        if not merged["LoteGranja"] and not granja_changed:
            merged["LoteGranja"] = prev_pedido.get("LoteGranja", "")
        if not merged["Observaciones"]:
            merged["Observaciones"] = prev_pedido.get("Observaciones", "")
        if not merged["Lineas"] and not granja_changed:
            merged["Lineas"] = copy.deepcopy(prev_pedido.get("Lineas", []))

        return merged

    def _canonical_pedido_snapshot(self, pedido):
        norm = self._normalize_pedido(pedido)
        lines_snap = []
        for linea in norm["Lineas"]:
            silos_snap = [
                (str(lp.get("Kilos", "")), str(lp.get("Silo", "")))
                for lp in linea.get("LineasPienso", [])
            ]
            lines_snap.append((linea.get("Pienso", ""), tuple(silos_snap)))
        return (
            norm["Granja"],
            norm["FechaPedido"],
            norm["LoteGranja"],
            tuple(lines_snap),
            norm["Observaciones"],
        )

    def _is_pedido_structurally_complete(self, pedido):
        if not pedido.get("Granja"):
            return False
        lineas = pedido.get("Lineas") or []
        if not lineas:
            return False
        for linea in lineas:
            if not linea.get("Pienso"):
                return False
            silo_lines = linea.get("LineasPienso") or []
            if not silo_lines:
                return False
            for lp in silo_lines:
                if lp.get("Kilos") == "" or lp.get("Kilos") is None or not lp.get("Silo"):
                    return False
        return True

    @staticmethod
    def _now_spain():
        if ZoneInfo is not None:
            try:
                return datetime.now(ZoneInfo("Europe/Madrid")).replace(tzinfo=None)
            except Exception:
                pass
        return datetime.now()

    @classmethod
    def _compute_delivery_date(cls, raw_fecha="", now=None):
        """Calcula FechaPedido (YYYYMMDD) con corte a las 13:00 y excepcion de viernes/fin de semana."""
        ref = now or cls._now_spain()
        after_cutoff = ref.hour >= 13
        clean = cls._normalize_fecha(raw_fecha)

        if re.fullmatch(r"\d{8}", clean):
            try:
                target = datetime.strptime(clean, "%Y%m%d")
                # Una fecha de hoy o ya pasada no sirve: se usa la entrega calculada.
                if target.date() > ref.date():
                    if target.weekday() >= 5:
                        days_to_monday = 7 - target.weekday()
                        target = target + timedelta(days=days_to_monday + (1 if after_cutoff else 0))
                    return target.strftime("%Y%m%d")
            except ValueError:
                pass

        if ref.weekday() == 4:  # Viernes
            target = ref + timedelta(days=4 if after_cutoff else 3)
        else:
            target = ref + timedelta(days=2 if after_cutoff else 1)
            while target.weekday() >= 5:
                target = target + timedelta(days=1)
        return target.strftime("%Y%m%d")

    def _get_farm_stage_hint(self, granja_code, screen=False):
        """Mensaje informativo opcional (etapa actual, pienso y pendiente) para ENGORDE.

        screen=True lo devuelve en lineas cortas para la pantalla del reloj.
        """
        get_program = self.brain_api.get("get_farm_program") if isinstance(self.brain_api, dict) else None
        if not callable(get_program) or not granja_code:
            return ""
        try:
            prog_resp = get_program(granja_code) or {}
        except Exception:
            return ""
        prog = prog_resp.get("program") if isinstance(prog_resp.get("program"), dict) else prog_resp
        if str(prog.get("program_type") or "").upper() != "ENGORDE":
            return ""
        rows = prog.get("rows") or []
        if not rows:
            return ""

        positive_rows = [r for r in rows if (r.get("Real") or 0) > 0]
        if positive_rows:
            current_row = max(positive_rows, key=lambda r: int(r.get("Etapa") or 0))
        else:
            current_row = min(rows, key=lambda r: int(r.get("Etapa") or 999))

        etapa = current_row.get("Etapa")
        pienso = current_row.get("Pienso") or ""
        prevista = float(current_row.get("Prevista") or 0)
        real = float(current_row.get("Real") or 0)
        pendiente = max(0, int(round(prevista - real)))
        if screen:
            return f"Etapa {etapa}: {pienso}\nFaltan {pendiente} kg\n"
        return f"Etapa {etapa}, pienso {pienso}, pendiente {pendiente} kg. "

    def _missing_field_prompt(self, pedido):
        if not pedido.get("Granja"):
            return (
                "¿Para qué granja es el pedido?",
                "¿Para qué granja es el pedido?",
            )
        if not pedido.get("Lineas"):
            screen_hint = self._get_farm_stage_hint(pedido["Granja"], screen=True)
            voice_hint = self._get_farm_stage_hint(pedido["Granja"])
            return (
                f"Granja {pedido['Granja']}\n{screen_hint}¿Pienso, kilos\ny silo?",
                f"Granja {pedido['Granja']}. {voice_hint}¿Qué pienso y cuántos kilos?",
            )
        for idx, linea in enumerate(pedido["Lineas"], start=1):
            if not linea.get("Pienso"):
                return (
                    f"¿Qué pienso va\nen la línea {idx}?",
                    "¿Qué pienso quieres pedir?",
                )
            silo_lines = linea.get("LineasPienso") or []
            if not silo_lines:
                return (
                    f"¿Kilos y silo\npara {linea['Pienso']}?",
                    f"Indica kilos y silo para {linea['Pienso']}.",
                )
            for lp in silo_lines:
                if lp.get("Kilos") == "" or lp.get("Kilos") is None:
                    return (
                        f"¿Cuántos kilos de\n{linea['Pienso']} en silo {lp.get('Silo') or '?'}?",
                        f"¿Cuántos kilos de {linea['Pienso']}?",
                    )
                if not lp.get("Silo"):
                    return (
                        f"¿En qué silo van\n{lp['Kilos']} kg de {linea['Pienso']}?",
                        f"¿En qué silo pongo {linea['Pienso']}?",
                    )
        if not pedido.get("LoteGranja"):
            return (
                "¿Qué lote usamos?",
                "¿Qué lote quieres usar?",
            )
        return (
            "Faltan datos del pedido.",
            "Faltan datos del pedido.",
        )

    def _format_pedido_summary(self, pedido):
        # Pantalla del reloj: 16 letras por linea, un dato por linea.
        text_lines = [f"Granja {pedido['Granja']}"]
        if pedido.get("LoteGranja"):
            text_lines.append(f"Lote {pedido['LoteGranja']}")
        voice_parts = []
        total_kg = 0.0
        for linea in pedido.get("Lineas", []):
            pienso = linea.get("Pienso", "")
            text_lines.append(pienso)
            for lp in linea.get("LineasPienso", []):
                kg = lp.get("Kilos", 0)
                silo = lp.get("Silo", "")
                try:
                    total_kg += float(kg)
                except (TypeError, ValueError):
                    pass
                text_lines.append(f"Silo {silo}: {kg} kg")
                voice_parts.append(f"{kg} kilos de {pienso} en el silo {silo}")

        total_display = int(total_kg) if total_kg.is_integer() else total_kg
        text_lines.append(f"Total {total_display} kg")
        # Regla opcional 2: mas de 27000 kg se reparte en varios pedidos.
        parts = self._get_split_parts(pedido)
        part_totals = [_format_kg(self._pedido_total_kg(part)) for part in parts]
        if parts:
            text_lines.append(f"En {len(parts)} pedidos:")
            text_lines.extend(f"{i}) {kg} kg" for i, kg in enumerate(part_totals, start=1))
        fecha = self._normalize_fecha(pedido.get("FechaPedido"))
        fecha_short = f"{fecha[6:8]}/{fecha[4:6]}" if len(fecha) == 8 else fecha
        if fecha_short:
            text_lines.append(f"Entrega {fecha_short}")
        if pedido.get("Observaciones"):
            text_lines.append(f"Obs: {pedido['Observaciones']}")
        text = "\n".join(text_lines) + "\n¿Confirmo?"

        # Voz: con muchas lineas solo el total, el detalle se lee en pantalla.
        voice = f"{total_display} kilos para la granja {pedido['Granja']}"
        if len(voice_parts) <= 2:
            voice += ": " + " y ".join(voice_parts)
        if parts:
            voice += (
                f". Como pasa de 27000, van {len(parts)} pedidos de "
                + ", ".join(part_totals[:-1])
                + f" y {part_totals[-1]} kilos"
            )
        if len(fecha) == 8 and fecha.isdigit() and 1 <= int(fecha[4:6]) <= 12:
            voice += f", entrega el {int(fecha[6:8])} de {_MONTH_NAMES[int(fecha[4:6]) - 1]}"
        voice += ". ¿Confirmo?"
        return text, voice

    def _normalize_response_envelope(self):
        raw = self.chatGPTResponse if isinstance(self.chatGPTResponse, dict) else {}
        prev_parms = (
            self.prevState.get("ModelParms")
            if isinstance(self.prevState.get("ModelParms"), dict)
            else {}
        )
        raw_parms = raw.get("ModelParms") if isinstance(raw.get("ModelParms"), dict) else {}

        estado = self._clean_str(raw_parms.get("Estado"))
        if estado not in self.VALID_STATES:
            estado = (
                self._clean_str(prev_parms.get("Estado"))
                or "PP_WAITING_REQUEST"
            )
            if estado not in self.VALID_STATES:
                estado = "PP_WAITING_REQUEST"

        raw_pedidos = raw_parms.get("Pedido")
        self._multiple_farms_error = ""
        if isinstance(raw_pedidos, list) and len(raw_pedidos) > 1:
            distinct_farms = {
                self._clean_str(p.get("Granja")).lower()
                for p in raw_pedidos
                if isinstance(p, dict) and self._clean_str(p.get("Granja"))
            }
            if len(distinct_farms) > 1:
                self._multiple_farms_error = (
                    "Solo una granja\npor pedido.\n¿Cuál quieres?"
                )
            else:
                # Misma granja en varios pedidos (el LLM lo ha dividido por su cuenta):
                # se juntan en uno y el codigo decide como dividirlo. Asi no se pierde ninguno.
                raw_pedidos = [self._merge_same_farm_pedidos(raw_pedidos)]

        current_pedido = (
            self._normalize_pedido(raw_pedidos[0])
            if isinstance(raw_pedidos, list) and raw_pedidos
            else self.build_default_pedido()
        )
        prev_pedidos = prev_parms.get("Pedido")
        prev_pedido = (
            self._normalize_pedido(prev_pedidos[0])
            if isinstance(prev_pedidos, list) and prev_pedidos
            else None
        )

        # Recupera el pedido previo si el usuario no ha pedido salir ni reiniciar.
        if estado not in self.EXIT_STATES and estado != "PP_WAITING_REQUEST":
            current_pedido = self._merge_with_previous_pedido(current_pedido, prev_pedido)
        elif estado == "PP_WAITING_REQUEST" and prev_pedido and self._has_pedido_data(prev_pedido):
            # Si venimos de una captura previa y el usuario no ha salido, mantenemos el contexto.
            if not self._has_pedido_data(current_pedido) and prev_parms.get("Estado") in {
                "PP_CAPTURE",
                "PP_CONFIRM",
            }:
                current_pedido = copy.deepcopy(prev_pedido)
                estado = "PP_CAPTURE"

        normalized_parms = {
            "Pedido": [current_pedido] if self._has_pedido_data(current_pedido) else [],
            "Estado": estado,
            "Validado": "No",  # El codigo decide siempre la validacion.
        }

        # Conserva metadatos auxiliares de prevState (Personas 2, 3 o control interno).
        for aux_key in self._AUX_PARMS_KEYS:
            if aux_key in raw_parms and raw_parms[aux_key] is not None:
                normalized_parms[aux_key] = copy.deepcopy(raw_parms[aux_key])
            elif aux_key in prev_parms and prev_parms[aux_key] is not None:
                normalized_parms[aux_key] = copy.deepcopy(prev_parms[aux_key])

        self.chatGPTResponse = {
            "ModelName": self.AGENT_NAME,
            "ModelParms": normalized_parms,
            "Message_text": self._clean_str(raw.get("Message_text")),
            "Message_voice": self._clean_str(raw.get("Message_voice")),
        }
        return prev_parms, prev_pedido

    # ------------------------------------------------------------------
    # Integracion con Persona 2 (matching) y Persona 3 (reglas negocio)
    # ------------------------------------------------------------------

    def _run_resolve_pedido(self, pedido):
        """Llama a resolvePedido() de Persona 2 si esta implementado."""
        result = self.resolvePedido(copy.deepcopy(pedido))
        if isinstance(result, tuple) and len(result) == 2:
            resolved, errors = result
            return self._normalize_pedido(resolved), self._normalize_errors(errors)
        if isinstance(result, dict) and "pedido" in result:
            return (
                self._normalize_pedido(result["pedido"]),
                self._normalize_errors(result.get("errors")),
            )
        if isinstance(result, list):
            return pedido, self._normalize_errors(result)
        return pedido, []

    @staticmethod
    def _normalize_errors(errors):
        if not errors:
            return []
        if isinstance(errors, str):
            return [errors] if errors.strip() else []
        if isinstance(errors, dict) and "errors" in errors:
            errors = errors["errors"]
        if isinstance(errors, list):
            return [str(e).strip() for e in errors if str(e).strip()]
        return [str(errors)]

    def resolvePedido(self, pedido):
        # Persona 2: matching difuso (granja, pienso, silo), vigencia y lotes activos.
        return resolve_pedido(pedido, self.brain_api)

    def validatePedido(self, pedido):
        # TODO Persona 3:
        # 1. Validar granja con brain_api["get_farm"](...)
        # 2. Validar lotes con brain_api["get_farm_lots"](...)
        # 3. Validar silos con brain_api["get_farm_silos"](...)
        # 4. Validar programa con brain_api["get_farm_program"](...)
        # 5. Validar piensos con brain_api["get_piensos"](...)
        # 6. Validar una sola granja y maximo 27000 kg por pedido
        # Debe devolver una lista de errores ([] si todo es valido).
        result = validate_pedido_business_rules(pedido, self.brain_api)
        if result["valid"]:
            self._last_validation_voice = ""
            self._split_parts = result.get("parts") or []
            return []
        self._split_parts = []
        self._last_validation_voice = result.get("error_voice") or ""
        return [result["error_text"]]

    @staticmethod
    def _pedido_total_kg(pedido):
        total = 0.0
        for linea in (pedido or {}).get("Lineas", []):
            for lp in linea.get("LineasPienso", []):
                total += _parse_positive_kilos(lp.get("Kilos")) or 0.0
        return total

    def _get_split_parts(self, pedido):
        """Pedidos en que se divide el pedido (lista vacia si cabe en uno solo)."""
        if self._pedido_total_kg(pedido) <= MAX_PEDIDO_KG:
            return []
        if self._split_parts:
            return self._split_parts
        try:
            result = validate_pedido_business_rules(pedido, self.brain_api)
        except Exception:
            return []
        self._split_parts = (result.get("parts") or []) if result.get("valid") else []
        return self._split_parts

    def _set_validation_error(self, validation_errors):
        """Muestra el primer error de validatePedido con su texto de voz propio."""
        self.set_message(validation_errors[0], self._last_validation_voice or None)

    # ------------------------------------------------------------------
    # Control de flujo conversacional (Persona 4)
    # ------------------------------------------------------------------

    def validateResponse(self):
        prev_parms, prev_pedido = self._normalize_response_envelope()
        model_parms = self.chatGPTResponse["ModelParms"]
        llm_estado = model_parms["Estado"]
        prev_estado = self._clean_str(prev_parms.get("Estado")) or "PP_WAITING_REQUEST"
        prev_validado = self._clean_str(prev_parms.get("Validado")) == "Si"

        # 1. Salida inmediata en cualquier momento (Regla 10).
        if llm_estado in self.EXIT_STATES or self._is_explicit_exit_text():
            model_parms["Estado"] = "PP_EXIT"
            model_parms["Validado"] = "No"
            # Si la salida la fuerza el codigo, el mensaje del LLM no es de despedida.
            if llm_estado not in self.EXIT_STATES or not self.chatGPTResponse["Message_text"]:
                self.set_message("Saliendo de\npedidos. ¡Adiós!", "Salgo de pedidos de pienso. Hasta luego.")
            return

        # 2. Consultas informativas (sin crear ni perder el pedido en curso).
        if llm_estado in self.INFO_STATES:
            model_parms["Validado"] = "No"
            self.handle_info_state(llm_estado)
            return

        if self._multiple_farms_error:
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            self.set_message(self._multiple_farms_error)
            return

        pedidos = model_parms["Pedido"]
        if not pedidos:
            model_parms["Estado"] = "PP_WAITING_REQUEST"
            model_parms["Validado"] = "No"
            if not self.chatGPTResponse["Message_text"]:
                self.set_message(
                    "¿Para qué granja\nes el pedido?",
                    "Dime qué pedido de pienso quieres hacer.",
                )
            return

        pedido = pedidos[0]

        # 3. Confirmacion explicita previa (Regla 9):
        # Si estabamos en PP_CONFIRM con Validado=Si y el pedido NO ha cambiado...
        if (
            prev_estado == "PP_CONFIRM"
            and prev_validado
            and prev_pedido is not None
            and self._canonical_pedido_snapshot(pedido)
            != self._canonical_pedido_snapshot(prev_pedido)
        ):
            # El LLM a veces devuelve nombres ("Almendros", "silo 1") en lugar de los
            # codigos ya resueltos. Resolvemos antes de comparar para no repetir el
            # resumen una y otra vez cuando el usuario solo ha dicho "si".
            resolved_cmp, cmp_errors = self._run_resolve_pedido(pedido)
            if not cmp_errors and self._canonical_pedido_snapshot(
                resolved_cmp
            ) == self._canonical_pedido_snapshot(prev_pedido):
                pedido = resolved_cmp
                model_parms["Pedido"] = [pedido]

        same_as_prev_validated = (
            prev_estado == "PP_CONFIRM"
            and prev_validado
            and prev_pedido is not None
            and self._canonical_pedido_snapshot(pedido)
            == self._canonical_pedido_snapshot(prev_pedido)
        )
        if same_as_prev_validated:
            if llm_estado == "PP_CREATE" or self._is_explicit_confirm_text():
                # Revalidamos antes de autorizar PP_CREATE por seguridad.
                pedido, resolve_errors = self._run_resolve_pedido(pedido)
                model_parms["Pedido"] = [pedido]
                if resolve_errors:
                    model_parms["Estado"] = "PP_CAPTURE"
                    model_parms["Validado"] = "No"
                    self.set_message(resolve_errors[0])
                    return

                validation_errors = self._normalize_errors(self.validatePedido(pedido))
                if validation_errors:
                    model_parms["Estado"] = "PP_CAPTURE"
                    model_parms["Validado"] = "No"
                    self._set_validation_error(validation_errors)
                    return

                pedido["FechaPedido"] = self._compute_delivery_date(pedido.get("FechaPedido"))

                model_parms["Pedido"] = [pedido]
                model_parms["Estado"] = "PP_CREATE"
                model_parms["Validado"] = "Si"
                return

            if self._is_explicit_reject_text():
                model_parms["Estado"] = "PP_CAPTURE"
                model_parms["Validado"] = "No"
                self.set_message(
                    "Vale. ¿Qué\nquieres cambiar?",
                    "Dime qué quieres cambiar.",
                )
                return

            # Respuesta ambigua ante el resumen: volvemos a pedir confirmacion clara.
            model_parms["Estado"] = "PP_CONFIRM"
            model_parms["Validado"] = "Si"
            resumen_txt, resumen_voz = self._format_pedido_summary(pedido)
            self.set_message(resumen_txt, resumen_voz)
            return

        # 4. Captura, resolucion (Persona 2) y validacion de negocio (Persona 3).
        # Nunca confiamos en PP_CREATE ni Validado="Si" del LLM si no venimos de PP_CONFIRM sin cambios.
        pedido, resolve_errors = self._run_resolve_pedido(pedido)
        model_parms["Pedido"] = [pedido]
        if resolve_errors:
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            self.set_message(resolve_errors[0])
            return

        if not self._is_pedido_structurally_complete(pedido):
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            msg_txt, msg_voz = self._missing_field_prompt(pedido)
            self.set_message(msg_txt, msg_voz)
            return

        validation_errors = self._normalize_errors(self.validatePedido(pedido))
        if validation_errors:
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            self._set_validation_error(validation_errors)
            return

        if not pedido.get("LoteGranja"):
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            msg_txt, msg_voz = self._missing_field_prompt(pedido)
            self.set_message(msg_txt, msg_voz)
            return

        pedido["FechaPedido"] = self._compute_delivery_date(pedido.get("FechaPedido"))

        # 5. Todo valido: pasar a PP_CONFIRM y mostrar resumen (nunca PP_CREATE directo).
        model_parms["Pedido"] = [pedido]
        model_parms["Estado"] = "PP_CONFIRM"
        model_parms["Validado"] = "Si"
        resumen_txt, resumen_voz = self._format_pedido_summary(pedido)
        self.set_message(resumen_txt, resumen_voz)

    def processResponse(self):
        model_parms = self.chatGPTResponse["ModelParms"]
        estado = model_parms.get("Estado")
        validado = model_parms.get("Validado") == "Si"

        if estado in self.EXIT_STATES:
            self.end_conversation()
            return

        if estado != "PP_CREATE":
            return

        pedidos = model_parms.get("Pedido") or []
        if not validado or not pedidos:
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            self.set_message(
                "Pedido sin validar.\nRevísalo.",
                "El pedido no está validado.",
            )
            return

        pedido = pedidos[0]
        # Regla opcional 2: mas de 27000 kg se crea como varios pedidos validados.
        parts = self._get_split_parts(pedido) or [pedido]
        for part in parts:
            part["FechaPedido"] = pedido.get("FechaPedido", "")

        created_ids = []
        created_result = None
        failure = None
        for part in parts:
            try:
                created_result = self.createPedido(part)
            except Exception as error:
                if self.logger:
                    self.logger.exception("Error creando el pedido en brain: %s", error)
                failure = (
                    "No se pudo crear\nel pedido.\nInténtalo otra vez.",
                    "Error al crear el pedido.",
                )
                break
            pedido_id = self._extract_created_pedido_id(created_result)
            if not pedido_id:
                if self.logger:
                    self.logger.error(
                        "Brain no devolvio pedido_id valido | result=%s", created_result
                    )
                failure = (
                    "Brain no confirmó\nel pedido.",
                    "No se pudo confirmar el pedido.",
                )
                break
            created_ids.append(pedido_id)

        if failure and not created_ids:
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            self.set_message(*failure)
            return

        if failure:
            # Parte ya creada: salimos para que un nuevo "si" no la duplique.
            model_parms["LastCreatedPedidoId"] = created_ids[-1]
            ids_txt = ", ".join(str(pid) for pid in created_ids)
            self.set_message(
                f"Creado: {ids_txt}.\nFalló el pedido\n{len(created_ids) + 1} de {len(parts)}.",
                f"Se creó el pedido {ids_txt}, pero falló el {len(created_ids) + 1} de {len(parts)}.",
            )
            model_parms["Pedido"] = []
            model_parms["Estado"] = "PP_EXIT"
            model_parms["Validado"] = "No"
            self.end_conversation()
            return

        pedido_id = created_ids[-1]
        model_parms["LastCreatedPedidoId"] = pedido_id
        if len(created_ids) == 1:
            self.set_message(
                f"¡Pedido {pedido_id}\ncreado!",
                f"Pedido {pedido_id} creado.",
            )
        else:
            ids = [str(pid) for pid in created_ids]
            self.set_message(
                f"¡{len(ids)} pedidos\ncreados!\n" + "\n".join(f"Pedido {pid}" for pid in ids),
                f"{len(ids)} pedidos creados: " + ", ".join(ids[:-1]) + f" y {ids[-1]}.",
            )

        if self.should_end_conversation_after_create(created_result):
            model_parms["Estado"] = "PP_EXIT"
            self.end_conversation()
        else:
            # Limpia el pedido para evitar duplicados si el usuario sigue conversando.
            model_parms["Pedido"] = []
            model_parms["Estado"] = "PP_WAITING_REQUEST"
            model_parms["Validado"] = "No"

    @staticmethod
    def _extract_created_pedido_id(created_result):
        if not isinstance(created_result, dict):
            return None
        if isinstance(created_result.get("pedido"), dict):
            return created_result["pedido"].get("pedido_id")
        return created_result.get("pedido_id")

    def handle_info_state(self, estado):
        model_parms = self.chatGPTResponse["ModelParms"]
        model_parms["Validado"] = "No"
        model_parms["Estado"] = "PP_CAPTURE" if model_parms.get("Pedido") else "PP_WAITING_REQUEST"

        if estado == "PP_INFO_PEDIDO":
            pedidos = model_parms.get("Pedido") or []
            if not pedidos:
                self.set_message("Todavía no tienes ningún pedido en curso.")
            else:
                resumen_txt, resumen_voz = self._format_pedido_summary(pedidos[0])
                self.set_message(
                    resumen_txt.replace("\n¿Confirmo?", ""),
                    resumen_voz.replace(" ¿Confirmo?", ""),
                )
            return

        try:
            if estado == "PP_INFO_FARMS":
                self._info_farms()
            elif estado == "PP_INFO_SILOS":
                self._info_silos()
            elif estado == "PP_INFO_PROGRAM":
                self._info_program()
            else:
                self.set_message("No puedo consultar eso ahora.")
        except Exception as exc:
            if self.logger:
                self.logger.warning("Error en consulta %s: %s", estado, exc)
            self.set_message(
                "No he podido consultar los datos. Inténtalo de nuevo.",
                "No he podido consultarlo.",
            )

    def _info_farms(self):
        farms = (self.brain_api["get_farms"](vigente_only=True) or {}).get("farms") or []
        if not farms:
            self.set_message("No hay granjas vigentes.")
            return
        lineas = [f"{f.get('Granja')} {f.get('Nombre')}" for f in farms[:8]]
        extra = f"\n(+{len(farms) - 8} más)" if len(farms) > 8 else ""
        self.set_message(
            "Granjas vigentes:\n" + "\n".join(lineas) + extra,
            f"Hay {len(farms)} granjas vigentes. Te las muestro en pantalla.",
        )

    def _resolve_info_farm(self):
        """Busca la granja de la consulta: primero en el pedido, si no en el texto."""
        pedidos = self.chatGPTResponse["ModelParms"].get("Pedido") or []
        error = "¿De qué granja? Dime el código o el nombre."
        granja_pedido = self._clean_str(pedidos[0].get("Granja")) if pedidos else ""
        if granja_pedido:
            farm, err = match_farm(granja_pedido, self.brain_api)
            if farm:
                return farm, None
            error = err or error
        if self.userMessageText:
            # El texto completo solo sirve si encuentra la granja; si no, no
            # mostramos su error ("No encuentro la granja 'quins silos...'").
            farm, _ = match_farm(self.userMessageText, self.brain_api)
            if farm:
                return farm, None
        return None, error

    def _info_silos(self):
        farm, error = self._resolve_info_farm()
        if not farm:
            self.set_message(error)
            return
        granja = str(farm.get("Granja"))
        silos = (self.brain_api["get_farm_silos"](granja) or {}).get("silos") or []
        if not silos:
            self.set_message(f"La granja {granja} no tiene silos.")
            return
        lineas = [f"Silo {s.get('Silo')}: {s.get('Capacidad')} kg" for s in silos]
        self.set_message(
            f"Silos de {granja} {farm.get('Nombre')}:\n" + "\n".join(lineas),
            f"La granja {granja} tiene {len(silos)} silos.",
        )

    def _info_program(self):
        farm, error = self._resolve_info_farm()
        if not farm:
            self.set_message(error)
            return
        granja = str(farm.get("Granja"))
        prog_resp = self.brain_api["get_farm_program"](granja) or {}
        prog = prog_resp.get("program") if isinstance(prog_resp.get("program"), dict) else prog_resp
        tipo = str(prog.get("program_type") or farm.get("TipoGranja") or "").upper()
        rows = prog.get("rows") or []
        if not rows:
            self.set_message(f"La granja {granja} no tiene programa.")
            return

        if tipo == "MADRES":
            lineas = [
                f"Silo {r.get('Silo')}: {r.get('Pienso')}"
                for r in sorted(rows, key=lambda r: int(r.get("Silo") or 0))
            ]
            self.set_message(
                f"Programa MADRES {granja}:\n" + "\n".join(lineas),
                f"La granja {granja} es de madres. Te muestro el pienso de cada silo.",
            )
            return

        lineas = []
        for r in sorted(rows, key=lambda r: int(r.get("Etapa") or 0)):
            pendiente = max(0, int(r.get("Prevista") or 0) - int(r.get("Real") or 0))
            lineas.append(f"E{r.get('Etapa')} {r.get('Pienso')}: faltan {pendiente} kg")
        hint = self._get_farm_stage_hint(granja).strip()
        self.set_message(
            f"Programa ENGORDE {granja}:\n" + "\n".join(lineas),
            f"Granja {granja}. {hint}" if hint else f"Programa de la granja {granja}.",
        )

    def createPedido(self, pedido):
        lines = []
        for linea in pedido.get("Lineas", []):
            pienso = self._clean_str(linea.get("Pienso"))
            for lp in linea.get("LineasPienso", []):
                kilos = self._normalize_kilos_value(lp.get("Kilos"))
                silo = self._clean_str(lp.get("Silo"))
                lines.append(
                    {
                        "pienso": pienso,
                        "kilos": float(kilos),
                        "silo": silo,
                    }
                )

        fecha_pedido = self._compute_delivery_date(pedido.get("FechaPedido"))
        return self.brain_api["create_pedido"](
            granja=self._clean_str(pedido.get("Granja")),
            fecha_pedido=fecha_pedido,
            lote_granja=self._clean_str(pedido.get("LoteGranja")),
            lines=lines,
            observaciones=self._clean_str(pedido.get("Observaciones")),
        )

    def should_end_conversation_after_create(self, created_result):
        # Cierra la conversacion al crear el pedido para permitir cambiar de agente facilmente.
        return True

    def set_message(self, message_text, message_voice=None):
        text = (message_text or "").strip() or "Indícame qué necesitas."
        voice = (message_voice or text).strip() or text
        self.chatGPTResponse["Message_text"] = text
        self.chatGPTResponse["Message_voice"] = voice

    def build_result(self):
        reply_text = (self.chatGPTResponse.get("Message_text") or "").strip()
        reply_voice = (self.chatGPTResponse.get("Message_voice") or reply_text).strip()
        return {
            "reply": reply_text or "No tengo una respuesta valida ahora mismo.",
            "voice_reply": reply_voice or reply_text,
            "delete_conversation": self.delete_conversation_requested,
            "agent_state": self.chatGPTResponse,
        }
