#!/usr/bin/env python3
"""O que se está fazendo em cada sessão, pro resumo de uma frase do card.

  context.py read  < {"ids": ["local_…", "session_…"]}   -> {"<id>": "<conversa recente>"}
  context.py save  < {"<id>": {"text", "activity", "at"}}  -> junta no cache

O texto são os últimos pedidos da pessoa e a última resposta do agente: do
transcript em disco (local) ou da API de sessões (nuvem). O resumo é feito
pelo mod; aqui só se lê e se guarda.
"""
import glob
import json
import os
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import collect

ASKS, ASK_CHARS, ANSWER_CHARS = 8, 600, 1200
# Blocos que o app injeta na mensagem: não são o que a pessoa pediu.
NOISE = re.compile(r"<(system-reminder|task-notification|local-command-[a-z]+|command-[a-z]+|ci-monitor-event|side-sessions-event)\b.*?(</\1>|\Z)", re.S)


# Mensagens inteiras que chegam como "user" mas não são da pessoa.
SKIP = ("[Request interrupted", "Tool loaded", "This session is being continued", "Base directory for this skill",
        "Stop hook feedback", "Another Claude session sent", "<agent-message", "[Image:", "[SYSTEM NOTIFICATION",
        "Caveat:")


def text_of(message):
    c = (message or {}).get("content")
    if isinstance(c, str):
        return c
    return "\n".join(b.get("text") or "" for b in c or [] if isinstance(b, dict) and b.get("type") == "text")


def clean(text):
    text = NOISE.sub("", text).strip()
    return "" if text.startswith(SKIP) else text


def pick(rows, first=""):
    """rows: (papel, texto), do mais novo pro mais velho. first: o pedido que abriu a sessão."""
    asks, answer = [], ""
    for role, text in rows:
        text = clean(text)
        if not text:
            continue
        if role == "assistant":
            answer = answer or text
        elif len(asks) < ASKS:
            asks.append(text[:ASK_CHARS])
        if answer and len(asks) >= ASKS:
            break
    if not asks and not answer:
        return ""
    opening = f"Pedido que abriu a sessão:\n{first[:ASK_CHARS]}\n\n" if first and first[:ASK_CHARS] not in asks else ""
    return opening + ("Pedidos da pessoa, do mais antigo pro mais recente:\n" + "\n".join("- " + a for a in reversed(asks)) +
            "\n\nÚltima resposta do agente:\n" + answer[:ANSWER_CHARS])


def tail_rows(path, size):
    with open(path, "rb") as f:
        f.seek(0, 2)
        end = f.tell()
        f.seek(max(0, end - size))
        lines = f.read().split(b"\n")
    if end > size:
        lines = lines[1:]  # a primeira veio cortada
    out = []
    for line in reversed(lines):
        if b'"type":"user"' not in line and b'"type":"assistant"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") in ("user", "assistant") and not d.get("isMeta") and not d.get("isSidechain"):
            out.append((d["type"], text_of(d.get("message"))))
    return out


def first_ask(path):
    with open(path, "rb") as f:
        for n, line in enumerate(f):
            if n > 400:
                break
            if b'"type":"user"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") == "user" and not d.get("isMeta"):
                t = clean(text_of(d.get("message")))
                if t:
                    return t
    return ""


def read_local(meta):
    files = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{meta.get('cliSessionId')}.jsonl"))
    if not files:
        return ""
    path = max(files, key=os.path.getmtime)
    rows = []
    for mb in (2, 12):  # sessões longas têm dezenas de MB; quase sempre o fim basta
        rows = tail_rows(path, mb * 1024 * 1024)
        if sum(1 for role, t in rows if role == "user" and clean(t)) >= ASKS or os.path.getsize(path) <= mb * 1024 * 1024:
            break
    return pick(rows, first_ask(path))


def read_cloud(sid, tok):
    rows, cursor = [], None
    for _ in range(6):
        url = f"{collect.API}/cse_{sid.split('_', 1)[1]}/events?limit=100" + (f"&cursor={cursor}" if cursor else "")
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}", "anthropic-version": "2023-06-01"})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.load(r)
        for e in d.get("data") or []:
            p = e.get("payload") or {}
            if e.get("event_type") in ("user", "assistant") and not p.get("isMeta") and not p.get("parent_tool_use_id"):
                rows.append((e["event_type"], text_of(p.get("message"))))
        cursor = d.get("next_cursor")
        if not cursor or sum(1 for role, t in rows if role == "user" and clean(t)) >= ASKS:
            break
    return pick(rows)


def read(ids):
    ids = [i for i in ids if re.fullmatch(r"(local|session)_[A-Za-z0-9_-]+", i)]
    local = collect.load_local() if any(i.startswith("local_") for i in ids) else {}
    tok = collect.cloud_token()[0] if any(i.startswith("session_") for i in ids) else None

    def one(i):
        try:
            if i.startswith("local_"):
                return read_local(local[i]) if i in local else ""
            return read_cloud(i, tok) if tok else ""
        except (OSError, ValueError):
            return ""
    with ThreadPoolExecutor(6) as ex:
        return {i: t for i, t in zip(ids, ex.map(one, ids)) if t}


if __name__ == "__main__":
    data = json.load(sys.stdin)
    if sys.argv[1] == "read":
        json.dump(read(data["ids"]), sys.stdout, ensure_ascii=False)
    else:
        collect.save_about(data)
