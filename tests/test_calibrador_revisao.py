import json
import re
import shutil
import subprocess
import unittest
from unittest import mock

from data.base_atendimentos import BASE_ATENDIMENTOS
from database.connection import get_connection
from repositories.cenario_repository import buscar_cenario, listar_cenarios
from services.calibrador_service import (
    avaliar_resposta_processo,
    extrair_ancoras,
    termo_presente,
    validar_passo_calibrado,
)
from services.semantica_service import conceitos
from services.texto_service import PALAVRAS_CRITICAS
from tests.helpers import apagar_cenario, cliente_logado, iniciar, post_form
from tests.test_cenarios import (
    CLIENTE_1,
    CLIENTE_2,
    RESPOSTA_1,
    RESPOSTA_2,
    criar_via_formulario,
    dados_cenario,
    supervisor,
)

ROTA_SALVAR = "/supervisor/calibrador/salvar-passo"
ROTA_EXTRAIR = "/supervisor/calibrador/extrair-ancoras"
ROTA_SIMULAR = "/supervisor/calibrador/simular-resposta"


def passo_ok(**mudancas):
    passo = {
        "cliente": CLIENTE_1,
        "resposta_esperada": RESPOSTA_1,
        "respostas_aceitas": ["Compreendo. Vou verificar a tokenizacao do cartao e retorno com o prazo."],
        "ancoras": ["tokenizacao", "prazo"],
        "desvios": [{
            "id": "d1", "descricao": "Não citou o prazo",
            "gatilho": {"tipo": "ancora_faltante", "termos_faltantes": ["prazo"]},
            "reforco_cliente": "E em quanto tempo isso fica pronto?",
            "reorientacao_esperada": "O prazo previsto para a conclusão é de até dois dias úteis.",
        }],
    }
    passo.update(mudancas)
    return passo


# ---------------------------------------------------------------- 1) âncoras por conceito

class AncorasPorConceito(unittest.TestCase):
    def test_palavra_digitada_a_mao_em_grupo_de_sinonimos_e_reconhecida(self):
        casos = [("prazo", "O prazo previsto é de até 72 horas."),
                 ("retorno", "Entro em contato com o retorno em breve."),
                 ("prazo", "O período estimado é de 72 horas."),        # sinônimo
                 ("análise", "Vou fazer a análise do seu caso."),
                 ("cpf", "Me confirme o seu CPF, por favor.")]
        for termo, frase in casos:
            self.assertTrue(termo_presente(termo, conceitos(frase)), (termo, frase))

    def test_termo_ausente_continua_ausente(self):
        self.assertFalse(termo_presente("prazo", conceitos("Vou verificar a sua situação agora.")))
        self.assertFalse(termo_presente("retorno", conceitos("O bloqueio é cautelar.")))
        self.assertFalse(termo_presente("cpf", conceitos("Me confirme o seu nome completo.")))

    def test_termo_com_varias_palavras_exige_todas(self):
        self.assertTrue(termo_presente("bloqueio cautelar", conceitos("Houve um bloqueio cautelar na sua conta.")))
        self.assertFalse(termo_presente("bloqueio cautelar", conceitos("Houve um bloqueio na sua conta.")))

    def test_ancora_no_formato_de_conceito_extraido_continua_valendo(self):
        self.assertTrue(termo_presente("bloquei", conceitos("O bloqueio é cautelar.")))
        self.assertTrue(termo_presente("period", conceitos("O prazo é de 72 horas.")))

    def test_desvio_por_ancora_faltante_so_dispara_quando_falta(self):
        passo = {"resposta_esperada": RESPOSTA_1, "desvios": [{
            "id": "d", "gatilho": {"tipo": "ancora_faltante", "termos_faltantes": ["prazo"]},
            "reforco_cliente": "e o prazo?"}]}
        com = avaliar_resposta_processo("O prazo previsto é de até 72 horas.", passo)
        sem = avaliar_resposta_processo("Vou verificar o seu caso agora mesmo.", passo)
        self.assertIsNone(com["desvio_disparado"])
        self.assertIsNotNone(sem["desvio_disparado"])

    def test_ancoras_extraidas_sao_atendidas_pela_propria_resposta_em_todos_os_passos(self):
        for at in BASE_ATENDIMENTOS:
            for passo in at["fluxo"]:
                ancoras = extrair_ancoras([passo["resposta_esperada"]])
                r = avaliar_resposta_processo(passo["resposta_esperada"],
                                              {"resposta_esperada": passo["resposta_esperada"], "ancoras": ancoras})
                self.assertEqual(r["ancoras_faltantes"], [], passo["resposta_esperada"])

    def test_palavras_criticas_digitadas_a_mao_sao_reconhecidas_nos_cenarios_base(self):
        for at in BASE_ATENDIMENTOS:
            for palavra in PALAVRAS_CRITICAS.get(at["titulo"].lower(), []):
                for passo in at["fluxo"]:
                    if palavra.lower() in passo["resposta_esperada"].lower():
                        self.assertTrue(termo_presente(palavra, conceitos(passo["resposta_esperada"])), palavra)


# ---------------------------------------------------------------- 2) edição preserva a calibração

class EdicaoPreservaCalibracao(unittest.TestCase):
    def setUp(self):
        self.s, _ = supervisor()
        self.cenario = criar_via_formulario(self.s, self)
        r = self.s.post(ROTA_SALVAR, json={"cenario_id": self.cenario["id"], "passo_idx": 0, "passo": passo_ok()})
        self.assertEqual(r.status_code, 200, r.get_json())

    def _editar(self, **mudancas):
        base = dados_cenario(titulo=self.cenario["titulo"], espera_ativa="1", espera_max="2")
        base.update(mudancas)
        return post_form(self.s, f"/supervisor/cenarios/{self.cenario['id']}", base, follow_redirects=True)

    def _passo0(self):
        return buscar_cenario(self.cenario["id"])["fluxo"][0]

    def test_a_calibracao_existe_antes_de_editar(self):
        self.assertEqual(self._passo0()["ancoras"], ["tokenizacao", "prazo"])

    def test_editar_o_titulo_nao_apaga_a_calibracao(self):
        r = self._editar(titulo=self.cenario["titulo"] + " editado")
        self.assertEqual(r.status_code, 200)
        passo = self._passo0()
        self.assertEqual(passo["ancoras"], ["tokenizacao", "prazo"])
        self.assertEqual(passo["desvios"][0]["reforco_cliente"], "E em quanto tempo isso fica pronto?")
        self.assertEqual(len(passo["respostas_aceitas"]), 1)
        self.assertNotIn("calibração", r.get_data(as_text=True).lower().split("cenário salvo")[1][:400])

    def test_trocar_a_ordem_dos_passos_mantem_a_calibracao_do_passo_certo(self):
        self._editar(cliente=[CLIENTE_2, CLIENTE_1], resposta=[RESPOSTA_2, RESPOSTA_1])
        fluxo = buscar_cenario(self.cenario["id"])["fluxo"]
        self.assertEqual(fluxo[1]["cliente"], CLIENTE_1)
        self.assertEqual(fluxo[1]["ancoras"], ["tokenizacao", "prazo"])
        self.assertNotIn("ancoras", fluxo[0])

    def test_resposta_esperada_alterada_mantem_mas_avisa(self):
        r = self._editar(resposta=[RESPOSTA_1 + " Obrigado pela paciência.", RESPOSTA_2])
        self.assertIn("Revise a calibração", r.get_data(as_text=True))
        self.assertEqual(self._passo0()["ancoras"], ["tokenizacao", "prazo"])

    def test_fala_do_cliente_alterada_remove_e_avisa(self):
        r = self._editar(cliente=[CLIENTE_1 + " Podem ajudar?", CLIENTE_2])
        self.assertIn("calibração do passo", r.get_data(as_text=True))
        self.assertNotIn("ancoras", self._passo0())

    def test_passo_excluido_remove_e_avisa(self):
        r = self._editar(cliente=[CLIENTE_2], resposta=[RESPOSTA_2])
        self.assertIn("foi removida", r.get_data(as_text=True))
        self.assertEqual(len(buscar_cenario(self.cenario["id"])["fluxo"]), 1)

    def test_simulacao_nova_usa_a_calibracao_mantida(self):
        self._editar(titulo=self.cenario["titulo"] + " v2")
        iniciar(self.s, "treino")
        n = len(BASE_ATENDIMENTOS)
        r = self.s.post("/responder", json={"id": n, "resposta": "Vou verificar a tokenizacao do seu cartao agora mesmo."})
        d = r.get_json()
        self.assertIn("E em quanto tempo isso fica pronto?", [m["texto"] for m in d["mensagens"] if m["tipo"] == "cliente"][-1])


# ---------------------------------------------------------------- 3) validação e robustez

class ValidacaoDoPasso(unittest.TestCase):
    def setUp(self):
        self.s, _ = supervisor()
        self.cenario = criar_via_formulario(self.s, self)
        self.antes = buscar_cenario(self.cenario["id"])["fluxo"]

    def _salvar(self, passo, idx=0, cenario_id=None):
        return self.s.post(ROTA_SALVAR, json={"cenario_id": self.cenario["id"] if cenario_id is None else cenario_id,
                                              "passo_idx": idx, "passo": passo})

    def _inalterado(self):
        self.assertEqual(buscar_cenario(self.cenario["id"])["fluxo"], self.antes)
        c, _, _ = cliente_logado()
        self.assertEqual(post_form(c, "/iniciar", {"modo": "treino"}).status_code, 303)  # simulações seguem funcionando

    def test_passos_invalidos_sao_recusados_sem_erro_500(self):
        longo = "x" * 600
        casos = {
            "objeto sem as chaves": {"lixo": 1},
            "sem resposta esperada": {"cliente": CLIENTE_1},
            "fala curta": passo_ok(cliente="oi"),
            "resposta esperada vazia": passo_ok(resposta_esperada="   "),
            "resposta esperada longa": passo_ok(resposta_esperada=longo),
            "cliente não é texto": passo_ok(cliente=123),
            "âncoras não é lista": passo_ok(ancoras="prazo"),
            "âncoras demais": passo_ok(ancoras=[f"termo{i}" for i in range(16)]),
            "âncora longa": passo_ok(ancoras=["x" * 41]),
            "âncora não é texto": passo_ok(ancoras=[1, 2]),
            "aceitas com não-texto": passo_ok(respostas_aceitas=[{"a": 1}]),
            "desvios não é lista": passo_ok(desvios="x"),
            "desvio sem reforço": passo_ok(desvios=[{"gatilho": {"tipo": "ancora_faltante", "termos_faltantes": ["a"]}}]),
            "gatilho inválido": passo_ok(desvios=[{"gatilho": {"tipo": "hack"}, "reforco_cliente": "reforço qualquer"}]),
            "gatilho sem termos": passo_ok(desvios=[{"gatilho": {"tipo": "ancora_faltante", "termos_faltantes": []},
                                                      "reforco_cliente": "reforço qualquer"}]),
            "desvios demais": passo_ok(desvios=[passo_ok()["desvios"][0]] * 11),
            "desvio não é objeto": passo_ok(desvios=["texto"]),
            "lista no lugar do passo": [1, 2],
            "nulo": None,
        }
        for nome, passo in casos.items():
            r = self._salvar(passo)
            self.assertEqual(r.status_code, 400, f"{nome}: {r.get_data(as_text=True)[:150]}")
            self.assertIn("erro", r.get_json(), nome)
        self._inalterado()

    def test_ids_invalidos_sao_recusados(self):
        for idx in ("0", True, 1.5, None, [0], -1, 99):
            self.assertEqual(self._salvar(passo_ok(), idx=idx).status_code, 400, repr(idx))
        for cid in ("abc", None, True, [], 1.5):
            r = self.s.post(ROTA_SALVAR, json={"cenario_id": cid, "passo_idx": 0, "passo": passo_ok()})
            self.assertEqual(r.status_code, 400, repr(cid))
        self.assertEqual(self._salvar(passo_ok(), cenario_id=99999999).status_code, 404)
        self._inalterado()

    def test_corpo_que_nao_e_json_objeto(self):
        for corpo in ("texto", "[1,2]", "null", ""):
            r = self.s.post(ROTA_SALVAR, data=corpo, content_type="application/json")
            self.assertEqual(r.status_code, 400, repr(corpo))
        self._inalterado()

    def test_passo_valido_e_salvo_e_so_com_chaves_conhecidas(self):
        passo = passo_ok(extra="lixo", ancoras=["  tokenizacao ", "tokenizacao", "prazo", ""])
        passo["desvios"][0]["extra"] = "lixo"
        passo["desvios"][0]["id"] = "id inválido com espaço!"
        r = self._salvar(passo)
        self.assertEqual(r.status_code, 200, r.get_json())
        salvo = buscar_cenario(self.cenario["id"])["fluxo"][0]
        self.assertNotIn("extra", salvo)
        self.assertNotIn("extra", salvo["desvios"][0])
        self.assertEqual(salvo["ancoras"], ["tokenizacao", "prazo"])        # aparado e sem repetição
        self.assertEqual(salvo["desvios"][0]["id"], "desvio_0")             # id inválido foi substituído
        self.assertEqual(set(salvo), {"cliente", "resposta_esperada", "respostas_aceitas", "ancoras", "desvios"})

    def test_passo_minimo_sem_calibracao_tambem_e_aceito(self):
        self.assertEqual(self._salvar({"cliente": CLIENTE_1, "resposta_esperada": RESPOSTA_1}).status_code, 200)
        self.assertEqual(buscar_cenario(self.cenario["id"])["fluxo"][0], {"cliente": CLIENTE_1, "resposta_esperada": RESPOSTA_1})

    def test_gatilhos_de_outros_tipos(self):
        for gatilho in ({"tipo": "termos_proibidos", "termos": ["garanto", "5 dias"]},
                        {"tipo": "exemplo_ruim", "exemplo": "Isso não é problema meu, já falei."}):
            desvio = {"gatilho": gatilho, "reforco_cliente": "Como assim?"}
            self.assertEqual(self._salvar(passo_ok(desvios=[desvio])).status_code, 200, gatilho)

    def test_rotas_auxiliares_validam_a_entrada(self):
        for corpo in ({}, {"respostas": "texto"}, {"respostas": []}, {"respostas": [1]}, {"respostas": ["a"] * 21},
                      {"respostas": ["   "]}):
            self.assertEqual(self.s.post(ROTA_EXTRAIR, json=corpo).status_code, 400, repr(corpo))
        ok = self.s.post(ROTA_EXTRAIR, json={"respostas": [RESPOSTA_1]})
        self.assertEqual(ok.status_code, 200)
        self.assertTrue(ok.get_json()["ancoras"])

        for corpo in ({}, {"resposta_teste": "", "passo": passo_ok()}, {"resposta_teste": "x" * 1001, "passo": passo_ok()},
                      {"resposta_teste": "ok", "passo": {"lixo": 1}}, {"resposta_teste": 5, "passo": passo_ok()}):
            self.assertEqual(self.s.post(ROTA_SIMULAR, json=corpo).status_code, 400, repr(corpo)[:60])
        ok = self.s.post(ROTA_SIMULAR, json={"resposta_teste": "Vou verificar o seu caso agora.", "passo": passo_ok()})
        self.assertEqual(ok.status_code, 200)
        self.assertIn(ok.get_json()["status"], ("reforco", "avancar", "repetir"))

    def test_validador_direto(self):
        limpo, erros = validar_passo_calibrado(passo_ok())
        self.assertEqual(erros, [])
        self.assertEqual(limpo["cliente"], CLIENTE_1)
        self.assertEqual(validar_passo_calibrado("x")[1], ["O passo deve ser um objeto."])


class CenarioInvalidoNaoDerrubaSimulacoes(unittest.TestCase):
    def _inserir_cenario_quebrado(self, fluxo_json, titulo):
        conn = get_connection()
        novo_id = conn.cursor().inserir(
            "INSERT INTO cenarios (titulo, fluxo_json, palavras_criticas_json, ativo, ordem, criado_em, atualizado_em) "
            "VALUES (?, ?, '[]', 1, 9999, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')",
            (titulo, fluxo_json))
        conn.commit()
        conn.close()
        self.addCleanup(apagar_cenario, novo_id)
        return novo_id

    def test_cenarios_quebrados_sao_ignorados_nas_simulacoes(self):
        self._inserir_cenario_quebrado(json.dumps([{"x": 1}]), "Quebrado sem chaves")
        self._inserir_cenario_quebrado("isso nao e json", "Quebrado texto solto")
        self._inserir_cenario_quebrado("[]", "Quebrado vazio")
        validos = [c for c in listar_cenarios(apenas_ativos=True) if c["valido"]]

        c, _, _ = cliente_logado()
        self.assertEqual(post_form(c, "/iniciar", {"modo": "treino"}).status_code, 303)
        pagina = c.get("/simulacao").get_data(as_text=True)
        dados = json.loads(re.search(r"let dados = (.*?);\nlet atual", pagina, re.S).group(1))
        self.assertEqual(len(dados), len(validos))
        self.assertNotIn("Quebrado", " ".join(d["titulo"] for d in dados))

    def test_lista_de_cenarios_sinaliza_o_roteiro_invalido(self):
        self._inserir_cenario_quebrado(json.dumps([{"x": 1}]), "Quebrado visivel")
        s, _ = supervisor()
        html = s.get("/supervisor/cenarios").get_data(as_text=True)
        self.assertIn("Quebrado visivel", html)
        self.assertIn("roteiro inválido", html)

    def test_falha_ao_criar_atendimentos_nao_deixa_o_banco_travado(self):
        quebrado = {"id": 1, "titulo": "x", "fluxo": [{}], "palavras_criticas": [], "regras": {}}
        c, _, _ = cliente_logado()
        with mock.patch("repositories.atendimento_repository.cenarios_para_nova_simulacao", return_value=[quebrado]):
            self.assertEqual(post_form(c, "/iniciar", {"modo": "treino"}).status_code, 500)
        outro, _, _ = cliente_logado()                                       # escrita no banco continua possível
        self.assertEqual(post_form(outro, "/iniciar", {"modo": "treino"}).status_code, 303)


# ---------------------------------------------------------------- 4) XSS

class CalibradorEscapaHtml(unittest.TestCase):
    TEMPLATE = open("templates/calibrador.html", encoding="utf-8").read()

    def test_nenhum_valor_do_servidor_entra_no_html_sem_escape(self):
        sem_escape = re.findall(r"\$\{(?!escaparHtml\()(?:texto|res\.(?:motivo|fala_cliente|proxima_esperada))\b", self.TEMPLATE)
        self.assertEqual(sem_escape, [])

    @unittest.skipUnless(shutil.which("node"), "node não instalado")
    def test_funcao_de_escape_neutraliza_html(self):
        funcao = re.search(r"function escaparHtml\(valor\) \{.*?\n\}", self.TEMPLATE, re.S).group(0)
        saida = subprocess.run(
            ["node", "-e", funcao + '; console.log(escaparHtml(\'<img src=x onerror="alert(1)">&\\\'\'))'],
            capture_output=True, text=True).stdout.strip()
        self.assertNotIn("<", saida)
        self.assertNotIn('"alert', saida)
        self.assertIn("&lt;img", saida)
        self.assertIn("&amp;", saida)

    def test_pagina_do_calibrador_escapa_o_que_foi_salvo(self):
        s, _ = supervisor()
        cenario = criar_via_formulario(s, self)
        malicioso = "<script>alert(1)</script>"
        passo = passo_ok(ancoras=[malicioso], respostas_aceitas=[malicioso + " resposta aceita válida"])
        passo["desvios"][0]["reforco_cliente"] = "Reforço " + malicioso
        passo["desvios"][0]["descricao"] = malicioso
        self.assertEqual(s.post(ROTA_SALVAR, json={"cenario_id": cenario["id"], "passo_idx": 0, "passo": passo}).status_code, 200)
        html = s.get(f"/supervisor/calibrador/{cenario['id']}").get_data(as_text=True)
        self.assertNotIn(malicioso, html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)


if __name__ == "__main__":
    unittest.main()
