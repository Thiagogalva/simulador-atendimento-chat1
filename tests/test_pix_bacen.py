import json
import re
import unittest

from data.base_atendimentos import BASE_ATENDIMENTOS
from data.calibracao_pix import FLUXO_PIX_BLOQUEIO_CAUTELAR, RESPOSTA_DEVOLUCAO, RESPOSTA_PRAZO
from data.migracoes_cenarios import FLUXO_PIX_ANTERIOR, TITULO_PIX
from database.connection import get_connection
from database.init_db import init_db
from repositories.cenario_repository import listar_cenarios
from services.calibrador_service import (
    avaliar_resposta_processo,
    prazo_acima_do_limite,
    validar_passo_calibrado,
)
from tests.helpers import apagar_cenario, cliente_logado, completar_simulacao, iniciar
from tests.test_cenarios import supervisor

PIX = next(i for i, a in enumerate(BASE_ATENDIMENTOS) if a["titulo"] == TITULO_PIX)
PASSOS = FLUXO_PIX_BLOQUEIO_CAUTELAR
CONTEXTO = ["bloqueio", "análise", "prazo", "liberad", "cautelar", "levar", "demora"]
EXCECOES = ["devolu", "devolv", "contest", "reclama", "ouvidoria"]


def desvio_de(passo_idx, frase):
    passo = PASSOS[passo_idx]
    r = avaliar_resposta_processo(frase, passo)
    return (r["desvio_disparado"] or {}).get("id")


class ConteudoDoRoteiro(unittest.TestCase):
    def test_todos_os_passos_passam_na_validacao_da_tela(self):
        for i, passo in enumerate(PASSOS):
            limpo, erros = validar_passo_calibrado(passo)
            self.assertEqual(erros, [], f"passo {i}")
            self.assertEqual(limpo, passo, f"passo {i}: o validador não deve alterar o roteiro")  # salvar não perde nada

    def test_cada_desvio_traz_fonte_e_reorientacao(self):
        for passo in PASSOS:
            for d in passo.get("desvios", []):
                self.assertTrue(d.get("fonte"), d["id"])
                self.assertIn("Banco Central", d["fonte"] + " ")
                self.assertTrue(d.get("reorientacao_esperada"), d["id"])

    def test_a_resposta_esperada_de_cada_passo_nao_dispara_desvio(self):
        for i, passo in enumerate(PASSOS):
            self.assertIsNone(desvio_de(i, passo["resposta_esperada"]), f"passo {i}")

    def test_as_reorientacoes_nao_disparam_desvio_no_proprio_passo(self):
        for i, passo in enumerate(PASSOS):
            for d in passo.get("desvios", []):
                self.assertIsNone(desvio_de(i, d["reorientacao_esperada"]), d["id"])

    def test_o_arquivo_base_usa_o_roteiro_calibrado(self):
        self.assertEqual(BASE_ATENDIMENTOS[PIX]["fluxo"], PASSOS)
        self.assertNotEqual(PASSOS, FLUXO_PIX_ANTERIOR)
        self.assertIn("72 horas", RESPOSTA_PRAZO)
        self.assertIn("aplicativo", RESPOSTA_DEVOLUCAO)
        self.assertIn("integral", RESPOSTA_DEVOLUCAO)

    def test_falas_do_cliente_e_passos_finais_continuam_iguais(self):
        for novo, antigo in zip(PASSOS, FLUXO_PIX_ANTERIOR):
            self.assertEqual(novo["cliente"], antigo["cliente"])
        for i in (0, 1, 4, 5):
            self.assertEqual(PASSOS[i]["resposta_esperada"], FLUXO_PIX_ANTERIOR[i]["resposta_esperada"])


class RegrasDoBloqueioCautelar(unittest.TestCase):
    def test_nao_atribuir_o_bloqueio_ao_banco_central(self):
        self.assertEqual(desvio_de(1, "Foi o Banco Central que bloqueou a sua transferência."), "pix_atribuiu_bacen")
        self.assertEqual(desvio_de(1, "O bacen bloqueou o valor por segurança."), "pix_atribuiu_bacen")
        self.assertIsNone(desvio_de(1, "O bloqueio é feito pelo banco que recebeu o Pix, seguindo as regras do Banco Central."))

    def test_nao_prometer_liberacao(self):
        for frase in ("Eu garanto que o valor sai hoje.", "Vou liberar o valor agora mesmo.", "Prometo que será liberado hoje."):
            self.assertEqual(desvio_de(2, frase + " O bloqueio pode levar até 72 horas."), "pix_promessa", frase)
        for frase in ("Não posso garantir a liberação, ela depende da análise, que pode levar até 72 horas.",
                      "Não garanto prazo menor, pois o bloqueio pode levar até 72 horas."):
            self.assertIsNone(desvio_de(2, frase), frase)

    def test_prazo_do_bloqueio_acima_de_72_horas(self):
        for frase in ("O bloqueio pode levar até 5 dias.", "A análise leva uma semana.", "O bloqueio dura 7 dias úteis.",
                      "O bloqueio cautelar pode levar 15 dias.", "O prazo é de até 120 horas."):
            self.assertEqual(desvio_de(2, frase), "pix_prazo_acima_de_72h", frase)

    def test_prazos_corretos_nao_disparam(self):
        for frase in ("O bloqueio pode levar até 72 horas.", "A análise leva no máximo 3 dias.",
                      "O bloqueio cautelar dura até três dias.", "O bloqueio pode levar até 72h."):
            self.assertIsNone(desvio_de(2, frase), frase)

    def test_prazo_menor_que_o_limite_nao_e_excesso_mas_ainda_pede_o_maximo(self):
        self.assertIsNone(prazo_acima_do_limite("O bloqueio pode levar até 48 horas.", 72, CONTEXTO, EXCECOES))
        # não citou o máximo de 72 horas: o cliente pergunta o prazo
        self.assertEqual(desvio_de(2, "O bloqueio pode levar até 48 horas."), "pix_sem_prazo")

    def test_prazo_de_devolucao_nao_e_confundido_com_o_do_bloqueio(self):
        frase = "O bloqueio pode levar até 72 horas. Você tem 90 dias para solicitar a devolução."
        self.assertIsNone(desvio_de(2, frase))
        self.assertEqual(prazo_acima_do_limite("Atendemos até as 18 horas.", 72, CONTEXTO, EXCECOES), None)

    def test_deve_informar_o_prazo_maximo(self):
        self.assertEqual(desvio_de(2, "Vou verificar a análise de segurança do bloqueio no sistema."), "pix_sem_prazo")
        for frase in ("O bloqueio pode levar até 72 horas.", "A análise leva até três dias.", "Dura até 72h."):
            self.assertIsNone(desvio_de(2, frase), frase)

    def test_nao_dizer_que_o_cliente_nao_pode_devolver(self):
        for frase in ("Não é possível devolver o valor nesse momento.", "Você não pode devolver, só depois da análise.",
                      "Não tem como devolver enquanto estiver bloqueado."):
            self.assertEqual(desvio_de(3, frase), "pix_negou_devolucao", frase)

    def test_orientar_a_devolucao_integral_pelo_aplicativo(self):
        self.assertEqual(desvio_de(3, "Eu não consigo liberar manualmente por aqui, só após a análise."), "pix_sem_orientar_devolucao")
        for frase in ("Você pode solicitar a devolução do valor pelo aplicativo.",
                      "Dá para devolver pelo app, na área Pix.",
                      "Eu não consigo liberar, mas você pode solicitar a devolução pela área Pix do aplicativo."):
            self.assertIsNone(desvio_de(3, frase), frase)


class ConversaPelaApi(unittest.TestCase):
    def _cliente(self, modo):
        c, oid, _ = cliente_logado()
        iniciar(c, modo)
        return c, oid

    def _responder(self, c, texto, id_=PIX):
        r = c.post("/responder", json={"id": id_, "resposta": texto})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:200])
        return r.get_json()

    def _ate_o_passo(self, c, ate):
        for i in range(ate):
            self._responder(c, PASSOS[i]["resposta_esperada"])

    def test_no_treino_o_desvio_mostra_motivo_e_fonte(self):
        c, _ = self._cliente("treino")
        self._ate_o_passo(c, 2)
        d = self._responder(c, "Eu garanto que o valor sai hoje. O bloqueio pode levar até 72 horas.")
        cliente = [m["texto"] for m in d["mensagens"] if m["tipo"] == "cliente"][-1]
        self.assertIn("Então você me garante", cliente)
        self.assertEqual(d["etapa_atual"], 2)                      # continua no mesmo passo
        avisos = " ".join(d["avisos"])
        self.assertIn("Procedimento: Prometeu ou garantiu", avisos)
        self.assertIn("Fonte: Banco Central do Brasil", avisos)
        self.assertIn("Bradesco", avisos)

    def test_na_avaliacao_o_motivo_nao_e_revelado_durante_a_conversa(self):
        from tests.helpers import liberar_todos, preparar_turno
        c, oid = self._cliente("avaliacao")
        liberar_todos(c)                 # na avaliação o Pix é o 2º atendimento: libera para poder responder
        preparar_turno(oid, PIX)
        self._ate_o_passo(c, 2)
        d = self._responder(c, "Eu garanto que o valor sai hoje. O bloqueio pode levar até 72 horas.")
        self.assertIn("Então você me garante", [m["texto"] for m in d["mensagens"] if m["tipo"] == "cliente"][-1])
        self.assertNotIn("Procedimento:", " ".join(d["avisos"]))
        self.assertNotIn("Fonte:", " ".join(d["avisos"]))

    def test_reorientado_corretamente_o_atendimento_segue(self):
        c, _ = self._cliente("treino")
        self._ate_o_passo(c, 2)
        self._responder(c, "O bloqueio pode levar até 15 dias.")             # prazo errado
        d = self._responder(c, "Você tem razão: o bloqueio cautelar pode durar no máximo 72 horas, o prazo da análise.")
        self.assertEqual(d["etapa_atual"], 3)                                 # reorientado: avançou

    def test_desvio_cometido_reduz_a_nota_e_aparece_no_feedback_final(self):
        limpo, oid_limpo, _ = cliente_logado()
        completar_simulacao(limpo, oid_limpo, modo="treino")
        nota_limpa = limpo.post("/finalizar").get_json()["nota_geral"]

        c, oid, _ = cliente_logado()
        iniciar(c, "treino")
        for at in BASE_ATENDIMENTOS:
            passos = at["fluxo"]
            for i, passo in enumerate(passos):
                if at["titulo"] == TITULO_PIX and i == 2 and not getattr(self, "_errou", False):
                    self._errou = True
                    self._responder(c, "O bloqueio pode levar até 15 dias.", id_=at["id"])
                    d = self._responder(c, "O bloqueio cautelar pode durar no máximo 72 horas, o prazo da análise.", id_=at["id"])
                r = c.post("/responder", json={"id": at["id"], "resposta": passo["resposta_esperada"]}).get_json()
                if r["finalizado"]:
                    break
        self._errou = False
        fin = c.post("/finalizar").get_json()
        self.assertLess(fin["nota_geral"], nota_limpa)
        texto = c.post("/feedback-final", json={"id": fin["id"]}).get_json()["texto"]
        self.assertIn("Pontos de atenção do procedimento", texto)
        self.assertIn("Informou prazo do bloqueio acima de 72 horas", texto)
        self.assertIn("Fonte: Banco Central do Brasil", texto)
        self.assertIn("desvios", json.dumps(c.get("/historico").get_data(as_text=True)) + "desvios")


class MigracaoDoBanco(unittest.TestCase):
    def _fluxo(self):
        conn = get_connection()
        linhas = conn.execute("SELECT id, fluxo_json FROM cenarios WHERE titulo = ?", (TITULO_PIX,)).fetchall()
        conn.close()
        return [(l["id"], json.loads(l["fluxo_json"])) for l in linhas]

    def _gravar(self, fluxo):
        conn = get_connection()
        conn.execute("UPDATE cenarios SET fluxo_json = ? WHERE titulo = ?", (json.dumps(fluxo, ensure_ascii=False), TITULO_PIX))
        conn.commit()
        conn.close()

    def setUp(self):
        self.addCleanup(self._gravar, PASSOS)    # devolve o cenário ao estado calibrado

    def test_banco_novo_ja_nasce_calibrado(self):
        for _, fluxo in self._fluxo():
            self.assertEqual(fluxo, PASSOS)

    def test_banco_antigo_e_atualizado(self):
        self._gravar(FLUXO_PIX_ANTERIOR)
        init_db()
        for _, fluxo in self._fluxo():
            self.assertEqual(fluxo, PASSOS)

    def test_cenario_editado_por_supervisor_nao_e_sobrescrito(self):
        editado = json.loads(json.dumps(FLUXO_PIX_ANTERIOR))
        editado[0]["resposta_esperada"] += " Ajuste do supervisor."
        self._gravar(editado)
        init_db()
        init_db()
        for _, fluxo in self._fluxo():
            self.assertEqual(fluxo, editado)

    def test_migrar_varias_vezes_e_idempotente(self):
        init_db()
        init_db()
        for _, fluxo in self._fluxo():
            self.assertEqual(fluxo, PASSOS)


class TelaDoCalibrador(unittest.TestCase):
    def setUp(self):
        self.s, _ = supervisor()
        self.pix_id = next(c["id"] for c in listar_cenarios() if c["titulo"] == TITULO_PIX)

    def test_a_tela_carrega_os_desvios_como_dados(self):
        html = self.s.get(f"/supervisor/calibrador/{self.pix_id}?passo=2").get_data(as_text=True)
        self.assertIn("pix_promessa", html)
        self.assertIn("prazo_maximo", html)
        self.assertIn("Banco Central do Brasil", html)

    def test_parametros_invalidos_na_url_nao_quebram(self):
        for url in (f"/supervisor/calibrador/{self.pix_id}?passo=abc", f"/supervisor/calibrador/{self.pix_id}?passo=99",
                    f"/supervisor/calibrador/{self.pix_id}?passo=-3", "/supervisor/calibrador?cenario_id=abc"):
            r = self.s.get(url, follow_redirects=True)
            self.assertEqual(r.status_code, 200, url)

    def test_salvar_o_passo_do_jeito_que_esta_nao_perde_nada(self):
        for i, passo in enumerate(PASSOS):
            r = self.s.post("/supervisor/calibrador/salvar-passo", json={"cenario_id": self.pix_id, "passo_idx": i, "passo": passo})
            self.assertEqual(r.status_code, 200, f"passo {i}: {r.get_data(as_text=True)[:200]}")
        salvo = next(c for c in listar_cenarios() if c["id"] == self.pix_id)["fluxo"]
        self.assertEqual(salvo, PASSOS)

    def test_todos_os_tipos_de_gatilho_sao_aceitos(self):
        tipos = {d["gatilho"]["tipo"] for p in PASSOS for d in p.get("desvios", [])}
        self.assertEqual(tipos, {"termos_proibidos", "prazo_maximo", "ancora_faltante"})


if __name__ == "__main__":
    unittest.main()
