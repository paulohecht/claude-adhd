#!/usr/bin/env python3
"""Classifica as sessões do Claude Code em colunas pro painel adhd.

Entrada (stdin, JSON, tudo opcional):
  {"sessions": [<linhas do list_sessions do app>],   # isRunning, prNumber...
   "agents": "<texto do ListAgents>"}                # sessões na nuvem

Saída (stdout, JSON): {"generatedAt", "items": [...], "counts": {...}}

Fontes:
- Sessões locais: o JSON que o app desktop grava por sessão em
  ~/Library/Application Support/Claude/claude-code-sessions/. O
  `postTurnSummary.status_category` é a classificação que o próprio app faz
  do último turno (completed / blocked / review_ready), então pergunta em
  prosa já chega como `blocked` — nada aqui lê texto do agente.
- PRs: `gh`. Pronto pra merge = a reação 🚀 no último comentário do bot
  `claude` no PR. Revisando = esse comentário ainda está em andamento, ou a
  sessão está rodando com PR aberto.
- Nuvem: o texto do ListAgents (só estado; sem PR).
"""
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

STORE = os.path.expanduser("~/Library/Application Support/Claude/claude-code-sessions")
RECENT_DAYS = 7
LAST = os.path.expanduser("~/.cache/adhd/last.json")
BOT = re.compile(r"claude", re.I)

COLUMNS = ["waiting", "confirm_pr", "merge", "working", "reviewing", "reviewed", "pr_open", "done"]


def load_archived():
    """O app guarda o arquivamento num índice à parte; o campo da sessão atrasa."""
    out = set()
    for f in glob.glob(os.path.join(STORE, "*", "*", "archived-sessions.idx")):
        try:
            with open(f) as fh:
                out |= set(json.load(fh).get("archived") or [])
        except (OSError, ValueError, AttributeError):
            continue
    return out


def load_local():
    out = {}
    for f in glob.glob(os.path.join(STORE, "*", "*", "local_*.json")):
        try:
            with open(f) as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("sessionId"):
            out[d["sessionId"]] = d
    return out


def gh_json(args):
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except ValueError:
        return None


_pr_cache = {}
_pr_locks = {}
_locks_guard = threading.Lock()

FINISHED = re.compile(r"Claude finished|Review conclu[ií]da|\bconclu[ií]d[oa]\b", re.I)
RUNNING = re.compile(r"em andamento|is working|working…|Claude is|spinner|\.gif", re.I)


def is_running(body):
    """O bot edita o mesmo comentário: começa "em andamento" e vira "finished"."""
    head = body[:600]
    return not FINISHED.search(head) and bool(RUNNING.search(head))


def pr_status(repo, number):
    """state, e o que o último comentário do bot diz: rocket / running / None.

    Pode ser chamada de várias threads: a mesma PR só é buscada uma vez.
    """
    key = (repo, number)
    with _locks_guard:
        lock = _pr_locks.setdefault(key, threading.Lock())
    with lock:
        if key not in _pr_cache:
            _pr_cache[key] = _fetch_pr(repo, number)
        return _pr_cache[key]


def _fetch_pr(repo, number):
    # As duas consultas juntas: os comentários só sobram se a PR já fechou.
    with ThreadPoolExecutor(2) as ex:
        f_info = ex.submit(gh_json, ["pr", "view", str(number), "--repo", repo, "--json", "state,title,url,isDraft,headRefName"])
        f_comments = ex.submit(gh_json, ["api", f"repos/{repo}/issues/{number}/comments?per_page=100"])
        info, comments = f_info.result() or {}, f_comments.result() or []
    bot = None
    if info.get("state") == "OPEN":
        mine = [c for c in comments if BOT.search((c.get("user") or {}).get("login", ""))]
        if mine:
            last = mine[-1]
            body = last.get("body") or ""
            if (last.get("reactions") or {}).get("rocket", 0) > 0:
                bot = "rocket"
            elif is_running(body):
                bot = "running"
            else:
                bot = "reviewed"
    return {**info, "bot": bot}


HEADS = os.path.expanduser("~/.cache/adhd/heads.json")
_heads = {}        # "repo#n" -> commit da cabeça de PR mergeada (não muda mais)
_heads_new = False


def load_heads():
    try:
        with open(HEADS) as f:
            d = json.load(f)
        if isinstance(d, dict):
            _heads.update(d)
    except (OSError, ValueError):
        pass


def save_heads():
    if not _heads_new:
        return
    try:
        os.makedirs(os.path.dirname(HEADS), exist_ok=True)
        tmp = f"{HEADS}.{os.getpid()}"
        with open(tmp, "w") as f:
            json.dump(_heads, f)
        os.replace(tmp, HEADS)
    except OSError:
        pass


def pr_head(repo, number):
    """Commit da cabeça da PR. Mergeada fica guardada em disco; as outras, busca sempre."""
    global _heads_new
    key = f"{repo}#{number}"
    if key in _heads:
        return _heads[key]
    d = gh_json(["pr", "view", str(number), "--repo", repo, "--json", "headRefOid,state"]) or {}
    head = d.get("headRefOid")
    if head and d.get("state") == "MERGED":
        _heads[key] = head
        _heads_new = True
    return head


def git(cwd, *args):
    try:
        r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def unshipped(meta, last_pr):
    """Worktree própria com commits que nenhum PR levou, ou mudança não commitada.

    Com PR anterior (merged/fechado) conta a partir da cabeça dele: com squash
    merge a branch fica 'à frente' da main pra sempre.
    """
    wt = meta.get("worktreePath")
    if not wt or not os.path.isdir(wt):
        return None
    base = meta.get("sourceBranch") or "main"
    since = f"origin/{base}"
    if last_pr:
        head = pr_head(last_pr["repo"], last_pr["prNumber"])
        if head and git(wt, "cat-file", "-e", head) is not None:
            since = head
            base = f"PR #{last_pr['prNumber']}"
    ahead = git(wt, "rev-list", "--count", f"{since}..HEAD")
    dirty = git(wt, "status", "--porcelain", "--untracked-files=no")
    n = int(ahead) if ahead and ahead.isdigit() else 0
    if n or dirty:
        parts = []
        if n:
            parts.append(f"{n} commit(s) à frente de {base}")
        if dirty:
            parts.append(f"{len(dirty.splitlines())} arquivo(s) sem commit")
        return ", ".join(parts)
    return None


def local_facts(meta, row):
    """A parte lenta de uma sessão local (gh e git): (PR, trabalho sem PR). Roda em thread."""
    prs = meta.get("prs") or []
    pr = prs[-1] if prs else None
    prinfo = None
    if pr and pr.get("state", "OPEN") not in ("MERGED", "CLOSED"):
        prinfo = pr_status(pr["repo"], pr["prNumber"])
    if (row and row.get("isRunning")) or (prinfo and prinfo.get("state") == "OPEN"):
        return prinfo, None
    return prinfo, unshipped(meta, pr)


def classify_local(meta, row, facts, api=None):
    running = bool(row.get("isRunning")) if row else False
    summary = meta.get("postTurnSummary") or {}
    status = summary.get("status_category")
    prs = meta.get("prs") or []
    pr = prs[-1] if prs else None
    prinfo, pending = facts
    pr_open = bool(prinfo and prinfo.get("state") == "OPEN")
    wrap = meta.get("turnWrapUp") or {}
    detail = wrap.get("needsUser") or summary.get("needs_action") or summary.get("status_detail") or ""

    ask = pending_of(api)
    if ask:
        col = "waiting"
        detail = ask
    elif running:
        col = "reviewing" if pr_open else "working"
    elif pr_open and prinfo["bot"] == "rocket" and status != "blocked":
        col = "merge"
    elif pending:
        col = "confirm_pr"
        detail = pending + (f" — {detail}" if detail else "")
    elif status == "blocked":
        col = "waiting"
    elif pr_open and prinfo["bot"] == "running":
        col = "reviewing"
    elif pr_open and prinfo["bot"] == "reviewed":
        col = "reviewed"
    elif pr_open:
        col = "pr_open"
    else:
        col = "done"

    return {
        "id": meta["sessionId"],
        "kind": "local",
        "title": meta.get("title") or "(sem título)",
        "column": col,
        "detail": detail,
        "lastActivityAt": meta.get("lastActivityAt"),
        "link": f"claude://claude.ai/epitaxy/{meta['sessionId']}",
        "branch": meta.get("branch"),
        "pr": ({"number": pr["prNumber"], "url": pr.get("url"), "state": (prinfo or {}).get("state") or pr.get("state"),
                "bot": (prinfo or {}).get("bot")} if pr else None),
    }


SESSION_STORAGE = os.path.expanduser("~/Library/Application Support/Claude/Session Storage")
VISIT = re.compile(r'\{"key":"code:(session_[A-Za-z0-9]+)","kind":"code","href":"[^"]*","title":"((?:[^"\\]|\\.)*)"(,"archived":true)?')


def load_cloud_index():
    """Título → (id, arquivada) das sessões da nuvem que o app lembra (visitas recentes).

    O ListAgents só dá um id curto; o app guarda o id completo junto do título
    no Session Storage (UTF-16). A última ocorrência vence.
    """
    out = {}
    for f in sorted(glob.glob(os.path.join(SESSION_STORAGE, "*.log")) + glob.glob(os.path.join(SESSION_STORAGE, "*.ldb")),
                    key=os.path.getmtime):
        try:
            with open(f, "rb") as fh:
                text = fh.read().decode("utf-16-le", "replace")
        except OSError:
            continue
        for m in VISIT.finditer(text):
            try:
                title = json.loads('"' + m.group(2) + '"')
            except ValueError:
                title = m.group(2)
            out[title] = (m.group(1), bool(m.group(3)))
    return out


AGENT_LINE = re.compile(r"^\s{2}(?P<title>.+?) \[(?P<id>[0-9a-f]{6})\]\s+·\s+(?P<kind>[^·]+?)\s+·\s+(?P<state>[^·]+?)(\s+·.*)?$")


def parse_agents(text):
    index = load_cloud_index()
    out = []
    for line in (text or "").splitlines():
        m = AGENT_LINE.match(line)
        if not m or m["kind"].strip() != "cloud":
            continue
        state = m["state"].strip()
        if state in ("idle", "offline"):
            continue
        col = "waiting" if "waiting" in state else "working"
        sid, archived = index.get(m["title"], (None, False))
        # Fora da lista do app = antiga ou arquivada há tempo: não é do seu dia.
        if archived or not sid:
            continue
        out.append({"id": m["id"], "kind": "cloud", "title": m["title"], "column": col,
                    "detail": state, "lastActivityAt": None,
                    "link": f"claude://claude.ai/epitaxy/{sid}" if sid else None, "branch": None, "pr": None})
    return out


API = "https://api.anthropic.com/v1/code/sessions"
BUCKET = {"working": "working", "blocked": "waiting", "review_ready": "confirm_pr", "completed": "done"}


RENEW = os.path.expanduser("~/.cache/adhd/renew.json")
RENEW_EVERY_S = 15 * 60


def claude_bin():
    import shutil
    for c in (shutil.which("claude"), os.path.expanduser("~/.local/bin/claude"),
              "/opt/homebrew/bin/claude", "/usr/local/bin/claude"):
        if c and os.path.exists(c):
            return c
    return None


def renew_login():
    """Faz o CLI renovar o próprio login: uma chamada mínima do Haiku.

    O CLI troca o token vencido pelo refresh token e grava no Keychain; o mod
    nunca mexe no token. No máximo uma tentativa a cada 15 minutos, e nunca de
    dentro da própria renovação (o `claude -p` pode carregar este mod).
    """
    if os.environ.get("ADHD_RENEWING"):
        return False
    try:
        with open(RENEW) as f:
            if time.time() - json.load(f).get("at", 0) < RENEW_EVERY_S:
                return False
    except (OSError, ValueError):
        pass
    exe = claude_bin()
    if not exe:
        return False
    try:
        os.makedirs(os.path.dirname(RENEW), exist_ok=True)
        with open(RENEW, "w") as f:
            json.dump({"at": time.time()}, f)
        r = subprocess.run([exe, "-p", "ok", "--model", "haiku", "--max-turns", "1",
                            "--no-session-persistence"],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90,
                           cwd=os.path.dirname(RENEW),
                           env={**os.environ, "ADHD_RENEWING": "1"})
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def cloud_token(renew=True):
    """O token do login do CLI (Keychain). Só lido, nunca impresso.

    Vencido (ou a menos de 5 minutos de vencer), pede ao CLI pra renovar e lê de novo.
    """
    try:
        r = subprocess.run(["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                           capture_output=True, text=True, timeout=10)
        o = json.loads(r.stdout)["claudeAiOauth"]
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return None, "sem login do CLI"
    if (o.get("expiresAt") or 0) / 1000 < time.time() + 300:
        if renew and renew_login():
            return cloud_token(renew=False)
        return None, "login do CLI expirou e não renovou (rode claude auth login)"
    return o.get("accessToken"), None


def load_cloud_api(cutoff):
    """Todas as sessões da API (nuvem e bridge), as mais recentes primeiro.

    `status_bucket` é o mesmo balde que o app usa no "Aguardando": blocked =
    te esperando, working = rodando. Retorna (lista, erro).
    """
    import urllib.request, urllib.error
    tok, err = cloud_token()
    if not tok:
        return None, err
    out, cursor = [], None
    for _ in range(4):
        url = API + "?limit=50" + (f"&cursor={cursor}" if cursor else "")
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}", "anthropic-version": "2023-06-01"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 401 and not out and renew_login():
                tok, err = cloud_token(renew=False)
                if tok:
                    continue
            return None, f"API da nuvem respondeu {e.code}"
        except (OSError, ValueError) as e:
            return None, f"API da nuvem: {e}"
        page = d.get("data") or []
        out += page
        cursor = d.get("next_cursor")
        if not cursor or not page or (iso_ms(page[-1].get("last_event_at")) or 0) < cutoff:
            break
    return out, None


def pending_of(api):
    """Pergunta ou pedido de permissão em aberto (o turno conta como rodando, mas espera você)."""
    if not api:
        return None
    em = api.get("external_metadata") or {}
    pa = em.get("pending_action") or (em.get("pending_actions") or [None])[0]
    if api.get("worker_status") != "requires_action" and not pa:
        return None
    pa = pa or {}
    qs = ((pa.get("input") or {}).get("questions") or [])
    if qs and qs[0].get("question"):
        q = qs[0]["question"]
        return ("Pergunta: " + q[:220] + ("…" if len(q) > 220 else "")) + (f" (+{len(qs) - 1})" if len(qs) > 1 else "")
    name = pa.get("display_tool_name") or pa.get("analytics_tool_name") or "ação"
    return f"Pedindo permissão: {name}" + (f" — {pa['action_description']}" if pa.get("action_description") else "")


def classify_cloud(s):
    em = s.get("external_metadata") or {}
    pts = em.get("post_turn_summary") or {}
    col = BUCKET.get(s.get("status_bucket"), "done")
    if s.get("worker_status") == "running":
        col = "working"
    ask = pending_of(s)
    if ask:
        col = "waiting"
    sid = "session_" + s["id"].split("_", 1)[1]
    branch = next(iter((em.get("current_branches") or {}).values()), None)
    return {"id": sid, "kind": "cloud", "title": s.get("title") or "(sem título)", "column": col,
            "detail": ask or pts.get("needs_action") or pts.get("status_detail") or "",
            "lastActivityAt": iso_ms(s.get("last_event_at")),
            "link": f"claude://claude.ai/epitaxy/{sid}", "branch": branch, "pr": None}


def iso_ms(s):
    try:
        import calendar
        return calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")) * 1000
    except (TypeError, ValueError):
        return None


def search_prs():
    return gh_json(["search", "prs", "--author", "@me", "--state", "open", "--limit", "50",
                    "--json", "number,title,url,repository,updatedAt,isDraft"]) or []


MERGED_SHOWN = 8
MERGED_QUERY = """{search(query:"is:pr is:merged author:@me sort:updated-desc",type:ISSUE,first:30){
nodes{... on PullRequest{number title url mergedAt}}}}"""


def merged_prs():
    """Os últimos PRs seus que entraram, o mais novo primeiro.

    A busca ordena por atualização (comentário novo num PR velho conta), então
    a ordem por merge é feita aqui. Se o GitHub falhar, repete a lista anterior.
    """
    d = gh_json(["api", "graphql", "-f", f"query={MERGED_QUERY}"])
    try:
        nodes = [n for n in d["data"]["search"]["nodes"] if n and n.get("mergedAt")]
    except (TypeError, KeyError):
        try:
            with open(LAST) as f:
                return json.load(f).get("merged") or []
        except (OSError, ValueError, AttributeError):
            return []
    nodes.sort(key=lambda n: n["mergedAt"], reverse=True)
    return [{"number": n["number"], "title": n["title"], "url": n["url"], "at": iso_ms(n["mergedAt"])}
            for n in nodes[:MERGED_SHOWN]]


def open_prs(found, items, local, archived, cloud=()):
    """Todos os seus PRs abertos, mesmo sem sessão recente (ou vindos da nuvem).

    Um PR que já aparece num card de sessão não se repete. A sessão dona é
    achada no `prs` de qualquer sessão local, arquivada ou antiga.
    """
    shown = {(i["pr"] or {}).get("url") for i in items if i.get("pr")}
    owner = {}
    for meta in local.values():
        for p in meta.get("prs") or []:
            if p.get("url"):
                owner[p["url"]] = meta
    by_branch = {}
    for c in cloud:
        b = next(iter(((c.get("external_metadata") or {}).get("current_branches") or {}).values()), None)
        if b:
            by_branch[b] = c
    out = []
    for pr in found:
        if pr["url"] in shown:
            continue
        repo = pr["repository"]["nameWithOwner"]
        st = pr_status(repo, pr["number"])
        col = {"rocket": "merge", "running": "reviewing", "reviewed": "reviewed"}.get(st.get("bot"), "pr_open")
        meta = owner.get(pr["url"])
        if meta and (meta.get("isArchived") or meta["sessionId"] in archived):
            continue
        cs = by_branch.get(st.get("headRefName"))
        if cs and cs.get("status") == "archived":
            continue
        if cs and not meta:
            meta = {"title": cs.get("title"), "sessionId": "session_" + cs["id"].split("_", 1)[1]}
        out.append({
            "id": f"{repo}#{pr['number']}",
            "kind": "pr",
            "title": (meta or {}).get("title") or pr["title"],
            "column": col,
            "detail": ("rascunho · " if pr.get("isDraft") else "") + (pr["title"] if meta else repo),
            "lastActivityAt": iso_ms(pr.get("updatedAt")),
            "link": f"claude://claude.ai/epitaxy/{meta['sessionId']}" if meta else None,
            "branch": None,
            "pr": {"number": pr["number"], "url": pr["url"], "state": "OPEN", "bot": st.get("bot")},
        })
    return out


ABOUT = os.path.expanduser("~/.cache/adhd/about.json")
ABOUT_KEEP_S = 30 * 86400


def load_about():
    """Resumo de uma frase por sessão: {id: {"text", "activity", "at"}}. Escrito pelo mod."""
    try:
        with open(ABOUT) as f:
            d = json.load(f)
        return {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_about(new):
    old = time.time() * 1000 - ABOUT_KEEP_S * 1000
    d = {k: v for k, v in {**load_about(), **new}.items() if (v.get("at") or 0) > old}
    os.makedirs(os.path.dirname(ABOUT), exist_ok=True)
    tmp = f"{ABOUT}.{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, ABOUT)


ARTIFACT_FRESH_MS = 3 * 86400 * 1000


def artifact_of(found, activity):
    """O artefato em que a sessão está mexendo: o último atualizado.

    Se ficou mais de 3 dias pra trás da atividade da sessão, o trabalho já é outro.
    """
    best = None
    for a in found or []:
        if not isinstance(a, dict) or not str(a.get("url") or "").startswith("https://claude.ai/"):
            continue
        at = a.get("updatedAt") or iso_ms(a.get("updated_at")) or 0
        if best is None or at > best["at"]:
            best = {"url": a["url"], "title": a.get("title") or "artefato", "at": at}
    return best if best and (activity or 0) - best["at"] <= ARTIFACT_FRESH_MS else None


def main():
    raw = sys.stdin.read() if not sys.stdin.isatty() else ""
    data = json.loads(raw) if raw.strip() else {}
    rows = {r["sessionId"]: r for r in data.get("sessions") or [] if r.get("sessionId")}
    local = load_local()
    archived = load_archived()
    cutoff = (time.time() - RECENT_DAYS * 86400) * 1000
    load_heads()
    # Tudo que espera rede ou git roda junto; a classificação vem depois, já com as respostas.
    ex = ThreadPoolExecutor(16)
    f_cloud = ex.submit(load_cloud_api, cutoff)
    f_prs = ex.submit(search_prs)
    f_merged = ex.submit(merged_prs)
    host = data.get("host")  # a sessão que roda o quadro nunca entra nele
    mine = []
    for sid, meta in local.items():
        if meta.get("isArchived") or sid in archived:
            continue
        if host and host in (meta.get("cliSessionId"), meta.get("lastAssistantCliSessionId")):
            continue
        row = rows.get(sid)
        if row and row.get("isArchived"):
            continue
        if (meta.get("lastActivityAt") or 0) < cutoff and not (row and row.get("isRunning")):
            continue
        mine.append((meta, row, ex.submit(local_facts, meta, row)))
    found = f_prs.result()
    list(ex.map(lambda p: pr_status(p["repository"]["nameWithOwner"], p["number"]), found))
    cloud, cloud_err = f_cloud.result()
    bridges = {c.get("title"): c for c in cloud or ()
               if c.get("environment_kind") == "bridge" and c.get("status") != "archived"}
    items = [classify_local(meta, row, f.result(), bridges.get(meta.get("title"))) for meta, row, f in mine]
    merged = f_merged.result()
    ex.shutdown()
    save_heads()
    if cloud is None:
        items += parse_agents(data.get("agents"))  # sem API: o ListAgents, menos fiel
    else:
        for c in cloud:
            # bridge = sessão local vista pela API; já vem do disco.
            if c.get("environment_kind") != "anthropic_cloud" or c.get("status") == "archived":
                continue
            if (iso_ms(c.get("last_event_at")) or 0) < cutoff:
                continue
            items.append(classify_cloud(c))
    items += open_prs(found, items, local, archived, cloud or ())
    # Link web (abre no celular): nuvem direto; local só se tiver ponte (Remote Control).
    bridge = {c.get("title"): "session_" + c["id"].split("_", 1)[1] for c in cloud or ()
              if c.get("environment_kind") == "bridge" and c.get("status") != "archived"}
    about = load_about()
    artifacts = {"session_" + c["id"].split("_", 1)[1]: (c.get("external_metadata") or {}).get("artifacts") for c in cloud or ()}
    artifacts.update({k: m.get("publishedArtifacts") for k, m in local.items()})
    for i in items:
        sid = None
        if i["link"] and "/session_" in i["link"]:
            sid = i["link"].rsplit("/", 1)[1]
        elif i["kind"] == "local":
            sid = bridge.get(i["title"])
        i["webLink"] = f"https://claude.ai/code/{sid}" if sid else None
        # O card de PR usa o resumo da sessão dona dele.
        i["aboutId"] = i["id"] if i["kind"] != "pr" else (i["link"] or "").rsplit("/", 1)[-1] or None
        a = about.get(i["aboutId"]) or {}
        i["about"], i["aboutActivity"], i["aboutAt"] = a.get("text") or None, a.get("activity"), a.get("at")
        i["artifact"] = artifact_of(artifacts.get(i["aboutId"]), i["lastActivityAt"])
    items.sort(key=lambda i: -(i.get("lastActivityAt") or 0))
    counts = {c: sum(1 for i in items if i["column"] == c) for c in COLUMNS}
    result = {"generatedAt": int(time.time() * 1000), "items": items, "counts": counts, "merged": merged, "cloudError": cloud_err}
    # Batimento: deixa a última coleta em disco pra conferir se o refresh roda.
    try:
        os.makedirs(os.path.dirname(LAST), exist_ok=True)
        with open(LAST, "w") as fh:
            json.dump(result, fh, ensure_ascii=False)
    except OSError:
        pass
    json.dump(result, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
