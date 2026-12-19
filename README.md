# 🏆 Platina AI

Um **overlay para PC** que detecta o jogo que você está jogando e mostra, por cima da tela, o que falta para platinar: roteiro em checklist, lista de troféus, troféus perdíveis, dicas e progresso salvo. Os roteiros são gerados por IA (Google Gemini ou Anthropic Claude) e, se o jogo for da Steam, ele lê as conquistas que você **já tem** e monta o roteiro só do que falta.

> Projeto pessoal, sem vínculo com Valve/Steam, Google, Anthropic, Sony ou Microsoft.

## O que ele faz

- **Detecta o jogo sozinho** (Steam, Epic Games e GOG) e abre o overlay por cima do jogo.
- **Roteiro completo em checklist**, dividido em fases, com avisos de passos perdíveis, difíceis, online ou de DLC.
- **Aba de troféus** com tipo (🏆🥇🥈🥉), como conseguir e marca nos perdíveis.
- **Aba de dicas** com resumo do jogo, lista de perdíveis e dicas gerais.
- **Sincronização com a Steam**: lê suas conquistas e gera o roteiro só do que falta.
- **Campo "Meu progresso"**: descreva o que você já fez (serve para qualquer plataforma) e o roteiro é adaptado.
- **Progresso salvo** por jogo, no seu computador.
- **Atalhos dentro do jogo**, modo compacto, opacidade ajustável e modo click-through.

## Requisitos

- Windows (desenvolvido e usado no Windows; o click-through e a detecção automática do SteamID são só para Windows)
- Python 3.10 ou mais novo (com tkinter, que já vem no instalador oficial)
- Uma chave de API de IA (Gemini ou Claude) para gerar os roteiros
- Opcional: chave da Steam Web API, para sincronizar as conquistas

## Instalação

```
git clone https://github.com/SEU-USUARIO/platina-ai.git
cd platina-ai
pip install -r requirements.txt
```

## Configuração das chaves

As chaves ficam em **variáveis de ambiente**. Elas nunca são gravadas no código nem no repositório.

| Variável | Para que serve | Onde conseguir |
|---|---|---|
| `GEMINI_API_KEY` | IA do Google (tem plano gratuito, com limites) | aistudio.google.com |
| `ANTHROPIC_API_KEY` | IA da Anthropic (paga por uso, com créditos pré-pagos) | console.anthropic.com |
| `PLATINA_PROVIDER` | Opcional: `gemini` ou `claude`. Se as duas chaves existirem, o Gemini é usado | - |
| `STEAM_API_KEY` | Opcional: ler suas conquistas da Steam | steamcommunity.com/dev/apikey |
| `STEAM_ID` | Opcional: seu SteamID64, caso a detecção automática não ache | - |

No PowerShell (use **uma** das IAs):

```
setx GEMINI_API_KEY "sua-chave"
setx STEAM_API_KEY "sua-chave-steam"
```

Depois **feche o terminal e abra outro**. O `setx` só vale para terminais novos (e, para programas abertos por atalho, pode ser preciso reiniciar o Windows).

Para a sincronização com a Steam funcionar, o seu perfil precisa ter **Detalhes do jogo = Público** (Perfil > Editar perfil > Configurações de privacidade). Contas limitadas da Steam podem não conseguir a chave.

## Como usar

```
python platina_overlay.py
```

(no Windows, `pythonw platina_overlay.py` roda sem a janela do terminal)

1. Abra um jogo da Steam, Epic ou GOG. O overlay detecta e gera o roteiro (uma vez por jogo; depois fica salvo).
2. Marque os passos conforme avança. O quadro **AGORA** sempre mostra o próximo.
3. Para jogos fora dessas lojas, digite o nome do jogo na caixa de baixo.
4. Já jogou antes? Clique em **🔄 Sincronizar Steam** ou em **📝 Meu progresso**.

### Atalhos

Precisam do pacote `keyboard` e funcionam com o jogo em foco.

| Tecla | Ação |
|---|---|
| F8 | Mostrar ou esconder o overlay |
| F9 | Marcar o passo atual como feito |
| F10 | Click-through (o mouse atravessa o overlay) |

### Botões do topo

`⟳` regenera o roteiro (clique duas vezes, porque apaga o progresso) · `◐` modo compacto · `—` esconde · `✕` fecha.

## Ajustes

No topo do `platina_overlay.py`:

| Opção | Efeito |
|---|---|
| `USE_WEB_SEARCH` | `True` usa pesquisa na web (informação mais atual, mas gasta mais). `False` é mais barato |
| `AUTO_GENERATE` | Gera o roteiro sozinho ao detectar um jogo novo |
| `START_VISIBLE` | O overlay já abre visível ao iniciar |
| `SCAN_EVERY_SECONDS` | Intervalo da detecção de jogos |
| `GEMINI_MODEL` e `GEMINI_FALLBACKS` | Modelos do Gemini (se der erro de cota, ele tenta os de reserva) |
| `MODEL` | Modelo do Claude |

## Gerar o `.exe`

Em um PowerShell **sem administrador**, dentro da pasta do projeto:

```
pip install -U pyinstaller
pyinstaller --onefile --noconsole --name PlatinaAI platina_overlay.py
```

O programa fica em `dist\PlatinaAI.exe`. Para testar, gere antes sem `--noconsole` e veja se há erros. O `.exe` não é assinado digitalmente, então o Windows SmartScreen ou algum antivírus pode avisar sobre ele. Isso é esperado em programas feitos com PyInstaller.

## Privacidade e custo

- Para gerar o roteiro, o programa envia ao provedor de IA o **nome do jogo** e, se você usar a sincronização, os **nomes e descrições das conquistas** (feitas e pendentes) e a observação que você escreveu em "Meu progresso". Nenhuma chave é enviada a terceiros, só ao próprio provedor dela.
- Seu progresso fica em `.platina_overlay.json`, na sua pasta de usuário, e não sai do computador.
- Cada roteiro gerado usa a cota ou os créditos da **sua** chave. Como o roteiro fica salvo, ele é gerado uma vez por jogo.

## Limitações conhecidas

- **A IA pode errar.** Confira os troféus perdíveis antes de avançar. Em jogos novos ou pouco conhecidos, os detalhes podem vir incompletos.
- A detecção reconhece jogos instalados em pastas da Steam (`steamapps\common`), Epic Games e GOG Galaxy. Outras lojas e emuladores não são detectados (use a caixa manual).
- A sincronização de conquistas só existe para a **Steam**. PlayStation, Xbox e outras plataformas não têm leitura automática; use "Meu progresso".
- Em jogos de **tela cheia exclusiva**, o overlay pode não aparecer por cima. Use janela sem borda nas opções do jogo.
- Alguns jogos protegidos por anticheat podem bloquear ferramentas que se parecem com overlay ou leitura de teclas. Se tiver dúvida, não use durante partidas online competitivas.

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| Aparece `IA ativa: nenhuma (sem chave)` | A variável de ambiente não está visível neste terminal. Abra um terminal novo (ou reinicie o Windows) |
| Erro 401 | Chave vazia ou recusada |
| Erro 429 (Gemini) | Cota esgotada. Veja os limites em aistudio.google.com/rate-limit, espere o reset diário ou use outra chave |
| Erro 403 ou 400 ao sincronizar | Perfil ou "Detalhes do jogo" privado, ou `STEAM_API_KEY` errada |
| `pyinstaller` recusa rodar | Não use terminal de administrador nem a pasta `system32` |

## Licença

MIT. Veja o arquivo `LICENSE`.
