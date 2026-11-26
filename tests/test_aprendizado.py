import unittest
from repositories.aprendizado_repository import (
    limpar_respostas_aprendidas_passo,
    listar_respostas_aprendidas,
    registrar_resposta_aprendida,
    remover_resposta_aprendida,
)
from repositories.cenario_repository import buscar_cenario, criar_cenario
from tests.helpers import apagar_cenario, cliente_logado, iniciar


class TestAprendizadoContínuo(unittest.TestCase):
    def setUp(self):
        self.client, self.operador_id, self.usuario = cliente_logado(nome="Operador Aprendizado")
        self.cenario_id = criar_cenario({
            "titulo": "Cenário Teste Aprendizado",
            "ordem": 9999,
            "palavras_criticas": ["análise", "prazo"],
            "fluxo": [
                {
                    "cliente": "Quando vou ter retorno da minha solicitação?",
                    "resposta_esperada": "Entendo a sua dúvida. A análise está em andamento e o prazo previsto para retorno é de até cinco dias úteis.",
                    "respostas_aceitas": [],
                    "ancoras": ["prazo", "analise"],
                    "desvios": [],
                }
            ],
            "regras": {"espera": {"ativa": True, "max": 2}},
        }, criado_por=self.operador_id)
        self.addCleanup(apagar_cenario, self.cenario_id)

    def test_registro_e_recuperacao_de_resposta_aprendida(self):
        nova_resposta = "Compreendo perfeitamente o questionamento. A análise segue dentro do prazo informado de cinco dias úteis."
        sucesso = registrar_resposta_aprendida(
            cenario_id=self.cenario_id,
            etapa=0,
            resposta=nova_resposta,
            coerencia=94.0,
            operador_id=self.operador_id,
            operador_nome="Operador Aprendizado",
        )
        self.assertTrue(sucesso)

        # 1. Deve aparecer na listagem de aprendidas
        aprendidas = listar_respostas_aprendidas(self.cenario_id, etapa=0)
        self.assertEqual(len(aprendidas), 1)
        self.assertEqual(aprendidas[0]["resposta_texto"], nova_resposta)
        self.assertEqual(aprendidas[0]["coerencia"], 94.0)

        # 2. O cenário deve ter incorporado a resposta em respostas_aceitas
        cenario_atualizado = buscar_cenario(self.cenario_id)
        self.assertIn(nova_resposta, cenario_atualizado["fluxo"][0].get("respostas_aceitas", []))

        # 3. Não deve duplicar resposta idêntica ou muito similar
        duplicada = registrar_resposta_aprendida(
            cenario_id=self.cenario_id,
            etapa=0,
            resposta=nova_resposta,
            coerencia=95.0,
        )
        self.assertFalse(duplicada)

    def test_remover_e_limpar_respostas_aprendidas(self):
        resp1 = "Entendo seu caso. A análise está no prazo regulamentar de cinco dias úteis."
        resp2 = "Compreendo a situação. O retorno da análise ocorre no prazo estimado de até cinco dias úteis."

        registrar_resposta_aprendida(self.cenario_id, 0, resp1, 92.0, self.operador_id)
        registrar_resposta_aprendida(self.cenario_id, 0, resp2, 93.0, self.operador_id)

        aprendidas = listar_respostas_aprendidas(self.cenario_id, 0)
        self.assertEqual(len(aprendidas), 2)

        # Remove individualmente a primeira (Rollback de contaminação)
        primeira_id = aprendidas[1]["id"]
        self.assertTrue(remover_resposta_aprendida(primeira_id))

        aprendidas_restantes = listar_respostas_aprendidas(self.cenario_id, 0)
        self.assertEqual(len(aprendidas_restantes), 1)

        cenario = buscar_cenario(self.cenario_id)
        self.assertNotIn(resp1, cenario["fluxo"][0].get("respostas_aceitas", []))
        self.assertIn(resp2, cenario["fluxo"][0].get("respostas_aceitas", []))

        # Limpar todas as restantes
        removidas = limpar_respostas_aprendidas_passo(self.cenario_id, 0)
        self.assertEqual(removidas, 1)

        aprendidas_final = listar_respostas_aprendidas(self.cenario_id, 0)
        self.assertEqual(len(aprendidas_final), 0)

        cenario_limpo = buscar_cenario(self.cenario_id)
        self.assertEqual(cenario_limpo["fluxo"][0].get("respostas_aceitas", []), [])


if __name__ == "__main__":
    unittest.main()
