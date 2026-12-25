"""Lists Cinch source that has either form Stage 3 reads wrongly. Reads git only; reports too much, by design.
  A (friction 118): a `let X` inside the value of another binding, where X is used again after that value, whatever it then means.
  B: `case X of` with an arm whose pattern binds X, or a pattern `let` or `<-` that binds X out of X itself.
Types are not read, so A also lists values whose type does not name X, which are read rightly.
usage: python3 shadow_search.py REPO [REF...]   (no REF: every branch, each file version once)"""
import re, subprocess, sys

def git(repo, *a):
    return subprocess.run(['git', '-C', repo, *a], capture_output=True, check=True).stdout.decode(errors='replace')

TOK = re.compile(r'"(?:\\.|[^"\\])*"|--[^\n]*|\n[ ]*|[A-Za-z_][\w\'-]*(?:/[A-Za-z][\w\'-]*)*|->|<-|=>|==|[<>]=|[=\\(),\[\]{};|:]|[^\s\w]+|\d[\w.]*')
VAR = re.compile(r"[a-z_][\w'-]*$")
KEY = {'let', 'in', 'case', 'of', 'if', 'then', 'else', 'do', 'where', 'forall', 'by', 'proof', 'import', 'with'}
isvar = lambda t: bool(VAR.match(t)) and t not in KEY and t != '_'

def tokens(text):
    out, line, col = [], 1, 0
    for m in TOK.finditer(text):
        t = m.group(0)
        if t[0] == '\n': line += 1; col = len(t) - 1; first = True; out.append(('\n', line, col)); continue
        if t.startswith('--'): continue
        out.append((t, line, col))
    return out

def definitions(toks):
    cur = []
    for t in toks:
        if t[0] == '\n' and t[2] == 0:
            if cur: yield cur
            cur = []
        else: cur.append(t)
    if cur: yield cur

def binders(d):
    """(name, index, kind) for every binder the definition's text shows."""
    w = [t[0] for t in d]; out = []
    if '=' in w and ':' not in w[:2]:
        out += [(x, i, 'parameter') for i, x in enumerate(w[:w.index('=')]) if i and isvar(x)]
    for i, x in enumerate(w):
        if x == '\\':
            j = i + 1
            while j < len(w) and w[j] != '->':
                if isvar(w[j]): out.append((w[j], j, 'lambda'))
                j += 1
        elif x == '=' and i:
            j = i - 1
            while j >= 0 and w[j] not in ('let', '\n', 'where', ';', 'in', 'then', 'else', 'do', '='): j -= 1
            if j >= 0 and w[j] in ('let', '\n', 'where', ';'):
                names = [(w[k], k) for k in range(j + 1, i) if isvar(w[k])]
                if names and (w[j + 1] == '(' or len(names) == 1 or VAR.match(w[j + 1])):
                    out += [(n, k, 'let') for n, k in (names if w[j + 1] == '(' else names[:1])]
        elif x in ('->', '<-') and i:
            j = i - 1
            while j >= 0 and w[j] not in ('\n', 'of', ';', '{', 'do', '\\', '|', '->', '='): j -= 1
            if j >= 0 and w[j] != '\\': out += [(w[k], k, 'arm' if x == '->' else 'step') for k in range(j + 1, i) if isvar(w[k])]
    return out

def nested(d):
    """Indices of `let` binders that stand inside the value of another `let`, `where` or `<-`."""
    w = [t[0] for t in d]; open_, inside, step = [], set(), None
    col = 0
    for i, x in enumerate(w):
        if x == '\n':
            col = d[i][2]
            if step is not None and col <= step: step = None
        elif x == '<-': step = col
        elif x == 'where': open_.append('where')
        elif x == 'let':
            if open_ or step is not None: inside.add(i)
            open_.append('let')
        elif x == 'in' and 'let' in open_:
            while open_.pop() != 'let': pass
    return inside

def extent(d, w, i):
    """The index just past the expression a `let` at `i` begins: its closing bracket, else the end of its lines."""
    depth, col = 0, next((d[q][2] for q in range(i, -1, -1) if w[q] == '\n'), 0)
    for q in range(i, len(w)):
        if w[q] in ('(', '[', '{'): depth += 1
        elif w[q] in (')', ']', '}'):
            depth -= 1
            if depth < 0: return q
        elif w[q] == '\n' and depth == 0 and d[q][2] < col: return q
    return len(w)

def form_a(d):
    w = [t[0] for t in d]; lets = nested(d)
    for n, k, kind in binders(d):
        if kind != 'let': continue
        j = k
        while j >= 0 and w[j] != 'let': j -= 1
        if j not in lets: continue
        end = extent(d, w, j)
        before = range(w.index('='), j) if 'where' in w[:j] and '=' in w[:j] else ()
        for q in (*before, *range(end, len(w))):
            if w[q] == n: yield d[k][1], n; break

def form_b(d):
    w = [t[0] for t in d]
    for i, x in enumerate(w):
        if x == 'case':
            j = i + 1
            while j < len(w) and w[j] == '(': j += 1
            k = j + 1
            while k < len(w) and w[k] == ')': k += 1
            if j < len(w) and isvar(w[j]) and k < len(w) and w[k] == 'of':
                line = next((d[q][2] for q in range(i, -1, -1) if w[q] == '\n'), 0); arm, q = [], k + 1
                while q < len(w):
                    if w[q] == '\n':
                        if d[q][2] <= line and q > k + 1 and d[q][2] < line + 1: break
                        arm = []
                    elif w[q] in (';', '{', 'of', 'case', '='): arm = []
                    elif w[q] == '->':
                        if w[j] in arm and not ('|' in arm and w[j] not in arm[:arm.index('|')]): yield d[q][1], w[j]
                        arm = []
                    else: arm.append(w[q])
                    q += 1
        if x in ('=', '<-') and i + 1 < len(w) and isvar(w[i + 1]) and i + 2 <= len(w) and (i + 2 == len(w) or w[i + 2] in ('\n', 'in', ')')):
            j = i - 1
            while j >= 0 and w[j] not in ('let', '\n', 'do', ';'): j -= 1
            if j >= 0 and (x == '<-' or w[j] == 'let') and w[i + 1] in w[j + 1:i] and i - j > 2: yield d[i][1], w[i + 1]

def main():
    repo, refs = sys.argv[1], sys.argv[2:]
    refs = refs or [r for r in git(repo, 'for-each-ref', '--format=%(refname)', 'refs/heads', 'refs/remotes').split() if not r.endswith('/HEAD')]
    where = {}
    for r in refs:
        for l in git(repo, 'ls-tree', '-r', r).splitlines():
            meta, path = l.split('\t', 1)
            if path.endswith('.cinch'): where.setdefault((meta.split()[2], path), []).append(r)
    found = {}
    for (blob, path), rs in where.items():
        text = git(repo, 'cat-file', 'blob', blob)
        lines = text.split('\n')
        for d in definitions(tokens('\n' + text)):
            for form, f in (('A', form_a), ('B', form_b)):
                for line, name in f(d):
                    src = lines[line - 2].strip() if 0 <= line - 2 < len(lines) else ''
                    found.setdefault((form, path, name, src), (line - 1, rs))
    print(f'{repo}: {len(refs)} refs, {len(where)} file versions, {len(found)} found')
    for (form, path, name, src), (line, rs) in sorted(found.items()):
        print(f'  {form} {path}:{line} [{name}] {src[:150]}   ({rs[0].split("/", 2)[-1]}{f" and {len(rs) - 1} more" if len(rs) > 1 else ""})')
main()
