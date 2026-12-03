#!/usr/bin/env python3
"""Generate the CS and EN frontends pages from the frontends table in CESNET/metacentrum-user-docs.

The table is read from a local clone at the commit pinned in reuse_frontends.json, so the pages
change only when a reviewed commit changes that pin:

    git clone --filter=blob:none https://github.com/CESNET/metacentrum-user-docs /tmp/metacentrum-user-docs
    python3 scripts/reuse_frontends.py --upstream /tmp/metacentrum-user-docs

The script stops without writing anything when the table has other columns than expected, a row it
cannot convert safely, or a link outside https://docs.metacentrum.cz. It writes both pages to
temporary files first and renames them into place only when both were written.

    python3 scripts/reuse_frontends.py --self-test
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path(__file__).resolve().with_suffix('.json')

HEADER = ['Frontend address', 'Aliased as', 'Native home', 'OS', 'Physically located in', 'Note']
HEADINGS = {
    'en': HEADER,
    'cs': ['Adresa serveru', 'Aliasy', 'Domovský adresář', 'OS', 'Fyzické umístění', 'Poznámka'],
}
TITLES = {'en': 'Frontends', 'cs': 'Přístupové servery (frontendy)'}
ATTRIBUTION = {
    'en': ('This table is adapted from [[{source_url}|{source_path}]] in CESNET/metacentrum-user-docs, '
           'revision {commit}, by the CESNET/metacentrum-user-docs contributors, licensed under '
           '[[https://creativecommons.org/licenses/by/4.0/|CC BY 4.0]]. '
           'Changes: converted from Markdown to DokuWiki syntax. '
           'The original is provided as is, without warranties.'),
    'cs': ('Tabulka je převzata ze souboru [[{source_url}|{source_path}]] v repozitáři '
           'CESNET/metacentrum-user-docs, revize {commit}; autoři: přispěvatelé CESNET/metacentrum-user-docs; '
           'licence [[https://creativecommons.org/licenses/by/4.0/deed.cs|CC BY 4.0]]. '
           'Změny: převedeno z Markdownu do syntaxe DokuWiki, nadpisy sloupců přeloženy do češtiny, '
           'poznámky ponechány v angličtině. Původní obsah je poskytován tak, jak je, bez záruk.'),
}


def load_config(path):
    cfg = json.loads(path.read_text(encoding='utf-8'))
    for key in ('upstream_repo', 'upstream_commit', 'source_path', 'outputs'):
        if key not in cfg:
            raise ValueError(f'{path.name}: "{key}" is missing')
    if not re.fullmatch(r'[0-9a-f]{40}', cfg['upstream_commit']):
        raise ValueError(f'{path.name}: upstream_commit must be a full 40-character commit hash')
    if sorted(cfg['outputs']) != ['cs', 'en']:
        raise ValueError(f'{path.name}: outputs must name exactly one cs and one en file')
    return cfg


def plain(value):
    """Cell text as literal DokuWiki text (%%...%%)."""
    if any(c in value for c in ('|', '^', '\n', '\r', '%%')):
        raise ValueError(f'unsupported characters in table text: {value!r}')
    return '%%' + value + '%%' if value else ''


def cell(value):
    """Convert one Markdown cell; links are allowed only to https://docs.metacentrum.cz."""
    parts, end = [], 0
    for match in re.finditer(r'\[([^\[\]]+)\]\(([^()\s]+)\)', value):
        parts.append(plain(value[end:match.start()]))
        label, link = match.groups()
        url = urlsplit(link)
        if (url.scheme != 'https' or url.hostname != 'docs.metacentrum.cz' or url.username or url.password
                or url.port or re.search(r'[\[\]|<>]', link) or not re.fullmatch(r'[A-Za-z0-9 /_-]+', label)):
            raise ValueError(f'unsupported link: {link!r}')
        parts.append(f'[[{link}|{label}]]')
        end = match.end()
    rest = value[end:]
    if '[' in rest or '](' in rest:
        raise ValueError(f'unsupported Markdown link syntax: {value!r}')
    parts.append(plain(rest))
    return ''.join(parts)


def parse(text):
    """Return the table rows; refuse any header, separator or row this script does not know."""
    lines = [line.strip() for line in text.splitlines() if line.strip().startswith('|')]
    rows = [[c.strip() for c in line.strip('|').split('|')] for line in lines]
    if len(rows) < 3 or rows[0] != HEADER:
        raise ValueError(f'unknown table header: {rows[0] if rows else None!r} (expected {HEADER!r})')
    if len(rows[1]) != len(HEADER) or not all(re.fullmatch(r':?-{3,}:?', c) for c in rows[1]):
        raise ValueError('unknown table separator line')
    body = rows[2:]
    for row in body:
        if len(row) != len(HEADER):
            raise ValueError(f'row with {len(row)} cells instead of {len(HEADER)}: {row!r}')
        if not re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', row[0]):
            raise ValueError(f'unexpected frontend address: {row[0]!r}')
        for value in row:
            cell(value)
    if len({row[0] for row in body}) != len(body):
        raise ValueError('duplicate frontend address')
    return body


def render(rows, lang, cfg):
    commit = cfg['upstream_commit']
    source_url = f"{cfg['upstream_repo']}/blob/{commit}/{cfg['source_path']}"
    lines = [
        f'====== {TITLES[lang]} ======',
        '',
        ATTRIBUTION[lang].format(source_url=source_url, source_path=cfg['source_path'], commit=commit),
        '',
        '^ ' + ' ^ '.join(HEADINGS[lang]) + ' ^',
    ]
    lines += ['| ' + ' | '.join(cell(v) for v in row) + ' |' for row in rows]
    return '\n'.join(lines) + '\n'


def read_upstream(clone, cfg):
    spec = f"{cfg['upstream_commit']}:{cfg['source_path']}"
    result = subprocess.run(['git', '-C', str(clone), 'show', spec], capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f'cannot read {spec} from {clone}: {result.stderr.strip()}')
    return result.stdout


def write_all(outputs):
    """Write every (path, text) to a temporary file first; rename them only when all were written."""
    temps = []
    try:
        for path, text in outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent)
            temps.append(tmp)
            with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, 0o644)
    except BaseException:
        for tmp in temps:
            Path(tmp).unlink(missing_ok=True)
        raise
    for (path, _), tmp in zip(outputs, temps):
        os.replace(tmp, path)


def generate(clone, cfg, root=ROOT):
    rows = parse(read_upstream(clone, cfg))
    outputs = [(root / cfg['outputs'][lang], render(rows, lang, cfg)) for lang in ('cs', 'en')]
    write_all(outputs)
    return len(rows), [str(path.relative_to(root)) for path, _ in outputs]


def self_test():
    cfg = {'upstream_repo': 'https://github.com/CESNET/metacentrum-user-docs', 'upstream_commit': 'a' * 40,
           'source_path': 'content/docs/include/frontends.md',
           'outputs': {'cs': 'cs.txt', 'en': 'en.txt'}}
    sample = ('| ' + ' | '.join(HEADER) + ' |\n|' + '|'.join(['---'] * 6) + '|\n'
              '| node.example.cz | alias.example.cz | /storage/home | Debian 12 | Praha |'
              ' [guide](https://docs.metacentrum.cz/en/docs/welcome) |\n')
    rows = parse(sample)
    assert len(rows) == 1
    cs, en = render(rows, 'cs', cfg), render(rows, 'en', cfg)
    assert 'Domovský adresář' in cs and 'CC BY 4.0' in cs and 'CC BY 4.0' in en
    assert f"/blob/{'a' * 40}/content/docs/include/frontends.md" in en
    assert '[[https://docs.metacentrum.cz/en/docs/welcome|guide]]' in en
    assert all(not line.endswith((' ', '\t')) for line in (cs + en).splitlines()) and en.endswith('\n')
    bad_inputs = {
        'unknown header': sample.replace('| OS |', '| Operating system |'),
        'extra column': sample.replace('| Note |', '| Note | Owner |'),
        'duplicate row': sample + sample.splitlines()[-1] + '\n',
        'foreign link': sample.replace('https://docs.metacentrum.cz', 'https://example.com'),
        'script link': sample.replace('https://docs.metacentrum.cz/en/docs/welcome', 'javascript:alert(1)'),
        'literal marker': sample.replace('Debian 12', '%%unsafe'),
        'table syntax': sample.replace('Debian 12', 'Debian ^ 12'),
        'bad address': sample.replace('node.example.cz', 'node example'),
    }
    for name, text in bad_inputs.items():
        try:
            parse(text)
        except ValueError:
            continue
        raise AssertionError(f'accepted input with {name}')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        first = root / 'cs.txt'
        first.write_text('old\n')
        blocker = root / 'blocker'
        blocker.write_text('a file, so no folder can be created below it\n')
        try:
            write_all([(first, 'new\n'), (blocker / 'en.txt', 'new\n')])
        except OSError:
            pass
        else:
            raise AssertionError('write to an impossible path succeeded')
        assert first.read_text() == 'old\n', 'first output replaced although the second failed'
        assert sorted(p.name for p in root.iterdir()) == ['blocker', 'cs.txt'], 'temporary file left behind'
    print('reuse_frontends self-test passed')


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--upstream', type=Path, help='local clone of CESNET/metacentrum-user-docs')
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if args.upstream is None:
        parser.error('--upstream is required')
    try:
        cfg = load_config(args.config)
        count, written = generate(args.upstream, cfg)
    except ValueError as error:
        print(f'reuse_frontends: {error}; nothing was written', file=sys.stderr)
        return 1
    print(f"reuse_frontends: {count} rows from {cfg['upstream_commit']} -> {', '.join(written)}")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
