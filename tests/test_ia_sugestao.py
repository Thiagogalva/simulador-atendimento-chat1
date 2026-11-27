import json
import unittest
from unittest import mock

import config
from app import app
from services.ia_sugestao_service import (
    IAIndisponivelErro,
    ia_disponivel,
    status_ia,
    sugerir_calibracao_passo,
)
from tests.helpers import token_csrf
from tests.test_cenarios import supervisor


class TestIASugestao(unittest.TestCase):
    def test_status_ia_sem_configuracao(self):
        with mock.patch.object(config, "LLM_API_KEY", ""), \
             mock.patch.object(config, "GEMINI_API_KEY", ""), \
             mock.patch.object(config, "LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"):
            self.assertFalse(ia_disponivel())
            st = status_ia()
            self.assertFalse(st["disponivel"])
            self.assertFalse(st["tem_chave"])
            self.assertEqual(st["provedor"], "Gemini")

    def test_status_ia_com_gemini_key(self):
        with mock.patch.object(config, "LLM_API_KEY", "chave-gemini-teste"), \
             mock.patch.object(config, "GEMINI_API_KEY", "chave-gemini-teste"), \
             mock.patch.object(config, "LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"), \
             mock.patch.object(config, "LLM_MODEL", "gemini-1.5-flash"):
            self.assertTrue(ia_disponivel())
            st = status_ia()
            self.assertTrue(st["disponivel"])
            self.assertTrue(st["tem_chave"])
            self.assertEqual(st["modelo"], "gemini-1.5-flash")
            self.assertEqual(st["provedor"], "Gemini")

    def test_sugerir_sem_configuracao_lanca_erro(self):
        with mock.patch.object(config, "LLM_API_KEY", ""), \
             mock.patch.object(config, "GEMINI_API_KEY", ""):
            with self.assertRaises(IAIndisponivelErro) as ctx:
                sugerir_calibracao_passo("Cesta", "Cobrança indevida", "Vou verificar")
            self.assertEqual(ctx.exception.motivo, "nao_configurado")

    @mock.patch("services.ia_sugestao_service._chamar_api_chat")
    def test_sugerir_calibracao_passo_processa_json(self, mock_chat):
        mock_chat.return_value = json.dumps({
            "respostas_aceitas": [
                "Compreendo seu questionamento. Vou analisar a cobrança da cesta de serviços.",
                "Entendo sua dúvida. Vamos verificar o pacote contratado e as opções de estorno."
            ],
            "ancoras": ["cesta de serviços", "análise", "estorno"],
            "desvios": [
                {
                    "descricao": "Negou a existência de serviços essenciais gratuitos",
                    "tipo_gatilho": "termos_proibidos",
                    "termos": ["não tem gratuito", "obrigatório pagar cesta"],
                    "reforco_cliente": "Mas o Banco Central não garante serviços essenciais gratuitos?",
                    "reorientacao_esperada": "Você tem razão. O banco oferece o pacote de Serviços Essenciais sem custo.",
                    "fonte": "Resolução CMN nº 3.919/2010"
                }
            ]
        })

        with mock.patch.object(config, "LLM_API_KEY", "chave-teste"):
            resultado = sugerir_calibracao_passo(
                "Tarifa / cesta de serviços",
                "Cobraram tarifa de cesta de serviços sem meu consentimento.",
                "Entendo a situação. Vou verificar a cobrança."
            )

            self.assertTrue(resultado["sucesso"])
            self.assertEqual(len(resultado["respostas_aceitas"]), 2)
            self.assertEqual(len(resultado["ancoras"]), 3)
            self.assertIn("cesta de serviços", resultado["ancoras"])
            self.assertEqual(len(resultado["desvios"]), 1)
            self.assertEqual(resultado["desvios"][0]["gatilho"]["tipo"], "termos_proibidos")
            self.assertIn("não tem gratuito", resultado["desvios"][0]["gatilho"]["termos"])


class TestIASugestaoRotas(unittest.TestCase):
    def setUp(self):
        self.s, _ = supervisor()

    def test_status_ia_endpoint(self):
        with mock.patch.object(config, "LLM_API_KEY", "chave-teste"):
            res = self.s.get("/supervisor/calibrador/status-ia")
            self.assertEqual(res.status_code, 200)
            dados = res.get_json()
            self.assertTrue(dados["disponivel"])
            self.assertEqual(dados["modelo"], config.LLM_MODEL)

    def test_sugerir_ia_sem_configuracao_retorna_400(self):
        with mock.patch.object(config, "LLM_API_KEY", ""), \
             mock.patch.object(config, "GEMINI_API_KEY", ""):
            csrf = token_csrf(self.s)
            res = self.s.post("/supervisor/calibrador/sugerir-ia", json={
                "cenario_titulo": "Tarifa",
                "cliente_fala": "Cobraram indevidamente",
                "resposta_base": "Vou verificar"
            }, headers={"X-CSRFToken": csrf})
            self.assertEqual(res.status_code, 400)
            dados = res.get_json()
            self.assertFalse(dados["sucesso"])
            self.assertEqual(dados["motivo"], "nao_configurado")
            self.assertIn("GEMINI_API_KEY", dados["erro"])

    @mock.patch("services.ia_sugestao_service._chamar_api_chat")
    def test_sugerir_ia_sucesso(self, mock_chat):
        mock_chat.return_value = json.dumps({
            "respostas_aceitas": ["Compreendo perfeitamente o ocorrido."],
            "ancoras": ["análise", "prazo"],
            "desvios": []
        })

        with mock.patch.object(config, "LLM_API_KEY", "chave-valida"):
            csrf = token_csrf(self.s)
            res = self.s.post("/supervisor/calibrador/sugerir-ia", json={
                "cenario_titulo": "Tarifa",
                "cliente_fala": "Cobraram indevidamente",
                "resposta_base": "Vou verificar"
            }, headers={"X-CSRFToken": csrf})
            self.assertEqual(res.status_code, 200)
            dados = res.get_json()
            self.assertTrue(dados["sucesso"])
            self.assertEqual(dados["respostas_aceitas"], ["Compreendo perfeitamente o ocorrido."])
            self.assertEqual(dados["ancoras"], ["análise", "prazo"])
