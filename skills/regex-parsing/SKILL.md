---
name: regex-parsing
description: Regex and parsers: PCRE, grammar, parser combinators
---

# Regex and parsing

## Regex that works

- Know the dialect: PCRE vs RE2 (no backrefs/lookaround) vs JS; test at
  regex101 with the right flavor.
- Anchors `^ $`, word boundaries `\b`; non-greedy `.*?`; character
  classes `[^<>]`; groups `(?:...)` non-capturing, named `(?P<name>...)`.
- Lookaround: `(?=...)`, `(?<=...)`; backreference `\1`.
- ReDoS: nested quantifiers `(a+)+$` on a long non-matching string
  explode -> avoid, cap input, or use a linear engine (RE2/rust regex).
- Python: `re.compile` once, `finditer`, `re.sub` with a function;
  `re.VERBOSE` with `(?x)`.

## Beyond regex

- Tokenize by hand for nested/complex structures (a regex cannot match
  balanced brackets); then a recursive descent parser (compiler-dev
  skill) with a small grammar:
  ```
  expr   := term (('+'|'-') term)*
  term   := factor (('*'|'/') factor)*
  factor := NUMBER | '(' expr ')'
  ```
- Parser combinators (Python `lark`/`pyparsing`, Rust `nom`/`pest`,
  Haskell `parsec`): grammar in one place, good errors.
- For HTML/JSON/XML always use the library parser (`DOMParser`,
  `json.loads`, lxml) -- never regex.

## Test

- Table-driven: `(input, expected)` pairs including empty, unicode,
  very long, and adversarial strings; fuzz the parser for crashes.

## Output

The pattern/grammar file, the test table green, ReDoS check done.

## Harness

- Load with `skill_view`; the prompt lists only name and description.
- Done means the Output section above is filled from real command output, not
  summarised.
