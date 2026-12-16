# MetaCentrum Wiki Content Repository

This repository stores the versioned DokuWiki pages and media of the MetaCentrum prototype for offline editing,
review, and controlled sync to the live wiki host. The wiki itself (DokuWiki, the `reskin` template and its plugins)
is the sibling `dokuwiki` repository; place both folders side by side, as described in its README.

## Scope

- tracked pages: `data/pages/**`
- tracked media: `data/media/**`
- excluded demo/default content: `data/pages/wiki/**`, `data/pages/playground/**`, `data/media/wiki/**`

## Requirements

- PHP 8.0 or newer for `scripts/git_pr_check.php` and `scripts/git_hardware_sync.php` (CI uses PHP 8.2)
- Python 3.7 or newer, standard library only, for `scripts/reuse_tables.py`
- Git; `reuse_tables.py` also needs network access unless `--upstream` is given

## Offline contributor workflow

```bash
git checkout -b feat/update-page
# edit files under data/pages/** and approved data/media/**
php scripts/git_pr_check.php --repo-root=. --mode=changed --include-untracked
git add -A
git commit -m "Update wiki content"
git push origin feat/update-page
```

`scripts/git_pr_check.php` (the required `validate-content-repo` check runs it with `--mode=all`) fails on paths outside
the allowlist, CRLF, trailing whitespace, a missing final newline, unbalanced `[[ ]]` or `{{ }}`, e-mail links written as
`[[mailto:x@y|text]]` (DokuWiki renders them as `mailto:mailto:x@y`; write `[[x@y|text]]` or `<x@y>`) and internal
links to a page missing from `data/pages`, and bold that DokuWiki 2026-07-14 shows as literal asterisks (a space just
inside `**`, an empty `****`, bold across a blank line). Link targets are resolved with DokuWiki's ID rules (relative links, `ns:` start
pages, anchors); links to DokuWiki's bundled `wiki:` and `playground:` pages are not checked. List lines that start with
`* ` or `- ` without the two leading spaces only produce a warning.

## Tests

```bash
php scripts/tests/git_pr_check.php        # content checker
python3 scripts/tests/test_reuse_tables.py  # table reuse, no network needed
```

The `validate-content-repo` job in `.github/workflows/pr-check.yml` runs both on every pull request.

## How content reaches the demo server

The server keeps a clone of `main` and updates it every 5 minutes with `deploy/content-pull.sh` from the
`dokuwiki` repository. The wiki cannot change that clone: pages and media change only
through pull requests to this repository, and nothing is pushed from the server.

## Selective one-way sync pilot (hardware)

`scripts/hardware_clusters.json` is a hand-written sample, not taken from any MetaCentrum or CESNET system;
its values were not checked against the real hardware. The pilot shows generation from a data file, not a sync
with a real source.

Regenerate pages:

```bash
php scripts/git_hardware_sync.php
```

Generated targets (kept outside `data/pages/`, so they are not public wiki pages;
the public hardware page is `resources:hardware:start`):

- `scripts/generated/hardware_git_sync.en.txt`
- `scripts/generated/hardware_git_sync.cs.txt`

The `Hardware Sync Check` workflow regenerates both files and fails if they differ from the committed copies.

## Reused upstream tables

`scripts/reuse_tables.py` turns tables from the include files of the MetaCentrum user documentation
(`content/docs/include/` in `CESNET/metacentrum-user-docs`, CC BY 4.0) into Czech and English DokuWiki pages.
`scripts/reuse_tables.json` lists, for each include file, the tables it must contain (exact header, Czech column
headings, pattern for the first column) and the two pages to write. A further table needs a new entry, not new code.

Each run takes, for every file, the newest commit of the upstream `main` branch that changed it and writes the file's
pages. The pages name that commit, so they change only when the table did; `git status` shows nothing otherwise. Run
it by hand, then publish any change through a pull request, where the changed rows can be reviewed.

```bash
python3 scripts/reuse_tables.py                 # temporary clone of the upstream repository
python3 scripts/reuse_tables.py --upstream DIR  # or an existing clone, used as it is
python3 scripts/tests/test_reuse_tables.py      # tests, no network needed
```

A file is refused, and its pages stay as they are, when its tables differ from the configuration, a row has another
number of cells, it contains Markdown the script does not convert (cells may hold plain text, links and inline code),
or it links outside `https://docs.metacentrum.cz`. Cell text is written as literal text (`%%...%%`), inline code as
monospace literal text. `decom-storages.md` is not configured: it is refused, because one line holds two records. Each page carries the CC BY 4.0 attribution: source file,
revision, authors, licence and the changes made. Do not edit the pages by hand: the next run replaces them.

| Include file | Pages (linked from the sidebar under Resources) |
| --- | --- |
| `frontends.md` | `cs:resources:frontends`, `en:resources:frontends` |
| `storages.md` (two tables) | `cs:resources:storages`, `en:resources:storages` |
| `storages-ssh.md` | `cs:resources:storages-ssh`, `en:resources:storages-ssh` |
| `gpu-clusters.md` | `cs:resources:gpu-clusters`, `en:resources:gpu-clusters` |

No CI check regenerates these pages: the script has no pinned upstream commit, so a CI run would compare a pull
request with whatever upstream looks like at that moment. Regenerate with `reuse_tables.py` and review the diff in the
pull request. Edit the configuration or the script, not the generated pages.

## Hardware catalogue

`data/media/hardware/catalog.json` holds the machine details (CPU, memory, storage, network, owner, picture) that
the template's hardware drawer (`lib/tpl/reskin/js/hardware-drawer.js` in `dokuwiki`) shows for each cluster.

## Change notes and provenance

Dated notes on content repairs and the origin of media and news texts are in [PROVENANCE.md](PROVENANCE.md).

## Licence

The scripts in `scripts/` are under the MIT licence (`scripts/LICENSE`). Page texts and media come from the
MetaCentrum and CESNET websites and documentation; their origin is recorded in [PROVENANCE.md](PROVENANCE.md) and on
the reused pages.
