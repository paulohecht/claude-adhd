import type { EngineInterface as Engine, Register } from 'claude-code'

import type { Board, Column, Item, Tick } from '../types'

// O coletor vem com o mod: classifica as sessões e consulta o GitHub.
const COLLECTOR = 'scripts/collect.py'
const PANE = 'adhd'
const TITLE = 'Agentes'
const EVERY_MS = 15_000
const POLL_MS = 3_000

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
async function push($: Engine, board: Record<string, unknown> & { items: Item[] }, force = false) {
  if (!artifactUrl) return
  const items = board.items
  const key = JSON.stringify(items.map(i => [i.id, i.column, i.detail, i.pr?.bot ?? null]))
  const now = await $.clock.now()
  if (!force && key === pushedKey && now - pushedAt < HEARTBEAT_MS) return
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

// --- Tirar do quadro e arquivar -------------------------------------------
// O que você tirou do quadro fica no banco do artefato (hidden/<chave>), e os
// pedidos de arquivar feitos no celular chegam em requests/<chave>. Sem
// artefato, o que você tira do quadro vale só até o mod recarregar.

type Doc = { id: string; data: Record<string, unknown>; version?: number }

// Ids de PR têm "/" e "#": o banco só aceita letras, números e _ - . ~ : @ +.
const keyOf = (id: string) => id.replace(/[^A-Za-z0-9_\-.~:@+]/g, '_')

function parseDocs(text: string | undefined): Doc[] {
  const out: Doc[] = []
  for (const line of (text ?? '').split('\n')) {
    const t = line.trim()
    if (!t.startsWith('{"')) continue
    try {
      const d = JSON.parse(t) as Doc
      if (d && typeof d.id === 'string' && d.data && typeof d.data === 'object') out.push(d)
    } catch {}
  }
  return out
}

const listed = (r: Result) => !r.deny && !r.isError

// id do item -> atividade quando foi tirado. Volta pro quadro se a sessão andar depois disso.
let hidden = new Map<string, { activity: number; version?: number }>()
const isHidden = (i: Item) => {
  const h = hidden.get(i.id)
  return !!h && (i.lastActivityAt ?? 0) <= h.activity
}

async function loadShared($: Engine) {
  if (!artifactUrl || useOld) return
  const h = await call($, { tool: DB + 'db_list', slug: artifactUrl, collection: 'hidden', limit: 1000 })
  if (listed(h)) {
    const next = new Map<string, { activity: number; version?: number }>()
    for (const d of parseDocs(h.text)) next.set(String(d.data.id), { activity: Number(d.data.activity) || 0, version: d.version })
    hidden = next
  }
}

// Botão "Atualizar" da página: ela grava requests/refresh com a hora do toque.
// O Mac confere a cada poucos segundos e coleta na hora se for novo.
let seenRefresh = -1
let again = false
let forced = false
let polling = false
async function pollRefresh($: Engine) {
  if (!artifactUrl || useOld || polling) return
  polling = true
  try {
    const r = await call($, { tool: DB + 'db_get', slug: artifactUrl, path: 'requests/refresh' })
    const at = Number(/"at":(\d+)/.exec(r.text ?? '')?.[1] ?? 0)
    if (!ok(r)) return
    if (seenRefresh < 0) { seenRefresh = at; return }
    if (at <= seenRefresh) return
    seenRefresh = at
    forced = true
    if (refreshing) again = true
    else void refresh($)
  } catch {
    // tenta de novo no próximo poll
  } finally {
    polling = false
  }
}

async function hide($: Engine, i: Item) {
  const activity = i.lastActivityAt ?? 0
  const prev = hidden.get(i.id)
  hidden.set(i.id, { activity, version: prev?.version })
  last = { ...last, items: last.items.filter(x => !isHidden(x)) }
  await $.state.set(BOARD, last)
  if (artifactUrl && !useOld) {
    const r = await call($, {
      tool: DB + 'db_write',
      slug: artifactUrl,
      ops: [{ op: prev?.version ? 'merge' : 'set', path: `hidden/${keyOf(i.id)}`, data: { id: i.id, title: i.title, activity, at: await $.clock.now() }, ...(prev?.version ? { ifVersion: prev.version } : {}) }],
    })
    if (!listed(r)) await $.state.set(BOARD, { ...last, error: `Não gravei "${i.title}" como fora do quadro: ${(r.deny ?? r.text ?? '').slice(0, 160)}` })
  }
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
  // Só a coleta que começou depois do pedido responde a ele: grava mesmo sem mudança.
  const force = forced
  forced = false
  startedAt = await $.clock.now()
  void tick($)
  try {
    let sessions: unknown = []
    let agents = ''
    try {
      const r = await $.tool.call({ tool: 'mcp__ccd_session_mgmt__list_sessions', limit: 60 })
      sessions = parseJson(r.text) ?? []
    } catch {}
    // O ListAgents só serve quando a API da nuvem falha; com ela no ar, pula (é lento).
    if (last.cloudError || !last.generatedAt) try {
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
      // host: esta sessão, que roda o quadro; o coletor deixa ela de fora.
      stdin: JSON.stringify({ sessions, agents, host: await $.session.id().catch(() => null) }),
      timeoutMs: 120_000,
    })
    if (out.exitCode !== 0) {
      await $.state.set(BOARD, { ...last, error: (out.stderr || 'coletor falhou').slice(-400) })
      return
    }
    const data = JSON.parse(out.stdout) as { generatedAt: number; items: Item[]; cloudError?: string | null }
    try {
      await loadShared($)
    } catch {}
    data.items = data.items.filter(i => !isHidden(i))
    last = { generatedAt: data.generatedAt, items: data.items, error: null, cloudError: data.cloudError ?? null }
    await $.state.set(BOARD, last)
    try {
      await push($, data as unknown as Record<string, unknown> & { items: Item[] }, force)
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
    if (again) {
      again = false
      void refresh($)
    }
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
    $.clock.every(POLL_MS, () => void pollRefresh($))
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
        <Box flexDirection="row" gap={1}>
          <Button key={`hide-${i.kind}-${i.id}`} label={`Tirar ${i.title} do quadro`} onPress={() => void hide($, i)}>
            Tirar do quadro
          </Button>
        </Box>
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
