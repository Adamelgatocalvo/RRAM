import unittest
from datetime import datetime
from unittest.mock import patch

from Recordatorios.ReminderAgent import ReminderAgent
from Recordatorios.test_reminder import llm, make_brain_api, run_turn

# Miercoles 2 de diciembre de 2026 a las 14:00.
NOW = datetime(2026, 12, 2, 14, 0)
NIGHT = datetime(2026, 12, 2, 22, 0)


def resolve(text, now=NOW, prev_fecha=""):
    """Fecha y Hora que calcula el agente para un texto, partiendo de un LLM vacio."""
    prev_state = None
    if prev_fecha:
        prev_state = llm("REM_CONFIRM", prev_fecha, "09:00")
    with patch.object(ReminderAgent, "current_time", return_value=now):
        agent = ReminderAgent(
            payload={"user_text": text, "previous_state": prev_state}, brain_api={}
        )
        reminder = agent.build_default_reminder()
        agent.apply_natural_datetime(reminder)
    return f"{reminder['Fecha']} {reminder['Hora']}".strip()


class TestFechasRelativas(unittest.TestCase):
    def test_minutos_y_horas(self):
        casos = {
            "avísame en 10 minutos": "02-12-2026 14:10",
            "avísame dentro de diez minutos": "02-12-2026 14:10",
            "en media hora": "02-12-2026 14:30",
            "en una hora y media": "02-12-2026 15:30",
            "en 2 horas y 15 minutos": "02-12-2026 16:15",
        }
        for texto, esperado in casos.items():
            self.assertEqual(resolve(texto), esperado, texto)

    def test_dias(self):
        casos = {
            "mañana a las 9": "03-12-2026 09:00",
            "mañana a las nueve y media de la mañana": "03-12-2026 09:30",
            "mañana a las 5 de la tarde": "03-12-2026 17:00",
            "pasado mañana a las 10": "04-12-2026 10:00",
            "el lunes a las 10": "07-12-2026 10:00",
            "el miércoles a las 10": "09-12-2026 10:00",
            "el 20 de agosto a las 10": "20-08-2027 10:00",
            "el 20 de agosto de 2027 a las 10:30": "20-08-2027 10:30",
            "el día 25 a las 9": "25-12-2026 09:00",
            "el día 1": "01-01-2027",
        }
        for texto, esperado in casos.items():
            self.assertEqual(resolve(texto), esperado, texto)

    def test_hoy_y_horas_sin_dia(self):
        casos = {
            "a las 5": "02-12-2026 17:00",
            "esta tarde a las 6": "02-12-2026 18:00",
            "hoy a las 8 y cuarto de la noche": "02-12-2026 20:15",
            "a las 10 menos cuarto": "02-12-2026 21:45",
            "a las 16:45": "02-12-2026 16:45",
        }
        for texto, esperado in casos.items():
            self.assertEqual(resolve(texto), esperado, texto)
        self.assertEqual(resolve("a las 9", now=NIGHT), "03-12-2026 09:00")

    def test_textos_sin_fecha(self):
        for texto in ("sí", "cancela el 5", "tomar la pastilla de la mañana", "salir"):
            self.assertEqual(resolve(texto), "", texto)

    def test_solo_hora_conserva_la_fecha_anterior(self):
        self.assertEqual(
            resolve("mejor a las 10", prev_fecha="05-12-2026"), "05-12-2026 10:00"
        )


class TestAgenteConFechasRelativas(unittest.TestCase):
    def turn(self, text, llm_response, prev_state=None):
        api, created, _ = make_brain_api()
        with patch.object(ReminderAgent, "current_time", return_value=NOW):
            res = run_turn(api, text, llm_response, prev_state)
        return res, created

    def test_el_codigo_corrige_la_cuenta_del_llm(self):
        res, created = self.turn(
            "avísame dentro de diez minutos", llm("REM_CONFIRM", "02-12-2026", "14:00")
        )
        parms = res["agent_state"]["ModelParms"]
        self.assertEqual(parms["Estado"], "REM_CONFIRM")
        self.assertEqual(parms["Reminder"]["Hora"], "14:10")
        self.assertEqual(created, [])

    def test_llm_dudoso_pasa_a_confirmar(self):
        res, _ = self.turn("en 10 minutos", llm("REM_WAITING_REQUEST"))
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "REM_CONFIRM")


if __name__ == "__main__":
    unittest.main()
