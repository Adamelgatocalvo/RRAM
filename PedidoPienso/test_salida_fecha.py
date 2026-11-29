import unittest
from datetime import datetime

from PedidoPienso.PedidoPiensoAgent import PedidoPiensoAgent
from PedidoPienso.test_checklist import make_full_brain_api, run_turn

# Miercoles 2 de diciembre de 2026 a las 10:00 (antes del corte de las 13:00).
MIERCOLES_10H = datetime(2026, 12, 2, 10, 0)


class TestSalida(unittest.TestCase):
    def test_cancelar_sale_aunque_el_llm_no_lo_detecte(self):
        api, calls = make_full_brain_api()
        res = run_turn(
            api, "Cancelar.", "PP_CAPTURE", [{"Granja": "los olivos", "Lineas": []}]
        )
        self.assertTrue(res["delete_conversation"])
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "PP_EXIT")
        self.assertIn("Saliendo", res["reply"])
        self.assertEqual(calls, [])


class TestFechaEntrega(unittest.TestCase):
    def fecha(self, raw):
        return PedidoPiensoAgent._compute_delivery_date(raw, now=MIERCOLES_10H)

    def test_fecha_pasada_usa_la_entrega_calculada(self):
        self.assertEqual(self.fecha("20200101"), "20261203")

    def test_hoy_usa_la_entrega_calculada(self):
        self.assertEqual(self.fecha("20261202"), "20261203")

    def test_fecha_futura_laborable_se_respeta(self):
        self.assertEqual(self.fecha("20261210"), "20261210")

    def test_sabado_pasa_a_lunes_antes_del_corte(self):
        self.assertEqual(self.fecha("20261205"), "20261207")


if __name__ == "__main__":
    unittest.main()
