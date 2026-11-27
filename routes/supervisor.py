import csv
import hmac
import io
import time
from functools import wraps
from statistics import mean

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, session, url_for, jsonify

import config
from services.calibrador_service import (
    extrair_ancoras,
    simular_reacao_especialista,
    validar_passo_calibrado,
    validar_respostas_para_extrair,
)
from services.ia_sugestao_service import (
    ia_disponivel,
    status_ia,
    sugerir_calibracao_passo,
    IAIndisponivelErro,
)
from repositories.aprendizado_repository import (
    listar_respostas_aprendidas,
    remover_resposta_aprendida,
    limpar_respostas_aprendidas_passo,
)

from repositories.cenario_repository import (
    atualizar_cenario,
    buscar_cenario,
    contar_ativos,
    criar_cenario,
    definir_ativo_cenario,
    listar_cenarios,
    proxima_ordem,
)
from repositories.operador_repository import (
    buscar_operador_por_id,
    definir_ativo,
    listar_auditoria,
    listar_operadores_com_estatisticas,
    registrar_auditoria,
)
from repositories.simulacao_repository import listar_simulacoes_do_operador, listar_todas_as_simulacoes
from services.auth_service import limitador_supervisor
from services.cenario_service import MAX_PASSOS, preservar_calibracao, validar_cenario
from services.conduta_service import REGRAS_PADRAO

bp = Blueprint("supervisor", __name__, url_prefix="/supervisor")


def motivo_de_desativacao():
    """Por que a área do supervisor está desativada (ou None se pode ser usada)."""
    if not config.SUPERVISOR_USUARIO or not config.SUPERVISOR_SENHA:
        return "credenciais"
    if len(config.SUPERVISOR_SENHA) < config.SUPERVISOR_SENHA_MINIMA \
            or config.SUPERVISOR_SENHA.lower() == config.SUPERVISOR_USUARIO.lower():
        return "senha_fraca"
    # O desbloqueio fica no cookie assinado: com a SECRET_KEY padrão ele seria forjável.
    if config.SECRET_KEY == config.SECRET_KEY_PADRAO:
        return "chave"
    return None


def supervisor_liberado() -> bool:
    if motivo_de_desativacao() is not None:
        return False
    ate = session.get("supervisor_ate")
    return isinstance(ate, (int, float)) and ate > time.time()


def requer_supervisor(funcao):
    @wraps(funcao)
    def protegida(*args, **kwargs):
        if not supervisor_liberado():
            if request.method == "GET" and not request.is_json:
                return redirect(url_for("supervisor.entrar"))
            abort(403)
        return funcao(*args, **kwargs)
    return protegida


@bp.route("/entrar", methods=["GET", "POST"])
def entrar():
    """Libera a área do supervisor com o usuário e a senha definidos no servidor."""
    motivo = motivo_de_desativacao()
    if motivo:
        return render_template("supervisor_entrar.html", desativado=motivo, erro=None,
                               minimo=config.SUPERVISOR_SENHA_MINIMA), 503

    if supervisor_liberado() and request.method == "GET":
        return redirect(url_for("supervisor.painel"))

    erro, status = None, 200
    if request.method == "POST":
        origem = f"sup|{request.remote_addr}"

        if limitador_supervisor.bloqueado(origem):
            erro, status = "Muitas tentativas. Aguarde alguns minutos e tente novamente.", 429
        else:
            usuario = request.form.get("usuario", "").strip().encode()
            senha = request.form.get("senha", "").encode()
            # Os dois são comparados sempre (tempo constante) e a mensagem é a mesma: não revela qual errou.
            usuario_ok = hmac.compare_digest(usuario, config.SUPERVISOR_USUARIO.encode())
            senha_ok = hmac.compare_digest(senha, config.SUPERVISOR_SENHA.encode())

            if usuario_ok and senha_ok:
                limitador_supervisor.limpar(origem)
                session["supervisor_ate"] = time.time() + config.SUPERVISOR_SESSAO_HORAS * 3600
                registrar_auditoria(g.operador["id"], "entrou na área do supervisor")
                return redirect(url_for("supervisor.painel"))

            limitador_supervisor.registrar_falha(origem)
            erro, status = "Usuário ou senha incorretos.", 401

    return render_template("supervisor_entrar.html", desativado=None, erro=erro,
                           minimo=config.SUPERVISOR_SENHA_MINIMA), status


@bp.route("/sair", methods=["POST"])
def sair_modo():
    session.pop("supervisor_ate", None)
    return redirect(url_for("index"))


def _alvo_ou_404(operador_id: int):
    alvo = buscar_operador_por_id(operador_id)
    if alvo is None:
        abort(404)
    return alvo


def _recusar_se_for_si_mesmo(alvo, mensagem: str):
    if alvo["id"] == g.operador["id"]:
        flash(mensagem, "erro")
        return redirect(url_for("supervisor.painel"))
    return None


@bp.route("")
@requer_supervisor
def painel():
    operadores = listar_operadores_com_estatisticas()
    medias = [o["media"] for o in operadores if o["media"] is not None]
    resumo = {
        "operadores": sum(1 for o in operadores if o["ativo"]),
        "avaliacoes": sum(o["avaliacoes"] for o in operadores),
        "treinos": sum(o["treinos"] for o in operadores),
        "media": round(mean(medias), 1) if medias else None,
    }
    return render_template(
        "supervisor.html",
        operadores=operadores,
        resumo=resumo,
        auditoria=listar_auditoria(20),
        meu_id=g.operador["id"],
    )


@bp.route("/operadores/<int:operador_id>")
@requer_supervisor
def detalhe(operador_id):
    alvo = _alvo_ou_404(operador_id)
    simulacoes = listar_simulacoes_do_operador(operador_id)
    notas = [s["nota_geral"] for s in simulacoes if s["modo"] == "avaliacao"]
    return render_template(
        "supervisor_operador.html",
        alvo=alvo,
        simulacoes=simulacoes,
        media=round(mean(notas), 1) if notas else None,
        melhor=round(max(notas), 1) if notas else None,
    )


@bp.route("/operadores/<int:operador_id>/ativo", methods=["POST"])
@requer_supervisor
def alterar_ativo(operador_id):
    alvo = _alvo_ou_404(operador_id)
    recusa = _recusar_se_for_si_mesmo(alvo, "Você não pode bloquear o seu próprio nome.")
    if recusa:
        return recusa

    ativo = request.form.get("ativo") == "1"
    definir_ativo(alvo["id"], ativo)
    registrar_auditoria(g.operador["id"], "desbloqueou o nome" if ativo else "bloqueou o nome", alvo["id"])
    flash(f"Nome de {alvo['nome']} {'desbloqueado' if ativo else 'bloqueado'}.", "ok")
    return redirect(url_for("supervisor.painel"))


def _celula(valor):
    """Evita injeção de fórmulas ao abrir o CSV no Excel/Planilhas."""
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + valor
    return valor


@bp.route("/exportar.csv")
@requer_supervisor
def exportar_csv():
    saida = io.StringIO()
    escritor = csv.writer(saida)
    escritor.writerow(["finalizada_em_utc", "usuario", "nome", "modo", "nota_geral", "nivel",
                       "coerencia", "empatia", "tempo", "erros", "atendimentos"])
    for s in listar_todas_as_simulacoes():
        escritor.writerow([_celula(v) for v in (
            s["finalizada_em"], s["usuario"], s["nome"], s["modo"], s["nota_geral"], s["nivel"],
            s["media_coerencia"], s["media_empatia"], s["media_tempo"], s["total_erros"],
            s["total_atendimentos"],
        )])

    registrar_auditoria(g.operador["id"], "exportou o CSV de simulações")
    return Response(
        "\ufeff" + saida.getvalue(),  # BOM para o Excel reconhecer UTF-8
        mimetype="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=simulacoes.csv",
            "Cache-Control": "no-store",
        },
    )


# ---------------------------------------------------------------- cenários

LINHAS_EM_BRANCO = 2


def _passos_do_formulario():
    clientes = request.form.getlist("cliente")
    respostas = request.form.getlist("resposta")
    return [{"cliente": c, "resposta_esperada": r} for c, r in zip(clientes, respostas)]


@bp.route("/cenarios")
@requer_supervisor
def cenarios():
    return render_template("cenarios.html", cenarios=listar_cenarios(), ativos=contar_ativos())


@bp.route("/cenarios/novo", methods=["GET", "POST"])
@requer_supervisor
def cenario_novo():
    return _formulario_cenario(None)


@bp.route("/cenarios/<int:cenario_id>", methods=["GET", "POST"])
@requer_supervisor
def cenario_editar(cenario_id):
    cenario = buscar_cenario(cenario_id)
    if cenario is None:
        abort(404)
    return _formulario_cenario(cenario)


def _formulario_cenario(cenario):
    erros, status = [], 200
    valores = {
        "titulo": cenario["titulo"] if cenario else "",
        "ordem": cenario["ordem"] if cenario else proxima_ordem(),
        "palavras": ", ".join(cenario["palavras_criticas"]) if cenario else "",
        "passos": list(cenario["fluxo"]) if cenario else [],
        "espera_ativa": cenario["regras"]["espera"]["ativa"] if cenario else REGRAS_PADRAO["espera"]["ativa"],
        "espera_max": cenario["regras"]["espera"]["max"] if cenario else REGRAS_PADRAO["espera"]["max"],
    }

    if request.method == "POST":
        erros, avisos, dados = validar_cenario(
            request.form.get("titulo"), request.form.get("ordem"), request.form.get("palavras"),
            request.form.getlist("cliente"), request.form.getlist("resposta"),
            ordem_padrao=valores["ordem"],
            espera_ativa=request.form.get("espera_ativa") == "1",
            espera_max=request.form.get("espera_max", ""),
        )
        valores = {
            "titulo": request.form.get("titulo", ""),
            "ordem": request.form.get("ordem", ""),
            "palavras": request.form.get("palavras", ""),
            "passos": _passos_do_formulario(),
            "espera_ativa": request.form.get("espera_ativa") == "1",
            "espera_max": request.form.get("espera_max", ""),
        }

        if not erros:
            avisos_calibracao = []
            if cenario is not None:  # não apaga a calibração (âncoras, desvios, respostas aceitas) ao editar
                dados["fluxo"], avisos_calibracao = preservar_calibracao(cenario["fluxo"], dados["fluxo"])

            if cenario is None:
                cenario_id = criar_cenario(dados, criado_por=g.operador["id"])
                registrar_auditoria(g.operador["id"], f"criou o cenário \"{dados['titulo']}\"")
            else:
                cenario_id = cenario["id"]
                atualizar_cenario(cenario_id, dados)
                registrar_auditoria(g.operador["id"], f"editou o cenário \"{dados['titulo']}\"")
            flash("Cenário salvo. Simulações já em andamento não são afetadas.", "ok")
            for aviso in avisos_calibracao + avisos:
                flash(aviso, "aviso")
            return redirect(url_for("supervisor.cenarios"))
        status = 400

    while len(valores["passos"]) < LINHAS_EM_BRANCO:
        valores["passos"].append({"cliente": "", "resposta_esperada": ""})

    return render_template("cenario_form.html", cenario=cenario, valores=valores, erros=erros,
                           max_passos=MAX_PASSOS), status


@bp.route("/cenarios/<int:cenario_id>/ativo", methods=["POST"])
@requer_supervisor
def cenario_ativo(cenario_id):
    cenario = buscar_cenario(cenario_id)
    if cenario is None:
        abort(404)

    ativar = request.form.get("ativo") == "1"
    if not ativar and cenario["ativo"] and contar_ativos() <= 1:
        flash("Mantenha pelo menos um cenário ativo, senão ninguém consegue iniciar simulações.", "erro")
        return redirect(url_for("supervisor.cenarios"))

    definir_ativo_cenario(cenario_id, ativar)
    registrar_auditoria(g.operador["id"], f"{'ativou' if ativar else 'arquivou'} o cenário \"{cenario['titulo']}\"")
    flash(f"Cenário {'ativado' if ativar else 'arquivado'}.", "ok")
    return redirect(url_for("supervisor.cenarios"))


# ---------------------------------------------------------------- calibrador de processo (modo especialista)

def _inteiro_ou(valor, padrao):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return padrao


@bp.route("/calibrador")
@requer_supervisor
def calibrador():
    cenarios = listar_cenarios()
    if not cenarios:
        flash("Nenhum cenário cadastrado para calibração.", "aviso")
        return redirect(url_for("supervisor.cenarios"))
    cenario_id = _inteiro_ou(request.args.get("cenario_id"), None) or cenarios[0]["id"]
    return redirect(url_for("supervisor.calibrador_cenario", cenario_id=cenario_id))


@bp.route("/calibrador/<int:cenario_id>")
@requer_supervisor
def calibrador_cenario(cenario_id):
    cenario = buscar_cenario(cenario_id)
    if cenario is None:
        abort(404)
    cenarios = listar_cenarios()
    passo_idx = _inteiro_ou(request.args.get("passo"), 0)
    if passo_idx < 0 or passo_idx >= len(cenario["fluxo"]):
        passo_idx = 0
    passo_atual = cenario["fluxo"][passo_idx] if cenario["fluxo"] else None
    respostas_aprendidas = listar_respostas_aprendidas(cenario_id, passo_idx)
    return render_template(
        "calibrador.html",
        cenario=cenario,
        cenarios=cenarios,
        passo_idx=passo_idx,
        passo_atual=passo_atual,
        respostas_aprendidas=respostas_aprendidas,
        total_passos=len(cenario["fluxo"]),
        ia_info=status_ia(),
    )


def _json_ou_400():
    dados = request.get_json(silent=True)
    return dados if isinstance(dados, dict) else None


def _inteiro(valor):
    """int de verdade (True/False, textos e decimais não valem)."""
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else None


def _erro_json(mensagem, status=400, erros=None):
    corpo = {"erro": mensagem}
    if erros:
        corpo["erros"] = erros
    return jsonify(corpo), status


@bp.route("/calibrador/extrair-ancoras", methods=["POST"])
@requer_supervisor
def calibrador_extrair_ancoras():
    dados = _json_ou_400()
    if dados is None:
        return _erro_json("Requisição inválida.")
    respostas, erros = validar_respostas_para_extrair(dados.get("respostas"))
    if erros:
        return _erro_json(erros[0], erros=erros)
    return jsonify({"ancoras": extrair_ancoras(respostas)})


@bp.route("/calibrador/simular-resposta", methods=["POST"])
@requer_supervisor
def calibrador_simular_resposta():
    dados = _json_ou_400()
    if dados is None:
        return _erro_json("Requisição inválida.")

    resposta_teste = dados.get("resposta_teste")
    if not isinstance(resposta_teste, str) or not resposta_teste.strip() or len(resposta_teste) > 1000:
        return _erro_json("A resposta de teste deve ter texto (até 1000 caracteres).")

    passo, erros = validar_passo_calibrado(dados.get("passo"))
    if erros:
        return _erro_json(erros[0], erros=erros)
    return jsonify(simular_reacao_especialista(resposta_teste, passo))


@bp.route("/calibrador/salvar-passo", methods=["POST"])
@requer_supervisor
def calibrador_salvar_passo():
    dados = _json_ou_400()
    if dados is None:
        return _erro_json("Requisição inválida.")

    cenario_id = _inteiro(dados.get("cenario_id"))
    passo_idx = _inteiro(dados.get("passo_idx"))
    if cenario_id is None or passo_idx is None:
        return _erro_json("Cenário ou passo inválido.")

    passo_calibrado, erros = validar_passo_calibrado(dados.get("passo"))
    if erros:
        return _erro_json("O passo não foi salvo: " + erros[0], erros=erros)

    cenario = buscar_cenario(cenario_id)
    if cenario is None:
        return _erro_json("Cenário não encontrado.", 404)

    if passo_idx < 0 or passo_idx >= len(cenario["fluxo"]):
        return _erro_json("Índice de passo inválido.")

    cenario["fluxo"][passo_idx] = passo_calibrado
    atualizar_cenario(cenario_id, cenario)
    registrar_auditoria(g.operador["id"], f"calibrou o passo {passo_idx + 1} do cenário \"{cenario['titulo']}\"")
    return jsonify({"sucesso": True, "mensagem": "Passo calibrado e salvo com sucesso."})


@bp.route("/calibrador/remover-aprendida", methods=["POST"])
@requer_supervisor
def calibrador_remover_aprendida():
    dados = request.get_json(silent=True) or {}
    aprendida_id = dados.get("id")
    if not aprendida_id:
        return jsonify({"erro": "ID inválido."}), 400
    sucesso = remover_resposta_aprendida(aprendida_id)
    if sucesso:
        registrar_auditoria(g.operador["id"], f"removeu a resposta aprendida ID {aprendida_id}")
        return jsonify({"sucesso": True})
    return jsonify({"erro": "Resposta não encontrada."}), 404


@bp.route("/calibrador/limpar-aprendidas-passo", methods=["POST"])
@requer_supervisor
def calibrador_limpar_aprendidas_passo():
    dados = request.get_json(silent=True) or {}
    cenario_id = dados.get("cenario_id")
    passo_idx = dados.get("passo_idx")
    if cenario_id is None or passo_idx is None:
        return jsonify({"erro": "Dados inválidos."}), 400
    removidas = limpar_respostas_aprendidas_passo(cenario_id, passo_idx)
    registrar_auditoria(g.operador["id"], f"limpou {removidas} respostas aprendidas do passo {passo_idx + 1} do cenário ID {cenario_id}")
    return jsonify({"sucesso": True, "removidas": removidas})


@bp.route("/calibrador/status-ia", methods=["GET"])
@requer_supervisor
def calibrador_status_ia():
    return jsonify(status_ia())


@bp.route("/calibrador/sugerir-ia", methods=["POST"])
@requer_supervisor
def calibrador_sugerir_ia():
    dados = _json_ou_400()
    if dados is None:
        return _erro_json("Requisição inválida.")

    cenario_titulo = str(dados.get("cenario_titulo") or "").strip()
    cliente_fala = str(dados.get("cliente_fala") or "").strip()
    resposta_base = str(dados.get("resposta_base") or "").strip()

    if not cliente_fala and not resposta_base:
        return _erro_json("Informe a fala do cliente ou uma resposta esperada base.")

    try:
        resultado = sugerir_calibracao_passo(cenario_titulo, cliente_fala, resposta_base)
        return jsonify(resultado)
    except IAIndisponivelErro as e:
        return jsonify({"sucesso": False, "erro": e.mensagem, "motivo": e.motivo}), 400
    except Exception as e:
        return jsonify({"sucesso": False, "erro": f"Erro ao processar sugestão com IA: {str(e)}"}), 500



