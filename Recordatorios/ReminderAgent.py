import re
from datetime import datetime


class ReminderAgent:
    AGENT_NAME = "Recordatorios"
    EXIT_STATES = {"REM_EXIT"}
    INFO_STATES = {"REM_INFO_LIST"}
    VALID_STATES = {
        "REM_WAITING_REQUEST",
        "REM_CAPTURE",
        "REM_CONFIRM",
        "REM_CREATE",
        "REM_INFO_LIST",
        "REM_CANCEL",
        "REM_EXIT",
    }
    VALID_TONES = {"tono1", "tono2", "tono3"}

    # Format que demanem a l'LLM (Fecha + Hora) i format que enviem a Brain.
    INPUT_FORMAT = "%d-%m-%Y %H:%M"   # Fecha "20-08-2027", Hora "10:00" (com es diu a Espanya)
    BRAIN_FORMAT = "%Y-%m-%d %H:%M"   # scheduled_at "2027-08-20 10:00"
    # Per si l'LLM no respecta el format: tambe acceptem aquests.
    EXTRA_INPUT_FORMATS = ("%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M", "%d-%m-%y %H:%M")

    # Respostes de l'usuari que no depenen de l'LLM (sortir i confirmar).
    EXIT_WORDS = {"salir", "sal", "exit", "adios", "adiós", "terminar", "cerrar", "volver"}
    EXIT_PREFIXES = ("salir", "quiero salir", "sal de", "olvidalo", "olvídalo", "dejalo", "déjalo")
    CONFIRM_WORDS = {
        "si", "sí", "vale", "ok", "confirmo", "confirma", "confirmado", "adelante",
        "correcto", "de acuerdo", "perfecto", "claro", "hazlo", "crealo", "créalo",
    }

    def __init__(self, payload, brain_api, logger=None):
        self.payload = payload or {}
        self.brain_api = brain_api
        self.logger = logger

        self.userMessageText = (self.payload.get("user_text") or "").strip()
        self.prevState = self.load_previous_state()
        self.chatGPTResponse = self.prevState
        self.delete_conversation_requested = False
        # Data ja girada a YYYY-MM-DD HH:MM per enviar a Brain (la omple validateReminder).
        self.scheduled_at = ""

    def end_conversation(self):
        """Solicita a Brain que elimine el contexto al terminar esta respuesta."""
        self.delete_conversation_requested = True

    def build_default_reminder(self):
        return {
            "ReminderId": "",
            "Texto": "",
            "Fecha": "",
            "Hora": "",
            "Tono": "tono1",
        }

    def build_default_state(self):
        return {
            "ModelName": self.AGENT_NAME,
            "ModelParms": {
                "Estado": "REM_WAITING_REQUEST",
                "Validado": "No",
                "Reminder": self.build_default_reminder(),
            },
            "Message_text": "Hola. ¿Qué recordatorio quieres?",
            "Message_voice": "Hola. ¿Qué recordatorio quieres?",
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
    # Helpers petits
    # ------------------------------------------------------------------

    def log(self, text):
        if self.logger:
            self.logger.info(text)

    def get_prev_parms(self):
        parms = self.prevState.get("ModelParms") if isinstance(self.prevState, dict) else None
        return parms if isinstance(parms, dict) else {}

    def get_prev_estado(self):
        return str(self.get_prev_parms().get("Estado") or "")

    def get_prev_reminder(self):
        reminder = self.get_prev_parms().get("Reminder")
        return reminder if isinstance(reminder, dict) else {}

    def same_reminder(self, a, b):
        """True si Texto, Fecha, Hora i Tono no han canviat."""
        for key in ("Texto", "Fecha", "Hora", "Tono"):
            if str(a.get(key) or "").strip() != str(b.get(key) or "").strip():
                return False
        return True

    def user_text_norm(self):
        text = re.sub(r"[^\w\sáéíóúüñ]", " ", self.userMessageText.lower())
        return re.sub(r"\s+", " ", text).strip()

    def user_wants_exit(self):
        norm = self.user_text_norm()
        return norm in self.EXIT_WORDS or norm.startswith(self.EXIT_PREFIXES)

    def user_confirms(self):
        norm = self.user_text_norm()
        if not norm or "no" in norm.split():
            return False
        return norm in self.CONFIRM_WORDS or norm.startswith(("si ", "sí ", "vale ", "confirmo"))

    def tone_label(self, tone):
        # "tono2" -> "Tono 2" (queda mes clar a la pantalla).
        return "Tono " + str(tone or "tono1").replace("tono", "")

    def build_summary(self, reminder):
        # Pantalla del rellotge: ~16 lletres per linia. Una dada per linia.
        lines = [
            "¿Lo creo?",
            f"Día {reminder['Fecha']}",
            f"Hora {reminder['Hora']}",
        ]
        if reminder["Texto"]:
            lines.append(reminder["Texto"])
        lines.append(self.tone_label(reminder["Tono"]))
        voice = f"Recordatorio el {reminder['Fecha']} a las {reminder['Hora']}"
        if reminder["Texto"]:
            voice += f": {reminder['Texto']}"
        voice += ". ¿Lo creo?"
        return "\n".join(lines), voice

    # ------------------------------------------------------------------
    # validateResponse: control de la resposta de l'LLM
    # ------------------------------------------------------------------

    def validateResponse(self):
        response = self.chatGPTResponse

        # 1. Estructura minima. Si l'LLM torna qualsevol cosa, partim de l'estat anterior.
        if not isinstance(response, dict):
            response = dict(self.prevState)
        self.chatGPTResponse = response

        response["ModelName"] = self.AGENT_NAME

        model_parms = response.get("ModelParms")
        if not isinstance(model_parms, dict):
            model_parms = {}
        response["ModelParms"] = model_parms

        # 2. Reminder amb totes les claus i tot com a text.
        reminder = self.build_default_reminder()
        llm_reminder = model_parms.get("Reminder")
        if isinstance(llm_reminder, dict):
            for key in reminder:
                value = llm_reminder.get(key)
                if value is not None:
                    reminder[key] = str(value).strip()
        model_parms["Reminder"] = reminder

        # 3. Tono valid (si no, tono1).
        reminder["Tono"] = reminder["Tono"].lower()
        if reminder["Tono"] not in self.VALID_TONES:
            reminder["Tono"] = "tono1"

        # 4. Estat valid. No ens fiem de Validado de l'LLM.
        estado = str(model_parms.get("Estado") or "").strip()
        if estado not in self.VALID_STATES:
            estado = "REM_CAPTURE"
        model_parms["Validado"] = "No"

        # Missatges per defecte si l'LLM no n'ha posat.
        if not str(response.get("Message_text") or "").strip():
            response["Message_text"] = "¿Qué día y a qué hora?"
        if not str(response.get("Message_voice") or "").strip():
            response["Message_voice"] = response["Message_text"]

        # Xarxa de seguretat: si l'usuari diu "salir" o confirma el resum
        # pero l'LLM no canvia l'estat, ho decidim nosaltres.
        if self.user_wants_exit():
            estado = "REM_EXIT"
        elif (
            estado in ("REM_CONFIRM", "REM_CAPTURE")
            and self.get_prev_estado() == "REM_CONFIRM"
            and self.user_confirms()
        ):
            estado = "REM_CREATE"

        # 5. Decidim l'estat seguent.
        if estado in ("REM_EXIT", "REM_INFO_LIST", "REM_CANCEL", "REM_WAITING_REQUEST"):
            model_parms["Estado"] = estado
            return

        # Captura, confirmacio o creacio: cal validar les dades.
        ok, error = self.validateReminder(reminder)
        if not ok:
            model_parms["Estado"] = "REM_CAPTURE"
            # Si l'LLM ja pregunta pel dada que falta, deixem el seu missatge.
            if estado != "REM_CAPTURE" or reminder["Fecha"] or reminder["Hora"]:
                self.set_message(error)
            return

        model_parms["Validado"] = "Si"

        if estado == "REM_CREATE":
            # Nomes creem si abans haviem mostrat el resum i no ha canviat res.
            if self.get_prev_estado() == "REM_CONFIRM" and self.same_reminder(
                reminder, self.get_prev_reminder()
            ):
                model_parms["Estado"] = "REM_CREATE"
                return

        # Dades bones pero falta confirmar (o han canviat): mostrem el resum.
        model_parms["Estado"] = "REM_CONFIRM"
        text, voice = self.build_summary(reminder)
        self.set_message(text, voice)

    # ------------------------------------------------------------------
    # validateReminder: comprova fecha, hora, futur i tono
    # Retorna (ok, missatge_error)
    # ------------------------------------------------------------------

    def validateReminder(self, reminder):
        fecha = reminder.get("Fecha", "").strip()
        hora = reminder.get("Hora", "").strip()

        if not fecha and not hora:
            return False, "¿Qué día y a qué hora?"
        if not fecha:
            return False, "Falta la fecha (DD-MM-AAAA)."
        if not hora:
            return False, "Falta la hora (HH:MM)."

        # Accepta "9:05" i el converteix a "09:05".
        if len(hora) == 4 and hora[1] == ":":
            hora = "0" + hora
        # Si l'LLM posa segons ("10:00:00"), ens quedem amb HH:MM.
        if len(hora) == 8 and hora.count(":") == 2:
            hora = hora[:5]

        # strptime comprova que la data existeixi de veritat (31-02-2027 falla).
        moment = None
        for fmt in (self.INPUT_FORMAT,) + self.EXTRA_INPUT_FORMATS:
            try:
                moment = datetime.strptime(f"{fecha} {hora}", fmt)
                break
            except ValueError:
                continue
        if moment is None:
            return False, "No entiendo la fecha. Repítela, por favor."

        if moment <= datetime.now():
            return False, "Esa fecha ya ha pasado. Dime otra."

        # Guardem els valors normalitzats.
        reminder["Fecha"] = moment.strftime("%d-%m-%Y")
        reminder["Hora"] = moment.strftime("%H:%M")
        if reminder.get("Tono") not in self.VALID_TONES:
            reminder["Tono"] = "tono1"
        self.scheduled_at = moment.strftime(self.BRAIN_FORMAT)
        return True, ""

    # ------------------------------------------------------------------
    # processResponse: efectes reals (crear, sortir, llistar, cancel.lar)
    # ------------------------------------------------------------------

    def processResponse(self):
        model_parms = self.chatGPTResponse["ModelParms"]
        estado = model_parms["Estado"]

        if estado == "REM_EXIT":
            self.set_message("Vale, salgo de recordatorios.")
            self.end_conversation()
            return

        if estado == "REM_CREATE":
            if model_parms.get("Validado") != "Si" or not self.scheduled_at:
                model_parms["Estado"] = "REM_CAPTURE"
                self.set_message("Faltan datos. ¿Qué día y hora?")
                return
            self.createReminder(model_parms["Reminder"])
            return

        if estado == "REM_INFO_LIST":
            self.handle_info_state()
            return

        if estado == "REM_CANCEL":
            self.handle_cancel_state()
            return

        # REM_WAITING_REQUEST, REM_CAPTURE, REM_CONFIRM: no fem res,
        # el missatge ja esta preparat a validateResponse.

    def handle_info_state(self):
        model_parms = self.chatGPTResponse["ModelParms"]
        model_parms["Validado"] = "No"
        model_parms["Estado"] = "REM_CAPTURE"

        try:
            result = self.brain_api["list_reminders"](limit=5)
        except Exception as error:
            self.log(f"Error llistant recordatoris: {error}")
            self.set_message("No he podido consultar los recordatorios.")
            return

        reminders = result.get("reminders") or []
        if not reminders:
            self.set_message("No tienes recordatorios activos.")
            return

        lines = [f"Tienes {len(reminders)}:"]
        for item in reminders:
            when = str(item.get("scheduled_at") or "")[:16].replace("T", " ")
            try:
                # Brain ho torna com 2027-08-20 10:00; ho mostrem com 20-08-2027 10:00.
                # Format curt "20-08 10:00" perque capiga en una linia.
                when = datetime.strptime(when, self.BRAIN_FORMAT).strftime("%d-%m %H:%M")
            except ValueError:
                pass
            # Linia 1: numero i hora. Linia 2: el text (si n'hi ha).
            lines.append(f"#{item.get('reminder_id')} {when}")
            if item.get("text"):
                lines.append(str(item.get("text")))
        voice = f"Tienes {len(reminders)} recordatorios."
        if len(reminders) == 1:
            voice = "Tienes un recordatorio."
        self.set_message("\n".join(lines), voice)

    def createReminder(self, reminder):
        model_parms = self.chatGPTResponse["ModelParms"]
        try:
            result = self.brain_api["create_reminder"](
                text=reminder["Texto"],
                scheduled_at=self.scheduled_at,
                tone=reminder["Tono"],
            )
            reminder["ReminderId"] = str(result["reminder"]["reminder_id"])
        except Exception as error:
            # Mai diem "creat" si Brain ha fallat.
            self.log(f"Error creant recordatori: {error}")
            model_parms["Estado"] = "REM_CONFIRM"
            self.set_message("No se ha podido crear. ¿Lo intento otra vez?")
            return

        lines = ["¡Hecho!", f"{reminder['Fecha']}", f"a las {reminder['Hora']}"]
        if reminder["Texto"]:
            lines.append(reminder["Texto"])
        self.set_message(
            "\n".join(lines),
            f"Recordatorio creado para el {reminder['Fecha']} a las {reminder['Hora']}.",
        )
        if self.should_end_conversation_after_create(result):
            self.end_conversation()

    def handle_cancel_state(self):
        model_parms = self.chatGPTResponse["ModelParms"]
        model_parms["Validado"] = "No"
        model_parms["Estado"] = "REM_CAPTURE"

        reminder_id = model_parms["Reminder"].get("ReminderId", "").strip()
        if not reminder_id:
            self.set_message("¿Qué número quieres cancelar?")
            return

        try:
            result = self.brain_api["cancel_reminder"](reminder_id)
        except Exception as error:
            self.log(f"Error cancel.lant recordatori: {error}")
            self.set_message("No he podido cancelar ese recordatorio.")
            return

        if result.get("updated"):
            model_parms["Reminder"] = self.build_default_reminder()
            self.set_message(f"Recordatorio #{reminder_id} cancelado.")
        else:
            self.set_message(f"No he encontrado el recordatorio #{reminder_id}.")

    def should_end_conversation_after_create(self, created_result):
        return True

    def set_message(self, text, voice_text=None):
        message_text = (text or "").strip() or "¿Qué necesitas?"
        message_voice = (voice_text or message_text).strip() or message_text
        self.chatGPTResponse["Message_text"] = message_text
        self.chatGPTResponse["Message_voice"] = message_voice

    def build_result(self):
        reply = (self.chatGPTResponse.get("Message_text") or "").strip()
        voice_reply = (self.chatGPTResponse.get("Message_voice") or reply).strip() or reply
        return {
            "reply": reply,
            "voice_reply": voice_reply,
            "delete_conversation": self.delete_conversation_requested,
            "agent_state": self.chatGPTResponse,
        }
