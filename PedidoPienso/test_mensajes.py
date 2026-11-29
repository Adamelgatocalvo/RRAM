import unittest

from PedidoPienso.PedidoPiensoMatching import match_farm, match_pienso
from PedidoPienso.test_checklist import make_full_brain_api, run_turn

# La burbuja del chat del reloj muestra 16 letras por linea.
SCREEN_CHARS = 16


def lines_of(text):
    return text.split("\n")


class TestMensajesCortos(unittest.TestCase):
    def assertFitsScreen(self, text, max_lines):
        lines = lines_of(text)
        self.assertLessEqual(len(lines), max_lines, text)
        for line in lines:
            self.assertLessEqual(len(line), SCREEN_CHARS, f"{line!r} en:\n{text}")

    def test_resumen_una_dato_por_linea(self):
        api, _ = make_full_brain_api()
        res = run_turn(
            api,
            "x",
            "PP_CONFIRM",
            [
                {
                    "Granja": "los olivos",
                    "Lineas": [
                        {
                            "Pienso": "crecimiento 31",
                            "LineasPienso": [
                                {"Kilos": "6000", "Silo": "uno"},
                                {"Kilos": "4000", "Silo": "dos"},
                            ],
                        }
                    ],
                    "Observaciones": "Urgente",
                }
            ],
        )
        self.assertFitsScreen(res["reply"], 10)
        self.assertTrue(res["reply"].endswith("¿Confirmo?"))
        self.assertIn("Silo 1: 6000 kg", res["reply"])
        self.assertIn("Total 10000 kg", res["reply"])

    def test_errores_caben_en_pantalla(self):
        api, _ = make_full_brain_api()
        casos = [
            ("PP_CAPTURE", [{"Granja": "el pinar", "Lineas": []}]),
            ("PP_CAPTURE", [{"Granja": "los alamos", "Lineas": []}]),
            ("PP_CONFIRM", [{"Granja": "los olivos", "Lineas": [{"Pienso": "CC-31", "LineasPienso": [{"Kilos": "12000", "Silo": "2"}]}]}]),
            ("PP_CONFIRM", [{"Granja": "los olivos", "Lineas": [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "8000", "Silo": "1"}]}]}]),
            ("PP_CONFIRM", [{"Granja": "los olivos", "Lineas": [{"Pienso": "CC-31", "LineasPienso": [{"Kilos": "3000", "Silo": "1"}]}]}]),
            ("PP_CAPTURE", [{"Granja": "los olivos", "Lineas": []}]),
        ]
        for estado, pedido in casos:
            res = run_turn(api, "x", estado, pedido)
            self.assertFitsScreen(res["reply"], 5)


class TestMatchingNoEligePorElUsuario(unittest.TestCase):
    def test_granjas_empatadas_pregunta(self):
        api, _ = make_full_brain_api()
        farm, error = match_farm("los", api)
        self.assertIsNone(farm)
        self.assertIn("0009", error)
        self.assertIn("0019", error)

    def test_granja_clara_se_resuelve(self):
        api, _ = make_full_brain_api()
        self.assertEqual(match_farm("los olivos", api)[0]["Granja"], "0009")
        self.assertEqual(match_farm("granja 19", api)[0]["Granja"], "0019")

    def test_pienso_ambiguo_pregunta(self):
        api, _ = make_full_brain_api()
        catalogo = api["get_piensos"]()["piensos"]
        code, error = match_pienso("engorde", catalogo)
        self.assertIsNone(code)
        self.assertIn("CC-21", error)
        self.assertEqual(match_pienso("crecimiento 31", catalogo)[0], "CC-31")


if __name__ == "__main__":
    unittest.main()
