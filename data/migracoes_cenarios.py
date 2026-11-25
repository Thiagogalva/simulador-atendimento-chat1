"""Versões anteriores de cenários-base, para atualizar bancos existentes só quando ninguém editou o cenário."""

TITULO_PIX = "Pix com bloqueio cautelar"

# Roteiro do cenário Pix antes da calibração com as regras do Banco Central e do Bradesco.
FLUXO_PIX_ANTERIOR = [{'cliente': 'Preciso que esse bloqueio seja liberado. Estou no banco para sacar meu dinheiro e a '
             'transferência foi feita de uma conta minha.',
  'resposta_esperada': 'Entendo a urgência da sua situação. Vou verificar as informações no sistema para te '
                       'orientar da forma mais clara possível.'},
 {'cliente': 'A transferência veio da minha própria conta e o valor é meu.',
  'resposta_esperada': 'Obrigada por explicar. Mesmo quando a transferência é de conta da mesma '
                       'titularidade, o sistema pode aplicar bloqueio cautelar por segurança.'},
 {'cliente': 'Minha mãe tem cirurgia amanhã e eu preciso desse valor agora.',
  'resposta_esperada': 'Lamento muito pelo transtorno e entendo a gravidade da situação. No momento, esse '
                       'tipo de bloqueio depende da análise de segurança e pode levar até 72 horas.'},
 {'cliente': 'Então devolve o dinheiro para a conta de origem agora.',
  'resposta_esperada': 'No momento, a liberação ou devolução do valor só ocorre após a conclusão da análise. '
                       'Eu não consigo fazer essa liberação manualmente por aqui.'},
 {'cliente': 'Vocês estão me causando transtorno e eu preciso de uma solução.',
  'resposta_esperada': 'Compreendo a sua insatisfação. Para verificar a possibilidade de continuidade e '
                       'orientação mais detalhada, vou direcionar o seu caso para o time especializado.'},
 {'cliente': 'Obrigada.',
  'resposta_esperada': 'Eu que agradeço. O especialista dará continuidade ao atendimento e seguirá com as '
                       'orientações do seu caso.'}]
