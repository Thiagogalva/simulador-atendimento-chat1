import json
from datetime import datetime, timezone

from database.connection import get_connection
from services.semantica_service import similaridade


def _agora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def registrar_resposta_aprendida(cenario_id: int, etapa: int, resposta: str, coerencia: float,
                                 operador_id: int = None, operador_nome: str = None) -> bool:
    """
    Registra uma resposta de alto desempenho (Active Learning).
    Evita duplicatas e atualiza o repertório do cenário.
    """
    resposta = (resposta or "").strip()
    if not resposta or coerencia < 88.0:
        return False

    conn = get_connection()
    try:
        # 1. Verifica se já existe resposta igual ou muito parecida ativa para este passo
        linhas = conn.cursor().execute(
            "SELECT resposta_texto FROM respostas_aprendidas WHERE cenario_id = ? AND etapa = ? AND ativo = 1",
            (cenario_id, etapa)
        ).fetchall()
        for r in linhas:
            if similaridade(resposta, r["resposta_texto"]) >= 0.90:
                return False  # Já aprendida / muito semelhante

        # 2. Insere no histórico de respostas aprendidas
        conn.cursor().execute(
            "INSERT INTO respostas_aprendidas (cenario_id, etapa, resposta_texto, coerencia, operador_id, operador_nome, ativo, criado_em) "
            "VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
            (cenario_id, etapa, resposta, round(coerencia, 1), operador_id, operador_nome or "Operador", _agora_iso())
        )

        # 3. Incorpora no fluxo_json do cenário
        row = conn.cursor().execute("SELECT fluxo_json FROM cenarios WHERE id = ?", (cenario_id,)).fetchone()
        if row:
            fluxo = json.loads(row["fluxo_json"])
            if 0 <= etapa < len(fluxo):
                passo = fluxo[etapa]
                aceitas = passo.get("respostas_aceitas", [])
                if resposta not in aceitas:
                    aceitas.append(resposta)
                    passo["respostas_aceitas"] = aceitas
                    conn.cursor().execute(
                        "UPDATE cenarios SET fluxo_json = ?, atualizado_em = ? WHERE id = ?",
                        (json.dumps(fluxo, ensure_ascii=False), _agora_iso(), cenario_id)
                    )

        conn.commit()
        return True
    finally:
        conn.close()


def listar_respostas_aprendidas(cenario_id: int, etapa: int = None) -> list:
    conn = get_connection()
    try:
        filtro_etapa = "AND etapa = ?" if etapa is not None else ""
        params = (cenario_id, etapa) if etapa is not None else (cenario_id,)
        linhas = conn.cursor().execute(
            f"SELECT * FROM respostas_aprendidas WHERE cenario_id = ? {filtro_etapa} AND ativo = 1 ORDER BY id DESC",
            params
        ).fetchall()
        return [dict(r) for r in linhas]
    finally:
        conn.close()


def remover_resposta_aprendida(aprendida_id: int) -> bool:
    """
    Remove uma resposta aprendida e limpa sua presença no cenário (Rollback).
    """
    conn = get_connection()
    try:
        row = conn.cursor().execute(
            "SELECT cenario_id, etapa, resposta_texto FROM respostas_aprendidas WHERE id = ?",
            (aprendida_id,)
        ).fetchone()
        if not row:
            return False

        cenario_id, etapa, texto = row["cenario_id"], row["etapa"], row["resposta_texto"]

        # Desativa no banco
        conn.cursor().execute("UPDATE respostas_aprendidas SET ativo = 0 WHERE id = ?", (aprendida_id,))

        # Remove de respostas_aceitas no cenário
        c_row = conn.cursor().execute("SELECT fluxo_json FROM cenarios WHERE id = ?", (cenario_id,)).fetchone()
        if c_row:
            fluxo = json.loads(c_row["fluxo_json"])
            if 0 <= etapa < len(fluxo):
                passo = fluxo[etapa]
                aceitas = passo.get("respostas_aceitas", [])
                if texto in aceitas:
                    aceitas.remove(texto)
                    passo["respostas_aceitas"] = aceitas
                    conn.cursor().execute(
                        "UPDATE cenarios SET fluxo_json = ?, atualizado_em = ? WHERE id = ?",
                        (json.dumps(fluxo, ensure_ascii=False), _agora_iso(), cenario_id)
                    )

        conn.commit()
        return True
    finally:
        conn.close()


def limpar_respostas_aprendidas_passo(cenario_id: int, etapa: int) -> int:
    """
    Limpa todas as respostas aprendidas de um passo (Reset de contaminação).
    """
    conn = get_connection()
    try:
        linhas = conn.cursor().execute(
            "SELECT id, resposta_texto FROM respostas_aprendidas WHERE cenario_id = ? AND etapa = ? AND ativo = 1",
            (cenario_id, etapa)
        ).fetchall()
        textos_para_remover = set(r["resposta_texto"] for r in linhas)

        conn.cursor().execute(
            "UPDATE respostas_aprendidas SET ativo = 0 WHERE cenario_id = ? AND etapa = ?",
            (cenario_id, etapa)
        )

        c_row = conn.cursor().execute("SELECT fluxo_json FROM cenarios WHERE id = ?", (cenario_id,)).fetchone()
        if c_row:
            fluxo = json.loads(c_row["fluxo_json"])
            if 0 <= etapa < len(fluxo):
                passo = fluxo[etapa]
                aceitas = passo.get("respostas_aceitas", [])
                passo["respostas_aceitas"] = [r for r in aceitas if r not in textos_para_remover]
                conn.cursor().execute(
                    "UPDATE cenarios SET fluxo_json = ?, atualizado_em = ? WHERE id = ?",
                    (json.dumps(fluxo, ensure_ascii=False), _agora_iso(), cenario_id)
                )

        conn.commit()
        return len(linhas)
    finally:
        conn.close()
