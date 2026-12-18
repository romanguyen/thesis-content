#!/usr/bin/env python3
"""Generate Czech and English wiki pages from tables in CESNET/metacentrum-user-docs.

reuse_tables.json lists, for each include file, the tables it must contain and the two pages to write.
Each run reads every file at the newest upstream commit that changed it. A file with anything the
script does not know is refused, and its pages stay as they are. Tests: scripts/tests/test_reuse_tables.py
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path(__file__).resolve().with_suffix(".json")
LANGS = ("cs", "en")

ATTRIBUTION = {
    "en": (
        "This page is adapted from [[{source_url}|{source_path}]] in CESNET/metacentrum-user-docs, "
        "revision {commit}, by the CESNET/metacentrum-user-docs contributors, licensed under "
        "[[https://creativecommons.org/licenses/by/4.0/|CC BY 4.0]]. "
        "Changes: converted from Markdown to DokuWiki syntax. "
        "The original is provided as is, without warranties."
    ),
    "cs": (
        "Stránka je převzata ze souboru [[{source_url}|{source_path}]] v repozitáři "
        "CESNET/metacentrum-user-docs, revize {commit}; autoři: přispěvatelé CESNET/metacentrum-user-docs; "
        "licence [[https://creativecommons.org/licenses/by/4.0/deed.cs|CC BY 4.0]]. "
        "Změny: převedeno z Markdownu do syntaxe DokuWiki, nadpisy přeloženy do češtiny, "
        "obsah tabulek ponechán v angličtině. Původní obsah je poskytován tak, jak je, bez záruk."
    ),
}


def load_config(path):
    cfg = json.loads(path.read_text(encoding="utf-8"))
    for page in cfg["pages"]:
        for out in page["outputs"].values():
            if not re.fullmatch(r"data/pages/[a-z0-9_/-]+\.txt", out):
                raise ValueError(f"{path.name}: output {out!r} is not a page under data/pages/")
    return cfg


def literal(value):
    """Text as literal DokuWiki text (%%...%%), which DokuWiki does not read as markup."""
    if any(c in value for c in ("|", "^", "\n", "\r", "%%")):
        raise ValueError(f"unsupported characters in table text: {value!r}")
    return "%%" + value + "%%" if value else ""


def plain(value):
    """Cell text outside links and code; refuse Markdown that would be shown wrongly."""
    if any(m in value for m in ("`", "**", "__", "](")) or re.search(r"<[A-Za-z/!]", value):
        raise ValueError(f"Markdown or HTML that the script does not convert: {value!r}")
    return literal(value)


TOKEN = re.compile(r"\[([^\[\]]+)\]\(([^()\s]+)\)|`([^`]+)`")


def cell(value, hosts):
    """Convert one Markdown cell: inline code becomes monospace; links may go only to the configured hosts."""
    parts, end = [], 0
    for match in TOKEN.finditer(value):
        parts.append(plain(value[end : match.start()]))
        label, link, code = match.groups()
        end = match.end()
        if code is not None:
            parts.append("''" + literal(code) + "''")
            continue
        url = urlsplit(link)
        if (
            url.scheme != "https"
            or url.hostname not in hosts
            or url.username
            or url.password
            or url.port
            or re.search(r"[\[\]|<>]", link)
            or not re.fullmatch(r"[A-Za-z0-9 /_-]+", label)
        ):
            raise ValueError(f"unsupported link: {link!r}")
        parts.append(f"[[{link}|{label}]]")
    parts.append(plain(value[end:]))
    return "".join(parts)


def split_tables(text):
    """Return the tables of a Markdown file as lists of rows; a table is a run of lines starting with |."""
    tables, current = [], []
    for line in text.splitlines():
        if line.strip().startswith("|"):
            current.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return tables


def parse_table(rows, spec, hosts):
    """Return the converted body rows; refuse any header, separator or row this table does not expect."""
    header = spec["header"]
    if len(rows) < 3 or rows[0] != header:
        raise ValueError(f"unknown table header: {rows[0] if rows else None!r} (expected {header!r})")
    if len(rows[1]) != len(header) or not all(re.fullmatch(r":?-{3,}:?", c) for c in rows[1]):
        raise ValueError("unknown table separator line")
    body = rows[2:]
    converted = []
    for row in body:
        if len(row) != len(header):
            raise ValueError(f"row with {len(row)} cells instead of {len(header)}: {row!r}")
        if not re.fullmatch(spec["key"], row[0]):
            raise ValueError(f"unexpected value in the first column: {row[0]!r}")
        converted.append([cell(value, hosts) for value in row])
    if len({row[0] for row in body}) != len(body):
        raise ValueError(f"repeated value in the first column of {header[0]!r}")
    return converted


def parse(text, page, hosts):
    tables = split_tables(text)
    if len(tables) != len(page["tables"]):
        raise ValueError(f"{len(tables)} tables instead of {len(page['tables'])}")
    return [parse_table(rows, spec, hosts) for rows, spec in zip(tables, page["tables"])]


def render(page, tables, lang, cfg, commit):
    source_url = f"{cfg['upstream_repo']}/blob/{commit}/{page['source_path']}"
    lines = [
        f"====== {page['title'][lang]} ======",
        "",
        ATTRIBUTION[lang].format(source_url=source_url, source_path=page["source_path"], commit=commit),
    ]
    for spec, rows in zip(page["tables"], tables):
        lines.append("")
        if len(page["tables"]) > 1:
            lines += [f"===== {spec['title'][lang]} =====", ""]
        headings = spec["header"] if lang == "en" else spec["headings_cs"]
        lines.append("^ " + " ^ ".join(headings) + " ^")
        lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def git(*args):
    result = subprocess.run(["git", *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def clone_upstream(cfg, target):
    """Clone only the configured branch, without file contents; git fetches a file when it is read."""
    git(
        "clone",
        "--quiet",
        "--filter=blob:none",
        "--no-checkout",
        "--single-branch",
        "--branch",
        cfg["upstream_branch"],
        cfg["upstream_repo"],
        str(target),
    )


def read_latest(clone, source_path):
    """Return the newest commit of the clone's HEAD that changed the file, and the file at that commit."""
    commit = git("-C", str(clone), "log", "-1", "--format=%H", "HEAD", "--", source_path).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError(f"{source_path} is not in the history of {clone}")
    return commit, git("-C", str(clone), "show", f"{commit}:{source_path}")


def generate(clone, cfg, root=ROOT):
    """Write the pages of every configured file; a refused file keeps its pages and does not stop the others."""
    lines, refused = [], False
    for page in cfg["pages"]:
        name = Path(page["source_path"]).name
        try:
            commit, text = read_latest(clone, page["source_path"])
            tables = parse(text, page, cfg["link_hosts"])
            # Both languages are rendered before either file is opened, so a refusal never leaves half a pair.
            texts = {lang: render(page, tables, lang, cfg, commit) for lang in LANGS}
            paths = {lang: root / page["outputs"][lang] for lang in LANGS}
        except (ValueError, KeyError) as error:
            reason = f"missing configuration entry {error}" if isinstance(error, KeyError) else error
            lines.append(f"{name}: refused ({reason}); its pages were left as they are")
            refused = True
            continue
        for lang in LANGS:
            paths[lang].parent.mkdir(parents=True, exist_ok=True)
            with open(paths[lang], "w", encoding="utf-8", newline="\n") as handle:
                handle.write(texts[lang])
        lines.append(f"{name}: {sum(len(rows) for rows in tables)} rows from {commit[:7]}")
    return lines, refused


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--upstream",
        type=Path,
        help="existing clone of CESNET/metacentrum-user-docs, used as it is (default: a fresh clone)",
    )
    args = parser.parse_args(argv)
    try:
        cfg = load_config(CONFIG)
        if args.upstream is not None:
            lines, refused = generate(args.upstream, cfg)
        else:
            with tempfile.TemporaryDirectory(prefix="metacentrum-user-docs-") as tmp:
                clone_upstream(cfg, Path(tmp) / "clone")
                lines, refused = generate(Path(tmp) / "clone", cfg)
    except ValueError as error:
        print(f"reuse_tables: {error}", file=sys.stderr)
        return 1
    for line in lines:
        print(f"reuse_tables: {line}", file=sys.stderr if "refused" in line else sys.stdout)
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
