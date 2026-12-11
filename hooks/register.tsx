import type { EngineInterface as Engine, Register } from 'claude-code'

import type { Board, Column, Item, Tick } from '../types'

// O coletor vem com o mod: classifica as sessões e consulta o GitHub.
const COLLECTOR = 'scripts/collect.py'
const PANE = 'adhd'
const TITLE = 'Agentes'
const EVERY_MS = 15_000

const BOARD = { plugin: 'adhd', key: 'board' } as const
const TICK = { plugin: 'adhd', key: 'tick' } as const
const EMPTY: Board = { generatedAt: 0, items: [], error: null }

// Ordem = prioridade: o que espera você vem primeiro.
const COLUMNS: { id: Column; label: string; color: string }[] = [
  { id: 'waiting', label: '🙋 Te esperando', color: '#d97706' },
  { id: 'confirm_pr', label: '📬 PR por abrir', color: '#7c3aed' },
  { id: 'merge', label: '🚀 Pronto pra merge', color: '#16a34a' },
  { id: 'reviewing', label: '🔍 Revisando PR', color: '#2563eb' },
  { id: 'working', label: '🔨 Trabalhando', color: '#0891b2' },
  { id: 'reviewed', label: '📝 Review feito, sem 🚀', color: '#9333ea' },
  { id: 'pr_open', label: '⏳ PR sem review', color: '#64748b' },
]

function ago(ms: number | null, now: number): string {
  if (!ms) return ''
  const m = Math.round((now - ms) / 60_000)
  if (m < 60) return `${m}min`
  const h = Math.round(m / 60)
  return h < 48 ? `${h}h` : `${Math.round(h / 24)}d`
}

function parseJson(text: string | undefined): unknown {
  if (!text) return null
  const start = text.search(/[[{]/)
  if (start < 0) return null
  try {
    return JSON.parse(text.slice(start))
  } catch {
    return null
  }
}

// O artefato que mostra o mesmo quadro no celular (banco: board/current).
// Vem da opção `artifactUrl`; vazia, o mod não grava em lugar nenhum.
let artifactUrl = ''
const HEARTBEAT_MS = 60_000
let pushedKey = ''
let pushedAt = 0
let docVersion: number | undefined

function versionOf(text: string | undefined): number | undefined {
  const m = /version[^0-9]{0,12}(\d+)/i.exec(text ?? '')
  return m ? Number(m[1]) : undefined
}

type Result = { text?: string; isError?: boolean; deny?: string }
const ok = (r: Result) => !r.deny && !r.isError && !/refused|conflict|error/i.test((r.text ?? '').slice(0, 300))

// O conector de artefatos (db_write/db_get). Versões mais antigas do app só têm o ArtifactData.
const DB = 'mcp__claude-artifacts__'
// As ferramentas de MCP mudam de app pra app; o nome não está nos tipos.
const call = ($: Engine, input: Record<string, unknown>) => $.tool.call(input as never) as Promise<Result>

async function writeNew($: Engine, board: Record<string, unknown>) {
  const write = () =>
    call($, { tool: DB + 'db_write', slug: artifactUrl, ops: [{ op: 'set', path: 'board/current', data: board, ...(docVersion ? { ifVersion: docVersion } : {}) }] })
  let r = await write()
  if (!ok(r)) {
    // Versão desconhecida ou velha: lê a atual e tenta uma vez.
    const g = await call($, { tool: DB + 'db_get', slug: artifactUrl, path: 'board/current' })
    docVersion = versionOf(g.text)
    r = await write()
  }
  if (!ok(r)) throw new Error('artefato: ' + (r.deny ?? r.text ?? '').slice(0, 200))
  docVersion = versionOf(r.text)
}

async function writeOld($: Engine, board: Record<string, unknown>) {
  const write = () =>
    $.tool.call({ tool: 'ArtifactData', action: 'set', url: artifactUrl, collection: 'board', doc_id: 'current', data: board, ...(docVersion ? { if_version: docVersion } : {}) }) as Promise<Result>
  let r = await write()
  if (!/committed/i.test(r.text ?? '')) {
    const g = (await $.tool.call({ tool: 'ArtifactData', action: 'get', url: artifactUrl, collection: 'board', doc_id: 'current' })) as Result
    docVersion = versionOf(g.text)
    r = await write()
  }
  if (!/committed/i.test(r.text ?? '')) throw new Error('artefato: ' + (r.deny ?? r.text ?? '').slice(0, 200))
  docVersion = versionOf(r.text)
}

let useOld = false

// Grava no banco só quando o quadro muda, ou a cada minuto pra página saber que o Mac está vivo.
async function push($: Engine, board: Record<string, unknown> & { items: Item[] }) {
  if (!artifactUrl) return
  const items = board.items
  const key = JSON.stringify(items.map(i => [i.id, i.column, i.detail, i.pr?.bot ?? null]))
  const now = await $.clock.now()
  if (key === pushedKey && now - pushedAt < HEARTBEAT_MS) return
  try {
    await (useOld ? writeOld($, board) : writeNew($, board))
  } catch (err) {
    // A ferramenta não existe neste app: troca de caminho e tenta o outro.
    if (!/not found|unknown|no such|not available|não/i.test(String(err))) throw err
    useOld = !useOld
    docVersion = undefined
    await (useOld ? writeOld($, board) : writeNew($, board))
  }
  pushedKey = key
  pushedAt = now
}

// Arquiva uma sessão que espera você mas não importa mais. O clique no botão é o pedido;
// pra sessão local o app ainda pede confirmação na própria janela.
async function archive($: Engine, i: Item) {
  let error: string | null = null
  try {
    if (i.id.startsWith('local_')) {
      const r = await call($, { tool: 'mcp__ccd_session_mgmt__archive_session', session_id: i.id, reason: 'Arquivada pelo painel de agentes' })
      if (r.deny || r.isError || /not archived|não foi|refused|denied/i.test(r.text ?? '')) error = (r.deny ?? r.text ?? 'não arquivou').slice(0, 200)
    } else {
      const out = await $.process.run(['python3', `${$.plugin.root}/${COLLECTOR}`, '--archive', i.id], { timeoutMs: 120_000 })
      if (out.exitCode !== 0) error = (out.stdout || out.stderr || 'não arquivou').slice(0, 200)
    }
  } catch (err) {
    error = String(err).slice(0, 200)
  }
  if (error) {
    await $.state.set(BOARD, { ...last, error: `Não arquivei "${i.title}": ${error}` })
    return
  }
  // Some na hora; a próxima coleta confirma.
  last = { ...last, items: last.items.filter(x => x.id !== i.id) }
  await $.state.set(BOARD, last)
  void refresh($)
}

let refreshing = false
let last: Board = EMPTY
// Quando a última coleta começou: a barra conta daí até a próxima.
let startedAt = 0

async function tick($: Engine) {
  const now = await $.clock.now()
  await $.state.set(TICK, { now, startedAt, busy: refreshing })
}

async function refresh($: Engine) {
  if (refreshing) return
  refreshing = true
  startedAt = await $.clock.now()
  void tick($)
  try {
    let sessions: unknown = []
    let agents = ''
    try {
      const r = await $.tool.call({ tool: 'mcp__ccd_session_mgmt__list_sessions', limit: 60 })
      sessions = parseJson(r.text) ?? []
    } catch {}
    try {
      // Paginado: segue o cursor que a última linha dá, até 6 páginas.
      let cursor: string | undefined
      for (let page = 0; page < 6; page++) {
        const r = await $.tool.call(cursor ? { tool: 'ListAgents', cursor } : { tool: 'ListAgents' })
        const text = r.text ?? ''
        agents += text + '\n'
        cursor = /cursor="([^"]+)"/.exec(text)?.[1]
        if (!cursor) break
      }
    } catch {}
    const out = await $.process.run(['python3', `${$.plugin.root}/${COLLECTOR}`], {
      stdin: JSON.stringify({ sessions, agents }),
      timeoutMs: 120_000,
    })
    if (out.exitCode !== 0) {
      await $.state.set(BOARD, { ...last, error: (out.stderr || 'coletor falhou').slice(-400) })
      return
    }
    const data = JSON.parse(out.stdout) as { generatedAt: number; items: Item[]; cloudError?: string | null }
    last = { generatedAt: data.generatedAt, items: data.items, error: null, cloudError: data.cloudError ?? null }
    await $.state.set(BOARD, last)
    try {
      await push($, data as unknown as Record<string, unknown> & { items: Item[] })
    } catch (err) {
      await $.state.set(BOARD, { ...last, error: String(err).slice(0, 300) })
    }
    const waiting = data.items.filter(i => i.column === 'waiting' || i.column === 'confirm_pr' || i.column === 'merge').length
    $.ui.status(waiting ? `🙋 ${waiting} te esperando` : undefined)
  } catch (err) {
    await $.state.set(BOARD, { ...last, error: String(err).slice(0, 400) })
  } finally {
    refreshing = false
    void tick($)
  }
}

export const register: Register = (on, options) => {
  artifactUrl = typeof options.artifactUrl === 'string' ? options.artifactUrl.trim() : ''
  on('session.start', async ($, e, next) => {
    const started = await next(e)
    await $.command.register({ name: 'agentes', description: 'Abre o painel com o estado de todas as sessões' })
    void refresh($)
    $.clock.every(EVERY_MS, () => void refresh($))
    $.clock.every(1_000, () => void tick($))
    return started
  })

  on('command.run', { command: 'agentes' }, async $ => {
    await $.ui.open({ id: PANE, title: TITLE })
    void refresh($)
    return { text: 'Painel de agentes aberto.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Link, Button, Progress } = $.ui.resolve(e)
    const { value } = await $.state.get(BOARD)
    const b: Board = value && Array.isArray(value.items) ? value : EMPTY
    const t: Tick = (await $.state.get(TICK)).value ?? { now: 0, startedAt: 0, busy: true }
    const left = Math.max(0, Math.ceil((t.startedAt + EVERY_MS - t.now) / 1000))
    const now = b.generatedAt || 0
    const done = b.items.filter(i => i.column === 'done')

    const card = (i: Item) => (
      <Box key={`${i.kind}-${i.id}`} flexDirection="column" paddingX={1} marginBottom={1}>
        <Box flexDirection="row" gap={1}>
          {i.link ? (
            // claude:// não vira link clicável no painel; o `open` do macOS
            // entrega pro app, que abre a sessão.
            <Button key={`open-${i.kind}-${i.id}`} label={i.title} onPress={() => void $.process.run(['open', i.link as string])}>
              {`↗ ${i.title}`}
            </Button>
          ) : (
            <Text weight="medium">{i.title}</Text>
          )}
          {i.kind === 'cloud' && <Text dimColor>☁︎</Text>}
          <Text dimColor>{ago(i.lastActivityAt, now)}</Text>
        </Box>
        {i.pr && (
          <Box flexDirection="row" gap={1}>
            {i.pr.url ? <Link href={i.pr.url}>{`PR #${i.pr.number}`}</Link> : <Text dimColor>{`PR #${i.pr.number}`}</Text>}
            {i.pr.bot === 'rocket' && <Text>🚀</Text>}
            {i.pr.bot === 'running' && <Text dimColor>review rodando</Text>}
            {i.pr.bot === 'reviewed' && <Text dimColor>review concluído</Text>}
          </Box>
        )}
        {i.detail ? <Text dimColor size="footnote">{i.detail}</Text> : null}
        {i.column === 'waiting' && (
          <Box flexDirection="row">
            <Button key={`archive-${i.kind}-${i.id}`} label={`Arquivar ${i.title}`} onPress={() => void archive($, i)}>
              Arquivar
            </Button>
          </Box>
        )}
      </Box>
    )

    return (
      <Box flexDirection="column" padding={1}>
        <Box flexDirection="row" gap={1} marginBottom={1}>
          <Text dimColor size="footnote">
            {b.generatedAt ? `atualizado ${new Date(b.generatedAt).toLocaleTimeString('pt-BR')}` : 'carregando…'}
          </Text>
          <Button key="refresh" onPress={() => void refresh($)}>↻</Button>
        </Box>
        <Box marginBottom={1}>
          {t.busy ? (
            <Progress key="bar" label="atualizando…" />
          ) : (
            <Progress
              key="bar"
              label="próxima atualização"
              value={Math.min(EVERY_MS, t.now - t.startedAt)}
              max={EVERY_MS}
              valueText={`próxima em ${left}s`}
            />
          )}
        </Box>
        {b.error && <Text color="#dc2626">{b.error}</Text>}
        {b.cloudError && <Text color="#d97706" size="footnote">{`☁︎ nuvem pelo ListAgents (menos fiel): ${b.cloudError}`}</Text>}
        {COLUMNS.map(col => {
          const items = b.items.filter(i => i.column === col.id)
          if (items.length === 0) return null
          return (
            <Box key={col.id} flexDirection="column" marginBottom={1}>
              <Text weight="semibold" color={col.color}>{`${col.label} · ${items.length}`}</Text>
              {items.map(card)}
            </Box>
          )
        })}
        {b.items.length > 0 && b.items.every(i => i.column === 'done') && (
          <Text dimColor>Ninguém trabalhando nem te esperando.</Text>
        )}
        {done.length > 0 && <Text dimColor size="footnote">{`✓ ${done.length} sessões concluídas nos últimos 7 dias`}</Text>}
      </Box>
    )
  })
}
