# How to get a loop's bounds and termination proved

For whoever writes a port's proofs. The examples are from cinch-compression's DEFLATE, whose claims
need no patch; friction numbers are cinch-patch-series' friction.md.

**An entry given as working names a build that passed.** Code that was only read goes under
"Reported by other ports", whoever wrote it. The records, all on plain upstream Cinch dd48b4847:

| Entries | Record |
| --- | --- |
| all but those below | cinch-compression, proofs/result.json |
| c4's twin programs, d3, d7, g1 to g5 | single test programs run on their own, 2026-12-24; no result file yet |
| b5, b6 | single test programs with their false versions, built and run on our build VM, 2026-12-24; no result file yet |
| c5, d8 | cinch-slh-dsa 035ad5c, proofs/result.json |
| the nested measure, c6, g6 | cinch-protobuf 1093bc8, proofs/result.json |

## Bounds: a load or store the checker accepts

- b1. **Test the position in the form the load's bound takes**, right where the load is:

  ```cinch
  let n = len-i64 b in
  if 0 <= i && 8 <= n && from-i64 i <= from-i64 n - 8 then load-le64-at b i else ...
  ```

  `i + 8 <= n` in wrapping I64 proves nothing on plain upstream (it could wrap). Subtract from
  the length instead, after testing that the length is at least the width.
- b2. **Let-bind a length or a record's field before testing it.** A test on `r.count` is not
  evidence about `r.count` later; a test on a local is (friction 19).
- b3. **Wrap the test in a small reader** (`byte-at`, `tab-get`, `word-at`) that returns 0 past the
  end. Every caller is then in bounds with no proof of its own, and the wrong position is caught
  once, by the format's own length check. LLVM usually folds the test into the access's.
- b4. **Never redeclare a byte intrinsic without its bound.** It compiles and proves nothing
  (friction 60).

- b5. **In a loop, find the limit once and pass it in.** The form in b1 finds the last valid
  position again at every access. Give the limit a type that names its buffer, find it before the
  loop, and test only the index inside:

  ```cinch
  last4: (b: Bytes) -> { lim: I64 | lim + 4 <= bytes/len-i64 b }
  last4 b =
    let n = bytes/len-i64 b in
    if 4 <= n then
        let lim-n = nat/from-i64 n - 4 in
        nat/to-i64 lim-n
      else -4

  #[inline(always)]
  load: (b: Bytes) -> (lim: { l: I64 | l + 4 <= bytes/len-i64 b }) -> I64 -> I64
  load b lim i = if 0 <= i && i <= lim then u32-to-i64 (bytes/load-le32-at b i) else 0

  #[inline(always)]
  store: (b: Bytes) -> (lim: { l: I64 | l + 4 <= bytes/len-i64 b }) -> I64 -> I64 -> Unit
  store b lim i v = if 0 <= i && i <= lim then bytes/store-le32-at b i (wrapping-i64-to-u32 v) else ()

  go: (src: Bytes) -> (dst: Bytes) -> (sl: { l: I64 | l + 4 <= bytes/len-i64 src }) -> (dl: { l: I64 | l + 4 <= bytes/len-i64 dst }) -> I64 -> I64 -> Nat -> I64
  go src dst sl dl i acc k =
    if k == 0 then acc
      else
        let v = load src sl i in
        let _ = store dst dl i v in
        go src dst sl dl (wrapping-add-i64 i 4) (wrapping-add-i64 acc v) (k - 1)

  run: Bytes -> Bytes -> I64 -> Nat -> I64
  run src dst i k =
    let sl = last4 src in
    let dl = last4 dst in
    go src dst sl dl i 0 k
  ```

  Bind each limit with `let` first, as `run` does. The index moves in wrapping I64
  and needs no fact, since each turn tests it; the limit is passed on unchanged.
- b6. **A buffer that grows needs its limit found again, and only then.** Where the buffer is full:

  ```cinch
  let bigger = doubled dst in
  let bl = last4 bigger in
  let _ = store bigger bl i i in
  go bigger bl (wrapping-add-i64 i 4) (k - 1)
  ```

  The type stops the usual mistake. Four false versions are refused at the changed line, each with
  "the source refinement does not flow to the target" and the bound it lacks: a limit off by one
  (`l + 3`), a limit taken from the other buffer, and the old limit kept after the growth, once for
  the store and once for the next turn.

### What a guard costs

Instructions of the whole program by callgrind, `--opt 2`, 2026-12-24, in millions; each program
makes 1,000,000 turns. Compare along a row's compiler, not between compilers.

| Guard | Compiler | One load, one store | Four loads, one store | Writes to a buffer that doubles |
| --- | --- | --- | --- | --- |
| limit passed in (b5, b6) | plain dd48b4847 | 33.4 | 59.4 | 26.9 |
| limit found at each access, through `Nat` | plain dd48b4847 | 111.3 | 261.4 | 63.9 |
| `from-i64 i <= from-i64 n - 4` at each access (b1) | plain dd48b4847 | 131.3 | | |
| limit passed in (b5, b6) | 078988572, series with 0013 | 33.3 | 59.4 | 26.9 |
| `i <= wrapping-sub-i64 n 4` at each access, needs 0013 | 078988572, series with 0013 | 35.3 | 62.4 | 25.9 |
| limit passed in (b5, b6) | dd48b4847 with 0011, 0074 | 33.3 | 59.4 | 26.9 |
| limit found at each access, through `Nat` | dd48b4847 with 0011, 0074 | 69.3 | 164.4 | 40.9 |
| `from-i64 i <= from-i64 n - 4` at each access (b1) | dd48b4847 with 0011, 0074 | 46.3 | | |

So a passed-in limit costs what the guard that needs 0013 costs, within 6% either way, and needs no
patch. That holds with five limits in one loop too. 0074 makes the guards through `Nat` cheaper, but
they still cost 39% more than a passed-in limit in b1's form, and about twice as much in the other.
The build with 0011 and 0074 is the one keyed d411d2552b5769e5; Cinch has neither yet, and 0011 reaches a
program only through our driver, `cinch-project`, never through `cinch build`. These are small loops. In a whole decoder:

- cinch-parquet's reader with the limit found at each access takes 2.1 times the instructions of its
  0013 guards on an uncompressed file (4,135M against 1,926M) and 1.6 times on a Snappy one, at
  078988572 with the series, which has no 0074. With 0074 (d411d2552b5769e5) the same guards take
  3,086M and 5,385M; that build has no 0013, so its 0013 guards are not counted.
- DEFLATE's b1 guards, against no guards, cost 47 to 54% with 0011 and 0012, and 9 to 12% with 0011
  and 0074, at 078988572 (cinch-compression 96ce574; dickens, xml and x-ray).

## Termination: choosing the measure

Write `#[decreases(m)]` with `m` an I64 or Nat expression over the parameters. `len-i64 x` is
allowed in it; other calls are an invalid measure, and so is a record's field (friction 19), so
pass the field as a parameter.

| Loop | Measure | What makes it go through |
| --- | --- | --- |
| Counts up to a stop | `stop - i` | step 1 under `i < stop` |
| Counts up by a variable step | `stop - i` | test `1 <= step`, and bound both step and stop (`<= 2147483648`), so the sum can't wrap (`fill`; friction 63) |
| Fills up to a need | `n - bc` | a precondition `n <= 56` bounds the sum (`need-from`) |
| Consumes input, amount unknown | `left`, passed as a parameter | test `0 <= left2 && left2 < left` before the call (`blocks`) |
| Writes output, always at least one byte | `len-i64 out - op` | the amount written is positive by type, see c1 (`codes`, the hot loop) |
| Grows a buffer and retries | `9223372036854775807 - on` | pass the length, refuse when the new one is not larger (`run-codes`) |
| Nests: messages, groups | `(depth, k)`, a pair | levels left first, then what is left at this level; a call one level down passes `depth - 1` and may start `k` afresh (Protocol Buffers) |
| Chases offsets | `fuel` | a budget from the size limit, each visit costs its bytes (FlatBuffers' verify) |

- c1. **When progress depends on data the checker can't read, state the range by a test on the
  result.** The length of a match comes out of a table by shifts and masks, which the checker does
  not follow (friction 66). So the function that decodes it ends in

  ```cinch
  match-len: ... -> { n: I64 | 3 <= n && n <= 258 }
  match-len e bb = let n = ... in if 3 <= n && n <= 258 then n else 3
  ```

  The test is always true, runs once per match, and gives the loop its progress. No
  refined table type was needed. The decoder runs at most 0.9% more instructions for all its
  termination work together (callgrind, three files); that figure says nothing about the cost of the
  bounds guards, which both versions had.
- c2. **Choose the measure that needs the fewest facts.** The first one tried for `codes`
  counted both input and output and needed facts about every code length. "Every pass writes
  output" needs one fact. Moving the refill inside the pass made that true.
- c3. **A step the checker calls inexact** (`wrapping-add-i64 at k`) usually lacks an upper bound on
  one side. Add it as a precondition the caller checks once, not as a test in the loop.

- c4. **A proved measure says nothing about what the loop calls.** `#[diverges]` does not spread to
  callers by default. Put `#![deny(undeclared-diverges)]` at the top of every module the claim
  names: a definition that reaches a marked one, across modules too, is then refused (reference
  chapter 09). Built on plain dd48b4847: a wrapper of the library's `find-byte-from` is refused
  with the line and builds without it. Nothing checks that a proved module keeps the line, so the
  claim's text says which modules carry it.
- c6. **Cap recursion depth with a precondition**, `(depth <= 100) => ...`: every call discharges it,
  and the first starts from a constant of type `{ d: Nat | d <= 100 }`. Its false programs take the
  depth from the input, and allow one level more (cinch-protobuf's protobuf/view.cinch).
- c5. **Counting a Nat down** needs no other fact: `#[decreases(left)]`, `if left == 0 then ... else
  ... (left - 1)`, with the rising index as a second parameter. SLH-DSA's 15 such
  loops, and its two recursions on a tree's height, build this way.
- c7. **No attribute proves a stack claim.** Stage 3 at `dd48b4847` accepts a false `#[stack("constant")]`,
  `#[recursion("tail")]`, `#[recursion("none")]` or `#![profile("jpl")]` without a message, and any name
  it does not know, so a misspelt attribute says nothing either. It does refuse a false `#[no-alloc]`.
  State a stack claim by c6, or as read from the source or tested on a long input, and say which.

## Facts across functions and modules

- d1. **A function's result can carry the fact**: `{ r: I64 | i <= r }`, and inside a result type,
  `Result E ({ b: Bytes | len-i64 b <= limit }, { e: I64 | at <= e })`. The caller gets it by
  matching `Ok (b, e)`. This crosses modules on plain dd48b4847 when it mentions only arguments and
  `len-i64` (three small importers built and ran, 2026-12-24). A function of your own in the
  fact stops at the module's edge (friction 15).
- d2. **Core proofs do not read a wrapping sum as exact on plain upstream; the termination checker
  does.** So the same step can pass as a measure and be refused as a result's range. Test the
  result (c1), or name patch 0013 as what the claim rests on.
- d3. **Name a computed argument before the call.** Where a function's result type mentions a
  parameter, passing an expression there stops the compiler with "a clause body is not scoped" at
  1:1: a compiler fault, not a refused proof (friction 110). `let room = limit - total in f x room`
  builds where `f x (limit - total)` does not. Calling such a function on its own result fails
  too, as "independent Core typing disagrees"; a second function with its own names does not.
- d7. **A bound in a result does not fall away by itself inside another type.** A function that
  returns `Result E { b: Bytes | ... }` does not pass where `Result E Bytes` is wanted. The caller
  matches and rewraps: `case f x of Ok b -> Ok b; Err e -> Err e`. Adding a bound to a public
  function's result therefore changes its callers.
- d8. **A record equal to a standard's, field by field.** Write the standard's record and its
  operations apart, map the port's record onto it, and prove each operation matches with
  `by bv_decide`, taking the record as an argument: `(a: Addr) -> ... -> adrs-of (set-kp a v) == ...`.
  Splitting on the constructor and closing with `refl` is refused. bv_decide declines too
  ("projection declined") where the call has already become a constructor, as with a function that
  only builds a record. Call it through a local function that first matches on an arbitrary record
  (`for-tree` in cinch-slh-dsa's proofs/slh-dsa-address.cinch).

### Reported by other ports, written but not built

- d4. Arrow: b2 holds for a field or `len-i64`. When the load's precondition calls a function of your
  own (`i < window-len w`), a let-bound copy gives no fact about it, and on plain Stage 3 neither does
  a guard that calls it again. State the bound over a field or `len-i64` instead. The two patches that
  read such a guard, 0009 and 0003, are held: with them a fact about a buffer can outlive a write to it.
  Do not rest a claim on a proof about a buffer's contents across a write; restate it after the write.
- d5. Arrow: a size read from a file is multiplied with `checked-mul-i64`, overflow counting as too
  long. A wrapping product can come out small and pass the bounds test.

## Give an inner variable a name of its own

Stage 3 at `dd48b4847` reads two forms wrongly, with no error, and proves what it read rather than what is
written. Until 0086 and 0087 of cinch-patch-series land, do not reuse an outer name in an inner `let` or in
the pattern of a `case` on that name:

```
f m n = let v = (let n = wrapping-sub-i64 m 1 in cap n) in n   -- cap's result type names its argument:
                                                               -- the last n is the inner one (friction 118)
rest xs = case xs of x : xs -> xs; [] -> []                    -- the whole list, not the tail (friction 120)
```

`python3 shadow_search.py REPO [REF...]` lists both forms in a repository's `.cinch` files. It reads text,
not types, so it reports too much, and it does not see names a macro makes, Cinch text held in other files,
or edits not committed.

## What did not work

- e1. A fact about a buffer's contents ("every entry of this table is at least 1") has no form
  (friction 66 and 84). Use c1.
- e2. A fact a tail loop establishes can't leave it except through the result's type (friction 84).
- e3. `ring` and `grind` alone do not prove rearranged wrapping sums (friction 89).
- e4. A name cannot have a digit right after a hyphen: `varint-5` fails with "the parser cannot model
  this declaration" (friction 37), and `varint5-back` works. In a false program that failure looks
  like a refusal and shows nothing.

## bv_decide's budget, and how to split under it

`bv_decide` works through a decision diagram with a fixed budget of 2,000,000 steps, and says only
"could not prove" when it runs out. The checksums' eight-byte steps are past it whole. Every
piece below passed on plain dd48b4847; the two assembled Adler-32 proofs are not finished.

- g1. **Bytes cut from one word are what costs.** Fields of one 64-bit word sit far apart in the
  diagram, and a sum of them grows out of hand. State the lemma over separate byte variables, each
  masked (`low x0` to `low x7`), and prove apart that the word equals its packed bytes.
- g2. **Cut a multiply by a lane constant into its lanes**, half a word at a time, with the top lane
  masked to the width it can reach. Then rejoin the halves in a lemma of their own.
- g3. **Mask intermediate totals to their real width** (`t & 4095`). A lemma over 12-bit values is
  cheap where the same one over 64-bit values is not. One more lemma says the mask changes nothing.
- g4. **Leave long sums to `simp`.** Prove two-step associativity once by `bv_decide`, then
  `by simp [assoc]`: it proves an eight-term regrouping, which `bv_decide` cannot.
- g5. **Use a proved lemma by `simp [lemma]` when its arguments are expressions.** Applying it
  directly, `lemma x (y + z)`, is refused inside a proof (friction 110); with plain variables it
  works. To combine two or three facts, write a lemma that takes them as hypotheses and ends
  `by grind`, then apply it to the proved ones.
- g6. **A loop's bytes, there and back.** Export the loop's per-byte steps as functions, unroll them,
  and state one lemma per length, under the loop's own stop test. Protocol Buffers' varints, up to
  ten bytes over every I64, pass in the budget: they use shifts, masks and ORs, no 64-bit sums. This
  does not show that the loop takes the steps in order; that is left to tests.
- g7. **Write a bound as a mask.** Where comparisons bound two variables that are then ORed and shifted,
  `bv_decide` can say "disproved" of a true lemma. The bound as a mask, `bit-and-i64 c 0x1FFFFF`, proves it.
- g8. **Write a measure's constant in decimal**: `#[decreases]` took `1114112` and not `0x110000`.

## Show the proof is about something

Keep one false program per loop: the same code with one fact removed, which must be refused, and
refused for that reason. DEFLATE's drop a guard's half, step by 0, loosen a bound by one, or
let an output that did not grow through. Read the refusal's message: a missing import or a wrong
effect row also "refuses", and shows nothing.
