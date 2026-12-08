#!/usr/bin/env python3
"""Generate Czech and English wiki pages from tables in CESNET/metacentrum-user-docs.

Each entry in reuse_tables.json names an include file of the documentation, the tables that the
file must contain (their exact headers, Czech column headings and a pattern for the first column)
and the two pages to write. A further table needs a new entry, not new code.

Each run takes, for every file, the newest commit of the upstream branch that changed it:

    python3 scripts/reuse_tables.py

The script makes a temporary clone of the upstream repository without file contents (or uses an
existing clone given with --upstream, as it is, without fetching) and rewrites the pages of a file
only when their text changes. The commit is named in each page's attribution, so upstream commits
that do not touch a file leave its pages as they are. The changed rows are reviewed in the pull
request that publishes them.

A file is refused, and its pages are left as they are, when it has another number of tables, a
header other than the configured one, a row with another number of cells, a repeated or unexpected
value in the first column, Markdown that the script does not convert, or a link outside the allowed
hosts. Besides plain text, a cell may hold links and inline code. Its text is written as literal
text (%%...%%), so it cannot act as DokuWiki markup. The two
pages of a file are written to temporary files first and renamed into place only when both were
written. The script exits with status 1 when it refused any file.

    python3 scripts/reuse_tables.py --self-test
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
LANGS = ('cs', 'en')

ATTRIBUTION = {
    'en': ('This page is adapted from [[{source_url}|{source_path}]] in CESNET/metacentrum-user-docs, '
           'revision {commit}, by the CESNET/metacentrum-user-docs contributors, licensed under '
           '[[https://creativecommons.org/licenses/by/4.0/|CC BY 4.0]]. '
           'Changes: converted from Markdown to DokuWiki syntax. '
           'The original is provided as is, without warranties.'),
    'cs': ('Stránka je převzata ze souboru [[{source_url}|{source_path}]] v repozitáři '
           'CESNET/metacentrum-user-docs, revize {commit}; autoři: přispěvatelé CESNET/metacentrum-user-docs; '
           'licence [[https://creativecommons.org/licenses/by/4.0/deed.cs|CC BY 4.0]]. '
           'Změny: převedeno z Markdownu do syntaxe DokuWiki, nadpisy přeloženy do češtiny, '
           'obsah tabulek ponechán v angličtině. Původní obsah je poskytován tak, jak je, bez záruk.'),
}


def load_config(path):
    cfg = json.loads(path.read_text(encoding='utf-8'))
    for key in ('upstream_repo', 'upstream_branch', 'link_hosts', 'pages'):
        if key not in cfg:
            raise ValueError(f'{path.name}: "{key}" is missing')
    if not re.fullmatch(r'[A-Za-z0-9._/-]+', cfg['upstream_branch']) or cfg['upstream_branch'].startswith('-'):
        raise ValueError(f'{path.name}: upstream_branch is not a plain branch name')
    if not all(re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', host) for host in cfg['link_hosts']):
        raise ValueError(f'{path.name}: link_hosts must be plain host names')
    outputs = []
    for page in cfg['pages']:
        name = page.get('source_path', '?')
        for key in ('source_path', 'title', 'outputs', 'tables'):
            if key not in page:
                raise ValueError(f'{path.name}: {name}: "{key}" is missing')
        if sorted(page['outputs']) != sorted(LANGS) or sorted(page['title']) != sorted(LANGS):
            raise ValueError(f'{path.name}: {name}: title and outputs need exactly one cs and one en entry')
        for out in page['outputs'].values():
            if not re.fullmatch(r'data/pages/[a-z0-9_/-]+\.txt', out) or '..' in out:
                raise ValueError(f'{path.name}: {name}: output {out!r} is not a page under data/pages/')
            outputs.append(out)
        if not page['tables']:
            raise ValueError(f'{path.name}: {name}: no tables')
        for spec in page['tables']:
            if len(spec['header']) != len(spec['headings_cs']):
                raise ValueError(f'{path.name}: {name}: header and headings_cs differ in length')
            re.compile(spec['key'])
            if len(page['tables']) > 1 and sorted(spec.get('title', {})) != sorted(LANGS):
                raise ValueError(f'{path.name}: {name}: a page with several tables needs a cs and en title per table')
    if len(set(outputs)) != len(outputs):
        raise ValueError(f'{path.name}: two entries write the same page')
    return cfg


def literal(value):
    """Text as literal DokuWiki text (%%...%%), which DokuWiki does not read as markup."""
    if any(c in value for c in ('|', '^', '\n', '\r', '%%')):
        raise ValueError(f'unsupported characters in table text: {value!r}')
    return '%%' + value + '%%' if value else ''


def plain(value):
    """Cell text outside links and code; refuse Markdown that would be shown wrongly."""
    if any(m in value for m in ('`', '**', '__', '](')) or re.search(r'<[A-Za-z/!]', value):
        raise ValueError(f'Markdown or HTML that the script does not convert: {value!r}')
    return literal(value)


TOKEN = re.compile(r'\[([^\[\]]+)\]\(([^()\s]+)\)|`([^`]+)`')


def cell(value, hosts):
    """Convert one Markdown cell: inline code becomes monospace; links may go only to the configured hosts."""
    parts, end = [], 0
    for match in TOKEN.finditer(value):
        parts.append(plain(value[end:match.start()]))
        label, link, code = match.groups()
        end = match.end()
        if code is not None:
            parts.append("''" + literal(code) + "''")
            continue
        url = urlsplit(link)
        if (url.scheme != 'https' or url.hostname not in hosts or url.username or url.password
                or url.port or re.search(r'[\[\]|<>]', link) or not re.fullmatch(r'[A-Za-z0-9 /_-]+', label)):
            raise ValueError(f'unsupported link: {link!r}')
        parts.append(f'[[{link}|{label}]]')
    parts.append(plain(value[end:]))
    return ''.join(parts)


def split_tables(text):
    """Return the tables of a Markdown file as lists of rows; a table is a run of lines starting with |."""
    tables, current = [], []
    for line in text.splitlines():
        if line.strip().startswith('|'):
            current.append([c.strip() for c in line.strip().strip('|').split('|')])
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return tables


def parse_table(rows, spec, hosts):
    """Return the converted body rows; refuse any header, separator or row this table does not expect."""
    header = spec['header']
    if len(rows) < 3 or rows[0] != header:
        raise ValueError(f'unknown table header: {rows[0] if rows else None!r} (expected {header!r})')
    if len(rows[1]) != len(header) or not all(re.fullmatch(r':?-{3,}:?', c) for c in rows[1]):
        raise ValueError('unknown table separator line')
    body = rows[2:]
    converted = []
    for row in body:
        if len(row) != len(header):
            raise ValueError(f'row with {len(row)} cells instead of {len(header)}: {row!r}')
        if not re.fullmatch(spec['key'], row[0]):
            raise ValueError(f'unexpected value in the first column: {row[0]!r}')
        converted.append([cell(value, hosts) for value in row])
    if len({row[0] for row in body}) != len(body):
        raise ValueError(f'repeated value in the first column of {header[0]!r}')
    return converted


def parse(text, page, hosts):
    tables = split_tables(text)
    if len(tables) != len(page['tables']):
        raise ValueError(f"{len(tables)} tables instead of {len(page['tables'])}")
    return [parse_table(rows, spec, hosts) for rows, spec in zip(tables, page['tables'])]


def render(page, tables, lang, cfg, commit):
    source_url = f"{cfg['upstream_repo']}/blob/{commit}/{page['source_path']}"
    lines = [
        f"====== {page['title'][lang]} ======",
        '',
        ATTRIBUTION[lang].format(source_url=source_url, source_path=page['source_path'], commit=commit),
    ]
    for spec, rows in zip(page['tables'], tables):
        lines.append('')
        if len(page['tables']) > 1:
            lines += [f"===== {spec['title'][lang]} =====", '']
        headings = spec['header'] if lang == 'en' else spec['headings_cs']
        lines.append('^ ' + ' ^ '.join(headings) + ' ^')
        lines += ['| ' + ' | '.join(row) + ' |' for row in rows]
    return '\n'.join(lines) + '\n'


def git(*args):
    result = subprocess.run(['git', *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def clone_upstream(cfg, target):
    """Clone only the configured branch, without file contents; git fetches a file when it is read."""
    git('clone', '--quiet', '--filter=blob:none', '--no-checkout', '--single-branch',
        '--branch', cfg['upstream_branch'], cfg['upstream_repo'], str(target))


def read_latest(clone, source_path):
    """Return the newest commit of the clone's HEAD that changed the file, and the file at that commit."""
    commit = git('-C', str(clone), 'log', '-1', '--format=%H', 'HEAD', '--', source_path).strip()
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError(f'{source_path} is not in the history of {clone}')
    return commit, git('-C', str(clone), 'show', f'{commit}:{source_path}')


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


def generate_page(clone, cfg, page, root=ROOT):
    """Write both pages of one file if either would change; return the commit, row count and changed pages."""
    commit, text = read_latest(clone, page['source_path'])
    tables = parse(text, page, cfg['link_hosts'])
    outputs = [(root / page['outputs'][lang], render(page, tables, lang, cfg, commit)) for lang in LANGS]
    changed = [str(path.relative_to(root)) for path, out in outputs
               if not path.exists() or path.read_text(encoding='utf-8') != out]
    if changed:
        write_all(outputs)
    return commit, sum(len(rows) for rows in tables), changed


def generate(clone, cfg, root=ROOT):
    """Process every configured file; a refused file does not stop the others. Return one line per file."""
    lines, refused = [], False
    for page in cfg['pages']:
        name = Path(page['source_path']).name
        try:
            commit, count, changed = generate_page(clone, cfg, page, root)
        except ValueError as error:
            lines.append(f'{name}: refused ({error}); its pages were left as they are')
            refused = True
            continue
        result = f"updated {', '.join(changed)}" if changed else 'pages unchanged'
        lines.append(f'{name}: {count} rows from {commit[:7]}; {result}')
    return lines, refused


def self_test():
    hosts = ['docs.metacentrum.cz']
    spec = {'header': ['Host', 'Nodes', 'Note'], 'headings_cs': ['Server', 'Uzly', 'Poznámka'],
            'key': r'[A-Za-z0-9.-]+\.[a-z]{2,}'}
    page = {'source_path': 'include/hosts.md', 'title': {'en': 'Hosts', 'cs': 'Servery'},
            'outputs': {'cs': 'cs.txt', 'en': 'en.txt'}, 'tables': [spec]}
    cfg = {'upstream_repo': 'https://github.com/CESNET/metacentrum-user-docs', 'upstream_branch': 'main',
           'link_hosts': hosts, 'pages': [page]}
    sample = ('---\ntitle: Hosts\n---\n\n| Host | Nodes | Note |\n|---|:---:|---|\n'
              '| node.example.cz | node[1-4].example.cz | [guide](https://docs.metacentrum.cz/en/docs/welcome) |\n')
    tables = parse(sample, page, hosts)
    assert tables == [[['%%node.example.cz%%', '%%node[1-4].example.cz%%',
                        '[[https://docs.metacentrum.cz/en/docs/welcome|guide]]']]], tables
    assert cell('`scp -r a:~/x .` or `b`', hosts) == "''%%scp -r a:~/x .%%''%% or %%''%%b%%''"
    assert cell('a `**x**` b', hosts) == "%%a %%''%%**x**%%''%% b%%"
    cs, en = render(page, tables, 'cs', cfg, 'a' * 40), render(page, tables, 'en', cfg, 'a' * 40)
    assert '^ Server ^ Uzly ^ Poznámka ^' in cs and 'CC BY 4.0' in cs and 'CC BY 4.0' in en
    assert f"/blob/{'a' * 40}/include/hosts.md" in en and '=====' not in en.split('\n', 1)[1]
    assert all(not line.endswith((' ', '\t')) for line in (cs + en).splitlines()) and en.endswith('\n')
    two = dict(page, tables=[dict(spec, title={'en': 'A', 'cs': 'A'}), dict(spec, title={'en': 'B', 'cs': 'B'})])
    rendered = render(two, parse(sample + '\nText\n\n' + sample.split('---\n\n')[1], two, hosts), 'en', cfg, 'a' * 40)
    assert '===== A =====' in rendered and '===== B =====' in rendered
    row = sample.splitlines()[-1]
    bad_inputs = {
        'unknown header': sample.replace('| Nodes |', '| Node list |'),
        'extra column': sample.replace('| Note |', '| Note | Owner |'),
        'glued rows': sample.replace(row, row + row.lstrip('|')),
        'repeated first column': sample + row + '\n',
        'second table': sample + '\n' + sample.split('---\n\n')[1],
        'foreign link': sample.replace('https://docs.metacentrum.cz', 'https://example.com'),
        'script link': sample.replace('https://docs.metacentrum.cz/en/docs/welcome', 'javascript:alert(1)'),
        'half link': sample.replace('(https://docs.metacentrum.cz/en/docs/welcome)', '(https://docs. metacentrum.cz)'),
        'literal marker': sample.replace('node[1-4]', '%%node'),
        'table syntax': sample.replace('node[1-4]', 'node ^ 4'),
        'unclosed code': sample.replace('node[1-4].example.cz', '`node1'),
        'code with marker': sample.replace('node[1-4].example.cz', '`a%%b`'),
        'bold': sample.replace('node[1-4].example.cz', '**node1**'),
        'html': sample.replace('node[1-4].example.cz', '<b>node1</b>'),
        'bad first column': sample.replace('| node.example.cz', '| node example'),
    }
    for name, text in bad_inputs.items():
        try:
            parse(text, page, hosts)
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
    with tempfile.TemporaryDirectory() as tmp:
        # The newest commit touches neither file: it must not reach the pages. One file is broken.
        clone, root = Path(tmp) / 'upstream', Path(tmp) / 'content'
        source = clone / page['source_path']
        source.parent.mkdir(parents=True)
        root.mkdir()
        broken = dict(page, source_path='include/broken.md', outputs={'cs': 'b-cs.txt', 'en': 'b-en.txt'})
        cfg2 = dict(cfg, pages=[page, broken])

        def commit(path, text):
            path.write_text(text, encoding='utf-8')
            git('-C', str(clone), 'add', '.')
            git('-C', str(clone), '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
                'commit', '--quiet', '-m', path.name)
            return git('-C', str(clone), 'rev-parse', 'HEAD').strip()

        git('init', '--quiet', str(clone))
        commit(source, sample)
        changed = commit(source, sample.replace('node[1-4]', 'node[1-8]'))
        commit(clone / 'include' / 'broken.md', sample.replace('| Nodes |', '| Node list |'))
        commit(clone / 'README.md', 'unrelated change\n')
        lines, refused = generate(clone, cfg2, root)
        assert refused and lines[0] == f'hosts.md: 1 rows from {changed[:7]}; updated cs.txt, en.txt', lines
        assert lines[1].startswith('broken.md: refused') and not (root / 'b-en.txt').exists(), lines
        assert 'node[1-8]' in (root / 'en.txt').read_text() and changed in (root / 'en.txt').read_text()
        assert generate_page(clone, cfg2, page, root) == (changed, 1, []), 'unchanged file rewrote the pages'
        (root / 'en.txt').write_text('edited by hand\n')
        assert generate_page(clone, cfg2, page, root)[2] == ['en.txt'], 'hand edit not replaced'
    print('reuse_tables self-test passed')


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--upstream', type=Path,
                        help='existing clone of CESNET/metacentrum-user-docs, used as it is (default: a fresh clone)')
    parser.add_argument('--config', type=Path, default=CONFIG)
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    try:
        cfg = load_config(args.config)
        if args.upstream is not None:
            lines, refused = generate(args.upstream, cfg)
        else:
            with tempfile.TemporaryDirectory(prefix='metacentrum-user-docs-') as tmp:
                clone_upstream(cfg, Path(tmp) / 'clone')
                lines, refused = generate(Path(tmp) / 'clone', cfg)
    except ValueError as error:
        print(f'reuse_tables: {error}; nothing was written', file=sys.stderr)
        return 1
    for line in lines:
        print(f'reuse_tables: {line}', file=sys.stderr if 'refused' in line else sys.stdout)
    return 1 if refused else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
