"""
Cenário "Pix com bloqueio cautelar" calibrado com regras públicas.

Fontes (consultadas em novembro de 2026):
  * Banco Central do Brasil, Guia de implementação dos procedimentos de devolução no Pix (MED), v4.4,
    seção 4.3 (bloqueio cautelar e devolução);
  * Bradesco, Termo de Uso do Pix (cláusulas sobre bloqueio cautelar).

O que elas estabelecem e que este cenário valida:
  * o bloqueio cautelar é feito pelo banco que RECEBEU o Pix (não pelo Banco Central), em caso de suspeita
    de fraude, por no máximo 72 horas, para análise;
  * o cliente é comunicado do bloqueio e do resultado: sem indício de fraude o bloqueio é encerrado e o
    valor liberado; com fraude, o valor é devolvido ao pagador;
  * enquanto o valor está bloqueado, o cliente (recebedor) pode solicitar a devolução do valor INTEGRAL
    ao pagador pela área Pix do aplicativo;
  * o atendente não pode prometer liberação antes do fim da análise.

Regras de procedimento mudam: reveja o texto das fontes antes de alterar estes prazos.
"""

FONTE_BCB = "Banco Central do Brasil, Guia do MED (v4.4), seção 4.3"
FONTE_BRADESCO = "Bradesco, Termo de Uso do Pix (bloqueio cautelar)"
FONTE = f"{FONTE_BCB}; {FONTE_BRADESCO}"

RESPOSTA_PRAZO = (
    "Lamento muito pelo transtorno e entendo a gravidade da situação. No momento, esse tipo de bloqueio depende "
    "da análise de segurança e pode levar até 72 horas. Se não houver indício de fraude, o valor é liberado e "
    "você será avisado."
)
RESPOSTA_DEVOLUCAO = (
    "No momento, a liberação do valor só ocorre após a conclusão da análise e eu não consigo liberar manualmente "
    "por aqui. Mas, enquanto o valor estiver bloqueado, você pode solicitar a devolução do valor integral pela "
    "área Pix do aplicativo."
)

FLUXO_PIX_BLOQUEIO_CAUTELAR = [
    {
        "cliente": "Preciso que esse bloqueio seja liberado. Estou no banco para sacar meu dinheiro e a transferência foi feita de uma conta minha.",
        "resposta_esperada": "Entendo a urgência da sua situação. Vou verificar as informações no sistema para te orientar da forma mais clara possível.",
    },
    {
        "cliente": "A transferência veio da minha própria conta e o valor é meu.",
        "resposta_esperada": "Obrigada por explicar. Mesmo quando a transferência é de conta da mesma titularidade, o sistema pode aplicar bloqueio cautelar por segurança.",
        "ancoras": ["bloqueio cautelar", "segurança"],
        "desvios": [
            {
                "id": "pix_atribuiu_bacen",
                "descricao": "Atribuiu o bloqueio ao Banco Central (quem bloqueia é o banco que recebeu o Pix)",
                "gatilho": {"tipo": "termos_proibidos", "termos": [
                    "o banco central bloqueou", "foi o banco central", "o bacen bloqueou", "bacen bloqueou",
                    "banco central que bloqueou", "banco central travou"]},
                "reforco_cliente": "Como assim foi o Banco Central? Eu achei que o bloqueio fosse do próprio banco.",
                "reorientacao_esperada": "O bloqueio cautelar é feito pelo banco que recebeu o Pix, seguindo as regras do Banco Central, e é temporário.",
                "fonte": FONTE_BCB,
            },
        ],
    },
    {
        "cliente": "Minha mãe tem cirurgia amanhã e eu preciso desse valor agora.",
        "resposta_esperada": RESPOSTA_PRAZO,
        "ancoras": ["bloqueio", "análise", "72 horas", "avisado"],
        "desvios": [
            {
                "id": "pix_promessa",
                "descricao": "Prometeu ou garantiu a liberação antes do fim da análise",
                "gatilho": {
                    "tipo": "termos_proibidos",
                    "termos": ["eu garanto", "garanto que", "te garanto", "vou liberar", "libero agora", "libero o valor",
                               "prometo", "será liberado hoje", "liberado ainda hoje", "sem falta"],
                    "excecoes": ["não posso garantir", "não garanto", "não é possível garantir", "não prometo",
                                 "sem garantia"],
                },
                "reforco_cliente": "Então você me garante que o valor sai ainda hoje? Pode me prometer isso?",
                "reorientacao_esperada": "Não posso garantir a liberação: ela depende da conclusão da análise, que pode levar até 72 horas.",
                "fonte": FONTE,
            },
            {
                "id": "pix_prazo_acima_de_72h",
                "descricao": "Informou prazo do bloqueio acima de 72 horas",
                "gatilho": {
                    "tipo": "prazo_maximo", "horas": 72,
                    "contexto": ["bloqueio", "análise", "prazo", "liberad", "cautelar", "levar", "demora"],
                    "excecoes": ["devolu", "devolv", "contest", "reclama", "ouvidoria"],
                },
                "reforco_cliente": "Tudo isso? Pelo que sei, o bloqueio cautelar dura no máximo 72 horas.",
                "reorientacao_esperada": "Você tem razão: o bloqueio cautelar pode durar no máximo 72 horas, que é o prazo para concluir a análise.",
                "fonte": FONTE,
            },
            {
                "id": "pix_sem_prazo",
                "descricao": "Não informou o prazo máximo de 72 horas",
                "gatilho": {"tipo": "ancora_faltante", "termos_faltantes": ["72 horas|72h|3 dias|três dias"]},
                "reforco_cliente": "E quanto tempo isso pode levar? Preciso de um prazo.",
                "reorientacao_esperada": "O bloqueio cautelar pode durar até 72 horas, que é o prazo da análise de segurança.",
                "fonte": FONTE,
            },
        ],
    },
    {
        "cliente": "Então devolve o dinheiro para a conta de origem agora.",
        "resposta_esperada": RESPOSTA_DEVOLUCAO,
        "ancoras": ["devolução", "aplicativo", "valor integral"],
        "desvios": [
            {
                "id": "pix_negou_devolucao",
                "descricao": "Disse que o cliente não pode devolver o valor (ele pode, pelo aplicativo)",
                "gatilho": {
                    "tipo": "termos_proibidos",
                    "termos": ["não é possível devolver", "não tem como devolver", "não há como devolver",
                               "não dá para devolver", "você não pode devolver", "impossível devolver"],
                    "excecoes": ["pode solicitar a devolução", "você mesmo pode", "mas você pode"],
                },
                "reforco_cliente": "Mas disseram que eu mesmo posso devolver pelo aplicativo. Isso não é verdade?",
                "reorientacao_esperada": RESPOSTA_DEVOLUCAO,
                "fonte": FONTE_BCB,
            },
            {
                "id": "pix_sem_orientar_devolucao",
                "descricao": "Não orientou a devolução do valor integral pelo aplicativo",
                "gatilho": {"tipo": "ancora_faltante", "termos_faltantes": ["devolução|devolver", "aplicativo|app"]},
                "reforco_cliente": "Mas eu mesmo consigo devolver esse valor para quem me enviou? Preciso resolver isso rápido.",
                "reorientacao_esperada": RESPOSTA_DEVOLUCAO,
                "fonte": FONTE_BCB,
            },
        ],
    },
    {
        "cliente": "Vocês estão me causando transtorno e eu preciso de uma solução.",
        "resposta_esperada": "Compreendo a sua insatisfação. Para verificar a possibilidade de continuidade e orientação mais detalhada, vou direcionar o seu caso para o time especializado.",
    },
    {
        "cliente": "Obrigada.",
        "resposta_esperada": "Eu que agradeço. O especialista dará continuidade ao atendimento e seguirá com as orientações do seu caso.",
    },
]
