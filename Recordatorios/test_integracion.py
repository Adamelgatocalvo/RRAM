"""Pruebas de los arreglos de la rama fix/revision-demo, ya integrados con main."""

import unittest

from Recordatorios.test_reminder import TOMORROW, llm, make_brain_api, run_turn


def resumen(api):
    """Primer turno: el agente muestra el resumen de manana a las 09:00."""
    res = run_turn(api, "Mañana a las 9", llm("REM_CONFIRM", TOMORROW, "09:00"))
    assert res["agent_state"]["ModelParms"]["Estado"] == "REM_CONFIRM"
    return res["agent_state"]


class TestConfirmacion(unittest.TestCase):
    def test_si_crealo_por_favor_crea(self):
        api, created, _ = make_brain_api()
        prev = resumen(api)
        res = run_turn(api, "Sí, créalo por favor", llm("REM_CONFIRM", TOMORROW, "09:00"), prev)
        self.assertEqual(len(created), 1)
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "REM_CREATE")

    def test_si_pero_otra_hora_no_crea(self):
        api, created, _ = make_brain_api()
        prev = resumen(api)
        res = run_turn(api, "Sí, pero a las 10", llm("REM_CONFIRM", TOMORROW, "10:00"), prev)
        self.assertEqual(created, [])
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "REM_CONFIRM")
        self.assertEqual(res["agent_state"]["ModelParms"]["Reminder"]["Hora"], "10:00")


class TestSalida(unittest.TestCase):
    def test_quiero_salir_ya_sale(self):
        api, created, _ = make_brain_api()
        res = run_turn(api, "Quiero salir ya", llm("REM_CAPTURE"))
        self.assertTrue(res["delete_conversation"])
        self.assertEqual(created, [])

    def test_salir_a_correr_es_un_recordatorio(self):
        api, _, _ = make_brain_api()
        res = run_turn(
            api, "Salir a correr", llm("REM_CAPTURE", texto="Salir a correr")
        )
        self.assertFalse(res["delete_conversation"])
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "REM_CAPTURE")


class TestFormatosDeFecha(unittest.TestCase):
    def test_fecha_iso_del_llm_se_acepta(self):
        api, _, _ = make_brain_api()
        dia, mes, anio = TOMORROW.split("-")
        res = run_turn(api, "Ponlo", llm("REM_CONFIRM", f"{anio}-{mes}-{dia}", "09:00"))
        parms = res["agent_state"]["ModelParms"]
        self.assertEqual(parms["Estado"], "REM_CONFIRM")
        self.assertEqual(parms["Reminder"]["Fecha"], TOMORROW)


if __name__ == "__main__":
    unittest.main()
