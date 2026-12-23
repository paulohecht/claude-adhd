export type Column =
  | 'waiting'
  | 'confirm_pr'
  | 'merge'
  | 'working'
  | 'reviewing'
  | 'reviewed'
  | 'pr_open'
  | 'done'

export type Item = {
  id: string
  kind: 'local' | 'cloud' | 'pr'
  title: string
  column: Column
  detail: string
  lastActivityAt: number | null
  link: string | null
  branch: string | null
  /** Uma frase sobre o que se está fazendo ali, e a sessão de onde ela veio. */
  about?: string | null
  aboutId?: string | null
  aboutActivity?: number | null
  aboutAt?: number | null
  /** O artefato em que a sessão está mexendo. */
  artifact?: { url: string; title: string; at: number } | null
  pr: { number: number; url: string | null; state: string | null; bot: string | null } | null
}

/** Um PR seu que já entrou, pra lista do fim do quadro. */
export type Merged = { number: number; title: string; url: string; at: number | null }

export type Board = {
  generatedAt: number
  items: Item[]
  merged?: Merged[]
  error: string | null
  cloudError?: string | null
}

/** Relógio do painel: redesenha a barra de atualização a cada segundo. */
export type Tick = { now: number; startedAt: number; busy: boolean }

declare module 'claude-code' {
  interface PluginState {
    adhd: { board: Board; tick: Tick }
  }
}
