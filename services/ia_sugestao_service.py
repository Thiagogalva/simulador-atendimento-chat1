"""
Serviço de IA generativa gratuita (Google Gemini / OpenAI-compatível) para auxiliar
o supervisor na calibração e criação de roteiros de atendimento.

A simulação em tempo de execução com o operador continua 100% local, rápida e sem custo.
A IA é utilizada exclusivamente como copiloto na tela do Calibrador.
"""
import json
import logging
import re
import socket
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

import config

logger = logging.getLogger(__name__)


class IAIndisponivelErro(Exception):
    def __init__(self, mensagem: str, motivo: str = "erro"):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.motivo = motivo


def ia_disponivel() -> bool:
    """Verifica se há credenciais ou endpoint configurado para uso da IA."""
    chave = getattr(config, "LLM_API_KEY", "") or getattr(config, "GEMINI_API_KEY", "")
    url = getattr(config, "LLM_BASE_URL", "")
    # Se apontar para localhost (ex: Ollama local), chave não é obrigatória
    if "localhost" in url or "127.0.0.1" in url:
        return True
    return bool(chave and url.startswith(("http://", "https://")))


def status_ia() -> Dict[str, Any]:
    """Retorna o estado da configuração da IA para exibição na interface."""
    chave = getattr(config, "LLM_API_KEY", "") or getattr(config, "GEMINI_API_KEY", "")
    modelo = getattr(config, "LLM_MODEL", "gemini-1.5-flash")
    url = getattr(config, "LLM_BASE_URL", "")

    provedor = "Gemini"
    if "api.groq.com" in url:
        provedor = "Groq"
    elif "localhost" in url or "127.0.0.1" in url:
        provedor = "Ollama Local"
    elif "openai.com" in url:
        provedor = "OpenAI"

    return {
        "disponivel": ia_disponivel(),
        "modelo": modelo,
        "provedor": provedor,
        "tem_chave": bool(chave),
    }


def _chamar_api_chat(mensagens: List[Dict[str, str]], temperatura: float = 0.3) -> str:
    """Envia requisição para endpoint compatível com OpenAI (Gemini, Groq, Ollama)."""
    if not ia_disponivel():
        raise IAIndisponivelErro(
            "IA não configurada. Defina a variável GEMINI_API_KEY no ambiente para habilitar as sugestões.",
            motivo="nao_configurado"
        )

    chave = getattr(config, "LLM_API_KEY", "") or getattr(config, "GEMINI_API_KEY", "")
    base_url = getattr(config, "LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
    modelo = getattr(config, "LLM_MODEL", "gemini-1.5-flash")
    timeout = int(getattr(config, "LLM_TIMEOUT", 20) or 20)

    endpoint = f"{base_url}/chat/completions"
    payload = {
        "model": modelo,
        "messages": mensagens,
        "temperature": temperatura,
        "response_format": {"type": "json_object"} if "gemini" in modelo or "openai" in base_url else None
    }
    # Remove chaves com None
    payload = {k: v for k, v in payload.items() if v is not None}

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "simulador-atendimento-supervisor/1.0"
    }
    if chave:
        headers["Authorization"] = f"Bearer {chave}"

    dados_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(endpoint, data=dados_bytes, headers=headers, method="POST")

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            corpo = resp.read()
    except urllib.error.HTTPError as e:
        detalhe = ""
        try:
            detalhe = e.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        logger.warning("Falha HTTP na API de IA: %s - %s", e.code, detalhe)
        if e.code in (401, 403):
            raise IAIndisponivelErro("Chave da API de IA (GEMINI_API_KEY) inválida ou sem permissão.", motivo="auth")
        if e.code == 429:
            raise IAIndisponivelErro("Limite de requisições do provedor de IA atingido. Tente em instantes.", motivo="rate_limit")
        raise IAIndisponivelErro(f"Erro do provedor de IA (código HTTP {e.code}).", motivo="http_error")
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
        logger.warning("Falha de conexão com provedor de IA: %s", e)
        raise IAIndisponivelErro("Não foi possível conectar ao provedor de IA. Verifique sua conexão.", motivo="conexao")

    try:
        dados = json.loads(corpo.decode("utf-8"))
        texto = dados["choices"][0]["message"]["content"]
    except Exception as e:
        logger.error("Resposta inválida da API de IA: %s", e)
        raise IAIndisponivelErro("Resposta inesperada do provedor de IA.", motivo="formato")

    return texto or ""


def _extrair_json(texto: str) -> Dict[str, Any]:
    """Extrai objeto JSON de blocos de código markdown ou texto livre."""
    texto = texto.strip()
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", texto, re.DOTALL)
    if match:
        texto = match.group(1).strip()
    elif texto.startswith("{") and texto.endswith("}"):
        pass
    else:
        # Tenta encontrar primeiro { e último }
        inicio = texto.find("{")
        fim = texto.rfind("}")
        if inicio != -1 and fim != -1:
            texto = texto[inicio:fim + 1]

    try:
        return json.loads(texto)
    except json.JSONDecodeError as e:
        raise IAIndisponivelErro(f"A IA não retornou um formato JSON válido: {e}", motivo="json_invalido")


def sugerir_calibracao_passo(cenario_titulo: str, cliente_fala: str, resposta_esperada: str) -> Dict[str, Any]:
    """
    Gera variações aceitas de resposta, âncoras conceituais e sugestões de desvios para uma etapa.
    """
    prompt_sistema = (
        "Você é um especialista sênior em treinamento de atendimento bancário (SAC e canais digitais). "
        "Sua função é auxiliar o supervisor a calibrar o simulador para avaliar atendentes. "
        "Você deve sugerir:\n"
        "1) 3 a 5 variações realistas de respostas que atendentes excelentes dariam (empáticas, corretas e profissionais);\n"
        "2) 3 a 5 âncoras (palavras ou conceitos-chave essenciais que não podem faltar);\n"
        "3) 1 ou 2 desvios comuns (erros típicos de atendentes iniciantes, termos proibidos, a pergunta de reação do cliente e a reorientação).\n\n"
        "Responda ESTRITAMENTE em formato JSON com o seguinte schema:\n"
        "{\n"
        '  "respostas_aceitas": ["variação 1...", "variação 2..."],\n'
        '  "ancoras": ["conceito 1", "conceito 2"],\n'
        '  "desvios": [\n'
        "    {\n"
        '      "descricao": "Nome do desvio",\n'
        '      "tipo_gatilho": "termos_proibidos",\n'
        '      "termos": ["termo1", "termo2"],\n'
        '      "reforco_cliente": "Pergunta do cliente reagindo ao erro",\n'
        '      "reorientacao_esperada": "Como o atendente deveria responder corretamente",\n'
        '      "fonte": "Regra operacional interna / Código de Defesa do Consumidor"\n'
        "    }\n"
        "  ]\n"
        "}"
    )

    prompt_usuario = (
        f"Cenário do Atendimento: {cenario_titulo}\n"
        f"Mensagem do Cliente: \"{cliente_fala}\"\n"
        f"Resposta-base esperada: \"{resposta_esperada}\"\n\n"
        "Gere as variações aceitas, as âncoras essenciais e os desvios típicos para esta etapa."
    )

    mensagens = [
        {"role": "system", "content": prompt_sistema},
        {"role": "user", "content": prompt_usuario}
    ]

    texto_resposta = _chamar_api_chat(mensagens, temperatura=0.3)
    resultado = _extrair_json(texto_resposta)

    # Normalizações e garantias de tipagem
    respostas_aceitas = [str(r).strip() for r in resultado.get("respostas_aceitas", []) if str(r).strip()]
    ancoras = [str(a).strip().lower() for a in resultado.get("ancoras", []) if str(a).strip()]
    desvios = []

    for d in resultado.get("desvios", []):
        if not isinstance(d, dict):
            continue
        termos = [str(t).strip() for t in d.get("termos", []) if str(t).strip()]
        if not termos:
            continue
        desvios.append({
            "id": f"desvio_ia_{abs(hash(d.get('descricao', '')))}"[0:20],
            "descricao": str(d.get("descricao", "Desvio sugerido por IA")).strip(),
            "gatilho": {
                "tipo": d.get("tipo_gatilho", "termos_proibidos"),
                "termos": termos,
                "excecoes": []
            },
            "reforco_cliente": str(d.get("reforco_cliente", "Poderia esclarecer melhor essa informação?")).strip(),
            "reorientacao_esperada": str(d.get("reorientacao_esperada", resposta_esperada)).strip(),
            "fonte": str(d.get("fonte", "Sugestão IA / Procedimento Operacional")).strip()
        })

    return {
        "sucesso": True,
        "respostas_aceitas": respostas_aceitas,
        "ancoras": ancoras,
        "desvios": desvios
    }
