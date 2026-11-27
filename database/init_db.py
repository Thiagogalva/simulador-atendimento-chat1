from database.connection import get_connection, usando_postgres

# Colunas adicionadas depois da primeira versão (aplicadas também a bancos já existentes).
COLUNAS_NOVAS = {
    "mensagens": {
        "humor": "TEXT",
    },
    "atendimentos": {
        "irritacao": "INTEGER NOT NULL DEFAULT 0",
        "tentativas_etapa": "INTEGER NOT NULL DEFAULT 0",
        "encerrado_por_cliente": "INTEGER NOT NULL DEFAULT 0",
        "modo": "TEXT NOT NULL DEFAULT 'avaliacao'",
        "dica_nivel": "INTEGER NOT NULL DEFAULT 0",
        "dicas_usadas": "INTEGER NOT NULL DEFAULT 0",
        "cenario_id": "INTEGER",
        "palavras_criticas_json": "TEXT",
        "pedidos_espera": "INTEGER NOT NULL DEFAULT 0",
        "regras_json": "TEXT",
    },
    "cenarios": {
        "regras_json": "TEXT",
    },
    "operadores": {
        "papel": "TEXT NOT NULL DEFAULT 'operador'",
        "ativo": "INTEGER NOT NULL DEFAULT 1",
        "senha_temporaria": "INTEGER NOT NULL DEFAULT 0",
        "recuperacao_hash": "TEXT",
    },
    "simulacoes": {
        "modo": "TEXT NOT NULL DEFAULT 'avaliacao'",
        "feedback_texto": "TEXT",
        "feedback_origem": "TEXT",
    },
    "avaliacoes": {
        "etapa": "INTEGER",
        "resposta_texto": "TEXT",
        "feedback_texto": "TEXT",
        "feedback_origem": "TEXT",
    },
}


def colunas_existentes(cursor, tabela: str) -> set:
    """Nomes das colunas da tabela (aceita cursor do wrapper ou do sqlite3 puro)."""
    if getattr(cursor, "postgres", False):
        linhas = cursor.execute(
            "SELECT column_name AS name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = ?",
            (tabela,)
        ).fetchall()
    else:
        linhas = cursor.execute(f"PRAGMA table_info({tabela})").fetchall()
    return {linha["name"] for linha in linhas}


def garantir_colunas(cursor):
    for tabela, colunas in COLUNAS_NOVAS.items():
        existentes = colunas_existentes(cursor, tabela)
        for nome, definicao in colunas.items():
            if nome not in existentes:
                cursor.execute(f"ALTER TABLE {tabela} ADD COLUMN {nome} {definicao}")


def _tabelas(pk: str) -> list:
    """DDL das tabelas; `pk` é a definição de chave primária auto-incremental do dialeto."""
    return [
        f"""
        CREATE TABLE IF NOT EXISTS usuarios (
            id {pk},
            usuario_uuid TEXT UNIQUE NOT NULL,
            criado_em TEXT NOT NULL
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS atendimentos (
            id {pk},
            usuario_uuid TEXT NOT NULL,
            id_publico INTEGER NOT NULL,
            titulo TEXT NOT NULL,
            fluxo_json TEXT NOT NULL,
            etapa_atual INTEGER NOT NULL DEFAULT 0,
            total_erros INTEGER NOT NULL DEFAULT 0,
            total_respostas INTEGER NOT NULL DEFAULT 0,
            media_coerencia DOUBLE PRECISION NOT NULL DEFAULT 0,
            media_empatia DOUBLE PRECISION NOT NULL DEFAULT 0,
            media_tempo DOUBLE PRECISION NOT NULL DEFAULT 0,
            resposta_esperada TEXT NOT NULL,
            finalizado INTEGER NOT NULL DEFAULT 0,
            bloqueado_tempo INTEGER NOT NULL DEFAULT 0,
            ultimo_tempo_backend DOUBLE PRECISION,
            UNIQUE(usuario_uuid, id_publico)
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS mensagens (
            id {pk},
            atendimento_id INTEGER NOT NULL,
            tipo TEXT NOT NULL,
            texto TEXT NOT NULL,
            criado_em TEXT NOT NULL,
            FOREIGN KEY (atendimento_id) REFERENCES atendimentos (id)
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS avaliacoes (
            id {pk},
            atendimento_id INTEGER NOT NULL,
            erros INTEGER NOT NULL DEFAULT 0,
            coerencia INTEGER NOT NULL DEFAULT 0,
            empatia INTEGER NOT NULL DEFAULT 0,
            tempo INTEGER NOT NULL DEFAULT 0,
            tempo_segundos DOUBLE PRECISION NOT NULL DEFAULT 0,
            avisos_json TEXT NOT NULL DEFAULT '[]',
            criado_em TEXT NOT NULL,
            FOREIGN KEY (atendimento_id) REFERENCES atendimentos (id)
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS operadores (
            id {pk},
            usuario TEXT UNIQUE NOT NULL,
            nome TEXT NOT NULL,
            senha_hash TEXT NOT NULL,
            criado_em TEXT NOT NULL
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS simulacoes (
            id {pk},
            operador_id INTEGER NOT NULL,
            iniciada_em DOUBLE PRECISION NOT NULL,
            finalizada_em TEXT NOT NULL,
            nota_geral DOUBLE PRECISION NOT NULL,
            nivel TEXT NOT NULL,
            media_coerencia DOUBLE PRECISION NOT NULL DEFAULT 0,
            media_empatia DOUBLE PRECISION NOT NULL DEFAULT 0,
            media_tempo DOUBLE PRECISION NOT NULL DEFAULT 0,
            total_erros INTEGER NOT NULL DEFAULT 0,
            total_atendimentos INTEGER NOT NULL DEFAULT 0,
            detalhes_json TEXT NOT NULL DEFAULT '[]',
            UNIQUE(operador_id, iniciada_em),
            FOREIGN KEY (operador_id) REFERENCES operadores (id)
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS cenarios (
            id {pk},
            titulo TEXT NOT NULL,
            fluxo_json TEXT NOT NULL,
            palavras_criticas_json TEXT NOT NULL DEFAULT '[]',
            ativo INTEGER NOT NULL DEFAULT 1,
            ordem INTEGER NOT NULL DEFAULT 0,
            criado_por INTEGER,
            criado_em TEXT NOT NULL,
            atualizado_em TEXT NOT NULL
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS auditoria (
            id {pk},
            ator_id INTEGER,
            acao TEXT NOT NULL,
            alvo_id INTEGER,
            detalhes TEXT,
            criado_em TEXT NOT NULL
        )""",
        f"""
        CREATE TABLE IF NOT EXISTS respostas_aprendidas (
            id {pk},
            cenario_id INTEGER NOT NULL,
            etapa INTEGER NOT NULL,
            resposta_texto TEXT NOT NULL,
            coerencia DOUBLE PRECISION NOT NULL,
            operador_id INTEGER,
            operador_nome TEXT,
            ativo INTEGER NOT NULL DEFAULT 1,
            criado_em TEXT NOT NULL,
            FOREIGN KEY (cenario_id) REFERENCES cenarios (id),
            FOREIGN KEY (operador_id) REFERENCES operadores (id)
        )""",
        "CREATE INDEX IF NOT EXISTS idx_simulacoes_operador ON simulacoes (operador_id, finalizada_em)",
        "CREATE INDEX IF NOT EXISTS idx_simulacoes_data ON simulacoes (finalizada_em)",
        "CREATE INDEX IF NOT EXISTS idx_respostas_aprendidas ON respostas_aprendidas (cenario_id, etapa, ativo)",
    ]


def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    postgres = usando_postgres()

    if postgres:
        # Evita corrida entre instâncias que sobem ao mesmo tempo (liberado no commit).
        cursor.execute("SELECT pg_advisory_xact_lock(724001)")

    pk = "SERIAL PRIMARY KEY" if postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    for ddl in _tabelas(pk):
        cursor.execute(ddl)

    garantir_colunas(cursor)
    semear_cenarios(cursor)
    atualizar_cenario_pix(cursor)
    atualizar_cenarios_base(cursor)

    conn.commit()
    conn.close()


def atualizar_cenarios_base(cursor):
    """
    Garante a separação clara entre Cesta de Serviços, Pix e Bloqueio de Conta em bancos existentes,
    renomeando e ajustando os cenários originais que misturavam os temas.
    """
    import json
    from datetime import datetime, timezone
    from data.base_atendimentos import BASE_ATENDIMENTOS

    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # Cenário 0: "Tarifa / estorno" -> "Tarifa / cesta de serviços"
    linhas_0 = cursor.execute("SELECT id, titulo, fluxo_json FROM cenarios WHERE titulo = ?", ("Tarifa / estorno",)).fetchall()
    for linha in linhas_0:
        cursor.execute(
            "UPDATE cenarios SET titulo = ?, fluxo_json = ?, atualizado_em = ? WHERE id = ?",
            (BASE_ATENDIMENTOS[0]["titulo"], json.dumps(BASE_ATENDIMENTOS[0]["fluxo"], ensure_ascii=False), agora, linha["id"]),
        )

    # Cenário 2: "Conta bloqueada / Pix indisponível" -> "Conta bloqueada / movimentação indisponível"
    linhas_2 = cursor.execute("SELECT id, titulo, fluxo_json FROM cenarios WHERE titulo = ?", ("Conta bloqueada / Pix indisponível",)).fetchall()
    for linha in linhas_2:
        cursor.execute(
            "UPDATE cenarios SET titulo = ?, fluxo_json = ?, atualizado_em = ? WHERE id = ?",
            (BASE_ATENDIMENTOS[2]["titulo"], json.dumps(BASE_ATENDIMENTOS[2]["fluxo"], ensure_ascii=False), agora, linha["id"]),
        )


def atualizar_cenario_pix(cursor):
    """
    Bancos criados antes da calibração do Pix (Banco Central/Bradesco) recebem o roteiro novo, mas SÓ se o
    cenário continua exatamente como foi semeado. Se um supervisor já editou, nada é sobrescrito.
    """
    import json
    from datetime import datetime, timezone

    from data.calibracao_pix import FLUXO_PIX_BLOQUEIO_CAUTELAR
    from data.migracoes_cenarios import FLUXO_PIX_ANTERIOR, TITULO_PIX

    linhas = cursor.execute("SELECT id, fluxo_json FROM cenarios WHERE titulo = ?", (TITULO_PIX,)).fetchall()
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for linha in linhas:
        try:
            atual = json.loads(linha["fluxo_json"])
        except (TypeError, ValueError):
            continue
        if atual == FLUXO_PIX_ANTERIOR:
            cursor.execute(
                "UPDATE cenarios SET fluxo_json = ?, atualizado_em = ? WHERE id = ?",
                (json.dumps(FLUXO_PIX_BLOQUEIO_CAUTELAR, ensure_ascii=False), agora, linha["id"]),
            )


def semear_cenarios(cursor):
    """Na primeira execução, carrega os cenários iniciais (data/base_atendimentos.py) para o banco."""
    import json
    from datetime import datetime, timezone

    from data.base_atendimentos import BASE_ATENDIMENTOS
    from services.texto_service import PALAVRAS_CRITICAS

    total = cursor.execute("SELECT COUNT(*) AS n FROM cenarios").fetchone()["n"]
    if total:
        return

    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for posicao, item in enumerate(BASE_ATENDIMENTOS):
        cursor.execute(
            "INSERT INTO cenarios (titulo, fluxo_json, palavras_criticas_json, ativo, ordem, criado_em, atualizado_em) "
            "VALUES (?, ?, ?, 1, ?, ?, ?)",
            (
                item["titulo"],
                json.dumps(item["fluxo"], ensure_ascii=False),
                json.dumps(PALAVRAS_CRITICAS.get(item["titulo"].lower(), []), ensure_ascii=False),
                (posicao + 1) * 10,
                agora,
                agora,
            ),
        )
