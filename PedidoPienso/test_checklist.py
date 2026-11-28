import unittest

from PedidoPienso.PedidoPiensoAgent import PedidoPiensoAgent


def make_full_brain_api():
    created_calls = []
    farms = [
        {"Granja": "0009", "Nombre": "Los Olivos", "TipoGranja": "ENGORDE", "Localidad": "Lleida", "Vigente": True},
        {"Granja": "0019", "Nombre": "Los Alamos", "TipoGranja": "ENGORDE", "Localidad": "Alcarras", "Vigente": True},
        {"Granja": "0005", "Nombre": "El Pinar", "TipoGranja": "MADRES", "Localidad": "Tarragona", "Vigente": False},
    ]
    lots = {
        "0009": [{"Granja": "0009", "Lote": "03", "Estado": True}],
        "0019": [
            {"Granja": "0019", "Lote": "01", "Estado": True},
            {"Granja": "0019", "Lote": "02", "Estado": True},
        ],
        "0005": [{"Granja": "0005", "Lote": "01", "Estado": True}],
    }
    silos = {
        "0009": [
            {"Granja": "0009", "Silo": 1, "Capacidad": 12000},
            {"Granja": "0009", "Silo": 2, "Capacidad": 10000},
            {"Granja": "0009", "Silo": 3, "Capacidad": 8000},
        ],
        "0019": [{"Granja": "0019", "Silo": 1, "Capacidad": 20000}],
    }
    programs = {
        "0009": {
            "program_type": "ENGORDE",
            "rows": [
                {"Granja": "0009", "Etapa": 1, "Pienso": "CC-21", "Prevista": 20000, "Real": 20000, "DesvioInf": 25, "Desvio": 40},
                {"Granja": "0009", "Etapa": 2, "Pienso": "CC-31", "Prevista": 25000, "Real": 12700, "DesvioInf": 25, "Desvio": 40},
                {"Granja": "0009", "Etapa": 3, "Pienso": "CC-41", "Prevista": 30000, "Real": 0, "DesvioInf": 25, "Desvio": 40},
            ],
        },
        "0019": {
            "program_type": "ENGORDE",
            "rows": [
                {"Granja": "0019", "Etapa": 1, "Pienso": "CC-21", "Prevista": 20000, "Real": 5000, "DesvioInf": 25, "Desvio": 40},
            ],
        },
    }
    piensos = [
        {"Pienso": "CC-21", "Descripcion": "Inicio engorde", "Principal": True, "Medicado": False, "Etapa": 1},
        {"Pienso": "CC-31", "Descripcion": "Crecimiento engorde", "Principal": True, "Medicado": False, "Etapa": 2},
        {"Pienso": "CC-41", "Descripcion": "Final engorde", "Principal": True, "Medicado": False, "Etapa": 3},
    ]

    def create_pedido(**kwargs):
        created_calls.append(kwargs)
        return {"pedido": {"pedido_id": 999, **kwargs}}

    api = {
        "get_farms": lambda vigente_only=True: {"farms": [f for f in farms if f["Vigente"]] if vigente_only else farms},
        "get_farm_lots": lambda g: {"lots": lots.get(g, [])},
        "get_farm_silos": lambda g: {"silos": silos.get(g, [])},
        "get_farm_program": lambda g: {"program": programs[g]},
        "get_piensos": lambda: {"piensos": piensos},
        "create_pedido": create_pedido,
    }
    return api, created_calls


def run_turn(api, user_text, llm_estado, pedido_list, prev_state=None):
    agent = PedidoPiensoAgent(
        payload={"user_text": user_text, "previous_state": prev_state},
        brain_api=api,
    )
    agent.set_llm_response(
        {
            "ModelName": "PedidoPienso",
            "ModelParms": {"Pedido": pedido_list, "Estado": llm_estado, "Validado": "No"},
            "Message_text": "",
            "Message_voice": "",
        }
    )
    agent.validateResponse()
    agent.processResponse()
    return agent.build_result()


class TestChecklistOficial6Pruebas(unittest.TestCase):
    def test_1_granja_no_vigente(self):
        api, calls = make_full_brain_api()
        res = run_turn(api, "granja el pinar", "PP_CAPTURE", [{"Granja": "el pinar", "Lineas": []}])
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertIn("no está vigente", res["reply"])
        self.assertEqual(calls, [])

    def test_2_varios_lotes_activos(self):
        api, calls = make_full_brain_api()
        res = run_turn(api, "granja los alamos", "PP_CAPTURE", [{"Granja": "los alamos", "Lineas": []}])
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertIn("01", res["reply"])
        self.assertIn("02", res["reply"])
        self.assertEqual(calls, [])

    def test_3_silo_lleno(self):
        api, calls = make_full_brain_api()
        res = run_turn(
            api,
            "12000 kg CC-31 silo 2 granja los olivos",
            "PP_CONFIRM",
            [{"Granja": "los olivos", "Lineas": [{"Pienso": "crecimiento 31", "LineasPienso": [{"Kilos": "12000", "Silo": "dos"}]}]}],
        )
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertIn("capacidad", res["reply"].lower() + " " + res["voice_reply"].lower())
        self.assertEqual(calls, [])

    def test_4_etapa_incorrecta(self):
        api, calls = make_full_brain_api()
        res = run_turn(
            api,
            "8000 kg CC-21 silo 1 granja los olivos",
            "PP_CONFIRM",
            [{"Granja": "los olivos", "Lineas": [{"Pienso": "CC-21", "LineasPienso": [{"Kilos": "8000", "Silo": "1"}]}]}],
        )
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertIn("no esta disponible", res["reply"].lower())
        self.assertEqual(calls, [])

    def test_5_menos_de_5000_kg(self):
        api, calls = make_full_brain_api()
        res = run_turn(
            api,
            "3000 kg CC-31 silo 1 granja los olivos",
            "PP_CONFIRM",
            [{"Granja": "los olivos", "Lineas": [{"Pienso": "CC-31", "LineasPienso": [{"Kilos": "3000", "Silo": "1"}]}]}],
        )
        self.assertEqual(res["agent_state"]["ModelParms"]["Estado"], "PP_CAPTURE")
        self.assertIn("5000", res["reply"])
        self.assertEqual(calls, [])

    def test_6_pedido_valido_y_confirmado(self):
        api, calls = make_full_brain_api()
        t1 = run_turn(
            api,
            "10000 kg crecimiento 31, 6000 silo uno y 4000 silo dos en los olivos",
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
        self.assertEqual(t1["agent_state"]["ModelParms"]["Estado"], "PP_CONFIRM")
        self.assertEqual(calls, [])

        t2 = run_turn(
            api,
            "Sí, confirma",
            "PP_CREATE",
            t1["agent_state"]["ModelParms"]["Pedido"],
            prev_state=t1["agent_state"],
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["granja"], "0009")
        self.assertEqual(calls[0]["lote_granja"], "03")
        self.assertEqual(calls[0]["observaciones"], "Urgente")
        self.assertEqual(
            calls[0]["lines"],
            [
                {"pienso": "CC-31", "kilos": 6000.0, "silo": "1"},
                {"pienso": "CC-31", "kilos": 4000.0, "silo": "2"},
            ],
        )
        self.assertTrue(t2["delete_conversation"])


if __name__ == "__main__":
    unittest.main()
