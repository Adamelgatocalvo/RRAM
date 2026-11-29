"""Pruebas de los arreglos de la rama fix/revision-demo, ya integrados con main."""

import unittest

from PedidoPienso.PedidoPiensoAgent import _parse_kilos_number
from PedidoPienso.PedidoPiensoMatching import match_pienso
from PedidoPienso.test_checklist import make_full_brain_api, run_turn

PEDIDO_CON_NOMBRES = [
    {
        "Granja": "los olivos",
        "Lineas": [
            {
                "Pienso": "crecimiento 31",
                "LineasPienso": [
                    {"Kilos": "6.000", "Silo": "uno"},
                    {"Kilos": "4.000", "Silo": "dos"},
                ],
            }
        ],
    }
]


class TestKilosConPuntoDeMiles(unittest.TestCase):
    def test_formatos_de_kilos(self):
        self.assertEqual(_parse_kilos_number("10.000"), 10000.0)
        self.assertEqual(_parse_kilos_number("10,000"), 10000.0)
        self.assertEqual(_parse_kilos_number("10 000 kg"), 10000.0)
        self.assertEqual(_parse_kilos_number("8000 kilos"), 8000.0)
        self.assertEqual(_parse_kilos_number("7,5"), 7.5)
        self.assertIsNone(_parse_kilos_number("mucho"))


class TestPiensoRepetidoEnCatalogo(unittest.TestCase):
    def test_mismo_codigo_en_dos_etapas_no_es_ambiguo(self):
        catalogo = [
            {"Pienso": "CL-01", "Descripcion": "Lactacion madres", "Etapa": 1},
            {"Pienso": "CL-01", "Descripcion": "Lactacion madres", "Etapa": 2},
            {"Pienso": "CC-21", "Descripcion": "Inicio engorde", "Etapa": 1},
        ]
        self.assertEqual(match_pienso("lactacion madres", catalogo), ("CL-01", None))


class TestConfirmacionSinBucle(unittest.TestCase):
    def test_si_crea_aunque_el_llm_devuelva_nombres(self):
        api, calls = make_full_brain_api()
        t1 = run_turn(api, "10.000 kg crecimiento 31 en los olivos", "PP_CONFIRM", PEDIDO_CON_NOMBRES)
        self.assertEqual(t1["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        self.assertEqual(calls, [])

        # El LLM repite los nombres ("los olivos", "uno") en vez de los codigos ya resueltos.
        t2 = run_turn(api, "Sí", "PP_CREATE", PEDIDO_CON_NOMBRES, prev_state=t1["agent_state"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["granja"], "0009")
        self.assertEqual(sum(line["kilos"] for line in calls[0]["lines"]), 10000.0)
        self.assertNotEqual(t2["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")


class TestSalidaPorFrase(unittest.TestCase):
    def test_salir_ya_sale(self):
        api, calls = make_full_brain_api()
        res = run_turn(api, "Salir ya", "PP_CAPTURE", PEDIDO_CON_NOMBRES)
        self.assertTrue(res["delete_conversation"])
        self.assertEqual(calls, [])

    def test_dejalo_asi_en_el_resumen_no_sale(self):
        api, _ = make_full_brain_api()
        t1 = run_turn(api, "10.000 kg crecimiento 31 en los olivos", "PP_CONFIRM", PEDIDO_CON_NOMBRES)
        t2 = run_turn(
            api, "Déjalo así", "PP_CONFIRM", PEDIDO_CON_NOMBRES, prev_state=t1["agent_state"]
        )
        self.assertFalse(t2["delete_conversation"])
        self.assertNotEqual(t2["agent_state"]["ModelParms"]["Estado"], "PP_EXIT")


if __name__ == "__main__":
    unittest.main()
