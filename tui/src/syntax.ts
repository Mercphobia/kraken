// Syntax highlighting for fenced code blocks in the transcript.
//
// The tokenizer is deliberately small and line-based: it recognizes comments,
// strings, numbers, keywords, calls, and type-like names without pulling a
// parser or a grammar bundle into the TUI. Every branch consumes at least one
// code point, so the returned segments always join back to the input exactly.

import type { Role } from "./themes.ts";

export type Segment = { text: string; role: Role };

const KEYWORDS = new Set([
  "and", "as", "async", "await", "break", "case", "catch", "class", "const",
  "continue", "crate", "def", "default", "defer", "delete", "do", "elif",
  "else", "enum", "except", "export", "extends", "false", "finally", "fn",
  "for", "from", "func", "function", "go", "if", "impl", "implements",
  "import", "in", "interface", "is", "lambda", "let", "map", "match", "mod",
  "mut", "new", "nil", "None", "not", "null", "Ok", "Err", "or", "package",
  "pass", "private", "protected", "pub", "public", "raise", "range", "ref",
  "return", "select", "self", "Self", "static", "struct", "super", "switch",
  "this", "throw", "trait", "true", "try", "type", "typeof", "undefined",
  "use", "var", "void", "where", "while", "with", "yield",
]);

const HASH_COMMENT = new Set(["python", "py", "bash", "sh", "shell", "zsh", "yaml", "yml", "toml", "ruby", "rb"]);
const SLASH_COMMENT = new Set(["js", "javascript", "ts", "typescript", "tsx", "jsx", "rust", "rs", "go", "java", "c", "cpp", "c++", "cs", "csharp", "swift", "kotlin", "kt", "jsonc"]);
const DASH_COMMENT = new Set(["sql"]);

export function normalizeLanguage(raw: string): string {
  const value = raw.trim().toLowerCase();
  const aliases: Record<string, string> = {
    py: "python", python3: "python", sh: "shell", bash: "shell", zsh: "shell",
    js: "javascript", jsx: "javascript", ts: "typescript", tsx: "typescript",
    rs: "rust", rb: "ruby", yml: "yaml", md: "markdown", cpp: "c++",
  };
  return aliases[value] ?? value;
}

function commentPrefix(language: string): string {
  if (HASH_COMMENT.has(language)) return "#";
  if (SLASH_COMMENT.has(language)) return "//";
  if (DASH_COMMENT.has(language)) return "--";
  return "";
}

function isIdentifierStart(ch: string): boolean {
  return /[A-Za-z_$]/.test(ch);
}

function isIdentifierPart(ch: string): boolean {
  return /[A-Za-z0-9_$]/.test(ch);
}

export function highlightLine(text: string, language: string): Segment[] {
  const lang = normalizeLanguage(language);
  const comment = commentPrefix(lang);
  const segments: Segment[] = [];
  let buffer = "";

  const flush = (role: Role = "code"): void => {
    if (buffer !== "") {
      segments.push({ text: buffer, role });
      buffer = "";
    }
  };
  const push = (value: string, role: Role): void => {
    flush("code");
    segments.push({ text: value, role });
  };

  let i = 0;
  while (i < text.length) {
    const rest = text.slice(i);
    if (comment !== "" && rest.startsWith(comment)) {
      push(rest, "syntaxComment");
      break;
    }
    if (lang === "sql" && rest.startsWith("/*")) {
      const end = text.indexOf("*/", i + 2);
      const stop = end === -1 ? text.length : end + 2;
      push(text.slice(i, stop), "syntaxComment");
      i = stop;
      continue;
    }
    const ch = text[i];
    if (ch === '"' || ch === "'" || ch === "`") {
      let stop = i + 1;
      while (stop < text.length) {
        if (text[stop] === "\\") {
          stop += 2;
          continue;
        }
        if (text[stop] === ch) {
          stop += 1;
          break;
        }
        stop += 1;
      }
      push(text.slice(i, Math.min(stop, text.length)), "syntaxString");
      i = Math.min(stop, text.length);
      continue;
    }
    if (/[0-9]/.test(ch) && (i === 0 || !isIdentifierPart(text[i - 1]))) {
      const match = rest.match(/^(?:0[xX][0-9a-fA-F_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)/);
      if (match !== null) {
        push(match[0], "syntaxNumber");
        i += match[0].length;
        continue;
      }
    }
    if (isIdentifierStart(ch)) {
      let stop = i + 1;
      while (stop < text.length && isIdentifierPart(text[stop])) stop += 1;
      const word = text.slice(i, stop);
      const after = text.slice(stop);
      if (KEYWORDS.has(word) && !(lang === "json" && (word === "true" || word === "false" || word === "null"))) {
        push(word, "syntaxKeyword");
      } else if (/^\s*\(/.test(after)) {
        push(word, "syntaxFunction");
      } else if (/^[A-Z]/.test(word) && word.length > 1) {
        push(word, "syntaxType");
      } else {
        buffer += word;
      }
      i = stop;
      continue;
    }
    if (/[{}()[\];,.:+\-*/%=<>!&|?]/.test(ch)) {
      push(ch, "syntaxOperator");
      i += 1;
      continue;
    }
    buffer += ch;
    i += 1;
  }
  flush("code");
  return segments;
}
