#!/usr/bin/env php
<?php

if (PHP_SAPI !== 'cli') {
    http_response_code(404);
    exit;
}

$options = parseOptions($argv);

if (!empty($options['help'])) {
    printUsage();
    exit(0);
}

$repoRoot = realpath($options['repo-root'] ?? getcwd());
if ($repoRoot === false || !is_dir($repoRoot)) {
    fwrite(STDERR, "git PR check failed: invalid --repo-root\n");
    exit(1);
}

$mode = $options['mode'] ?? 'changed';
if (!in_array($mode, ['changed', 'all'], true)) {
    fwrite(STDERR, "git PR check failed: --mode must be 'changed' or 'all'\n");
    exit(1);
}

$includeUntracked = !empty($options['include-untracked']);
try {
    $files = $mode === 'all' ? listAllFiles($repoRoot) : getChangedFiles($repoRoot, $includeUntracked);
} catch (RuntimeException $error) {
    fwrite(STDERR, 'git PR check failed: ' . $error->getMessage() . "\n");
    exit(1);
}
if ($files === []) {
    exit(0);
}

$violations = [];
$warnings = [];

$allowedPrefixes = ['.github/', 'scripts/', 'data/pages/', 'data/media/'];

$allowedExact = ['.gitignore', 'README.md', 'PROVENANCE.md', 'CODEOWNERS'];

$deniedPrefixes = [
    'data/cache/',
    'data/index/',
    'data/locks/',
    'data/log/',
    'data/tmp/',
    'data/meta/',
    'data/media_meta/',
    'data/attic/',
    'data/media_attic/',
    'data/conf/'
];

foreach ($files as $path) {
    if (strpos($path, '.git/') === 0) {
        continue;
    }

    if (!isAllowedPath($path, $allowedPrefixes, $allowedExact)) {
        $violations[] = "path outside allowlist: {$path}";
        continue;
    }

    foreach ($deniedPrefixes as $prefix) {
        if (strpos($path, $prefix) === 0) {
            $violations[] = "path inside denylist: {$path}";
            continue 2;
        }
    }

    $absolutePath = $repoRoot . '/' . $path;
    if (is_link($absolutePath)) {
        $violations[] = "symbolic link: {$path}";
        continue;
    }
    if (!is_file($absolutePath)) {
        continue;
    }

    if (isTextPolicyTarget($path)) {
        $textViolations = checkTextPolicy($absolutePath, $path);
        foreach ($textViolations as $violation) {
            $violations[] = $violation;
        }
    }

    if (isWikiPage($path)) {
        $syntaxViolations = checkWikiSyntaxSanity($absolutePath, $path);
        foreach ($syntaxViolations as $violation) {
            $violations[] = $violation;
        }

        $markup = checkWikiMarkup($absolutePath, $path, $repoRoot . '/data/pages');
        foreach ($markup['violations'] as $violation) {
            $violations[] = $violation;
        }
        foreach ($markup['warnings'] as $warning) {
            $warnings[] = $warning;
        }
    }
}

if ($warnings !== []) {
    fwrite(STDERR, "git PR check warnings (these do not fail the check):\n");
    foreach ($warnings as $warning) {
        fwrite(STDERR, "  {$warning}\n");
    }
}

if ($violations !== []) {
    fwrite(STDERR, "git PR validation failed:\n");
    foreach ($violations as $violation) {
        fwrite(STDERR, "  {$violation}\n");
    }
    fwrite(STDERR, "FIX: Correct files above and rerun `php scripts/git_pr_check.php`.\n");
    exit(1);
}

exit(0);

function parseOptions($argv)
{
    $options = [];
    for ($i = 1; $i < count($argv); $i++) {
        $arg = $argv[$i];
        if (strpos($arg, '--') !== 0) {
            continue;
        }

        $kv = explode('=', substr($arg, 2), 2);
        $key = $kv[0];
        $value = count($kv) === 2 ? $kv[1] : true;
        $options[$key] = $value;
    }
    return $options;
}

function printUsage()
{
    $usage = <<<TXT
    Usage:
      php scripts/git_pr_check.php [--repo-root=/path] [--mode=changed|all] [--include-untracked]

    Checks the path allowlist/denylist and the text policy of every selected file.

    Wiki syntax checks (`data/pages/*.txt`):
      errors    unbalanced [[ ]] / {{ }}; [[mailto:...]] links; internal links to a page missing from `data/pages`;
                bold that DokuWiki 2026-07-14 "Mort" does not read: a space just inside `**`, an empty `****`,
                bold across a blank line
      warnings  list lines starting with "* " or "- " without the two leading spaces (exit status unchanged)

    TXT;

    fwrite(STDOUT, $usage);
}

function getChangedFiles($repoRoot, $includeUntracked = false)
{
    $commands = [['git', 'diff', '--name-only', '-z'], ['git', 'diff', '--name-only', '--cached', '-z']];
    if ($includeUntracked) {
        $commands[] = ['git', 'ls-files', '--others', '--exclude-standard', '-z'];
    }
    $all = [];
    foreach ($commands as $command) {
        $all = array_merge($all, runGitPaths($command, $repoRoot));
    }
    $all = array_values(array_unique($all));
    sort($all);
    return $all;
}

function listAllFiles($repoRoot)
{
    $files = [];
    $iterator = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($repoRoot, FilesystemIterator::SKIP_DOTS));

    foreach ($iterator as $fileInfo) {
        if (!$fileInfo->isFile() && !$fileInfo->isLink()) {
            continue;
        }

        $absolute = $fileInfo->getPathname();
        $relative = ltrim(str_replace($repoRoot, '', $absolute), '/');
        $files[] = $relative;
    }

    sort($files);
    return $files;
}

/**
 * NUL-delimited paths from one Git command (exact names, no C-quoting). A failing Git command is an error, never
 * an empty change set, so a wrong --repo-root or a broken repository cannot pass the check.
 */
function runGitPaths(array $command, string $cwd): array
{
    $descriptors = [
        0 => ['pipe', 'r'],
        1 => ['pipe', 'w'],
        2 => ['pipe', 'w']
    ];

    $process = proc_open($command, $descriptors, $pipes, $cwd);
    if (!is_resource($process)) {
        throw new RuntimeException('Unable to inspect Git changes.');
    }

    fclose($pipes[0]);
    $stdout = stream_get_contents($pipes[1]);
    $stderr = stream_get_contents($pipes[2]);
    fclose($pipes[1]);
    fclose($pipes[2]);
    $exitCode = proc_close($process);
    if ($exitCode !== 0) {
        throw new RuntimeException(
            'Git change detection failed (' . implode(' ', $command) . '): ' . trim((string) $stderr)
        );
    }
    if ($stdout === false || $stderr === false) {
        throw new RuntimeException('Unable to read Git change detection output.');
    }
    // Do not trim: whitespace, quotes and newlines may be part of an exact path.
    return array_values(array_filter(explode("\0", $stdout), static fn ($path) => $path !== ''));
}

function isAllowedPath($path, $allowedPrefixes, $allowedExact)
{
    if (in_array($path, $allowedExact, true)) {
        return true;
    }

    foreach ($allowedPrefixes as $prefix) {
        if (strpos($path, $prefix) === 0) {
            return true;
        }
    }

    return false;
}

function isTextPolicyTarget($path)
{
    $ext = strtolower(pathinfo($path, PATHINFO_EXTENSION));
    return in_array($ext, ['txt', 'md', 'yml', 'yaml', 'json', 'ini', 'conf'], true);
}

function checkTextPolicy($absolutePath, $relativePath)
{
    $violations = [];
    $content = @file_get_contents($absolutePath);
    if ($content === false) {
        return $violations;
    }

    if (strpos($content, "\r") !== false) {
        $violations[] = "CRLF line endings found: {$relativePath}";
    }

    if (preg_match('/[ \t]+$/m', $content)) {
        $violations[] = "trailing whitespace found: {$relativePath}";
    }

    if ($content !== '' && !str_ends_with($content, "\n")) {
        $violations[] = "missing trailing newline: {$relativePath}";
    }

    return $violations;
}

function isWikiPage($path)
{
    return strtolower(pathinfo($path, PATHINFO_EXTENSION)) === 'txt' && strpos($path, 'data/pages/') === 0;
}

function checkWikiSyntaxSanity($absolutePath, $relativePath)
{
    $violations = [];
    $text = @file_get_contents($absolutePath);
    if ($text === false) {
        return $violations;
    }

    $pairs = [['[[', ']]', 'link tokens'], ['{{', '}}', 'media/include tokens']];

    foreach ($pairs as $pair) {
        $open = substr_count($text, $pair[0]);
        $close = substr_count($text, $pair[1]);
        if ($open !== $close) {
            $violations[] = "unbalanced {$pair[2]}: {$relativePath} ({$pair[0]}={$open}, {$pair[1]}={$close})";
        }
    }

    return $violations;
}

/**
 * Checks that need DokuWiki's own reading of a page (rules ported from DokuWiki 2025-05-14b; the bold rule
 * from 2026-07-14 "Mort", inc/Parsing/ParserMode/Strong.php):
 * - error: bold that Mort shows as literal asterisks: `** text**`, `**text **`, `****`, or a closing `**`
 *   after a blank line (2025-05-14b paired any two `**` in order, so such pages looked right there);
 * - error: [[mailto:x@y|text]] (DokuWiki makes the whole target the address: href="mailto:mailto:x@y");
 * - error: an internal link to a page that is missing from data/pages;
 * - warning: a list line ("* " or "- ") without the two leading spaces, which DokuWiki shows as running text.
 * Text that DokuWiki does not read as links is skipped: <code>, <file>, <nowiki>, %%...%%, <html> and
 * <php> blocks, media tokens {{...}}, preformatted (indented) lines and headings.
 *
 * @return array{violations: list<string>, warnings: list<string>}
 */
function checkWikiMarkup($absolutePath, $relativePath, $pagesDir)
{
    $result = ['violations' => [], 'warnings' => []];
    $text = @file_get_contents($absolutePath);
    if ($text === false || $text === '') {
        return $result;
    }

    $pageId = wikiPageIdFromPath($relativePath);
    $scan = scanWikiMarkup($text);

    foreach ($scan['listLines'] as $line) {
        $result['warnings'][] = "list item without two leading spaces (shown as running text): {$relativePath}:{$line}";
    }

    foreach ($scan['boldIssues'] as [$line, $reason]) {
        $result['violations'][] =
            "bold markup shown as literal ** since DokuWiki 2026-07-14: {$relativePath}:{$line}: " .
            "{$reason}; write **text** with no space just inside the asterisks";
    }

    foreach ($scan['links'] as $link) {
        $where = "{$relativePath}:{$link['line']}";
        [$kind, $target] = classifyWikiLink($link['inner']);

        if (preg_match('/^mailto:/i', $target)) {
            $result['violations'][] =
                "e-mail link written as [[mailto:...]]: {$where}: use [[x@y|text]] or <x@y> " .
                "(DokuWiki renders [[mailto:x@y]] as href=\"mailto:mailto:x@y\")";
            continue;
        }
        if ($kind !== 'internal') {
            continue;
        }

        $resolved = resolveWikiPageId($target, $pageId, $pagesDir);
        if ($resolved['exists']) {
            continue;
        }
        // DokuWiki's bundled wiki:/playground: pages are not tracked in the content repository.
        if (preg_match('/^(wiki|playground)(:|$)/', $resolved['id'])) {
            continue;
        }
        if (!$resolved['exact']) {
            $result['warnings'][] = "internal link not verified (non-ASCII page ID): {$where}: [[{$target}]]";
            continue;
        }
        $result['violations'][] =
            "internal link to a missing page: {$where}: [[{$target}]] resolves to " .
            ($resolved['id'] === '' ? '(empty ID)' : $resolved['id']);
    }

    return $result;
}

/**
 * Links as DokuWiki's lexer finds them (flags "msS": a link may span lines), unindented list lines and bold
 * markup that DokuWiki 2026-07-14 no longer reads as bold.
 *
 * @return array{links: list<array{inner: string, line: int}>, listLines: list<int>, boldIssues: list<array{0: int, 1: string}>}
 */
function scanWikiMarkup($text)
{
    $closers = [
        '<code' => '</code>',
        '<file' => '</file>',
        '<nowiki>' => '</nowiki>',
        '%%' => '%%',
        '<html>' => '</html>',
        '<HTML>' => '</HTML>',
        '<php>' => '</php>',
        '<PHP>' => '</PHP>'
    ];
    $tokens =
        '/\[\[.*?\]\](?!\])|\{\{(?:[^\}]|(?:\}[^\}]))+\}\}|<code\b|<file\b|<nowiki>|%%|<html>|<HTML>|<php>|<PHP>/s';

    $found = [];
    $skipped = [];
    $offset = 0;
    while (preg_match($tokens, $text, $match, PREG_OFFSET_CAPTURE, $offset)) {
        [$token, $start] = $match[0];
        $offset = $start + strlen($token);
        if (strncmp($token, '[[', 2) === 0) {
            $found[] = [substr($token, 2, -2), $start];
            continue;
        }
        if (strncmp($token, '{{', 2) === 0) {
            continue;
        }
        // Like DokuWiki, a block without its closing tag is plain text.
        $close = strpos($text, $closers[$token], $offset);
        if ($close === false) {
            continue;
        }
        $offset = $close + strlen($closers[$token]);
        $skipped[] = [$start, $offset];
    }

    $lines = explode("\n", $text);
    $lineStarts = [];
    $position = 0;
    foreach ($lines as $index => $line) {
        $lineStarts[$index] = $position;
        $position += strlen($line) + 1;
    }

    $links = [];
    foreach ($found as [$inner, $start]) {
        $index = substr_count($text, "\n", 0, $start);
        $line = $lines[$index];
        $column = $start - $lineStarts[$index];
        if (isPreformattedWikiLine($line)) {
            continue;
        }
        // A heading is plain text in DokuWiki; its pattern is not anchored to the line start.
        if (
            preg_match('/[ \t]*={2,}[^\n]+={2,}[ \t]*$/', $line, $heading, PREG_OFFSET_CAPTURE) &&
            $heading[0][1] <= $column
        ) {
            continue;
        }
        $links[] = ['inner' => $inner, 'line' => $index + 1];
    }

    $listLines = [];
    foreach ($lines as $index => $line) {
        if (!preg_match('/^[*-] /', $line)) {
            continue;
        }
        foreach ($skipped as [$from, $to]) {
            if ($lineStarts[$index] >= $from && $lineStarts[$index] < $to) {
                continue 2;
            }
        }
        $listLines[] = $index + 1;
    }

    return [
        'links' => $links,
        'listLines' => $listLines,
        'boldIssues' => scanBoldMarkup($text, $skipped, $lines, $lineStarts)
    ];
}

/**
 * Pairs `**` in order, as DokuWiki 2025-05-14b did, and reports the pairs that 2026-07-14 "Mort" rejects: its
 * opener must be followed and its closer preceded by a non-space character, the pair must not be empty, and it
 * must close within the paragraph. Blocks DokuWiki does not parse, media tokens and preformatted lines are skipped.
 *
 * @return list<array{0: int, 1: string}> line of the opening `**` and the reason
 */
function scanBoldMarkup($text, $skipped, $lines, $lineStarts)
{
    $masked = $text;
    foreach ($skipped as [$from, $to]) {
        $masked = substr_replace($masked, str_repeat(' ', $to - $from), $from, $to - $from);
    }
    $masked = preg_replace_callback(
        '/\{\{(?:[^\}]|(?:\}[^\}]))+\}\}/s',
        static fn ($m) => str_repeat(' ', strlen($m[0])),
        $masked
    );
    foreach ($lines as $index => $line) {
        if (isPreformattedWikiLine($line)) {
            $masked = substr_replace($masked, str_repeat(' ', strlen($line)), $lineStarts[$index], strlen($line));
        }
    }

    $tokens = [];
    preg_match_all('/\*{2,}/', $masked, $runs, PREG_OFFSET_CAPTURE);
    foreach ($runs[0] as [$run, $position]) {
        if (strlen($run) % 2 === 1) {
            continue;
        } // `***` is Markdown-style emphasis, not handled here
        for ($i = 0; $i < strlen($run); $i += 2) {
            $tokens[] = $position + $i;
        }
    }

    $issues = [];
    for ($i = 0; $i + 1 < count($tokens); $i += 2) {
        [$open, $close] = [$tokens[$i], $tokens[$i + 1]];
        $line = substr_count($text, "\n", 0, $open) + 1;
        $inner = substr($masked, $open + 2, $close - $open - 2);
        if ($inner === '' || trim($inner) === '') {
            $issues[] = [$line, 'empty bold `****`'];
        } elseif (ctype_space($inner[0])) {
            $issues[] = [$line, 'space after the opening **'];
        } elseif (ctype_space($inner[strlen($inner) - 1])) {
            $issues[] = [$line, 'space before the closing **'];
        } elseif (preg_match('/\n[ \t]*\n/', $inner)) {
            $issues[] = [$line, 'bold continues after a blank line'];
        }
    }
    return $issues;
}

/** Two spaces or a tab start a preformatted line, unless a list marker follows them. */
function isPreformattedWikiLine($line)
{
    if (!preg_match('/^(  |\t)/', $line)) {
        return false;
    }
    return !preg_match('/^( {2,}|\t+)[*-]/', $line);
}

/**
 * Same order as Doku_Handler::internallink(): interwiki, Windows share, external, e-mail, local anchor, internal.
 *
 * @return array{0: string, 1: string} kind and trimmed target
 */
function classifyWikiLink($inner)
{
    $target = trim(explode('|', $inner, 2)[0]);
    $atext = '0-9a-zA-Z!#$%&\'*+/=?^_`{|}~-';
    $email = '[' . $atext . ']+(?:\.[' . $atext . ']+)*@(?i:[0-9a-z][0-9a-z-]*\.)+(?i:[a-z]{2,63})';

    if (preg_match('/^[a-zA-Z0-9\.]+>/u', $target)) {
        return ['interwiki', $target];
    }
    if (preg_match('/^\\\\\\\\[^\\\\]+?\\\\/u', $target)) {
        return ['windowsshare', $target];
    }
    if (preg_match('#^([a-z0-9\-\.+]+?)://#i', $target)) {
        return ['external', $target];
    }
    if (preg_match('<' . $email . '>', $target)) {
        return ['email', $target];
    }
    if (preg_match('!^#.+!', $target)) {
        return ['local', $target];
    }
    return ['internal', $target];
}

/**
 * Doku_Renderer_xhtml::internallink() + PageResolver::resolveId() with the settings the wiki uses (DokuWiki
 * defaults): start=start, useslash=0, sepchar=_, deaccent=1, autoplural=0, fnencode=url.
 *
 * @return array{id: string, exists: bool, exact: bool} exact=false: non-ASCII ID, cleaned only approximately
 */
function resolveWikiPageId($target, $contextId, $pagesDir)
{
    $id = explode('?', $target, 2)[0];
    if ($id === '') {
        $id = $contextId;
    }
    if (strpos($id, '#') !== false) {
        $id = explode('#', $id, 2)[0];
    }

    if ($id !== '') {
        $id = str_replace(';', ':', $id);
        $id = resolveWikiPrefix($id, $contextId);
        $id = resolveWikiRelatives($id);
        $id = resolveWikiStartPage($id, $pagesDir);
    } else {
        $id = $contextId;
    }

    $clean = cleanWikiId($id);
    return ['id' => $clean['id'], 'exists' => wikiPageExists($clean['id'], $pagesDir), 'exact' => $clean['exact']];
}

/** Resolver::resolvePrefix(): "~" and leading dots, and IDs without a colon relative to the current namespace. */
function resolveWikiPrefix($id, $contextId)
{
    if ($id === '') {
        return $id;
    }
    $contextNs = (string) wikiGetNs($contextId);

    if ($id[0] === '~') {
        $id = $contextId . ':' . substr($id, 1);
    }
    if ($id[0] === '.') {
        $id = preg_replace('/^((\.+:)*)(\.+)(?=[^:\.])/', '\1\3:', $id);
        $id = $contextNs . ':' . $id;
    }
    if ($contextId !== '' && strpos($id, ':') === false) {
        $id = $contextNs . ':' . $id;
    }
    return $id;
}

/** Resolver::resolveRelatives(): "." and ".." parts; a trailing colon is kept. */
function resolveWikiRelatives($id)
{
    $id = rtrim($id, '.');
    if ($id === '') {
        return '';
    }
    $trail = substr($id, -1) === ':' ? ':' : '';

    $result = [];
    foreach (explode(':', $id) as $part) {
        if ($part === '.' || $part === '') {
            continue;
        }
        if ($part === '..') {
            array_pop($result);
            continue;
        }
        $result[] = $part;
    }
    return implode(':', $result) . $trail;
}

/** PageResolver::resolveStartPage(): "ns:" is ns:start, else ns:ns, else the page ns, else ns:start. */
function resolveWikiStartPage($id, $pagesDir)
{
    if ($id === '' || substr($id, -1) !== ':') {
        return $id;
    }

    if (wikiPageExists($id . 'start', $pagesDir)) {
        return $id . 'start';
    }
    $nsName = wikiNoNs(cleanWikiId($id)['id']);
    if (wikiPageExists($id . $nsName, $pagesDir)) {
        return $id . $nsName;
    }
    if (wikiPageExists(substr($id, 0, -1), $pagesDir)) {
        return substr($id, 0, -1);
    }
    return $id . 'start';
}

/**
 * cleanID() for ASCII IDs. DokuWiki deaccents and strips non-ASCII characters with its own tables; for such IDs
 * this is an approximation (exact=false), so a missing target is reported as a warning, not an error.
 *
 * @return array{id: string, exact: bool}
 */
function cleanWikiId($raw)
{
    $id = trim((string) $raw);
    $exact = !preg_match('/[\x80-\xFF]/', $id);

    if ($exact) {
        $id = strtolower($id);
    } else {
        if (function_exists('mb_strtolower')) {
            $id = mb_strtolower($id, 'UTF-8');
        }
        if (class_exists('Normalizer')) {
            $decomposed = Normalizer::normalize($id, Normalizer::FORM_D);
            if (is_string($decomposed)) {
                $id = (string) preg_replace('/\p{Mn}+/u', '', $decomposed);
            }
        }
    }

    $id = strtr($id, ';/', ':_');
    // DokuWiki's special characters (ASCII part) and "*" become the separator.
    $id = preg_replace('/[*\x00-\x20!"#$%&\'()+,\/;<=>?@\[\\\\\]^`{|}~]/', '_', $id);
    if (!$exact) {
        $id = (string) preg_replace('/[^\p{L}\p{N}_.:\-]/u', '_', $id);
    }

    $id = preg_replace('#_+#', '_', $id);
    $id = preg_replace('#:+#', ':', $id);
    $id = trim($id, ':._-');
    $id = preg_replace('#:[:\._\-]+#', ':', $id);
    $id = preg_replace('#[:\._\-]+:#', ':', $id);

    return ['id' => $id, 'exact' => $exact];
}

/** page_exists() + wikiFN() for the current revision. */
function wikiPageExists($rawId, $pagesDir)
{
    $id = cleanWikiId(explode('#', $rawId, 2)[0])['id'];
    if ($id === '') {
        return false;
    }

    $file = str_replace(':', '/', $id);
    if (!preg_match('#^[a-zA-Z0-9/_\-\.%]+$#', $file)) {
        $file = str_replace('%2F', '/', urlencode($file));
    }
    return file_exists($pagesDir . '/' . $file . '.txt');
}

/** data/pages/en/about/start.txt -> en:about:start (file names are URL-encoded, fnencode=url). */
function wikiPageIdFromPath($relativePath)
{
    $path = preg_replace('#^data/pages/#', '', $relativePath);
    $path = preg_replace('/\.txt$/i', '', $path);
    return implode(':', array_map('urldecode', explode('/', $path)));
}

function wikiGetNs($id)
{
    $position = strrpos((string) $id, ':');
    return $position === false ? false : substr((string) $id, 0, $position);
}

function wikiNoNs($id)
{
    $position = strrpos($id, ':');
    return $position === false ? $id : substr($id, $position + 1);
}
