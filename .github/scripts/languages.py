"""Redraw the Top Languages card in README.md.

LANG_TOKENS holds one read-only (Metadata) fine-grained token per line.
Logs of this workflow are public, so nothing here prints a repository name.
"""
import datetime
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

API = "https://api.github.com"
USER = "nandahadymulya"
README = "README.md"
TOKENS_NEEDED = 3  # one per account that owns counted repositories
SKIP_IDS = {1475072058}  # holds the same code as another repository
HIDE = {
    "HTML", "CSS", "SCSS", "Less", "MDX", "Markdown", "Dockerfile", "Makefile",
    "CMake", "Just", "Procfile", "Mustache", "Handlebars", "Jinja", "Go Template",
    "Smarty", "Batchfile", "PLpgSQL", "TSQL", "Inno Setup", "NSIS",
}
COLORS = ["#2f81f7", "#79c0ff", "#b6dcff", "#8b949e"]


def get(path, token):
    request = urllib.request.Request(API + path, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "language-card",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
    return json.loads(body) if body else []


def list_repos(token):
    page = 1
    while True:
        batch = get(f"/user/repos?visibility=private&per_page=100&page={page}", token)
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def is_main_author(repo, token):
    people = get(f"/repos/{repo['full_name']}/contributors?per_page=10", token)
    people = [p for p in people if p.get("type") != "Bot"]
    return bool(people) and people[0]["login"] == USER


def collect(tokens):
    found = {}
    for token in tokens:
        repos = list(list_repos(token))
        if not repos:  # for example a token that still waits for approval
            raise LookupError
        for repo in repos:
            if repo["private"] and repo["id"] not in SKIP_IDS:
                found[repo["id"]] = (repo, token)
    with ThreadPoolExecutor(8) as pool:
        mine = pool.map(lambda item: is_main_author(*item), found.values())
        kept = [item for item, ok in zip(found.values(), mine) if ok]
    # A repository copied to another owner counts once: the latest push wins.
    unique = {}
    for repo, token in sorted(kept, key=lambda item: item[0]["pushed_at"] or ""):
        unique[repo["name"].lower()] = (repo, token)
    totals = {}
    with ThreadPoolExecutor(8) as pool:
        for languages in pool.map(
            lambda item: get(f"/repos/{item[0]['full_name']}/languages", item[1]),
            unique.values(),
        ):
            for name, size in dict(languages).items():
                if name not in HIDE:
                    totals[name] = totals.get(name, 0) + size
    return totals


def shares(totals):
    """Top three languages plus the rest, as whole percentages that add up to 100."""
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    rows = ranked[:3]
    rest = ranked[3:]
    if rest:
        rows = rows + [("Others", sum(size for _, size in rest))]
    whole = sum(totals.values())
    exact = [size * 100 / whole for _, size in rows]
    percent = [int(x) for x in exact]
    by_fraction = sorted(range(len(rows)), key=lambda i: percent[i] - exact[i])
    for i in by_fraction[: 100 - sum(percent)]:
        percent[i] += 1
    return [(name, p) for (name, _), p in zip(rows, percent)], [name for name, _ in rest]


def card_url(rows, label):
    scale, width, height = 2, 204, 195  # drawn at 2x: the 12pt corner shows as 6px

    def pos(x, y):
        return 'pos="%.3f,%.3f!"' % (x * scale / 72, (height - y) * scale / 72)

    slices = ":".join(f"{color};" + f"{p / 100:g}".lstrip("0") for (_, p), color in zip(rows, COLORS) if p)
    graph = [
        "layout=neato;pad=0;margin=0;bgcolor=transparent;"
        'node[shape=plain,fontname="Segoe UI,Ubuntu,Helvetica,sans-serif",penwidth=0,margin=0,label=""]',
        'b[shape=box,style="rounded,filled",fillcolor="#2f81f714",fixedsize=true,width=%.4f,height=%.4f,%s]'
        % (width * scale / 72, height * scale / 72, pos(width / 2, height / 2)),
        'p[shape=circle,style=wedged,fillcolor="%s",fixedsize=true,width=2.44,%s]' % (slices, pos(56, 71)),
    ]
    for i, ((name, p), color) in enumerate(zip(rows, COLORS)):
        y = 44 + 18 * i
        graph.append('q%d[shape=box,style=filled,fillcolor="%s",fixedsize=true,width=.222,height=.222,%s]'
                     % (i, color, pos(114, y)))
        graph.append('t%d[shape=box,style="",fixedsize=true,width=1.8,height=.36,label="%s %d%%\\l",'
                     'fontsize=20,fontcolor="#768390",%s]' % (i, name, p, pos(155, y)))
    graph.append('n[label="Top Languages",fontsize=28,fontcolor="#2f81f7",%s]' % pos(102, 135))
    graph.append('d[label="By code size, %s",fontsize=24,fontcolor="#768390",%s]' % (label, pos(102, 161)))
    source = "graph{" + ";".join(graph) + "}"
    return "https://quickchart.io/graphviz?format=svg&graph=" + urllib.parse.quote(source, safe=",:")


def card_tag(rows, rest, today):
    parts = [f"{name} {p}%" for name, p in rows]
    alt = f"Top languages by code size, {today:%B %Y}: " + ", ".join(parts)
    if rest:
        alt += " (" + ", ".join(rest[:5]) + (" and more)" if len(rest) > 5 else ")")
    url = card_url(rows, f"{today:%b %Y}")
    return f'<img src="{html.escape(url)}" width="23.5%" alt="{html.escape(alt)}">'


def main():
    tokens = os.environ.get("LANG_TOKENS", "").split()
    if not tokens:
        print("::notice::LANG_TOKENS is not set yet, so the card stays as it is.")
        return 0
    if len(set(tokens)) != TOKENS_NEEDED:
        print(f"::error::LANG_TOKENS holds {len(set(tokens))} tokens, {TOKENS_NEEDED} are needed.")
        return 1
    try:
        totals = collect(tokens)
    except urllib.error.HTTPError as error:
        print(f"::error::GitHub answered {error.code}. A token may have expired.")
        return 1
    except LookupError:
        print("::error::One token reaches no repository. It may still wait for approval.")
        return 1
    except Exception as error:  # no traceback: it could name a repository
        print(f"::error::Could not count languages ({type(error).__name__}).")
        return 1
    if not totals:
        print("::error::The tokens reach no repository to count.")
        return 1
    rows, rest = shares(totals)
    with open(README, encoding="utf-8") as file:
        text = file.read()
    tag = card_tag(rows, rest, datetime.datetime.now(datetime.timezone.utc).date())
    text, changed = re.subn(r'<img src="https://quickchart\.io/graphviz[^>]*>', lambda _: tag, text)
    if changed != 1:
        print("::error::README.md has no single language card to replace.")
        return 1
    with open(README, "w", encoding="utf-8") as file:
        file.write(text)
    print("Counted: " + ", ".join(f"{name} {p}%" for name, p in rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
