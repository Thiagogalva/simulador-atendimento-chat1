from data.calibracao_pix import FLUXO_PIX_BLOQUEIO_CAUTELAR

BASE_ATENDIMENTOS = [
    {
        "id": 0,
        "titulo": "Tarifa / cesta de serviços",
        "fluxo": [
            {
                "cliente": "Abri uma contestação sobre um valor cobrado de cesta de serviços na minha conta e ainda não tive retorno.",
                "resposta_esperada": "Entendo a sua situação. Vou te explicar como está o andamento da análise e o prazo previsto para retorno."
            },
            {
                "cliente": "No extrato ainda não aparece o estorno da tarifa.",
                "resposta_esperada": "Nesse caso, a análise ainda pode estar dentro do prazo. Como a solicitação foi registrada recentemente, o retorno pode levar até cinco dias úteis."
            },
            {
                "cliente": "Foi cobrada uma tarifa de cesta de serviços e eu não fui informada sobre isso.",
                "resposta_esperada": "Entendo o seu questionamento. Essa cobrança pode estar vinculada a um pacote de serviços contratado na abertura da conta ou em momento anterior."
            },
            {
                "cliente": "Mas eu deveria saber disso, correto?",
                "resposta_esperada": "Sim, é importante que você tenha clareza sobre qualquer serviço vinculado à sua conta. Posso te orientar também sobre como verificar ou alterar essa configuração."
            },
            {
                "cliente": "Eu só quero o valor de volta.",
                "resposta_esperada": "Entendo. Como já existe uma solicitação de estorno aberta, o ideal agora é aguardar a conclusão da análise dentro do prazo informado."
            },
            {
                "cliente": "Obrigada.",
                "resposta_esperada": "De nada. Agradeço o seu contato. Se precisar de mais alguma informação, estou à disposição."
            }
        ]
    },
    {
        "id": 1,
        "titulo": "Pix com bloqueio cautelar",
        "fluxo": FLUXO_PIX_BLOQUEIO_CAUTELAR  # calibrado com regras do Banco Central e do Bradesco
    },
    {
        "id": 2,
        "titulo": "Conta bloqueada / movimentação indisponível",
        "fluxo": [
            {
                "cliente": "Não consigo movimentar minha conta. Está dando erro.",
                "resposta_esperada": "Entendi. Vou verificar o que está acontecendo na sua conta. Peço só um momento, por gentileza."
            },
            {
                "cliente": "Qual é o problema?",
                "resposta_esperada": "Identifiquei que existe um bloqueio na sua conta neste momento, e por isso algumas movimentações podem ficar indisponíveis."
            },
            {
                "cliente": "Qual o motivo desse bloqueio? Preciso ir até a agência?",
                "resposta_esperada": "No momento, o motivo detalhado não aparece para mim aqui no atendimento. Esse caso precisa ser encaminhado ao setor responsável para análise."
            },
            {
                "cliente": "Posso resolver isso em uma agência?",
                "resposta_esperada": "Nesse caso, a orientação é seguir com a solicitação pelo canal responsável, porque a agência pode não conseguir concluir esse tipo de tratativa diretamente."
            },
            {
                "cliente": "O que vocês precisam para abrir essa solicitação?",
                "resposta_esperada": "Para abrir a solicitação, preciso do seu telefone com DDD, e-mail e do melhor horário para contato."
            },
            {
                "cliente": "Tenho salário para receber nessa conta. Como faço agora?",
                "resposta_esperada": "Entendo sua preocupação. Como existe um bloqueio ativo, o ideal é aguardar o retorno do setor responsável, que poderá orientar os próximos passos com segurança."
            },
            {
                "cliente": "Ok, só isso.",
                "resposta_esperada": "Perfeito. A solicitação já foi registrada. Agradeço o seu contato e, se precisar, estamos à disposição."
            }
        ]
    }
]
