#!/usr/bin/env php
<?php

/** PR checker regressions; every fixture repository is disposable and private to this run. */

if (PHP_SAPI !== 'cli') {
    http_response_code(404);
    exit;
}

$root = dirname(__DIR__, 2);
$sandbox = sys_get_temp_dir() . '/content-pr-check-' . bin2hex(random_bytes(8));
mkdir($sandbox, 0700);
$checks = 0;
$failures = [];
$environment = getenv();
foreach (array_keys($environment) as $key) {
    if (str_starts_with($key, 'GIT_')) {
        unset($environment[$key]);
    }
}
$environment += [
    'GIT_CONFIG_GLOBAL' => '/dev/null',
    'GIT_CONFIG_SYSTEM' => '/dev/null',
    'GIT_CONFIG_NOSYSTEM' => '1',
    'GIT_TERMINAL_PROMPT' => '0',
    'GIT_CEILING_DIRECTORIES' => $sandbox
];

function pr_check(bool $condition, string $label): void
{
    global $checks, $failures;
    $checks++;
    if (!$condition) {
        $failures[] = $label;
        fwrite(STDERR, "FAIL: {$label}\n");
    }
}

function pr_command(array $args, string $cwd, array $overrides = []): array
{
    global $environment;
    $process = proc_open(
        $args,
        [0 => ['pipe', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']],
        $pipes,
        $cwd,
        array_merge($environment, $overrides)
    );
    if (!is_resource($process)) {
        throw new RuntimeException('Unable to start PR checker fixture command.');
    }
    fclose($pipes[0]);
    $stdout = stream_get_contents($pipes[1]);
    $stderr = stream_get_contents($pipes[2]);
    fclose($pipes[1]);
    fclose($pipes[2]);
    return [proc_close($process), $stdout . $stderr];
}

function pr_require_command(array $args, string $cwd): void
{
    [$code, $output] = pr_command($args, $cwd);
    if ($code !== 0) {
        throw new RuntimeException('PR fixture setup failed: ' . $output);
    }
}

function pr_file(string $path, string $contents): void
{
    if (!is_dir(dirname($path))) {
        mkdir(dirname($path), 0700, true);
    }
    file_put_contents($path, $contents);
}

function pr_run(string $repository, array $args = [], array $overrides = []): array
{
    global $sandbox;
    return pr_command(
        [PHP_BINARY, $sandbox . '/toolkit/scripts/git_pr_check.php', '--repo-root=' . $repository, ...$args],
        $sandbox,
        $overrides
    );
}

function pr_commit(string $repository): void
{
    pr_require_command(['git', 'add', '--all'], $repository);
    pr_require_command(
        [
            'git',
            '-c',
            'user.name=PR Fixture',
            '-c',
            'user.email=fixture@example.invalid',
            '-c',
            'core.hooksPath=/dev/null',
            'commit',
            '--quiet',
            '-m',
            'fixture'
        ],
        $repository
    );
}

/** Writes data/pages/<page>.txt in a filesystem-only content tree (all mode needs no Git). */
function pr_page(string $tree, string $page, string $contents): string
{
    $path = 'data/pages/' . $page . '.txt';
    pr_file($tree . '/' . $path, $contents);
    return $path;
}

try {
    mkdir($sandbox . '/toolkit/scripts', 0700, true);
    if (!copy($root . '/scripts/git_pr_check.php', $sandbox . '/toolkit/scripts/git_pr_check.php')) {
        throw new RuntimeException('Unable to copy checker fixture.');
    }

    // File selection, text policy, bracket balance and CLI options.
    $repository = $sandbox . '/repository';
    mkdir($repository, 0700);
    pr_require_command(['git', 'init', '--quiet'], $repository);
    pr_page($repository, 'en/start', "====== Fixture ======\nValid text\n");
    pr_commit($repository);
    pr_check(pr_run($repository)[0] === 0, 'Empty change set passes');
    pr_check(pr_run($sandbox . '/missing')[0] !== 0, 'Missing --repo-root fails');
    pr_check(pr_run($sandbox . '/missing', ['--help'])[0] === 0, 'Help does not require an existing repository');
    pr_page($repository, 'en/start', "Invalid text  \n");
    [$code, $output] = pr_run($repository);
    pr_check(
        $code !== 0 && str_contains($output, 'trailing whitespace found: data/pages/en/start.txt'),
        'Changed mode still checks trailing whitespace'
    );
    pr_page($repository, 'en/start', "[[Unclosed link\n");
    pr_check(str_contains(pr_run($repository)[1], 'unbalanced link tokens'), 'Bracket balance check remains active');
    pr_page($repository, 'en/start', "====== Fixture ======\nValid text\n");
    pr_page($repository, 'en/new', "[[mailto:new@example.org|New]]\n");
    pr_check(pr_run($repository)[0] === 0, 'Untracked pages remain opt-in');
    pr_check(pr_run($repository, ['--include-untracked'])[0] !== 0, 'Opted-in untracked page is checked');
    unlink($repository . '/data/pages/en/new.txt');
    pr_file($repository . '/PROVENANCE.md', "# Notes\n");
    pr_file($repository . '/NOTES.md', "# Notes\n");
    [$code, $output] = pr_run($repository, ['--include-untracked']);
    pr_check(
        $code !== 0 &&
            str_contains($output, 'path outside allowlist: NOTES.md') &&
            !str_contains($output, 'PROVENANCE.md'),
        'Root allowlist: PROVENANCE.md passes, other root files do not'
    );
    unlink($repository . '/PROVENANCE.md');
    unlink($repository . '/NOTES.md');

    // Git selection fails closed and reads exact (NUL-delimited) names.
    $plain = $sandbox . '/not-a-repository';
    pr_page($plain, 'en/start', "Text  \n");
    [$code, $output] = pr_run($plain);
    pr_check(
        $code !== 0 && str_contains($output, 'Git change detection failed'),
        'Changed mode outside a Git repository fails instead of passing'
    );
    pr_page($repository, 'en/řádek', "Text\n");
    pr_commit($repository);
    pr_page($repository, 'en/řádek', "Text  \n");
    [$code, $output] = pr_run($repository);
    pr_check(
        $code !== 0 &&
            str_contains($output, 'trailing whitespace found: data/pages/en/řádek.txt') &&
            !str_contains($output, 'outside allowlist'),
        'A non-ASCII file name is checked under its real name: ' . trim($output)
    );
    pr_page($repository, 'en/řádek', "Text\n");
    pr_file($sandbox . '/fake-bin/git', "#!/bin/sh\nprintf 'data/pages/en/start.txt\\0'\nexit 23\n");
    chmod($sandbox . '/fake-bin/git', 0700);
    [$code, $output] = pr_run(
        $repository,
        [],
        ['PATH' => $sandbox . '/fake-bin' . PATH_SEPARATOR . ($environment['PATH'] ?? '')]
    );
    pr_check(
        $code !== 0 && str_contains($output, 'Git change detection failed'),
        'A Git command that fails after printing a path fails the check'
    );

    // Bold that DokuWiki 2026-07-14 "Mort" shows as literal asterisks: errors with file, line and reason.
    $bold = $sandbox . '/bold';
    $page = pr_page(
        $bold,
        'en/bold',
        implode("\n", [
            '** space after opening**',
            '**space before closing **',
            'empty **** bold',
            '**starts here',
            '',
            'and continues after a blank line**',
            ''
        ])
    );
    [$code, $output] = pr_run($bold, ['--mode=all']);
    pr_check($code !== 0, 'Mort bold errors fail the check');
    foreach (
        [
            [1, 'space after the opening **'],
            [2, 'space before the closing **'],
            [3, 'empty bold `****`'],
            [4, 'bold continues after a blank line']
        ] as [$line, $reason]
    ) {
        pr_check(
            str_contains(
                $output,
                "bold markup shown as literal ** since DokuWiki 2026-07-14: {$page}:{$line}: {$reason}"
            ),
            "Mort bold error reported: line {$line}, {$reason}"
        );
    }
    pr_check(
        substr_count($output, 'bold markup shown as literal') === 4,
        'Exactly the four bad bold pairs are reported'
    );
    pr_page(
        $bold,
        'en/bold',
        implode("\n", [
            '**a** and **b** on one line',
            '<code>** not bold **</code> %%** not bold **%% {{en:image.png|** caption **}}',
            '  preformatted ** line ** text',
            '***x*** stays Markdown-style emphasis',
            ''
        ])
    );
    [$code, $output] = pr_run($bold, ['--mode=all']);
    pr_check(
        !str_contains($output, 'bold markup shown as literal'),
        'Valid bold, code, %%, media, preformatted lines and *** are not reported: ' . trim($output)
    );
    // Pairs are formed in order across the page: one stray ** shifts every later pair (documented, not fixed).
    pr_page($bold, 'en/bold', "a stray ** here\n**ok** text\n");
    [$code, $output] = pr_run($bold, ['--mode=all']);
    pr_check(
        str_contains($output, "{$page}:1: space after the opening **"),
        'A stray ** pairs with the next opening ** (known limitation)'
    );

    // [[mailto:...]] is refused; [[x@y|text]] and <x@y> pass; text DokuWiki does not parse is ignored.
    $mail = $sandbox . '/mail';
    $page = pr_page(
        $mail,
        'en/contact',
        implode("\n", [
            'Write to [[mailto:support@example.org|support]].',
            'Or [[ MAILTO:info@example.org ]].',
            'Correct: [[support@example.org|support]], <info@example.org>, [[info@example.org]].',
            '<code>[[mailto:code@example.org]]</code> <nowiki>[[mailto:nowiki@example.org]]</nowiki> %%[[mailto:pct@example.org]]%%',
            '<file>',
            '[[mailto:file@example.org]]',
            '</file>',
            '  [[mailto:preformatted@example.org]]',
            ''
        ])
    );
    [$code, $output] = pr_run($mail, ['--mode=all']);
    pr_check($code !== 0, '[[mailto:]] fails the check');
    pr_check(
        str_contains($output, "e-mail link written as [[mailto:...]]: {$page}:1: use [[x@y|text]] or <x@y>"),
        'Mailto error names file, line and the replacement syntax'
    );
    pr_check(str_contains($output, "{$page}:2:"), 'Mailto check is case-insensitive and ignores spaces');
    pr_check(
        substr_count($output, 'e-mail link written as') === 2,
        'E-mail syntax, code, nowiki, %%, file and preformatted text are not refused'
    );
    pr_page($mail, 'en/contact', "Write to [[support@example.org|support]] or <info@example.org>.\n");
    pr_check(pr_run($mail, ['--mode=all'])[0] === 0, 'Corrected e-mail links pass');

    // List lines without the two leading spaces: warnings only.
    $lists = $sandbox . '/lists';
    $page = pr_page(
        $lists,
        'en/lists',
        implode("\n", [
            '====== Lists ======',
            '',
            '* bullet without indent',
            '- ordered without indent',
            '  * proper bullet',
            '    * proper nested bullet',
            '  - proper ordered',
            '**bold** text is not a list',
            '*not a list either',
            '<code>',
            '* inside code',
            '</code>',
            '| table | * cell |',
            ''
        ])
    );
    [$code, $output] = pr_run($lists, ['--mode=all']);
    pr_check($code === 0, 'List indentation is a warning, not a failure');
    pr_check(
        str_contains($output, "list item without two leading spaces (shown as running text): {$page}:3"),
        'Unindented "* " line is reported with file and line'
    );
    pr_check(str_contains($output, "{$page}:4"), 'Unindented "- " line is reported');
    pr_check(
        substr_count($output, 'list item without two leading spaces') === 2,
        'Indented items, bold text, code blocks and tables are not reported'
    );
    pr_check(!str_contains($output, 'validation failed'), 'Warnings alone do not print a failure');
    pr_page($lists, 'en/lists', "* bullet\n");
    pr_page($lists, 'en/broken', "Text  \n");
    [$code, $output] = pr_run($lists, ['--mode=all']);
    pr_check(
        $code !== 0 && str_contains($output, 'list item without') && str_contains($output, 'trailing whitespace found'),
        'Warnings are still printed when the check fails'
    );
    unlink($lists . '/data/pages/en/broken.txt');

    // Internal link targets, resolved with DokuWiki's rules.
    $links = $sandbox . '/links';
    foreach (
        [
            'start',
            'en/start',
            'en/target',
            'en/target_page',
            'en/dir/page',
            'en/dir/sibling',
            'en/dir/sub/start',
            'en/dir/page/child',
            'en/ns/start',
            'en/nsname/nsname',
            'en/nspage',
            'en/radek',
            'cs/start'
        ] as $existing
    ) {
        pr_page($links, $existing, "Existing page\n");
    }
    $valid = pr_page(
        $links,
        'en/dir/page',
        implode("\n", [
            '[[en:target]] [[:en:target]] [[EN:Target]] [[en:target#Some Section]] [[en:target?do=edit]] [[en:target#x|Label]]',
            '[[en:Target Page]] [[en;target_page]] [[ en:target_page |spaced]] [[en:target_page:]]',
            '[[sibling]] [[.:sibling]] [[.sibling]] [[..:target]] [[..:dir:sibling]] [[~child]] [[.sub:]] [[en:dir:sub:]]',
            '[[en:ns:]] [[en:nsname:]] [[en:nspage:]] [[cs:start]] [[:start]] [[en:]] [[]] [[#local]] [[?do=edit]]',
            '[[doku>wiki:missing]] [[https://example.org/missing]] [[ftp://example.org/missing]] [[\\\\server\\share]] [[nobody@example.org]]',
            '{{en:missing.png}} {{page>en:missing}} [[en:target|{{en:missing.png}}]] [[wiki:syntax]] [[playground:playground]]',
            '<code>[[en:missing-code]]</code> <nowiki>[[en:missing-nowiki]]</nowiki> %%[[en:missing-percent]]%% <html>[[en:missing-html]]</html>',
            '  [[en:missing-preformatted]]',
            '===== [[en:missing-heading]] =====',
            ''
        ])
    );
    [$code, $output] = pr_run($links, ['--mode=all']);
    pr_check(
        $code === 0 && $output === '',
        'Existing targets, relative/namespace/anchor forms and skipped link kinds pass: ' . trim($output)
    );
    // Accented IDs: DokuWiki deaccents (deaccent=1); the checker approximates this with intl's Normalizer.
    pr_page($links, 'en/accented', "[[en:řádek]] [[en:Řádek#čeština]]\n");
    [$code, $output] = pr_run($links, ['--mode=all']);
    pr_check(
        $code === 0 && (!class_exists('Normalizer') || $output === ''),
        'Accented link to an existing deaccented page passes: ' . trim($output)
    );
    unlink($links . '/data/pages/en/accented.txt');

    $broken = pr_page(
        $links,
        'en/dir/broken',
        implode("\n", [
            'Text [[en:missing]] and [[missing-relative|label]].',
            '[[..:missing-parent]] [[en:dir:sub:missing#anchor]]',
            '[[en:no-such-ns:]]',
            '[[en:target_page]] [[en:Missing Page?do=edit]]',
            '[[sub:]]',
            ''
        ])
    );
    [$code, $output] = pr_run($links, ['--mode=all']);
    pr_check($code !== 0, 'A missing internal target fails the check');
    foreach (
        [
            "{$broken}:1: [[en:missing]] resolves to en:missing",
            "{$broken}:1: [[missing-relative]] resolves to en:dir:missing-relative",
            "{$broken}:2: [[..:missing-parent]] resolves to en:missing-parent",
            "{$broken}:2: [[en:dir:sub:missing#anchor]] resolves to en:dir:sub:missing",
            "{$broken}:3: [[en:no-such-ns:]] resolves to en:no-such-ns:start",
            "{$broken}:4: [[en:Missing Page?do=edit]] resolves to en:missing_page",
            "{$broken}:5: [[sub:]] resolves to sub:start"
        ] as $expected
    ) {
        pr_check(
            str_contains($output, 'internal link to a missing page: ' . $expected),
            'Missing target reported: ' . $expected
        );
    }
    pr_check(
        substr_count($output, 'internal link to a missing page') === 7,
        'Only the seven missing targets are reported'
    );
    pr_check(!str_contains($output, $valid), 'The valid page stays clean when another page fails');
    unlink($links . '/' . $broken);

    // Non-ASCII IDs are cleaned only approximately: a missing one is a warning.
    pr_page($links, 'en/unicode', "[[en:žádná-stránka]]\n");
    [$code, $output] = pr_run($links, ['--mode=all']);
    pr_check(
        $code === 0 &&
            str_contains($output, 'internal link not verified (non-ASCII page ID): data/pages/en/unicode.txt:1'),
        'Missing non-ASCII target is a warning'
    );
    unlink($links . '/data/pages/en/unicode.txt');

    // DokuWiki's bundled wiki:/playground: pages are absent from the content repository only.
    pr_page($links, 'en/bundled', "[[wiki:syntax]]\n");
    pr_check(pr_run($links, ['--mode=all'])[0] === 0, 'Links to wiki: pages are not checked');
    unlink($links . '/data/pages/en/bundled.txt');

    // Changed mode checks the links of changed pages against the working tree.
    pr_require_command(['git', 'init', '--quiet'], $links);
    pr_commit($links);
    pr_require_command(['git', 'rm', '--quiet', '--', 'data/pages/en/target.txt'], $links);
    [$code, $output] = pr_run($links);
    pr_check($code === 0, 'Changed mode: deleting a page does not re-check unchanged pages');
    [$code, $output] = pr_run($links, ['--mode=all']);
    pr_check($code !== 0 && str_contains($output, 'resolves to en:target'), 'All mode: links to a deleted page fail');
    pr_page($links, 'en/dir/page', "[[en:target]]\n");
    [$code, $output] = pr_run($links);
    pr_check(
        $code !== 0 && str_contains($output, "{$valid}:1: [[en:target]] resolves to en:target"),
        'Changed mode: a changed page linking to a deleted page fails'
    );

    // Symbolic links: the server clone would follow them to files outside the content.
    $symlinks = $sandbox . '/symlinks';
    mkdir($symlinks, 0700);
    pr_require_command(['git', 'init', '--quiet'], $symlinks);
    pr_page($symlinks, 'en/start', "====== Fixture ======\nValid text\n");
    pr_commit($symlinks);
    symlink($sandbox . '/toolkit/scripts/git_pr_check.php', $symlinks . '/data/pages/en/leak.txt');
    [$code, $output] = pr_run($symlinks, ['--include-untracked']);
    pr_check(
        $code !== 0 && str_contains($output, 'symbolic link: data/pages/en/leak.txt'),
        'Changed mode: a symbolic link fails'
    );
    unlink($symlinks . '/data/pages/en/leak.txt');
    symlink($sandbox . '/toolkit', $symlinks . '/data/pages/en/dir');
    [$code, $output] = pr_run($symlinks, ['--mode=all']);
    pr_check(
        $code !== 0 && str_contains($output, 'symbolic link: data/pages/en/dir'),
        'All mode: a symbolic link to a directory fails'
    );

    if ($failures !== []) {
        fwrite(STDERR, 'PR checker regressions failed: ' . count($failures) . " of {$checks} assertions.\n");
    } else {
        fwrite(STDOUT, "PR checker regressions passed: {$checks} assertions in disposable repositories.\n");
    }
} finally {
    $files = new RecursiveIteratorIterator(
        new RecursiveDirectoryIterator($sandbox, FilesystemIterator::SKIP_DOTS),
        RecursiveIteratorIterator::CHILD_FIRST
    );
    foreach ($files as $file) {
        if ($file->isDir() && !$file->isLink()) {
            rmdir($file->getPathname());
        } else {
            unlink($file->getPathname());
        }
    }
    rmdir($sandbox);
}
exit($failures === [] ? 0 : 1);
