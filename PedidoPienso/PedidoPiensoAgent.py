import copy
import re
from datetime import datetime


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
        "salir del agente",
        "quiero salir",
    }

    def __init__(self, payload, brain_api, logger=None):
        self.payload = payload or {}
        self.brain_api = brain_api
        self.logger = logger

        self.userMessageText = (self.payload.get("user_text") or "").strip()
        self.prevState = self.load_previous_state()
        self.chatGPTResponse = copy.deepcopy(self.prevState)
        self.delete_conversation_requested = False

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
            "Message_text": "Hola. Indicame que quieres hacer con el pedido de pienso.",
            "Message_voice": "Hola. Indicame que quieres hacer con el pedido de pienso.",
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
        return norm in self._EXIT_EXACT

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

    def _missing_field_prompt(self, pedido):
        if not pedido.get("Granja"):
            return (
                "¿Para qué granja es el pedido?",
                "¿Para qué granja es el pedido?",
            )
        if not pedido.get("Lineas"):
            return (
                f"Granja {pedido['Granja']}. ¿Qué pienso, kilos y silo quieres?",
                "¿Qué pienso, kilos y silo quieres?",
            )
        for idx, linea in enumerate(pedido["Lineas"], start=1):
            if not linea.get("Pienso"):
                return (
                    f"¿Qué pienso quieres en la línea {idx}?",
                    "¿Qué pienso quieres pedir?",
                )
            silo_lines = linea.get("LineasPienso") or []
            if not silo_lines:
                return (
                    f"¿Cuántos kilos de {linea['Pienso']} y en qué silo?",
                    f"Indica kilos y silo para {linea['Pienso']}.",
                )
            for lp in silo_lines:
                if lp.get("Kilos") == "" or lp.get("Kilos") is None:
                    return (
                        f"¿Cuántos kilos de {linea['Pienso']} en el silo {lp.get('Silo') or '?'}?",
                        f"¿Cuántos kilos de {linea['Pienso']}?",
                    )
                if not lp.get("Silo"):
                    return (
                        f"¿En qué silo van los {lp['Kilos']} kg de {linea['Pienso']}?",
                        f"¿En qué silo pongo {linea['Pienso']}?",
                    )
        if not pedido.get("LoteGranja"):
            return (
                f"¿Qué lote de la granja {pedido['Granja']} quieres usar?",
                "¿Qué lote quieres usar?",
            )
        return (
            "Faltan datos del pedido.",
            "Faltan datos del pedido.",
        )

    def _format_pedido_summary(self, pedido):
        partes_lineas = []
        total_kg = 0.0
        for linea in pedido.get("Lineas", []):
            pienso = linea.get("Pienso", "")
            for lp in linea.get("LineasPienso", []):
                kg = lp.get("Kilos", 0)
                silo = lp.get("Silo", "")
                try:
                    total_kg += float(kg)
                except (TypeError, ValueError):
                    pass
                partes_lineas.append(f"{pienso}: {kg} kg al silo {silo}")

        resumen_lineas = "; ".join(partes_lineas)
        total_display = int(total_kg) if total_kg.is_integer() else total_kg
        lote_txt = f", lote {pedido['LoteGranja']}" if pedido.get("LoteGranja") else ""
        obs_txt = f" ({pedido['Observaciones']})" if pedido.get("Observaciones") else ""

        text = (
            f"Resumen: granja {pedido['Granja']}{lote_txt}. "
            f"{resumen_lineas}. Total {total_display} kg{obs_txt}. ¿Confirmas?"
        )
        voice = (
            f"Granja {pedido['Granja']}{lote_txt}, {resumen_lineas}, "
            f"total {total_display} kilos. ¿Confirmas el pedido?"
        )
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
        # TODO Persona 2:
        # Resolver Granja, Pienso y Silo con matching difuso contra brain_api,
        # validar granja unica/vigente y resolver LoteGranja.
        # Debe devolver (pedido_resuelto, lista_errores_o_aclaraciones).
        return pedido, []

    def validatePedido(self, pedido):
        # TODO Persona 3:
        # 1. Validar granja con brain_api["get_farm"](...)
        # 2. Validar lotes con brain_api["get_farm_lots"](...)
        # 3. Validar silos con brain_api["get_farm_silos"](...)
        # 4. Validar programa con brain_api["get_farm_program"](...)
        # 5. Validar piensos con brain_api["get_piensos"](...)
        # 6. Validar una sola granja y maximo 27000 kg por pedido
        # Debe devolver una lista de errores ([] si todo es valido).
        raise NotImplementedError(
            "Implementa validatePedido para validar los datos del pedido."
        )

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
            if not self.chatGPTResponse["Message_text"]:
                self.set_message("Saliendo de pedidos de pienso. Hasta luego.")
            return

        # 2. Consultas informativas (sin crear ni perder el pedido en curso).
        if llm_estado in self.INFO_STATES:
            model_parms["Validado"] = "No"
            self.handle_info_state(llm_estado)
            return

        pedidos = model_parms["Pedido"]
        if not pedidos:
            model_parms["Estado"] = "PP_WAITING_REQUEST"
            model_parms["Validado"] = "No"
            if not self.chatGPTResponse["Message_text"]:
                self.set_message(
                    "Dime la granja, el pienso, los kilos y el silo del pedido.",
                    "Dime qué pedido de pienso quieres hacer.",
                )
            return

        pedido = pedidos[0]

        # 3. Confirmacion explicita previa (Regla 9):
        # Si estabamos en PP_CONFIRM con Validado=Si y el pedido NO ha cambiado...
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
                    self.set_message(validation_errors[0])
                    return

                if not pedido.get("FechaPedido"):
                    pedido["FechaPedido"] = datetime.now().strftime("%Y%m%d")

                model_parms["Pedido"] = [pedido]
                model_parms["Estado"] = "PP_CREATE"
                model_parms["Validado"] = "Si"
                return

            if self._is_explicit_reject_text():
                model_parms["Estado"] = "PP_CAPTURE"
                model_parms["Validado"] = "No"
                self.set_message(
                    "Vale, dime qué dato del pedido quieres cambiar.",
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
            self.set_message(validation_errors[0])
            return

        if not pedido.get("LoteGranja"):
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            msg_txt, msg_voz = self._missing_field_prompt(pedido)
            self.set_message(msg_txt, msg_voz)
            return

        if not pedido.get("FechaPedido"):
            pedido["FechaPedido"] = datetime.now().strftime("%Y%m%d")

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
                "El pedido no está validado todavía. Revísalo antes de confirmar.",
                "El pedido no está validado.",
            )
            return

        pedido = pedidos[0]
        try:
            created_result = self.createPedido(pedido)
        except Exception as error:
            if self.logger:
                self.logger.exception("Error creando el pedido en brain: %s", error)
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            self.set_message(
                "No se pudo crear el pedido en Brain. Revisa los datos e inténtalo de nuevo.",
                "Error al crear el pedido.",
            )
            return

        pedido_id = self._extract_created_pedido_id(created_result)
        if not pedido_id:
            if self.logger:
                self.logger.error(
                    "Brain no devolvio pedido_id valido | result=%s", created_result
                )
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            self.set_message(
                "No se recibió confirmación de creación desde Brain.",
                "No se pudo confirmar el pedido.",
            )
            return

        model_parms["LastCreatedPedidoId"] = pedido_id
        self.set_message(
            f"Pedido {pedido_id} creado correctamente.",
            f"Pedido {pedido_id} creado.",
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
                    resumen_txt.replace(" ¿Confirmas?", ""),
                    resumen_voz.replace(" ¿Confirmas el pedido?", ""),
                )
            return

        # TODO participantes (opcional):
        # Implementar aqui las consultas informativas opcionales:
        # - PP_INFO_FARMS
        # - PP_INFO_SILOS
        # - PP_INFO_PROGRAM
        self.set_message(
            f"Consulta informativa {estado} no implementada todavia."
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

        fecha_pedido = self._normalize_fecha(pedido.get("FechaPedido")) or datetime.now().strftime(
            "%Y%m%d"
        )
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
