import unittest
from datetime import datetime, timedelta

from Recordatorios.ReminderAgent import ReminderAgent


def make_brain_api():
    created = []
    cancelled = []

    def create_reminder(**kwargs):
        created.append(kwargs)
        return {"reminder": {"reminder_id": 7, **kwargs}}

    def cancel_reminder(reminder_id):
        cancelled.append(reminder_id)
        return {"updated": True, "reminder": {"reminder_id": reminder_id}}

    api = {
        "create_reminder": create_reminder,
        "cancel_reminder": cancel_reminder,
        "list_reminders": lambda **kwargs: {"count": 0, "reminders": []},
    }
    return api, created, cancelled


def llm(estado, fecha="", hora="", tono="tono1", texto="", reminder_id=""):
    return {
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": estado,
            "Validado": "No",
            "Reminder": {
                "ReminderId": reminder_id,
                "Texto": texto,
                "Fecha": fecha,
                "Hora": hora,
                "Tono": tono,
            },
        },
        "Message_text": "",
        "Message_voice": "",
    }


def run_turn(api, user_text, llm_response, prev_state=None):
    agent = ReminderAgent(
        payload={"user_text": user_text, "previous_state": prev_state},
        brain_api=api,
    )
    agent.set_llm_response(llm_response)
    agent.validateResponse()
    agent.processResponse()
    return agent.build_result()


TOMORROW = (datetime.now() + timedelta(days=1)).strftime("%d-%m-%Y")


class TestSalida(unittest.TestCase):
    def test_salir_aunque_el_llm_no_lo_detecte(self):
        api, created, _ = make_brain_api()
        res = run_turn(api, "Salir.", llm("REM_CAPTURE", TOMORROW, "09:00"))
        self.assertTrue(res["delete_conversation"])
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "REM_EXIT")
        self.assertEqual(created, [])

    def test_cancelar_a_secas_sale(self):
        api, _, cancelled = make_brain_api()
        res = run_turn(api, "cancelar", llm("REM_CAPTURE"))
        self.assertTrue(res["delete_conversation"])
        self.assertEqual(cancelled, [])

    def test_cancelar_un_recordatorio_no_sale(self):
        api, _, cancelled = make_brain_api()
        res = run_turn(
            api, "cancela el recordatorio 5", llm("REM_CANCEL", reminder_id="5")
        )
        self.assertFalse(res["delete_conversation"])
        self.assertEqual(cancelled, ["5"])


class TestConfirmacion(unittest.TestCase):
    def _resumen(self, api):
        t1 = run_turn(api, "mañana a las 9", llm("REM_CONFIRM", TOMORROW, "9:00"))
        self.assertEqual(t1["agent_state"]["ModelParms"]["Estado"], "REM_CONFIRM")
        return t1

    def test_si_crea_aunque_el_llm_repita_confirm(self):
        api, created, _ = make_brain_api()
        t1 = self._resumen(api)
        res = run_turn(
            api, "Sí.", llm("REM_CONFIRM", TOMORROW, "09:00"), prev_state=t1["agent_state"]
        )
        self.assertEqual(len(created), 1)
        self.assertTrue(res["delete_conversation"])

    def test_si_crea_aunque_el_llm_pierda_los_datos(self):
        api, created, _ = make_brain_api()
        t1 = self._resumen(api)
        run_turn(api, "vale", llm("REM_CAPTURE"), prev_state=t1["agent_state"])
        self.assertEqual(len(created), 1)
        self.assertTrue(created[0]["scheduled_at"].endswith("09:00"))

    def test_si_con_cambio_vuelve_a_pedir_confirmacion(self):
        api, created, _ = make_brain_api()
        t1 = self._resumen(api)
        res = run_turn(
            api,
            "sí, pero a las 10",
            llm("REM_CONFIRM", TOMORROW, "10:00"),
            prev_state=t1["agent_state"],
        )
        self.assertEqual(created, [])
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "REM_CONFIRM")

    def test_si_sin_resumen_previo_no_crea(self):
        api, created, _ = make_brain_api()
        res = run_turn(api, "sí", llm("REM_CREATE", TOMORROW, "09:00"))
        self.assertEqual(created, [])
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "REM_CONFIRM")


class TestTono(unittest.TestCase):
    def test_variantes_de_tono(self):
        agent = ReminderAgent(payload={}, brain_api={})
        casos = {
            "tono2": "tono2",
            "Tono 2": "tono2",
            "tono dos": "tono2",
            "3": "tono3",
            "tono9": "tono1",
            "": "tono1",
        }
        for entrada, esperado in casos.items():
            self.assertEqual(agent.normalize_tone(entrada), esperado, entrada)


if __name__ == "__main__":
    unittest.main()
