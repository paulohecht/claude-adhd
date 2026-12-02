# adhd — painel dos seus agentes do Claude Code

Um mod do Claude Code que mostra, num painel ao lado da conversa, o estado de todas as suas sessões (locais e na nuvem) e dos seus PRs:

- 🙋 **Te esperando** — a sessão te fez uma pergunta, pediu permissão ou terminou pedindo algo.
- 📬 **PR por abrir** — a worktree tem commits ou mudanças que nenhum PR levou.
- 🚀 **Pronto pra merge** — o último comentário de review do bot `claude` no PR tem a reação 🚀.
- 🔍 **Revisando PR** — o review do bot está rodando.
- 📝 **Review feito, sem 🚀** — o bot terminou o review, mas o comentário não tem 🚀.
- 🔨 **Trabalhando** — a sessão está rodando.
- ⏳ **PR sem review** — PR aberto sem comentário do bot.

Atualiza sozinho a cada 15 segundos. Clicar numa sessão abre ela no app.

## Instalar

Num terminal com o Claude Code:

```
/plugin install adhd --marketplace paulohecht/claude-adhd
```

Responda `y` para adicionar o marketplace e escolha o escopo do usuário.

De um shell:

```
claude plugin install adhd --marketplace paulohecht/claude-adhd
```

No app desktop: clique no + ao lado da caixa de mensagem, depois Plugins, Add marketplace com `paulohecht/claude-adhd`, e Add plugin.

O repositório é privado: só instala quem tem acesso a ele no GitHub e já tem uma credencial do git para o github.com no computador (uma chave SSH, ou `gh auth login` seguido de `gh auth setup-git`).

Depois, numa sessão do Code no app desktop, digite `/agentes` para abrir o painel.

## O que precisa

- **macOS** e o **app desktop do Claude** (o painel e a lista de sessões locais vêm de lá).
- **python3** e o **`gh`** logado (`gh auth login`), para ler os PRs.
- Para o status exato das sessões na nuvem: o CLI logado (`claude auth login`). O login dura algumas horas; sem ele o painel usa uma lista menos fiel e avisa em laranja.
- O 🚀 e o "revisando" seguem o fluxo de review com o bot `claude` no GitHub (comentário do bot no PR, reação 🚀 quando está ok).

## Ver no celular (opcional)

O painel só aparece no desktop. Para ver o mesmo quadro no celular, publique a página `artifact/agentes.html` como artefato com banco de dados e dê o link ao mod:

1. Numa sessão do Claude Code, peça: *"Publique o arquivo `artifact/agentes.html` do plugin adhd como artefato, com a capability `db` e a regra `board` com leitura `view` e escrita `owner`."*
2. Copie o link `https://claude.ai/artifact/...` que ele devolver.
3. Coloque o link na opção **Link do artefato** do plugin adhd (nas configurações do plugin, ou em `~/.claude/settings.json` em `pluginConfigs.adhd.options.artifactUrl`).

O mod grava o quadro no banco do artefato quando algo muda, ou uma vez por minuto. A página atualiza sozinha e avisa quando o Mac fica mais de 3 minutos sem mandar nada. O Mac precisa estar ligado com o Claude aberto.
