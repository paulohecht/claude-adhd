# adhd: seus agentes do Claude Code num relance

Se você deixa várias sessões do Claude Code rodando ao mesmo tempo, locais e na nuvem, fica difícil saber qual está te esperando, qual já terminou e qual PR já pode ir pro merge. Este mod junta tudo num painel ao lado da conversa, que se atualiza sozinho a cada 15 segundos. Se você quiser, o mesmo quadro também aparece no celular.

<p align="center">
  <img src="docs/quadro-light.png" alt="Quadro com sessões e PRs agrupados por estado, tema claro" width="380">
  &nbsp;
  <img src="docs/quadro-dark.png" alt="O mesmo quadro no tema escuro" width="380">
</p>

<p align="center"><sub>O quadro no celular, com dados de exemplo. O painel do desktop mostra os mesmos blocos.</sub></p>

## O que cada bloco quer dizer

Os blocos aparecem em ordem de prioridade: o que depende de você vem primeiro. Um bloco vazio não aparece.

| Bloco | Quando uma sessão ou PR cai aqui |
| --- | --- |
| 🙋 **Te esperando** | A sessão fez uma pergunta, pediu permissão pra usar uma ferramenta, ou terminou o turno pedindo algo de você. O card mostra a pergunta. |
| 📬 **PR por abrir** | A worktree da sessão tem commits ou mudanças que nenhum PR levou ainda. |
| 🚀 **Pronto pra merge** | O PR está aberto e o último comentário de review do bot `claude` recebeu a reação 🚀. |
| 🔍 **Revisando PR** | O review do bot no PR está em andamento, ou a sessão dona do PR está trabalhando nele. |
| 📝 **Review feito, sem 🚀** | O bot terminou o review, mas o comentário não tem 🚀. Normalmente tem algo pra corrigir. |
| 🔨 **Trabalhando** | A sessão está rodando um turno. |
| ⏳ **PR sem review** | O PR está aberto e o bot ainda não comentou nele. |

No fim aparece quantas sessões terminaram nos últimos 7 dias e a lista dos seus 8 últimos PRs mergeados, com link pra cada um. Sessões arquivadas e sessões paradas há mais de 7 dias ficam de fora. Os PRs abertos de que você é autor aparecem mesmo quando nenhuma sessão recente cuida deles.

Clicar numa sessão abre ela no app. O link do PR abre no GitHub. Quando a sessão está mexendo num artefato do Claude, o card também traz o link dele. Aparece só o mais recente, e o link some se o artefato ficar mais de 3 dias parado enquanto a sessão segue em frente.

Cada card traz uma frase dizendo o que está sendo feito ali, como "Criando alerta para empresas com sincronização de catálogo atrasada". Quem escreve é o Haiku, a partir dos últimos pedidos e da última resposta de cada sessão que aparece no quadro. A frase só é refeita quando a sessão anda, no máximo a cada 10 minutos, e conta no uso da sua conta do Claude.

O **✕** no canto do card tira ele do quadro, pra quando você já desencanou daquela sessão. Ele não arquiva nem apaga nada: só some com o card, no painel e no celular. Se a sessão voltar a andar, o card volta sozinho. A sessão onde o painel está rodando nunca aparece no quadro.

## Instalar

### No app desktop

1. Clique no **+** ao lado da caixa de mensagem e escolha **Plugins**.
2. Clique em **Add marketplace** e digite `paulohecht/claude-adhd`.
3. Clique em **Add plugin** no plugin **adhd**.

### No terminal

Numa sessão do Claude Code:

```
/plugin install adhd --marketplace paulohecht/claude-adhd
```

Responda `y` pra adicionar o marketplace e escolha o escopo do usuário. Se preferir instalar direto do shell:

```bash
claude plugin install adhd --marketplace paulohecht/claude-adhd
```

### Abrir o painel

Numa sessão do Code no app desktop, digite:

```
/agentes
```

O painel abre ao lado da conversa. A barra embaixo do horário enche até a próxima atualização, e o **↻** atualiza na hora. Enquanto alguém espera por você, a linha de status mostra quantos são, por exemplo "🙋 3 te esperando".

## O que precisa estar pronto

- **macOS e o app desktop do Claude.** O mod lê as sessões locais que o app guarda no disco e abre as sessões pelo app.
- **python3.** Já vem no macOS com as ferramentas de linha de comando do Xcode.
- **GitHub CLI logado**, pra ler os PRs e as reações do bot:

  ```bash
  gh auth login
  ```

- **Claude Code CLI logado**, pra ler o estado exato das sessões na nuvem:

  ```bash
  claude auth login
  ```

  Esse login vale por algumas horas. Quando ele vence, o mod pede ao próprio CLI pra renová-lo: roda uma vez `claude -p ok --model haiku`, o que gasta uma resposta curtinha do Haiku a cada umas 8 horas. O mod nunca mexe no token. Se a renovação falhar, o painel continua com uma fonte menos precisa pras sessões da nuvem e mostra um aviso em laranja.

- **O fluxo de review com o bot `claude` no GitHub**, se você quiser os blocos de PR. O mod considera um PR pronto pra merge quando o último comentário do bot tem a reação 🚀, e em review quando o comentário ainda diz que está em andamento. Se você não usa esse fluxo, seus PRs abertos aparecem em "PR sem review".

## Ver no celular (opcional)

O painel do mod só existe no app desktop. Pra acompanhar pelo celular, você publica uma página como artefato no claude.ai e o mod passa a gravar o quadro nela.

1. **Publique a página.** Numa sessão do Claude Code, peça:

   > Publique o arquivo `artifact/agentes.html` do plugin adhd como artefato, com a capability `db` e as regras de acesso `board`, `hidden` e `requests`, todas com leitura `view` e escrita `owner`.

   O arquivo está na pasta onde o plugin foi instalado. Se o Claude não achar, mande o link deste repositório pra ele.

2. **Copie o link** `https://claude.ai/artifact/...` que ele devolver.

3. **Dê o link ao mod.** Abra as configurações do plugin adhd e cole o link em **Link do artefato**. Se preferir editar o arquivo de configuração, coloque o link em `~/.claude/settings.json`:

   ```json
   {
     "pluginConfigs": {
       "adhd": { "options": { "artifactUrl": "https://claude.ai/artifact/SEU_LINK" } }
     }
   }
   ```

4. **Abra o link no celular**, logado na sua conta do claude.ai.

A partir daí, o mod grava o quadro no artefato sempre que algo muda, e pelo menos uma vez por minuto quando nada muda. A página se atualiza sozinha, e o botão **↻ Atualizar** pede ao Mac uma coleta na hora, em vez de esperar a barra encher (leva poucos segundos). Tocar numa sessão abre ela no claude.ai. Isso funciona pras sessões da nuvem e pras locais com Remote Control ligado. As outras mostram "só abre no Mac".

A coleta roda no seu Mac, então o quadro só fica em dia com o Mac ligado e o Claude aberto. Se o Mac passar mais de 3 minutos sem mandar nada, a página fica vermelha e avisa.

O artefato é privado: só você abre. As regras de acesso deixam só você gravar nele, mesmo que você compartilhe o link.

## De onde vêm os dados

Tudo é lido na sua máquina, com os seus logins. Nada é enviado a terceiros.

- **Sessões locais:** os arquivos que o app desktop guarda em `~/Library/Application Support/Claude/claude-code-sessions/`. O mod usa o resumo que o próprio app faz de cada turno, então uma pergunta feita em texto corrido já conta como "te esperando".
- **Sessões na nuvem e perguntas em aberto:** a mesma API de sessões que o app usa, com o token do `claude auth login`, lido do Keychain. O token nunca é impresso nem salvo em outro lugar.
- **PRs:** o `gh`. O mod lê seus PRs abertos e os comentários e reações do bot.
- **Worktrees:** o `git`. O mod conta os commits que ainda não estão em nenhum PR.

A última coleta fica em `~/.cache/adhd/last.json`, caso você queira conferir o que o painel recebeu.

## Problemas comuns

- **O painel não abre com `/agentes`.** O painel só existe nas sessões do Code no app desktop. No terminal, o comando roda mas não tem onde desenhar.
- **Aviso laranja sobre a nuvem.** O login do CLI venceu e a renovação automática falhou, ou o `claude` não está no PATH. Rode `claude auth login`. O mod tenta renovar no máximo uma vez a cada 15 minutos.
- **Um card de PR não abre a sessão.** O mod acha a sessão dona pela branch, na API da nuvem. Sem login, o card fica só com o link do PR.
- **Nenhum PR aparece.** Confira se `gh auth status` mostra você logado.
- **Uma sessão aparece como trabalhando, mas está esperando uma resposta sua.** Isso acontece com sessões locais sem Remote Control: sem a ponte, o mod não enxerga a pergunta em aberto. Ligue o Remote Control na sessão.
- **Mensagem de erro em vermelho no painel.** É o erro da última coleta ou da gravação no artefato. Normalmente é um link de artefato errado na configuração.
