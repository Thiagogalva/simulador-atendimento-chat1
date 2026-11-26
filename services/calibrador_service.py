"""
Serviço de calibração de processos e desvios de atendimento (Modo Especialista).

Permite que um especialista envie exemplos de respostas corretas (padrão ouro e variações),
extrai automaticamente as âncoras conceituais do procedimento e gerencia desvios comuns
com falas de reforço do cliente simulado.
"""
import re
import unicodedata
from difflib import SequenceMatcher
from services.semantica_service import conceitos, similaridade, _radical, STOPWORDS
from services.texto_service import normalizar_texto


def extrair_ancoras(respostas: list) -> list:
    """
    Recebe uma ou mais respostas de referência fornecidas pelo especialista
    e extrai os conceitos/radicais essenciais (âncoras do procedimento).
    
    Se houver 2 ou mais respostas, prioriza os conceitos comuns entre elas
    (a essência do que não pode faltar, independentemente da redação).
    """
    if not respostas:
        return []

    listas_de_conceitos = []
    for r in respostas:
        c = conceitos(r)
        if c:
            listas_de_conceitos.append(c)

    if not listas_de_conceitos:
        return []

    if len(listas_de_conceitos) == 1:
        # Quando há apenas uma resposta, retorna os conceitos mais longos/significativos
        ordenados = sorted(listas_de_conceitos[0], key=lambda x: len(x), reverse=True)
        return ordenados[:8]

    # Interseção: conceitos presentes na maioria das respostas aceitas
    contagem = {}
    total_respostas = len(listas_de_conceitos)
    for grupo in listas_de_conceitos:
        for conc in grupo:
            contagem[conc] = contagem.get(conc, 0) + 1

    # Conceitos presentes em pelo menos metade das respostas do especialista
    limiar = max(2, total_respostas // 2) if total_respostas > 2 else 2
    ancoras = [conc for conc, freq in contagem.items() if freq >= limiar]

    if not ancoras:
        # Fallback: os mais frequentes
        ancoras = sorted(contagem.keys(), key=lambda k: contagem[k], reverse=True)[:6]

    return sorted(ancoras)


_NUMEROS_POR_EXTENSO = {
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6, "sete": 7,
    "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "quinze": 15, "vinte": 20, "trinta": 30,
    "quarenta": 40, "sessenta": 60, "noventa": 90,
}
_HORAS_POR_UNIDADE = {"hora": 1, "dia": 24, "semana": 24 * 7, "mes": 24 * 30}
_DURACAO = re.compile(
    r"\b(\d+|" + "|".join(_NUMEROS_POR_EXTENSO) + r")\s*(hora|horas|h|dia|dias|semana|semanas|mes|meses)\b(\s+uteis)?"
)


def prazo_acima_do_limite(texto: str, horas_maximas: int, contexto=None, excecoes=None, aceitar_dias_uteis=False):
    """
    Procura no texto uma duração (ex.: "5 dias", "uma semana", "72 horas") maior que `horas_maximas`.
    Só olha frases que falam do assunto (`contexto`) e ignora as que tratam de outra coisa (`excecoes`,
    ex.: "devolução", para não confundir com o prazo de 90 dias de devolução). "Dias úteis" também conta como
    excesso, pois podem passar do limite em horas corridas, salvo `aceitar_dias_uteis`.
    Retorna a duração encontrada (texto) ou None.
    """
    contexto = [normalizar_texto(c) for c in (contexto or []) if c]
    excecoes = [normalizar_texto(e) for e in (excecoes or []) if e]
    limpo = re.sub(r"\s+", " ", unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower())

    for frase in re.split(r"[.!?;\n]+", limpo):
        if contexto and not any(c in frase for c in contexto):
            continue
        if any(e in frase for e in excecoes):
            continue
        for numero, unidade, uteis in _DURACAO.findall(frase):
            quantidade = int(numero) if numero.isdigit() else _NUMEROS_POR_EXTENSO[numero]
            base = "hora" if unidade.startswith("h") else ("mes" if unidade.startswith("mes") else unidade.rstrip("s"))
            horas = quantidade * _HORAS_POR_UNIDADE.get(base, 1)
            if horas > horas_maximas or (uteis and not aceitar_dias_uteis and base == "dia"):
                return f"{numero} {unidade}{uteis}".strip()
    return None


def termo_presente(termo: str, conceitos_op: set) -> bool:
    """
    O termo (âncora) aparece na resposta? Aceita os dois formatos de âncora:
      - conceito extraído automaticamente (ex.: "period", "bloquei");
      - palavra digitada à mão (ex.: "prazo"), reconhecendo os sinônimos do dicionário.
    Termo com várias palavras exige todas.
    """
    if "|" in termo:  # alternativas: basta uma ("72 horas|3 dias")
        alternativas = [a for a in termo.split("|") if a.strip()]
        return any(termo_presente(a, conceitos_op) for a in alternativas) if alternativas else True

    texto = normalizar_texto(termo)
    if not texto:
        return True
    if texto in conceitos_op:
        return True
    alvo = conceitos(termo)
    if alvo and alvo <= conceitos_op:
        return True
    radical = _radical(texto)
    return len(radical) >= 4 and any(radical in c for c in conceitos_op)  # compatibilidade com radicais parciais


def avaliar_resposta_processo(resposta_operador: str, passo: dict) -> dict:
    """
    Avalia a resposta do operador contra as regras de processo do passo:
      - Verifica se cumpre as âncoras obrigatórias
      - Compara similaridade com as respostas aceitas / resposta esperada
      - Detecta se algum desvio mapeado foi disparado
    """
    conceitos_op = conceitos(resposta_operador)
    texto_norm = normalizar_texto(resposta_operador)

    # 1. Similaridade máxima considerando a esperada e todas as aceitas
    candidatas = [passo.get("resposta_esperada", "")] + passo.get("respostas_aceitas", [])
    candidatas = [c for c in candidatas if c]
    
    sim_max = 0.0
    for cand in candidatas:
        s = similaridade(resposta_operador, cand)
        if s > sim_max:
            sim_max = s

    # 2. Checagem de Âncoras
    ancoras = passo.get("ancoras", [])
    ancoras_atendidas = []
    ancoras_faltantes = []

    for anc in ancoras:
        if termo_presente(anc, conceitos_op):
            ancoras_atendidas.append(anc)
        else:
            ancoras_faltantes.append(anc)

    # 3. Detecção de Desvios configurados
    desvios = passo.get("desvios", [])
    desvio_disparado = None

    for d in desvios:
        gatilho = d.get("gatilho", {})
        tipo_gatilho = gatilho.get("tipo", "ancora_faltante")

        # Gatilho por âncora faltante
        if tipo_gatilho == "ancora_faltante":
            termos_necessarios = gatilho.get("termos_faltantes", [])
            # Se qualquer um dos termos necessários estiver ausente na resposta
            faltando = False
            for termo in termos_necessarios:
                if not termo_presente(termo, conceitos_op):
                    faltando = True
                    break
            if faltando:
                desvio_disparado = d
                break

        # Gatilho por termos proibidos / palavras evasivas
        elif tipo_gatilho == "termos_proibidos":
            proibidos = gatilho.get("termos", [])
            excecoes = [normalizar_texto(e) for e in gatilho.get("excecoes", []) if e]
            if not any(e in texto_norm for e in excecoes):  # ex.: "não posso garantir" não é uma garantia
                for p in proibidos:
                    if normalizar_texto(p) in texto_norm:
                        desvio_disparado = d
                        break
            if desvio_disparado:
                break

        # Gatilho por prazo acima do limite regulatório (ex.: bloqueio cautelar > 72 horas)
        elif tipo_gatilho == "prazo_maximo":
            achado = prazo_acima_do_limite(
                resposta_operador, int(gatilho.get("horas", 72)), gatilho.get("contexto"),
                gatilho.get("excecoes"), bool(gatilho.get("aceitar_dias_uteis")))
            if achado:
                desvio_disparado = d
                break

        # Gatilho por similaridade com exemplo ruim prévio
        elif tipo_gatilho == "exemplo_ruim":
            exemplo = gatilho.get("exemplo", "")
            if exemplo and similaridade(resposta_operador, exemplo) >= 0.70:
                desvio_disparado = d
                break

    return {
        "similaridade": round(sim_max, 2),
        "ancoras_atendidas": ancoras_atendidas,
        "ancoras_faltantes": ancoras_faltantes,
        "desvio_disparado": desvio_disparado,
        "processo_ok": (len(ancoras_faltantes) == 0 and desvio_disparado is None and sim_max >= 0.50),
    }


def simular_reacao_especialista(resposta_teste: str, passo: dict) -> dict:
    """
    Função utilitária para a interface de calibração: permite que o especialista
    digite uma resposta e veja instantaneamente como o cliente reagiria.
    """
    avaliacao = avaliar_resposta_processo(resposta_teste, passo)
    
    if avaliacao["desvio_disparado"]:
        desvio = avaliacao["desvio_disparado"]
        return {
            "status": "reforco",
            "fala_cliente": desvio.get("reforco_cliente", "Poderia esclarecer melhor?"),
            "motivo": desvio.get("descricao", "Desvio de procedimento detectado."),
            "proxima_esperada": desvio.get("reorientacao_esperada", passo.get("resposta_esperada")),
            "detalhes": avaliacao,
        }
    
    if avaliacao["similaridade"] >= 0.60:
        return {
            "status": "avancar",
            "fala_cliente": "Entendi perfeitamente. Vamos prosseguir.",
            "motivo": "Resposta coerente e dentro do processo.",
            "detalhes": avaliacao,
        }

    return {
        "status": "repetir",
        "fala_cliente": "Desculpe, não entendi como isso responde ao que eu perguntei.",
        "motivo": "Resposta abaixo da coerência mínima esperada.",
        "detalhes": avaliacao,
    }


# ---------------------------------------------------------------- validação do que o supervisor salva

import re as _re

from services.cenario_service import CLIENTE_MAX, CLIENTE_MIN, RESPOSTA_MAX, RESPOSTA_MIN

TIPOS_GATILHO = ("ancora_faltante", "termos_proibidos", "prazo_maximo", "exemplo_ruim")
MAX_RESPOSTAS_ACEITAS = 10
MAX_ANCORAS = 15
MAX_DESVIOS = 10
MAX_RESPOSTAS_PARA_EXTRAIR = 20
_ID_VALIDO = _re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def _texto(valor, minimo, maximo, rotulo, erros, obrigatorio=True):
    """Texto dentro dos limites; devolve o texto limpo ou None (registrando o erro)."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if obrigatorio:
            erros.append(f"{rotulo}: preencha o campo.")
        return None
    if not isinstance(valor, str):
        erros.append(f"{rotulo}: deve ser um texto.")
        return None
    limpo = valor.strip()
    if not (minimo <= len(limpo) <= maximo):
        erros.append(f"{rotulo}: deve ter de {minimo} a {maximo} caracteres.")
        return None
    return limpo


def _lista(valor, minimo, maximo, max_itens, rotulo, erros):
    """Lista de textos sem vazios nem repetidos (mantendo a ordem)."""
    if valor is None:
        return []
    if not isinstance(valor, list):
        erros.append(f"{rotulo}: deve ser uma lista.")
        return []
    if len(valor) > max_itens:
        erros.append(f"{rotulo}: no máximo {max_itens} itens.")
        return []
    saida = []
    for item in valor:
        texto = _texto(item, minimo, maximo, rotulo, erros, obrigatorio=False)
        if texto and texto not in saida:
            saida.append(texto)
    return saida


def _validar_desvio(desvio, numero, erros):
    rotulo = f"Desvio {numero}"
    if not isinstance(desvio, dict):
        erros.append(f"{rotulo}: formato inválido.")
        return None

    gatilho = desvio.get("gatilho")
    if not isinstance(gatilho, dict) or gatilho.get("tipo") not in TIPOS_GATILHO:
        erros.append(f"{rotulo}: tipo de gatilho inválido.")
        return None
    tipo = gatilho["tipo"]

    if tipo == "ancora_faltante":
        termos = _lista(gatilho.get("termos_faltantes"), 1, 80, 10, f"{rotulo} (termos)", erros)
        if not termos:
            erros.append(f"{rotulo}: informe pelo menos um termo que o operador precisa citar.")
            return None
        gatilho_limpo = {"tipo": tipo, "termos_faltantes": termos}
    elif tipo == "termos_proibidos":
        termos = _lista(gatilho.get("termos"), 1, 60, 20, f"{rotulo} (termos proibidos)", erros)
        if not termos:
            erros.append(f"{rotulo}: informe pelo menos um termo proibido.")
            return None
        gatilho_limpo = {"tipo": tipo, "termos": termos}
        excecoes = _lista(gatilho.get("excecoes"), 1, 60, 10, f"{rotulo} (exceções)", erros)
        if excecoes:
            gatilho_limpo["excecoes"] = excecoes
    elif tipo == "prazo_maximo":
        horas = gatilho.get("horas")
        if not (isinstance(horas, int) and not isinstance(horas, bool) and 1 <= horas <= 8760):
            erros.append(f"{rotulo}: informe o prazo máximo em horas (1 a 8760).")
            return None
        gatilho_limpo = {
            "tipo": tipo, "horas": horas,
            "contexto": _lista(gatilho.get("contexto"), 2, 40, 10, f"{rotulo} (contexto)", erros),
            "excecoes": _lista(gatilho.get("excecoes"), 2, 40, 10, f"{rotulo} (exceções)", erros),
        }
        if gatilho.get("aceitar_dias_uteis") is True:
            gatilho_limpo["aceitar_dias_uteis"] = True
    else:
        exemplo = _texto(gatilho.get("exemplo"), 5, RESPOSTA_MAX, f"{rotulo} (exemplo ruim)", erros)
        if exemplo is None:
            return None
        gatilho_limpo = {"tipo": tipo, "exemplo": exemplo}

    reforco = _texto(desvio.get("reforco_cliente"), 3, CLIENTE_MAX, f"{rotulo} (reforço do cliente)", erros)
    if reforco is None:
        return None

    identificador = desvio.get("id")
    if not (isinstance(identificador, str) and _ID_VALIDO.match(identificador)):
        identificador = f"desvio_{numero - 1}"

    limpo = {"id": identificador, "gatilho": gatilho_limpo, "reforco_cliente": reforco}
    for chave, maximo in (("descricao", 200), ("reorientacao_esperada", RESPOSTA_MAX),
                          ("reconhecimento_cliente", 300), ("fonte", 300)):
        valor = _texto(desvio.get(chave), 1, maximo, f"{rotulo} ({chave})", erros, obrigatorio=False)
        if valor:
            limpo[chave] = valor
    return limpo


def validar_passo_calibrado(passo):
    """
    Valida e limpa o passo enviado pelo calibrador. Só passam chaves conhecidas e valores nos limites.
    Retorna (passo_limpo, erros); com erros, o passo NÃO deve ser salvo (um passo quebrado impediria
    novas simulações).
    """
    if not isinstance(passo, dict):
        return None, ["O passo deve ser um objeto."]

    erros = []
    cliente = _texto(passo.get("cliente"), CLIENTE_MIN, CLIENTE_MAX, "Fala do cliente", erros)
    resposta = _texto(passo.get("resposta_esperada"), RESPOSTA_MIN, RESPOSTA_MAX, "Resposta esperada", erros)
    aceitas = _lista(passo.get("respostas_aceitas"), RESPOSTA_MIN, RESPOSTA_MAX, MAX_RESPOSTAS_ACEITAS,
                     "Respostas aceitas", erros)
    ancoras = _lista(passo.get("ancoras"), 2, 40, MAX_ANCORAS, "Âncoras", erros)

    desvios_brutos = passo.get("desvios")
    desvios = []
    if desvios_brutos is not None:
        if not isinstance(desvios_brutos, list) or len(desvios_brutos) > MAX_DESVIOS:
            erros.append(f"Desvios: deve ser uma lista de no máximo {MAX_DESVIOS}.")
        else:
            for numero, bruto in enumerate(desvios_brutos, start=1):
                limpo = _validar_desvio(bruto, numero, erros)
                if limpo:
                    desvios.append(limpo)

    if erros:
        return None, erros

    limpo = {"cliente": cliente, "resposta_esperada": resposta}
    if aceitas:
        limpo["respostas_aceitas"] = aceitas
    if ancoras:
        limpo["ancoras"] = ancoras
    if desvios:
        limpo["desvios"] = desvios
    return limpo, []


def validar_respostas_para_extrair(respostas):
    """Lista de respostas de referência para extrair âncoras. Retorna (lista_limpa, erros)."""
    erros = []
    if not isinstance(respostas, list) or not respostas:
        return [], ["Informe uma lista com pelo menos uma resposta."]
    if len(respostas) > MAX_RESPOSTAS_PARA_EXTRAIR:
        return [], [f"No máximo {MAX_RESPOSTAS_PARA_EXTRAIR} respostas."]
    limpas = []
    for item in respostas:
        texto = _texto(item, 1, RESPOSTA_MAX, "Resposta", erros, obrigatorio=False)
        if texto:
            limpas.append(texto)
    if not limpas and not erros:
        erros.append("Informe pelo menos uma resposta com texto.")
    return limpas, erros
