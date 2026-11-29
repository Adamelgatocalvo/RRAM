"""Regla opcional 2: dividir peticiones de mas de 27000 kg en varios pedidos."""

import unittest

from PedidoPienso.PedidoPiensoAgent import MAX_PEDIDO_KG, MIN_PEDIDO_KG, _split_sizes
from PedidoPienso.test_checklist import make_full_brain_api, run_turn

# Granja 0009 (fixture): silos 1=12000, 2=10000, 3=8000; va por la etapa 2 (CC-31,
# minimo 18750 y maximo 35000 con Real 12700); la etapa 3 es CC-41.


def pedido(*lineas):
    return [{"Granja": "los olivos", "Lineas": list(lineas)}]


def linea(pienso, *silo_kilos):
    return {
        "Pienso": pienso,
        "LineasPienso": [{"Kilos": str(kg), "Silo": str(silo)} for silo, kg in silo_kilos],
    }


def total(call):
    return sum(line["kilos"] for line in call["lines"])


def kilos_de(call, pienso):
    return sum(line["kilos"] for line in call["lines"] if line["pienso"] == pienso)


class TestTamanos(unittest.TestCase):
    def test_tamanos_redondos(self):
        self.assertEqual(_split_sizes(40000), [20000, 20000])
        self.assertEqual(_split_sizes(35000), [18000, 17000])
        self.assertEqual(_split_sizes(53500), [27000, 26500])
        self.assertEqual(_split_sizes(60000), [20000, 20000, 20000])

    def test_siempre_entre_minimo_y_maximo(self):
        for kilos in range(27001, 200000, 777):
            sizes = _split_sizes(float(kilos))
            self.assertAlmostEqual(sum(sizes), kilos, places=3)
            for size in sizes:
                self.assertGreaterEqual(size, MIN_PEDIDO_KG, kilos)
                self.assertLessEqual(size, MAX_PEDIDO_KG, kilos)


class TestFlujoDivision(unittest.TestCase):
    def confirmar(self, api, lista):
        t1 = run_turn(api, "30 toneladas", "PP_CONFIRM", lista)
        t2 = run_turn(
            api, "Sí", "PP_CREATE", t1["agent_state"]["ModelParms"]["Pedido"],
            prev_state=t1["agent_state"],
        )
        return t1, t2

    def test_30000_kg_se_crean_dos_pedidos_validos(self):
        api, calls = make_full_brain_api()
        lista = pedido(linea("CC-31", (1, 12000), (2, 10000)), linea("CC-41", (3, 8000)))
        t1, t2 = self.confirmar(api, lista)

        self.assertEqual(t1["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        self.assertIn("En 2 pedidos:", t1["reply"])
        self.assertIn("1) 15000 kg", t1["reply"])
        self.assertIn("2) 15000 kg", t1["reply"])
        self.assertIn("2 pedidos", t1["voice_reply"])
        for line in t1["reply"].split("\n"):
            self.assertLessEqual(len(line), 16, line)

        self.assertEqual(len(calls), 2)
        self.assertEqual([total(c) for c in calls], [15000.0, 15000.0])
        for call in calls:
            self.assertEqual(call["granja"], "0009")
            self.assertEqual(call["lote_granja"], "03")
            self.assertEqual(call["fecha_pedido"], calls[0]["fecha_pedido"])
        self.assertTrue(t2["delete_conversation"])
        self.assertIn("2 pedidos", t2["reply"])

    def test_reparto_proporcional_si_en_orden_no_cumple_etapas(self):
        # En orden, el 2.º pedido solo llevaria CC-41 y la etapa 2 no llegaria al minimo.
        api, calls = make_full_brain_api()
        lista = pedido(linea("CC-31", (1, 12000), (3, 2000)), linea("CC-41", (2, 10000), (3, 4000)))
        _, t2 = self.confirmar(api, lista)

        self.assertEqual(len(calls), 2, t2["reply"])
        for call in calls:
            self.assertEqual(total(call), 14000.0)
            self.assertEqual(kilos_de(call, "CC-31"), 7000.0)

    def test_imposible_de_dividir_se_rechaza(self):
        # Solo 10000 kg de CC-31: ningun reparto deja la etapa 2 completa en los dos pedidos.
        api, calls = make_full_brain_api()
        lista = pedido(linea("CC-31", (1, 10000)), linea("CC-41", (2, 10000), (3, 8000)))
        res = run_turn(api, "28 toneladas", "PP_CONFIRM", lista)
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertIn("No puedo dividir", res["reply"])
        self.assertEqual(calls, [])

    def test_silos_se_validan_sobre_el_total(self):
        api, calls = make_full_brain_api()
        lista = pedido(linea("CC-31", (1, 20000), (2, 10000)))
        res = run_turn(api, "30 toneladas", "PP_CONFIRM", lista)
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertIn("Silo 1", res["reply"])
        self.assertEqual(calls, [])

    def test_llm_divide_por_su_cuenta_y_se_juntan(self):
        api, calls = make_full_brain_api()
        lista = pedido(linea("CC-31", (1, 12000))) + pedido(
            linea("CC-31", (2, 10000)), linea("CC-41", (3, 8000))
        )
        t1, _ = self.confirmar(api, lista)
        self.assertIn("Total 30000 kg", t1["reply"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(sum(total(c) for c in calls), 30000.0)

    def test_fallo_en_el_segundo_no_duplica(self):
        api, calls = make_full_brain_api()
        original = api["create_pedido"]

        def create_pedido(**kwargs):
            if calls:
                raise RuntimeError("brain caido")
            return original(**kwargs)

        api["create_pedido"] = create_pedido
        lista = pedido(linea("CC-31", (1, 12000), (2, 10000)), linea("CC-41", (3, 8000)))
        _, t2 = self.confirmar(api, lista)
        self.assertEqual(len(calls), 1)
        self.assertIn("Falló el pedido", t2["reply"])
        self.assertTrue(t2["delete_conversation"])
        self.assertEqual(t2["agent_state"]["ModelParms"]["Pedido"], [])

    def test_hasta_27000_sigue_siendo_un_pedido(self):
        api, calls = make_full_brain_api()
        lista = pedido(linea("CC-31", (1, 12000), (2, 10000)), linea("CC-41", (3, 5000)))
        t1, _ = self.confirmar(api, lista)
        self.assertNotIn("pedidos:", t1["reply"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(total(calls[0]), 27000.0)


if __name__ == "__main__":
    unittest.main()
