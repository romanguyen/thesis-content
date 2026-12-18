#!/usr/bin/env python3
"""Tests for scripts/reuse_tables.py; no network needed. Run: python3 scripts/tests/test_reuse_tables.py"""

import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from reuse_tables import cell, generate, git, parse, render  # noqa: E402


def main():
    hosts = ["docs.metacentrum.cz"]
    spec = {
        "header": ["Host", "Nodes", "Note"],
        "headings_cs": ["Server", "Uzly", "Poznámka"],
        "key": r"[A-Za-z0-9.-]+\.[a-z]{2,}",
    }
    page = {
        "source_path": "include/hosts.md",
        "title": {"en": "Hosts", "cs": "Servery"},
        "outputs": {"cs": "cs.txt", "en": "en.txt"},
        "tables": [spec],
    }
    cfg = {
        "upstream_repo": "https://github.com/CESNET/metacentrum-user-docs",
        "upstream_branch": "main",
        "link_hosts": hosts,
        "pages": [page],
    }
    sample = (
        "---\ntitle: Hosts\n---\n\n| Host | Nodes | Note |\n|---|:---:|---|\n"
        "| node.example.cz | node[1-4].example.cz | [guide](https://docs.metacentrum.cz/en/docs/welcome) |\n"
    )
    tables = parse(sample, page, hosts)
    assert tables == [
        [["%%node.example.cz%%", "%%node[1-4].example.cz%%", "[[https://docs.metacentrum.cz/en/docs/welcome|guide]]"]]
    ], tables
    assert cell("`scp -r a:~/x .` or `b`", hosts) == "''%%scp -r a:~/x .%%''%% or %%''%%b%%''"
    assert cell("a `**x**` b", hosts) == "%%a %%''%%**x**%%''%% b%%"
    cs, en = render(page, tables, "cs", cfg, "a" * 40), render(page, tables, "en", cfg, "a" * 40)
    assert "^ Server ^ Uzly ^ Poznámka ^" in cs and "CC BY 4.0" in cs and "CC BY 4.0" in en
    assert f"/blob/{'a' * 40}/include/hosts.md" in en and "=====" not in en.split("\n", 1)[1]
    assert all(not line.endswith((" ", "\t")) for line in (cs + en).splitlines()) and en.endswith("\n")
    two = dict(page, tables=[dict(spec, title={"en": "A", "cs": "A"}), dict(spec, title={"en": "B", "cs": "B"})])
    rendered = render(two, parse(sample + "\nText\n\n" + sample.split("---\n\n")[1], two, hosts), "en", cfg, "a" * 40)
    assert "===== A =====" in rendered and "===== B =====" in rendered
    row = sample.splitlines()[-1]
    bad_inputs = {
        "unknown header": sample.replace("| Nodes |", "| Node list |"),
        "extra column": sample.replace("| Note |", "| Note | Owner |"),
        "glued rows": sample.replace(row, row + row.lstrip("|")),
        "repeated first column": sample + row + "\n",
        "second table": sample + "\n" + sample.split("---\n\n")[1],
        "foreign link": sample.replace("https://docs.metacentrum.cz", "https://example.com"),
        "script link": sample.replace("https://docs.metacentrum.cz/en/docs/welcome", "javascript:alert(1)"),
        "half link": sample.replace("(https://docs.metacentrum.cz/en/docs/welcome)", "(https://docs. metacentrum.cz)"),
        "literal marker": sample.replace("node[1-4]", "%%node"),
        "table syntax": sample.replace("node[1-4]", "node ^ 4"),
        "unclosed code": sample.replace("node[1-4].example.cz", "`node1"),
        "code with marker": sample.replace("node[1-4].example.cz", "`a%%b`"),
        "bold": sample.replace("node[1-4].example.cz", "**node1**"),
        "html": sample.replace("node[1-4].example.cz", "<b>node1</b>"),
        "bad first column": sample.replace("| node.example.cz", "| node example"),
    }
    for name, text in bad_inputs.items():
        try:
            parse(text, page, hosts)
        except ValueError:
            continue
        raise AssertionError(f"accepted input with {name}")
    with tempfile.TemporaryDirectory() as tmp:
        # The newest commit touches neither file: it must not reach the pages. One file is broken.
        clone, root = Path(tmp) / "upstream", Path(tmp) / "content"
        source = clone / page["source_path"]
        source.parent.mkdir(parents=True)
        root.mkdir()
        broken = dict(page, source_path="include/broken.md", outputs={"cs": "b-cs.txt", "en": "b-en.txt"})
        cfg2 = dict(cfg, pages=[page, broken])

        def commit(path, text):
            path.write_text(text, encoding="utf-8")
            git("-C", str(clone), "add", ".")
            git(
                "-C",
                str(clone),
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "--quiet",
                "-m",
                path.name,
            )
            return git("-C", str(clone), "rev-parse", "HEAD").strip()

        git("init", "--quiet", str(clone))
        commit(source, sample)
        changed = commit(source, sample.replace("node[1-4]", "node[1-8]"))
        commit(clone / "include" / "broken.md", sample.replace("| Nodes |", "| Node list |"))
        commit(clone / "README.md", "unrelated change\n")
        lines, refused = generate(clone, cfg2, root)
        assert refused and lines[0] == f"hosts.md: 1 rows from {changed[:7]}", lines
        assert lines[1].startswith("broken.md: refused") and not (root / "b-en.txt").exists(), lines
        assert "node[1-8]" in (root / "en.txt").read_text() and changed in (root / "en.txt").read_text()
        page_text = (root / "en.txt").read_text()
        generate(clone, cfg2, root)
        assert (root / "en.txt").read_text() == page_text, "a second run changed the page"
        (root / "en.txt").write_text("edited by hand\n")
        generate(clone, cfg2, root)
        assert (root / "en.txt").read_text() == page_text, "hand edit not replaced"
        # A configuration without the Czech title is refused before either page of the pair is touched.
        cs_text = (root / "cs.txt").read_text()
        lines, refused = generate(clone, dict(cfg, pages=[dict(page, title={"en": "Hosts"})]), root)
        assert refused and "missing configuration entry 'cs'" in lines[0], lines
        assert (root / "cs.txt").read_text() == cs_text and (root / "en.txt").read_text() == page_text
    print("reuse_tables tests passed")


if __name__ == "__main__":
    main()
