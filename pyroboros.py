#!/usr/bin/env python3
"""Pyroboros -- a Python interpreter written in Python, from scratch.

No ast, no tokenize, no eval/exec/compile: the lexer, parser and
evaluator below are all hand-written.  The host Python only provides
primitive values (int, str, list, ...) and the standard library.

Plain functions in a supported subset are translated to bytecode
and run on a stack VM; everything else falls back to the
tree-walking evaluator.

The long-term goal is self-hosting: Pyroboros running Pyroboros.
"""

import asyncio
import builtins as _host_builtins
import collections.abc
import importlib
import os
import queue
import string as _host_string
import sys
import threading
import types
import typing as _host_typing
import warnings
import weakref

VERSION = "0.36.0"

# The host group types, named through the host builtins module
# so they still mean the host types when Pyroboros runs
# Pyroboros (where the plain names resolve to the interpreted
# group classes below).
_HOST_EXCEPTION_GROUP = _host_builtins.ExceptionGroup
_HOST_BASE_EXCEPTION_GROUP = _host_builtins.BaseExceptionGroup
_HOST_THREADING_EXCEPTHOOK = threading.excepthook


class PyroborosError(Exception):
    """Syntax / runtime error in the interpreted program."""

    def __init__(self, message, line=None, filename=None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.filename = filename
        self.pyro_frames = None


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Raise(Exception):
    """A user-level exception travelling through the interpreter."""

    def __init__(self, value):
        self.value = value
        self.pyro_frames = None
        # Original throw() arguments when this came from a
        # generator throw(), so `yield from` can pass them to
        # the sub-iterator unchanged, like CPython.
        self.throw_args = None
        # True when a bare `raise` re-raised the handled
        # exception: inside an except* handler that merges the
        # matched subgroup back into the remainder instead of
        # counting as a new exception, like CPython.
        self.bare = False


# --------------------------------------------------------------------------
# Lexer
# --------------------------------------------------------------------------

KEYWORDS = {
    "False", "None", "True", "and", "as", "assert", "async", "await",
    "break", "class", "continue", "def", "del", "elif", "else", "except",
    "finally", "for", "from", "global", "if", "import", "in", "is",
    "lambda", "nonlocal", "not", "or", "pass", "raise", "return", "try",
    "while", "with", "yield",
}

OPERATORS = [
    "**=", "//=", "<<=", ">>=", "...", "->", ":=", "==", "!=", "<=", ">=",
    "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "**", "//", "<<", ">>",
    "+", "-", "*", "/", "%", "&", "|", "^", "~", "<", ">", "=", "(", ")",
    "[", "]", "{", "}", ",", ":", ".", ";", "@",
]


class Token:
    __slots__ = ("kind", "value", "line")

    def __init__(self, kind, value, line):
        self.kind = kind      # NAME NUMBER STRING OP NEWLINE INDENT DEDENT EOF
        self.value = value
        self.line = line

    def __repr__(self):
        return "Token(%s, %r, line %d)" % (self.kind, self.value, self.line)


_ESCAPES = {
    "n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"',
    "a": "\a", "b": "\b", "f": "\f", "v": "\v", "0": "\0",
}


def _decode_escapes(text, line, filename):
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch != "\\" or i + 1 >= len(text):
            out.append(ch)
            i += 1
            continue
        nxt = text[i + 1]
        if nxt == "\n":
            i += 2
        elif nxt in _ESCAPES:
            out.append(_ESCAPES[nxt])
            i += 2
        elif nxt == "x":
            out.append(chr(int(text[i + 2:i + 4], 16)))
            i += 4
        elif nxt == "u":
            out.append(chr(int(text[i + 2:i + 6], 16)))
            i += 6
        elif nxt == "U":
            out.append(chr(int(text[i + 2:i + 10], 16)))
            i += 10
        elif nxt == "N" and i + 2 < len(text) and text[i + 2] == "{":
            end = text.find("}", i + 3)
            import unicodedata
            out.append(unicodedata.lookup(text[i + 3:end]))
            i = end + 1
        else:
            out.append("\\" + nxt)
            i += 2
    return "".join(out)


class Lexer:
    def __init__(self, source, filename="<pyroboros>"):
        self.src = source.replace("\r\n", "\n").replace("\r", "\n")
        self.filename = filename
        self.i = 0
        self.line = 1
        self.tokens = []
        self.indent_stack = [0]
        self.bracket_depth = 0
        self.at_line_start = True
        self.logical_line_has_tokens = False

    def error(self, message):
        raise PyroborosError(message, self.line, self.filename)

    def peek_char(self, ahead=0):
        pos = self.i + ahead
        if pos < len(self.src):
            return self.src[pos]
        return ""

    def emit(self, kind, value=None):
        self.tokens.append(Token(kind, value, self.line))
        if kind not in ("NEWLINE", "INDENT", "DEDENT"):
            self.logical_line_has_tokens = True

    def tokenize(self):
        while self.i < len(self.src):
            if self.at_line_start and self.bracket_depth == 0:
                if not self._handle_indentation():
                    continue  # blank or comment-only line, already skipped
            ch = self.peek_char()
            if ch in " \t\f":
                self.i += 1
            elif ch == "#":
                self._skip_comment()
            elif ch == "\\" and self.peek_char(1) == "\n":
                self.i += 2
                self.line += 1
            elif ch == "\n":
                self.i += 1
                self.line += 1
                self.at_line_start = True
                if self.bracket_depth == 0 and self.logical_line_has_tokens:
                    self.emit("NEWLINE")
                    self.logical_line_has_tokens = False
            elif ch == ";":
                self.i += 1
                if self.bracket_depth == 0:
                    self.emit("SEMI")
            elif ch.isdigit() or (ch == "." and self.peek_char(1).isdigit()):
                self._lex_number()
            elif ch in "\"'" or (ch in "fFrRbB" and self._string_prefix_ahead()):
                self._lex_string()
            elif ch == "_" or ch.isalpha():
                self._lex_name()
            else:
                self._lex_operator()
            if ch != "\n":
                self.at_line_start = False
        if self.logical_line_has_tokens:
            self.emit("NEWLINE")
        while len(self.indent_stack) > 1:
            self.indent_stack.pop()
            self.emit("DEDENT")
        self.emit("EOF")
        return self.tokens

    def _handle_indentation(self):
        """Measure indentation. Return False if the line is blank/comment."""
        start = self.i
        indent = 0
        while self.peek_char() in (" ", "\t"):
            indent += 8 if self.peek_char() == "\t" else 1
            self.i += 1
        ch = self.peek_char()
        if ch in ("", "\n", "#"):
            # Blank or comment-only line: skip it entirely.
            while self.peek_char() not in ("", "\n"):
                self.i += 1
            if self.peek_char() == "\n":
                self.i += 1
                self.line += 1
            self.at_line_start = True
            return False
        if indent > self.indent_stack[-1]:
            self.indent_stack.append(indent)
            self.emit("INDENT")
        elif indent < self.indent_stack[-1]:
            while len(self.indent_stack) > 1 and indent < self.indent_stack[-1]:
                self.indent_stack.pop()
                self.emit("DEDENT")
            if indent != self.indent_stack[-1]:
                self.error("IndentationError: unindent does not match")
        return True

    def _skip_comment(self):
        while self.peek_char() not in ("", "\n"):
            self.i += 1

    def _string_prefix_ahead(self):
        j = self.i
        while j < len(self.src) and self.src[j] in "fFrRbB":
            j += 1
        return j < len(self.src) and self.src[j] in "\"'"

    def _lex_name(self):
        start = self.i
        while True:
            ch = self.peek_char()
            if ch == "_" or ch.isalnum():
                self.i += 1
            else:
                break
        self.emit("NAME", self.src[start:self.i])

    def _lex_number(self):
        start = self.i
        src = self.src
        if src[self.i:self.i + 2].lower() in ("0x", "0o", "0b"):
            self.i += 2
            while self.peek_char() and (self.peek_char().isalnum()
                                        or self.peek_char() == "_"):
                self.i += 1
            text = src[start:self.i].replace("_", "")
            self.emit("NUMBER", int(text, 0))
            return
        seen_dot = False
        seen_exp = False
        while True:
            ch = self.peek_char()
            if ch.isdigit() or ch == "_":
                self.i += 1
            elif ch == "." and not seen_dot and not seen_exp:
                # "5." is a float (and "5.e2" / "5.j" too), like
                # CPython; a dot followed by a name is an invalid
                # decimal literal there ("1.real"), while "1 .real"
                # with a space still lexes as int + attribute.
                nxt = self.peek_char(1)
                if nxt.isdigit() or start == self.i or \
                        nxt in "eEjJ" or not (nxt == "_" or nxt.isalpha()):
                    seen_dot = True
                    self.i += 1
                else:
                    self.error("SyntaxError: invalid decimal literal")
            elif ch and ch in "eE" and not seen_exp:
                seen_exp = True
                self.i += 1
                if self.peek_char() and self.peek_char() in "+-":
                    self.i += 1
            else:
                break
        text = src[start:self.i].replace("_", "")
        if seen_exp and text[-1:] in ("e", "E", "+", "-"):
            self.error("SyntaxError: invalid decimal literal")
        if self.peek_char() and self.peek_char() in "jJ":
            self.i += 1
            if self.peek_char() == "_" or self.peek_char().isalpha():
                self.error("SyntaxError: invalid decimal literal")
            self.emit("NUMBER", complex(text + "j"))
        elif self.peek_char() == "_" or self.peek_char().isalpha():
            self.error("SyntaxError: invalid decimal literal")
        elif seen_dot or seen_exp:
            self.emit("NUMBER", float(text))
        else:
            self.emit("NUMBER", int(text))

    def _lex_string(self):
        prefix = ""
        while self.peek_char() in "fFrRbB" and self._string_prefix_ahead():
            prefix += self.peek_char().lower()
            self.i += 1
        quote = self.peek_char()
        start_line = self.line
        triple = self.src[self.i:self.i + 3] == quote * 3
        self.i += 3 if triple else 1
        chars = []
        while True:
            ch = self.peek_char()
            if ch == "":
                self.error("SyntaxError: unterminated string")
            if triple and self.src[self.i:self.i + 3] == quote * 3:
                self.i += 3
                break
            if not triple and ch == quote:
                self.i += 1
                break
            if not triple and ch == "\n":
                self.error("SyntaxError: unterminated string")
            if ch == "\\" and "r" not in prefix:
                # Keep the escape pair for _decode_escapes, but an escaped
                # quote must not end the string.
                chars.append(ch)
                if self.peek_char(1):
                    if self.peek_char(1) == "\n":
                        self.line += 1
                    chars.append(self.peek_char(1))
                    self.i += 2
                else:
                    self.i += 1
                continue
            if ch == "\n":
                self.line += 1
            chars.append(ch)
            self.i += 1
        raw = "".join(chars)
        if "f" in prefix:
            self.tokens.append(Token("STRING", ("f", raw), start_line))
            self.logical_line_has_tokens = True
        elif "b" in prefix:
            value = _decode_escapes(raw, start_line, self.filename)
            self.tokens.append(
                Token("STRING", value.encode("latin-1"), start_line))
            self.logical_line_has_tokens = True
        elif "r" in prefix:
            self.tokens.append(Token("STRING", raw, start_line))
            self.logical_line_has_tokens = True
        else:
            value = _decode_escapes(raw, start_line, self.filename)
            self.tokens.append(Token("STRING", value, start_line))
            self.logical_line_has_tokens = True

    def _lex_operator(self):
        for op in OPERATORS:
            if self.src.startswith(op, self.i):
                self.i += len(op)
                if op in "([{":
                    self.bracket_depth += 1
                elif op in ")]}":
                    self.bracket_depth -= 1
                    if self.bracket_depth < 0:
                        self.error("SyntaxError: unmatched %r" % op)
                self.emit("OP", op)
                return
        self.error("SyntaxError: unexpected character %r" % self.peek_char())



# --------------------------------------------------------------------------
# Parser (recursive descent + precedence climbing)
# --------------------------------------------------------------------------

class Node:
    __slots__ = ("kind", "line", "fields")

    def __init__(self, kind, line=0, **fields):
        self.kind = kind
        self.line = line
        self.fields = fields

    def __getattr__(self, name):
        try:
            return self.fields[name]
        except KeyError:
            raise AttributeError(name)


def _mangle_name(class_name, name):
    """CPython private name mangling: an identifier of the form
    __spam (at most one trailing underscore) textually inside a
    class definition becomes _ClassName__spam, with leading
    underscores stripped from the class name.  A class whose
    name is all underscores mangles nothing."""
    if not class_name or not isinstance(name, str):
        return name
    if not name.startswith("__") or name.endswith("__"):
        return name
    stripped = class_name.lstrip("_")
    if not stripped:
        return name
    return "_" + stripped + name


class Parser:
    def __init__(self, tokens, filename="<pyroboros>"):
        self.tokens = tokens
        self.pos = 0
        self.filename = filename

    # -- token helpers ------------------------------------------------------
    def peek(self, ahead=0):
        idx = min(self.pos + ahead, len(self.tokens) - 1)
        return self.tokens[idx]

    def advance(self):
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def at_op(self, *ops):
        tok = self.peek()
        return tok.kind == "OP" and tok.value in ops

    def at_name(self, *names):
        tok = self.peek()
        return tok.kind == "NAME" and tok.value in names

    def at_kind(self, *kinds):
        return self.peek().kind in kinds

    def accept_op(self, *ops):
        if self.at_op(*ops):
            return self.advance()
        return None

    def accept_name(self, *names):
        if self.at_name(*names):
            return self.advance()
        return None

    def expect_op(self, op):
        if not self.at_op(op):
            self.error("expected %r, got %r" % (op, self.peek().value))
        return self.advance()

    def expect_name(self, name=None):
        tok = self.peek()
        if tok.kind != "NAME" or (name and tok.value != name):
            self.error("expected %s, got %r" % (name or "a name", tok.value))
        return self.advance()

    def error(self, message):
        tok = self.peek()
        raise PyroborosError("SyntaxError: " + message, tok.line,
                             self.filename)

    # -- program / statements ----------------------------------------------
    def parse_program(self):
        body = []
        while not self.at_kind("EOF"):
            if self.at_kind("NEWLINE"):
                self.advance()
                continue
            body.extend(self.parse_statement())
        return Node("module", 1, body=body)

    def parse_statement(self):
        tok = self.peek()
        if tok.kind == "OP" and tok.value == "@":
            decorators = []
            while self.accept_op("@"):
                decorators.append(self.parse_expression())
                if not self.at_kind("NEWLINE"):
                    self.error("expected newline after decorator")
                self.advance()
            stmt = self.parse_statement()[0]
            if stmt.kind not in ("def", "class"):
                self.error("decorator only allowed on def/class")
            stmt.fields["decorators"] = decorators
            return [stmt]
        if tok.kind == "NAME":
            word = tok.value
            if word == "def":
                return [self.parse_def()]
            if word == "class":
                return [self.parse_class()]
            if word == "if":
                return [self.parse_if()]
            if word == "while":
                return [self.parse_while()]
            if word == "for":
                return [self.parse_for()]
            if word == "try":
                return [self.parse_try()]
            if word == "with":
                return [self.parse_with()]
            if word == "match" and self._looks_like_match():
                return [self.parse_match()]
            if word == "async":
                nxt = self.peek(1)
                if nxt.kind == "NAME" and nxt.value == "def":
                    self.advance()
                    return [self.parse_def(is_async=True)]
                if nxt.kind == "NAME" and nxt.value == "for":
                    self.advance()
                    return [self.parse_for(is_async=True)]
                if nxt.kind == "NAME" and nxt.value == "with":
                    self.advance()
                    return [self.parse_with(is_async=True)]
                self.error("expected def, for or with after async")
        stmts = self.parse_simple_list()
        if self.at_kind("NEWLINE"):
            self.advance()
        elif not self.at_kind("EOF", "DEDENT"):
            self.error("expected end of line, got %r" % self.peek().value)
        return stmts

    def parse_simple_list(self):
        stmts = [self.parse_simple_statement()]
        while self.at_kind("SEMI"):
            self.advance()
            if self.at_kind("NEWLINE", "EOF", "DEDENT"):
                break
            stmts.append(self.parse_simple_statement())
        return stmts

    def parse_suite(self):
        """The body after a colon: inline statement(s) or indented block."""
        if self.at_kind("NEWLINE"):
            self.advance()
            if not self.at_kind("INDENT"):
                self.error("expected an indented block")
            self.advance()
            body = []
            while not self.at_kind("DEDENT", "EOF"):
                if self.at_kind("NEWLINE"):
                    self.advance()
                    continue
                body.extend(self.parse_statement())
            self.advance()  # DEDENT
            return body
        # Inline compound statements are not allowed, like real Python,
        # but several simple statements may share the line via ';'.
        body = self.parse_simple_list()
        if self.at_kind("NEWLINE"):
            self.advance()
        return body

    def parse_simple_statement(self):
        tok = self.peek()
        if tok.kind == "NAME":
            word = tok.value
            if word == "return":
                self.advance()
                if self.at_kind("NEWLINE", "SEMI", "EOF", "DEDENT"):
                    return Node("return", tok.line, value=None)
                return Node("return", tok.line,
                            value=self.parse_expression_list())
            if word == "break":
                self.advance()
                return Node("break", tok.line)
            if word == "continue":
                self.advance()
                return Node("continue", tok.line)
            if word == "pass":
                self.advance()
                return Node("pass", tok.line)
            if word == "raise":
                self.advance()
                if self.at_kind("NEWLINE", "SEMI", "EOF", "DEDENT"):
                    return Node("raise", tok.line, value=None)
                value = self.parse_expression()
                cause = None
                if self.accept_name("from"):
                    cause = self.parse_expression()
                return Node("raise", tok.line, value=value, cause=cause)
            if word == "assert":
                self.advance()
                test = self.parse_expression()
                msg = None
                if self.accept_op(","):
                    msg = self.parse_expression()
                return Node("assert", tok.line, test=test, msg=msg)
            if word in ("global", "nonlocal"):
                self.advance()
                names = [self.expect_name().value]
                while self.accept_op(","):
                    names.append(self.expect_name().value)
                return Node(word, tok.line, names=names)
            if word == "del":
                self.advance()
                targets = [self.parse_postfix()]
                while self.accept_op(","):
                    targets.append(self.parse_postfix())
                return Node("del", tok.line, targets=targets)
            if word == "import":
                return self.parse_import()
            if word == "from":
                return self.parse_from_import()
            if word == "type" and self._looks_like_type_alias():
                self.advance()  # type
                name = self.expect_name().value
                type_params = self.parse_type_params() \
                    if self.at_op("[") else []
                self.expect_op("=")
                return Node("typealias", tok.line, name=name,
                            type_params=type_params,
                            value=self.parse_expression())
        # Annotated assignment:  x: int = 1
        if (tok.kind == "NAME" and tok.value not in KEYWORDS
                and self.peek(1).kind == "OP" and self.peek(1).value == ":"):
            self.advance()
            self.advance()
            annotation = self.parse_expression()
            value = None
            if self.accept_op("="):
                value = self.parse_expression_list()
            return Node("annassign", tok.line, target=tok.value,
                        annotation=annotation, value=value)
        # Expression / assignment.
        first = self.parse_expression()
        targets = [first]
        while self.at_op(","):
            # Could be a tuple display or a tuple target.
            self.advance()
            if self.at_kind("NEWLINE", "SEMI", "EOF", "DEDENT") or self.at_op("="):
                break
            targets.append(self.parse_expression())
        if len(targets) > 1:
            first = Node("tuple", tok.line, elts=targets)
            targets = [first]
        if self.at_op("=", "+=", "-=", "*=", "/=", "//=", "%=", "**=",
                      "&=", "|=", "^=", "<<=", ">>="):
            op = self.advance().value
            if op == "=":
                all_targets = [first]
                value = self.parse_expression_list()
                while self.at_op("="):
                    # chained assignment a = b = 1: previous value was a target
                    all_targets.append(value)
                    self.advance()
                    value = self.parse_expression_list()
                for target in all_targets:
                    self._validate_target(target)
                return Node("assign", tok.line, targets=all_targets,
                            value=value)
            self._validate_target(first)
            return Node("augassign", tok.line, target=first, op=op[:-1],
                        value=self.parse_expression_list())
        return Node("expr", tok.line, value=first)

    def parse_expression_list(self):
        first = self.parse_expression()
        if not self.at_op(","):
            return first
        elts = [first]
        while self.accept_op(","):
            if self.at_kind("NEWLINE", "SEMI", "EOF", "DEDENT") or self.at_op("=", ")",
                                                                      "]", "}"):
                break
            elts.append(self.parse_expression())
        return Node("tuple", first.line, elts=elts)

    def parse_import(self):
        tok = self.advance()  # import
        names = []
        while True:
            parts = [self.expect_name().value]
            while self.accept_op("."):
                parts.append(self.expect_name().value)
            alias = None
            if self.accept_name("as"):
                alias = self.expect_name().value
            names.append((".".join(parts), alias))
            if not self.accept_op(","):
                break
        return Node("import", tok.line, names=names)

    def parse_from_import(self):
        tok = self.advance()  # from
        level = 0
        while self.accept_op("."):
            level += 1
        if self.accept_op("..."):
            level += 3
        module = ""
        if self.peek().kind == "NAME" and self.peek().value != "import":
            parts = [self.advance().value]
            while self.accept_op("."):
                parts.append(self.expect_name().value)
            module = ".".join(parts)
        self.expect_name("import")
        names = []
        star = False
        paren = bool(self.accept_op("("))
        while True:
            if self.accept_op("*"):
                star = True
            else:
                name = self.expect_name().value
                alias = None
                if self.accept_name("as"):
                    alias = self.expect_name().value
                names.append((name, alias))
            if not self.accept_op(","):
                break
            if paren and self.at_op(")"):
                break
        if paren:
            self.expect_op(")")
        return Node("fromimport", tok.line, module=module, level=level,
                    names=names, star=star)

    def parse_params(self):
        """Parse a parameter list; current token is '('. Returns dict."""
        self.expect_op("(")
        params = {"posonly": [], "args": [], "defaults": {},
                  "vararg": None, "kwonly": [], "kwdefaults": {},
                  "kwarg": None, "annotations": {}}
        seen_star = False
        while not self.at_op(")"):
            if self.accept_op("/"):
                params["posonly"] = params["args"]
                params["args"] = []
            elif self.accept_op("**"):
                params["kwarg"] = self.expect_name().value
                if self.accept_op(":"):
                    params["annotations"][params["kwarg"]] = \
                        self.parse_expression()
            elif self.accept_op("*"):
                seen_star = True
                if self.peek().kind == "NAME":
                    params["vararg"] = self.advance().value
                    if self.accept_op(":"):
                        params["annotations"][params["vararg"]] = \
                            self.parse_expression()
            else:
                name = self.expect_name().value
                if self.accept_op(":"):
                    params["annotations"][name] = \
                        self.parse_expression()
                default = None
                if self.accept_op("="):
                    default = self.parse_expression()
                if seen_star:
                    params["kwonly"].append(name)
                    if default is not None:
                        params["kwdefaults"][name] = default
                else:
                    params["args"].append(name)
                    if default is not None:
                        params["defaults"][name] = default
            if not self.accept_op(","):
                break
        self.expect_op(")")
        return params

    def parse_type_params(self):
        """PEP 695 type parameter list: [T, U: bound, *Ts, **P].

        Returns a list of (kind, name, bound node or None) with
        kind "typevar", "typevartuple" or "paramspec".  A bound
        that is a parenthesised tuple means constraints; the
        evaluator tells the two apart by the node kind.
        """
        self.expect_op("[")
        params = []
        seen = set()
        while not self.at_op("]"):
            if self.accept_op("**"):
                kind = "paramspec"
                name = self.expect_name().value
                bound = None
                if self.at_op(":"):
                    self.error("cannot use bound with ParamSpec")
            elif self.accept_op("*"):
                kind = "typevartuple"
                name = self.expect_name().value
                bound = None
                if self.at_op(":"):
                    self.error("cannot use bound with TypeVarTuple")
            else:
                kind = "typevar"
                name = self.expect_name().value
                if name in KEYWORDS:
                    self.error("unexpected keyword %r" % name)
                bound = None
                if self.accept_op(":"):
                    bound = self.parse_expression()
            if name in seen:
                self.error("duplicate type parameter %r" % name)
            seen.add(name)
            params.append((kind, name, bound))
            if not self.accept_op(","):
                break
        self.expect_op("]")
        if not params:
            self.error("expected type parameters")
        return params

    def parse_def(self, is_async=False):
        tok = self.advance()  # def
        name = self.expect_name().value
        type_params = self.parse_type_params() \
            if self.at_op("[") else []
        params = self.parse_params()
        return_annotation = None
        if self.accept_op("->"):
            return_annotation = self.parse_expression()
        self.expect_op(":")
        body = self.parse_suite()
        return Node("def", tok.line, name=name, params=params, body=body,
                    decorators=[], is_async=is_async,
                    type_params=type_params,
                    return_annotation=return_annotation)

    def parse_class(self):
        tok = self.advance()  # class
        name = self.expect_name().value
        type_params = self.parse_type_params() \
            if self.at_op("[") else []
        bases = []
        keywords = {}
        if self.accept_op("("):
            while not self.at_op(")"):
                if self.peek().kind == "NAME" and self.peek(1).value == "=":
                    keyword = self.advance().value
                    self.advance()
                    keywords[keyword] = self.parse_expression()
                else:
                    bases.append(self.parse_expression())
                if not self.accept_op(","):
                    break
            self.expect_op(")")
        self.expect_op(":")
        body = self.parse_suite()
        return Node("class", tok.line, name=name, bases=bases, body=body,
                    decorators=[], keywords=keywords,
                    type_params=type_params)

    def parse_if(self):
        tok = self.advance()  # if / elif handled by caller recursion
        test = self.parse_expression()
        self.expect_op(":")
        body = self.parse_suite()
        orelse = []
        if self.at_name("elif"):
            orelse = [self.parse_if()]
        elif self.accept_name("else"):
            self.expect_op(":")
            orelse = self.parse_suite()
        return Node("if", tok.line, test=test, body=body, orelse=orelse)

    def parse_while(self):
        tok = self.advance()
        test = self.parse_expression()
        self.expect_op(":")
        body = self.parse_suite()
        orelse = []
        if self.accept_name("else"):
            self.expect_op(":")
            orelse = self.parse_suite()
        return Node("while", tok.line, test=test, body=body, orelse=orelse)

    def _validate_target(self, target):
        """Starred targets only inside a tuple/list, at most one
        per level, like CPython."""
        if target.kind == "starred":
            self.error("SyntaxError: starred assignment target must "
                       "be in a list or tuple")
        if target.kind in ("tuple", "list"):
            starred = [elt for elt in target.elts
                       if elt.kind == "starred"]
            if len(starred) > 1:
                self.error("SyntaxError: multiple starred expressions "
                           "in assignment")
            for elt in target.elts:
                if elt.kind != "starred":
                    self._validate_target(elt)
                else:
                    self._validate_target(elt.value) \
                        if elt.value.kind in ("tuple", "list") else None

    def parse_target_list(self):
        def one_target():
            if self.at_op("*"):
                tok = self.advance()
                return Node("starred", tok.line,
                            value=self.parse_postfix())
            return self.parse_postfix()

        targets = [one_target()]
        while self.accept_op(","):
            if self.at_name("in") or self.at_op(")", "]", ":"):
                break
            targets.append(one_target())
        if len(targets) == 1:
            target = targets[0]
        else:
            target = Node("tuple", targets[0].line, elts=targets)
        self._validate_target(target)
        return target

    def parse_for(self, is_async=False):
        tok = self.advance()
        target = self.parse_target_list()
        self.expect_name("in")
        iterable = self.parse_expression_list()
        self.expect_op(":")
        body = self.parse_suite()
        orelse = []
        if self.accept_name("else"):
            self.expect_op(":")
            orelse = self.parse_suite()
        kind = "asyncfor" if is_async else "for"
        return Node(kind, tok.line, target=target, iter=iterable, body=body,
                    orelse=orelse)

    def parse_try(self):
        tok = self.advance()
        self.expect_op(":")
        body = self.parse_suite()
        handlers = []
        orelse = []
        finalbody = []
        while self.at_name("except"):
            htok = self.advance()
            star = bool(self.accept_op("*"))
            exc_type = None
            exc_name = None
            if not self.at_op(":"):
                exc_type = self.parse_expression()
                if self.accept_name("as"):
                    exc_name = self.expect_name().value
            elif star:
                self.error("expected one or more exception types")
            self.expect_op(":")
            handler_body = self.parse_suite()
            if star:
                self._check_except_star_body(handler_body)
            handlers.append(Node("handler", htok.line, type=exc_type,
                                 name=exc_name, body=handler_body,
                                 star=star))
        if handlers and any(h.star for h in handlers) and \
                not all(h.star for h in handlers):
            self.error("cannot have both 'except' and 'except*' "
                       "on the same 'try'")
        if self.accept_name("else"):
            self.expect_op(":")
            orelse = self.parse_suite()
        if self.accept_name("finally"):
            self.expect_op(":")
            finalbody = self.parse_suite()
        if not handlers and not finalbody:
            self.error("try needs except or finally")
        return Node("try", tok.line, body=body, handlers=handlers,
                    orelse=orelse, finalbody=finalbody)

    def _check_except_star_body(self, body):
        """'break', 'continue' and 'return' cannot appear in an
        except* block, like CPython -- not even inside a nested
        try/with/if, though a loop of their own (for break and
        continue) or a nested def/class makes them legal again.
        A loop's else clause still belongs to the outer loop."""
        def walk(value, in_loop):
            if isinstance(value, (list, tuple)):
                for item in value:
                    walk(item, in_loop)
                return
            if isinstance(value, dict):
                for item in value.values():
                    walk(item, in_loop)
                return
            if not isinstance(value, Node):
                return
            kind = value.kind
            if kind == "return" or \
                    (kind in ("break", "continue") and not in_loop):
                raise PyroborosError(
                    "SyntaxError: 'break', 'continue' and 'return' "
                    "cannot appear in an except* block",
                    value.line, self.filename)
            if kind in ("def", "class", "lambda"):
                # Their bodies are a new scope; decorators,
                # defaults and bases still run in this one (a
                # return cannot syntactically appear there, but
                # walk them anyway for completeness).
                walk(getattr(value, "decorators", []), in_loop)
                params = getattr(value, "params", None)
                if params:
                    walk(list(params["defaults"].values()), in_loop)
                    walk(list(params["kwdefaults"].values()),
                         in_loop)
                walk(getattr(value, "bases", []), in_loop)
                return
            if kind in ("for", "while", "asyncfor"):
                walk(value.iter if kind != "while" else value.test,
                     in_loop)
                walk(value.body, True)
                walk(value.orelse, in_loop)
                return
            walk(list(value.fields.values()), in_loop)

        walk(body, False)

    def parse_with(self, is_async=False):
        tok = self.advance()
        items = []
        while True:
            context = self.parse_expression()
            target = None
            if self.accept_name("as"):
                # A single target: the comma separates with-items,
                # so a tuple target needs parentheses, like CPython.
                target = self.parse_postfix()
                self._validate_target(target)
            items.append((context, target))
            if not self.accept_op(","):
                break
        self.expect_op(":")
        return Node("with", tok.line, items=items, body=self.parse_suite(),
                    is_async=is_async)

    def _looks_like_match(self):
        # "match" is a soft keyword: match = 5, match(x) and match.group()
        # are ordinary expressions, not a match statement.  But
        # match (x, y): and match [1, 2]: are match statements, so for a
        # bracketed subject check whether a colon follows the bracket.
        nxt = self.peek(1)
        if nxt.kind in ("NEWLINE", "SEMI", "EOF", "DEDENT"):
            return False
        if nxt.kind == "OP" and nxt.value in ("(", "[", "{"):
            depth = 0
            idx = 1
            while True:
                tok = self.peek(idx)
                if tok.kind in ("EOF", "NEWLINE"):
                    return False
                if tok.kind == "OP" and tok.value in ("(", "[", "{"):
                    depth += 1
                elif tok.kind == "OP" and tok.value in (")", "]", "}"):
                    depth -= 1
                    if depth == 0:
                        after = self.peek(idx + 1)
                        return after.kind == "OP" and after.value == ":"
                idx += 1
        if nxt.kind == "OP" and nxt.value in (
                "=", "+=", "-=", "*=", "/=", "//=", "%=", "**=", "&=",
                "|=", "^=", "<<=", ">>=", ".", ",", ":", ";"):
            return False
        return True

    def _looks_like_type_alias(self):
        # "type" is a soft keyword: type = 5, type(x), type[0] and
        # type: int = 5 are ordinary code.  A type statement is
        # type NAME = ... or type NAME[...] = ... only.
        name = self.peek(1)
        if name.kind != "NAME" or name.value in KEYWORDS:
            return False
        after = self.peek(2)
        if after.kind == "OP" and after.value == "=":
            return True
        if after.kind == "OP" and after.value == "[":
            depth = 0
            idx = 2
            while True:
                tok = self.peek(idx)
                if tok.kind in ("EOF", "NEWLINE"):
                    return False
                if tok.kind == "OP" and tok.value in ("(", "[", "{"):
                    depth += 1
                elif tok.kind == "OP" and tok.value in (")", "]", "}"):
                    depth -= 1
                    if depth == 0:
                        nxt = self.peek(idx + 1)
                        return nxt.kind == "OP" and nxt.value == "="
                idx += 1
        return False

    def parse_match(self):
        tok = self.advance()  # match
        subject = self.parse_expression_list()
        self.expect_op(":")
        if not self.at_kind("NEWLINE"):
            self.error("expected newline after match subject")
        self.advance()
        if not self.at_kind("INDENT"):
            self.error("expected an indented block after match")
        self.advance()
        cases = []
        while not self.at_kind("DEDENT", "EOF"):
            if self.at_kind("NEWLINE"):
                self.advance()
                continue
            if not self.at_name("case"):
                self.error("expected 'case' inside match block")
            ctok = self.advance()
            pattern = self.parse_pattern()
            guard = None
            if self.accept_name("if"):
                guard = self.parse_expression()
            self.expect_op(":")
            body = self.parse_suite()
            cases.append(Node("case", ctok.line, pattern=pattern,
                              guard=guard, body=body))
        self.advance()  # DEDENT
        if not cases:
            self.error("match needs at least one case")
        return Node("match", tok.line, subject=subject, cases=cases)

    # -- patterns (for match) -------------------------------------------------
    def parse_pattern(self):
        # Top level of a case: a bare sequence a, b is allowed too.
        first = self.parse_or_pattern()
        if self.at_op(","):
            elts = [first]
            while self.accept_op(","):
                if self.at_op(":", "]", ")") or self.at_name("if"):
                    break
                elts.append(self.parse_or_pattern())
            return Node("pat_seq", first.line, elts=elts)
        return first

    def parse_or_pattern(self):
        first = self.parse_pattern_atom()
        if self.at_op("|"):
            alts = [first]
            while self.accept_op("|"):
                alts.append(self.parse_pattern_atom())
            first = Node("pat_or", first.line, alts=alts)
        if self.at_name("as"):
            self.advance()
            name = self.expect_name().value
            return Node("pat_as", first.line, pattern=first, name=name)
        return first

    def parse_pattern_atom(self):
        tok = self.peek()
        if tok.kind == "NUMBER":
            self.advance()
            return Node("pat_literal", tok.line,
                        value=Node("const", tok.line, value=tok.value))
        if tok.kind == "STRING":
            node = self.parse_atom()
            return Node("pat_literal", tok.line, value=node)
        if tok.kind == "OP" and tok.value in ("-", "+"):
            self.advance()
            num = self.peek()
            if num.kind != "NUMBER":
                self.error("expected a number after %r in pattern"
                           % tok.value)
            self.advance()
            value = -num.value if tok.value == "-" else num.value
            return Node("pat_literal", tok.line,
                        value=Node("const", tok.line, value=value))
        if tok.kind == "OP" and tok.value == "*":
            self.advance()
            name = self.expect_name().value
            return Node("pat_star", tok.line,
                        name=None if name == "_" else name)
        if tok.kind == "OP" and tok.value in ("[", "("):
            opening = tok.value
            closing = "]" if opening == "[" else ")"
            self.advance()
            elts = []
            saw_comma = False
            while not self.at_op(closing):
                elts.append(self.parse_or_pattern())
                if not self.accept_op(","):
                    break
                saw_comma = True
            self.expect_op(closing)
            if opening == "(" and len(elts) == 1 and not saw_comma:
                # (pattern) is grouping; (pattern,) is a 1-sequence.
                return elts[0]
            return Node("pat_seq", tok.line, elts=elts)
        if tok.kind == "OP" and tok.value == "{":
            return self.parse_mapping_pattern()
        if tok.kind == "NAME":
            if tok.value in ("True", "False", "None"):
                self.advance()
                value = {"True": True, "False": False,
                         "None": None}[tok.value]
                return Node("pat_literal", tok.line,
                            value=Node("const", tok.line, value=value))
            if tok.value in KEYWORDS:
                self.error("unexpected keyword %r in pattern" % tok.value)
            self.advance()
            expr = Node("name", tok.line, id=tok.value)
            dotted = False
            while self.accept_op("."):
                dotted = True
                expr = Node("attr", tok.line, value=expr,
                            attr=self.expect_name().value)
            if self.at_op("("):
                return self.parse_class_pattern(expr, tok.line)
            if dotted:
                return Node("pat_value", tok.line, value=expr)
            if tok.value == "_":
                return Node("pat_wildcard", tok.line)
            return Node("pat_capture", tok.line, name=tok.value)
        self.error("unexpected %r in pattern" % (tok.value,))

    def parse_mapping_pattern(self):
        tok = self.advance()  # {
        items = []
        rest = None
        while not self.at_op("}"):
            if self.accept_op("**"):
                rest = self.expect_name().value
            else:
                key = self.parse_pattern_key()
                self.expect_op(":")
                items.append((key, self.parse_or_pattern()))
            if not self.accept_op(","):
                break
        self.expect_op("}")
        return Node("pat_map", tok.line, items=items,
                    rest=None if rest == "_" else rest)

    def parse_pattern_key(self):
        tok = self.peek()
        if tok.kind == "STRING":
            return self.parse_atom()
        if tok.kind == "NUMBER":
            self.advance()
            return Node("const", tok.line, value=tok.value)
        if tok.kind == "OP" and tok.value in ("-", "+"):
            self.advance()
            num = self.peek()
            if num.kind != "NUMBER":
                self.error("expected a number in mapping pattern key")
            self.advance()
            value = -num.value if tok.value == "-" else num.value
            return Node("const", tok.line, value=value)
        if tok.kind == "NAME":
            self.advance()
            expr = Node("name", tok.line, id=tok.value)
            while self.accept_op("."):
                expr = Node("attr", tok.line, value=expr,
                            attr=self.expect_name().value)
            return expr
        self.error("unexpected %r in mapping pattern key" % (tok.value,))

    def parse_class_pattern(self, cls_expr, line):
        self.expect_op("(")
        pos = []
        kw = []
        while not self.at_op(")"):
            if (self.peek().kind == "NAME"
                    and self.peek().value not in KEYWORDS
                    and self.peek(1).kind == "OP"
                    and self.peek(1).value == "="):
                name = self.advance().value
                self.advance()
                kw.append((name, self.parse_or_pattern()))
            else:
                if kw:
                    self.error("positional pattern after keyword pattern")
                pos.append(self.parse_or_pattern())
            if not self.accept_op(","):
                break
        self.expect_op(")")
        return Node("pat_class", line, cls=cls_expr, pos=pos, kw=kw)

    # -- expressions ---------------------------------------------------------
    def parse_expression(self):
        tok = self.peek()
        if (tok.kind == "NAME" and tok.value not in KEYWORDS
                and self.peek(1).kind == "OP"
                and self.peek(1).value == ":="):
            # Walrus: name := value (usually parenthesised, like CPython
            # requires in most positions; we are a little more permissive).
            self.advance()
            self.advance()
            return Node("namedexpr", tok.line, target=tok.value,
                        value=self.parse_expression())
        if self.at_name("yield"):
            tok = self.advance()
            if self.accept_name("from"):
                return Node("yieldfrom", tok.line,
                            value=self.parse_expression())
            if self.at_kind("NEWLINE", "SEMI", "EOF", "DEDENT") or \
                    self.at_op(")", "]", "}", ":", ","):
                return Node("yield", tok.line, value=None)
            return Node("yield", tok.line,
                        value=self.parse_expression_list())
        if self.at_name("lambda"):
            tok = self.advance()
            params = {"posonly": [], "args": [], "defaults": {},
                      "vararg": None, "kwonly": [], "kwdefaults": {},
                      "kwarg": None, "annotations": {}}
            seen_star = False
            while not self.at_op(":"):
                if self.accept_op("**"):
                    params["kwarg"] = self.expect_name().value
                elif self.accept_op("*"):
                    seen_star = True
                    if self.peek().kind == "NAME":
                        params["vararg"] = self.advance().value
                else:
                    name = self.expect_name().value
                    default = None
                    if self.accept_op("="):
                        default = self.parse_expression()
                    if seen_star:
                        params["kwonly"].append(name)
                        if default is not None:
                            params["kwdefaults"][name] = default
                    else:
                        params["args"].append(name)
                        if default is not None:
                            params["defaults"][name] = default
                if not self.accept_op(","):
                    break
            self.expect_op(":")
            body = [Node("return", tok.line, value=self.parse_expression())]
            return Node("lambda", tok.line, params=params, body=body)
        expr = self.parse_or()
        if self.at_name("if"):
            tok = self.advance()
            test = self.parse_or()
            self.expect_name("else")
            orelse = self.parse_expression()
            return Node("ifexp", tok.line, test=test, body=expr,
                        orelse=orelse)
        return expr

    def parse_or(self):
        expr = self.parse_and()
        while self.at_name("or"):
            tok = self.advance()
            expr = Node("boolop", tok.line, op="or", left=expr,
                        right=self.parse_and())
        return expr

    def parse_and(self):
        expr = self.parse_not()
        while self.at_name("and"):
            tok = self.advance()
            expr = Node("boolop", tok.line, op="and", left=expr,
                        right=self.parse_not())
        return expr

    def parse_not(self):
        if self.at_name("not"):
            tok = self.advance()
            return Node("unary", tok.line, op="not",
                        operand=self.parse_not())
        return self.parse_comparison()

    def parse_comparison(self):
        expr = self.parse_bitor()
        ops = []
        comparators = []
        while True:
            tok = self.peek()
            if tok.kind == "OP" and tok.value in ("==", "!=", "<", "<=",
                                                  ">", ">="):
                self.advance()
                ops.append(tok.value)
            elif self.at_name("in"):
                self.advance()
                ops.append("in")
            elif self.at_name("is"):
                self.advance()
                if self.accept_name("not"):
                    ops.append("is not")
                else:
                    ops.append("is")
            elif self.at_name("not") and self.peek(1).value == "in":
                self.advance()
                self.advance()
                ops.append("not in")
            else:
                break
            comparators.append(self.parse_bitor())
        if ops:
            return Node("compare", expr.line, left=expr, ops=ops,
                        comparators=comparators)
        return expr

    def _binary_level(self, sub, ops):
        expr = sub()
        while self.at_op(*ops):
            tok = self.advance()
            expr = Node("binop", tok.line, op=tok.value, left=expr,
                        right=sub())
        return expr

    def parse_bitor(self):
        return self._binary_level(self.parse_bitxor, ("|",))

    def parse_bitxor(self):
        return self._binary_level(self.parse_bitand, ("^",))

    def parse_bitand(self):
        return self._binary_level(self.parse_shift, ("&",))

    def parse_shift(self):
        return self._binary_level(self.parse_arith, ("<<", ">>"))

    def parse_arith(self):
        return self._binary_level(self.parse_term, ("+", "-"))

    def parse_term(self):
        return self._binary_level(self.parse_factor,
                                  ("*", "@", "/", "//", "%"))

    def parse_factor(self):
        if self.at_op("+", "-", "~"):
            tok = self.advance()
            return Node("unary", tok.line, op=tok.value,
                        operand=self.parse_factor())
        return self.parse_power()

    def parse_power(self):
        if self.at_name("await"):
            # await binds to the primary after it, tighter than **:
            # await f() ** 2 means (await f()) ** 2, like CPython.
            tok = self.advance()
            expr = Node("await", tok.line, value=self.parse_postfix())
        else:
            expr = self.parse_postfix()
        if self.at_op("**"):
            tok = self.advance()
            expr = Node("binop", tok.line, op="**", left=expr,
                        right=self.parse_factor())
        return expr

    def parse_postfix(self):
        expr = self.parse_atom()
        while True:
            tok = self.peek()
            if tok.kind == "OP" and tok.value == ".":
                self.advance()
                name = self.expect_name().value
                expr = Node("attr", tok.line, value=expr, attr=name)
            elif tok.kind == "OP" and tok.value == "(":
                args, kwargs = self.parse_call_args()
                expr = Node("call", tok.line, func=expr, args=args,
                            kwargs=kwargs)
            elif tok.kind == "OP" and tok.value == "[":
                self.advance()
                index = self.parse_subscript()
                self.expect_op("]")
                expr = Node("subscript", tok.line, value=expr, slice=index)
            else:
                return expr

    def parse_call_args(self):
        self.expect_op("(")
        args = []
        kwargs = []
        while not self.at_op(")"):
            if self.accept_op("**"):
                kwargs.append((None, self.parse_expression()))
            elif self.accept_op("*"):
                args.append(Node("starred", self.peek().line,
                                 value=self.parse_expression()))
            elif (self.peek().kind == "NAME"
                  and self.peek().value not in KEYWORDS
                  and self.peek(1).kind == "OP"
                  and self.peek(1).value == "="):
                name = self.advance().value
                self.advance()
                kwargs.append((name, self.parse_expression()))
            else:
                arg = self.parse_expression()
                if self._at_comp_for():
                    arg = self.parse_comprehension(arg, "genexp")
                args.append(arg)
            if not self.accept_op(","):
                break
        self.expect_op(")")
        return args, kwargs

    def parse_subscript(self):
        parts = []
        while True:
            if self.at_op(":"):
                lower = None
            else:
                lower = self.parse_expression()
            if self.accept_op(":"):
                upper = None
                step = None
                if not self.at_op(":", ",", "]"):
                    upper = self.parse_expression()
                if self.accept_op(":"):
                    if not self.at_op(",", "]"):
                        step = self.parse_expression()
                parts.append(Node("slice", self.peek().line, lower=lower,
                                  upper=upper, step=step))
            else:
                parts.append(lower)
            if not self.accept_op(","):
                break
            if self.at_op("]"):
                break
        if len(parts) == 1:
            return parts[0]
        return Node("tuple", parts[0].line, elts=parts)

    def _at_comp_for(self):
        if self.at_name("for"):
            return True
        return self.at_name("async") and self.peek(1).kind == "NAME" \
            and self.peek(1).value == "for"

    def parse_comprehension(self, elt, kind):
        generators = []
        while self._at_comp_for():
            is_async = bool(self.accept_name("async"))
            tok = self.advance()  # for
            target = self.parse_target_list()
            self.expect_name("in")
            # The iterable binds looser than 'if' of the comprehension:
            # parse an or-expression so a following 'if' is a filter.
            iterable = self.parse_or()
            ifs = []
            while self.at_name("if"):
                self.advance()
                ifs.append(self.parse_or())
            generators.append(Node("generator", tok.line, target=target,
                                   iter=iterable, ifs=ifs,
                                   is_async=is_async))
        return Node(kind, elt.line, elt=elt, generators=generators)

    def parse_atom(self):
        tok = self.peek()
        if tok.kind == "NUMBER":
            self.advance()
            return Node("const", tok.line, value=tok.value)
        if tok.kind == "STRING":
            parts = []
            while self.peek().kind == "STRING":
                value = self.advance().value
                if isinstance(value, tuple) and value[0] == "f":
                    parts.append(self.parse_fstring(value[1], tok.line))
                else:
                    parts.append(Node("const", tok.line, value=value))
            if len(parts) == 1:
                return parts[0]
            return Node("joinstr", tok.line, parts=parts)
        if tok.kind == "NAME":
            if tok.value in ("True", "False", "None"):
                self.advance()
                value = {"True": True, "False": False, "None": None}[tok.value]
                return Node("const", tok.line, value=value)
            if tok.value in KEYWORDS:
                self.error("unexpected keyword %r" % tok.value)
            self.advance()
            return Node("name", tok.line, id=tok.value)
        if tok.kind == "OP":
            if tok.value == "...":
                self.advance()
                return Node("const", tok.line, value=Ellipsis)
            if tok.value == "(":
                self.advance()
                if self.accept_op(")"):
                    return Node("tuple", tok.line, elts=[])
                if self.accept_op("*"):
                    first = Node("starred", tok.line,
                                 value=self.parse_expression())
                else:
                    first = self.parse_expression()
                if self._at_comp_for():
                    node = self.parse_comprehension(first, "genexp")
                    self.expect_op(")")
                    return node
                if self.accept_op(","):
                    elts = [first]
                    while not self.at_op(")"):
                        if self.accept_op("*"):
                            elts.append(Node(
                                "starred", tok.line,
                                value=self.parse_expression()))
                        else:
                            elts.append(self.parse_expression())
                        if not self.accept_op(","):
                            break
                    self.expect_op(")")
                    return Node("tuple", tok.line, elts=elts)
                self.expect_op(")")
                return first
            if tok.value == "[":
                self.advance()
                if self.accept_op("]"):
                    return Node("list", tok.line, elts=[])
                if self.accept_op("*"):
                    first = Node("starred", tok.line,
                                 value=self.parse_expression())
                else:
                    first = self.parse_expression()
                if self._at_comp_for():
                    node = self.parse_comprehension(first, "listcomp")
                    self.expect_op("]")
                    return node
                elts = [first]
                while self.accept_op(","):
                    if self.at_op("]"):
                        break
                    if self.accept_op("*"):
                        elts.append(Node("starred", tok.line,
                                         value=self.parse_expression()))
                    else:
                        elts.append(self.parse_expression())
                self.expect_op("]")
                return Node("list", tok.line, elts=elts)
            if tok.value == "{":
                return self.parse_dict_or_set()
            if tok.value == "*":
                self.advance()
                return Node("starred", tok.line,
                            value=self.parse_expression())
        self.error("unexpected %r" % (tok.value,))

    def parse_dict_or_set(self):
        tok = self.advance()  # {
        if self.accept_op("}"):
            return Node("dict", tok.line, keys=[], values=[])
        if self.accept_op("**"):
            first_key = None
            first_value = self.parse_expression()
            is_dict = True
        else:
            first = self.parse_expression()
            if self.accept_op(":"):
                first_key = first
                first_value = self.parse_expression()
                is_dict = True
            else:
                first_key = first
                first_value = None
                is_dict = False
        if self._at_comp_for():
            if is_dict:
                elt = Node("dictelt", tok.line, key=first_key,
                           value=first_value)
                node = self.parse_comprehension(elt, "dictcomp")
            else:
                node = self.parse_comprehension(first_key, "setcomp")
            self.expect_op("}")
            return node
        if is_dict:
            keys = [first_key]
            values = [first_value]
            while self.accept_op(","):
                if self.at_op("}"):
                    break
                if self.accept_op("**"):
                    keys.append(None)
                    values.append(self.parse_expression())
                else:
                    keys.append(self.parse_expression())
                    self.expect_op(":")
                    values.append(self.parse_expression())
            self.expect_op("}")
            return Node("dict", tok.line, keys=keys, values=values)
        elts = [first_key]
        while self.accept_op(","):
            if self.at_op("}"):
                break
            if self.accept_op("*"):
                elts.append(Node("starred", tok.line,
                                 value=self.parse_expression()))
            else:
                elts.append(self.parse_expression())
        self.expect_op("}")
        return Node("set", tok.line, elts=elts)

    def _skip_quoted(self, raw, i):
        """Index just past the string literal starting at raw[i]
        (a quote, or a prefix like f/r/b before one), so braces
        and colons inside it are not mistaken for f-string
        structure.  Returns i unchanged when no string starts
        there."""
        j = i
        while j < len(raw) and raw[j] in "fFrRbB":
            j += 1
        if j >= len(raw) or raw[j] not in "\"'":
            return i
        quote = raw[j]
        if raw[j:j + 3] == quote * 3:
            end = j + 3
            while end < len(raw):
                if raw[end] == "\\":
                    end += 2
                elif raw[end:end + 3] == quote * 3:
                    return end + 3
                else:
                    end += 1
            return len(raw)
        end = j + 1
        while end < len(raw):
            if raw[end] == "\\":
                end += 2
            elif raw[end] == quote:
                return end + 1
            else:
                end += 1
        return len(raw)

    def parse_fstring(self, raw, line):
        """Turn f-string raw text into a joinstr node, parsing {expr} parts
        with our own lexer/parser."""
        parts = []
        buf = []
        i = 0
        while i < len(raw):
            ch = raw[i]
            if ch == "{" and raw[i + 1:i + 2] == "{":
                buf.append("{")
                i += 2
            elif ch == "}" and raw[i + 1:i + 2] == "}":
                buf.append("}")
                i += 2
            elif ch == "{":
                if buf:
                    parts.append(Node(
                        "const", line,
                        value=_decode_escapes("".join(buf), line,
                                              self.filename)))
                    buf = []
                depth = 1
                j = i + 1
                while j < len(raw) and depth:
                    skipped = self._skip_quoted(raw, j)
                    if skipped != j:
                        j = skipped
                        continue
                    if raw[j] == "{":
                        depth += 1
                    elif raw[j] == "}":
                        depth -= 1
                    j += 1
                inner = raw[i + 1:j - 1]
                parts.append(self._parse_fstring_field(inner, line))
                i = j
            else:
                buf.append(ch)
                i += 1
        if buf:
            parts.append(Node("const", line,
                              value=_decode_escapes("".join(buf), line,
                                                    self.filename)))
        if not parts:
            return Node("const", line, value="")
        if len(parts) == 1:
            return parts[0]
        return Node("joinstr", line, parts=parts)

    def _parse_fstring_field(self, inner, line):
        # Split expr [=] [!conversion] [:format-spec] at top
        # level.  The debug "=" (f"{x=}") prints the expression
        # text as written, spaces included, then the value --
        # repr() by default, unless a conversion or a format
        # spec (even an empty one after ":") says otherwise.
        depth = 0
        idx = 0
        while idx < len(inner):
            skipped = self._skip_quoted(inner, idx)
            if skipped != idx:
                idx = skipped
                continue
            ch = inner[idx]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif depth == 0 and ch == "=" and \
                    inner[idx - 1:idx] not in ("=", "<", ">", "!", ":") \
                    and inner[idx + 1:idx + 2] != "=":
                rest = idx + 1
                while rest < len(inner) and inner[rest] in " \t":
                    rest += 1
                prefix = inner[:rest]
                conversion, spec = self._fstring_tail(inner, rest,
                                                      line)
                return self._fstring_value(inner[:idx], conversion,
                                           spec, line, prefix)
            elif depth == 0 and ch == ":" and \
                    inner[idx + 1:idx + 2] != "=":
                return self._fstring_value(inner[:idx], None,
                                           inner[idx + 1:], line)
            elif depth == 0 and ch == "!" and \
                    inner[idx + 1:idx + 2] in ("r", "s", "a"):
                conversion = inner[idx + 1]
                _conv, spec = self._fstring_tail(inner, idx + 2,
                                                 line, conversion)
                return self._fstring_value(inner[:idx], conversion,
                                           spec, line)
            idx += 1
        return self._fstring_value(inner, None, None, line)

    def _fstring_tail(self, inner, idx, line, conversion=None):
        """[!conversion] [:format-spec] from idx; returns
        (conversion, spec) with spec None when no colon."""
        while idx < len(inner) and inner[idx] in " \t":
            idx += 1
        if idx >= len(inner):
            return conversion, None
        if inner[idx] == "!" and conversion is None:
            if inner[idx + 1:idx + 2] not in ("r", "s", "a"):
                self.error("SyntaxError: f-string: missing "
                           "conversion character")
            return self._fstring_tail(inner, idx + 2, line,
                                      inner[idx + 1])
        if inner[idx] == ":":
            return conversion, inner[idx + 1:]
        self.error("SyntaxError: f-string: expecting '!', or ':', "
                   "or '}'")

    def _fstring_value(self, expr_src, conversion, spec, line,
                       debug_prefix=None):
        tokens = Lexer(expr_src.strip(), self.filename).tokenize()
        sub = Parser(tokens, self.filename)
        expr = sub.parse_expression()
        if debug_prefix is not None and conversion is None and \
                spec is None:
            conversion = "r"
        spec_node = None
        if spec:
            spec_node = self.parse_fstring(spec, line)
        formatted = Node("formatted", line, value=expr,
                         conversion=conversion, spec=spec_node)
        if debug_prefix is not None:
            return Node("joinstr", line, parts=[
                Node("const", line, value=debug_prefix), formatted])
        return formatted


def parse(source, filename="<pyroboros>"):
    tokens = Lexer(source, filename).tokenize()
    tree = Parser(tokens, filename).parse_program()
    _mangle_tree(tree)
    return tree


# --------------------------------------------------------------------------
# Runtime objects
# --------------------------------------------------------------------------

class Env:
    __slots__ = ("vars", "parent", "global_names", "nonlocal_names",
                 "is_comprehension", "local_names", "is_class",
                 "qualname_prefix", "class_cell",
                 "future_annotations")

    def __init__(self, parent=None):
        self.vars = {}
        self.parent = parent
        self.global_names = set()
        self.nonlocal_names = set()
        self.is_comprehension = False
        # For a function env: every name bound anywhere in the body.
        # Reading one before it is bound is UnboundLocalError, even
        # when an outer scope has the same name (like CPython).
        self.local_names = None
        self.is_class = False
        # Prefix for __qualname__ of defs/classes created directly
        # in this scope: "" at module level, "f.<locals>." inside
        # a function, "C." inside a class body.
        self.qualname_prefix = ""
        # For a class-body Env: the class being built, once it
        # exists.  Methods read it as the implicit __class__
        # cell (zero-argument super() uses owner_class instead).
        self.class_cell = None
        # from __future__ import annotations in this module:
        # annotations are stored as strings, not evaluated.
        self.future_annotations = False

    def root(self):
        env = self
        while env.parent is not None:
            env = env.parent
        return env

    def find_env(self, name):
        env = self
        while env is not None:
            if name in env.vars:
                return env
            env = env.parent
        return None


def _contains_kind(body, kinds):
    """True if body uses one of kinds (not counting nested def/class)."""

    def walk(value):
        if isinstance(value, Node):
            if value.kind in kinds:
                return True
            if value.kind in ("def", "class", "lambda"):
                return False
            return walk(list(value.fields.values()))
        if isinstance(value, (list, tuple)):
            for item in value:
                if walk(item):
                    return True
            return False
        if isinstance(value, dict):
            return walk(list(value.values()))
        return False

    return walk(body)


def _contains_yield(body):
    return _contains_kind(body, ("yield", "yieldfrom"))


def _docstring_of(body):
    """The docstring of a function/class/module body: a string
    literal as the first statement, else None, like CPython."""
    if isinstance(body, list) and body:
        stmt = body[0]
        if stmt.kind == "expr" and stmt.value.kind == "const" \
                and isinstance(stmt.value.value, str):
            return stmt.value.value
    return None


def _target_names(target, out):
    """Names bound by an assignment/for/comprehension target."""
    if target.kind == "name":
        out.add(target.id)
    elif target.kind in ("tuple", "list"):
        for elt in target.elts:
            _target_names(
                elt.value if elt.kind == "starred" else elt, out)
    elif target.kind == "starred":
        _target_names(target.value, out)


def _analyze_scope(body, params):
    """Names bound in one function body, plus global/nonlocal names.

    Mirrors CPython's compile-time scoping: a name assigned anywhere
    in the body is local everywhere in it.  Nested def/class/lambda
    bodies are their own scope (only their decorators, defaults and
    bases run here); comprehension targets belong to the
    comprehension, but a walrus inside one binds here.
    """
    bound = set()
    global_names = set()
    nonlocal_names = set()
    if params:
        bound.update(params["posonly"])
        bound.update(params["args"])
        bound.update(params["kwonly"])
        if params["vararg"]:
            bound.add(params["vararg"])
        if params["kwarg"]:
            bound.add(params["kwarg"])

    def bind_target(target):
        if target.kind == "name":
            bound.add(target.id)
        elif target.kind in ("tuple", "list"):
            for elt in target.elts:
                bind_target(elt)
        elif target.kind == "starred":
            bind_target(target.value)

    def bind_pattern(pattern):
        kind = pattern.kind
        if kind == "pat_capture":
            bound.add(pattern.name)
        elif kind == "pat_star":
            if pattern.name:
                bound.add(pattern.name)
        elif kind == "pat_as":
            bind_pattern(pattern.pattern)
            if pattern.name and pattern.name != "_":
                bound.add(pattern.name)
        elif kind == "pat_seq":
            for elt in pattern.elts:
                bind_pattern(elt)
        elif kind == "pat_or":
            for alt in pattern.alts:
                bind_pattern(alt)
        elif kind == "pat_map":
            for _key, sub in pattern.items:
                bind_pattern(sub)
            if pattern.rest:
                bound.add(pattern.rest)
        elif kind == "pat_class":
            for sub in pattern.pos:
                bind_pattern(sub)
            for _attr, sub in pattern.kw:
                bind_pattern(sub)

    def walk(value, in_comp=False):
        if isinstance(value, (list, tuple)):
            for item in value:
                walk(item, in_comp)
            return
        if isinstance(value, dict):
            for item in value.values():
                walk(item, in_comp)
            return
        if not isinstance(value, Node):
            return
        kind = value.kind
        if kind == "def":
            bound.add(getattr(value, "bind_name", value.name))
            walk(value.decorators, in_comp)
            walk(list(value.params["defaults"].values()), in_comp)
            walk(list(value.params["kwdefaults"].values()), in_comp)
            # Annotations run here (in the type-parameter scope
            # for a generic def); a walrus in one binds here.
            walk(list(value.params.get("annotations", {}).values()),
                 in_comp)
            walk(getattr(value, "return_annotation", None), in_comp)
            return
        if kind == "typealias":
            # The value is lazy (its own scope); only the name
            # binds here.
            bound.add(getattr(value, "bind_name", value.name))
            return
        if kind == "class":
            bound.add(getattr(value, "bind_name", value.name))
            walk(value.decorators, in_comp)
            walk(value.bases, in_comp)
            walk(list(getattr(value, "keywords", {}).values()), in_comp)
            return
        if kind == "lambda":
            walk(list(value.params["defaults"].values()), in_comp)
            walk(list(value.params["kwdefaults"].values()), in_comp)
            return
        if kind in ("listcomp", "setcomp", "dictcomp", "genexp"):
            walk(value.elt, True)
            walk(value.generators, True)
            return
        if kind == "generator":
            walk(value.iter, in_comp)
            walk(value.ifs, in_comp)
            return
        if kind == "assign":
            for target in value.targets:
                bind_target(target)
            walk(value.targets, in_comp)
            walk(value.value, in_comp)
            return
        if kind == "augassign":
            bind_target(value.target)
            walk(value.target, in_comp)
            walk(value.value, in_comp)
            return
        if kind == "annassign":
            bound.add(value.target)
            walk(value.annotation, in_comp)
            walk(value.value, in_comp)
            return
        if kind in ("for", "asyncfor"):
            bind_target(value.target)
            walk(value.target, in_comp)
            walk(value.iter, in_comp)
            walk(value.body, in_comp)
            walk(value.orelse, in_comp)
            return
        if kind == "with":
            for context, target in value.items:
                walk(context, in_comp)
                if target is not None:
                    bind_target(target)
                    walk(target, in_comp)
            walk(value.body, in_comp)
            return
        if kind == "try":
            walk(value.body, in_comp)
            for handler in value.handlers:
                walk(handler.type, in_comp)
                if handler.name:
                    bound.add(handler.name)
                walk(handler.body, in_comp)
            walk(value.orelse, in_comp)
            walk(value.finalbody, in_comp)
            return
        if kind == "import":
            for entry in value.names:
                bound.add(entry[2] if len(entry) > 2
                          else entry[1] or entry[0].split(".")[0])
            return
        if kind == "fromimport":
            if not value.star:
                for entry in value.names:
                    bound.add(entry[2] if len(entry) > 2
                              else entry[1] or entry[0])
            return
        if kind == "match":
            walk(value.subject, in_comp)
            for case in value.cases:
                bind_pattern(case.pattern)
                walk(case.pattern, in_comp)
                walk(case.guard, in_comp)
                walk(case.body, in_comp)
            return
        if kind == "del":
            for target in value.targets:
                bind_target(target)
            walk(value.targets, in_comp)
            return
        if kind == "global":
            global_names.update(value.names)
            return
        if kind == "nonlocal":
            nonlocal_names.update(value.names)
            return
        if kind == "namedexpr":
            bound.add(value.target)
            walk(value.value, in_comp)
            return
        walk(list(value.fields.values()), in_comp)

    walk(body)
    local_names = bound - global_names - nonlocal_names
    return local_names, global_names, nonlocal_names


def _collect_refs(value, comp_bound, subtract, out):
    """Names a scope body reads from outside itself.

    Direct name loads are collected unless a comprehension target
    or the ``subtract`` set (a class body's own names, which only
    code directly in the class body can see) covers them.  A
    nested def/lambda/class contributes its own free names whole:
    they skip this scope's bindings exactly like CPython (a method
    cannot see the class namespace, a closure reads the enclosing
    function's cell).  Decorators, defaults and bases are read in
    this scope, so they are collected with the same rules.
    """
    if isinstance(value, (list, tuple)):
        for item in value:
            _collect_refs(item, comp_bound, subtract, out)
        return
    if isinstance(value, dict):
        for item in value.values():
            _collect_refs(item, comp_bound, subtract, out)
        return
    if not isinstance(value, Node):
        return
    kind = value.kind
    if kind == "name":
        if value.id not in comp_bound and value.id not in subtract:
            out.add(value.id)
        return
    if kind in ("def", "lambda"):
        # A lambda inside a comprehension reads the comprehension
        # targets from that scope, not from outside it.
        out.update(_free_names(value) - comp_bound)
        _collect_refs(getattr(value, "decorators", []),
                      comp_bound, subtract, out)
        _collect_refs(list(value.params["defaults"].values()),
                      comp_bound, subtract, out)
        _collect_refs(list(value.params["kwdefaults"].values()),
                      comp_bound, subtract, out)
        # Annotations read the type parameters (supplied by the
        # type scope) plus whatever else they name here.
        type_names = _type_param_names(value)
        ann_refs = set()
        _collect_refs(
            list(value.params.get("annotations", {}).values()),
            comp_bound, subtract, ann_refs)
        _collect_refs(getattr(value, "return_annotation", None),
                      comp_bound, subtract, ann_refs)
        out.update(ann_refs - type_names)
        return
    if kind == "class":
        out.update(_class_free_names(value) - comp_bound)
        _collect_refs(value.decorators, comp_bound, subtract, out)
        # Bases and keyword values run in the type-parameter
        # scope for a generic class.
        type_names = _type_param_names(value)
        base_refs = set()
        _collect_refs(value.bases, comp_bound, subtract, base_refs)
        _collect_refs(list(getattr(value, "keywords", {}).values()),
                      comp_bound, subtract, base_refs)
        out.update(base_refs - type_names)
        return
    if kind == "typealias":
        # The value is lazy, but it closes over this scope, so
        # the names it reads (minus its own type parameters and
        # its own name, which is bound by then) are references.
        refs = set()
        _collect_refs(value.value, comp_bound, subtract, refs)
        refs.difference_update(_type_param_names(value))
        refs.discard(getattr(value, "bind_name", value.name))
        out.update(refs - comp_bound)
        return
    if kind in ("listcomp", "setcomp", "dictcomp", "genexp"):
        # Only the outermost iterable reads this scope; everything
        # else runs in the comprehension's own scope, which cannot
        # see a class namespace either.
        _collect_refs(value.generators[0].iter, comp_bound,
                      subtract, out)
        targets = set()
        for gen in value.generators:
            _target_names(gen.target, targets)
        inner_bound = comp_bound | targets
        for gen in value.generators[1:]:
            _collect_refs(gen.iter, inner_bound, (), out)
        for gen in value.generators:
            _collect_refs(gen.ifs, inner_bound, (), out)
        _collect_refs(value.elt, inner_bound, (), out)
        return
    _collect_refs(list(value.fields.values()), comp_bound,
                  subtract, out)


def _type_param_names(node):
    return {name for _kind, name, _bound
            in getattr(node, "type_params", None) or ()}


def _free_names(node):
    """Names a def/lambda reads from an enclosing function scope."""
    local_names, global_names, nonlocal_names = _analyze_scope(
        node.body, node.params)
    refs = set()
    _collect_refs(node.body, frozenset(), (), refs)
    return ((refs - local_names - global_names)
            | nonlocal_names) - _type_param_names(node)


def _class_free_names(node):
    """Names a class body (and its methods) read from outside."""
    local_names, global_names, nonlocal_names = _analyze_scope(
        node.body, None)
    refs = set()
    _collect_refs(node.body, frozenset(), local_names, refs)
    return ((refs - global_names)
            | nonlocal_names) - _type_param_names(node)


def _true_freevars(func):
    """The function's real free variables (co_freevars): names
    it reads from an enclosing function/comprehension scope.
    func.free_names is wider -- every name read from outside,
    globals and builtins included -- because capture analysis
    intersects it with each enclosing scope's locals."""
    enclosing = set()
    env = func.closure
    while env is not None and env.parent is not None:
        if not env.is_class and env.local_names:
            enclosing.update(env.local_names)
        env = env.parent
    free = (set(func.free_names) & enclosing) \
        | set(func.nonlocal_names)
    if func.owner_class is not None and (
            "__class__" in func.free_names
            or "super" in func.free_names):
        free.add("__class__")
    return tuple(sorted(free))


def _code_names(func):
    """co_names for a function: attribute names and global /
    builtin name loads in its own body (nested scopes have
    their own code objects; their decorators, defaults and
    bases run here), in first-use order."""
    bound = set(func.local_names or ()) \
        | set(_true_freevars(func)) | set(func.nonlocal_names)
    names = []

    def add(name):
        if name not in names:
            names.append(name)

    def walk(value):
        if isinstance(value, (list, tuple)):
            for item in value:
                walk(item)
            return
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
            return
        if not isinstance(value, Node):
            return
        kind = value.kind
        if kind == "name":
            if value.id not in bound:
                add(value.id)
            return
        if kind == "attr":
            walk(value.value)
            add(value.attr)
            return
        if kind in ("def", "lambda"):
            walk(getattr(value, "decorators", []))
            walk(list(value.params["defaults"].values()))
            walk(list(value.params["kwdefaults"].values()))
            return
        if kind == "class":
            walk(value.decorators)
            walk(value.bases)
            walk(list(getattr(value, "keywords", {}).values()))
            return
        if kind == "genexp":
            # Its own code object; only the outermost iterable
            # runs in this scope.
            walk(value.generators[0].iter)
            return
        walk(list(value.fields.values()))

    walk(func.body)
    return tuple(names)


def _genexp_refs(node):
    """Names a generator expression reads from the enclosing
    scope, plus its target names.  The outermost iterable runs
    in the enclosing scope itself, so it contributes nothing;
    everything else (later iterables, conditions, the element)
    runs in the genexp's own scope, whose targets shadow
    same-named enclosing locals."""
    targets = set()
    for gen in node.generators:
        _target_names(gen.target, targets)
    refs = set()
    for gen in node.generators[1:]:
        _collect_refs(gen.iter, targets, (), refs)
    for gen in node.generators:
        _collect_refs(gen.ifs, targets, (), refs)
    _collect_refs(node.elt, targets, (), refs)
    return refs, targets


def _walrus_targets(value, out):
    """Walrus targets that bind the containing function scope.

    A walrus inside a comprehension binds the containing scope
    (PEP 572), even through nested comprehensions and generator
    expressions, but a lambda/def/class body is its own scope --
    only its defaults/decorators/bases run here.  A nested
    comprehension's outermost iterable is not descended into:
    CPython rejects a walrus there outright, and the compiler
    falls back to the tree-walker for it."""
    if isinstance(value, (list, tuple)):
        for item in value:
            _walrus_targets(item, out)
        return
    if isinstance(value, dict):
        for item in value.values():
            _walrus_targets(item, out)
        return
    if not isinstance(value, Node):
        return
    kind = value.kind
    if kind in ("def", "lambda"):
        _walrus_targets(getattr(value, "decorators", []), out)
        _walrus_targets(list(value.params["defaults"].values()), out)
        _walrus_targets(list(value.params["kwdefaults"].values()),
                        out)
        return
    if kind == "class":
        _walrus_targets(value.decorators, out)
        _walrus_targets(value.bases, out)
        _walrus_targets(
            list(getattr(value, "keywords", {}).values()), out)
        return
    if kind in ("listcomp", "setcomp", "dictcomp", "genexp"):
        _walrus_targets(value.elt, out)
        for gen in value.generators:
            _walrus_targets(gen.ifs, out)
        for gen in value.generators[1:]:
            _walrus_targets(gen.iter, out)
        return
    if kind == "namedexpr":
        out.add(value.target)
        _walrus_targets(value.value, out)
        return
    _walrus_targets(list(value.fields.values()), out)


def _captured_names(body, local_names):
    """Locals of one function that a nested def/lambda/class
    captures, plus whether the body creates a function at all.

    Captured locals cannot live in a plain slot: the nested
    function (or a method of the nested class, or the class body
    itself) must see later writes -- and its nonlocal writes
    must be seen here -- so they live in a shared cell Env
    instead.
    """
    captured = set()
    makes_functions = []

    def walk(value, comp_bound=frozenset()):
        if isinstance(value, (list, tuple)):
            for item in value:
                walk(item, comp_bound)
            return
        if isinstance(value, dict):
            for item in value.values():
                walk(item, comp_bound)
            return
        if not isinstance(value, Node):
            return
        if value.kind in ("def", "lambda"):
            makes_functions.append(True)
            # A lambda inside a comprehension captures the
            # comprehension targets from that scope; only the
            # rest can be cells of this function.
            captured.update((_free_names(value) - comp_bound)
                            & local_names)
            # Annotations run in this scope too (minus the type
            # parameters, which the type scope supplies), so a
            # local they name is a cell like a default's.
            ann_refs = set()
            _collect_refs(
                list(value.params.get("annotations", {}).values()),
                comp_bound, (), ann_refs)
            _collect_refs(getattr(value, "return_annotation", None),
                          comp_bound, (), ann_refs)
            captured.update((ann_refs - _type_param_names(value)
                             - comp_bound) & local_names)
            # Decorators and defaults run in this scope and may
            # hold lambdas of their own; the body is a new scope.
            walk(getattr(value, "decorators", []), comp_bound)
            walk(list(value.params["defaults"].values()), comp_bound)
            walk(list(value.params["kwdefaults"].values()),
                 comp_bound)
            return
        if value.kind == "class":
            # The class body runs over the cell Env and its
            # methods close over it, so every enclosing local the
            # body or a method reads is a cell, exactly like a
            # nested def's captures.  Decorators, bases and
            # keywords run in this scope and may hold lambdas.
            makes_functions.append(True)
            captured.update((_class_free_names(value) - comp_bound)
                            & local_names)
            walk(value.decorators, comp_bound)
            walk(value.bases, comp_bound)
            walk(list(getattr(value, "keywords", {}).values()),
                 comp_bound)
            return
        if value.kind == "genexp":
            # A genexp is a lazy nested scope like a lambda: the
            # enclosing locals its element/conditions/later
            # iterables read (and the walrus targets it binds in
            # this scope) must be cells, so it sees later writes
            # and its walrus writes are seen here.  Only the
            # outermost iterable runs in this scope.
            makes_functions.append(True)
            refs, _targets = _genexp_refs(value)
            walrus = set()
            _walrus_targets(value, walrus)
            captured.update(((refs | walrus) - comp_bound)
                            & local_names)
            walk(value.generators[0].iter, comp_bound)
            return
        if value.kind in ("listcomp", "setcomp", "dictcomp"):
            # Only the outermost iterable runs in this scope;
            # the rest runs in the comprehension's own scope,
            # whose targets shadow same-named locals here.
            walk(value.generators[0].iter, comp_bound)
            targets = set()
            for gen in value.generators:
                _target_names(gen.target, targets)
            inner_bound = comp_bound | targets
            for gen in value.generators[1:]:
                walk(gen.iter, inner_bound)
            for gen in value.generators:
                walk(gen.ifs, inner_bound)
            walk(value.elt, inner_bound)
            return
        walk(list(value.fields.values()), comp_bound)

    walk(body)
    return captured, bool(makes_functions)

# --------------------------------------------------------------------------
# Private name mangling (v0.32.0)
#
# CPython mangles every identifier of the form __spam textually
# occurring in a class definition to _ClassName__spam: class
# variables, methods, nested class/def names (the binding only --
# __name__/__qualname__ keep the written name), attribute names,
# bare names, parameters and locals of methods (and of functions
# nested inside them), global/nonlocal names, import aliases,
# except-as / match capture / walrus / annotated-assignment
# targets.  Keyword argument names (calls, class keywords, class
# pattern keywords) and strings are NOT mangled, and neither are
# PEP 695 type parameter names: a load of a type parameter keeps
# its written name unless a binding in the scope shadows it.
# The transform runs once in parse(), so the tree-walker, the
# bytecode compiler and every scope analysis downstream simply
# see the mangled names.  Private __slots__ entries are mangled
# separately in PyClass, where the class name is known even for
# a class built by a type() call.
# --------------------------------------------------------------------------

_MANGLE_LOCAL = threading.local()


def _pattern_capture_names(pattern, out):
    kind = pattern.kind
    if kind == "pat_capture":
        out.add(pattern.name)
    elif kind == "pat_star":
        if pattern.name:
            out.add(pattern.name)
    elif kind == "pat_as":
        _pattern_capture_names(pattern.pattern, out)
        if pattern.name and pattern.name != "_":
            out.add(pattern.name)
    elif kind == "pat_seq":
        for elt in pattern.elts:
            _pattern_capture_names(elt, out)
    elif kind == "pat_or":
        for alt in pattern.alts:
            _pattern_capture_names(alt, out)
    elif kind == "pat_map":
        for _key, sub in pattern.items:
            _pattern_capture_names(sub, out)
        if pattern.rest:
            out.add(pattern.rest)
    elif kind == "pat_class":
        for sub in pattern.pos:
            _pattern_capture_names(sub, out)
        for _attr, sub in pattern.kw:
            _pattern_capture_names(sub, out)


def _mangle_params(params, class_name):
    """Rename a parameter list's private names in place; the
    defaults/kwdefaults/annotations dicts are keyed by the
    written name, so their keys follow."""
    mapping = {}

    def rename(name):
        if name is None:
            return None
        mangled = _mangle_name(class_name, name)
        mapping[name] = mangled
        return mangled

    params["posonly"] = [rename(name) for name in params["posonly"]]
    params["args"] = [rename(name) for name in params["args"]]
    params["kwonly"] = [rename(name) for name in params["kwonly"]]
    params["vararg"] = rename(params["vararg"])
    params["kwarg"] = rename(params["kwarg"])
    for key in ("defaults", "kwdefaults", "annotations"):
        params[key] = {mapping.get(name, name): value
                       for name, value in params[key].items()}


def _mangle_target(target, class_name, exempt, nested):
    """An assignment/for/with/del target: bound names mangle
    even when a type parameter shares the written name, while
    the object/index expressions are ordinary loads."""
    kind = target.kind
    if kind == "name":
        target.fields["id"] = _mangle_name(class_name, target.id)
    elif kind in ("tuple", "list"):
        for elt in target.elts:
            _mangle_target(elt, class_name, exempt, nested)
    elif kind == "starred":
        _mangle_target(target.value, class_name, exempt, nested)
    elif kind == "attr":
        _mangle_walk(target.value, class_name, exempt, nested)
        target.fields["attr"] = _mangle_name(class_name,
                                             target.attr)
    elif kind == "subscript":
        _mangle_walk(target.value, class_name, exempt, nested)
        _mangle_walk(target.slice, class_name, exempt, nested)
    else:
        _mangle_walk(target, class_name, exempt, nested)


def _mangle_pattern(pattern, class_name, exempt, nested):
    kind = pattern.kind
    if kind in ("pat_capture", "pat_star"):
        if pattern.name:
            pattern.fields["name"] = _mangle_name(class_name,
                                                  pattern.name)
    elif kind == "pat_as":
        _mangle_pattern(pattern.pattern, class_name, exempt, nested)
        if pattern.name:
            pattern.fields["name"] = _mangle_name(class_name,
                                                  pattern.name)
    elif kind == "pat_seq":
        for elt in pattern.elts:
            _mangle_pattern(elt, class_name, exempt, nested)
    elif kind == "pat_or":
        for alt in pattern.alts:
            _mangle_pattern(alt, class_name, exempt, nested)
    elif kind == "pat_map":
        for key, sub in pattern.items:
            _mangle_walk(key, class_name, exempt, nested)
            _mangle_pattern(sub, class_name, exempt, nested)
        if pattern.rest:
            pattern.fields["rest"] = _mangle_name(class_name,
                                                  pattern.rest)
    elif kind == "pat_class":
        _mangle_walk(pattern.cls, class_name, exempt, nested)
        for sub in pattern.pos:
            _mangle_pattern(sub, class_name, exempt, nested)
        # Keyword pattern names are attribute names as written,
        # not identifiers in the class: CPython does not mangle
        # them (case P(__x=cap) looks up __x, not _P__x).
        for _attr, sub in pattern.kw:
            _mangle_pattern(sub, class_name, exempt, nested)
    elif kind in ("pat_value", "pat_literal"):
        _mangle_walk(pattern.value, class_name, exempt, nested)


def _mangle_walk(value, class_name, exempt, nested):
    """Walk one AST value.  ``exempt`` holds written type
    parameter names a load here still means (not mangled);
    ``nested`` is the exempt set a nested function/comprehension
    scope starts from -- it differs only directly in a class
    body, where a class-level binding shadows the type
    parameter for code in the body but not for methods, which
    cannot see the class namespace."""
    if isinstance(value, (list, tuple)):
        for item in value:
            _mangle_walk(item, class_name, exempt, nested)
        return
    if isinstance(value, dict):
        for item in value.values():
            _mangle_walk(item, class_name, exempt, nested)
        return
    if not isinstance(value, Node):
        return
    kind = value.kind
    if kind == "name":
        if value.id not in exempt:
            value.fields["id"] = _mangle_name(class_name, value.id)
        return
    if kind == "attr":
        _mangle_walk(value.value, class_name, exempt, nested)
        value.fields["attr"] = _mangle_name(class_name, value.attr)
        return
    if kind == "annassign":
        value.fields["target"] = _mangle_name(class_name,
                                              value.target)
        # With __future__ annotations the annotation is stored
        # as written, private names unmangled, like CPython.
        if not getattr(_MANGLE_LOCAL, "future", False):
            _mangle_walk(value.annotation, class_name, exempt,
                         nested)
        _mangle_walk(value.value, class_name, exempt, nested)
        return
    if kind == "namedexpr":
        value.fields["target"] = _mangle_name(class_name,
                                              value.target)
        _mangle_walk(value.value, class_name, exempt, nested)
        return
    if kind in ("global", "nonlocal"):
        value.fields["names"] = [_mangle_name(class_name, name)
                                 for name in value.names]
        return
    if kind == "handler":
        _mangle_walk(value.type, class_name, exempt, nested)
        shadow = {value.name} if value.name else set()
        if value.name:
            value.fields["name"] = _mangle_name(class_name,
                                                value.name)
        _mangle_walk(value.body, class_name, exempt - shadow,
                     nested - shadow)
        return
    if kind == "import":
        value.fields["names"] = [
            (dotted, alias,
             _mangle_name(class_name,
                          alias or dotted.split(".")[0]))
            for dotted, alias in value.names]
        return
    if kind == "fromimport":
        value.fields["names"] = [
            (name, alias, _mangle_name(class_name, alias or name))
            for name, alias in value.names]
        return
    if kind == "assign":
        for target in value.targets:
            _mangle_target(target, class_name, exempt, nested)
        _mangle_walk(value.value, class_name, exempt, nested)
        return
    if kind == "augassign":
        _mangle_target(value.target, class_name, exempt, nested)
        _mangle_walk(value.value, class_name, exempt, nested)
        return
    if kind in ("for", "asyncfor"):
        _mangle_target(value.target, class_name, exempt, nested)
        _mangle_walk(value.iter, class_name, exempt, nested)
        _mangle_walk(value.body, class_name, exempt, nested)
        _mangle_walk(value.orelse, class_name, exempt, nested)
        return
    if kind == "with":
        for context, target in value.items:
            _mangle_walk(context, class_name, exempt, nested)
            if target is not None:
                _mangle_target(target, class_name, exempt, nested)
        _mangle_walk(value.body, class_name, exempt, nested)
        return
    if kind == "del":
        for target in value.targets:
            _mangle_target(target, class_name, exempt, nested)
        return
    if kind == "match":
        _mangle_walk(value.subject, class_name, exempt, nested)
        for case in value.cases:
            captures = set()
            _pattern_capture_names(case.pattern, captures)
            _mangle_pattern(case.pattern, class_name, exempt,
                            nested)
            _mangle_walk(case.guard, class_name,
                         exempt - captures, nested - captures)
            _mangle_walk(case.body, class_name,
                         exempt - captures, nested - captures)
        return
    if kind in ("listcomp", "setcomp", "dictcomp", "genexp"):
        targets = set()
        for gen in value.generators:
            _target_names(gen.target, targets)
        inner = nested - targets
        for index, gen in enumerate(value.generators):
            _mangle_target(gen.target, class_name, exempt, nested)
            # Only the outermost iterable runs in this scope.
            _mangle_walk(gen.iter, class_name,
                         exempt if index == 0 else inner,
                         nested if index == 0 else inner)
            _mangle_walk(gen.ifs, class_name, inner, inner)
        _mangle_walk(value.elt, class_name, inner, inner)
        return
    if kind == "def":
        value.fields["bind_name"] = _mangle_name(class_name,
                                                 value.name)
        own = _type_param_names(value)
        _mangle_walk(value.decorators, class_name, exempt, nested)
        for _kind, _name, bound in value.type_params:
            _mangle_walk(bound, class_name, exempt | own,
                         nested | own)
        # Defaults run in the enclosing scope (this def's type
        # parameters are not in it); annotations run in the
        # type-parameter scope.
        _mangle_walk(list(value.params["defaults"].values()),
                     class_name, exempt, nested)
        _mangle_walk(list(value.params["kwdefaults"].values()),
                     class_name, exempt, nested)
        if not getattr(_MANGLE_LOCAL, "future", False):
            _mangle_walk(
                list(value.params["annotations"].values()),
                class_name, exempt | own, nested | own)
            _mangle_walk(value.return_annotation, class_name,
                         exempt | own, nested | own)
        local, global_names, nonlocal_names = _analyze_scope(
            value.body, value.params)
        bound_names = local | global_names | nonlocal_names
        _mangle_params(value.params, class_name)
        body_exempt = (nested | own) - bound_names
        _mangle_walk(value.body, class_name, body_exempt,
                     body_exempt)
        return
    if kind == "lambda":
        _mangle_walk(list(value.params["defaults"].values()),
                     class_name, exempt, nested)
        _mangle_walk(list(value.params["kwdefaults"].values()),
                     class_name, exempt, nested)
        local, global_names, nonlocal_names = _analyze_scope(
            value.body, value.params)
        bound_names = local | global_names | nonlocal_names
        _mangle_params(value.params, class_name)
        body_exempt = nested - bound_names
        _mangle_walk(value.body, class_name, body_exempt,
                     body_exempt)
        return
    if kind == "class":
        value.fields["bind_name"] = _mangle_name(class_name,
                                                 value.name)
        own = _type_param_names(value)
        _mangle_walk(value.decorators, class_name, exempt, nested)
        for _kind, _name, bound in value.type_params:
            _mangle_walk(bound, value.name, own, own)
        # Bases and keyword values run in the type-parameter
        # scope; the body is a fresh class context (an outer
        # type parameter is not visible inside it by its
        # written name, exactly like CPython).
        _mangle_walk(value.bases, class_name, exempt | own,
                     nested | own)
        _mangle_walk(list(value.keywords.values()), class_name,
                     exempt | own, nested | own)
        local, global_names, nonlocal_names = _analyze_scope(
            value.body, None)
        bound_names = local | global_names | nonlocal_names
        _mangle_walk(value.body, value.name, own - bound_names,
                     own)
        return
    if kind == "typealias":
        value.fields["bind_name"] = _mangle_name(class_name,
                                                 value.name)
        own = _type_param_names(value)
        for _kind, _name, bound in value.type_params:
            _mangle_walk(bound, class_name, exempt | own,
                         nested | own)
        _mangle_walk(value.value, class_name, exempt | own,
                     nested | own)
        return
    if kind.startswith("pat_"):
        _mangle_pattern(value, class_name, exempt, nested)
        return
    _mangle_walk(list(value.fields.values()), class_name, exempt,
                 nested)


def _mangle_tree(tree):
    future = False
    for stmt in tree.body:
        if stmt.kind == "expr" and stmt.value.kind == "const" \
                and isinstance(stmt.value.value, str):
            continue  # module docstring
        if stmt.kind == "fromimport" and \
                stmt.module == "__future__" and any(
                    name == "annotations"
                    for name, _alias in stmt.names):
            future = True
        break
    _MANGLE_LOCAL.future = future
    try:
        _mangle_walk(tree, None, frozenset(), frozenset())
    finally:
        _MANGLE_LOCAL.future = False



# --------------------------------------------------------------------------
# Bytecode compiler + stack VM (v0.6.0)
#
# Plain functions whose bodies fit the subset below are translated to
# bytecode once (cached on the PyFunction) and run on a stack VM with
# locals in numbered slots.  List/set/dict comprehensions are inlined
# as loops over hidden slots (their targets keep their own scope and
# never leak into the function).  try/except/else/finally and with
# run on the VM too: a handler stack unwinds exceptions to the
# compiled handler/finally code (or calls __exit__ and honours
# suppression), while return/break/continue compile the finally body
# and __exit__ call inline on their way out, exactly like CPython.
# Imports and global/nonlocal names run on the VM too: imported
# values land in the same slots (or the module/enclosing namespace
# for a global/nonlocal target), and global/nonlocal reads and
# writes go through the same Env helpers as the tree-walker.
# match statements compile too: the subject, guards and case
# bodies are bytecode, while the pattern test itself reuses the
# evaluator's match_pattern (like _OP_MATCH_EXC reuses
# exception_matches) against a snapshot Env of the slots, so value
# and class patterns see the same locals the tree-walker would;
# captures land in their slots (or global/nonlocal namespace)
# before the guard runs, exactly like CPython.
# Nested def/lambda compile too: a local a nested function
# captures lives in a shared cell Env (LOAD_CELL/STORE_CELL)
# instead of a slot, so the closure sees later writes and its
# nonlocal writes are seen here, exactly like CPython; the nested
# function's closure is that Env.  A lambda inside a comprehension
# compiles too: when a lambda captures a comprehension target, the
# comprehension gets its own Env (fresh per execution, one shared
# cell per target for the whole comprehension, like CPython -- the
# lambdas all see the last value), the target stores sync into it,
# and the lambda's closure is that Env, chained to any enclosing
# comprehension Env and then the function's cell Env.
# Nested class statements compile too: decorators, bases and
# keywords are bytecode, then MAKE_CLASS runs the class body
# (the evaluator's build_class, shared with the tree-walker)
# over that same cell Env, so the body reads enclosing locals,
# methods capture them with late binding, and metaclass
# __prepare__/__init_subclass__ see the same namespace as on
# the tree-walker.
# Generator expressions compile too: the outermost iterable is
# evaluated (and iter() called) eagerly in the enclosing scope,
# like CPython, then MAKE_GENEXP builds a lazy generator whose
# body is its own bytecode code object -- the same inlined
# comprehension loops, but the element YIELDs instead of
# appending.  It closes over the cell Env (or the enclosing
# comprehension Env), so enclosing locals are read late, a
# walrus inside binds the containing function, and a lambda or
# nested genexp capturing a target gets the comprehension Env
# with one shared cell per target, exactly like a listcomp.
# Generator functions compile too: calling one binds the
# arguments (so binding errors raise at call time, like
# CPython) and returns a lazy generator whose body is the
# bytecode, parked at each YIELD on its own thread; send()
# resumes it with a value, throw() raises at the yield point
# (unwinding through the handler stack, so try/finally/with
# behave as on the tree-walker), close() throws GeneratorExit
# in, and YIELD_FROM delegates send/throw/close to the
# sub-iterator exactly like CPython.
# Async functions and async generators compile too: AWAIT
# parks the body thread on an _AwaitRequest exactly like the
# tree-walker's await_value, so the same _AsyncDriver (and
# therefore the real asyncio) drives the bytecode; async for
# is an ASYNC_FOR_ITER loop, async with awaits __aenter__ /
# __aexit__ (including on the exception-unwind path), async
# comprehensions inline like plain ones with awaited
# elements, and an async generator expression is a lazy
# bytecode body driven as an async generator, its outermost
# iterable and __aiter__/iter() evaluated eagerly like
# CPython.  except* compiles too: the dispatch state (the
# remaining group, handled leaves, exceptions collected from
# handler bodies) lives in a hidden slot, each handler type
# is bytecode evaluated with the previous matched subgroup
# (or the original) as the handled exception, the split
# reuses the evaluator's group helpers, and an armed handler
# entry on the handler stack collects whatever its body
# raises -- a bare raise merges its subgroup back -- so the
# remaining handlers still run and only the final combined
# raise crosses the finally entry below, like CPython.
# Anything outside the subset -- star imports,
# await/async-for/async-with outside an async body -- falls
# back to the tree-walking evaluator unchanged, so semantics
# never depend on the VM being complete.
# The VM reuses the evaluator's helpers
# (binary/compare/get_attr/call_value/...) for everything that is not
# a plain int operation, which keeps dunder behaviour identical.
# --------------------------------------------------------------------------

_OP_LOAD_CONST = 0
_OP_LOAD_FAST = 1
_OP_STORE_FAST = 2
_OP_LOAD_NAME = 3
_OP_POP = 4
_OP_DUP = 5
_OP_ROT_TWO = 6
_OP_ROT_THREE = 7
_OP_BINARY = 8
_OP_AUGMENTED = 9
_OP_UNARY = 10
_OP_COMPARE = 11
_OP_JUMP = 12
_OP_POP_JUMP_IF_FALSE = 13
_OP_POP_JUMP_IF_TRUE = 14
_OP_JUMP_IF_FALSE_OR_POP = 15
_OP_JUMP_IF_TRUE_OR_POP = 16
_OP_CHAIN_JUMP_IF_FALSE = 17
_OP_CALL = 18
_OP_RETURN = 19
_OP_BUILD_LIST = 20
_OP_BUILD_TUPLE = 21
_OP_BUILD_SET = 22
_OP_BUILD_DICT = 23
_OP_BUILD_SLICE = 24
_OP_LOAD_ATTR = 25
_OP_STORE_ATTR = 26
_OP_BINARY_SUBSCR = 27
_OP_STORE_SUBSCR = 28
_OP_GET_ITER = 29
_OP_FOR_ITER = 30
_OP_UNPACK = 31
_OP_BUILD_STRING = 32
_OP_FORMAT_VALUE = 33
_OP_RAISE_VALUE = 34
_OP_RAISE_RERAISE = 35
_OP_RAISE_ASSERT = 36
_OP_CALL_EX = 37
_OP_LIST_APPEND = 38
_OP_LIST_EXTEND = 39
_OP_SET_ADD = 40
_OP_SET_UPDATE = 41
_OP_DICT_SET = 42
_OP_DICT_UPDATE = 43
_OP_LIST_TO_TUPLE = 44
_OP_DUP_TWO = 45
_OP_SETUP_EXCEPT = 46
_OP_SETUP_FINALLY = 47
_OP_SETUP_WITH = 48
_OP_POP_HANDLER = 49
_OP_MATCH_EXC = 50
_OP_RERAISE_SLOT = 51
_OP_PUSH_EXC = 52
_OP_POP_EXC = 53
_OP_POP_EXC_STACK = 54
_OP_END_FINALLY = 55
_OP_DEL_FAST = 56
_OP_DEL_ATTR = 57
_OP_DEL_SUBSCR = 58
_OP_INSTANTIATE_EXC = 59
_OP_RAISE_FROM = 60
_OP_IMPORT = 61
_OP_IMPORT_FROM = 62
_OP_STORE_GLOBAL = 63
_OP_STORE_NONLOCAL = 64
_OP_DEL_GLOBAL = 65
_OP_DEL_NONLOCAL = 66
_OP_MATCH_PATTERN = 67
_OP_LOAD_CELL = 68
_OP_STORE_CELL = 69
_OP_DEL_CELL = 70
_OP_MAKE_FUNCTION = 71
_OP_MAKE_CLASS = 72
_OP_MAKE_COMP_ENV = 73
_OP_STORE_COMP_CELL = 74
_OP_MAKE_GENEXP = 75
_OP_YIELD = 76
_OP_YIELD_FROM = 77
_OP_AWAIT = 78
_OP_GET_AITER = 79
_OP_ASYNC_FOR_ITER = 80
_OP_SET_HANDLER_BINDING = 81
_OP_EXC_STAR_BEGIN = 82
_OP_EXC_STAR_PUSH = 83
_OP_EXC_STAR_SPLIT = 84
_OP_EXC_STAR_ARM = 85
_OP_EXC_STAR_DONE = 86
_OP_EXC_STAR_FINISH = 87

_UNBOUND = object()
_ITER_DONE = object()
_CODE_UNSET = object()


class _VMUnsupported(Exception):
    """The function body is outside the bytecode subset; use the
    tree-walking evaluator for it instead."""


class _Code:
    __slots__ = ("instrs", "slot_of", "slot_names", "nlocals",
                 "param_slots", "simple_params", "cell_names",
                 "makes_functions", "scope_slots", "scope_free",
                 "comp_ranges")

    def __init__(self, instrs, slot_of, param_slots, simple_params,
                 nlocals=None, hidden_names=None, cell_names=(),
                 makes_functions=False, scope_slots=None,
                 scope_free=(), comp_ranges=()):
        self.instrs = instrs
        self.slot_of = slot_of
        # Hidden slots past the named locals hold comprehension
        # accumulators and iteration targets.
        self.nlocals = len(slot_of) if nlocals is None else nlocals
        self.slot_names = [None] * self.nlocals
        for name, slot in slot_of.items():
            self.slot_names[slot] = name
        for slot, name in (hidden_names or {}).items():
            self.slot_names[slot] = name
        self.param_slots = param_slots
        self.simple_params = simple_params
        self.cell_names = cell_names
        self.makes_functions = makes_functions
        # Name -> slot for locals(): the named locals for a
        # function, ".0" plus the targets for a genexp (whose
        # targets live in hidden slots).
        self.scope_slots = dict(slot_of) if scope_slots is None \
            else scope_slots
        self.scope_free = scope_free
        # (start_pc, end_pc, ((name, slot), ...)) for each inlined
        # comprehension: while the pc is inside, the targets are
        # part of the frame's locals, like CPython's inlined
        # comprehension scope.
        self.comp_ranges = comp_ranges


class _BytecodeCompiler:
    def __init__(self, params, local_names, global_names=(),
                 nonlocal_names=(), cell_names=(),
                 makes_functions=False, is_async=False):
        self.is_async = is_async
        self.global_names = set(global_names)
        self.nonlocal_names = set(nonlocal_names)
        self.cell_names = set(cell_names)
        self.makes_functions = makes_functions
        self.instrs = []
        self.loops = []
        self.slot_of = {}
        ordered = list(params["posonly"]) + list(params["args"]) + \
            list(params["kwonly"])
        if params["vararg"]:
            ordered.append(params["vararg"])
        if params["kwarg"]:
            ordered.append(params["kwarg"])
        for name in ordered:
            if name not in self.slot_of:
                self.slot_of[name] = len(self.slot_of)
        self.param_slots = [self.slot_of[name]
                            for name in params["posonly"] + params["args"]]
        for name in sorted(local_names):
            if name not in self.slot_of:
                self.slot_of[name] = len(self.slot_of)
        self.local_names = local_names
        self.simple_params = not params["kwonly"] and \
            not params["vararg"] and not params["kwarg"]
        # Comprehension scopes being compiled, innermost last; each
        # is (target name -> slot, Env slot or None).  The Env slot
        # is set only when a lambda inside captures a target.
        self.comp_scopes = []
        self.next_slot = len(self.slot_of)
        self.hidden_names = {}
        # Cleanup frames for try/with/handler bodies being compiled,
        # innermost last.  return/break/continue emit the cleanups
        # they cross (finally bodies, __exit__ calls, handler-name
        # deletion) inline; exceptions unwind through the VM's
        # handler stack instead.
        self.cleanups = []
        # For-loop iterators on the value stack at the statement
        # being compiled (dead ones included while a finally body is
        # duplicated onto a return/break/continue path), so break
        # and continue know how many to pop.
        self.for_depth = 0
        self.return_slot = None
        self.comp_ranges = []
        self.comp_range_starts = []

    def alloc_slot(self, name):
        slot = self.next_slot
        self.next_slot += 1
        self.hidden_names[slot] = name
        return slot

    def emit(self, op, arg, line):
        # Duplicating finally bodies onto every exit path can blow
        # up on deeply nested try/finally; past this size the
        # tree-walker is the better deal.
        if len(self.instrs) > 20000:
            raise _VMUnsupported()
        self.instrs.append((op, arg, line))
        return len(self.instrs) - 1

    def patch(self, index, target):
        op, _arg, line = self.instrs[index]
        self.instrs[index] = (op, target, line)

    def here(self):
        return len(self.instrs)

    def store_name(self, name, line):
        """Store the value on top of the stack into a plain name,
        honouring a global/nonlocal declaration for it."""
        if name in self.global_names:
            self.emit(_OP_STORE_GLOBAL, name, line)
        elif name in self.nonlocal_names:
            self.emit(_OP_STORE_NONLOCAL, name, line)
        elif name in self.cell_names:
            self.emit(_OP_STORE_CELL, name, line)
        elif name in self.slot_of:
            self.emit(_OP_STORE_FAST, self.slot_of[name], line)
        else:
            raise _VMUnsupported()

    def load_name(self, name, line):
        """Load a plain name: a slot for a local, otherwise the
        Env lookup (global/nonlocal/free/builtin), like the
        tree-walker."""
        if name in self.cell_names:
            self.emit(_OP_LOAD_CELL, name, line)
        elif name in self.local_names:
            self.emit(_OP_LOAD_FAST, self.slot_of[name], line)
        else:
            self.emit(_OP_LOAD_NAME, name, line)

    def build(self, body):
        for stmt in body:
            self.stmt(stmt)
        line = body[-1].line if body else 0
        self.emit(_OP_LOAD_CONST, None, line)
        self.emit(_OP_RETURN, None, line)
        return _Code(self.instrs, self.slot_of, self.param_slots,
                     self.simple_params, self.next_slot,
                     self.hidden_names,
                     tuple(sorted(self.cell_names)),
                     self.makes_functions,
                     comp_ranges=tuple(self.comp_ranges))

    # -- statements ---------------------------------------------------------
    def stmt(self, node):
        kind = node.kind
        line = node.line
        if kind == "expr":
            self.expr(node.value)
            self.emit(_OP_POP, None, line)
            return
        if kind == "pass":
            return
        if kind == "assign":
            self.expr(node.value)
            for index, target in enumerate(node.targets):
                if index < len(node.targets) - 1:
                    self.emit(_OP_DUP, None, line)
                self.store(target)
            return
        if kind == "annassign":
            # Function-local annotations are not evaluated (CPython).
            if node.value is not None:
                self.expr(node.value)
                self.store_name(node.target, line)
            return
        if kind == "augassign":
            self.augassign(node)
            return
        if kind == "return":
            if node.value is not None:
                self.expr(node.value)
            else:
                self.emit(_OP_LOAD_CONST, None, line)
            if self.cleanups:
                # Park the value in a slot while the finally bodies
                # and __exit__ calls run; a return/break/continue
                # inside one of them abandons this return, exactly
                # like CPython.
                if self.return_slot is None:
                    self.return_slot = self.alloc_slot(".return")
                self.emit(_OP_STORE_FAST, self.return_slot, line)
                self.emit_cleanups(0)
                self.emit(_OP_LOAD_FAST, self.return_slot, line)
            self.emit(_OP_RETURN, None, line)
            return
        if kind == "break":
            if not self.loops:
                raise _VMUnsupported()
            loop = self.loops[-1]
            self.emit_cleanups(loop["cleanup_depth"])
            # Drop this loop's iterator (and any dead iterators a
            # duplicated finally body left above it).
            for _ in range(self.for_depth - loop["for_depth"]):
                self.emit(_OP_POP, None, line)
            loop["breaks"].append(self.emit(_OP_JUMP, 0, line))
            return
        if kind == "continue":
            if not self.loops:
                raise _VMUnsupported()
            loop = self.loops[-1]
            self.emit_cleanups(loop["cleanup_depth"])
            pops = self.for_depth - loop["for_depth"] - \
                (1 if loop["is_for"] else 0)
            for _ in range(pops):
                self.emit(_OP_POP, None, line)
            if loop["continue_target"] is not None:
                self.emit(_OP_JUMP, loop["continue_target"], line)
            else:
                loop["continues"].append(self.emit(_OP_JUMP, 0, line))
            return
        if kind == "if":
            self.expr(node.test)
            jump_else = self.emit(_OP_POP_JUMP_IF_FALSE, 0, line)
            for stmt in node.body:
                self.stmt(stmt)
            if node.orelse:
                jump_end = self.emit(_OP_JUMP, 0, line)
                self.patch(jump_else, self.here())
                for stmt in node.orelse:
                    self.stmt(stmt)
                self.patch(jump_end, self.here())
            else:
                self.patch(jump_else, self.here())
            return
        if kind == "while":
            start = self.here()
            self.expr(node.test)
            jump_else = self.emit(_OP_POP_JUMP_IF_FALSE, 0, line)
            loop = {"breaks": [], "continues": [], "is_for": False,
                    "continue_target": start,
                    "cleanup_depth": len(self.cleanups),
                    "for_depth": self.for_depth}
            self.loops.append(loop)
            for stmt in node.body:
                self.stmt(stmt)
            self.loops.pop()
            self.emit(_OP_JUMP, start, line)
            self.patch(jump_else, self.here())
            for stmt in node.orelse:
                self.stmt(stmt)
            for index in loop["breaks"]:
                self.patch(index, self.here())
            return
        if kind in ("for", "asyncfor"):
            if kind == "asyncfor" and not self.is_async:
                # Outside an async body this is a SyntaxError in
                # CPython; the tree-walker reports it as before.
                raise _VMUnsupported()
            self.expr(node.iter)
            self.emit(_OP_GET_AITER if kind == "asyncfor"
                      else _OP_GET_ITER, None, line)
            start = self.here()
            for_iter = self.emit(
                _OP_ASYNC_FOR_ITER if kind == "asyncfor"
                else _OP_FOR_ITER, 0, line)
            self.store(node.target)
            loop = {"breaks": [], "continues": [], "is_for": True,
                    "continue_target": start,
                    "cleanup_depth": len(self.cleanups),
                    "for_depth": self.for_depth}
            self.loops.append(loop)
            self.for_depth += 1
            for stmt in node.body:
                self.stmt(stmt)
            self.for_depth -= 1
            self.loops.pop()
            self.emit(_OP_JUMP, start, line)
            self.patch(for_iter, self.here())
            for stmt in node.orelse:
                self.stmt(stmt)
            for index in loop["breaks"]:
                self.patch(index, self.here())
            return
        if kind == "assert":
            self.expr(node.test)
            jump_end = self.emit(_OP_POP_JUMP_IF_TRUE, 0, line)
            if node.msg is not None:
                self.expr(node.msg)
            else:
                self.emit(_OP_LOAD_CONST, "", line)
            self.emit(_OP_RAISE_ASSERT, None, line)
            self.patch(jump_end, self.here())
            return
        if kind == "raise":
            if node.value is None:
                self.emit(_OP_RAISE_RERAISE, None, line)
            elif getattr(node, "cause", None) is not None:
                # CPython instantiates the exception before the
                # cause expression runs.
                self.expr(node.value)
                self.emit(_OP_INSTANTIATE_EXC, None, line)
                self.expr(node.cause)
                self.emit(_OP_RAISE_FROM, None, line)
            else:
                self.expr(node.value)
                self.emit(_OP_RAISE_VALUE, None, line)
            return
        if kind == "try":
            self.stmt_try(node)
            return
        if kind == "with":
            if getattr(node, "is_async", False) and \
                    not self.is_async:
                raise _VMUnsupported()
            self.stmt_with(node, 0)
            return
        if kind == "del":
            for target in node.targets:
                self.delete_target(target)
            return
        if kind in ("global", "nonlocal"):
            # Scope was decided by _analyze_scope; nothing to run.
            return
        if kind == "import":
            for dotted, alias, bind in node.names:
                # Without an alias CPython binds the top-level
                # package; with one it binds the submodule itself.
                # The bound name is the mangled one inside a class.
                self.emit(_OP_IMPORT, (dotted, alias is None), line)
                self.store_name(bind, line)
            return
        if kind == "fromimport":
            if node.star:
                # Star imports bind names the compiler cannot see
                # (and CPython rejects them in a function anyway);
                # keep the tree-walker's behaviour for them.
                raise _VMUnsupported()
            for name, alias, bind in node.names:
                self.emit(_OP_IMPORT_FROM, (node.module, name), line)
                self.store_name(bind, line)
            return
        if kind == "match":
            self.stmt_match(node)
            return
        if kind == "def":
            self.stmt_def(node)
            return
        if kind == "class":
            self.stmt_class(node)
            return
        raise _VMUnsupported()

    def comp_env_slot(self):
        """Slot of the innermost enclosing comprehension Env, or
        -1 when the closure is the function's own cell Env."""
        for _targets, env_slot in reversed(self.comp_scopes):
            if env_slot is not None:
                return env_slot
        return -1

    def make_function_code(self, node):
        """Compile a nested def/lambda creation: defaults are
        evaluated here (they may read any local), then
        MAKE_FUNCTION builds the PyFunction over the cell Env --
        or over the enclosing comprehension Env for a lambda
        inside a comprehension, so it captures the targets."""
        default_names = list(node.params["defaults"])
        for name in default_names:
            self.expr(node.params["defaults"][name])
        kwdefault_names = list(node.params["kwdefaults"])
        for name in kwdefault_names:
            self.expr(node.params["kwdefaults"][name])
        self.emit(_OP_MAKE_FUNCTION,
                  (node, tuple(default_names),
                   tuple(kwdefault_names), self.comp_env_slot()),
                  node.line)

    def stmt_def(self, node):
        line = node.line
        # CPython evaluates the decorator expressions top to
        # bottom, then the defaults, creates the function, and
        # applies the decorators bottom to top.
        decorator_slots = []
        for decorator in node.decorators:
            self.expr(decorator)
            slot = self.alloc_slot(".decorator")
            self.emit(_OP_STORE_FAST, slot, decorator.line)
            decorator_slots.append((slot, decorator.line))
        self.make_function_code(node)
        for slot, deco_line in reversed(decorator_slots):
            self.emit(_OP_LOAD_FAST, slot, deco_line)
            self.emit(_OP_ROT_TWO, None, deco_line)
            self.emit(_OP_CALL, (1, ()), deco_line)
        self.store_name(getattr(node, "bind_name",
                                node.name), line)

    def stmt_class(self, node):
        if getattr(node, "type_params", None):
            # Bases/keywords read the type parameters, which
            # only the tree-walker's type scope provides.
            raise _VMUnsupported()
        line = node.line
        # Like stmt_def, and like the tree-walker: decorator
        # expressions top to bottom, then bases, then keyword
        # values (metaclass=..., __init_subclass__ keywords);
        # MAKE_CLASS runs the body and builds the class, then
        # decorators apply bottom to top.
        decorator_slots = []
        for decorator in node.decorators:
            self.expr(decorator)
            slot = self.alloc_slot(".decorator")
            self.emit(_OP_STORE_FAST, slot, decorator.line)
            decorator_slots.append((slot, decorator.line))
        for base in node.bases:
            self.expr(base)
        keyword_names = list(getattr(node, "keywords", {}))
        for keyword in keyword_names:
            self.expr(node.keywords[keyword])
        self.emit(_OP_MAKE_CLASS,
                  (node, len(node.bases), tuple(keyword_names)), line)
        for slot, deco_line in reversed(decorator_slots):
            self.emit(_OP_LOAD_FAST, slot, deco_line)
            self.emit(_OP_ROT_TWO, None, deco_line)
            self.emit(_OP_CALL, (1, ()), deco_line)
        self.store_name(getattr(node, "bind_name",
                                node.name), line)

    # -- match ---------------------------------------------------------------
    def pattern_captures(self, pattern, out):
        """Capture names a pattern can bind, in first-seen order
        (mirrors _analyze_scope's bind_pattern)."""
        kind = pattern.kind
        if kind == "pat_capture":
            names = [pattern.name]
        elif kind == "pat_star":
            names = [pattern.name] if pattern.name else []
        elif kind == "pat_as":
            self.pattern_captures(pattern.pattern, out)
            names = [pattern.name] if pattern.name and \
                pattern.name != "_" else []
        elif kind == "pat_seq":
            names = []
            for elt in pattern.elts:
                self.pattern_captures(elt, out)
        elif kind == "pat_or":
            names = []
            for alt in pattern.alts:
                self.pattern_captures(alt, out)
        elif kind == "pat_map":
            names = [pattern.rest] if pattern.rest else []
            for _key, sub in pattern.items:
                self.pattern_captures(sub, out)
        elif kind == "pat_class":
            names = []
            for sub in pattern.pos:
                self.pattern_captures(sub, out)
            for _attr, sub in pattern.kw:
                self.pattern_captures(sub, out)
        else:
            names = []
        for name in names:
            if name not in out:
                out.append(name)

    def stmt_match(self, node):
        line = node.line
        subject_slot = self.alloc_slot(".subject")
        self.expr(node.subject)
        self.emit(_OP_STORE_FAST, subject_slot, line)
        end_jumps = []
        for case in node.cases:
            names = []
            self.pattern_captures(case.pattern, names)
            descriptors = []
            for name in names:
                if name in self.global_names:
                    descriptors.append((name, -1, "global"))
                elif name in self.nonlocal_names:
                    descriptors.append((name, -1, "nonlocal"))
                elif name in self.cell_names:
                    descriptors.append((name, -1, "cell"))
                elif name in self.slot_of:
                    descriptors.append(
                        (name, self.slot_of[name], "local"))
                else:
                    raise _VMUnsupported()
            self.emit(_OP_LOAD_FAST, subject_slot, case.line)
            self.emit(_OP_MATCH_PATTERN,
                      (case.pattern, tuple(descriptors)), case.line)
            next_case = self.emit(_OP_POP_JUMP_IF_FALSE, 0, case.line)
            guard_jump = None
            if case.guard is not None:
                # Captures are already bound when the guard runs,
                # and stay bound if it fails, like CPython.
                self.expr(case.guard)
                guard_jump = self.emit(_OP_POP_JUMP_IF_FALSE, 0,
                                       case.line)
            for stmt in case.body:
                self.stmt(stmt)
            end_jumps.append(self.emit(_OP_JUMP, 0, case.line))
            self.patch(next_case, self.here())
            if guard_jump is not None:
                self.patch(guard_jump, self.here())
        for index in end_jumps:
            self.patch(index, self.here())

    # -- try / with / del -----------------------------------------------------
    def emit_cleanups(self, depth):
        """Emit the cleanups for frames above depth, innermost
        first, for a return/break/continue leaving them.  The
        compiler state itself is unchanged: compilation continues
        after the jump as if the exit never happened."""
        index = len(self.cleanups) - 1
        while index >= depth:
            frame = self.cleanups[index]
            kind = frame[0]
            if kind == "except":
                self.emit(_OP_POP_HANDLER, None, frame[1])
            elif kind == "with":
                self.emit(_OP_POP_HANDLER, None, frame[2])
                self.emit_with_exit(frame[1], frame[2], frame[3])
            elif kind == "handler":
                self.emit(_OP_POP_EXC, frame[1], frame[2])
            elif kind == "exc_stack":
                self.emit(_OP_POP_EXC_STACK, None, frame[1])
            elif kind == "finally":
                self.emit(_OP_POP_HANDLER, None, frame[3])
                # The finally body sees the loops and cleanups that
                # enclosed the try, not the ones inside it: a break
                # in it targets the loop around the try.
                saved_cleanups = self.cleanups
                saved_loops = self.loops
                self.cleanups = saved_cleanups[:index]
                self.loops = saved_loops[:frame[2]]
                try:
                    for stmt in frame[1]:
                        self.stmt(stmt)
                finally:
                    self.cleanups = saved_cleanups
                    self.loops = saved_loops
            index -= 1

    def emit_with_exit(self, exit_slot, line, is_async=False):
        self.emit(_OP_LOAD_FAST, exit_slot, line)
        self.emit(_OP_LOAD_CONST, None, line)
        self.emit(_OP_LOAD_CONST, None, line)
        self.emit(_OP_LOAD_CONST, None, line)
        self.emit(_OP_CALL, (3, ()), line)
        if is_async:
            # __aexit__ returns an awaitable; park on it like
            # any other await in this body.
            self.emit(_OP_AWAIT, None, line)
        self.emit(_OP_POP, None, line)

    def stmt_try(self, node):
        # The parser enforces all-star or no-star handlers.
        is_star = bool(node.handlers) and \
            getattr(node.handlers[0], "star", False)
        line = node.line
        has_finally = bool(node.finalbody)
        pending_slot = self.alloc_slot(".pending") \
            if has_finally else None
        setup_finally = None
        if has_finally:
            setup_finally = self.emit(_OP_SETUP_FINALLY,
                                      (0, pending_slot), line)
        setup_except = None
        if node.handlers:
            setup_except = self.emit(_OP_SETUP_EXCEPT, 0, line)
        finally_frame = ("finally", node.finalbody,
                         len(self.loops), line)
        if has_finally:
            self.cleanups.append(finally_frame)
        if node.handlers:
            self.cleanups.append(("except", line))
        for stmt in node.body:
            self.stmt(stmt)
        if node.handlers:
            self.cleanups.pop()
            self.emit(_OP_POP_HANDLER, None, line)
        # The else clause is not protected by the handlers, but the
        # finally still runs if it raises or returns.
        for stmt in node.orelse:
            self.stmt(stmt)
        if has_finally:
            self.cleanups.pop()
            self.emit(_OP_POP_HANDLER, None, line)
        finally_normal = None
        if has_finally:
            finally_normal = self.here()
            for stmt in node.finalbody:
                self.stmt(stmt)
        jump_end = self.emit(_OP_JUMP, 0, line)
        end_jumps = []
        if node.handlers and is_star:
            self.patch(setup_except, self.here())
            self._dispatch_except_star(node, has_finally,
                                       finally_frame,
                                       finally_normal,
                                       end_jumps, line)
        elif node.handlers:
            self.patch(setup_except, self.here())
            exc_slot = self.alloc_slot(".exc")
            orig_slot = self.alloc_slot(".orig")
            # Unwind pushed the original exception, then its value.
            self.emit(_OP_STORE_FAST, exc_slot, line)
            self.emit(_OP_STORE_FAST, orig_slot, line)
            # The exception being matched is the handled one
            # while handler types are evaluated, like CPython;
            # SET_HANDLER_BINDING records the real name binding
            # once a handler matches.
            self.emit(_OP_PUSH_EXC, (exc_slot, (-1, None, None)),
                      line)
            for handler in node.handlers:
                next_jump = None
                if handler.type is not None:
                    self.expr(handler.type)
                    self.emit(_OP_MATCH_EXC, exc_slot, handler.line)
                    next_jump = self.emit(_OP_POP_JUMP_IF_FALSE, 0,
                                          handler.line)
                if handler.name:
                    # The handler name is bound in its declared
                    # namespace (local slot, global or nonlocal)
                    # and deleted from there when the handler
                    # exits, like CPython.  The descriptor carries
                    # enough for the VM to delete it on every exit
                    # path, including exception unwinding.
                    binding = self._handler_binding(handler.name)
                    self.emit(_OP_LOAD_FAST, exc_slot, handler.line)
                    self.store_name(handler.name, handler.line)
                else:
                    binding = (-1, None, None)
                self.emit(_OP_SET_HANDLER_BINDING, binding,
                          handler.line)
                if has_finally:
                    self.cleanups.append(finally_frame)
                self.cleanups.append(("handler", binding,
                                      handler.line))
                for stmt in handler.body:
                    self.stmt(stmt)
                self.cleanups.pop()
                if has_finally:
                    self.cleanups.pop()
                # The handler name is deleted before the finally
                # body runs, like CPython.
                self.emit(_OP_POP_EXC, binding, handler.line)
                if has_finally:
                    self.emit(_OP_POP_HANDLER, None, line)
                    end_jumps.append(self.emit(_OP_JUMP,
                                               finally_normal, line))
                else:
                    end_jumps.append(self.emit(_OP_JUMP, 0, line))
                if next_jump is not None:
                    self.patch(next_jump, self.here())
            self.emit(_OP_POP_EXC, (-1, None, None), line)
            self.emit(_OP_RERAISE_SLOT, orig_slot, line)
        if has_finally:
            # Exception path: the VM stored the pending exception
            # and pushed it for a bare raise in the finally body;
            # END_FINALLY re-raises it unless the body diverted.
            self.patch(setup_finally, (self.here(), pending_slot))
            self.cleanups.append(("exc_stack", line))
            for stmt in node.finalbody:
                self.stmt(stmt)
            self.cleanups.pop()
            self.emit(_OP_END_FINALLY, pending_slot, line)
        self.patch(jump_end, self.here())
        for index in end_jumps:
            if not has_finally:
                self.patch(index, self.here())

    def _handler_binding(self, name):
        """Where an except/except* handler name is bound (and
        deleted from on every exit path), like CPython."""
        if name in self.global_names:
            return (-1, "global", name)
        if name in self.nonlocal_names:
            return (-1, "nonlocal", name)
        if name in self.cell_names:
            return (-1, "cell", name)
        if name in self.slot_of:
            return (self.slot_of[name], "local", name)
        raise _VMUnsupported()

    def _dispatch_except_star(self, node, has_finally,
                              finally_frame, finally_normal,
                              end_jumps, line):
        """Compile the except* dispatch the unwind landed on.

        The value stack holds the original exception wrapper,
        then its value; EXC_STAR_BEGIN folds them into the
        dispatch state in a hidden slot.  Each handler type is
        evaluated (and validated) in turn -- even once nothing
        remains -- with the previous matched subgroup (or the
        original) as the handled exception; a matched handler
        body runs under an armed handler-stack entry that
        collects whatever it raises, so the remaining handlers
        still run, exactly like the tree-walker's
        handle_exception_star.  Only EXC_STAR_FINISH's combined
        raise crosses the finally entry still on the stack
        below, so the finally body runs once, at the end."""
        state_slot = self.alloc_slot(".excstar")
        matched_slot = self.alloc_slot(".matched")
        self.emit(_OP_EXC_STAR_BEGIN, state_slot, line)
        for handler in node.handlers:
            self.emit(_OP_EXC_STAR_PUSH, state_slot, handler.line)
            self.expr(handler.type)
            self.emit(_OP_EXC_STAR_SPLIT,
                      (state_slot, matched_slot), handler.line)
            no_match = self.emit(_OP_POP_JUMP_IF_FALSE, 0,
                                 handler.line)
            if handler.name:
                binding = self._handler_binding(handler.name)
                self.emit(_OP_LOAD_FAST, matched_slot,
                          handler.line)
                self.store_name(handler.name, handler.line)
            else:
                binding = (-1, None, None)
            self.emit(_OP_SET_HANDLER_BINDING, binding,
                      handler.line)
            # Arm the entry: an exception in the body is
            # collected and dispatch resumes at the next
            # handler, skipping the normal-exit cleanup below
            # (the unwind already popped the entry, deleted the
            # handler name and recorded the handled leaves).
            arm = self.emit(_OP_EXC_STAR_ARM, 0, handler.line)
            if has_finally:
                self.cleanups.append(finally_frame)
            self.cleanups.append(("handler", binding,
                                  handler.line))
            for stmt in handler.body:
                self.stmt(stmt)
            self.cleanups.pop()
            if has_finally:
                self.cleanups.pop()
            self.emit(_OP_EXC_STAR_DONE, state_slot, handler.line)
            self.emit(_OP_POP_EXC, binding, handler.line)
            next_handler = self.emit(_OP_JUMP, 0, handler.line)
            self.patch(no_match, self.here())
            self.emit(_OP_POP_EXC, (-1, None, None), handler.line)
            self.patch(arm, self.here())
            self.patch(next_handler, self.here())
        self.emit(_OP_EXC_STAR_FINISH, state_slot, line)
        if has_finally:
            self.emit(_OP_POP_HANDLER, None, line)
            end_jumps.append(self.emit(_OP_JUMP, finally_normal,
                                       line))
        else:
            end_jumps.append(self.emit(_OP_JUMP, 0, line))

    def stmt_with(self, node, index):
        if index >= len(node.items):
            for stmt in node.body:
                self.stmt(stmt)
            return
        line = node.line
        is_async = bool(getattr(node, "is_async", False))
        context_node, target = node.items[index]
        self.expr(context_node)
        self.emit(_OP_DUP, None, line)
        self.emit(_OP_LOAD_ATTR,
                  "__aenter__" if is_async else "__enter__", line)
        self.emit(_OP_CALL, (0, ()), line)
        if is_async:
            self.emit(_OP_AWAIT, None, line)
        if target is not None:
            self.store(target)
        else:
            self.emit(_OP_POP, None, line)
        # __exit__ is fetched after __enter__ and the target
        # assignment, and only then is the body protected: if any
        # of those raise, __exit__ is not called (like CPython).
        self.emit(_OP_LOAD_ATTR,
                  "__aexit__" if is_async else "__exit__", line)
        exit_slot = self.alloc_slot(".exit")
        self.emit(_OP_STORE_FAST, exit_slot, line)
        setup = self.emit(_OP_SETUP_WITH,
                          (exit_slot, 0, is_async), line)
        self.cleanups.append(("with", exit_slot, line, is_async))
        self.stmt_with(node, index + 1)
        self.cleanups.pop()
        self.emit(_OP_POP_HANDLER, None, line)
        self.emit_with_exit(exit_slot, line, is_async)
        self.patch(setup, (exit_slot, self.here(), is_async))

    def delete_target(self, target):
        kind = target.kind
        line = target.line
        if kind == "name":
            if target.id in self.global_names:
                self.emit(_OP_DEL_GLOBAL, target.id, line)
            elif target.id in self.nonlocal_names:
                self.emit(_OP_DEL_NONLOCAL, target.id, line)
            elif target.id in self.cell_names:
                self.emit(_OP_DEL_CELL, target.id, line)
            elif target.id in self.slot_of:
                self.emit(_OP_DEL_FAST, self.slot_of[target.id], line)
            else:
                raise _VMUnsupported()
            return
        if kind == "attr":
            self.expr(target.value)
            self.emit(_OP_DEL_ATTR, target.attr, line)
            return
        if kind == "subscript":
            self.expr(target.value)
            self.expr(target.slice)
            self.emit(_OP_DEL_SUBSCR, None, line)
            return
        if kind in ("tuple", "list"):
            for elt in target.elts:
                self.delete_target(elt)
            return
        raise _VMUnsupported()

    def store(self, target):
        """Store the value on top of the stack into target."""
        kind = target.kind
        line = target.line
        if kind == "name":
            self.store_name(target.id, line)
            return
        if kind in ("tuple", "list"):
            starred = [i for i, elt in enumerate(target.elts)
                       if elt.kind == "starred"]
            if len(starred) > 1:
                raise _VMUnsupported()
            self.emit(_OP_UNPACK,
                      (len(target.elts), starred[0] if starred else -1),
                      line)
            for elt in target.elts:
                self.store(elt.value if elt.kind == "starred" else elt)
            return
        if kind == "attr":
            # Stack: [value]; evaluate the object, then swap so
            # STORE_ATTR pops value first, object second.
            self.expr(target.value)
            self.emit(_OP_ROT_TWO, None, line)
            self.emit(_OP_STORE_ATTR, target.attr, line)
            return
        if kind == "subscript":
            self.expr(target.value)
            self.expr(target.slice)
            self.emit(_OP_ROT_THREE, None, line)
            self.emit(_OP_STORE_SUBSCR, None, line)
            return
        raise _VMUnsupported()

    def augassign(self, node):
        target = node.target
        line = node.line
        if target.kind == "name":
            self.load_name(target.id, line)
            self.expr(node.value)
            self.emit(_OP_AUGMENTED, node.op, line)
            self.store_name(target.id, line)
            return
        if target.kind == "attr":
            self.expr(target.value)
            self.emit(_OP_DUP, None, line)
            self.emit(_OP_LOAD_ATTR, target.attr, line)
            self.expr(node.value)
            self.emit(_OP_AUGMENTED, node.op, line)
            self.emit(_OP_STORE_ATTR, target.attr, line)
            return
        if target.kind == "subscript":
            # Evaluate obj and key exactly once (like CPython):
            # [obj, key] -> DUP_TWO -> BINARY_SUBSCR leaves
            # [obj, key, current]; after the augmented op the stack
            # is [obj, key, result], and two ROT_THREEs reorder it
            # to [key, result, obj] for STORE_SUBSCR.
            self.expr(target.value)
            self.expr(target.slice)
            self.emit(_OP_DUP_TWO, None, line)
            self.emit(_OP_BINARY_SUBSCR, None, line)
            self.expr(node.value)
            self.emit(_OP_AUGMENTED, node.op, line)
            self.emit(_OP_ROT_THREE, None, line)
            self.emit(_OP_ROT_THREE, None, line)
            self.emit(_OP_STORE_SUBSCR, None, line)
            return
        raise _VMUnsupported()

    # -- expressions ----------------------------------------------------------
    def expr(self, node):
        kind = node.kind
        line = node.line
        if kind == "const":
            self.emit(_OP_LOAD_CONST, node.value, line)
            return
        if kind == "name":
            for targets, _env_slot in reversed(self.comp_scopes):
                if node.id in targets:
                    self.emit(_OP_LOAD_FAST, targets[node.id], line)
                    return
            self.load_name(node.id, line)
            return
        if kind == "namedexpr":
            # A walrus binds the containing function (even inside a
            # comprehension), honouring global/nonlocal.
            self.expr(node.value)
            self.emit(_OP_DUP, None, line)
            self.store_name(node.target, line)
            return
        if kind in ("list", "tuple", "set"):
            if any(elt.kind == "starred" for elt in node.elts):
                # Build incrementally so starred elements splice in
                # at their position, in evaluation order.
                if kind == "set":
                    self.emit(_OP_BUILD_SET, 0, line)
                    for elt in node.elts:
                        if elt.kind == "starred":
                            self.expr(elt.value)
                            self.emit(_OP_SET_UPDATE, None, line)
                        else:
                            self.expr(elt)
                            self.emit(_OP_SET_ADD, None, line)
                else:
                    self.emit(_OP_BUILD_LIST, 0, line)
                    for elt in node.elts:
                        if elt.kind == "starred":
                            self.expr(elt.value)
                            self.emit(_OP_LIST_EXTEND, None, line)
                        else:
                            self.expr(elt)
                            self.emit(_OP_LIST_APPEND, None, line)
                    if kind == "tuple":
                        self.emit(_OP_LIST_TO_TUPLE, None, line)
                return
            for elt in node.elts:
                self.expr(elt)
            op = {"list": _OP_BUILD_LIST, "tuple": _OP_BUILD_TUPLE,
                  "set": _OP_BUILD_SET}[kind]
            self.emit(op, len(node.elts), line)
            return
        if kind == "dict":
            if any(key_node is None for key_node in node.keys):
                self.emit(_OP_BUILD_DICT, 0, line)
                for key_node, value_node in zip(node.keys, node.values):
                    if key_node is None:
                        self.expr(value_node)
                        self.emit(_OP_DICT_UPDATE, None, line)
                    else:
                        self.expr(key_node)
                        self.expr(value_node)
                        self.emit(_OP_DICT_SET, None, line)
                return
            for key_node, value_node in zip(node.keys, node.values):
                self.expr(key_node)
                self.expr(value_node)
            self.emit(_OP_BUILD_DICT, len(node.keys), line)
            return
        if kind == "joinstr":
            for part in node.parts:
                self.expr(part)
            self.emit(_OP_BUILD_STRING, len(node.parts), line)
            return
        if kind == "formatted":
            self.expr(node.value)
            if node.spec is not None:
                self.expr(node.spec)
            else:
                self.emit(_OP_LOAD_CONST, "", line)
            self.emit(_OP_FORMAT_VALUE, node.conversion, line)
            return
        if kind == "boolop":
            self.expr(node.left)
            if node.op == "or":
                jump = self.emit(_OP_JUMP_IF_TRUE_OR_POP, 0, line)
            else:
                jump = self.emit(_OP_JUMP_IF_FALSE_OR_POP, 0, line)
            self.expr(node.right)
            self.patch(jump, self.here())
            return
        if kind == "unary":
            self.expr(node.operand)
            self.emit(_OP_UNARY, node.op, line)
            return
        if kind == "binop":
            self.expr(node.left)
            self.expr(node.right)
            self.emit(_OP_BINARY, node.op, line)
            return
        if kind == "compare":
            self.expr(node.left)
            end_jumps = []
            for index, (op, comparator) in enumerate(
                    zip(node.ops, node.comparators)):
                self.expr(comparator)
                if index < len(node.ops) - 1:
                    # Keep the comparator for the next comparison:
                    # [left, right] -> DUP -> [left, right, right]
                    # -> ROT_THREE -> [right, left, right], compare
                    # pops right/left leaving [right, result].
                    self.emit(_OP_DUP, None, line)
                    self.emit(_OP_ROT_THREE, None, line)
                    self.emit(_OP_COMPARE, op, line)
                    end_jumps.append(
                        self.emit(_OP_CHAIN_JUMP_IF_FALSE, 0, line))
                else:
                    self.emit(_OP_COMPARE, op, line)
            for index in end_jumps:
                self.patch(index, self.here())
            return
        if kind == "ifexp":
            self.expr(node.test)
            jump_else = self.emit(_OP_POP_JUMP_IF_FALSE, 0, line)
            self.expr(node.body)
            jump_end = self.emit(_OP_JUMP, 0, line)
            self.patch(jump_else, self.here())
            self.expr(node.orelse)
            self.patch(jump_end, self.here())
            return
        if kind == "call":
            if any(arg_node.kind == "starred" for arg_node in node.args) \
                    or any(name is None for name, _v in node.kwargs):
                # f(*args, **kwargs): build the argument list and
                # keyword dict incrementally, in evaluation order,
                # then CALL_EX.  Later keywords overwrite earlier
                # ones, exactly like the tree-walker.
                self.expr(node.func)
                self.emit(_OP_BUILD_LIST, 0, line)
                for arg_node in node.args:
                    if arg_node.kind == "starred":
                        self.expr(arg_node.value)
                        self.emit(_OP_LIST_EXTEND, None, line)
                    else:
                        self.expr(arg_node)
                        self.emit(_OP_LIST_APPEND, None, line)
                self.emit(_OP_BUILD_DICT, 0, line)
                for name, value_node in node.kwargs:
                    if name is None:
                        self.expr(value_node)
                        self.emit(_OP_DICT_UPDATE, None, line)
                    else:
                        self.emit(_OP_LOAD_CONST, name, line)
                        self.expr(value_node)
                        self.emit(_OP_DICT_SET, None, line)
                self.emit(_OP_CALL_EX, None, line)
                return
            self.expr(node.func)
            for arg_node in node.args:
                self.expr(arg_node)
            kw_names = []
            for name, value_node in node.kwargs:
                kw_names.append(name)
                self.expr(value_node)
            self.emit(_OP_CALL, (len(node.args), tuple(kw_names)), line)
            return
        if kind == "attr":
            self.expr(node.value)
            self.emit(_OP_LOAD_ATTR, node.attr, line)
            return
        if kind == "subscript":
            self.expr(node.value)
            self.expr(node.slice)
            self.emit(_OP_BINARY_SUBSCR, None, line)
            return
        if kind == "slice":
            for part in (node.lower, node.upper, node.step):
                if part is not None:
                    self.expr(part)
                else:
                    self.emit(_OP_LOAD_CONST, None, line)
            self.emit(_OP_BUILD_SLICE, None, line)
            return
        if kind in ("listcomp", "setcomp", "dictcomp"):
            self.comprehension(node)
            return
        if kind == "genexp":
            # The outermost iterable is evaluated and
            # iter()-ed (or __aiter__()-ed, for an async first
            # clause) eagerly here, in the enclosing scope,
            # like CPython; the rest is lazy bytecode in its
            # own code object, closing over the cell Env (or
            # the enclosing comprehension Env, when it captures
            # a comprehension target).
            code, targets, global_names, is_async = \
                self.genexp_code(node)
            self.expr(node.generators[0].iter)
            self.emit(_OP_GET_AITER
                      if getattr(node.generators[0], "is_async",
                                 False) else _OP_GET_ITER,
                      None, line)
            self.emit(_OP_MAKE_GENEXP,
                      (code, self.comp_env_slot(), targets,
                       global_names, is_async), line)
            return
        if kind == "lambda":
            self.make_function_code(node)
            return
        if kind == "yield":
            # Park the generator thread until the consumer
            # sends, throws or closes; the sent value is the
            # yield expression's value, a throw raises here.
            if node.value is not None:
                self.expr(node.value)
            else:
                self.emit(_OP_LOAD_CONST, None, line)
            self.emit(_OP_YIELD, None, line)
            return
        if kind == "await":
            if not self.is_async:
                # 'await' outside an async body: let the
                # tree-walker report it as before.
                raise _VMUnsupported()
            self.expr(node.value)
            self.emit(_OP_AWAIT, None, line)
            return
        if kind == "yieldfrom":
            if self.is_async:
                # 'yield from' inside an async function is a
                # SyntaxError in CPython; keep the tree-walker's
                # behaviour for it.
                raise _VMUnsupported()
            # iter() runs now, like CPython; YIELD_FROM then
            # delegates send/throw/close to the sub-iterator
            # and leaves its return value on the stack.
            self.expr(node.value)
            self.emit(_OP_GET_ITER, None, line)
            self.emit(_OP_YIELD_FROM, None, line)
            return
        raise _VMUnsupported()

    # -- comprehensions -------------------------------------------------------
    def comp_captures_target(self, node, targets):
        """True if a lambda that runs inside this comprehension
        captures one of its targets.  The outermost iterable runs
        outside the comprehension scope, so it is not searched;
        nested comprehensions are searched whole (their outermost
        iterable runs in this scope, and a lambda deeper in can
        still capture this comprehension's targets).  Searching a
        lambda body whole can over-report when an inner lambda's
        capture is really the outer lambda's parameter -- that
        only costs an Env nobody reads wrongly, since the
        parameter's own Env shadows it."""
        parts = [gen.ifs for gen in node.generators]
        parts += [gen.iter for gen in node.generators[1:]]
        parts.append(node.elt)

        def search(value):
            if isinstance(value, (list, tuple)):
                return any(search(item) for item in value)
            if isinstance(value, dict):
                return any(search(item) for item in value.values())
            if not isinstance(value, Node):
                return False
            if value.kind == "lambda" and \
                    _free_names(value) & targets:
                return True
            if value.kind == "genexp":
                # A nested genexp reads the targets late, when
                # it is consumed, so they must be cells too.
                # Its outermost iterable runs in this scope and
                # reads the slots directly; only the rest needs
                # the Env (a lambda in that iterable is found by
                # the field search below).
                refs, _own = _genexp_refs(value)
                if refs & targets:
                    return True
            return search(list(value.fields.values()))

        return search(parts)

    def genexp_code(self, node):
        """Compile a generator expression body to its own code
        object, run lazily by MAKE_GENEXP.

        The targets are the genexp scope's locals (hidden slots,
        like a comprehension's); every other name reads through
        the closure Env, so enclosing locals -- which
        _captured_names turned into cells -- are seen late,
        exactly like CPython.  A walrus inside binds the
        containing function: it stores nonlocal (or global, when
        the containing function declared it global), landing in
        that function's cell.  An async clause or an await
        past the outermost iterable makes it an async
        generator expression, driven the same way.  A yield in
        the element and a walrus rebinding a comprehension
        target (a SyntaxError in CPython) stay on the
        tree-walker."""
        parts = [node.elt]
        for gen in node.generators:
            parts += gen.ifs
        for gen in node.generators[1:]:
            parts.append(gen.iter)
        if _contains_kind(parts, ("yield", "yieldfrom")):
            raise _VMUnsupported()
        # An async clause, or an await anywhere past the
        # outermost iterable, makes this an async generator
        # expression, exactly like CPython.
        is_async = any(getattr(gen, "is_async", False)
                       for gen in node.generators) or \
            _contains_kind(parts, ("await",))
        refs, targets = _genexp_refs(node)
        walrus = set()
        _walrus_targets(node, walrus)
        if walrus & targets:
            raise _VMUnsupported()
        for scope, _env_slot in self.comp_scopes:
            if walrus & set(scope):
                raise _VMUnsupported()
        global_names = ((refs | walrus) & self.global_names) \
            - targets
        params = {"posonly": [], "args": [".0"], "defaults": {},
                  "kwonly": [], "kwdefaults": {}, "vararg": None,
                  "kwarg": None, "annotations": {}}
        sub = _BytecodeCompiler(params, targets, global_names,
                                walrus - global_names,
                                is_async=is_async)
        scope = sub.comprehension(node)
        sub.emit(_OP_LOAD_CONST, None, node.line)
        sub.emit(_OP_RETURN, None, node.line)
        code = _Code(sub.instrs, sub.slot_of, sub.param_slots,
                     sub.simple_params, sub.next_slot,
                     sub.hidden_names,
                     scope_slots=dict({".0": 0}, **scope),
                     scope_free=tuple(sorted(refs - targets)),
                     comp_ranges=tuple(sub.comp_ranges))
        return code, tuple(scope), \
            tuple(sorted(global_names)), is_async

    def comprehension(self, node):
        """Inline a list/set/dict comprehension as nested loops.

        The accumulator and every iteration target live in hidden
        slots, so targets keep the comprehension's own scope: they
        shadow function locals of the same name inside it and never
        leak out.  A walrus inside still binds the function local,
        exactly like the tree-walker.  When a lambda inside
        captures a target, the comprehension also gets an Env
        (fresh per execution) that target stores sync into and
        the lambda closes over, so late binding matches CPython:
        one shared cell per target, every lambda sees the last
        value.  A generator expression compiles the same loops
        in its own code object (see genexp_code), except the
        element yields instead of appending and the outermost
        iterator arrives in slot 0, already evaluated eagerly by
        the enclosing scope.  Async comprehensions inline the
        same way, with ASYNC_FOR_ITER loops and awaited
        elements; they only compile inside an async body (a
        genexp body counts).
        """
        if node.kind != "genexp" and not self.is_async and \
                any(getattr(gen, "is_async", False)
                    for gen in node.generators):
            raise _VMUnsupported()
        line = node.line
        acc_slot = None if node.kind == "genexp" else \
            self.alloc_slot(".comp_acc")
        # One hidden slot per target name for the whole
        # comprehension, like CPython's comprehension scope: every
        # target is a local of that scope from the start, so reading
        # one before its generator binds it (in a later iterable or
        # an early condition) is UnboundLocalError, not a read of
        # the enclosing scope.
        scope = {}
        for gen in node.generators:
            self.comp_target_slots(gen.target, scope)
        env_slot = None
        if self.comp_captures_target(node, set(scope)):
            env_slot = self.alloc_slot(".comp_env")
            # The Env chains to the enclosing comprehension Env
            # (if any), else to the function's cell Env.
            self.emit(_OP_MAKE_COMP_ENV,
                      (self.comp_env_slot(), tuple(sorted(scope))),
                      line)
            self.emit(_OP_STORE_FAST, env_slot, line)
        if node.kind != "genexp":
            build_op = {"listcomp": _OP_BUILD_LIST,
                        "setcomp": _OP_BUILD_SET,
                        "dictcomp": _OP_BUILD_DICT}[node.kind]
            self.emit(build_op, 0, line)
            self.emit(_OP_STORE_FAST, acc_slot, line)
        self.comp_range_starts.append(None)
        self.comp_generators(node, 0, acc_slot, scope, env_slot)
        start = self.comp_range_starts.pop()
        if start is not None:
            self.comp_ranges.append(
                (start, self.here(), tuple(scope.items())))
        if node.kind != "genexp":
            self.emit(_OP_LOAD_FAST, acc_slot, line)
        return scope

    def comp_generators(self, node, index, acc_slot, scope,
                        env_slot):
        line = node.line
        if index >= len(node.generators):
            if node.kind == "genexp":
                self.expr(node.elt)
                self.emit(_OP_YIELD, None, line)
                # The sent value is the yield expression's
                # value; a genexp discards it, like CPython.
                self.emit(_OP_POP, None, line)
                return
            self.emit(_OP_LOAD_FAST, acc_slot, line)
            if node.kind == "dictcomp":
                self.expr(node.elt.key)
                self.expr(node.elt.value)
                self.emit(_OP_DICT_SET, None, line)
            elif node.kind == "setcomp":
                self.expr(node.elt)
                self.emit(_OP_SET_ADD, None, line)
            else:
                self.expr(node.elt)
                self.emit(_OP_LIST_APPEND, None, line)
            self.emit(_OP_POP, None, line)
            return
        gen = node.generators[index]
        # Only the outermost iterable is compiled outside the
        # comprehension scope, so a name it shares with a target
        # still reads the enclosing scope (the function, an outer
        # comprehension, or a global), like CPython.  Everything
        # after it -- conditions, later iterables, the element --
        # sees the comprehension scope.  A genexp's outermost
        # iterator was evaluated and iter()-ed eagerly by the
        # enclosing scope and arrives in slot 0.
        if index == 0 and node.kind == "genexp":
            self.emit(_OP_LOAD_FAST, self.slot_of[".0"], line)
        else:
            self.expr(gen.iter)
            self.emit(_OP_GET_AITER
                      if getattr(gen, "is_async", False)
                      else _OP_GET_ITER, None, line)
        if index == 0 and self.comp_range_starts and \
                self.comp_range_starts[-1] is None:
            # The comprehension scope starts after the outermost
            # iterable, which runs in the enclosing scope.
            self.comp_range_starts[-1] = self.here()
        start = self.here()
        for_iter = self.emit(
            _OP_ASYNC_FOR_ITER
            if getattr(gen, "is_async", False) else _OP_FOR_ITER,
            0, line)
        self.store_comp(gen.target, scope, env_slot)
        if index == 0:
            self.comp_scopes.append((scope, env_slot))
        try:
            skip_jumps = []
            for cond in gen.ifs:
                self.expr(cond)
                skip_jumps.append(
                    self.emit(_OP_POP_JUMP_IF_FALSE, 0, line))
            self.comp_generators(node, index + 1, acc_slot, scope,
                                 env_slot)
        finally:
            if index == 0:
                self.comp_scopes.pop()
        self.emit(_OP_JUMP, start, line)
        self.patch(for_iter, self.here())
        for jump in skip_jumps:
            self.patch(jump, start)

    def comp_target_slots(self, target, mapping):
        if target.kind == "name":
            if target.id not in mapping:
                mapping[target.id] = self.alloc_slot(target.id)
            return
        if target.kind in ("tuple", "list"):
            for elt in target.elts:
                self.comp_target_slots(
                    elt.value if elt.kind == "starred" else elt,
                    mapping)
            return
        raise _VMUnsupported()

    def store_comp(self, target, mapping, env_slot):
        """Store the value on top of the stack into a comprehension
        target (names and tuples of names only), syncing it into
        the comprehension Env when a lambda captures it."""
        kind = target.kind
        line = target.line
        if kind == "name":
            if env_slot is not None:
                self.emit(_OP_DUP, None, line)
            self.emit(_OP_STORE_FAST, mapping[target.id], line)
            if env_slot is not None:
                self.emit(_OP_STORE_COMP_CELL,
                          (env_slot, target.id), line)
            return
        if kind in ("tuple", "list"):
            starred = [i for i, elt in enumerate(target.elts)
                       if elt.kind == "starred"]
            if len(starred) > 1:
                raise _VMUnsupported()
            self.emit(_OP_UNPACK,
                      (len(target.elts), starred[0] if starred else -1),
                      line)
            for elt in target.elts:
                self.store_comp(
                    elt.value if elt.kind == "starred" else elt,
                    mapping, env_slot)
            return
        raise _VMUnsupported()


def _build_bytecode(func):
    """Bytecode for a plain, generator, async or async
    generator function, or None to stay on the tree-walking
    evaluator."""
    if func.local_names is None:
        return None
    cell_names, makes_functions = _captured_names(
        func.body, func.local_names)
    compiler = _BytecodeCompiler(func.params, func.local_names,
                                 func.global_names,
                                 func.nonlocal_names,
                                 cell_names, makes_functions,
                                 is_async=func.is_async)
    try:
        return compiler.build(func.body)
    except _VMUnsupported:
        return None



def _matches_exception(interp, value, exc_type):
    """exception_matches() when an interpreter is at hand (it
    knows interpreted subclasses), plain isinstance otherwise."""
    if interp is not None:
        return interp.exception_matches(value, exc_type)
    return isinstance(value, exc_type)


def _stop_value(value):
    """The return value a StopIteration carries: host instances
    keep it in .value, interpreted subclasses in args[0]."""
    if isinstance(value, PyInstance):
        if "value" in value.dict:
            return value.dict["value"]
        args = value.dict.get("args") or ()
        return args[0] if args else None
    return getattr(value, "value", None)


def _is_exception_value(value):
    """True for a host exception instance or an interpreted
    instance of an exception class."""
    if isinstance(value, BaseException):
        return True
    if isinstance(value, PyInstance):
        return any(isinstance(klass, type) and
                   issubclass(klass, BaseException)
                   for klass in value.cls._full_mro)
    return False


def _get_chain(value, name):
    """An exception's __cause__/__context__.  A host exception
    refuses an interpreted instance there, so that case is
    parked in a side attribute (see _set_chain); host chaining
    may also have recorded our own _Raise wrapper, which
    interpreted code must never see."""
    if isinstance(value, PyInstance):
        return value.dict.get(name)
    parked = getattr(value, "_pyro_" + name[2:-2], _UNBOUND)
    if parked is not _UNBOUND:
        return parked
    result = getattr(value, name, None)
    if isinstance(result, (_Raise, _PyroRaised)):
        return result.value
    if isinstance(result, PyroborosError):
        return None
    return result


def _set_chain(value, name, other):
    if isinstance(value, PyInstance):
        value.dict[name] = other
        return
    try:
        setattr(value, name, other)
    except Exception:
        try:
            setattr(value, "_pyro_" + name[2:-2], other)
        except Exception:
            pass
    else:
        if hasattr(value, "_pyro_" + name[2:-2]):
            try:
                delattr(value, "_pyro_" + name[2:-2])
            except Exception:
                pass


def _set_suppress_context(value, flag):
    if isinstance(value, PyInstance):
        value.dict["__suppress_context__"] = flag
        return
    try:
        value.__suppress_context__ = flag
    except Exception:
        pass


def _get_suppress_context(value):
    if isinstance(value, PyInstance):
        return bool(value.dict.get("__suppress_context__", False))
    return bool(getattr(value, "__suppress_context__", False))


def _set_cause(value, cause, context=False):
    """Record `raise ... from cause` / PEP 479 chaining."""
    _set_chain(value, "__cause__", cause)
    if context:
        _set_chain(value, "__context__", cause)
    _set_suppress_context(value, True)


class traceback:
    """A traceback object for an interpreted exception: a chain
    over the frame snapshot taken where it was raised, outermost
    frame first, like CPython.  tb_frame is the live interpreted
    frame (its f_lineno keeps moving with execution), while
    tb_lineno is the line the exception passed through."""

    __slots__ = ("_entries", "_index", "_next")

    _pyroboros_traceback = True

    def __init__(self, entries, index=0):
        # entries: snapshot tuples (filename, line, name, record)
        self._entries = entries
        self._index = index
        self._next = _UNBOUND

    @property
    def tb_frame(self):
        if self._index >= len(self._entries):
            return None
        entry = self._entries[self._index]
        record = entry[3] if len(entry) > 3 else None
        return record.materialize() if record is not None else None

    @property
    def tb_lineno(self):
        if self._index >= len(self._entries):
            return 0
        return self._entries[self._index][1]

    @property
    def tb_lasti(self):
        return -1

    @tb_frame.setter
    def tb_frame(self, value):
        raise AttributeError("readonly attribute")

    @tb_frame.deleter
    def tb_frame(self):
        raise AttributeError("readonly attribute")

    @tb_lineno.setter
    def tb_lineno(self, value):
        raise AttributeError(
            "attribute 'tb_lineno' of 'traceback' objects is "
            "not writable")

    @tb_lineno.deleter
    def tb_lineno(self):
        raise AttributeError(
            "attribute 'tb_lineno' of 'traceback' objects is "
            "not writable")

    @tb_lasti.setter
    def tb_lasti(self, value):
        raise AttributeError(
            "attribute 'tb_lasti' of 'traceback' objects is "
            "not writable")

    @tb_lasti.deleter
    def tb_lasti(self):
        raise AttributeError(
            "attribute 'tb_lasti' of 'traceback' objects is "
            "not writable")


    @property
    def tb_next(self):
        if self._next is not _UNBOUND:
            return self._next
        if self._index + 1 >= len(self._entries):
            return None
        self._next = traceback(self._entries, self._index + 1)
        return self._next

    @tb_next.setter
    def tb_next(self, value):
        if value is not None and not _is_traceback(value):
            raise TypeError(
                "expected traceback object, got %r"
                % (type(value).__name__,))
        self._next = value

    @tb_next.deleter
    def tb_next(self):
        raise TypeError("can't delete tb_next attribute")

    def __dir__(self):
        return ["tb_frame", "tb_lasti", "tb_lineno", "tb_next"]

    def __repr__(self):
        return "<traceback object at %#x>" % id(self)


def _is_traceback(value):
    return isinstance(value, (traceback, types.TracebackType))


def _traceback_entries(value):
    """The traceback entries an exception carries, or None.

    _pyro_frames is the full frame snapshot taken where the
    exception was raised; _pyro_tb_start is where its
    traceback begins within that snapshot.  CPython builds a
    traceback as the exception propagates -- a frame joins it
    only once the exception reaches that frame's handler,
    finally or with block (or leaves the frame) -- so the
    ancestors above the catching frame are not in it, while
    a stored exception re-raised later keeps its old entries
    with the new propagation frames in front.  The start
    index (and, on re-raise, a merged entry list) is updated
    by Interpreter._tb_arrive at those points; see there."""
    entries = getattr(value, "_pyro_frames", None)
    if entries:
        start = getattr(value, "_pyro_tb_start", None)
        if start:
            return entries[start:]
        return entries
    entries = getattr(value, "pyro_frames", None)
    if entries:
        return entries
    return None


def _tb_record_index(entries, record):
    if record is None:
        return None
    for index, entry in enumerate(entries):
        if len(entry) > 3 and entry[3] is record:
            return index
    return None


def _set_tb_entries(value, entries, start):
    try:
        value._pyro_frames = entries
        value._pyro_tb_start = start
    except Exception:
        pass


def _mark_tb_caught(value):
    """The exception was caught (a handler matched, a with
    block suppressed it): its traceback is final until it is
    raised again, when the new propagation frames merge in
    front of these entries instead of replacing them."""
    if not _is_exception_value(value):
        return
    try:
        value._pyro_tb_caught = True
        value._pyro_tb_old = None
    except Exception:
        pass


def _get_traceback(value):
    if isinstance(value, PyInstance):
        if "__traceback__" in value.dict:
            return value.dict["__traceback__"]
    else:
        override = getattr(value, "_pyro_tb_override", _UNBOUND)
        if override is not _UNBOUND:
            return override
        parked = getattr(value, "_pyro_traceback", _UNBOUND)
        if parked is not _UNBOUND:
            return parked
    entries = _traceback_entries(value)
    if entries:
        # The cache key is the full snapshot plus the start
        # index: the sliced entry list is a fresh list on
        # every call, but __traceback__ must be the same
        # object until the traceback itself grows.
        full = getattr(value, "_pyro_frames", None) or entries
        start = getattr(value, "_pyro_tb_start", None) or 0
        tb = getattr(value, "_pyro_tb_cache", None)
        if tb is None or \
                getattr(value, "_pyro_tb_cache_entries", None) \
                is not full or \
                getattr(value, "_pyro_tb_cache_start", None) \
                != start:
            tb = traceback(entries)
            try:
                value._pyro_tb_cache = tb
                value._pyro_tb_cache_entries = full
                value._pyro_tb_cache_start = start
            except Exception:
                pass
        return tb
    if not isinstance(value, PyInstance):
        host_tb = getattr(value, "__traceback__", None)
        if host_tb is not None:
            return host_tb
    if getattr(value, "_pyro_raised", False):
        tb = getattr(value, "_pyro_tb_cache", None)
        if tb is None:
            tb = traceback([])
            try:
                value._pyro_tb_cache = tb
            except Exception:
                pass
        return tb
    return None


def _set_traceback(value, tb):
    """e.__traceback__ = tb / e.with_traceback(tb), validated
    like CPython."""
    if tb is not None and not _is_traceback(tb):
        raise TypeError(
            "__traceback__ must be a traceback or None")
    if isinstance(value, PyInstance):
        value.dict["__traceback__"] = tb
    else:
        try:
            value._pyro_tb_override = tb
        except Exception:
            pass
    return value


def _strip_pyro_state(state):
    """A reduce state without Pyroboros's own bookkeeping
    (_pyro_frames and friends, which now hold live frame
    records): copy/pickle of an exception must not drag the
    interpreter's frames -- and through them every module --
    along, exactly as CPython does not copy __traceback__."""
    if isinstance(state, dict):
        return {key: value for key, value in state.items()
                if not (isinstance(key, str)
                        and key.startswith("_pyro"))}
    if isinstance(state, tuple) and len(state) == 2:
        return (_strip_pyro_state(state[0]),
                _strip_pyro_state(state[1]))
    return state


def _context_noted(value):
    return bool(getattr(value, "_pyro_context_noted", False))


def _mark_context_noted(value, flag=True):
    try:
        value._pyro_context_noted = flag
    except Exception:
        pass


def _pep479_error(kind, exc_name, original):
    """PEP 479: a StopIteration (or, for an async generator,
    StopAsyncIteration) escaping the body becomes a
    RuntimeError chained from the original, like CPython."""
    error = RuntimeError("%s raised %s" % (kind, exc_name))
    _set_cause(error, original, context=True)
    # Its context is the original; a resumer's handled
    # exception must not replace it while it propagates.
    _mark_context_noted(error)
    return error


def _return_stop_iteration(value):
    """The StopIteration that ends a generator/coroutine: the
    return value rides on it, and a None return carries no
    argument at all, like CPython."""
    if value is None:
        return StopIteration()
    return StopIteration(value)


class _ThreadGenerator:
    """A generator backed by a thread that parks at each yield.

    The caller and the generator thread hand control back and forth
    through queues, so only one of them runs at a time.  With
    kind="generator" (a plain generator or genexp) a StopIteration
    escaping the body is turned into a RuntimeError at this
    boundary (PEP 479); the async driver passes kind=None and
    does its own conversion with its own label.
    """

    def __init__(self, executor, kind="generator"):
        self._executor = executor
        self._kind = kind
        self._to_generator = queue.Queue()
        self._to_caller = queue.Queue()
        self._started = False
        self._finished = False
        self.interp = None
        self._loop = None
        # The resumer's handled-exception stack lent to the body
        # thread on the current resume (see _apply_exc_base).
        self._exc_base = []
        self._pending_exc_base = []
        self._frame_record = None

    @property
    def gi_frame(self):
        if self._finished or self._frame_record is None:
            return None
        return self._frame_record.materialize()

    @property
    def gi_code(self):
        if self._frame_record is None:
            return None
        return self._frame_record.code

    @property
    def gi_yieldfrom(self):
        return None

    @property
    def gi_running(self):
        return bool(self._started and not self._finished
                    and self._frame_record is not None
                    and self._frame_record.state == "executing")

    def _capture_loop(self):
        # The body runs on its own thread, but asyncio calls made
        # from inside it (create_task, gather, get_running_loop, a
        # yield-from over asyncio.sleep) must see the loop driving
        # it.  Body thread and caller thread never run at the same
        # time -- they hand control back and forth -- so lending the
        # body thread the caller's running loop is safe here.
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

    def _lend_loop(self):
        if self._loop is not None:
            asyncio._set_running_loop(self._loop)

    def _capture_exc_base(self):
        """Snapshot the resumer's handled-exception stack.  A
        body resumed inside an except clause sees that exception
        as handled (sys.exception(), bare raise, __context__ of
        anything it raises), like CPython."""
        if self.interp is not None:
            self._pending_exc_base = list(
                self.interp.exception_stack)
        return self._pending_exc_base

    def _apply_exc_base(self, base):
        """Body thread: swap the lent base under the body's own
        handled exceptions.  Entries the body itself pushed (it
        yielded inside an except/finally) stay on top, so its
        own handled exception wins over the resumer's."""
        if self.interp is None:
            return
        stack = self.interp.exception_stack
        own = stack[len(self._exc_base):] \
            if len(stack) >= len(self._exc_base) else []
        stack[:] = list(base) + own
        self._exc_base = list(base)

    def __iter__(self):
        return self

    def __next__(self):
        return self.send(None)

    def _reraise(self, payload):
        value = payload.value if isinstance(payload, _Raise) \
            else payload
        if self._kind is not None and _matches_exception(
                self.interp, value, StopIteration):
            # PEP 479: the body raised StopIteration (or a
            # subclass, or next() on an empty iterator inside
            # it did); the consumer sees a RuntimeError instead,
            # with the original as its cause.  Frames stay.
            error = _Raise(_pep479_error(self._kind,
                                         "StopIteration", value))
            # Its context is the StopIteration itself; the
            # resumer's handled exception must not replace it.
            _mark_context_noted(error.value)
            if isinstance(payload, _Raise):
                error.pyro_frames = payload.pyro_frames
            payload = error
        if self.interp is not None:
            # Raised out of the body into the resumer: if the
            # body did not already chain it, the resumer's
            # handled exception is its context, like CPython.
            self.interp._note_raised(payload)
        if isinstance(payload, _Raise):
            # Prepend the consuming thread's frames: the generator ran
            # on its own thread, so its snapshot lacks the caller.
            if self.interp is not None and payload.pyro_frames:
                caller = self.interp._snapshot_frames()
                if caller and payload.pyro_frames[:len(caller)] != caller:
                    payload.pyro_frames = caller + payload.pyro_frames
            if self.interp is not None and \
                    self._kind == "generator":
                # The resumer's frame joins the traceback,
                # like CPython, even if no handler there
                # catches it.  A coroutine/async-generator
                # body (kind None) is driven by the event
                # loop or an awaiter: the awaiter's frame
                # joins when the exception is thrown into it,
                # and the loop's caller frame never does.
                self.interp._tb_arrive(
                    payload.value, payload.pyro_frames,
                    bare=payload.bare)
            raise payload
        raise _Raise(payload)

    def _yield(self, value):
        # Parked at the yield/await point: frame.clear() is
        # allowed now, and gi_running/cr_running say False.
        record = self._frame_record
        if record is not None:
            record.state = "parked"
        self._to_caller.put(("yield", value))
        kind, payload, base = self._to_generator.get()
        if record is not None:
            record.state = "executing"
        self._lend_loop()
        self._apply_exc_base(base)
        if kind == "throw":
            exc, throw_args = payload
            if self.interp is not None:
                # Raised at the yield point in this frame: its
                # context is whatever this body was handling
                # (its own except, else the resumer's).
                self.interp._note_context(exc, force=True)
            raised = _Raise(exc)
            raised.throw_args = throw_args
            raise raised
        return payload

    def _run(self):
        self._lend_loop()
        self._apply_exc_base(self._pending_exc_base)
        try:
            result = self._executor(self._yield)
        except _Raise as exc:
            # Pass the wrapper itself so its traceback frames survive.
            self._to_caller.put(("raise", exc))
        except BaseException as exc:  # host errors travel back too
            self._to_caller.put(("raise", exc))
        else:
            self._to_caller.put(("return", result))

    def _link_back(self):
        """While a plain generator runs, its frame's f_back is
        the resumer's frame (yield-from chains included);
        suspended, it is None again, like CPython.  Async
        bodies (kind None) chain through the await instead."""
        record = self._frame_record
        if record is not None and self._kind == "generator" \
                and self.interp is not None:
            record.back = self.interp._current_record()

    def _unlink_back(self):
        record = self._frame_record
        if record is not None and self._kind == "generator":
            record.back = None

    def send(self, value):
        self._capture_loop()
        base = self._capture_exc_base()
        self._link_back()
        if self._finished:
            self._unlink_back()
            # The return value rides only on the StopIteration
            # that ends the generator; later ones carry no
            # argument at all, like CPython.
            stop = StopIteration()
            if self.interp is not None:
                self.interp._note_context(stop)
            raise stop
        if not self._started:
            if value is not None:
                self._unlink_back()
                raise TypeError("can't send non-None value to a "
                                "just-started generator")
            self._started = True
            thread = threading.Thread(target=self._run, daemon=True)
            thread.start()
        else:
            self._to_generator.put(("send", value, base))
        kind, payload = self._to_caller.get()
        self._unlink_back()
        if kind == "yield":
            return payload
        self._finished = True
        if kind == "return":
            stop = _return_stop_iteration(payload)
            if self.interp is not None:
                self.interp._note_context(stop)
            raise stop
        self._reraise(payload)

    def throw(self, *args):
        # throw(exc), throw(type) and throw(type, exc, tb) all
        # work, like CPython; a class is instantiated first.
        if not args:
            raise TypeError("throw() takes at least 1 argument "
                            "(0 given)")
        if self.interp is not None:
            exc = _normalize_throw(self.interp, args)
        elif len(args) >= 2 and args[1] is not None:
            exc = args[1]
        elif isinstance(args[0], type) and \
                issubclass(args[0], BaseException):
            exc = args[0]()
        else:
            exc = args[0]
        self._capture_loop()
        base = self._capture_exc_base()
        if self._finished or not self._started:
            # Throwing into a just-started (or finished)
            # generator raises at once and closes it; the body
            # never runs, like CPython.
            self._finished = True
            if self.interp is not None:
                self.interp._note_context(exc, force=True)
            raise _Raise(exc)
        self._link_back()
        self._to_generator.put(("throw", (exc, args), base))
        kind, payload = self._to_caller.get()
        self._unlink_back()
        if kind == "yield":
            return payload
        self._finished = True
        if kind == "return":
            stop = _return_stop_iteration(payload)
            if self.interp is not None:
                self.interp._note_context(stop)
            raise stop
        self._reraise(payload)

    def close(self):
        if self._finished or not self._started:
            self._finished = True
            return
        try:
            self.throw(GeneratorExit())
        except StopIteration:
            pass
        except _Raise as exc:
            # GeneratorExit propagating out (or being caught and
            # turned into a return) is a clean close; anything
            # else the body raises on the way out propagates,
            # like CPython.
            if not isinstance(exc.value, GeneratorExit):
                self._finished = True
                raise
        except GeneratorExit:
            pass
        else:
            # The body yielded again instead of exiting.
            self._finished = True
            raise RuntimeError("generator ignored GeneratorExit")
        self._finished = True

    def __repr__(self):
        return "<generator>"


class _AwaitRequest:
    """Marker a coroutine thread yields when it hits an await.

    The thread parks; whoever called send() on the coroutine (usually
    the asyncio event loop) drives the awaited object in its own
    thread -- that is what lets `await asyncio.sleep(...)` work, since
    the sleep future must be created on the loop thread -- and sends
    the result back in.
    """

    __slots__ = ("awaitable",)

    def __init__(self, awaitable):
        self.awaitable = awaitable


class _PyroRaised(Exception):
    """Carries an interpreted exception instance across host code.

    A custom exception is a PyInstance, which host code (asyncio
    Tasks) cannot raise or store, so it travels wrapped in this and
    call_value unwraps it back into a _Raise on re-entry.
    """

    def __init__(self, value):
        super().__init__(value)
        self.value = value
        self.pyro_frames = None


def _normalize_throw(interp, args):
    """Accept throw(exc), throw(type) and throw(type, exc, tb)."""
    if len(args) >= 2 and args[1] is not None:
        return args[1]
    exc = args[0]
    if isinstance(exc, PyClass):
        return interp.call_value(exc, [], {}, None)
    if isinstance(exc, type) and issubclass(exc, BaseException):
        return exc()
    return exc


def _raise_value(exc):
    if isinstance(exc, PyInstance) or not isinstance(exc, BaseException):
        raise _PyroRaised(exc)
    raise exc


def _raise_for_host(exc):
    """Re-raise a _Raise at the boundary to host code, the way
    CPython's exception would travel: a host exception instance
    raises as itself, so an ``except KeyError`` in library code
    (Mapping.get, Sequence.__iter__, contextlib.suppress, ...)
    catches it; an interpreted StopIteration/GeneratorExit
    subclass becomes the real thing (host iteration and
    generator close check for exactly those), remembering the
    original for re-entry; any other interpreted exception
    travels as _PyroRaised, which call_value unwraps."""
    value = exc.value
    if isinstance(value, BaseException):
        if exc.pyro_frames and \
                getattr(value, "pyro_frames", None) is None:
            try:
                value.pyro_frames = exc.pyro_frames
            except Exception:
                pass
        raise value
    if isinstance(value, PyInstance):
        for klass in value.cls._full_mro:
            if isinstance(klass, type) and klass in (
                    StopIteration, GeneratorExit):
                converted = klass(*value.dict.get("args", ()))
                converted._pyro_original = value
                converted.pyro_frames = exc.pyro_frames
                raise converted
    wrapped = _PyroRaised(value)
    wrapped.pyro_frames = exc.pyro_frames
    raise wrapped


def _host_call(func, *args, **kwargs):
    """Call func at the host boundary: interpreted exceptions
    come out as host exceptions (see _raise_for_host)."""
    try:
        return func(*args, **kwargs)
    except _Raise as exc:
        _raise_for_host(exc)


class _AsyncDriver:
    """Drives one suspended async body (coroutine or async generator).

    The body runs on a _ThreadGenerator thread and parks at each
    await.  resume() runs in the caller's thread: it forwards the
    awaited object to that thread's driving loop and returns either
    ("future", yielded) when the awaited object suspends (the yielded
    future goes back to asyncio), ("item", value) for an async
    generator's yield, or ("return", value) when the body finishes.
    Errors raise the real exception (custom interpreted exceptions
    travel as _PyroRaised).
    """

    def __init__(self, interp, executor, kind="coroutine"):
        self.interp = interp
        # kind labels the PEP 479 conversion at this boundary:
        # "coroutine" or "async generator".  The thread
        # generator underneath must not convert on its own.
        self.kind = kind
        self._gen = _ThreadGenerator(executor, kind=None)
        self._gen.interp = interp
        self._pending = None
        self.finished = False

    def _pep479(self, value):
        """The RuntimeError a StopIteration escaping this body
        becomes (PEP 479), or None when it may pass through.
        An async generator body may not raise
        StopAsyncIteration out of itself either; a coroutine
        may."""
        if _matches_exception(self.interp, value, StopIteration):
            return _pep479_error(self.kind, "StopIteration", value)
        if self.kind == "async generator" and \
                _matches_exception(self.interp, value,
                                   StopAsyncIteration):
            return _pep479_error(self.kind,
                                 "StopAsyncIteration", value)
        return None

    @property
    def started(self):
        return self._gen._started

    def resume(self, value=None, throw_exc=None, yield_is_item=False):
        try:
            return self._resume(value, throw_exc, yield_is_item)
        except BaseException as exc:
            # Raising the body's exception out of an
            # `except _Raise` block would leave the wrapper as
            # its __context__; interpreted code must not see
            # interpreter internals there.
            if isinstance(getattr(exc, "__context__", None),
                          (_Raise, _PyroRaised)):
                exc.__context__ = None
            raise

    def _resume(self, value=None, throw_exc=None,
                yield_is_item=False):
        inner_value = None
        inner_frames = None
        while True:
            if self._pending is not None:
                pending = self._pending
                # An awaited coroutine's frame chains back to
                # the awaiting frame while it runs (and keeps
                # that back link while suspended), like
                # CPython; generators keep f_back None.
                pending_record = getattr(
                    pending, "_frame_record", None)
                if pending_record is None:
                    agen = getattr(pending, "_agen", None)
                    if agen is not None:
                        pending_record = getattr(
                            agen, "_frame_record", None)
                own_record = getattr(
                    self._gen, "_frame_record", None)
                if pending_record is not None and \
                        own_record is not None:
                    pending_record.set_weak_back(own_record)
                # This frame stays alive while the body runs;
                # its locals must not retain the awaited object
                # (async-generator finalizers depend on it).
                pending_record = own_record = agen = None
                try:
                    if throw_exc is not None:
                        yielded = self._throw_into(pending, throw_exc)
                    else:
                        yielded = pending.send(value)
                except StopIteration as stop:
                    self._pending = None
                    value = stop.value
                    throw_exc = None
                    continue
                except _Raise as exc:
                    self._pending = None
                    if _matches_exception(self.interp, exc.value,
                                          StopIteration):
                        # An awaited iterator signalling its
                        # return value, not an error.
                        value = _stop_value(exc.value)
                        throw_exc = None
                        continue
                    value = None
                    throw_exc = exc.value
                    inner_value = exc.value
                    inner_frames = exc.pyro_frames
                    continue
                except _PyroRaised as exc:
                    self._pending = None
                    if _matches_exception(self.interp, exc.value,
                                          StopIteration):
                        value = _stop_value(exc.value)
                        throw_exc = None
                        continue
                    value = None
                    throw_exc = exc.value
                    inner_value = exc.value
                    inner_frames = exc.pyro_frames
                    continue
                except BaseException as exc:
                    self._pending = None
                    value = None
                    throw_exc = exc
                    inner_value = exc
                    inner_frames = getattr(exc, "pyro_frames", None)
                    continue
                return ("future", yielded)
            # Throwing into a body that never started raises at
            # once without running it, so no PEP 479 conversion
            # applies to that throw, like CPython.
            unstarted_throw = throw_exc is not None and \
                not self._gen._started
            try:
                if throw_exc is not None:
                    item = self._gen.throw(throw_exc)
                else:
                    item = self._gen.send(value)
            except StopIteration as stop:
                self.finished = True
                return ("return", stop.value)
            except _Raise as exc:
                self.finished = True
                if not unstarted_throw:
                    error = self._pep479(exc.value)
                    if error is not None:
                        converted = _Raise(error)
                        converted.pyro_frames = exc.pyro_frames
                        raise self._convert(converted)
                if inner_frames and exc.value is inner_value:
                    # The exception came from the awaited coroutine on
                    # its own thread; stitch its frames after this
                    # body's so the traceback shows the whole chain.
                    merged = list(exc.pyro_frames or [])
                    for frame in inner_frames:
                        if frame not in merged:
                            merged.append(frame)
                    exc.pyro_frames = merged
                raise self._convert(exc)
            except BaseException as exc:
                self.finished = True
                if not unstarted_throw:
                    error = self._pep479(exc)
                    if error is not None:
                        raise error
                raise
            value = None
            throw_exc = None
            if isinstance(item, _AwaitRequest):
                awaitable = item.awaitable
                # The parked body thread's frame may retain the
                # request; do not let it retain the awaitable
                # (and, through a finished step, an async
                # generator awaiting its finalizer).
                item.awaitable = None
                try:
                    self._pending = _await_iterator(self.interp,
                                                    awaitable)
                except _Raise as exc:
                    throw_exc = exc.value
                except _PyroRaised as exc:
                    throw_exc = exc.value
                except BaseException as exc:
                    throw_exc = exc
                continue
            if yield_is_item:
                return ("item", item)
            throw_exc = RuntimeError("yield inside a coroutine")

    def _throw_into(self, pending, exc):
        throw = getattr(pending, "throw", None)
        if throw is None and isinstance(pending, _PyIterator):
            throw = self.interp._delegate_method(pending, "throw")
        if throw is None:
            _raise_value(exc)
        if isinstance(exc, PyInstance) and not isinstance(
                pending, (PyroCoroutine, _AsyncGenStep, _ThreadGenerator)):
            exc = _PyroRaised(exc)
        return throw(exc)

    def _convert(self, exc):
        value = exc.value
        if isinstance(value, PyInstance) or \
                not isinstance(value, BaseException):
            wrapped = _PyroRaised(value)
            wrapped.pyro_frames = exc.pyro_frames
            return wrapped
        try:
            value.pyro_frames = exc.pyro_frames
        except Exception:
            pass
        return value

    def close(self):
        if self.finished:
            return
        if self._pending is not None:
            pending = self._pending
            self._pending = None
            close = getattr(pending, "close", None)
            if close is not None:
                try:
                    close()
                except Exception:
                    pass
        try:
            kind, _result = self.resume(throw_exc=GeneratorExit())
        except GeneratorExit:
            return
        except _PyroRaised as exc:
            if isinstance(exc.value, GeneratorExit):
                return
            raise
        if kind == "return":
            return
        self.finished = True
        raise RuntimeError("coroutine ignored GeneratorExit")


def _await_iterator(interp, awaitable):
    """Return a send/throw iterator driving an awaited object."""
    if isinstance(awaitable, (PyroCoroutine, _AsyncGenStep)):
        return awaitable
    if isinstance(awaitable, PyInstance):
        method = awaitable.cls.lookup("__await__")
        if method is None:
            raise TypeError("object %r can't be used in 'await' "
                            "expression" % awaitable.cls.name)
        result = interp.call_value(interp.bind_maybe(method, awaitable),
                                   [], {}, None)
        if isinstance(result, (PyroCoroutine, _AsyncGenStep,
                               _ThreadGenerator)):
            return result
        if isinstance(result, PyInstance):
            return _PyIterator(interp, result, None)
        if hasattr(result, "__next__"):
            return result
        raise TypeError("__await__() returned non-iterator of type %r"
                        % type(result).__name__)
    await_method = getattr(awaitable, "__await__", None)
    if await_method is None:
        raise TypeError("object %r can't be used in 'await' expression"
                        % type(awaitable).__name__)
    return iter(await_method())


class PyroCoroutine(collections.abc.Coroutine):
    """What calling an async def returns.

    Subclassing collections.abc.Coroutine is what lets the real
    asyncio recognise and drive it (asyncio.run, create_task, gather).
    """

    def __init__(self, interp, name, executor):
        self._driver = _AsyncDriver(interp, executor,
                                    kind="coroutine")
        self.__name__ = name
        self.__qualname__ = name
        self._frame_record = None

    @property
    def cr_frame(self):
        if self._driver.finished or self._frame_record is None:
            return None
        return self._frame_record.materialize()

    @property
    def cr_code(self):
        if self._frame_record is None:
            return None
        return self._frame_record.code

    @property
    def cr_running(self):
        return bool(self._driver.started
                    and not self._driver.finished
                    and self._frame_record is not None
                    and self._frame_record.state == "executing")

    @property
    def cr_await(self):
        return self._driver._pending

    def send(self, value):
        if self._driver.finished:
            # A finished (or closed) coroutine cannot be driven
            # again, like CPython; only the send that finishes
            # it raises StopIteration with the return value.
            raise RuntimeError("cannot reuse already awaited "
                               "coroutine")
        if value is not None and not self._driver.started:
            raise TypeError("can't send non-None value to a "
                            "just-started coroutine")
        kind, result = self._driver.resume(value)
        if kind == "return":
            raise _return_stop_iteration(result)
        return result

    def throw(self, *args):
        if self._driver.finished:
            raise RuntimeError("cannot reuse already awaited "
                               "coroutine")
        exc = _normalize_throw(self._driver.interp, args)
        kind, result = self._driver.resume(throw_exc=exc)
        if kind == "return":
            raise _return_stop_iteration(result)
        return result

    def close(self):
        self._driver.close()

    def __await__(self):
        value = None
        while True:
            try:
                yielded = self.send(value)
            except StopIteration as stop:
                return stop.value
            value = yield yielded

    def __repr__(self):
        return "<coroutine %s>" % self.__name__


class _AsyncGenStep(collections.abc.Coroutine):
    """The awaitable __anext__() returns: one step of an async gen.

    A Coroutine subclass so asyncio can drive it directly
    (create_task(anext(...)), gather(agen.aclose()) in
    loop.shutdown_asyncgens())."""

    def __init__(self, agen, action="next", send_value=None,
                 throw_args=None):
        self._agen = agen
        self._action = action
        self._send_value = send_value
        self._throw_args = throw_args
        self._started = False
        self._done = False

    def _op_name(self):
        return {"close": "aclose", "throw": "athrow"}.get(
            self._action, "anext")

    def _check_driveable(self):
        if self._done:
            pair = "aclose()/athrow()" if self._action in (
                "close", "throw") else "__anext__()/asend()"
            raise RuntimeError("cannot reuse already awaited "
                               + pair)
        running = self._agen._running_step
        if running is not None and running is not self:
            raise RuntimeError(
                "%s(): asynchronous generator is already running"
                % self._op_name())

    def _finish_step(self):
        self._done = True
        if self._agen is not None:
            if self._agen._running_step is self:
                self._agen._running_step = None
            # A completed step must not keep the generator
            # alive: frames and queues may retain the step
            # itself long after it finished.
            self._agen = None

    def _map(self, kind, result):
        if kind == "future":
            return result
        if self._action == "close":
            if kind == "return":
                raise StopIteration(None)
            raise RuntimeError("async generator ignored GeneratorExit")
        if kind == "item":
            raise StopIteration(result)
        raise StopAsyncIteration()

    def send(self, value):
        self._check_driveable()
        driver = self._agen._driver
        if driver.finished:
            self._finish_step()
            if self._action in ("close", "throw"):
                # aclose()/athrow() on a finished async
                # generator complete with None, like CPython.
                raise StopIteration(None)
            raise StopAsyncIteration()
        self._agen._running_step = self
        try:
            if not self._started:
                self._started = True
                if self._action == "close":
                    kind, result = driver.resume(
                        throw_exc=GeneratorExit(), yield_is_item=True)
                elif self._action == "throw":
                    exc = _normalize_throw(driver.interp,
                                           self._throw_args)
                    if not driver.started:
                        # Throwing into a just-started async generator
                        # raises at once and closes it, like CPython.
                        driver.finished = True
                        _raise_value(exc)
                    kind, result = driver.resume(throw_exc=exc,
                                                 yield_is_item=True)
                elif self._action == "send":
                    if not driver.started and \
                            self._send_value is not None:
                        raise TypeError(
                            "can't send non-None value to a "
                            "just-started async generator")
                    kind, result = driver.resume(self._send_value,
                                                 yield_is_item=True)
                else:
                    kind, result = driver.resume(value, yield_is_item=True)
            else:
                kind, result = driver.resume(value, yield_is_item=True)
        except GeneratorExit:
            self._finish_step()
            if self._action == "close":
                raise StopIteration(None)
            raise
        except BaseException:
            self._finish_step()
            raise
        # No StopAsyncIteration conversion here: the driver
        # already turns one escaping the body into a
        # RuntimeError (PEP 479), and one thrown into a
        # just-started async generator raises raw, like
        # CPython.  A future means the body is suspended at
        # an await and this step is still the running one;
        # anything else completes the step.
        if kind == "future":
            return result
        self._finish_step()
        return self._map(kind, result)

    def throw(self, *args):
        self._check_driveable()
        driver = self._agen._driver
        exc = _normalize_throw(driver.interp, args)
        if driver.finished:
            self._finish_step()
            _raise_value(exc)
        self._started = True
        self._agen._running_step = self
        try:
            kind, result = driver.resume(throw_exc=exc,
                                         yield_is_item=True)
        except BaseException:
            self._finish_step()
            raise
        if kind == "future":
            return result
        self._finish_step()
        return self._map(kind, result)

    def close(self):
        if self._done:
            return
        was_started = self._started
        driver = self._agen._driver
        self._finish_step()
        if not was_started:
            # Closing a step that never ran leaves the async
            # generator itself open, like CPython.
            return
        try:
            driver.close()
        except Exception:
            pass

    def __await__(self):
        value = None
        while True:
            try:
                yielded = self.send(value)
            except StopIteration as stop:
                return stop.value
            value = yield yielded


async def _aclose_agen(agen):
    await agen.aclose()


async def _aclose_nothing():
    return None


def _make_loop_proxy(agen):
    """Registered in a loop's _asyncgens set in place of the
    async generator itself, so loop.shutdown_asyncgens() can
    aclose it even when the generator is an interpreted object
    (Pyroboros running Pyroboros) with no host aclose().  A
    plain function with an aclose attribute pointing at
    itself, so the host loop can call aclose() on it at any
    nesting level (functions accept weak references, unlike
    SimpleNamespace); the reference back to the generator is
    weak, so the generator (which holds the proxy) is not
    kept alive by a cycle and its finalizer fires on
    refcount drop, like CPython's WeakSet."""
    agen_ref = weakref.ref(agen)

    def proxy():
        target = agen_ref()
        if target is None:
            return _aclose_nothing()
        return _aclose_agen(target)

    proxy.aclose = proxy
    return proxy


def _asyncio_hook_loop(hook, name):
    """The event loop when `hook` is asyncio's own asyncgen
    hook (installed while a loop runs), else None."""
    if getattr(hook, "__name__", None) != name:
        return None
    loop = getattr(hook, "__self__", None)
    if loop is None or not hasattr(loop, "_asyncgens"):
        return None
    return loop


class PyroAsyncGenerator(collections.abc.AsyncGenerator):
    """What calling an async def with yield returns."""

    def __init__(self, interp, name, executor):
        self._driver = _AsyncDriver(interp, executor,
                                    kind="async generator")
        self.__name__ = name
        self._iterated = False
        self._running_step = None
        self._finalized = False
        self._loop_proxy = None
        self._loop = None
        self._frame_record = None

    @property
    def ag_frame(self):
        if self._driver.finished or self._frame_record is None:
            return None
        return self._frame_record.materialize()

    @property
    def ag_code(self):
        if self._frame_record is None:
            return None
        return self._frame_record.code

    @property
    def ag_running(self):
        return bool(self._driver.started
                    and not self._driver.finished
                    and self._frame_record is not None
                    and self._frame_record.state == "executing")

    @property
    def ag_await(self):
        return self._driver._pending

    def _register_with_loop(self, loop):
        if loop._asyncgens_shutdown_called:
            warnings.warn(
                "asynchronous generator %r was scheduled after "
                "loop.shutdown_asyncgens() call" % (self,),
                ResourceWarning, source=loop)
        self._loop = loop
        self._loop_proxy = _make_loop_proxy(self)
        loop._asyncgens.add(self._loop_proxy)

    def _firstiter(self):
        # The first __anext__/asend/athrow/aclose call (not the
        # first await of it) fires the firstiter hook, like
        # CPython.  asyncio's hook registers the generator for
        # shutdown_asyncgens(); a proxy is registered instead
        # so shutdown can aclose interpreted generators too.
        if self._iterated:
            return
        self._iterated = True
        hook = sys.get_asyncgen_hooks().firstiter
        if hook is None:
            # Asyncgen hooks are per-thread, and an async body
            # runs on its own thread with the driving loop
            # lent to it, so asyncio's hook (installed in the
            # loop thread) is invisible here.  Registering
            # with the running loop is what that hook does.
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            if hasattr(loop, "_asyncgens"):
                self._register_with_loop(loop)
            return
        loop = _asyncio_hook_loop(hook,
                                  "_asyncgen_firstiter_hook")
        if loop is None:
            hook(self)
            return
        self._register_with_loop(loop)

    def __aiter__(self):
        return self

    def __anext__(self):
        self._firstiter()
        return _AsyncGenStep(self)

    def aclose(self):
        self._firstiter()
        return _AsyncGenStep(self, action="close")

    def asend(self, value):
        self._firstiter()
        return _AsyncGenStep(self, action="send", send_value=value)

    def athrow(self, *args):
        self._firstiter()
        return _AsyncGenStep(self, action="throw", throw_args=args)

    def __del__(self):
        # Finalizer, like CPython: only a generator that was
        # iterated and has not finished is finalized.  A
        # custom finalizer hook decides what happens (it is
        # responsible for aclose()); asyncio's hook schedules
        # aclose() on its loop; with no hook the default
        # schedules on a running loop, or drives aclose()
        # synchronously when there is none.
        try:
            if not self._iterated or self._finalized or \
                    self._driver.finished:
                return
        except Exception:
            return
        self._finalized = True
        hook = sys.get_asyncgen_hooks().finalizer
        if hook is not None:
            loop = _asyncio_hook_loop(
                hook, "_asyncgen_finalizer_hook")
            if loop is None:
                hook(self)
                return
            if self._loop_proxy is not None:
                loop._asyncgens.discard(self._loop_proxy)
            if not loop.is_closed():
                loop.call_soon_threadsafe(
                    loop.create_task, _aclose_agen(self))
            return
        if self._loop is not None and self._loop_proxy is not None:
            # The default finalizer takes over from
            # shutdown_asyncgens(), like asyncio's hook does.
            try:
                self._loop._asyncgens.discard(self._loop_proxy)
            except Exception:
                pass
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None and not loop.is_closed():
            loop.create_task(_aclose_agen(self))
            return
        captured = self._driver._gen._loop
        if captured is not None and not captured.is_closed() \
                and captured.is_running():
            captured.call_soon_threadsafe(
                captured.create_task, _aclose_agen(self))
            return
        step = self.aclose()
        while True:
            try:
                step.send(None)
            except StopIteration:
                return
            # The body awaited something with no loop to drive
            # it; it cannot finish synchronously.
            step.close()
            raise RuntimeError(
                "async generator ignored GeneratorExit")

    def __repr__(self):
        return "<async_generator %s>" % self.__name__


class _AnextDefault(collections.abc.Coroutine):
    """The awaitable anext(iterator, default) returns: awaiting
    it yields the next item, or the default when the async
    iterator raises StopAsyncIteration, like CPython."""

    def __init__(self, interp, awaitable, default):
        self._interp = interp
        self._awaitable = awaitable
        self._default = default
        self._iterator = None
        self._done = False

    def _drive(self, value=None, throw_exc=None):
        if self._done:
            raise RuntimeError("cannot reuse already awaited "
                               "anext()")
        if self._iterator is None:
            if throw_exc is None and value is not None:
                raise TypeError("can't send non-None value to a "
                                "just-started anext()")
            try:
                self._iterator = _await_iterator(self._interp,
                                                 self._awaitable)
            except BaseException:
                self._done = True
                raise
        try:
            if throw_exc is not None:
                throw = getattr(self._iterator, "throw", None)
                if throw is None and isinstance(self._iterator,
                                                _PyIterator):
                    throw = self._interp._delegate_method(
                        self._iterator, "throw")
                if throw is None:
                    _raise_value(throw_exc)
                return throw(throw_exc)
            return self._iterator.send(value)
        except StopIteration as stop:
            self._done = True
            raise StopIteration(stop.value)
        except StopAsyncIteration:
            self._done = True
            raise StopIteration(self._default)
        except (_Raise, _PyroRaised) as exc:
            self._done = True
            if self._interp.exception_matches(exc.value,
                                              StopAsyncIteration):
                raise StopIteration(self._default)
            raise
        except BaseException:
            self._done = True
            raise

    def send(self, value):
        return self._drive(value)

    def throw(self, *args):
        exc = _normalize_throw(self._interp, args)
        return self._drive(throw_exc=exc)

    def close(self):
        self._done = True
        target = self._iterator if self._iterator is not None \
            else self._awaitable
        close = getattr(target, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                pass

    def __await__(self):
        value = None
        while True:
            try:
                yielded = self.send(value)
            except StopIteration as stop:
                return stop.value
            value = yield yielded


_OBJECT_DIR = (
    "__class__", "__delattr__", "__dir__", "__doc__", "__eq__",
    "__format__", "__ge__", "__getattribute__", "__getstate__",
    "__gt__", "__hash__", "__init__", "__init_subclass__",
    "__le__", "__lt__", "__ne__", "__new__", "__reduce__",
    "__reduce_ex__", "__repr__", "__setattr__", "__sizeof__",
    "__str__", "__subclasshook__")

_FUNCTION_DIR = (
    "__annotations__", "__builtins__", "__call__", "__class__",
    "__closure__", "__code__", "__defaults__", "__delattr__",
    "__dict__", "__dir__", "__doc__", "__eq__", "__format__",
    "__ge__", "__get__", "__getattribute__", "__getstate__",
    "__globals__", "__gt__", "__hash__", "__init__",
    "__init_subclass__", "__kwdefaults__", "__le__", "__lt__",
    "__module__", "__name__", "__ne__", "__new__", "__qualname__",
    "__reduce__", "__reduce_ex__", "__repr__", "__setattr__",
    "__sizeof__", "__str__", "__subclasshook__", "__type_params__")

_METHOD_DIR = (
    "__call__", "__class__", "__delattr__", "__dir__", "__doc__",
    "__eq__", "__format__", "__func__", "__ge__",
    "__getattribute__", "__getstate__", "__gt__", "__hash__",
    "__init__", "__init_subclass__", "__le__", "__lt__", "__ne__",
    "__new__", "__reduce__", "__reduce_ex__", "__repr__",
    "__self__", "__setattr__", "__sizeof__", "__str__",
    "__subclasshook__")


class _Cell:
    """A closure cell, like types.CellType: cell_contents is
    the captured variable's current value."""

    def __init__(self, contents):
        self.cell_contents = contents

    def __repr__(self):
        return "<cell: %r>" % (self.cell_contents,)


class _FunctionCode:
    """Enough of a code object for inspect/library code:
    co_name/co_varnames/co_filename/co_firstlineno and friends,
    derived from the interpreted function, or described directly
    for a module/class/genexp frame (which has no function)."""

    _pyroboros_code = True

    __slots__ = ("_co_name", "_co_qualname", "_co_varnames", "_co_argcount", "_co_posonlyargcount", "_co_kwonlyargcount", "_co_filename", "_co_firstlineno", "_co_freevars", "_co_cellvars", "_co_consts", "_co_names", "_co_flags", "_co_nlocals", "_co_stacksize", "_co_code", "_co_linetable", "_co_lnotab", "_co_exceptiontable",)

    @property
    def co_name(self):
        return self._co_name

    @property
    def co_qualname(self):
        return self._co_qualname

    @property
    def co_varnames(self):
        return self._co_varnames

    @property
    def co_argcount(self):
        return self._co_argcount

    @property
    def co_posonlyargcount(self):
        return self._co_posonlyargcount

    @property
    def co_kwonlyargcount(self):
        return self._co_kwonlyargcount

    @property
    def co_filename(self):
        return self._co_filename

    @property
    def co_firstlineno(self):
        return self._co_firstlineno

    @property
    def co_freevars(self):
        return self._co_freevars

    @property
    def co_cellvars(self):
        return self._co_cellvars

    @property
    def co_consts(self):
        return self._co_consts

    @property
    def co_names(self):
        return self._co_names

    @property
    def co_flags(self):
        return self._co_flags

    @property
    def co_nlocals(self):
        return self._co_nlocals

    @property
    def co_stacksize(self):
        return self._co_stacksize

    @property
    def co_code(self):
        return self._co_code

    @property
    def co_linetable(self):
        return self._co_linetable

    @property
    def co_lnotab(self):
        return self._co_lnotab

    @property
    def co_exceptiontable(self):
        return self._co_exceptiontable

    def __init__(self, func=None, name=None, qualname=None,
                 filename=None, firstlineno=0, varnames=(),
                 flags=0, consts=(None,), freevars=(), cellvars=(),
                 argcount=0, posonlyargcount=0, kwonlyargcount=0,
                 names=()):
        if func is not None:
            params = func.params
            positional = params["posonly"] + params["args"]
            # CPython's co_varnames order: positional, keyword-only,
            # *args, **kwargs, then the other locals (cell variables
            # live in co_cellvars instead).
            varnames = list(positional) + list(params["kwonly"])
            if params["vararg"]:
                varnames.append(params["vararg"])
            if params["kwarg"]:
                varnames.append(params["kwarg"])
            locals_ = func.local_names or set()
            if locals_:
                captured, _makes = _captured_names(
                    func.body, locals_)
                cellvars = tuple(sorted(captured & locals_))
            varnames += sorted(
                name for name in locals_
                if name not in varnames and name not in cellvars)
            name = func.name
            qualname = func.qualname
            filename = func.filename
            firstlineno = func.line
            argcount = len(params["posonly"]) + len(params["args"])
            posonlyargcount = len(params["posonly"])
            kwonlyargcount = len(params["kwonly"])
            freevars = _true_freevars(func)
            consts = (func.doc,)
            names = _code_names(func)
            flags = 0x01 | 0x02  # CO_OPTIMIZED | CO_NEWLOCALS
            if params["vararg"]:
                flags |= 0x04
            if params["kwarg"]:
                flags |= 0x08
            if func.is_generator and func.is_async:
                flags |= 0x200
            elif func.is_generator:
                flags |= 0x20
            elif func.is_async:
                flags |= 0x80
        self._co_name = name
        self._co_qualname = qualname if qualname is not None else name
        self._co_varnames = tuple(varnames)
        self._co_argcount = argcount
        self._co_posonlyargcount = posonlyargcount
        self._co_kwonlyargcount = kwonlyargcount
        self._co_filename = filename
        self._co_firstlineno = firstlineno
        self._co_freevars = tuple(freevars)
        self._co_cellvars = tuple(cellvars)
        self._co_consts = tuple(consts)
        self._co_names = tuple(names)
        self._co_flags = flags
        self._co_nlocals = len(self.co_varnames)
        self._co_stacksize = 0
        self._co_code = b""
        self._co_linetable = b""
        self._co_lnotab = b""
        self._co_exceptiontable = b""

    def co_lines(self):
        yield (0, 0, self.co_firstlineno)

    def co_positions(self):
        yield (self.co_firstlineno, self.co_firstlineno, None, None)

    def replace(self, **kwargs):
        fields = {
            "co_name": "name", "co_qualname": "qualname",
            "co_filename": "filename",
            "co_firstlineno": "firstlineno",
            "co_varnames": "varnames", "co_flags": "flags",
            "co_consts": "consts", "co_freevars": "freevars",
            "co_cellvars": "cellvars", "co_argcount": "argcount",
            "co_posonlyargcount": "posonlyargcount",
            "co_kwonlyargcount": "kwonlyargcount",
            "co_names": "names",
        }
        values = {
            "name": self.co_name, "qualname": self.co_qualname,
            "filename": self.co_filename,
            "firstlineno": self.co_firstlineno,
            "varnames": self.co_varnames, "flags": self.co_flags,
            "consts": self.co_consts, "freevars": self.co_freevars,
            "cellvars": self.co_cellvars,
            "argcount": self.co_argcount,
            "posonlyargcount": self.co_posonlyargcount,
            "kwonlyargcount": self.co_kwonlyargcount,
            "names": self.co_names,
        }
        for key, value in kwargs.items():
            if key not in fields:
                raise TypeError(
                    "%r is an invalid keyword argument for "
                    "replace()" % key)
            values[fields[key]] = value
        return _FunctionCode(**values)

    def __dir__(self):
        return [
            "__class__", "__delattr__", "__dir__", "__doc__",
            "__eq__", "__format__", "__ge__", "__getattribute__",
            "__getstate__", "__gt__", "__hash__", "__init__",
            "__init_subclass__", "__le__", "__lt__", "__ne__",
            "__new__", "__reduce__", "__reduce_ex__", "__repr__",
            "__setattr__", "__sizeof__", "__str__",
            "__subclasshook__", "co_argcount", "co_cellvars",
            "co_code", "co_consts", "co_exceptiontable",
            "co_filename", "co_firstlineno", "co_flags",
            "co_freevars", "co_kwonlyargcount", "co_lines",
            "co_linetable", "co_lnotab", "co_name", "co_names",
            "co_nlocals", "co_positions", "co_posonlyargcount",
            "co_qualname", "co_stacksize", "co_varnames",
            "replace"]

    def __repr__(self):
        return "<code object %s at %#x, file %r, line %d>" % (
            self.co_name, id(self), self.co_filename,
            self.co_firstlineno)


def _function_code(func):
    """The function's code object, built once and shared by
    __code__, frame.f_code and gi_code/cr_code/ag_code, like
    CPython."""
    code = func._function_code
    if code is None:
        code = _FunctionCode(func)
        func._function_code = code
        if func._unbound is not None:
            func._unbound._function_code = code
    return code


class _FrameRecord:
    """One interpreted activation: module, class body, function,
    lambda, genexp, generator/coroutine body.  Records are cheap
    and always kept (the traceback snapshot and f_back chain need
    them); the user-visible frame object is materialized lazily,
    once, and then shared, so identity matches CPython
    (currentframe() is currentframe(), a callee's f_back is the
    caller's frame object)."""

    __slots__ = (
        "interp", "filename", "line", "name", "code",
        "globals_dict", "locals_provider", "_back_strong",
        "_back_weak", "frame_obj",
        "trace", "trace_lines", "trace_opcodes", "state",
        "locals_dict", "synced_keys", "overlays", "pc",
        "clear_callback", "cleared", "finish_callback",
        "__weakref__")

    def __init__(self, interp, filename, line, name, code,
                 globals_dict, locals_provider):
        self.interp = interp
        self.filename = filename
        self.line = line
        self.name = name
        self.code = code
        self.globals_dict = globals_dict
        # A live dict for module/class scopes, a callable
        # returning a snapshot for function scopes.
        self.locals_provider = locals_provider
        self._back_strong = None
        self._back_weak = None
        self.frame_obj = None
        self.trace = interp._trace_func if interp is not None \
            else None
        self.trace_lines = True
        self.trace_opcodes = False
        # created (generator/coroutine not started), executing,
        # parked (suspended at a yield/await), finished.
        self.state = "created"
        self.locals_dict = None
        self.synced_keys = set()
        # Comprehension target dicts currently inlined in this
        # frame (tree-walker); the VM merges its targets through
        # the locals provider instead.
        self.overlays = []
        self.pc = -1
        self.clear_callback = None
        self.cleared = False
        # Set for generator/coroutine/async-generator frames:
        # clearing a suspended such frame closes the generator
        # (gi_frame becomes None) like CPython.
        self.finish_callback = None

    @property
    def back(self):
        if self._back_strong is not None:
            return self._back_strong
        if self._back_weak is not None:
            return self._back_weak()
        return None

    @back.setter
    def back(self, record):
        self._back_strong = record
        self._back_weak = None

    def set_weak_back(self, record):
        """The await link: an awaited coroutine/async-generator
        frame chains back to its awaiter, but weakly -- a
        strong link would let a parked body thread retain the
        awaiter's frame (and through its locals the awaited
        object itself), breaking async-generator finalizers."""
        self._back_strong = None
        self._back_weak = weakref.ref(record) \
            if record is not None else None

    def materialize(self):
        if self.frame_obj is None:
            self.frame_obj = frame(self)
        return self.frame_obj

    def synced_locals(self):
        """f_locals / locals() for this frame.  Module and class
        scopes are the live namespace dict itself; a function
        scope is one cached dict re-synced from the real locals
        on every access, so writes to a real local are
        overwritten by its value (and deleting one brings it
        back), while a brand-new key persists -- CPython's
        fast-locals dict behaviour."""
        if self.cleared and self.locals_dict is not None:
            return self.locals_dict
        provider = self.locals_provider
        if isinstance(provider, dict) and not self.overlays:
            return provider
        snapshot = dict(provider() if callable(provider)
                        else provider)
        for overlay in self.overlays:
            snapshot.update(overlay)
        if self.locals_dict is None:
            self.locals_dict = {}
        result = self.locals_dict
        for key in self.synced_keys - set(snapshot):
            result.pop(key, None)
        result.update(snapshot)
        self.synced_keys = set(snapshot)
        return result

    def clear(self):
        if self.state == "executing":
            raise RuntimeError("cannot clear an executing frame")
        if self.finish_callback is not None:
            # A suspended generator/coroutine frame: CPython
            # closes the generator; the detached frame keeps
            # its last locals snapshot.
            self.locals_dict = dict(self.synced_locals())
            self.cleared = True
            if self.clear_callback is not None:
                self.clear_callback()
            self.finish_callback()
            self.state = "finished"
            return
        if self.clear_callback is not None:
            self.clear_callback()


def _attach_frame_record(obj, record):
    """Give a generator/coroutine/async-generator its frame
    record, including the close-on-clear behaviour."""
    obj._frame_record = record
    driver = getattr(obj, "_driver", None)
    if driver is not None:
        driver._gen._frame_record = record
    ref = weakref.ref(obj)

    def finish():
        target = ref()
        if target is None:
            return
        target_driver = getattr(target, "_driver", None)
        if target_driver is not None:
            target_driver.finished = True
            target_driver._gen._finished = True
        else:
            target._finished = True

    record.finish_callback = finish


_FRAME_DIR = [
    "__class__", "__delattr__", "__dir__", "__doc__", "__eq__",
    "__format__", "__ge__", "__getattribute__", "__getstate__",
    "__gt__", "__hash__", "__init__", "__init_subclass__",
    "__le__", "__lt__", "__ne__", "__new__", "__reduce__",
    "__reduce_ex__", "__repr__", "__setattr__", "__sizeof__",
    "__str__", "__subclasshook__", "clear", "f_back",
    "f_builtins", "f_code", "f_globals", "f_lasti", "f_lineno",
    "f_locals", "f_trace", "f_trace_lines", "f_trace_opcodes"]


class frame:
    """An interpreted frame object, like CPython's frame type.
    f_trace/f_trace_lines/f_trace_opcodes are stored but never
    invoked: Pyroboros does not run trace functions."""

    __slots__ = ("_record",)

    _pyroboros_frame = True

    def __init__(self, record):
        self._record = record

    @property
    def f_back(self):
        back = self._record.back
        return back.materialize() if back is not None else None

    @property
    def f_code(self):
        return self._record.code

    @property
    def f_globals(self):
        return self._record.globals_dict

    @property
    def f_locals(self):
        return self._record.synced_locals()

    @property
    def f_builtins(self):
        globals_dict = self._record.globals_dict or {}
        builtins_dict = globals_dict.get("__builtins__")
        if isinstance(builtins_dict, dict):
            return builtins_dict
        interp = self._record.interp
        return interp.builtins if interp is not None else {}

    @property
    def f_lineno(self):
        return self._record.line

    @f_lineno.setter
    def f_lineno(self, value):
        raise ValueError(
            "f_lineno can only be set in a trace function")

    @property
    def f_lasti(self):
        return self._record.pc

    @f_back.setter
    def f_back(self, value):
        raise AttributeError(
            "attribute 'f_back' of 'frame' objects is not "
            "writable")

    @f_back.deleter
    def f_back(self):
        raise AttributeError(
            "attribute 'f_back' of 'frame' objects is not "
            "writable")

    @f_code.setter
    def f_code(self, value):
        raise AttributeError(
            "attribute 'f_code' of 'frame' objects is not "
            "writable")

    @f_code.deleter
    def f_code(self):
        raise AttributeError(
            "attribute 'f_code' of 'frame' objects is not "
            "writable")

    @f_globals.setter
    def f_globals(self, value):
        raise AttributeError(
            "attribute 'f_globals' of 'frame' objects is not "
            "writable")

    @f_globals.deleter
    def f_globals(self):
        raise AttributeError(
            "attribute 'f_globals' of 'frame' objects is not "
            "writable")

    @f_locals.setter
    def f_locals(self, value):
        raise AttributeError(
            "attribute 'f_locals' of 'frame' objects is not "
            "writable")

    @f_locals.deleter
    def f_locals(self):
        raise AttributeError(
            "attribute 'f_locals' of 'frame' objects is not "
            "writable")

    @f_builtins.setter
    def f_builtins(self, value):
        raise AttributeError(
            "attribute 'f_builtins' of 'frame' objects is not "
            "writable")

    @f_builtins.deleter
    def f_builtins(self):
        raise AttributeError(
            "attribute 'f_builtins' of 'frame' objects is not "
            "writable")

    @f_lasti.setter
    def f_lasti(self, value):
        raise AttributeError(
            "attribute 'f_lasti' of 'frame' objects is not "
            "writable")

    @f_lasti.deleter
    def f_lasti(self):
        raise AttributeError(
            "attribute 'f_lasti' of 'frame' objects is not "
            "writable")

    @f_lineno.deleter
    def f_lineno(self):
        raise AttributeError(
            "attribute 'f_lineno' of 'frame' objects is not "
            "writable")

    @property
    def f_trace(self):
        return self._record.trace

    @f_trace.setter
    def f_trace(self, value):
        self._record.trace = value

    @f_trace.deleter
    def f_trace(self):
        self._record.trace = None

    @property
    def f_trace_lines(self):
        return self._record.trace_lines

    @f_trace_lines.setter
    def f_trace_lines(self, value):
        self._record.trace_lines = bool(value)

    @f_trace_lines.deleter
    def f_trace_lines(self):
        self._record.trace_lines = True

    @property
    def f_trace_opcodes(self):
        return self._record.trace_opcodes

    @f_trace_opcodes.setter
    def f_trace_opcodes(self, value):
        self._record.trace_opcodes = bool(value)

    @f_trace_opcodes.deleter
    def f_trace_opcodes(self):
        self._record.trace_opcodes = False

    def clear(self):
        self._record.clear()

    def __dir__(self):
        return list(_FRAME_DIR)

    def __repr__(self):
        record = self._record
        return "<frame at %#x, file %r, line %d, code %s>" % (
            id(self), record.filename, record.line, record.name)


_PYFUNCTION_FIELDS = (
    "interp", "name", "params", "body", "closure", "defaults",
    "kwdefaults", "owner_class", "qualname", "bound_self",
    "_unbound", "is_generator", "is_async", "filename", "line",
    "local_names", "global_names", "nonlocal_names", "free_names",
    "annotations", "type_params", "_code", "_vm_env", "doc",
    "module_name",
    "_defaults_raw", "_kwdefaults_raw", "_function_code")


def _function_defaults_tuple(func):
    if func._defaults_raw is not _UNBOUND:
        return func._defaults_raw
    positional = func.params["posonly"] + func.params["args"]
    defaults = [func.defaults[param] for param in positional
                if param in func.defaults]
    return tuple(defaults) if defaults else None


def _function_kwdefaults_dict(func):
    if func._kwdefaults_raw is not _UNBOUND:
        return func._kwdefaults_raw
    return dict(func.kwdefaults) or None


def _set_function_defaults(func, value):
    if value is not None and not isinstance(value, tuple):
        raise TypeError("__defaults__ must be set to a tuple object")
    func._defaults_raw = value
    positional = func.params["posonly"] + func.params["args"]
    # Mutate in place: a bound method shares this dict with its
    # function, so it sees the new defaults like CPython.
    func.defaults.clear()
    if value:
        # A defaults tuple longer than the parameter list
        # aligns to the last parameters, like CPython.
        aligned = value[-len(positional):] if positional else ()
        names = positional[len(positional) - len(aligned):]
        func.defaults.update(zip(names, aligned))


def _set_function_kwdefaults(func, value):
    if value is not None and not isinstance(value, dict):
        raise TypeError("__kwdefaults__ must be set to a dict object")
    func._kwdefaults_raw = value
    func.kwdefaults.clear()
    if value:
        func.kwdefaults.update(value)


class PyFunction:
    # The interpreter's own fields live in slots so the instance
    # __dict__ holds only user attributes, like a CPython
    # function: f.custom = 1 lands in f.__dict__, and
    # functools.wraps can copy __dict__/__name__/__doc__ across.
    __slots__ = _PYFUNCTION_FIELDS + ("__dict__", "__weakref__")

    def __init__(self, interp, name, params, body, closure, defaults,
                 kwdefaults):
        self.interp = interp
        self.name = name
        self.params = params
        self.body = body
        self.closure = closure
        self.defaults = defaults
        self.kwdefaults = kwdefaults
        self.owner_class = None
        self.qualname = name
        self.bound_self = None
        self._unbound = None
        self.is_generator = _contains_yield(body)
        self.is_async = False
        self.filename = "<pyroboros>"
        self.line = 0
        self.local_names = None
        self.global_names = set()
        self.nonlocal_names = set()
        self.free_names = set()
        self.annotations = {}
        self.type_params = ()
        self._code = _CODE_UNSET
        self._vm_env = None
        self.doc = None
        self.module_name = None
        self._defaults_raw = _UNBOUND
        self._kwdefaults_raw = _UNBOUND
        self._function_code = None

    def bind(self, instance):
        bound = PyFunction(self.interp, self.name, self.params, self.body,
                           self.closure, self.defaults, self.kwdefaults)
        bound.owner_class = self.owner_class
        bound.qualname = self.qualname
        bound.bound_self = instance
        bound._unbound = self._unbound if self._unbound is not None \
            else self
        bound.is_async = self.is_async
        bound.filename = self.filename
        bound.line = self.line
        bound.local_names = self.local_names
        bound.global_names = self.global_names
        bound.nonlocal_names = self.nonlocal_names
        bound.free_names = self.free_names
        bound.annotations = self.annotations
        bound.type_params = self.type_params
        bound._code = self._code
        bound._vm_env = self._vm_env
        bound.doc = self.doc
        bound.module_name = self.module_name
        bound._defaults_raw = self._defaults_raw
        bound._kwdefaults_raw = self._kwdefaults_raw
        bound._function_code = self._function_code
        return bound

    def __getattr__(self, name):
        # Host-side attribute access (functools.wraps, library
        # code): the CPython function attributes, plus user
        # attributes a bound method delegates to its function.
        if name.startswith("_pyro") or name in _PYFUNCTION_FIELDS:
            raise AttributeError(name)
        custom = object.__getattribute__(self, "__dict__")
        if name in custom:
            return custom[name]
        if self.bound_self is not None and self._unbound is not None:
            unbound_custom = object.__getattribute__(
                self._unbound, "__dict__")
            if name in unbound_custom:
                return unbound_custom[name]
        if name == "__name__":
            return self.name
        if name == "__qualname__":
            return self.qualname
        if name == "__doc__":
            return self.doc
        if name == "__module__":
            if self.module_name is not None:
                return self.module_name
            return self.closure.root().vars.get("__name__", "__main__")
        if name == "__annotations__":
            return self.annotations
        if name == "__type_params__":
            return self.type_params
        if name == "__defaults__":
            return _function_defaults_tuple(self)
        if name == "__kwdefaults__":
            return _function_kwdefaults_dict(self)
        if name == "__isabstractmethod__":
            return False
        if name == "__code__":
            return _function_code(self)
        if name == "__globals__":
            return self.closure.root().vars
        if name == "__self__" and self.bound_self is not None:
            return self.bound_self
        if name == "__func__" and self.bound_self is not None:
            return self._unbound if self._unbound is not None else self
        raise AttributeError(name)

    def __setattr__(self, name, value):
        if name in _PYFUNCTION_FIELDS:
            object.__setattr__(self, name, value)
            return
        if self.bound_self is not None:
            raise AttributeError(
                "'method' object has no attribute %r" % name)
        if name in ("__name__", "__qualname__"):
            if not isinstance(value, str):
                raise TypeError(
                    "%s must be set to a string object" % name)
            object.__setattr__(
                self, "name" if name == "__name__" else "qualname",
                value)
            return
        if name == "__doc__":
            object.__setattr__(self, "doc", value)
            return
        if name == "__module__":
            object.__setattr__(self, "module_name", value)
            return
        if name == "__type_params__":
            object.__setattr__(self, "type_params", value)
            return
        if name == "__annotations__":
            if not isinstance(value, dict):
                raise TypeError(
                    "__annotations__ must be set to a dict object")
            object.__setattr__(self, "annotations", value)
            return
        if name == "__defaults__":
            _set_function_defaults(self, value)
            return
        if name == "__kwdefaults__":
            _set_function_kwdefaults(self, value)
            return
        object.__getattribute__(self, "__dict__")[name] = value

    def __delattr__(self, name):
        if name in _PYFUNCTION_FIELDS:
            object.__delattr__(self, name)
            return
        if self.bound_self is not None:
            raise AttributeError(
                "'method' object has no attribute %r" % name)
        if name == "__doc__":
            object.__setattr__(self, "doc", None)
            return
        custom = object.__getattribute__(self, "__dict__")
        if name in custom:
            del custom[name]
            return
        raise AttributeError(name)

    # __doc__/__module__ as data descriptors, like CPython's
    # function type: host code reading f.__doc__ must not get
    # this class's own docstring/module instead.
    @property
    def __doc__(self):
        return self.doc

    @__doc__.setter
    def __doc__(self, value):
        self.doc = value

    @property
    def __module__(self):
        if self.module_name is not None:
            return self.module_name
        return self.closure.root().vars.get("__name__", "__main__")

    @__module__.setter
    def __module__(self, value):
        self.module_name = value

    def __call__(self, *args, **kwargs):
        # Lets host code (e.g. sorted(key=...)) call interpreted
        # functions.  This is a host boundary: an exception the
        # body raises comes out as the real exception, so an
        # ``except`` in library code catches it like CPython.
        return _host_call(self.interp.call_value, self, list(args),
                          kwargs, None)

    def __get__(self, obj, objtype=None):
        # Functions are non-data descriptors, like CPython.
        if obj is None:
            return self
        return self.bind(obj)

    def __repr__(self):
        return "<function %s>" % self.name


# -- PEP 695 type parameters and type aliases ------------------------------
# Implemented in Pyroboros itself, like the dataclasses shim: the host
# typing.TypeVar/TypeAliasType evaluate their bound/value eagerly (or
# not at all -- the attributes are not writable), while CPython
# evaluates a bound, constraints and an alias value lazily, in the
# type-parameter scope, the first time they are read.  These classes
# keep the unevaluated node plus the scope to evaluate it in.  The
# _pyroboros_* markers let the interpreter recognise them even when
# Pyroboros runs Pyroboros (where they are interpreted instances).


class TypeVar:
    _pyroboros_type_param = True
    __module__ = "typing"
    __covariant__ = False
    __contravariant__ = False
    __infer_variance__ = True

    def __init__(self, name, bound_node, interp, env):
        self.__name__ = name
        self._bound_node = bound_node
        self._interp = interp
        self._env = env
        self._bound_cache = _UNBOUND
        self._constraints_cache = _UNBOUND

    def _evaluate_bound(self):
        node = self._bound_node
        if node is None:
            self._bound_cache = None
            self._constraints_cache = ()
        elif node.kind == "tuple":
            # T: (int, str) -- constraints, no bound.
            self._constraints_cache = tuple(
                self._interp.evaluate(elt, self._env)
                for elt in node.elts)
            self._bound_cache = None
        else:
            self._bound_cache = self._interp.evaluate(node, self._env)
            self._constraints_cache = ()

    @property
    def __bound__(self):
        if self._bound_cache is _UNBOUND:
            self._evaluate_bound()
        return self._bound_cache

    @property
    def __constraints__(self):
        if self._constraints_cache is _UNBOUND:
            self._evaluate_bound()
        return self._constraints_cache

    def __repr__(self):
        return self.__name__


class TypeVarTuple:
    _pyroboros_type_param = True
    __module__ = "typing"
    __bound__ = None
    __constraints__ = ()
    __covariant__ = False
    __contravariant__ = False
    __infer_variance__ = True

    def __init__(self, name):
        self.__name__ = name

    def __repr__(self):
        return self.__name__


class _ParamSpecArgs:
    def __init__(self, owner):
        self._owner = owner

    def __repr__(self):
        return self._owner.__name__ + ".args"


class _ParamSpecKwargs:
    def __init__(self, owner):
        self._owner = owner

    def __repr__(self):
        return self._owner.__name__ + ".kwargs"


class ParamSpec:
    _pyroboros_type_param = True
    __module__ = "typing"
    __bound__ = None
    __constraints__ = ()
    __covariant__ = False
    __contravariant__ = False
    __infer_variance__ = True

    def __init__(self, name):
        self.__name__ = name
        self.args = _ParamSpecArgs(self)
        self.kwargs = _ParamSpecKwargs(self)

    def __repr__(self):
        return self.__name__


class TypeAliasType:
    _pyroboros_type_alias = True
    __slots__ = ("_name", "_module", "__type_params__",
                 "_value_node", "_interp", "_env", "_value_cache")

    def __init__(self, name, module, type_params, value_node,
                 interp, env):
        self._name = name
        self._module = module
        self.__type_params__ = type_params
        self._value_node = value_node
        self._interp = interp
        self._env = env
        self._value_cache = _UNBOUND

    @property
    def __name__(self):
        return self._name

    @property
    def __module__(self):
        return self._module

    @property
    def __value__(self):
        if self._value_cache is _UNBOUND:
            self._value_cache = self._interp.evaluate(
                self._value_node, self._env)
        return self._value_cache

    @property
    def __parameters__(self):
        return self.__type_params__

    def __getitem__(self, key):
        if not self.__type_params__:
            raise TypeError(
                "Only generic type aliases are subscriptable")
        return _PyGenericAlias(self, key)

    def __repr__(self):
        return self._name


def _alias_origin_display(origin):
    if isinstance(origin, PyClass):
        module = origin.namespace.get("__module__", "__main__")
        qualname = origin.namespace.get("__qualname__", origin.name)
        return "%s.%s" % (module, qualname)
    if isinstance(origin, TypeAliasType) or \
            getattr(origin, "_pyroboros_type_alias", False):
        return origin.__name__
    if origin is _host_typing.Generic:
        return "typing.Generic"
    module = getattr(origin, "__module__", None)
    qualname = getattr(origin, "__qualname__",
                       getattr(origin, "__name__", None))
    if module and qualname and module != "builtins":
        return "%s.%s" % (module, qualname)
    return qualname or repr(origin)


def _generic_arg_display(arg):
    if isinstance(arg, PyClass):
        return _alias_origin_display(arg)
    if isinstance(arg, PyInstance) and (
            arg.cls.lookup("_pyroboros_type_param") is True or
            arg.cls.lookup("_pyroboros_type_alias") is True):
        # Nested level: the type parameter/alias is an
        # interpreted instance; its name is in its dict.
        return arg.dict.get("__name__") or arg.dict.get("_name") \
            or repr(arg)
    resolved = _resolve_type(arg)
    if resolved is not arg:
        return resolved.__name__
    if isinstance(arg, type):
        return _alias_origin_display(arg)
    return repr(arg)


def _generic_args_display(args):
    return ", ".join(_generic_arg_display(arg) for arg in args)


class _PyGenericAlias:
    """C[int] for an interpreted generic class (or L[int] for a
    generic type alias): __origin__/__args__ like types.GenericAlias,
    repr like CPython (__main__.C[int], L[int])."""

    _pyroboros_generic_alias = True

    def __init__(self, origin, key):
        self.__origin__ = origin
        self.__args__ = key if isinstance(key, tuple) else (key,)

    def __repr__(self):
        return "%s[%s]" % (_alias_origin_display(self.__origin__),
                           _generic_args_display(self.__args__))

    def __eq__(self, other):
        if isinstance(other, _PyGenericAlias):
            return self.__origin__ is other.__origin__ and \
                self.__args__ == other.__args__
        if isinstance(other, types.GenericAlias):
            return self.__origin__ is other.__origin__ and \
                self.__args__ == other.__args__
        return NotImplemented

    def __hash__(self):
        return hash((id(self.__origin__), self.__args__))

    def __getitem__(self, key):
        raise TypeError("%s is not a generic class" % repr(self))

    def __mro_entries__(self, bases):
        return (self.__origin__,)


def _is_type_alias(value):
    return isinstance(value, TypeAliasType) or \
        getattr(value, "_pyroboros_type_alias", False) is True or \
        (isinstance(value, PyInstance) and
         value.cls.lookup("_pyroboros_type_alias") is True)


def _is_generic_alias(value):
    return isinstance(value, (types.GenericAlias, _PyGenericAlias)) or \
        (isinstance(value, PyInstance) and
         value.cls.lookup("_pyroboros_generic_alias") is True)


_MISSING = object()


# list/dict/... are wrapper functions (so they accept interpreted
# iterables); this maps each wrapper back to the real host type so
# isinstance(x, list) and type(x) is list behave like CPython.
_TYPE_WRAPPERS = {}


def _resolve_type(value):
    # A user instance is never a type wrapper, and looking it up
    # would run its __hash__/__eq__ -- on every `is`/`==`
    # comparison, and recursively when Pyroboros runs Pyroboros
    # (the inner __hash__ compares bound_self, which resolves
    # the instance again).  Wrapper functions define neither.
    if isinstance(value, PyInstance) and (
            value.cls.find("__hash__") is not _MISSING or
            value.cls.find("__eq__") is not _MISSING):
        return value
    try:
        return _TYPE_WRAPPERS.get(value, value)
    except TypeError:
        return value




class member_descriptor:
    """The descriptor __slots__ installs for each slot name."""

    def __init__(self, name, owner_name):
        self.name = name
        self.owner_name = owner_name

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        if self.name in obj.slot_values:
            return obj.slot_values[self.name]
        raise AttributeError("%r object has no attribute %r"
                             % (obj.cls.name, self.name))

    def __set__(self, obj, value):
        obj.slot_values[self.name] = value

    def __delete__(self, obj):
        if self.name in obj.slot_values:
            del obj.slot_values[self.name]
            return
        raise AttributeError("%r object has no attribute %r"
                             % (obj.cls.name, self.name))

    def __repr__(self):
        return "<member %r of %r objects>" % (self.name, self.owner_name)


class _HostUnboundMethod:
    """A host method descriptor reached through an interpreted
    subclass (MyList.append): calling it with an instance
    operates on the instance's payload, and it reprs the way
    CPython's method descriptor does."""

    def __init__(self, raw, owner, name):
        self.raw = raw
        self.owner = owner
        self.name = name

    def __call__(self, instance, *args, **kwargs):
        payload = _payload(instance)
        target = instance if payload is _MISSING else payload
        if self.name.startswith("__") and \
                self.name.endswith("__"):
            args = tuple(_unwrap(arg) for arg in args)
        return self.raw.__get__(target, self.owner)(*args, **kwargs)

    def __repr__(self):
        return "<method %r of %r objects>" % (
            self.name, self.owner.__name__)


def _class_display_name(cls):
    return cls.name if isinstance(cls, PyClass) else cls.__name__


def _c3_merge(sequences):
    """C3 merge of MRO sequences; raises TypeError like CPython when
    no consistent order exists.  Identity, not equality, decides
    whether two entries are the same class."""
    sequences = [list(seq) for seq in sequences if seq]
    result = []
    while sequences:
        candidate = None
        for seq in sequences:
            head = seq[0]
            if not any(head is item for other in sequences
                       for item in other[1:]):
                candidate = head
                break
        if candidate is None:
            heads = []
            for seq in sequences:
                if not any(seq[0] is seen for seen in heads):
                    heads.append(seq[0])
            raise TypeError(
                "Cannot create a consistent method resolution\n"
                "order (MRO) for bases %s"
                % ", ".join(_class_display_name(cls) for cls in heads))
        result.append(candidate)
        sequences = [[item for item in seq if item is not candidate]
                     for seq in sequences]
        sequences = [seq for seq in sequences if seq]
    return result


class PyClass:
    def __init__(self, name, bases, namespace, metaclass=None,
                 is_metaclass=False):
        self.name = name
        self.bases = bases
        self.namespace = namespace
        self.metaclass = metaclass
        self.is_metaclass = is_metaclass
        self.type_params = ()
        self.orig_bases = None
        self._interp = None
        self.filename = None
        self.line = 0
        # Defining __eq__ without __hash__ makes instances
        # unhashable, like CPython: __hash__ becomes None in the
        # namespace (a subclass that redefines __eq__ alone loses
        # an inherited __hash__ the same way).  The flag lets the
        # dataclasses shim tell this implied None apart from an
        # explicit ``__hash__ = None`` it must not overwrite.
        self._hash_implied_none = False
        if "__eq__" in namespace and "__hash__" not in namespace:
            namespace["__hash__"] = None
            self._hash_implied_none = True
        self._subclasses = []
        self._full_mro = self._compute_mro()
        self._host_base = self._compute_host_base()
        for value in namespace.values():
            if isinstance(value, PyFunction):
                value.owner_class = self
        # __slots__: instances get no __dict__ unless a base (or an
        # explicit '__dict__' slot) provides one, like CPython.
        self.own_slots = []
        self.has_dict = True
        if "__slots__" in namespace:
            declared = namespace["__slots__"]
            if isinstance(declared, str):
                declared = [declared]
            slots = list(declared)
            for slot in slots:
                mangled = _mangle_name(name, slot)
                if mangled in self.own_slots:
                    continue
                if mangled in namespace:
                    raise ValueError(
                        "%r in __slots__ conflicts with class variable"
                        % mangled)
                if slot not in ("__dict__", "__weakref__") and \
                        mangled not in self.own_slots:
                    self.own_slots.append(mangled)
                    namespace[mangled] = member_descriptor(
                        mangled, name)
            if self.own_slots:
                # Variable-length host types (int, tuple,
                # bytes) do not support nonempty __slots__ in
                # a subtype, direct or indirect, like CPython.
                for base in bases:
                    resolved = _resolve_type(base)
                    host_base = base._host_base \
                        if isinstance(base, PyClass) else resolved
                    if isinstance(host_base, type) and \
                            host_base.__itemsize__:
                        raise TypeError(
                            "nonempty __slots__ not supported "
                            "for subtype of %r"
                            % _class_display_name(base))
            self.has_dict = "__dict__" in slots
            for base in bases:
                if isinstance(base, PyClass):
                    if base.has_dict:
                        self.has_dict = True
                elif isinstance(base, type):
                    # A host base provides an instance __dict__
                    # only when it has a dict offset: plain
                    # Python classes and exceptions do, solid
                    # builtin types (int, list, ...) do not, so
                    # ``class C(int): __slots__ = ()`` instances
                    # really have no __dict__, like CPython.
                    if getattr(base, "__dictoffset__", 0):
                        self.has_dict = True
                else:
                    # e.g. the type builtin: metaclass instances are
                    # classes and always have a namespace.
                    self.has_dict = True
        # Register only once creation has fully succeeded, so a
        # rejected class never shows up in __subclasses__().
        for base in bases:
            if isinstance(base, PyClass):
                base._subclasses.append(self)

    def _compute_mro(self):
        """Full C3 linearization, host bases included (host `object`
        is shown as OBJECT_CLASS so it appears exactly once).
        Raises TypeError for duplicate bases, instance lay-out
        conflicts and inconsistent hierarchies, like CPython."""
        if not self.bases:
            return [self]
        # Builtin wrappers (the int/str/type/... callables) stand
        # for their host types as bases.
        bases = [_resolve_type(base) for base in self.bases]
        for base in bases:
            if not isinstance(base, (PyClass, type)):
                raise TypeError(
                    "metaclass conflict: the metaclass of a derived "
                    "class must be a (non-strict) subclass of the "
                    "metaclasses of all its bases")
            if isinstance(base, type) and \
                    not isinstance(base, PyClass) and \
                    not base.__flags__ & (1 << 10):
                # Py_TPFLAGS_BASETYPE unset: bool, range, ...
                raise TypeError(
                    "type %r is not an acceptable base type"
                    % base.__name__)
        seen = []
        for base in bases:
            if any(base is other for other in seen):
                raise TypeError("duplicate base class %s"
                                % _class_display_name(base))
            seen.append(base)
        # Instance lay-out: two unrelated "solid" bases (int vs
        # str, a __slots__ class vs Exception, ...) cannot be
        # combined.  A host class is solid at the ancestor where
        # its instance size stops matching its parent's, so plain
        # Python classes and ABCs (same size as object) never
        # conflict, exactly like CPython.
        solids = []
        for base in bases:
            solid = self._solid_base(base)
            if solid is not None:
                solids.append(solid)
        for index, solid in enumerate(solids):
            for other in solids[index + 1:]:
                if solid is other:
                    continue
                if isinstance(solid, type) and isinstance(other, type) \
                        and (issubclass(solid, other)
                             or issubclass(other, solid)):
                    continue
                if isinstance(solid, PyClass) \
                        and isinstance(other, PyClass) \
                        and (solid.is_subclass_of(other)
                             or other.is_subclass_of(solid)):
                    continue
                raise TypeError(
                    "multiple bases have instance lay-out conflict")
        sequences = [self._base_mro(base) for base in bases]
        sequences.append(list(bases))
        return [self] + _c3_merge(sequences)

    @staticmethod
    def _solid_base(base):
        for klass in PyClass._base_mro(base):
            if isinstance(klass, PyClass):
                if getattr(klass, "own_slots", None):
                    return klass
            elif isinstance(klass, type):
                solid = klass
                while solid.__base__ is not None and \
                        solid.__basicsize__ == \
                        solid.__base__.__basicsize__:
                    solid = solid.__base__
                return None if solid is object else solid
        return None

    def _compute_host_base(self):
        """The solid host type whose value instances carry, if
        any: ``class MyInt(int)`` instances hold a real host int
        (the payload), ``class MyList(list)`` a real host list,
        and likewise for str/dict/set/tuple/float/bytes/... and
        solid library types (OrderedDict, Decimal, datetime).
        Exception and metaclass bases keep their existing
        representation, and plain host classes / ABCs (same
        instance size as object) carry no payload."""
        for entry in self._full_mro[1:]:
            if not isinstance(entry, type) or entry is object:
                continue
            if issubclass(entry, BaseException) or \
                    issubclass(entry, type):
                return None
            if PyClass._solid_base(entry) is not None:
                return entry
        return None

    @staticmethod
    def _base_mro(base):
        if isinstance(base, PyClass):
            return list(base._full_mro)
        return [OBJECT_CLASS if klass is object else klass
                for klass in base.__mro__]

    def mro(self):
        # Internal view: interpreted classes only, in C3 order.
        # Host bases stay available through _full_mro / __mro__.
        return [cls for cls in self._full_mro
                if isinstance(cls, PyClass)]

    def find(self, name):
        # Walk the full MRO, host entries included: a plain
        # host class / ABC base contributes its mixin methods
        # (Sequence.index, Mapping.get, MutableSequence.append,
        # a library base class's methods), its class/staticmethod
        # and property objects, a __hash__ = None (Mapping/Set
        # are unhashable), and plain class attributes.  Slot
        # wrappers and method descriptors of solid host types
        # stay out -- payload instances reach those through the
        # payload, and object.__init__/__repr__/... must not
        # suddenly look user-defined.
        for cls in self._full_mro:
            if isinstance(cls, PyClass):
                if name in cls.namespace:
                    return cls.namespace[name]
                if name in cls.own_slots:
                    return member_descriptor(name, cls.name)
            elif isinstance(cls, type) and cls is not object:
                if name in cls.__dict__:
                    value = cls.__dict__[name]
                    if isinstance(value, (types.FunctionType,
                                          classmethod,
                                          staticmethod, property)):
                        return value
                    if name == "__hash__" and value is None:
                        return None
                    if not name.startswith("__") and not (
                            type(value).__module__ == "builtins"
                            and type(value).__name__.endswith(
                                "descriptor")):
                        # Plain class attributes; builtin
                        # descriptors (str.upper, int.real,
                        # BaseException.args) stay out --
                        # payload instances reach them through
                        # the payload, exception args through
                        # the instance dict.
                        return value
        return _MISSING

    def abstract_methods(self):
        """The still-abstract method names, like CPython's
        __abstractmethods__: host ABC bases contribute theirs,
        minus whatever the interpreted classes in the MRO
        implement (a name bound to None does not implement)."""
        names = set()
        for cls in self._full_mro:
            if isinstance(cls, type) and \
                    "__abstractmethods__" in cls.__dict__:
                names.update(cls.__dict__["__abstractmethods__"])
        implemented = set()
        for cls in self.mro():
            for attr, value in cls.namespace.items():
                if value is not None:
                    implemented.add(attr)
        return frozenset(names - implemented)

    def lookup(self, name):
        value = self.find(name)
        return None if value is _MISSING else value

    def all_slots(self):
        result = []
        for cls in self.mro():
            for slot in cls.own_slots:
                if slot not in result:
                    result.append(slot)
        return result

    def is_subclass_of(self, other):
        return any(cls is other for cls in self.mro())

    # Host-side views so standard-library code that receives an
    # interpreted class (abc, enum, typing, ...) sees sane values.
    def __call__(self, *args, **kwargs):
        # Host code instantiating the class (functools.partial,
        # map(C, ...), a library factory): go through the
        # interpreter that built it.
        if self._interp is not None:
            return _host_call(self._interp.call_value, self,
                              list(args), kwargs, None)
        return PyInstance(self)

    def __getattr__(self, name):
        # Host attribute access on the class: class attributes
        # and methods from the namespace / host bases, bound
        # the way CPython binds them on a class.
        if name.startswith("_pyro"):
            raise AttributeError(name)
        try:
            namespace = object.__getattribute__(self, "namespace")
        except AttributeError:
            raise AttributeError(name)
        if name == "__name__":
            return self.name
        if name == "__qualname__":
            return namespace.get("__qualname__", self.name)
        if name == "__module__":
            return namespace.get("__module__", "__main__")
        if name == "__dict__":
            return types.MappingProxyType(namespace)
        if name == "__abstractmethods__" and any(
                isinstance(cls, type) and
                "__abstractmethods__" in cls.__dict__
                for cls in self._full_mro):
            return self.abstract_methods()
        value = self.find(name)
        if value is _MISSING and self.metaclass is not None:
            value = self.metaclass.find(name)
            if value is not _MISSING:
                if isinstance(value, PyFunction):
                    return value.bind(self)
                if isinstance(value, _ClassMethod):
                    interp = _find_interp(self)
                    if interp is not None:
                        return _BoundClassMethod(
                            interp, value.func, self)
                if isinstance(value, _StaticMethod):
                    return value.func
                return value
        if value is _MISSING:
            raise AttributeError(
                "type object %r has no attribute %r"
                % (self.name, name))
        if isinstance(value, _StaticMethod):
            return value.func
        if isinstance(value, _ClassMethod):
            interp = _find_interp(self)
            if interp is not None:
                return _BoundClassMethod(interp, value.func, self)
            return value.func
        if isinstance(value, classmethod):
            return types.MethodType(value.__func__, self)
        if isinstance(value, staticmethod):
            return value.__func__
        if isinstance(value, PyInstance):
            method = value.cls.find("__get__")
            if method is not _MISSING:
                return _host_call(_call_instance_dunder, value,
                                  method, (None, self))
        return value

    def __setattr__(self, name, value):
        if name in ("__qualname__", "__module__",
                    "__annotations__"):
            object.__getattribute__(
                self, "namespace")[name] = value
            return
        if name.startswith("_") or name in (
                "name", "bases", "namespace", "metaclass",
                "is_metaclass", "type_params", "orig_bases",
                "own_slots", "has_dict", "filename", "line"):
            object.__setattr__(self, name, value)
            return
        if name == "__name__":
            self.name = value
            return
        namespace = object.__getattribute__(self, "namespace")
        namespace[name] = value
        if isinstance(value, PyFunction):
            value.owner_class = self

    def __delattr__(self, name):
        if name.startswith("_") or name in (
                "name", "bases", "namespace", "metaclass",
                "is_metaclass", "type_params", "orig_bases",
                "own_slots", "has_dict", "filename", "line"):
            object.__delattr__(self, name)
            return
        namespace = object.__getattribute__(self, "namespace")
        if name in namespace:
            del namespace[name]
            return
        raise AttributeError(
            "type object %r has no attribute %r"
            % (self.name, name))

    @property
    def __annotations__(self):
        return self.namespace.get("__annotations__", {})

    @__annotations__.setter
    def __annotations__(self, value):
        self.namespace["__annotations__"] = value

    @property
    def __bases__(self):
        return tuple(
            object if base is OBJECT_CLASS else _resolve_type(base)
            for base in self.bases)

    @property
    def __mro__(self):
        return tuple(self._full_mro)

    def __repr__(self):
        module = self.namespace.get("__module__", "__main__")
        qualname = self.namespace.get("__qualname__", self.name)
        if module == "builtins":
            return "<class '%s'>" % qualname
        return "<class '%s.%s'>" % (module, qualname)


def _payload(value):
    """The host value a host-type subclass instance carries
    (a real int for ``class MyInt(int)``, a real list for
    ``class MyList(list)``), or _MISSING when there is none."""
    if isinstance(value, PyInstance):
        return value.host_value
    return _MISSING


# Host types whose __repr__ is built from type(self).__name__,
# so a subclass reprs with the subclass name (OrderedDict,
# datetime, bytearray, frozenset, ...), unlike Decimal or
# int/str/list, which keep their own format.
_REPR_TYPE_NAME_BASES = {
    ("builtins", "bytearray"), ("builtins", "frozenset"),
    ("collections", "OrderedDict"), ("collections", "Counter"),
    ("collections", "defaultdict"), ("collections", "deque"),
    ("datetime", "date"), ("datetime", "datetime"),
    ("datetime", "time"), ("datetime", "timedelta"),
    ("fractions", "Fraction"), ("array", "array"),
}


def _repr_uses_type_name(host_base):
    return any((klass.__module__, klass.__qualname__)
               in _REPR_TYPE_NAME_BASES
               for klass in host_base.__mro__)


def _payload_text(instance, text):
    """A payload's str/repr text with the host type name
    replaced by the interpreted subclass name where CPython
    builds the text from type(self).__name__ (OD({...}),
    DT(2026, 1, 2), MyFrozen({1}))."""
    host_base = instance.cls._host_base
    if host_base is not None and set in host_base.__mro__:
        # A set subclass reprs with its name (MySet({1}),
        # MySet()), unlike list/dict subclasses.
        if text == "set()":
            return instance.cls.name + "()"
        return "%s(%s)" % (instance.cls.name, text)
    if host_base is None or not _repr_uses_type_name(host_base):
        return text
    for prefix in (host_base.__module__ + "." +
                   host_base.__qualname__ + "(",
                   host_base.__name__ + "("):
        if text.startswith(prefix):
            return instance.cls.name + "(" + text[len(prefix):]
    return text


def _unwrap(value):
    """value with a host-type subclass instance replaced by
    its payload, for handing to host operations that need the
    real int/str/list/... .  Identity and interpreted
    attributes stay on the instance itself; only operations
    that are really the host type's see the payload."""
    payload = _payload(value)
    return value if payload is _MISSING else payload


def _call_bound_dunder(value, args, kwargs=None):
    """Call the bound form a descriptor returned for a dunder.
    Interpreted callables go through call_value directly, not
    their host __call__, so a _Raise stays a _Raise for the
    interpreter paths that share this helper."""
    kwargs = kwargs or {}
    if isinstance(value, PyFunction):
        return value.interp.call_value(value, list(args), kwargs,
                                       None)
    if isinstance(value, _BoundClassMethod):
        return value.interp.call_value(
            value.func, [value.cls] + list(args), kwargs, None)
    if isinstance(value, _BoundGeneratedMethod):
        return value.method.func(value.__self__, *args, **kwargs)
    if isinstance(value, _GeneratedMethod):
        return value.func(*args, **kwargs)
    if isinstance(value, PyInstance):
        call = value.cls.lookup("__call__")
        if call is not None:
            return _call_instance_dunder(value, call, args, kwargs)
    if callable(value):
        return value(*args, **kwargs)
    raise TypeError("%r object is not callable"
                    % type(value).__name__)


def _abc_compare(instance, qualname, other):
    """collections.abc Mapping/Set comparisons: the host mixin
    checks isinstance(other, Mapping/Set), which an interpreted
    instance fails, so compare through dict()/set() over the
    host protocol slots instead, like CPython's mixin does."""
    abc = collections.abc
    if qualname == "Mapping.__eq__":
        if isinstance(other, dict) or isinstance(
                other, abc.Mapping) or (
                isinstance(other, PyInstance) and
                abc.Mapping in other.cls._full_mro):
            return dict(instance) == dict(other)
        return NotImplemented
    if isinstance(other, (set, frozenset)) or isinstance(
            other, abc.Set) or (
            isinstance(other, PyInstance) and
            abc.Set in other.cls._full_mro):
        left = set(instance)
        right = set(other)
        if qualname == "Set.__eq__":
            return left == right
        if qualname == "Set.__le__":
            return left <= right
        if qualname == "Set.__lt__":
            return left < right
        if qualname == "Set.__ge__":
            return left >= right
        return left > right
    return NotImplemented


def _call_instance_dunder(instance, method, args,
                          kwargs=None):
    """Call a class-namespace dunder value on an instance, the
    way CPython's slot lookup does: the descriptor protocol runs
    first (plain functions and host functions bind, staticmethod
    gets only the arguments, classmethod gets the class), then
    the bound form is called with args.  Shared by the
    interpreter's compare/hash paths and by PyInstance's host
    __eq__/__hash__ below, so both see identical semantics."""
    if method is None:
        raise TypeError("'NoneType' object is not callable")
    if isinstance(method, types.FunctionType) and \
            method.__module__ == "collections.abc" and \
            method.__qualname__ in (
                "Mapping.__eq__", "Set.__eq__", "Set.__le__",
                "Set.__lt__", "Set.__ge__", "Set.__gt__"):
        return _abc_compare(instance, method.__qualname__,
                            args[0])
    if isinstance(method, PyFunction):
        if method.bound_self is not None:
            # A bound method assigned into the class stays bound,
            # like a host method object.
            return method.interp.call_value(method, list(args),
                                            kwargs or {}, None)
        return method.interp.call_value(method.bind(instance),
                                        list(args), kwargs or {},
                                        None)
    if isinstance(method, _GeneratedMethod):
        return method.func(instance, *args, **(kwargs or {}))
    if isinstance(method, _BoundClassMethod):
        return method.interp.call_value(
            method.func, [method.cls] + list(args), kwargs or {},
            None)
    if isinstance(method, PyInstance):
        get = method.cls.lookup("__get__")
        if get is not None:
            bound = _call_instance_dunder(
                method, get, (instance, instance.cls))
            return _call_bound_dunder(bound, args, kwargs)
        return _call_bound_dunder(method, args, kwargs)
    get = getattr(method, "__get__", None)
    if get is not None:
        # Host functions, method descriptors (int.__eq__ and
        # friends), staticmethod/classmethod/property objects
        # and member descriptors all bind through here.
        return _call_bound_dunder(
            get(instance, instance.cls), args, kwargs)
    if callable(method):
        return method(instance, *args, **(kwargs or {}))
    raise TypeError("%r object is not callable"
                    % type(method).__name__)


def _dunder_truthy(value):
    """bool(value) honouring an interpreted __bool__/__len__,
    for host-side callers that have no interpreter at hand."""
    if isinstance(value, PyInstance):
        method = value.cls.find("__bool__")
        if method is not _MISSING:
            result = _call_instance_dunder(value, method, ())
            if not isinstance(result, bool):
                raise TypeError(
                    "__bool__ should return bool, returned %s"
                    % type(result).__name__)
            return result
        payload = _payload(value)
        if payload is not _MISSING and \
                isinstance(payload, (int, float, complex)):
            # int/float/complex subclasses keep the host type's
            # __bool__ slot, which wins over a user __len__,
            # like CPython.
            return bool(payload)
        method = value.cls.find("__len__")
        if method is not _MISSING:
            result = _call_instance_dunder(value, method, ())
            if not isinstance(result, int):
                raise TypeError(
                    "%r object cannot be interpreted as an integer"
                    % type(result).__name__)
            if result < 0:
                raise ValueError("__len__() should return >= 0")
            return result != 0
        if payload is not _MISSING:
            return bool(payload)
        return True
    return bool(value)


def _normalize_hash(result):
    """A __hash__ return value the way CPython keeps it: an int
    (bool counts) inside Py_ssize_t range passes through, with
    -1 becoming -2; a bigger int is hashed as an int.  Anything
    else is the TypeError CPython raises."""
    if isinstance(result, int):
        result = int(result)
        if -sys.maxsize - 1 <= result <= sys.maxsize:
            return -2 if result == -1 else result
        return hash(result)
    raise TypeError("__hash__ method should return an integer")


_COMPARE_REFLECTED = {
    "__eq__": "__eq__", "__ne__": "__ne__", "__lt__": "__gt__",
    "__le__": "__ge__", "__gt__": "__lt__", "__ge__": "__le__",
}


def _payload_compare(instance, name, other):
    """Compare a host-type subclass instance through its
    payload (MyInt(5) == 5, MyList([1]) < [2]), or _MISSING
    when the instance carries no payload.  Ordering errors
    name the interpreted class, like CPython."""
    payload = _payload(instance)
    if payload is _MISSING:
        return _MISSING
    other = _unwrap(other)
    try:
        if name == "__eq__":
            return payload == other
        if name == "__ne__":
            return payload != other
        if name == "__lt__":
            return payload < other
        if name == "__le__":
            return payload <= other
        if name == "__gt__":
            return payload > other
        return payload >= other
    except TypeError:
        op = {"__lt__": "<", "__le__": "<=", "__gt__": ">",
              "__ge__": ">="}.get(name)
        if op is None:
            raise
        other_name = other.cls.name if isinstance(other, PyInstance) \
            else type(other).__name__
        raise TypeError(
            "%r not supported between instances of %r and %r"
            % (op, instance.cls.name, other_name))


def _host_compare(instance, name, other):
    """PyInstance's host rich comparisons.  Delegating to the
    interpreted dunder is what makes host containers honour it:
    dict/set lookup, tuple keys, list.remove/count/index,
    min/max and library code (collections.Counter and friends)
    all compare through here.  A subclass on the right that
    overrides the reflected comparison gets first say, and
    __ne__ delegates to __eq__ (and vice versa) when only one
    is defined, exactly like CPython.  Returns NotImplemented
    when no dunder applies, so the host falls back to identity
    for ==/!= and to the reflected side / TypeError otherwise.
    """
    reflected = _COMPARE_REFLECTED[name]
    if isinstance(other, PyInstance) and \
            other.cls is not instance.cls and \
            other.cls.is_subclass_of(instance.cls):
        own = instance.cls.find(reflected)
        theirs = other.cls.find(reflected)
        if theirs is not _MISSING and theirs is not own:
            result = _call_instance_dunder(other, theirs,
                                           (instance,))
            if result is not NotImplemented:
                return _dunder_truthy(result)
    method = instance.cls.find(name)
    if method is _MISSING and name in ("__eq__", "__ne__"):
        other_name = "__ne__" if name == "__eq__" else "__eq__"
        method = instance.cls.find(other_name)
        if method is not _MISSING:
            result = _call_instance_dunder(instance, method,
                                           (other,))
            if result is NotImplemented:
                payload_result = _payload_compare(
                    instance, name, other)
                return NotImplemented \
                    if payload_result is _MISSING \
                    else payload_result
            return not _dunder_truthy(result)
        payload_result = _payload_compare(instance, name, other)
        return NotImplemented if payload_result is _MISSING \
            else payload_result
    if method is _MISSING:
        payload_result = _payload_compare(instance, name, other)
        return NotImplemented if payload_result is _MISSING \
            else payload_result
    result = _call_instance_dunder(instance, method, (other,))
    if result is NotImplemented:
        # A host-type subclass dunder declining still leaves
        # the host type's reflected slot (NI(5) == 5 is True
        # for an int subclass whose __eq__ returns
        # NotImplemented, like CPython).
        payload_result = _payload_compare(instance, name, other)
        return NotImplemented if payload_result is _MISSING \
            else payload_result
    return _dunder_truthy(result)


# -- host protocol delegation ----------------------------------------------
# PyInstance's host slots (below) delegate to the interpreted
# class, so host library code -- itertools.chain over an
# interpreted iterable, operator.add on an interpreted number,
# contextlib.enter_context, a Mapping mixin's self[key] --
# sees the object CPython would see.  Every slot is a host
# boundary: exceptions come out as real host exceptions (see
# _raise_for_host), never as the interpreter's _Raise wrapper.

def _host_dunder(instance, name, args=(), kwargs=None):
    """The interpreted dunder's result, or _MISSING when the
    class does not define it."""
    method = instance.cls.find(name)
    if method is _MISSING:
        return _MISSING
    return _host_call(_call_instance_dunder, instance, method,
                      args, kwargs)


def _validate_len(result):
    result = _unwrap(result)
    if not isinstance(result, int):
        raise TypeError(
            "%r object cannot be interpreted as an integer"
            % type(result).__name__)
    if result < 0:
        raise ValueError("__len__() should return >= 0")
    if result > sys.maxsize:
        raise OverflowError(
            "cannot fit 'int' into an index-sized integer")
    return int(result)


def _validate_index(result):
    result = _unwrap(result)
    if not isinstance(result, int):
        raise TypeError("__index__ returned non-int (type %s)"
                        % type(result).__name__)
    return int(result)


def _host_index_value(value):
    """A subscript/slice-bound value for a host sequence:
    payload and __index__ instances become plain ints."""
    if isinstance(value, PyInstance):
        payload = _payload(value)
        if payload is not _MISSING and isinstance(payload, int):
            return int(payload)
        method = value.cls.find("__index__")
        if method is not _MISSING:
            return _validate_index(_host_call(
                _call_instance_dunder, value, method, ()))
    return value


def _host_index_key(payload, key):
    if isinstance(key, slice):
        return slice(
            None if key.start is None else
            _host_index_value(key.start),
            None if key.stop is None else
            _host_index_value(key.stop),
            None if key.step is None else
            _host_index_value(key.step))
    if isinstance(payload, (list, tuple, str, bytes, bytearray,
                            range)):
        return _host_index_value(key)
    return key


def _find_interp(cls):
    if cls._interp is not None:
        return cls._interp
    for entry in cls.mro():
        for value in entry.namespace.values():
            if isinstance(value, PyFunction):
                return value.interp
    return None


class _SequenceIterator:
    """iter() over the old-style __getitem__ sequence protocol,
    for host code: indices from 0 until IndexError."""

    def __init__(self, instance):
        self.instance = instance
        self.index = 0

    def __iter__(self):
        return self

    def __next__(self):
        try:
            value = self.instance.__getitem__(self.index)
        except IndexError:
            raise StopIteration
        self.index += 1
        return value


def _host_iterator(result, instance):
    """Validate an __iter__ result the way CPython does: it
    must be an iterator, not merely iterable."""
    if isinstance(result, PyInstance):
        if result.cls.find("__next__") is _MISSING:
            raise TypeError(
                "iter() returned non-iterator of type %r"
                % result.cls.name)
        return result
    if any("__next__" in klass.__dict__
           for klass in type(result).__mro__):
        return result
    raise TypeError("iter() returned non-iterator of type %r"
                    % type(result).__name__)


def _descriptor_get(value, instance):
    """A class attribute's descriptor __get__ for host access,
    or _MISSING when it is not a descriptor."""
    if isinstance(value, PyInstance):
        method = value.cls.find("__get__")
        if method is _MISSING:
            return _MISSING
        return _host_call(_call_instance_dunder, value, method,
                          (instance, instance.cls))
    if isinstance(value, (PyFunction, _GeneratedMethod,
                          _StaticMethod, _ClassMethod, _Property,
                          PyClass, type)):
        return _MISSING
    for klass in type(value).__mro__:
        if "__get__" in klass.__dict__:
            return _host_call(getattr(value, "__get__"),
                              instance, instance.cls)
    return _MISSING


def _is_host_data_descriptor(value):
    if isinstance(value, _Property):
        return True
    if isinstance(value, PyInstance):
        return value.cls.find("__set__") is not _MISSING or \
            value.cls.find("__delete__") is not _MISSING
    return any("__set__" in klass.__dict__ or
               "__delete__" in klass.__dict__
               for klass in type(value).__mro__)


def _host_get_attr(instance, name):
    """getattr(instance, name) from host code: data descriptors,
    the instance dict, class attributes (bound), payload
    attributes and object specials, in CPython's order.
    Raises AttributeError naming the interpreted class."""
    cls = instance.cls
    class_value = cls.find(name)
    if isinstance(class_value, _Property):
        if class_value.fget is None:
            raise AttributeError("unreadable attribute")
        return _host_call(_call_bound_dunder, class_value.fget,
                          (instance,))
    if class_value is not _MISSING and \
            _is_host_data_descriptor(class_value):
        result = _descriptor_get(class_value, instance)
        if result is not _MISSING:
            return result
    if name in instance.dict:
        return instance.dict[name]
    if name in ("__cause__", "__context__") and \
            _is_exception_value(instance):
        return None
    if name == "__suppress_context__" and \
            _is_exception_value(instance):
        return False
    if class_value is not _MISSING:
        if isinstance(class_value, PyFunction):
            return class_value.bind(instance)
        if isinstance(class_value, _GeneratedMethod):
            return class_value.bind(instance)
        if isinstance(class_value, _StaticMethod):
            return class_value.func
        if isinstance(class_value, _ClassMethod):
            interp = _find_interp(cls)
            if interp is not None:
                return _BoundClassMethod(interp, class_value.func,
                                         cls)
            return class_value.func
        if isinstance(class_value, types.FunctionType):
            return types.MethodType(class_value, instance)
        if isinstance(class_value, classmethod):
            return types.MethodType(class_value.__func__, cls)
        if isinstance(class_value, staticmethod):
            return class_value.__func__
        if isinstance(class_value, property):
            if class_value.fget is None:
                raise AttributeError("unreadable attribute")
            return _host_call(class_value.fget, instance)
        result = _descriptor_get(class_value, instance)
        if result is not _MISSING:
            return result
        return class_value
    payload = _payload(instance)
    if payload is not _MISSING and cls._host_base is not None:
        for owner in cls._host_base.__mro__:
            if name in owner.__dict__:
                return getattr(payload, name)
    interp = _find_interp(cls)
    if interp is not None:
        special = interp._object_special(name)
        if special is not None:
            return lambda *a, **k: _host_call(
                special, instance, *a, **k)
    raise AttributeError("%r object has no attribute %r"
                         % (cls.name, name))


_BINARY_OPS = {
    "__add__": lambda a, b: a + b,
    "__sub__": lambda a, b: a - b,
    "__mul__": lambda a, b: a * b,
    "__matmul__": lambda a, b: a @ b,
    "__truediv__": lambda a, b: a / b,
    "__floordiv__": lambda a, b: a // b,
    "__mod__": lambda a, b: a % b,
    "__pow__": lambda a, b: a ** b,
    "__lshift__": lambda a, b: a << b,
    "__rshift__": lambda a, b: a >> b,
    "__and__": lambda a, b: a & b,
    "__or__": lambda a, b: a | b,
    "__xor__": lambda a, b: a ^ b,
    "__divmod__": divmod,
}


def _host_binary(instance, name, other):
    """A binary slot: the interpreted dunder, else the
    payload's operation, else NotImplemented so the host tries
    the reflected side, like CPython."""
    result = _host_dunder(instance, name, (other,))
    if result is not _MISSING:
        return result
    payload = _payload(instance)
    if payload is not _MISSING:
        try:
            return _BINARY_OPS[name](payload, _unwrap(other))
        except TypeError:
            return NotImplemented
    return NotImplemented


def _host_inplace(instance, name, other):
    """An augmented-assignment slot: the interpreted __i*__
    dunder, else a mutable payload mutated in place (aliases
    see it), else NotImplemented so the host falls back to
    the binary slot and rebinds."""
    result = _host_dunder(instance, name, (other,))
    if result is not _MISSING:
        return result
    payload = _payload(instance)
    if payload is not _MISSING and isinstance(
            payload, (list, dict, set, bytearray)):
        try:
            if name == "__iadd__" and isinstance(
                    payload, (list, bytearray)):
                payload.extend(other if isinstance(
                    other, (list, tuple, bytes, bytearray))
                    else list(other))
                return instance
            if name == "__imul__" and isinstance(
                    payload, (list, bytearray)):
                payload *= _host_index_value(other)
                return instance
            if name == "__ior__" and isinstance(payload, dict):
                payload.update(_unwrap(other)
                               if _payload(other) is not _MISSING
                               or isinstance(other, dict)
                               else dict(other))
                return instance
            if isinstance(payload, set) and name in (
                    "__ior__", "__iand__", "__isub__", "__ixor__"):
                other_set = _unwrap(other)
                if name == "__ior__":
                    payload |= other_set
                elif name == "__iand__":
                    payload &= other_set
                elif name == "__isub__":
                    payload -= other_set
                else:
                    payload ^= other_set
                return instance
        except TypeError:
            return NotImplemented
    return NotImplemented


class PyInstance:
    def __init__(self, cls):
        self.cls = cls
        self.dict = {}
        self.slot_values = {}
        # For a subclass of a solid host type (int, str, list,
        # dict, ...) the real host value the instance carries;
        # _MISSING for ordinary interpreted instances.
        self.host_value = _MISSING

    # Host code reading obj.__dict__ (functools.wraps copying a
    # function's attributes, library introspection) must see
    # the interpreted instance dict, not this object's own
    # bookkeeping fields.
    @property
    def __dict__(self):
        return self.dict

    @__dict__.setter
    def __dict__(self, value):
        self.dict = value

    # Host __hash__/__eq__ (and the other comparisons) delegate
    # to the interpreted class, so a user class's __hash__/__eq__
    # govern real dict/set membership -- including when host
    # library code does the lookup.  Without a user __hash__,
    # identity hashing matches hash_value() and object's.
    def __hash__(self):
        method = self.cls.find("__hash__")
        if method is _MISSING:
            if self.host_value is not _MISSING:
                try:
                    return hash(self.host_value)
                except TypeError:
                    raise TypeError(
                        "unhashable type: %r" % self.cls.name)
            return id(self) // 16
        if method is None:
            raise TypeError("unhashable type: %r" % self.cls.name)
        return _normalize_hash(_host_call(
            _call_instance_dunder, self, method, ()))

    def __eq__(self, other):
        return _host_call(_host_compare, self, "__eq__",
                          other)

    def __ne__(self, other):
        return _host_call(_host_compare, self, "__ne__",
                          other)

    def __lt__(self, other):
        return _host_call(_host_compare, self, "__lt__",
                          other)

    def __le__(self, other):
        return _host_call(_host_compare, self, "__le__",
                          other)

    def __gt__(self, other):
        return _host_call(_host_compare, self, "__gt__",
                          other)

    def __ge__(self, other):
        return _host_call(_host_compare, self, "__ge__",
                          other)

    def __del__(self):
        # An interpreted __del__ runs when the host collects
        # the instance (refcount or gc), like CPython.  This
        # is also what finalizes an async generator when
        # Pyroboros runs Pyroboros: the inner generator is a
        # PyInstance whose class defines __del__.
        try:
            method = self.cls.lookup("__del__")
        except Exception:
            return
        if method is None or isinstance(method, member_descriptor):
            return
        if isinstance(method, PyFunction):
            interp = method.interp
            try:
                interp.call_value(interp.bind_maybe(method, self),
                                  [], {}, None)
            except _Raise as exc:
                print("Exception ignored in: %r" % (self,),
                      file=sys.stderr)
                print(format_error(exc, interp), file=sys.stderr)
            return
        if isinstance(method, _StaticMethod):
            method.func()
        elif isinstance(method, _ClassMethod):
            method.func(self.cls)
        elif callable(method):
            method(self)

    def __repr__(self):
        method = self.cls.find("__repr__")
        if method is not _MISSING:
            result = _host_call(_call_instance_dunder, self,
                                method, ())
            if not isinstance(result, str):
                raise TypeError(
                    "__repr__ returned non-string (type %s)"
                    % type(result).__name__)
            return result
        if self.host_value is not _MISSING:
            if type(self.host_value) in (list, tuple, dict):
                # Elements may be interpreted instances whose
                # __repr__ the host container repr now reaches
                # through this slot.
                return repr(self.host_value)
            return _payload_text(self, repr(self.host_value))
        if _is_group_value(self):
            return "%s(%r, [%s])" % (
                self.cls.name, _group_message(self),
                ", ".join(repr(item)
                          for item in _group_exceptions(self)))
        if _is_exception_value(self):
            return "%s(%s)" % (
                self.cls.name,
                ", ".join(repr(arg)
                          for arg in self.dict.get("args", ())))
        return "<%s object>" % self.cls.name

    def __str__(self):
        method = self.cls.find("__str__")
        if method is not _MISSING:
            result = _host_call(_call_instance_dunder, self,
                                method, ())
            if not isinstance(result, str):
                raise TypeError(
                    "__str__ returned non-string (type %s)"
                    % type(result).__name__)
            return result
        if _is_group_value(self):
            count = len(_group_exceptions(self))
            return "%s (%d sub-exception%s)" % (
                _group_message(self), count,
                "" if count == 1 else "s")
        if _is_exception_value(self):
            args = self.dict.get("args", ())
            if len(args) == 1:
                return str(args[0])
            if args:
                return repr(args)
            return ""
        if self.host_value is not _MISSING:
            if isinstance(self.host_value, str):
                return self.host_value
            if self.cls.find("__repr__") is not _MISSING:
                return repr(self)
            return str(self.host_value)
        return repr(self)


    # Host protocol slots: delegate to the interpreted class
    # so host library code sees the object CPython would see
    # (see _host_dunder).  Internal interpreter paths use
    # their own helpers and keep _Raise semantics; these slots
    # are the boundary to real host code.

    def __bool__(self):
        return _host_call(_dunder_truthy, self)

    def __len__(self):
        result = _host_dunder(self, "__len__")
        if result is not _MISSING:
            return _validate_len(result)
        payload = _payload(self)
        if payload is not _MISSING:
            try:
                return len(payload)
            except TypeError:
                pass
        raise TypeError("object of type %r has no len()"
                        % self.cls.name)

    def __iter__(self):
        result = _host_dunder(self, "__iter__")
        if result is not _MISSING:
            return _host_iterator(result, self)
        payload = _payload(self)
        if payload is not _MISSING:
            try:
                return iter(payload)
            except TypeError:
                pass
        if self.cls.find("__getitem__") is not _MISSING:
            return _SequenceIterator(self)
        raise TypeError("%r object is not iterable"
                        % self.cls.name)

    def __next__(self):
        result = _host_dunder(self, "__next__")
        if result is not _MISSING:
            return result
        payload = _payload(self)
        if payload is not _MISSING and any(
                "__next__" in klass.__dict__
                for klass in type(payload).__mro__):
            return next(payload)
        raise TypeError("%r object is not an iterator"
                        % self.cls.name)

    def __contains__(self, item):
        result = _host_dunder(self, "__contains__", (item,))
        if result is not _MISSING:
            return _host_call(_dunder_truthy, result)
        payload = _payload(self)
        if payload is not _MISSING:
            try:
                if isinstance(payload, (str, bytes, bytearray)):
                    item = _unwrap(item)
                return item in payload
            except TypeError:
                raise TypeError(
                    "argument of type %r is not iterable"
                    % self.cls.name)
        if self.cls.find("__iter__") is not _MISSING or \
                self.cls.find("__getitem__") is not _MISSING:
            for element in self:
                if element is item or element == item:
                    return True
            return False
        raise TypeError("argument of type %r is not iterable"
                        % self.cls.name)

    def __getitem__(self, key):
        result = _host_dunder(self, "__getitem__", (key,))
        if result is not _MISSING:
            return result
        payload = _payload(self)
        if payload is not _MISSING:
            try:
                return payload[_host_index_key(payload, key)]
            except KeyError:
                missing = self.cls.find("__missing__")
                if missing is not _MISSING and \
                        isinstance(payload, dict):
                    return _host_call(_call_instance_dunder,
                                      self, missing, (key,))
                raise
        raise TypeError("%r object is not subscriptable"
                        % self.cls.name)

    def __setitem__(self, key, value):
        result = _host_dunder(self, "__setitem__", (key, value))
        if result is not _MISSING:
            return
        payload = _payload(self)
        if payload is not _MISSING:
            payload[_host_index_key(payload, key)] = value
            return
        raise TypeError("%r object does not support item "
                        "assignment" % self.cls.name)

    def __delitem__(self, key):
        result = _host_dunder(self, "__delitem__", (key,))
        if result is not _MISSING:
            return
        payload = _payload(self)
        if payload is not _MISSING:
            del payload[_host_index_key(payload, key)]
            return
        raise TypeError("%r object does not support item "
                        "deletion" % self.cls.name)

    def __call__(self, *args, **kwargs):
        result = _host_dunder(self, "__call__", args, kwargs)
        if result is not _MISSING:
            return result
        payload = _payload(self)
        if payload is not _MISSING and callable(payload):
            return payload(*args, **kwargs)
        raise TypeError("%r object is not callable"
                        % self.cls.name)

    def __index__(self):
        result = _host_dunder(self, "__index__")
        if result is not _MISSING:
            return _validate_index(result)
        payload = _payload(self)
        if payload is not _MISSING and isinstance(payload, int):
            return int(payload)
        raise TypeError(
            "%r object cannot be interpreted as an integer"
            % self.cls.name)

    def __int__(self):
        result = _host_dunder(self, "__int__")
        if result is not _MISSING:
            result = _unwrap(result)
            if not isinstance(result, int):
                raise TypeError("__int__ returned non-int "
                                "(type %s)"
                                % type(result).__name__)
            return int(result)
        if self.cls.find("__index__") is not _MISSING:
            return self.__index__()
        result = _host_dunder(self, "__trunc__")
        if result is not _MISSING:
            return int(_unwrap(result))
        payload = _payload(self)
        if payload is not _MISSING and isinstance(
                payload, (int, float)):
            return int(payload)
        raise TypeError(
            "int() argument must be a string, a bytes-like "
            "object or a real number, not %r" % self.cls.name)

    def __float__(self):
        result = _host_dunder(self, "__float__")
        if result is not _MISSING:
            result = _unwrap(result)
            if not isinstance(result, (int, float)):
                raise TypeError("%s.__float__ returned "
                                "non-float (type %s)"
                                % (self.cls.name,
                                   type(result).__name__))
            return float(result)
        if self.cls.find("__index__") is not _MISSING:
            return float(self.__index__())
        payload = _payload(self)
        if payload is not _MISSING and isinstance(
                payload, (int, float)):
            return float(payload)
        raise TypeError(
            "float() argument must be a string or a real "
            "number, not %r" % self.cls.name)

    def __complex__(self):
        result = _host_dunder(self, "__complex__")
        if result is not _MISSING:
            result = _unwrap(result)
            if not isinstance(result, (int, float, complex)):
                raise TypeError("__complex__ returned "
                                "non-complex (type %s)"
                                % type(result).__name__)
            return complex(result)
        if self.cls.find("__float__") is not _MISSING or \
                self.cls.find("__index__") is not _MISSING:
            return complex(self.__float__())
        payload = _payload(self)
        if payload is not _MISSING and isinstance(
                payload, (int, float, complex)):
            return complex(payload)
        raise TypeError(
            "complex() first argument must be a string or a "
            "number, not %r" % self.cls.name)

    def __format__(self, spec=""):
        result = _host_dunder(self, "__format__", (spec,))
        if result is not _MISSING:
            if not isinstance(result, str):
                raise TypeError("__format__ must return a str, "
                                "not %s" % type(result).__name__)
            return result
        payload = _payload(self)
        if payload is not _MISSING:
            return format(payload, spec)
        if not spec:
            return str(self)
        raise TypeError("unsupported format string passed to "
                        "%s.__format__" % self.cls.name)

    def __reversed__(self):
        result = _host_dunder(self, "__reversed__")
        if result is not _MISSING:
            return _host_iterator(result, self)
        payload = _payload(self)
        if payload is not _MISSING:
            try:
                return reversed(payload)
            except TypeError:
                pass
        if self.cls.find("__len__") is not _MISSING and \
                self.cls.find("__getitem__") is not _MISSING:
            length = len(self)
            return (self[index]
                    for index in range(length - 1, -1, -1))
        raise TypeError("%r object is not reversible"
                        % self.cls.name)

    def __enter__(self):
        result = _host_dunder(self, "__enter__")
        if result is _MISSING:
            raise AttributeError("__enter__")
        return result

    def __exit__(self, *args):
        result = _host_dunder(self, "__exit__", args)
        if result is _MISSING:
            raise AttributeError("__exit__")
        return _host_call(_dunder_truthy, result)

    def __aenter__(self):
        result = _host_dunder(self, "__aenter__")
        if result is _MISSING:
            raise AttributeError("__aenter__")
        return result

    def __aexit__(self, *args):
        result = _host_dunder(self, "__aexit__", args)
        if result is _MISSING:
            raise AttributeError("__aexit__")
        return result

    def __await__(self):
        result = _host_dunder(self, "__await__")
        if result is _MISSING:
            raise TypeError(
                "object %s can't be used in 'await' expression"
                % self.cls.name)
        return _host_iterator(result, self)

    def __aiter__(self):
        result = _host_dunder(self, "__aiter__")
        if result is _MISSING:
            raise TypeError(
                "'async for' requires an object with __aiter__ "
                "method, got %s" % self.cls.name)
        return result

    def __anext__(self):
        result = _host_dunder(self, "__anext__")
        if result is _MISSING:
            raise TypeError(
                "%r object is not an async iterator"
                % self.cls.name)
        return result

    def __round__(self, ndigits=None):
        if ndigits is None:
            result = _host_dunder(self, "__round__")
        else:
            result = _host_dunder(self, "__round__", (ndigits,))
        if result is not _MISSING:
            return result
        payload = _payload(self)
        if payload is not _MISSING and isinstance(
                payload, (int, float)):
            return round(payload) if ndigits is None else \
                round(payload, ndigits)
        raise TypeError("type %s doesn't define __round__ method"
                        % self.cls.name)

    def __trunc__(self):
        result = _host_dunder(self, "__trunc__")
        if result is not _MISSING:
            return result
        raise TypeError("type %s doesn't define __trunc__ method"
                        % self.cls.name)

    def __floor__(self):
        result = _host_dunder(self, "__floor__")
        if result is not _MISSING:
            return result
        raise TypeError("type %s doesn't define __floor__ method"
                        % self.cls.name)

    def __ceil__(self):
        result = _host_dunder(self, "__ceil__")
        if result is not _MISSING:
            return result
        raise TypeError("type %s doesn't define __ceil__ method"
                        % self.cls.name)

    # Binary / reflected / inplace / unary arithmetic slots.
    def __add__(self, other):
        return _host_binary(self, "__add__", other)

    def __radd__(self, other):
        return _host_binary(self, "__radd__", other)

    def __sub__(self, other):
        return _host_binary(self, "__sub__", other)

    def __rsub__(self, other):
        return _host_binary(self, "__rsub__", other)

    def __mul__(self, other):
        return _host_binary(self, "__mul__", other)

    def __rmul__(self, other):
        return _host_binary(self, "__rmul__", other)

    def __matmul__(self, other):
        return _host_binary(self, "__matmul__", other)

    def __rmatmul__(self, other):
        return _host_binary(self, "__rmatmul__", other)

    def __truediv__(self, other):
        return _host_binary(self, "__truediv__", other)

    def __rtruediv__(self, other):
        return _host_binary(self, "__rtruediv__", other)

    def __floordiv__(self, other):
        return _host_binary(self, "__floordiv__", other)

    def __rfloordiv__(self, other):
        return _host_binary(self, "__rfloordiv__", other)

    def __mod__(self, other):
        return _host_binary(self, "__mod__", other)

    def __rmod__(self, other):
        return _host_binary(self, "__rmod__", other)

    def __pow__(self, other, mod=None):
        if mod is None:
            return _host_binary(self, "__pow__", other)
        result = _host_dunder(self, "__pow__", (other, mod))
        if result is not _MISSING:
            return result
        payload = _payload(self)
        if payload is not _MISSING:
            try:
                return pow(payload, _unwrap(other),
                           _unwrap(mod))
            except TypeError:
                return NotImplemented
        return NotImplemented

    def __rpow__(self, other):
        return _host_binary(self, "__rpow__", other)

    def __lshift__(self, other):
        return _host_binary(self, "__lshift__", other)

    def __rlshift__(self, other):
        return _host_binary(self, "__rlshift__", other)

    def __rshift__(self, other):
        return _host_binary(self, "__rshift__", other)

    def __rrshift__(self, other):
        return _host_binary(self, "__rrshift__", other)

    def __and__(self, other):
        return _host_binary(self, "__and__", other)

    def __rand__(self, other):
        return _host_binary(self, "__rand__", other)

    def __or__(self, other):
        return _host_binary(self, "__or__", other)

    def __ror__(self, other):
        return _host_binary(self, "__ror__", other)

    def __xor__(self, other):
        return _host_binary(self, "__xor__", other)

    def __rxor__(self, other):
        return _host_binary(self, "__rxor__", other)

    def __divmod__(self, other):
        return _host_binary(self, "__divmod__", other)

    def __rdivmod__(self, other):
        return _host_binary(self, "__rdivmod__", other)

    def __iadd__(self, other):
        return _host_inplace(self, "__iadd__", other)

    def __isub__(self, other):
        return _host_inplace(self, "__isub__", other)

    def __imul__(self, other):
        return _host_inplace(self, "__imul__", other)

    def __imatmul__(self, other):
        return _host_inplace(self, "__imatmul__", other)

    def __itruediv__(self, other):
        return _host_inplace(self, "__itruediv__", other)

    def __ifloordiv__(self, other):
        return _host_inplace(self, "__ifloordiv__", other)

    def __imod__(self, other):
        return _host_inplace(self, "__imod__", other)

    def __ipow__(self, other):
        return _host_inplace(self, "__ipow__", other)

    def __ilshift__(self, other):
        return _host_inplace(self, "__ilshift__", other)

    def __irshift__(self, other):
        return _host_inplace(self, "__irshift__", other)

    def __iand__(self, other):
        return _host_inplace(self, "__iand__", other)

    def __ior__(self, other):
        return _host_inplace(self, "__ior__", other)

    def __ixor__(self, other):
        return _host_inplace(self, "__ixor__", other)

    def _host_unary(self, name, op, payload_op):
        result = _host_dunder(self, name)
        if result is not _MISSING:
            return result
        payload = _payload(self)
        if payload is not _MISSING:
            try:
                return payload_op(payload)
            except TypeError:
                pass
        raise TypeError("bad operand type for unary %s: %r"
                        % (op, self.cls.name))

    def __neg__(self):
        return self._host_unary("__neg__", "-", lambda v: -v)

    def __pos__(self):
        return self._host_unary("__pos__", "+", lambda v: +v)

    def __invert__(self):
        return self._host_unary("__invert__", "~", lambda v: ~v)

    def __abs__(self):
        result = _host_dunder(self, "__abs__")
        if result is not _MISSING:
            return result
        payload = _payload(self)
        if payload is not _MISSING:
            try:
                return abs(payload)
            except TypeError:
                pass
        raise TypeError("bad operand type for abs(): %r"
                        % self.cls.name)

    # Host attribute access.  Names the interpreter itself
    # parks on the instance (_pyro*) and its own fields stay
    # host attributes, never user attributes.
    def __getattr__(self, name):
        if name.startswith("_pyro"):
            raise AttributeError(name)
        try:
            cls = object.__getattribute__(self, "cls")
        except AttributeError:
            raise AttributeError(name)
        hook = cls.find("__getattribute__")
        if hook is not _MISSING and not isinstance(
                hook, types.FunctionType):
            try:
                return _host_call(_call_instance_dunder, self,
                                  hook, (name,))
            except AttributeError:
                getattr_hook = cls.find("__getattr__")
                if getattr_hook is _MISSING:
                    raise
                return _host_call(_call_instance_dunder, self,
                                  getattr_hook, (name,))
        try:
            return _host_get_attr(self, name)
        except AttributeError:
            getattr_hook = cls.find("__getattr__")
            if getattr_hook is _MISSING:
                raise
            return _host_call(_call_instance_dunder, self,
                              getattr_hook, (name,))

    def __setattr__(self, name, value):
        if name.startswith("_pyro") or name in (
                "cls", "dict", "slot_values", "host_value"):
            object.__setattr__(self, name, value)
            return
        cls = object.__getattribute__(self, "cls")
        hook = cls.find("__setattr__")
        if hook is not _MISSING and not isinstance(
                hook, types.FunctionType):
            _host_call(_call_instance_dunder, self, hook,
                       (name, value))
            return
        class_value = cls.find(name)
        if isinstance(class_value, _Property):
            if class_value.fset is None:
                raise AttributeError("can't set attribute")
            _host_call(_call_bound_dunder, class_value.fset,
                       (self, value))
            return
        if class_value is not _MISSING and \
                _is_host_data_descriptor(class_value):
            if isinstance(class_value, PyInstance):
                method = class_value.cls.find("__set__")
                if method is not _MISSING:
                    _host_call(_call_instance_dunder,
                               class_value, method,
                               (self, value))
                    return
            else:
                setter = getattr(class_value, "__set__", None)
                if setter is not None:
                    _host_call(setter, self, value)
                    return
        if name in ("message", "exceptions") and \
                _is_group_value(self):
            raise AttributeError("readonly attribute")
        if not cls.has_dict and name not in cls.all_slots():
            raise AttributeError("%r object has no attribute %r"
                                 % (cls.name, name))
        self.dict[name] = value

    def __delattr__(self, name):
        if name.startswith("_pyro") or name in (
                "cls", "dict", "slot_values", "host_value"):
            object.__delattr__(self, name)
            return
        cls = object.__getattribute__(self, "cls")
        hook = cls.find("__delattr__")
        if hook is not _MISSING and not isinstance(
                hook, types.FunctionType):
            _host_call(_call_instance_dunder, self, hook,
                       (name,))
            return
        class_value = cls.find(name)
        if isinstance(class_value, _Property):
            if class_value.fdel is None:
                raise AttributeError("can't delete attribute")
            _host_call(_call_bound_dunder, class_value.fdel,
                       (self,))
            return
        if class_value is not _MISSING and \
                _is_host_data_descriptor(class_value):
            if isinstance(class_value, PyInstance):
                method = class_value.cls.find("__delete__")
                if method is not _MISSING:
                    _host_call(_call_instance_dunder,
                               class_value, method, (self,))
                    return
            else:
                deleter = getattr(class_value, "__delete__",
                                  None)
                if deleter is not None:
                    _host_call(deleter, self)
                    return
        if name in self.dict:
            del self.dict[name]
            return
        if name in self.slot_values:
            del self.slot_values[name]
            return
        raise AttributeError("%r object has no attribute %r"
                             % (cls.name, name))


class PyModule:
    def __init__(self, name, env):
        self.name = name
        self.env = env

    def __repr__(self):
        return "<module '%s' (pyroboros)>" % self.name


class PySuper:
    def __init__(self, cls, instance):
        self.cls = cls
        self.instance = instance


class _StaticMethod(_host_builtins.staticmethod):
    # A real staticmethod subclass, so isinstance(x, staticmethod)
    # and host library checks see what CPython would.
    def __init__(self, func):
        self.func = func
        super().__init__(func)

    def __get__(self, obj, objtype=None):
        return self.func


class _ClassMethod(_host_builtins.classmethod):
    def __init__(self, func):
        self.func = func
        super().__init__(func)

    def __get__(self, obj, objtype=None):
        cls = objtype if objtype is not None else type(obj)
        if isinstance(self.func, PyFunction):
            return self.func.bind(cls)
        return lambda *a, **k: self.func(cls, *a, **k)


class _Property:
    def __init__(self, fget=None, fset=None, fdel=None, doc=None):
        self.fget = fget
        self.fset = fset
        self.fdel = fdel
        if doc is None and fget is not None:
            doc = fget.doc if isinstance(fget, PyFunction) else \
                getattr(fget, "__doc__", None)
        self.doc = doc

    def setter(self, fset):
        return _Property(self.fget, fset, self.fdel, self.doc)

    def getter(self, fget):
        return _Property(fget, self.fset, self.fdel, self.doc)

    def deleter(self, fdel):
        return _Property(self.fget, self.fset, fdel, self.doc)

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        if self.fget is None:
            raise AttributeError("unreadable attribute")
        return self.fget(obj)

    def __set__(self, obj, value):
        if self.fset is None:
            raise AttributeError("can't set attribute")
        self.fset(obj, value)

    def __delete__(self, obj):
        if self.fdel is None:
            raise AttributeError("can't delete attribute")
        self.fdel(obj)


class _GeneratedMethod:
    """A method the interpreter itself generated (dataclasses).

    Plain host functions in a class namespace do not bind, so
    generated methods wrap their function the way PyFunction does:
    bind_maybe() binds them to an instance, calling the unbound
    form passes the instance explicitly, like CPython."""

    def __init__(self, func, name, signature=None):
        self.func = func
        self.name = name
        self.__name__ = name
        self.__qualname__ = name
        # (parameters, return_annotation) for inspect, where
        # parameters are (name, kind, default, annotation)
        # tuples; _MISSING marks an empty default/annotation.
        # None means: derive it from the host function.
        self.signature = signature

    def bind(self, instance):
        return _BoundGeneratedMethod(self, instance)

    def __call__(self, *args, **kwargs):
        return _host_call(self.func, *args, **kwargs)

    def __repr__(self):
        return "<function %s>" % self.name


class _BoundGeneratedMethod:
    """A generated method bound to an instance (the bound form
    of _GeneratedMethod): callable like the lambda it replaces,
    but with __self__/__func__/__name__ like a real bound
    method, so copy and pickle can reduce it to
    getattr(instance, name)."""

    def __init__(self, method, instance):
        self.method = method
        self.__self__ = instance
        self.__func__ = method
        self.__name__ = method.name
        self.__qualname__ = method.__qualname__

    def __call__(self, *args, **kwargs):
        return _host_call(self.method.func, self.__self__,
                          *args, **kwargs)

    def __repr__(self):
        return "<bound method %s of %r>" % (
            self.__qualname__, self.__self__)


# -- dataclasses shim -------------------------------------------------------
# The host dataclasses module cannot process an interpreted class
# (inspect.get_annotations rejects anything that is not a real
# type), so `import dataclasses` returns a module implemented here,
# in Pyroboros itself, against the interpreted object model.  Host
# classes are still delegated to the real dataclasses module.

class _MISSING_TYPE:
    def __repr__(self):
        return "dataclasses.MISSING"


_MISSING = _MISSING_TYPE()


class _KW_ONLY_TYPE:
    def __repr__(self):
        return "dataclasses.KW_ONLY"


_KW_ONLY = _KW_ONLY_TYPE()


class FrozenInstanceError(AttributeError):
    pass


class InitVar:
    def __init__(self, type):
        self.type = type

    @classmethod
    def __class_getitem__(cls, type):
        return cls(type)

    def __repr__(self):
        if isinstance(self.type, PyClass):
            shown = "<class '%s'>" % self.type.name
        else:
            shown = repr(self.type)
        return "dataclasses.InitVar(%s)" % shown


class Field:
    __slots__ = ("name", "type", "default", "default_factory", "init",
                 "repr", "hash", "compare", "metadata", "kw_only",
                 "_field_type")

    def __init__(self, default=_MISSING, default_factory=_MISSING,
                 init=True, repr=True, hash=None, compare=True,
                 metadata=None, kw_only=None):
        self.name = None
        self.type = None
        self.default = default
        self.default_factory = default_factory
        self.init = init
        self.repr = repr
        self.hash = hash
        self.compare = compare
        self.metadata = types.MappingProxyType(
            dict(metadata) if metadata else {})
        self.kw_only = kw_only
        self._field_type = "_FIELD"

    def __repr__(self):
        if isinstance(self.type, PyClass):
            shown = "<class '%s'>" % self.type.name
        else:
            shown = repr(self.type)
        return ("Field(name=%r,type=%s,default=%r,default_factory=%r,"
                "init=%r,repr=%r,hash=%r,compare=%r,metadata=%r,"
                "kw_only=%r,_field_type=%s)"
                % (self.name, shown, self.default, self.default_factory,
                   self.init, self.repr, self.hash, self.compare,
                   self.metadata, self.kw_only, self._field_type))


class _DataclassParams:
    __slots__ = ("init", "repr", "eq", "order", "unsafe_hash", "frozen")

    def __init__(self, init, repr, eq, order, unsafe_hash, frozen):
        self.init = init
        self.repr = repr
        self.eq = eq
        self.order = order
        self.unsafe_hash = unsafe_hash
        self.frozen = frozen

    def __repr__(self):
        return ("_DataclassParams(init=%r,repr=%r,eq=%r,order=%r,"
                "unsafe_hash=%r,frozen=%r)"
                % (self.init, self.repr, self.eq, self.order,
                   self.unsafe_hash, self.frozen))


OBJECT_CLASS = PyClass("object", [], {
    "__module__": "builtins", "__qualname__": "object",
    "__doc__": _host_builtins.object.__doc__})
OBJECT_CLASS.has_dict = False

# ExceptionGroup / BaseExceptionGroup (PEP 654) as interpreted
# classes: a host group cannot hold an interpreted exception
# instance, so groups are PyInstances of these classes, with
# message/exceptions in the instance dict.  isinstance/except
# checks recognise the host group types in both directions,
# and a host group arriving from library code (asyncio
# TaskGroup) is split by except* too.
BASE_EXCEPTION_GROUP_CLASS = PyClass(
    "BaseExceptionGroup", [BaseException],
    {"__qualname__": "BaseExceptionGroup",
     "__module__": "builtins",
     "__doc__": _HOST_BASE_EXCEPTION_GROUP.__doc__})
# CPython: BaseExceptionGroup.__bases__ is (BaseException,)
# and ExceptionGroup.__bases__ is (BaseExceptionGroup,
# Exception); the MROs are patched to match, with the host
# group types recognised by the isinstance/except checks
# instead of sitting in the MRO twice under the same name.
BASE_EXCEPTION_GROUP_CLASS.bases = [BaseException]
BASE_EXCEPTION_GROUP_CLASS._full_mro = [
    BASE_EXCEPTION_GROUP_CLASS, BaseException, OBJECT_CLASS]
EXCEPTION_GROUP_CLASS = PyClass(
    "ExceptionGroup", [BASE_EXCEPTION_GROUP_CLASS],
    {"__qualname__": "ExceptionGroup", "__module__": "builtins",
     "__doc__": _HOST_EXCEPTION_GROUP.__doc__})
EXCEPTION_GROUP_CLASS.bases = [BASE_EXCEPTION_GROUP_CLASS,
                               Exception]
EXCEPTION_GROUP_CLASS._full_mro = [
    EXCEPTION_GROUP_CLASS, BASE_EXCEPTION_GROUP_CLASS,
    Exception, BaseException, OBJECT_CLASS]


def _is_group_value(value):
    """True for a host exception group or an interpreted
    instance of (a subclass of) BaseExceptionGroup."""
    if isinstance(value, _HOST_BASE_EXCEPTION_GROUP):
        return True
    return isinstance(value, PyInstance) and \
        value.cls.is_subclass_of(BASE_EXCEPTION_GROUP_CLASS)


def _group_message(value):
    if isinstance(value, PyInstance):
        return value.dict.get("message", "")
    return value.message


def _group_exceptions(value):
    if isinstance(value, PyInstance):
        return tuple(value.dict.get("exceptions", ()))
    return tuple(value.exceptions)

_BINOP_DUNDERS = {
    "+": "__add__", "-": "__sub__", "*": "__mul__", "@": "__matmul__",
    "/": "__truediv__", "//": "__floordiv__", "%": "__mod__",
    "**": "__pow__", "<<": "__lshift__", ">>": "__rshift__",
    "&": "__and__", "|": "__or__", "^": "__xor__",
}
_COMPARE_DUNDERS = {
    "==": "__eq__", "!=": "__ne__", "<": "__lt__", "<=": "__le__",
    ">": "__gt__", ">=": "__ge__",
}



def _annotation_source(node):
    """Source text of an annotation, for __future__ annotations
    (the parser keeps no spans, so this re-renders the node the
    way CPython would have written it for ordinary annotations).
    """
    kind = node.kind
    if kind == "name":
        return node.id
    if kind == "const":
        return repr(node.value)
    if kind == "attr":
        return "%s.%s" % (_annotation_source(node.value), node.attr)
    if kind == "subscript":
        return "%s[%s]" % (_annotation_source(node.value),
                           _annotation_source(node.slice))
    if kind == "tuple":
        inner = ", ".join(_annotation_source(elt)
                          for elt in node.elts)
        if len(node.elts) == 1:
            inner += ","
        return inner
    if kind == "list":
        return "[%s]" % ", ".join(
            _annotation_source(elt) for elt in node.elts)
    if kind == "binop":
        return "%s %s %s" % (_annotation_source(node.left), node.op,
                             _annotation_source(node.right))
    if kind == "starred":
        return "*" + _annotation_source(node.value)
    if kind == "call":
        args = [_annotation_source(arg) for arg in node.args]
        args += ["%s=%s" % (name, _annotation_source(value))
                 for name, value in node.kwargs if name]
        return "%s(%s)" % (_annotation_source(node.func),
                           ", ".join(args))
    if kind == "unary":
        return node.op + _annotation_source(node.operand)
    return "..."


class Interpreter:
    def __init__(self, base_dir=None):
        self.base_dir = base_dir or os.getcwd()
        self.modules = {}
        self._tls = threading.local()
        # sys.settrace/setprofile state for interpreted code:
        # stored and reported back, never invoked (and never
        # handed to the host, which would trace Pyroboros itself).
        self._trace_func = None
        self._profile_func = None
        # Thread ident -> that thread's frame-record list, for
        # sys._current_frames().
        self._thread_frames = {}
        self.builtins = make_builtins(self)
        _install_threading_hook(self)

    @property
    def exception_stack(self):
        """Exceptions currently being handled on this thread,
        innermost last -- CPython's per-thread exception state.
        Generator/coroutine bodies run on their own threads, so
        a body parked inside an except clause must not leak its
        handled exception into the resumer (or vice versa); the
        resumer's stack is lent to the body on each resume (see
        _ThreadGenerator)."""
        stack = getattr(self._tls, "exception_stack", None)
        if stack is None:
            stack = []
            self._tls.exception_stack = stack
        return stack

    def _note_context(self, value, handled=_UNBOUND, force=False):
        """Record __context__ for an exception that has just
        been raised: the exception being handled at the raise
        point, like CPython.  Only the first note during one
        propagation counts -- an exception raised inside an
        except block keeps that context while it travels out
        through enclosing handlers -- and being caught clears
        the mark, so raising the same instance again notes
        afresh.  With nothing handled any existing context
        stays and the exception stays unmarked, so a later
        raise point (awaiting a task, resuming a generator)
        can still chain it.  An explicit raise replaces an
        existing context; an implicit one (a host error
        crossing a boundary) keeps a context it already has."""
        if not _is_exception_value(value):
            return
        try:
            value._pyro_raised = True
        except Exception:
            pass
        if getattr(value, "_pyro_frames", None) is None:
            frames = self._frames()
            if frames:
                # The traceback starts at the innermost frame
                # and grows outward as the exception
                # propagates (see _tb_arrive).
                _set_tb_entries(value, self._snapshot_frames(),
                                len(frames) - 1)
        if _context_noted(value):
            return
        if handled is _UNBOUND:
            stack = self.exception_stack
            handled = stack[-1] if stack else None
        if handled is None:
            return
        _mark_context_noted(value)
        if handled is value:
            return
        existing = _get_chain(value, "__context__")
        if not force and existing is not None:
            # Host chaining may have recorded our _Raise wrapper
            # as the context; replace it with the real exception.
            _set_chain(value, "__context__", existing)
            return
        _set_chain(value, "__context__", handled)

    def _note_raised(self, exc, handled=_UNBOUND, force=False):
        """_note_context for a travelling wrapper/host error."""
        if isinstance(exc, (_Return, _Break, _Continue,
                            PyroborosError)):
            return
        value = exc.value if isinstance(exc, (_Raise, _PyroRaised)) \
            else exc
        self._note_context(value, handled, force)

    def _tb_arrive(self, value, wrapper_frames=None, bare=False,
                   top=False):
        """The exception has reached this frame's try/finally/
        with block (or, with top=True, the top level): grow
        its traceback to include this frame, like CPython,
        where a frame joins the traceback only once the
        exception propagates into or through it.  Ancestors
        above the catching frame never join.

        wrapper_frames is the travelling wrapper's snapshot
        of the whole stack where the exception was raised.
        A previously caught exception being raised again
        keeps its old entries, with the new propagation
        frames merged in front; a bare re-raise does not add
        a second entry for the frame it re-raises from,
        while an explicit raise of the handled instance
        does, both like CPython."""
        if not _is_exception_value(value):
            return
        if top:
            record = wrapper_frames[0][3] \
                if wrapper_frames and len(wrapper_frames[0]) > 3 \
                else None
        else:
            record = self._current_record()
        entries = getattr(value, "_pyro_frames", None)
        start = getattr(value, "_pyro_tb_start", None)
        old = getattr(value, "_pyro_tb_old", None)
        if old is None and entries and \
                getattr(value, "_pyro_tb_caught", False):
            # First arrival of a re-raised stored exception:
            # remember its finished traceback; every arrival
            # on this propagation re-merges the (growing)
            # new segment in front of it.
            old = list(entries[start or 0:])
            try:
                value._pyro_tb_old = old
                value._pyro_tb_caught = False
                value._pyro_tb_bare = bare
            except Exception:
                pass
        if old is not None:
            bare = getattr(value, "_pyro_tb_bare", bare)
            segment = self._tb_segment(wrapper_frames, record,
                                       top)
            if bare and segment and old and \
                    len(segment[-1]) > 3 and len(old[0]) > 3 \
                    and segment[-1][3] is old[0][3]:
                segment = segment[:-1]
            if segment or top:
                _set_tb_entries(value, segment + old, 0)
            return
        if entries:
            if wrapper_frames and \
                    len(wrapper_frames) > len(entries) and \
                    all(len(entry) > 3 and
                        len(wrapper_frames[i]) > 3 and
                        entry[3] is wrapper_frames[i][3]
                        for i, entry in enumerate(entries)):
                # The snapshot was taken at a boundary after
                # the innermost frames had unwound; the
                # wrapper still carries them.
                entries = list(wrapper_frames)
                _set_tb_entries(value, entries, start)
            index = _tb_record_index(entries, record)
            if index is not None:
                if start is None or index < start:
                    _set_tb_entries(value, entries, index)
                return
            # The catching frame is not in the snapshot: the
            # exception crossed from another stack (a
            # generator or coroutine body, a host callback).
            # Merge this stack's segment in front of the
            # entries it already has.
            segment = self._tb_segment(wrapper_frames, record,
                                       top)
            if segment:
                tail = list(entries[start or 0:])
                while segment and tail and \
                        len(segment[-1]) > 3 and \
                        len(tail[0]) > 3 and \
                        segment[-1][3] is tail[0][3]:
                    segment = segment[:-1]
                _set_tb_entries(value, segment + tail, 0)
            elif start is None:
                _set_tb_entries(value, entries, len(entries) - 1)
            return
        if wrapper_frames:
            index = _tb_record_index(wrapper_frames, record)
            _set_tb_entries(
                value, list(wrapper_frames),
                index if index is not None
                else 0 if top else len(wrapper_frames) - 1)

    def _tb_segment(self, wrapper_frames, record, top):
        """The new propagation frames from the catching frame
        down to where the exception was (re-)raised."""
        if wrapper_frames:
            index = _tb_record_index(wrapper_frames, record)
            if index is not None:
                return list(wrapper_frames[index:])
            if top:
                return list(wrapper_frames)
            return []
        if record is not None:
            return [(record.filename, record.line, record.name,
                     record)]
        return []

    def _instantiate_exception(self, value, node):
        """The instance a raise operand means: classes are
        instantiated, anything that is not an exception is a
        TypeError, like CPython."""
        if isinstance(value, PyClass):
            if any(isinstance(klass, type) and
                   issubclass(klass, BaseException)
                   for klass in value._full_mro):
                return self.call_value(value, [], {}, node)
        elif isinstance(value, type) and \
                issubclass(value, BaseException):
            return value()
        elif _is_exception_value(value):
            return value
        error = TypeError("exceptions must derive from BaseException")
        self._note_context(error)
        raise _Raise(error)

    def _prepare_cause(self, cause):
        """The instance a `raise ... from cause` means."""
        if cause is None:
            return None
        if isinstance(cause, PyClass):
            if any(isinstance(klass, type) and
                   issubclass(klass, BaseException)
                   for klass in cause._full_mro):
                return self.call_value(cause, [], {}, None)
        elif isinstance(cause, type) and \
                issubclass(cause, BaseException):
            return cause()
        elif _is_exception_value(cause):
            return cause
        error = TypeError(
            "exception causes must derive from BaseException")
        self._note_context(error)
        raise _Raise(error)

    # -- entry points ---------------------------------------------------------
    def run(self, source, filename="<pyroboros>", env=None):
        if env is None:
            env = Env()
            env.vars["__name__"] = "__main__"
            env.vars["__file__"] = filename
        if env.vars.get("__name__") == "__main__":
            # So `import __main__` and pickle's global lookup
            # find the interpreted main module, like CPython's
            # sys.modules["__main__"], instead of the host's.
            self.modules["__main__"] = PyModule("__main__", env)
        tree = parse(source, filename)
        if "__doc__" not in env.vars:
            env.vars["__doc__"] = _docstring_of(tree.body)
        for stmt in tree.body:
            if stmt.kind == "expr" and stmt.value.kind == "const" \
                    and isinstance(stmt.value.value, str):
                continue  # module docstring
            if stmt.kind == "fromimport" and \
                    stmt.module == "__future__" and any(
                        name == "annotations"
                        for name, _alias, _bind in stmt.names):
                env.future_annotations = True
            break
        old_filename = getattr(self, "filename", None)
        self.filename = filename
        record = self._make_record(
            filename, 1, "<module>",
            _FunctionCode(name="<module>", filename=filename,
                          firstlineno=1,
                          consts=(_docstring_of(tree.body),)),
            env.vars, env.vars)
        self._push_record(record)
        # Module scope: globals() and locals() are the very
        # same live dict, like CPython.
        self._push_scope(env.vars, env.vars)
        try:
            self.exec_body(tree.body, env)
        finally:
            self._pop_scope()
            self._pop_record(record)
            self.filename = old_filename
        return env

    # -- globals()/locals() scope -------------------------------------------
    # A per-thread stack of (globals dict, locals provider)
    # for the interpreted frame currently running.  The
    # provider is a live dict for module/class scopes and a
    # callable returning a snapshot for function scopes (VM
    # slots / tree-walker Env), matching CPython where
    # mutating a function's locals() dict does not rebind
    # the locals.  Generator/coroutine bodies run on their
    # own threads, so a parked body keeps its own stack.
    def _scope_stack(self):
        stack = getattr(self._tls, "scope_stack", None)
        if stack is None:
            stack = []
            self._tls.scope_stack = stack
        return stack

    def _push_scope(self, globals_dict, locals_provider):
        self._scope_stack().append((globals_dict, locals_provider))

    def _pop_scope(self):
        stack = self._scope_stack()
        if stack:
            stack.pop()

    def current_globals(self):
        stack = self._scope_stack()
        return stack[-1][0] if stack else {}

    def current_locals(self):
        stack = self._scope_stack()
        if not stack:
            return {}
        provider = stack[-1][1]
        # locals() is the running frame's f_locals -- the very
        # same dict, like CPython -- when the scope on top is
        # that frame's own (a comprehension scope pushed over it
        # has its own provider and answers for itself).
        record = self._current_record()
        if record is not None and \
                record.locals_provider is provider:
            return record.synced_locals()
        return provider() if callable(provider) else provider

    def _free_var_values(self, free_names, env, func=None):
        """Free variables a frame's locals() should show: names
        read from an enclosing function/comprehension scope
        (not globals, not the class namespace), plus the
        implicit __class__ cell when the body references
        __class__ or super."""
        values = {}
        for name in free_names:
            current = env.parent
            while current is not None and current.parent is not None:
                if name == "__class__" and current.is_class:
                    if current.class_cell is not None:
                        values[name] = current.class_cell
                    break
                if not current.is_class and name in current.vars:
                    values[name] = current.vars[name]
                    break
                current = current.parent
        if func is not None and func.owner_class is not None and \
                ("__class__" in free_names or "super" in free_names):
            values["__class__"] = func.owner_class
        return values

    def _function_locals_provider(self, func, local):
        def snapshot():
            result = {name: value
                      for name, value in local.vars.items()
                      if name not in func.global_names
                      and name not in func.nonlocal_names
                      and not (name == "super"
                               and "super" not in func.local_names)}
            for name, value in self._free_var_values(
                    func.free_names, local, func).items():
                result.setdefault(name, value)
            return result

        return snapshot

    def _push_function_scope(self, func, local, provider=None):
        if provider is None:
            provider = self._function_locals_provider(func, local)
        self._push_scope(local.root().vars, provider)
        return provider

    # -- interpreted frames ---------------------------------------------------
    # A per-thread stack of _FrameRecords, innermost last.  Only
    # interpreted activations are on it: host and shim calls
    # (inspect.currentframe, sys._getframe, library callbacks)
    # never appear, so f_back/stack() show exactly the
    # interpreted call chain.  Generator/coroutine bodies run on
    # their own threads with their own stack, and their record's
    # f_back is None, like CPython.
    def _frames(self):
        frames = getattr(self._tls, "frames", None)
        if frames is None:
            frames = []
            self._tls.frames = frames
            self._thread_frames[threading.get_ident()] = frames
        return frames

    def _current_record(self):
        frames = self._frames()
        return frames[-1] if frames else None

    def _set_line(self, node):
        """Move the running frame's line to node's line, so a
        callee (or a parked generator) sees the call/yield line
        in f_back/f_lineno, like CPython.  The VM does this per
        instruction; the tree-walker does it at the points that
        can run user code."""
        if node is not None and node.line:
            frames = self._frames()
            if frames:
                frames[-1].line = node.line

    def _make_record(self, filename, line, name, code,
                     globals_dict, locals_provider, parked=False):
        record = _FrameRecord(self, filename, line, name, code,
                              globals_dict, locals_provider)
        if not parked:
            record.back = self._current_record()
        return record

    def _function_record(self, func, globals_dict, provider,
                         parked=False):
        record = self._make_record(
            func.filename, func.line, func.name,
            _function_code(func), globals_dict, provider,
            parked=parked)
        return record

    def _push_record(self, record):
        record.state = "executing"
        self._frames().append(record)
        return record

    def _pop_record(self, record=None):
        frames = self._frames()
        if frames:
            popped = frames.pop()
            if record is None:
                record = popped
        if record is not None and record.state != "finished":
            record.state = "finished"

    def _snapshot_frames(self):
        return [(record.filename, record.line, record.name,
                 record)
                for record in self._frames()]

    def _getframe(self, depth=0):
        """sys._getframe: the interpreted frame depth levels
        above the caller (negative counts as 0, like CPython)."""
        record = self._current_record()
        for _ in range(max(depth, 0)):
            if record is not None:
                record = record.back
        if record is None:
            raise _Raise(ValueError(
                "call stack is not deep enough"))
        return record.materialize()

    def _current_frames(self):
        return {ident: frames[-1].materialize()
                for ident, frames in self._thread_frames.items()
                if frames}

    def error(self, message, node=None):
        # "NameError: ..." and friends become real, catchable
        # exceptions, like CPython.  Syntax errors and internal
        # "unsupported ..." notes stay PyroborosError.
        name, sep, rest = message.partition(": ")
        if sep and name not in ("SyntaxError", "IndentationError"):
            exc_type = getattr(_host_builtins, name, None)
            if isinstance(exc_type, type) and \
                    issubclass(exc_type, BaseException):
                error = exc_type(rest)
                # CPython records the offending name on
                # NameError/AttributeError (the traceback
                # module's "Did you mean" suggestion reads
                # it); recover it from the message.
                if name in ("NameError", "UnboundLocalError",
                            "AttributeError"):
                    for marker in ("name '", "variable '",
                                   "attribute '"):
                        at = rest.find(marker)
                        if at >= 0:
                            end = rest.find(
                                "'", at + len(marker))
                            if end > at:
                                try:
                                    error.name = rest[
                                        at + len(marker):end]
                                except Exception:
                                    pass
                            break
                self._note_context(error)
                raise _Raise(error)
        line = node.line if node is not None else None
        raise PyroborosError(message, line, getattr(self, "filename", None))

    def _is_attribute_error(self, exc):
        if not isinstance(exc, _Raise):
            return False
        value = exc.value
        if isinstance(value, AttributeError):
            return True
        if isinstance(value, PyInstance):
            for klass in value.cls._full_mro:
                if isinstance(klass, type) and \
                        issubclass(klass, AttributeError):
                    return True
        return False

    # -- classes, metaclasses, descriptors ------------------------------------
    def _bind_for_class(self, value, cls):
        """Bind a class-level callable the way CPython would: plain
        functions get the class as first argument (classmethod-style),
        which is how __new__/__init_subclass__/__prepare__ work."""
        if isinstance(value, PyFunction):
            return value.bind(cls)
        if isinstance(value, _StaticMethod):
            return value.func
        if isinstance(value, _ClassMethod):
            return _BoundClassMethod(self, value.func, cls)
        if isinstance(value, types.FunctionType):
            return types.MethodType(value, cls)
        if isinstance(value, classmethod):
            return types.MethodType(value.__func__, cls)
        if isinstance(value, staticmethod):
            return value.__func__
        get = self._descriptor_method(value, "__get__")
        if get is not None:
            return self.call_value(get, [None, cls], {}, None)
        return value

    def _descriptor_method(self, value, name):
        """The bound __get__/__set__/__delete__/__set_name__ of a
        class attribute value, or None if it is not a descriptor."""
        if isinstance(value, PyInstance):
            method = value.cls.find(name)
            if method is _MISSING:
                return None
            return self.bind_maybe(method, value)
        if isinstance(value, (PyFunction, PyClass, _Property,
                              _StaticMethod, _ClassMethod, type,
                              _GeneratedMethod)):
            return None
        for klass in type(value).__mro__:
            if name in klass.__dict__:
                return getattr(value, name)
        return None

    def _is_data_descriptor(self, value):
        if isinstance(value, _Property):
            return True
        return self._descriptor_method(value, "__set__") is not None or \
            self._descriptor_method(value, "__delete__") is not None

    def _call_set_name(self, owner, name, value, node):
        method = self._descriptor_method(value, "__set_name__")
        if method is not None:
            self.call_value(method, [owner, name], {}, node)

    def _metaclass_of(self, bases):
        candidates = [base.metaclass for base in bases
                      if isinstance(base, PyClass)
                      and base.metaclass is not None]
        for candidate in candidates:
            if all(candidate.is_subclass_of(other)
                   for other in candidates):
                return candidate
        if candidates:
            return candidates[0]
        # Inherit a host metaclass from a host base, so
        # class Shape(ABC) and class Color(Enum) work.
        for base in bases:
            if isinstance(base, type) and type(base) is not type:
                return type(base)
        return None

    def make_class(self, name, bases, namespace, metaclass=None,
                   keywords=None, node=None):
        keywords = keywords or {}
        if metaclass is None:
            metaclass = self._metaclass_of(bases)
        if isinstance(metaclass, PyClass):
            # Calling the metaclass runs its __new__/__init__.
            return self.call_value(metaclass,
                                   [name, tuple(bases), namespace],
                                   keywords, node)
        if metaclass is not None and \
                metaclass is not self.builtins.get("type") and \
                not any(isinstance(base, PyClass) for base in bases):
            # A host metaclass (e.g. abc.ABCMeta, enum.EnumType): let
            # it build the class; interpreted functions are real
            # descriptors, so methods still bind.
            host_bases = tuple(object if base is OBJECT_CLASS else base
                               for base in bases)
            cls = self.call_value(metaclass,
                                  [name, host_bases, namespace],
                                  keywords, node)
            for value in namespace.values():
                if isinstance(value, PyFunction):
                    value.owner_class = cls
            return cls
        return self._make_class_raw(name, bases, namespace, metaclass,
                                    keywords, node)

    def _make_class_raw(self, name, bases, namespace, metaclass,
                        keywords, node):
        type_builtin = self.builtins.get("type")
        if not bases:
            bases = [OBJECT_CLASS]
        if metaclass is None or metaclass is type_builtin \
                or metaclass is type:
            # type.__new__(type, ...) still adopts the bases'
            # metaclass, like CPython.
            inferred = self._metaclass_of(bases)
            if isinstance(inferred, PyClass):
                metaclass = inferred
        for base in bases:
            if isinstance(base, PyClass) \
                    and base.metaclass is not None and not (
                        isinstance(metaclass, PyClass)
                        and metaclass.is_subclass_of(base.metaclass)):
                raise _Raise(TypeError(
                    "metaclass conflict: the metaclass of a derived "
                    "class must be a (non-strict) subclass of the "
                    "metaclasses of all its bases"))
        is_metaclass = any(
            base is type_builtin or _resolve_type(base) is type or
            (isinstance(base, PyClass) and base.is_metaclass)
            for base in bases)
        namespace = dict(namespace)
        namespace.setdefault("__doc__", None)
        try:
            cls = PyClass(name, list(bases), namespace,
                          metaclass=metaclass
                          if isinstance(metaclass, PyClass) else None,
                          is_metaclass=is_metaclass)
        except (ValueError, TypeError) as exc:
            raise _Raise(exc)
        cls._interp = self
        for attr_name, value in list(cls.namespace.items()):
            self._call_set_name(cls, attr_name, value, node)
        seen_hooks = set()
        for base in bases:
            if not isinstance(base, PyClass):
                continue
            hook = base.lookup("__init_subclass__")
            if hook is None or id(hook) in seen_hooks:
                continue
            seen_hooks.add(id(hook))
            self.call_value(self._bind_for_class(hook, cls), [],
                            keywords or {}, node)
        return cls

    def _generic_bases(self, bases, type_params, node):
        """Actual bases plus __orig_bases__ for a class statement.

        A subscripted base (list[T], C[int], Generic[T]) keeps its
        alias form in __orig_bases__ and contributes its origin
        as the real base.  A generic class (PEP 695) implicitly
        inherits typing.Generic, appended to both, and may not
        also name Generic explicitly, like CPython.
        """
        generic = _host_typing.Generic
        orig_bases = None
        actual = []
        for base in bases:
            if _is_type_alias(base):
                self.error(
                    "TypeError: typealias() takes exactly 2 "
                    "positional arguments (3 given)", node)
            if _is_generic_alias(base):
                origin = base.__origin__
                if _is_type_alias(origin):
                    self.error(
                        "TypeError: typealias() takes exactly 2 "
                        "positional arguments (3 given)", node)
                orig_bases = list(bases)
                actual.append(origin)
            elif isinstance(base, _host_typing._GenericAlias):
                orig_bases = list(bases)
                actual.append(base.__origin__)
            else:
                actual.append(base)
        if type_params:
            for base in actual:
                if base is generic:
                    if any(_is_generic_alias(orig) or
                           isinstance(orig,
                                      _host_typing._GenericAlias)
                           for orig in bases):
                        self.error(
                            "TypeError: Cannot inherit from "
                            "Generic[...] multiple times.", node)
                    self.error(
                        "TypeError: duplicate base class Generic",
                        node)
            generic_args = tuple(
                _host_typing.Unpack[param]
                if isinstance(param, TypeVarTuple) else param
                for param in type_params)
            key = generic_args[0] if len(generic_args) == 1 \
                else generic_args
            orig_bases = list(bases) + [
                _PyGenericAlias(generic, key)]
            actual.append(generic)
        elif any(base is generic for base in bases):
            self.error("TypeError: Cannot inherit from plain "
                       "Generic", node)
        return actual, (tuple(orig_bases)
                        if orig_bases is not None else None)

    def build_class(self, node, bases, keywords, env,
                    type_params=(), type_env=None):
        """Run a class body over env and build the class.

        Shared by the tree-walker and the VM's MAKE_CLASS: env is
        the enclosing scope (for a VM function, its cell Env, so
        the body and its methods capture enclosing locals with
        late binding).  Decorators and binding the name are the
        caller's job, in CPython's order.  For a generic class
        the body runs over type_env, so the body and its methods
        read the type parameters by name, like CPython.
        """
        keywords = dict(keywords)
        bases, orig_bases = self._generic_bases(
            list(bases), type_params, node)
        if not bases:
            bases = [OBJECT_CLASS]
        metaclass = keywords.pop("metaclass", None)
        if metaclass is None:
            metaclass = self._metaclass_of(bases)
        # A custom metaclass may prepare the namespace first;
        # the class body then writes into that very mapping
        # (enum's _EnumDict tracks members that way).
        namespace = {}
        if isinstance(metaclass, PyClass):
            prepare = metaclass.lookup("__prepare__")
            if prepare is not None:
                namespace = self.call_value(
                    self._bind_for_class(prepare, metaclass),
                    [node.name, tuple(bases)], keywords, node)
        elif isinstance(metaclass, type):
            prepare = getattr(metaclass, "__prepare__", None)
            if prepare is not None:
                namespace = prepare(node.name, tuple(bases),
                                    **keywords)
        if not isinstance(namespace, dict):
            namespace = dict(namespace)
        qualname = env.qualname_prefix + node.name
        class_env = Env(type_env if type_env is not None else env)
        class_env.is_class = True
        class_env.qualname_prefix = qualname + "."
        class_env.vars = namespace
        class_env.vars.setdefault("__module__",
                                  env.root().vars.get("__name__",
                                                      "__main__"))
        class_env.vars.setdefault("__qualname__", qualname)
        local_names, global_names, nonlocal_names = \
            _analyze_scope(node.body, None)
        class_env.local_names = local_names
        class_env.global_names = set(global_names)
        class_env.nonlocal_names = set(nonlocal_names)
        filename = env.root().vars.get(
            "__file__", getattr(self, "filename", "<pyroboros>"))
        record = self._make_record(
            filename, node.line, node.name,
            _FunctionCode(name=node.name, qualname=qualname,
                          filename=filename,
                          firstlineno=node.line,
                          consts=(_docstring_of(node.body),)),
            env.root().vars, class_env.vars)
        self._push_record(record)
        # Class body: locals() is the namespace being built.
        self._push_scope(env.root().vars, class_env.vars)
        try:
            self.exec_body(node.body, class_env)
        finally:
            self._pop_scope()
            self._pop_record(record)
        if "__doc__" not in class_env.vars:
            class_env.vars["__doc__"] = _docstring_of(node.body)
        if type_params:
            class_env.vars["__type_params__"] = type_params
            class_env.vars["__parameters__"] = type_params
        if orig_bases is not None:
            class_env.vars["__orig_bases__"] = orig_bases
            if not type_params:
                parameters = []
                for orig in orig_bases:
                    if _is_generic_alias(orig) or isinstance(
                            orig, _host_typing._GenericAlias):
                        for arg in orig.__args__:
                            if getattr(arg,
                                       "_pyroboros_type_param",
                                       False) or isinstance(
                                           arg, (_host_typing.TypeVar,
                                                 _host_typing
                                                 .TypeVarTuple,
                                                 _host_typing
                                                 .ParamSpec)):
                                if not any(arg is seen for seen in parameters):
                                    parameters.append(arg)
                if parameters:
                    class_env.vars["__parameters__"] = \
                        tuple(parameters)
        cls = self.make_class(node.name, bases, class_env.vars,
                              metaclass, keywords, node)
        if isinstance(cls, PyClass):
            cls.type_params = type_params
            cls.orig_bases = orig_bases
            cls.filename = getattr(self, "filename", None)
            cls.line = node.line
        # Fill the __class__ cell only now: a method called
        # while the body is still running sees it unbound, like
        # CPython, and a decorator replacing the class does not
        # change what __class__ means inside its methods.
        class_env.class_cell = cls
        return cls

    # -- statements -----------------------------------------------------------
    def exec_body(self, body, env):
        result = None
        for stmt in body:
            result = self.exec_stmt(stmt, env)
        return result

    def exec_stmt(self, node, env):
        frames = self._frames()
        if frames:
            frames[-1].line = node.line
        try:
            return self._exec_stmt(node, env)
        except (_Raise, PyroborosError) as exc:
            # Capture the call stack at the deepest statement, before
            # the frames unwind, so format_error can show a traceback.
            if getattr(exc, "pyro_frames", None) is None:
                exc.pyro_frames = self._snapshot_frames()
            raise

    def _exec_stmt(self, node, env):
        kind = node.kind
        if kind == "expr":
            return self.evaluate(node.value, env)
        if kind == "pass":
            return None
        if kind == "assign":
            value = self.evaluate(node.value, env)
            for target in node.targets:
                self.assign(target, value, env)
            return None
        if kind == "annassign":
            # Module/class annotations are evaluated and stored in
            # __annotations__; function-local ones are not evaluated.
            if env.is_class or env.local_names is None:
                annotation = self._evaluate_annotation(
                    node.annotation, env)
                annotations = env.vars.setdefault("__annotations__", {})
                annotations[node.target] = annotation
            if node.value is not None:
                value = self.evaluate(node.value, env)
                self.assign(Node("name", node.line, id=node.target),
                            value, env)
            return None
        if kind == "augassign":
            # Attribute/subscript targets are evaluated exactly
            # once, like CPython (obj[key] += v must not re-run the
            # obj/key expressions when storing).
            target = node.target
            if target.kind == "attr":
                obj = self.evaluate(target.value, env)
                current = self.get_attr(obj, target.attr, node)
                value = self.evaluate(node.value, env)
                result = self.augmented(node.op, current, value, node)
                self.set_attr(obj, target.attr, result, node)
                return None
            if target.kind == "subscript":
                obj = self.evaluate(target.value, env)
                key = self.evaluate(target.slice, env)
                current = self.get_item(obj, key, node)
                value = self.evaluate(node.value, env)
                result = self.augmented(node.op, current, value, node)
                self.set_item(obj, key, result, node)
                return None
            current = self.evaluate(node.target, env)
            value = self.evaluate(node.value, env)
            result = self.augmented(node.op, current, value, node)
            self.assign(node.target, result, env)
            return None
        if kind == "return":
            value = self.evaluate(node.value, env) if node.value else None
            raise _Return(value)
        if kind == "break":
            raise _Break()
        if kind == "continue":
            raise _Continue()
        if kind == "if":
            if self.truthy(self.evaluate(node.test, env)):
                return self.exec_body(node.body, env)
            return self.exec_body(node.orelse, env)
        if kind == "while":
            broke = False
            while True:
                # Reset the frame line so an error in the test (or in a
                # call it makes) points at the while line, not the body.
                frames = self._frames()
                if frames:
                    frames[-1].line = node.line
                if not self.truthy(self.evaluate(node.test, env)):
                    break
                try:
                    self.exec_body(node.body, env)
                except _Break:
                    broke = True
                    break
                except _Continue:
                    continue
            if not broke:
                self.exec_body(node.orelse, env)
            return None
        if kind == "for":
            broke = False
            iterator = self.iterate(self.evaluate(node.iter, env), node)
            while True:
                frames = self._frames()
                if frames:
                    frames[-1].line = node.line
                try:
                    item = next(iterator)
                except StopIteration:
                    break
                self.assign(node.target, item, env)
                try:
                    self.exec_body(node.body, env)
                except _Break:
                    broke = True
                    break
                except _Continue:
                    continue
            if not broke:
                self.exec_body(node.orelse, env)
            return None
        if kind == "def":
            # CPython evaluates decorator expressions top to
            # bottom, then the defaults, then applies the
            # decorators bottom to top.
            decorators = []
            for decorator in node.decorators:
                self._set_line(decorator)
                decorators.append(self.evaluate(decorator, env))
            func = self.make_function(node, env, node.name)
            for decorator, deco_node in zip(
                    reversed(decorators),
                    reversed(node.decorators)):
                func = self.call_value(decorator, [func], {},
                                       deco_node)
            self.assign(Node("name", node.line,
                             id=getattr(node, "bind_name",
                                        node.name)), func, env)
            return None
        if kind == "class":
            decorators = []
            for decorator in node.decorators:
                self._set_line(decorator)
                decorators.append(self.evaluate(decorator, env))
            # Bases and keyword values run in the type-parameter
            # scope for a generic class; decorators do not.
            type_params, type_env = self._make_type_params(node, env)
            bases = []
            for base_node in node.bases:
                base = self.evaluate(base_node, type_env)
                bases.append(base)
            keywords = {}
            for keyword, value_node in \
                    getattr(node, "keywords", {}).items():
                keywords[keyword] = self.evaluate(value_node, type_env)
            cls = self.build_class(node, bases, keywords, env,
                                   type_params, type_env)
            for decorator, deco_node in zip(
                    reversed(decorators),
                    reversed(node.decorators)):
                cls = self.call_value(decorator, [cls], {},
                                      deco_node)
            self.assign(Node("name", node.line,
                             id=getattr(node, "bind_name",
                                        node.name)), cls, env)
            return None
        if kind == "typealias":
            type_params, type_env = self._make_type_params(node, env)
            module = env.root().vars.get("__name__", "__main__")
            alias = TypeAliasType(node.name, module, type_params,
                                  node.value, self, type_env)
            self.assign(Node("name", node.line,
                             id=getattr(node, "bind_name",
                                        node.name)), alias, env)
            return None
        if kind == "match":
            subject = self.evaluate(node.subject, env)
            for case in node.cases:
                bindings = self.match_pattern(case.pattern, subject, env)
                if bindings is None:
                    continue
                for name, value in bindings.items():
                    self.assign(Node("name", case.line, id=name), value,
                                env)
                if case.guard is not None and not self.truthy(
                        self.evaluate(case.guard, env)):
                    continue
                return self.exec_body(case.body, env)
            return None
        if kind == "asyncfor":
            return self.exec_async_for(node, env)
        if kind == "try":
            return self.exec_try(node, env)
        if kind == "with":
            return self.exec_with(node, env, 0,
                                  getattr(node, "is_async", False))
        if kind == "raise":
            if node.value is None:
                if not self.exception_stack:
                    self.error("RuntimeError: No active exception to "
                               "re-raise", node)
                value = self.exception_stack[-1]
                self._note_context(value, force=True)
                wrapper = _Raise(value)
                wrapper.bare = True
                raise wrapper
            value = self._instantiate_exception(
                self.evaluate(node.value, env), node)
            cause = getattr(node, "cause", None)
            if cause is not None:
                _set_cause(value, self._prepare_cause(
                    self.evaluate(cause, env)))
            self._note_context(value, force=True)
            raise _Raise(value)
        if kind == "assert":
            if not self.truthy(self.evaluate(node.test, env)):
                msg = self.evaluate(node.msg, env) if node.msg else ""
                error = AssertionError(msg)
                self._note_context(error, force=True)
                raise _Raise(error)
            return None
        if kind == "global":
            env.global_names.update(node.names)
            return None
        if kind == "nonlocal":
            env.nonlocal_names.update(node.names)
            return None
        if kind == "del":
            for target in node.targets:
                self.delete(target, env)
            return None
        if kind == "import":
            for dotted, alias, bind in node.names:
                module = self.import_module(dotted, node)
                if alias:
                    self.assign(Node("name", node.line, id=bind),
                                module, env)
                else:
                    top = dotted.split(".")[0]
                    self.assign(Node("name", node.line, id=bind),
                                self.import_module(top, node), env)
            return None
        if kind == "fromimport":
            module = self.import_module(node.module, node) \
                if node.module else None
            if node.star:
                # __all__ decides when the module defines it
                # (copy's is Error/copy/deepcopy, not the
                # dispatch_table it also carries); otherwise
                # every name not starting with an underscore.
                if isinstance(module, PyModule):
                    all_names = module.env.vars.get("__all__")
                else:
                    all_names = getattr(module, "__all__", None)
                if all_names is not None:
                    for name in all_names:
                        env.vars[name] = self.get_attr(
                            module, name, node)
                else:
                    for name in self.module_names(module):
                        if not name.startswith("_"):
                            env.vars[name] = self.get_attr(
                                module, name, node)
                return None
            for name, alias, bind in node.names:
                try:
                    value = self.get_attr(module, name, node)
                except (PyroborosError, _Raise):
                    # Maybe a submodule: from package import submodule
                    value = self.import_module(
                        (node.module + "." + name) if node.module else name,
                        node)
                self.assign(Node("name", node.line, id=bind),
                            value, env)
            return None
        self.error("unsupported statement %r" % kind, node)

    # -- pattern matching -------------------------------------------------------
    def match_pattern(self, pattern, value, env):
        """Return a dict of captured names, or None if it does not match.

        Bindings are only applied by the caller once the whole pattern
        has matched, so a failed alternative leaves nothing behind.
        """
        kind = pattern.kind
        if kind == "pat_wildcard":
            return {}
        if kind == "pat_capture":
            return {pattern.name: value}
        if kind == "pat_literal":
            literal = self.evaluate(pattern.value, env)
            if literal is None or isinstance(literal, bool):
                return {} if value is literal else None
            return {} if self.compare("==", value, literal,
                                      pattern) else None
        if kind == "pat_value":
            expected = self.evaluate(pattern.value, env)
            return {} if self.compare("==", value, expected,
                                      pattern) else None
        if kind == "pat_or":
            for alt in pattern.alts:
                bindings = self.match_pattern(alt, value, env)
                if bindings is not None:
                    return bindings
            return None
        if kind == "pat_as":
            bindings = self.match_pattern(pattern.pattern, value, env)
            if bindings is None:
                return None
            if pattern.name != "_":
                bindings[pattern.name] = value
            return bindings
        if kind == "pat_seq":
            return self._match_sequence(pattern, value, env)
        if kind == "pat_map":
            return self._match_mapping(pattern, value, env)
        if kind == "pat_class":
            return self._match_class(pattern, value, env)
        self.error("unsupported pattern %r" % kind, pattern)

    def _match_sequence(self, pattern, value, env):
        if isinstance(value, (str, bytes, bytearray, dict, set,
                              frozenset)):
            return None
        if isinstance(value, PyInstance):
            payload = _payload(value)
            if isinstance(payload, (list, tuple)):
                items = list(payload)
            elif payload is not _MISSING:
                return None
            elif value.cls.lookup("__len__") is None or \
                    value.cls.lookup("__getitem__") is None:
                # Objects with __len__/__getitem__ count as
                # sequences too.
                return None
            else:
                items = list(self.iterate(value, pattern))
        elif isinstance(value, (list, tuple)):
            items = list(value)
        else:
            return None
        elts = pattern.elts
        starred = [i for i, elt in enumerate(elts)
                   if elt.kind == "pat_star"]
        bindings = {}
        if starred:
            idx = starred[0]
            before = elts[:idx]
            after = elts[idx + 1:]
            if len(items) < len(before) + len(after):
                return None
            pairs = list(zip(before, items[:len(before)]))
            pairs += list(zip(after,
                              items[len(items) - len(after):]))
            if elts[idx].name is not None:
                bindings[elts[idx].name] = \
                    items[len(before):len(items) - len(after)]
        else:
            if len(items) != len(elts):
                return None
            pairs = list(zip(elts, items))
        for sub, item in pairs:
            sub_bindings = self.match_pattern(sub, item, env)
            if sub_bindings is None:
                return None
            bindings.update(sub_bindings)
        return bindings

    def _match_mapping(self, pattern, value, env):
        payload = _payload(value)
        if isinstance(payload, dict):
            value = payload
        if not isinstance(value, dict):
            return None
        bindings = {}
        seen_keys = []
        for key_node, sub in pattern.items:
            key = self.evaluate(key_node, env)
            if key not in value:
                return None
            seen_keys.append(key)
            sub_bindings = self.match_pattern(sub, value[key], env)
            if sub_bindings is None:
                return None
            bindings.update(sub_bindings)
        if pattern.rest is not None:
            bindings[pattern.rest] = {
                key: item for key, item in value.items()
                if key not in seen_keys}
        return bindings

    def _is_instance(self, value, cls):
        if isinstance(cls, tuple):
            return any(self._is_instance(value, item) for item in cls)
        if cls is self.builtins.get("type"):
            return isinstance(value, (PyClass, type))
        if cls is OBJECT_CLASS:
            return True
        if isinstance(value, _HOST_BASE_EXCEPTION_GROUP) and \
                (cls is EXCEPTION_GROUP_CLASS or
                 cls is BASE_EXCEPTION_GROUP_CLASS):
            return cls is BASE_EXCEPTION_GROUP_CLASS or \
                isinstance(value, _HOST_EXCEPTION_GROUP)
        if _is_group_value(value) and \
                (cls is _HOST_EXCEPTION_GROUP or
                 cls is _HOST_BASE_EXCEPTION_GROUP):
            return cls is _HOST_BASE_EXCEPTION_GROUP or \
                value.cls.is_subclass_of(EXCEPTION_GROUP_CLASS)
        cls = _resolve_type(cls)
        if isinstance(value, PyClass) and isinstance(cls, PyClass):
            metaclass = value.metaclass
            return metaclass is not None and \
                metaclass.is_subclass_of(cls)
        if isinstance(value, PyInstance) and isinstance(cls, PyClass):
            return value.cls.is_subclass_of(cls)
        pyro_class = getattr(value, "_pyroboros_class", None)
        if pyro_class is not None and isinstance(cls, PyClass):
            return pyro_class.is_subclass_of(cls)
        if isinstance(value, PyInstance) and isinstance(cls, type):
            if cls is object:
                return True
            for klass in value.cls._full_mro:
                if isinstance(klass, type) and issubclass(klass, cls):
                    return True
            return False
        if isinstance(cls, type):
            return isinstance(value, cls)
        return False

    def _match_class(self, pattern, value, env):
        cls = self.evaluate(pattern.cls, env)
        if not self._is_instance(value, cls):
            return None
        bindings = {}
        if pattern.pos:
            match_args = None
            if isinstance(cls, PyClass):
                match_args = cls.lookup("__match_args__")
            else:
                match_args = getattr(cls, "__match_args__", None)
            if match_args is None:
                # Builtins like int(x) / str(s) match the value
                # itself, and so do their interpreted
                # subclasses (case MyInt(x) binds the value).
                resolved = cls._host_base \
                    if isinstance(cls, PyClass) and \
                    cls._host_base is not None \
                    else _resolve_type(cls)
                if any(resolved is kind for kind in
                       (int, float, complex, str, bool, bytes,
                        bytearray, list, tuple, dict, set,
                        frozenset)) and len(pattern.pos) == 1:
                    return self.match_pattern(pattern.pos[0], value, env)
                self.error("TypeError: %s() accepts 0 positional "
                           "sub-patterns" % getattr(cls, "name",
                                                    type(cls).__name__),
                           pattern)
            if len(pattern.pos) > len(match_args):
                self.error("TypeError: %s() accepts %d positional "
                           "sub-patterns" % (getattr(cls, "name", cls),
                                             len(match_args)), pattern)
            for attr, sub in zip(match_args, pattern.pos):
                try:
                    item = self.get_attr(value, attr, pattern)
                except _Raise as exc:
                    if not self._is_attribute_error(exc):
                        raise
                    return None
                sub_bindings = self.match_pattern(sub, item, env)
                if sub_bindings is None:
                    return None
                bindings.update(sub_bindings)
        for attr, sub in pattern.kw:
            try:
                item = self.get_attr(value, attr, pattern)
            except _Raise as exc:
                if not self._is_attribute_error(exc):
                    raise
                return None
            sub_bindings = self.match_pattern(sub, item, env)
            if sub_bindings is None:
                return None
            bindings.update(sub_bindings)
        return bindings

    def exec_try(self, node, env):
        # The exception propagating through the finally body, if
        # any: a bare raise there re-raises it, like CPython.
        propagating = _UNBOUND
        try:
            try:
                self.exec_body(node.body, env)
            except (_Return, _Break, _Continue):
                raise
            except _Raise as exc:
                self._note_raised(exc)
                self._tb_arrive(exc.value, exc.pyro_frames,
                                bare=exc.bare)
                try:
                    self._handle_exception(node, env, exc.value)
                except _Raise as reraised:
                    # An unmatched handler re-raises the same exception;
                    # keep the traceback captured where it was raised.
                    if reraised.pyro_frames is None:
                        reraised.pyro_frames = exc.pyro_frames
                    propagating = reraised.value
                    raise
                except BaseException as new_exc:
                    if isinstance(new_exc, _Raise):
                        propagating = new_exc.value
                    elif isinstance(new_exc, Exception) and \
                            not isinstance(new_exc, (PyroborosError,
                                                     _Return, _Break,
                                                     _Continue)):
                        propagating = new_exc
                    raise
            except PyroborosError:
                raise
            except Exception as exc:  # host exception from primitives
                self._note_raised(exc)
                self._tb_arrive(
                    exc, getattr(exc, "pyro_frames", None))
                try:
                    self._handle_exception(node, env, exc)
                except _Raise as reraised:
                    propagating = reraised.value
                    raise
                except BaseException as new_exc:
                    if isinstance(new_exc, Exception) and \
                            not isinstance(new_exc, (PyroborosError,
                                                     _Return, _Break,
                                                     _Continue)):
                        propagating = new_exc
                    raise
            else:
                try:
                    self.exec_body(node.orelse, env)
                except _Raise as exc:
                    self._note_raised(exc)
                    self._tb_arrive(exc.value, exc.pyro_frames,
                                    bare=exc.bare)
                    propagating = exc.value
                    raise
                except Exception as exc:
                    if not isinstance(exc, (PyroborosError, _Return,
                                            _Break, _Continue)):
                        self._note_raised(exc)
                        self._tb_arrive(
                            exc, getattr(exc, "pyro_frames", None))
                        propagating = exc
                    raise
        finally:
            if node.finalbody:
                if propagating is not _UNBOUND:
                    self.exception_stack.append(propagating)
                    try:
                        self.exec_body(node.finalbody, env)
                    except BaseException as new_exc:
                        # Raised in the finally body: its context
                        # is the exception propagating through it.
                        self._note_raised(new_exc)
                        raise
                    finally:
                        self.exception_stack.pop()
                else:
                    try:
                        self.exec_body(node.finalbody, env)
                    except BaseException as new_exc:
                        self._note_raised(new_exc)
                        raise
        return None

    def _handle_exception(self, node, env, value):
        if node.handlers and getattr(node.handlers[0], "star",
                                     False):
            return self.handle_exception_star(node, env, value)
        return self.handle_exception(node, env, value)

    def handle_exception(self, node, env, value):
        for handler in node.handlers:
            if handler.type is None:
                matched = True
            else:
                # While the handler type is evaluated the
                # exception being matched is the handled one,
                # like CPython.
                self.exception_stack.append(value)
                try:
                    exc_type = self.evaluate(handler.type, env)
                except BaseException as new_exc:
                    self._note_raised(new_exc)
                    raise
                finally:
                    self.exception_stack.pop()
                matched = self.exception_matches(value, exc_type)
            if matched:
                _mark_context_noted(value, False)
                _mark_tb_caught(value)
                if handler.name:
                    # Bind (and later delete) in the declared
                    # namespace: a global/nonlocal handler name
                    # lives there, not in this frame, like CPython.
                    self.assign(Node("name", handler.line,
                                     id=handler.name), value, env)
                self.exception_stack.append(value)
                try:
                    self.exec_body(handler.body, env)
                except BaseException as new_exc:
                    self._note_raised(new_exc)
                    raise
                finally:
                    self.exception_stack.pop()
                    if handler.name:
                        if handler.name in env.global_names:
                            env.root().vars.pop(handler.name, None)
                        elif handler.name in env.nonlocal_names:
                            outer = self._nonlocal_env(
                                env, handler.name)
                            if outer is not None:
                                outer.vars.pop(handler.name, None)
                        else:
                            env.vars.pop(handler.name, None)
                return
        raise _Raise(value)

    def exception_matches(self, value, exc_type):
        if isinstance(exc_type, tuple):
            return any(self.exception_matches(value, t) for t in exc_type)
        if isinstance(value, PyInstance) and isinstance(exc_type, PyClass):
            return value.cls.is_subclass_of(exc_type)
        if isinstance(value, _HOST_BASE_EXCEPTION_GROUP) and \
                (exc_type is EXCEPTION_GROUP_CLASS or
                 exc_type is BASE_EXCEPTION_GROUP_CLASS):
            # A host group caught by the interpreted group class.
            return exc_type is BASE_EXCEPTION_GROUP_CLASS or \
                isinstance(value, _HOST_EXCEPTION_GROUP)
        if _is_group_value(value) and \
                (exc_type is _HOST_BASE_EXCEPTION_GROUP or
                 exc_type is _HOST_EXCEPTION_GROUP):
            # An interpreted group caught by the host group type.
            return exc_type is _HOST_BASE_EXCEPTION_GROUP or \
                value.cls.is_subclass_of(EXCEPTION_GROUP_CLASS)
        pyro_class = getattr(value, "_pyroboros_class", None)
        if pyro_class is not None and isinstance(exc_type, PyClass):
            return pyro_class.is_subclass_of(exc_type)
        if isinstance(value, PyInstance) and isinstance(exc_type, type):
            for klass in value.cls._full_mro:
                if isinstance(klass, type) and \
                        issubclass(klass, exc_type):
                    return True
            return False
        if isinstance(exc_type, type):
            return isinstance(value, exc_type)
        return False

    # -- exception groups (PEP 654) -----------------------------------------
    def _is_exception_class(self, value):
        if isinstance(value, PyClass):
            return any(isinstance(klass, type) and
                       issubclass(klass, BaseException)
                       for klass in value._full_mro)
        return isinstance(value, type) and \
            issubclass(value, BaseException)

    def _is_group_class(self, value):
        if isinstance(value, PyClass):
            return value.is_subclass_of(BASE_EXCEPTION_GROUP_CLASS)
        return isinstance(value, type) and \
            issubclass(value, _HOST_BASE_EXCEPTION_GROUP)

    def _exception_is_exception(self, value):
        """True when the exception derives from Exception (not
        only BaseException), which decides ExceptionGroup vs
        BaseExceptionGroup, like CPython."""
        if isinstance(value, PyInstance):
            return any(isinstance(klass, type) and
                       issubclass(klass, Exception)
                       for klass in value.cls._full_mro)
        return isinstance(value, Exception)

    def _group_error(self, error):
        self._note_context(error)
        raise _Raise(error)

    def _validate_group_exceptions(self, value):
        if isinstance(value, (list, tuple, str, bytes, range)):
            items = list(value)
        elif isinstance(value, PyInstance) and \
                value.cls.lookup("__len__") is not None and \
                value.cls.lookup("__getitem__") is not None:
            items = list(self.iterate(value, None))
        else:
            self._group_error(TypeError(
                "second argument (exceptions) must be a sequence"))
        if not items:
            self._group_error(ValueError(
                "second argument (exceptions) must be a "
                "non-empty sequence"))
        for index, item in enumerate(items):
            if not _is_exception_value(item):
                self._group_error(ValueError(
                    "Item %d of second argument (exceptions) is "
                    "not an exception" % index))
        return tuple(items)

    def _make_group(self, message, exceptions, cls=None):
        """A group instance; with no class (or plain
        BaseExceptionGroup) the class follows the contents --
        ExceptionGroup when every sub-exception derives from
        Exception, like CPython.  A subclass keeps its class."""
        exceptions = tuple(exceptions)
        all_exception = all(self._exception_is_exception(item)
                            for item in exceptions)
        if cls is None or cls is BASE_EXCEPTION_GROUP_CLASS:
            cls = EXCEPTION_GROUP_CLASS if all_exception \
                else BASE_EXCEPTION_GROUP_CLASS
        elif cls is EXCEPTION_GROUP_CLASS and not all_exception:
            self._group_error(TypeError(
                "Cannot nest BaseExceptions in an ExceptionGroup"))
        elif cls is not EXCEPTION_GROUP_CLASS and \
                cls.is_subclass_of(EXCEPTION_GROUP_CLASS) and \
                not all_exception:
            self._group_error(TypeError(
                "Cannot nest BaseExceptions in %r" % cls.name))
        instance = PyInstance(cls)
        instance.dict["message"] = message
        instance.dict["exceptions"] = exceptions
        instance.dict["args"] = (message, list(exceptions))
        instance.dict["__cause__"] = None
        instance.dict["__context__"] = None
        instance.dict["__suppress_context__"] = False
        return instance

    def _make_group_from_call(self, cls, args, kwargs):
        if kwargs and len(args) == 2:
            self._group_error(TypeError(
                "%s() takes no keyword arguments" % cls.name))
        if len(args) != 2:
            self._group_error(TypeError(
                "BaseExceptionGroup.__new__() takes exactly 2 "
                "arguments (%d given)" % len(args)))
        message, exceptions = args
        if not isinstance(message, str):
            type_name = "None" if message is None else \
                message.cls.name if isinstance(message, PyInstance) \
                else type(message).__name__
            self._group_error(TypeError(
                "BaseExceptionGroup.__new__() argument 1 must "
                "be str, not %s" % type_name))
        return self._make_group(
            message, self._validate_group_exceptions(exceptions),
            cls)

    def _copy_group_chain(self, source, target):
        # A split-off part keeps the original's chaining, like
        # CPython: __cause__/__context__/__suppress_context__
        # carry over, and travelling further must not re-note
        # a different context over them.
        _set_chain(target, "__cause__",
                   _get_chain(source, "__cause__"))
        _set_chain(target, "__context__",
                   _get_chain(source, "__context__"))
        _set_suppress_context(
            target, _get_suppress_context(source))
        _mark_context_noted(target)
        # A split-off part carries the original's traceback,
        # like CPython (derive() builds a fresh group with
        # none, through _make_group directly).
        entries = getattr(source, "_pyro_frames", None)
        if entries:
            _set_tb_entries(
                target, entries,
                getattr(source, "_pyro_tb_start", None) or 0)
            if getattr(source, "_pyro_tb_caught", False):
                _mark_tb_caught(target)

    def _derive_group(self, original, exceptions):
        derived = self._make_group(_group_message(original),
                                   exceptions)
        self._copy_group_chain(original, derived)
        return derived

    def _validate_split_condition(self, condition):
        """subgroup()/split() condition: an exception type, a
        tuple of them, or a callable; anything else is the
        TypeError CPython raises."""
        def is_type(value):
            return self._is_exception_class(value)

        if isinstance(condition, tuple):
            if all(is_type(item) for item in condition):
                return ("type", condition)
        elif is_type(condition):
            return ("type", condition)
        elif not isinstance(condition, (PyClass, type)) and \
                (isinstance(condition, PyFunction) or
                 (isinstance(condition, PyInstance) and
                  condition.cls.lookup("__call__") is not None) or
                 callable(condition)):
            return ("callable", condition)
        self._group_error(TypeError(
            "expected a function, exception type or tuple of "
            "exception types"))

    def _split_group(self, group, kind, condition):
        """(matched, rest) for a group, preserving nesting and
        messages; either side may be None.  A callable is
        consulted on each group first (a true result takes the
        whole group), then on the leaves; a group-class type
        condition likewise takes the whole group, while other
        types match leaf by leaf, like CPython."""
        def matches_leaf(value):
            if kind == "callable":
                return self.truthy(self.call_value(
                    condition, [value], {}, None))
            return self.exception_matches(value, condition)

        def split_node(node):
            if kind == "callable":
                if matches_leaf(node):
                    return node, None
            else:
                types = condition if isinstance(condition, tuple) \
                    else (condition,)
                if any(self._is_group_class(item) and
                       self.exception_matches(node, item)
                       for item in types):
                    return node, None
            matched_children = []
            rest_children = []
            for child in _group_exceptions(node):
                if _is_group_value(child):
                    matched, rest = split_node(child)
                    if matched is not None:
                        matched_children.append(matched)
                    if rest is not None:
                        rest_children.append(rest)
                elif matches_leaf(child):
                    matched_children.append(child)
                else:
                    rest_children.append(child)
            matched = self._derive_group(node, matched_children) \
                if matched_children else None
            rest = self._derive_group(node, rest_children) \
                if rest_children else None
            return matched, rest

        return split_node(group)

    def _group_leaves(self, group, out):
        for child in _group_exceptions(group):
            if _is_group_value(child):
                self._group_leaves(child, out)
            else:
                out.append(child)

    def _prune_group(self, group, handled_counts):
        """The group with the handled leaves removed (structure
        and messages preserved), or None when nothing is left.
        This is the remainder an except* re-raises: a bare
        raise in a handler leaves its leaves unhandled, so
        they merge back here exactly as CPython does."""
        def prune_node(node):
            kept = []
            for child in _group_exceptions(node):
                if _is_group_value(child):
                    pruned = prune_node(child)
                    if pruned is not None:
                        kept.append(pruned)
                elif handled_counts.get(id(child), 0):
                    handled_counts[id(child)] -= 1
                else:
                    kept.append(child)
            if not kept:
                return None
            return self._derive_group(node, kept)

        return prune_node(group)

    def _group_method(self, value, name):
        """Bound subgroup/split/derive for a group instance."""
        def check_args(args, kwargs):
            if kwargs or len(args) != 1:
                self._group_error(TypeError(
                    "%s() takes exactly one argument (%d given)"
                    % (name, len(args))))

        def subgroup(*args, **kwargs):
            check_args(args, kwargs)
            kind, condition = self._validate_split_condition(
                args[0])
            matched, _rest = self._split_group(value, kind,
                                               condition)
            return matched

        def split(*args, **kwargs):
            check_args(args, kwargs)
            kind, condition = self._validate_split_condition(
                args[0])
            return self._split_group(value, kind, condition)

        def derive(*args, **kwargs):
            check_args(args, kwargs)
            return self._make_group(
                _group_message(value),
                self._validate_group_exceptions(args[0]))

        return {"subgroup": subgroup, "split": split,
                "derive": derive}[name]

    def _validate_except_star_type(self, exc_type, original):
        types = []

        def collect(value):
            if isinstance(value, tuple):
                for item in value:
                    collect(item)
            else:
                types.append(value)

        collect(exc_type)
        for item in types:
            if not self._is_exception_class(item):
                error = TypeError(
                    "catching classes that do not inherit from "
                    "BaseException is not allowed")
                _set_chain(error, "__context__", original)
                _mark_context_noted(error)
                raise _Raise(error)
        for item in types:
            if self._is_group_class(item):
                error = TypeError(
                    "catching ExceptionGroup with except* is "
                    "not allowed. Use except instead.")
                _set_chain(error, "__context__", original)
                _mark_context_noted(error)
                raise _Raise(error)

    def handle_exception_star(self, node, env, value):
        """except*: each handler splits the remaining group and
        runs with its matched subgroup; exceptions raised in
        handlers are collected, and at the end the collected
        exceptions plus the unhandled remainder are raised --
        a single one plain, several as a group with an empty
        message, like CPython.  A non-group exception is
        wrapped in a group with an empty message first (and
        re-raised plain when no handler matches it)."""
        original = value
        was_group = _is_group_value(value)
        working = value if was_group else self._make_group(
            "", [value])
        _mark_context_noted(original, False)
        remaining = working
        handled_counts = {}
        new_exceptions = []
        last_matched = None
        for handler in node.handlers:
            # The handler type is evaluated (and validated) for
            # every handler, even once nothing remains; while
            # it runs, the handled exception is the previous
            # matched subgroup, or the original, like CPython.
            self.exception_stack.append(
                last_matched if last_matched is not None
                else original)
            try:
                exc_type = self.evaluate(handler.type, env)
            except BaseException as new_exc:
                self._note_raised(new_exc)
                raise
            finally:
                self.exception_stack.pop()
            self._validate_except_star_type(exc_type, original)
            if remaining is None:
                continue
            matched, remaining = self._split_group(
                remaining, "type", exc_type)
            if matched is None:
                continue
            last_matched = matched
            _mark_context_noted(matched, False)
            _mark_tb_caught(matched)
            if handler.name:
                self.assign(Node("name", handler.line,
                                 id=handler.name), matched, env)
            self.exception_stack.append(matched)
            bare_reraise = False
            try:
                self.exec_body(handler.body, env)
            except _Raise as exc:
                if exc.bare and exc.value is matched:
                    bare_reraise = True
                else:
                    self._note_raised(exc)
                    self._tb_arrive(exc.value, exc.pyro_frames,
                                    bare=exc.bare)
                    new_exceptions.append(exc.value)
            except (_Return, _Break, _Continue, PyroborosError):
                raise
            except BaseException as new_exc:
                # A host exception (KeyboardInterrupt,
                # CancelledError, ...) raised in the handler is
                # collected like any other; the remaining
                # handlers still run, like CPython.
                self._note_raised(new_exc)
                self._tb_arrive(
                    new_exc, getattr(new_exc, "pyro_frames", None))
                new_exceptions.append(new_exc)
            finally:
                self.exception_stack.pop()
                if handler.name:
                    if handler.name in env.global_names:
                        env.root().vars.pop(handler.name, None)
                    elif handler.name in env.nonlocal_names:
                        outer = self._nonlocal_env(
                            env, handler.name)
                        if outer is not None:
                            outer.vars.pop(handler.name, None)
                    else:
                        env.vars.pop(handler.name, None)
            if not bare_reraise:
                leaves = []
                self._group_leaves(matched, leaves)
                for leaf in leaves:
                    handled_counts[id(leaf)] = \
                        handled_counts.get(id(leaf), 0) + 1
        if not was_group and last_matched is None and \
                not new_exceptions:
            raise _Raise(original)
        rest = self._prune_group(working, handled_counts)
        elements = new_exceptions + \
            ([rest] if rest is not None else [])
        if not elements:
            return
        if len(elements) == 1:
            raise _Raise(elements[0])
        combined = self._make_group("", elements)
        _mark_context_noted(combined)
        raise _Raise(combined)

    def _record_star_handled(self, state, matched):
        """Count a matched subgroup's leaves as handled, so the
        remainder EXC_STAR_FINISH re-raises excludes them (a
        bare raise skips this, merging them back)."""
        leaves = []
        self._group_leaves(matched, leaves)
        for leaf in leaves:
            state["handled"][id(leaf)] = \
                state["handled"].get(id(leaf), 0) + 1

    def _finish_exc_star(self, state):
        """The end of an except* dispatch, mirroring
        handle_exception_star: a non-group exception no handler
        matched re-raises plain (the original wrapper, so its
        traceback frames survive); otherwise the collected
        handler exceptions plus the unhandled remainder raise
        -- a single one plain, several as a group with an
        empty message.  Returns when nothing is left."""
        if not state["was_group"] and \
                state["last_matched"] is None and \
                not state["new"]:
            raise state["orig"]
        rest = self._prune_group(state["working"],
                                 state["handled"])
        elements = state["new"] + \
            ([rest] if rest is not None else [])
        if not elements:
            return
        if len(elements) == 1:
            raise _Raise(elements[0])
        combined = self._make_group("", elements)
        _mark_context_noted(combined)
        raise _Raise(combined)

    def exec_with(self, node, env, index, is_async=False):
        if index >= len(node.items):
            return self.exec_body(node.body, env)
        context_node, target = node.items[index]
        manager = self.evaluate(context_node, env)
        enter_name = "__aenter__" if is_async else "__enter__"
        exit_name = "__aexit__" if is_async else "__exit__"
        enter = self.get_attr(manager, enter_name, node)
        value = self.call_value(enter, [], {}, node)
        if is_async:
            value = self.await_value(value, node)
        if target is not None:
            self.assign(target, value, env)
        exit_method = self.get_attr(manager, exit_name, node)

        def run_exit(exc_type, exc_value):
            if exc_value is not None:
                self.exception_stack.append(exc_value)
            try:
                suppressed = self.call_value(
                    exit_method,
                    [exc_type, exc_value,
                     _get_traceback(exc_value)
                     if exc_value is not None else None], {},
                    node)
                if is_async:
                    suppressed = self.await_value(suppressed, node)
            except BaseException as new_exc:
                self._note_raised(new_exc)
                raise
            finally:
                if exc_value is not None:
                    self.exception_stack.pop()
            return suppressed

        try:
            result = self.exec_with(node, env, index + 1, is_async)
        except (_Return, _Break, _Continue):
            run_exit(None, None)
            raise
        except _Raise as exc:
            self._note_raised(exc)
            self._tb_arrive(exc.value, exc.pyro_frames,
                            bare=exc.bare)
            exc_type = exc.value.cls \
                if isinstance(exc.value, PyInstance) \
                else type(exc.value)
            if not self.truthy(run_exit(exc_type, exc.value)):
                raise
            _mark_context_noted(exc.value, False)
            _mark_tb_caught(exc.value)
            return None
        except Exception as exc:
            self._note_raised(exc)
            self._tb_arrive(exc, getattr(exc, "pyro_frames", None))
            if not self.truthy(run_exit(type(exc), exc)):
                raise
            _mark_context_noted(exc, False)
            _mark_tb_caught(exc)
            return None
        run_exit(None, None)
        return result

    def await_value(self, awaitable, node):
        """Suspend the current async body until awaitable completes.

        Parks this thread on an _AwaitRequest marker; the send()
        caller drives the awaited object and sends the result back,
        or throws its exception in here.
        """
        yield_fn = getattr(self._tls, "yield_fn", None)
        if yield_fn is None or not getattr(self._tls, "in_async", False):
            self.error("SyntaxError: 'await' outside async function",
                       node)
        return yield_fn(_AwaitRequest(awaitable))

    def exec_async_for(self, node, env):
        iterable = self.evaluate(node.iter, env)
        aiter = self.get_attr(iterable, "__aiter__", node)
        iterator = self.call_value(aiter, [], {}, node)
        broke = False
        while True:
            frames = self._frames()
            if frames:
                frames[-1].line = node.line
            anext_method = self.get_attr(iterator, "__anext__", node)
            awaitable = self.call_value(anext_method, [], {}, node)
            try:
                item = self.await_value(awaitable, node)
            except _Raise as exc:
                if self.exception_matches(exc.value, StopAsyncIteration):
                    break
                raise
            self.assign(node.target, item, env)
            try:
                self.exec_body(node.body, env)
            except _Break:
                broke = True
                break
            except _Continue:
                continue
        if not broke:
            self.exec_body(node.orelse, env)
        return None

    # -- functions --------------------------------------------------------------
    def _make_type_params(self, node, env):
        """PEP 695 type parameters for a def/class/type statement.

        Returns (type_params tuple, scope Env).  The scope holds
        the parameters themselves, so annotations, bases, the
        class/function body and a lazy bound/value all read them
        by name, while defaults and decorators (evaluated by the
        caller in env) cannot, exactly like CPython.  With no type
        parameters the scope is env itself.
        """
        declared = getattr(node, "type_params", None) or []
        if not declared:
            return (), env
        type_env = Env(env)
        type_env.qualname_prefix = env.qualname_prefix
        params = []
        for kind, name, bound in declared:
            if kind == "typevartuple":
                param = TypeVarTuple(name)
            elif kind == "paramspec":
                param = ParamSpec(name)
            else:
                param = TypeVar(name, bound, self, type_env)
            params.append(param)
            type_env.vars[name] = param
        return tuple(params), type_env

    def _evaluate_annotation(self, node, env):
        if env.root().future_annotations:
            return _annotation_source(node)
        # *Ts in an annotation means typing.Unpack[Ts].
        if node.kind == "starred":
            return _host_typing.Unpack[
                self.evaluate(node.value, env)]
        return self.evaluate(node, env)

    def _function_annotations(self, node, env):
        """__annotations__ for a def: parameter annotations in
        parameter order, then the return annotation, evaluated
        in env (the type-parameter scope for a generic def)."""
        declared = node.params.get("annotations", {})
        if not declared and \
                getattr(node, "return_annotation", None) is None:
            return {}
        annotations = {}
        ordered = list(node.params["posonly"]) + \
            list(node.params["args"])
        if node.params["vararg"]:
            ordered.append(node.params["vararg"])
        ordered += list(node.params["kwonly"])
        if node.params["kwarg"]:
            ordered.append(node.params["kwarg"])
        for param in ordered:
            if param in declared:
                annotations[param] = self._evaluate_annotation(
                    declared[param], env)
        if getattr(node, "return_annotation", None) is not None:
            annotations["return"] = self._evaluate_annotation(
                node.return_annotation, env)
        return annotations

    def make_function(self, node, env, name, defaults=None,
                      kwdefaults=None):
        # CPython evaluates the defaults first (in the enclosing
        # scope), then the annotations (in the type-parameter
        # scope).  The VM passes defaults it already evaluated.
        if defaults is None:
            defaults = {}
            for param, default_node in \
                    node.params["defaults"].items():
                defaults[param] = self.evaluate(default_node, env)
        if kwdefaults is None:
            kwdefaults = {}
            for param, default_node in \
                    node.params["kwdefaults"].items():
                kwdefaults[param] = self.evaluate(default_node, env)
        type_params, type_env = self._make_type_params(node, env)
        annotations = self._function_annotations(node, type_env)
        func = PyFunction(self, name, node.params, node.body,
                          type_env, defaults, kwdefaults)
        func.qualname = env.qualname_prefix + name
        func.is_async = bool(getattr(node, "is_async", False))
        func.filename = getattr(self, "filename", None) or "<pyroboros>"
        func.line = node.line
        func.annotations = annotations
        func.type_params = type_params
        func.doc = _docstring_of(node.body)
        func.module_name = env.root().vars.get("__name__", "__main__")
        local_names, global_names, nonlocal_names = _analyze_scope(
            node.body, node.params)
        func.local_names = local_names
        func.global_names = global_names
        func.nonlocal_names = nonlocal_names
        func.free_names = _free_names(node)
        return func

    # -- bytecode VM ----------------------------------------------------------
    def _next_or_done(self, iterator):
        try:
            return next(iterator)
        except StopIteration:
            return _ITER_DONE

    def _unpack_values(self, value, count, starred_index):
        items = list(self.iterate(value, None))
        if starred_index < 0:
            if len(items) != count:
                self.error("ValueError: %s values to unpack (expected "
                           "%d, got %d)"
                           % ("too many" if len(items) > count
                              else "not enough", count, len(items)),
                           None)
            return items
        before = starred_index
        after = count - starred_index - 1
        if len(items) < before + after:
            self.error("ValueError: not enough values to unpack", None)
        return items[:before] + [items[before:len(items) - after]] + \
            items[len(items) - after:]

    def _vm_env_for(self, func):
        # The VM keeps locals in slots, so this Env is read-only
        # during a call (LOAD_NAME walks it to the closure chain)
        # and can be shared across recursive calls.  A zero-argument
        # super is passed separately instead of stored here.
        env = func._vm_env
        if env is None:
            env = Env(func.closure)
            env.local_names = func.local_names
            env.global_names = set(func.global_names)
            env.nonlocal_names = set(func.nonlocal_names)
            env.qualname_prefix = func.qualname + ".<locals>."
            func._vm_env = env
        return env

    def _vm_locals_provider(self, code, slots, holder, func,
                            record):
        """Snapshot callable for a VM frame's f_locals: named
        slots (captured locals from the cell Env), free
        variables, and inlined comprehension targets whose pc
        range contains the frame's current pc.  holder["env"]
        is swapped for the real cell Env when execution starts,
        so a not-yet-started generator/coroutine frame already
        answers f_locals from its bound arguments."""
        record_ref = weakref.ref(record) \
            if record is not None else None

        def snapshot():
            env = holder["env"]
            snapshot = {}
            for name, slot in code.scope_slots.items():
                if name in env.global_names or \
                        name in env.nonlocal_names:
                    continue
                if name in code.cell_names:
                    # Captured locals live in the cell Env; the
                    # slot still holds the stale entry value.
                    if name in env.vars:
                        snapshot[name] = env.vars[name]
                elif slots[slot] is not _UNBOUND:
                    snapshot[name] = slots[slot]
            free_names = func.free_names if func is not None \
                else code.scope_free
            for name, value in self._free_var_values(
                    free_names, env, func).items():
                snapshot.setdefault(name, value)
            live_record = record_ref() \
                if record_ref is not None else None
            pc = live_record.pc if live_record is not None else -1
            for start, end, targets in code.comp_ranges:
                if start <= pc < end:
                    for name, slot in targets:
                        if slots[slot] is not _UNBOUND:
                            snapshot[name] = slots[slot]
                        else:
                            snapshot.pop(name, None)
            return snapshot

        return snapshot

    def _vm_parked_record(self, func, code, slots):
        """The frame record for a lazy VM body (generator,
        coroutine, async generator), created at call time so
        gi_frame/cr_frame/ag_frame work before it starts, with
        f_back None like CPython."""
        holder = {"env": None}
        env = Env(func.closure)
        env.local_names = func.local_names
        env.global_names = set(func.global_names)
        env.nonlocal_names = set(func.nonlocal_names)
        holder["env"] = env
        record = self._function_record(
            func, func.closure.root().vars, None, parked=True)
        provider = self._vm_locals_provider(
            code, slots, holder, func, record)
        record.locals_provider = provider

        def clear_locals(_slots=slots, _holder=holder):
            for index in range(len(_slots)):
                _slots[index] = _UNBOUND
            _holder["env"].vars.clear()

        record.clear_callback = clear_locals
        return record, holder, provider

    def _make_vm_generator(self, func, code, slots, super_func):
        """A lazy generator whose body is bytecode.  Arguments
        are already bound into slots by the caller, so binding
        errors raised at call time like CPython; the body runs
        on the generator thread, parked at each YIELD."""
        record, holder, provider = self._vm_parked_record(
            func, code, slots)

        def executor(yield_fn, _func=func, _code=code,
                     _slots=slots, _super=super_func,
                     _record=record, _holder=holder,
                     _provider=provider):
            return self._execute_vm(_func, _code, _slots, _super,
                                    yield_fn, _record, _holder,
                                    _provider)

        gen = _ThreadGenerator(executor)
        gen.interp = self
        _attach_frame_record(gen, record)
        return gen

    def _make_vm_async(self, func, code, slots, super_func):
        """A coroutine (or async generator) whose body is
        bytecode.  Arguments are already bound into slots by
        the caller, so binding errors raised at call time like
        CPython; the body runs on the _AsyncDriver thread,
        parked at each AWAIT (and each YIELD, for an async
        generator), exactly like a tree-walker async body."""
        record, holder, provider = self._vm_parked_record(
            func, code, slots)

        def executor(yield_fn, _func=func, _code=code,
                     _slots=slots, _super=super_func,
                     _record=record, _holder=holder,
                     _provider=provider):
            return self._execute_vm(_func, _code, _slots, _super,
                                    yield_fn, _record, _holder,
                                    _provider)

        if func.is_generator:
            result = PyroAsyncGenerator(self, func.name, executor)
        else:
            result = PyroCoroutine(self, func.name, executor)
        _attach_frame_record(result, record)
        return result

    def _execute_vm(self, func, code, slots, super_func,
                    yield_fn=None, record=None, holder=None,
                    provider=None):
        outer_async = getattr(self._tls, "in_async", False)
        outer_yield = getattr(self._tls, "yield_fn", None)
        # Only an async body may await; a plain function called
        # from inside one is not itself async, like CPython.
        self._tls.in_async = func.is_async
        # A plain function called from a generator body must not
        # inherit its yield point; a generator body gets its own.
        self._tls.yield_fn = yield_fn
        if record is None:
            # A plain function: its frame's caller is whoever is
            # running now.  A lazy body arrives with its record
            # already made (f_back None, like CPython).
            record = self._function_record(
                func, func.closure.root().vars, None)
            holder = {"env": None}
        frame = record
        self._push_record(record)
        if code.cell_names or code.makes_functions:
            # Captured locals live in this Env, shared with every
            # nested function this activation creates, so it must
            # be fresh per call (recursion included) -- the cached
            # read-only Env is only for plain slot functions.
            env = Env(func.closure)
            env.local_names = func.local_names
            env.global_names = set(func.global_names)
            env.nonlocal_names = set(func.nonlocal_names)
            env.qualname_prefix = func.qualname + ".<locals>."
            for name in code.cell_names:
                value = slots[code.slot_of[name]]
                if value is not _UNBOUND:
                    env.vars[name] = value
        else:
            env = self._vm_env_for(func)
        holder["env"] = env
        if provider is None:
            provider = self._vm_locals_provider(
                code, slots, holder, func, record)
            record.locals_provider = provider

            def clear_locals(_slots=slots, _holder=holder):
                for index in range(len(_slots)):
                    _slots[index] = _UNBOUND
                _holder["env"].vars.clear()

            record.clear_callback = clear_locals
        record.globals_dict = env.root().vars
        try:
            return self._run_code(code, slots, env,
                                  super_func, frame, yield_fn,
                                  func=func, provider=provider)
        except BaseException as exc:
            # Leaving the function: if nothing inside chained
            # it, the caller's handled exception is its context.
            self._note_raised(exc)
            if isinstance(exc, (_Raise, PyroborosError)) and \
                    getattr(exc, "pyro_frames", None) is None:
                exc.pyro_frames = self._snapshot_frames()
            raise
        finally:
            self._pop_record(record)
            self._tls.in_async = outer_async
            self._tls.yield_fn = outer_yield

    def _run_code(self, code, slots, env, super_func, frame,
                  yield_fn=None, func=None, provider=None):
        stack = []
        handlers = []
        pc = 0
        if provider is None:
            provider = self._vm_locals_provider(
                code, slots, {"env": env}, func, frame)
            frame.locals_provider = provider
        self._push_scope(env.root().vars, provider)
        try:
            while True:
                try:
                    return self._vm_dispatch(
                        code, slots, env, super_func, frame, stack,
                        handlers, pc, yield_fn)
                except BaseException as exc:
                    # Unwind to the innermost handler/finally/with
                    # entry (or re-raise out of the function if
                    # there is none).
                    pc = self._vm_unwind(exc, handlers, stack, slots,
                                         env, frame, yield_fn)
        finally:
            self._pop_scope()

    def _delete_handler_binding(self, binding, slots, env):
        """Delete an except-handler name from the namespace it was
        bound in; tolerant if the body already deleted it."""
        slot, scope, name = binding
        if scope == "local":
            slots[slot] = _UNBOUND
        elif scope == "cell":
            env.vars.pop(name, None)
        elif scope == "global":
            env.root().vars.pop(name, None)
        elif scope == "nonlocal":
            outer = self._nonlocal_env(env, name)
            if outer is not None:
                outer.vars.pop(name, None)

    def _vm_unwind(self, exc, handlers, stack, slots, env, frame,
                   yield_fn=None):
        """Route an exception through the VM handler stack.

        Returns the pc to resume at (handler dispatch, finally body,
        or just after a suppressing with).  Raises the exception
        (or a replacement raised by __exit__) when no entry in this
        function handles it.  Mirrors the tree-walker's exec_try /
        exec_with: except clauses match _Raise values and host
        exceptions, never PyroborosError or control flow; finally
        bodies run for everything; __exit__ sees the exception and
        may suppress it.
        """
        if isinstance(exc, (_Raise, PyroborosError)) and \
                getattr(exc, "pyro_frames", None) is None:
            exc.pyro_frames = self._snapshot_frames()
        while handlers:
            entry = handlers.pop()
            kind = entry[0]
            if kind == "handler":
                # Raised inside the handler (or while matching
                # it): it chains from the handled exception.
                self._note_raised(exc, entry[2])
                self.exception_stack.pop()
                self._delete_handler_binding(entry[1], slots, env)
                continue
            if kind == "star":
                # except* dispatch.  Unarmed (evaluating or
                # validating the handler type): propagate like a
                # plain handler.  Armed (inside the handler
                # body): collect the exception and resume at the
                # next handler, like handle_exception_star -- a
                # bare raise of the matched subgroup merges it
                # back instead, and control flow / PyroborosError
                # still propagate (the parser already forbids
                # break/continue/return in an except* block).
                _kind, binding, handled, state_slot, resume, \
                    depth = entry
                if resume is None:
                    self._note_raised(exc, handled)
                    self.exception_stack.pop()
                    self._delete_handler_binding(binding, slots,
                                                 env)
                    continue
                if isinstance(exc, (_Return, _Break, _Continue,
                                    PyroborosError)):
                    self.exception_stack.pop()
                    self._delete_handler_binding(binding, slots,
                                                 env)
                    continue
                bare = isinstance(exc, _Raise) and exc.bare and \
                    exc.value is handled
                if not bare:
                    self._note_raised(exc, handled)
                self.exception_stack.pop()
                self._delete_handler_binding(binding, slots, env)
                state = slots[state_slot]
                if not bare:
                    self._record_star_handled(state, handled)
                    collected = exc.value \
                        if isinstance(exc, _Raise) else exc
                    self._tb_arrive(
                        collected,
                        getattr(exc, "pyro_frames", None))
                    state["new"].append(collected)
                state["matched"] = None
                del stack[depth:]
                return resume
            if kind == "exc_stack":
                if entry[1]:
                    # Raised in the finally body: it chains
                    # from the exception propagating through it.
                    self._note_raised(exc, entry[2])
                    self.exception_stack.pop()
                else:
                    self._note_raised(exc)
                continue
            if isinstance(exc, _Raise):
                value = exc.value
                matchable = True
                with_exit = True
            elif isinstance(exc, (PyroborosError, _Return, _Break,
                                  _Continue)):
                value = exc
                matchable = False
                with_exit = True
            elif isinstance(exc, Exception):
                value = exc
                matchable = True
                with_exit = True
            else:  # KeyboardInterrupt, SystemExit, ...
                value = exc
                matchable = False
                with_exit = False
            if kind == "except":
                if not matchable:
                    continue
                # Arriving at a try: chain from the enclosing
                # handled exception if nothing inside did.
                self._note_raised(exc)
                self._tb_arrive(
                    value, getattr(exc, "pyro_frames", None),
                    bare=isinstance(exc, _Raise) and exc.bare)
                del stack[entry[2]:]
                stack.append(exc)
                stack.append(value)
                return entry[1]
            if kind == "finally":
                self._note_raised(exc)
                self._tb_arrive(
                    value, getattr(exc, "pyro_frames", None),
                    bare=isinstance(exc, _Raise) and exc.bare)
                del stack[entry[2]:]
                slots[entry[3]] = exc
                # A bare raise in the finally body re-raises the
                # pending exception, like CPython.
                if matchable:
                    self.exception_stack.append(value)
                handlers.append(("exc_stack", matchable,
                                 value if matchable else None))
                return entry[1]
            if kind == "with":
                if not with_exit:
                    continue
                del stack[entry[3]:]
                frame.line = entry[4]
                self._note_raised(exc)
                self._tb_arrive(
                    value, getattr(exc, "pyro_frames", None),
                    bare=isinstance(exc, _Raise) and exc.bare)
                pushed = not isinstance(
                    exc, (_Return, _Break, _Continue))
                if pushed:
                    self.exception_stack.append(value)
                try:
                    if isinstance(exc, (_Return, _Break, _Continue)):
                        result = self.call_value(
                            slots[entry[1]],
                            [None, None, None], {}, None)
                        if entry[5]:
                            yield_fn(_AwaitRequest(result))
                    else:
                        exc_type = value.cls \
                            if isinstance(value, PyInstance) \
                            else type(value)
                        result = self.call_value(
                            slots[entry[1]],
                            [exc_type, value,
                             _get_traceback(value)], {}, None)
                        if entry[5]:
                            result = yield_fn(
                                _AwaitRequest(result))
                        if self.truthy(result):
                            _mark_context_noted(value, False)
                            _mark_tb_caught(value)
                            return entry[2]
                except BaseException as new_exc:
                    self._note_raised(new_exc)
                    exc = new_exc
                    if isinstance(exc, (_Raise, PyroborosError)) and \
                            getattr(exc, "pyro_frames", None) is None:
                        exc.pyro_frames = self._snapshot_frames()
                finally:
                    if pushed:
                        self.exception_stack.pop()
                continue
        raise exc

    def _vm_dispatch(self, code, slots, env, super_func, frame,
                     stack, handlers, pc, yield_fn=None):
        instrs = code.instrs
        push = stack.append
        pop = stack.pop
        last_line = -1
        # Only bodies with an inlined comprehension pay for pc
        # tracking (it decides which comprehension targets are
        # in the frame's locals right now).
        track_pc = bool(code.comp_ranges)
        while True:
            # Branch temporaries must not retain the last
            # operand values while this body is parked at a
            # yield/await (or simply running on): CPython's
            # frame stack drops them, and __del__/async-gen
            # finalizers depend on that timing.
            op, arg, line = instrs[pc]
            if op >= _OP_YIELD:
                # Parking (yield/await/async-for): drop every
                # branch temporary.  The hot branches below
                # clear their own temporaries after use.
                value = left = right = obj = key = func = None
                call_args = kwargs = item = iterator = None
                awaitable = items = result = method = None
                subject = pending = None
                cause = module = bases = keywords = defaults = None
                kwdefaults = parts = pieces = outer = inner = None
                bound = snapshot = parent = comp_env = None
                gen_env = closure = iterable = aiter = None
                anext_method = None
            pc += 1
            if track_pc:
                frame.pc = pc
            if line != last_line:
                last_line = line
                frame.line = line
            if op == _OP_LOAD_FAST:
                if slots[arg] is _UNBOUND:
                    self.error("UnboundLocalError: cannot access local "
                               "variable %r where it is not associated "
                               "with a value" % code.slot_names[arg],
                               None)
                push(slots[arg])
            elif op == _OP_LOAD_CONST:
                push(arg)
            elif op == _OP_BINARY:
                right = pop()
                left = pop()
                if type(left) is int and type(right) is int and \
                        arg in ("+", "-", "*", "//", "%", "&", "|", "^"):
                    if arg == "+":
                        push(left + right)
                    elif arg == "-":
                        push(left - right)
                    elif arg == "*":
                        push(left * right)
                    elif arg == "//":
                        if right == 0:
                            raise _Raise(ZeroDivisionError(
                                "integer division or modulo by zero"))
                        push(left // right)
                    elif arg == "%":
                        if right == 0:
                            raise _Raise(ZeroDivisionError(
                                "integer modulo by zero"))
                        push(left % right)
                    elif arg == "&":
                        push(left & right)
                    elif arg == "|":
                        push(left | right)
                    else:
                        push(left ^ right)
                else:
                    push(self.binary(arg, left, right, None))
                left = right = None
            elif op == _OP_COMPARE:
                right = pop()
                left = pop()
                if type(left) is int and type(right) is int and \
                        arg in ("==", "!=", "<", "<=", ">", ">="):
                    if arg == "==":
                        push(left == right)
                    elif arg == "!=":
                        push(left != right)
                    elif arg == "<":
                        push(left < right)
                    elif arg == "<=":
                        push(left <= right)
                    elif arg == ">":
                        push(left > right)
                    else:
                        push(left >= right)
                else:
                    push(self.compare(arg, left, right, None))
                left = right = None
            elif op == _OP_CALL:
                argc, kw_names = arg
                total = argc + len(kw_names)
                if total:
                    call_args = stack[len(stack) - total:]
                    stack[len(stack) - total:] = []
                else:
                    call_args = []
                func = pop()
                if kw_names:
                    kwargs = dict(zip(kw_names, call_args[argc:]))
                    call_args = call_args[:argc]
                else:
                    kwargs = {}
                if type(func) is PyFunction:
                    push(self.call_function(func, call_args,
                                                    kwargs, None))
                else:
                    push(self.call_value(func, call_args,
                                                 kwargs, None))
                func = call_args = kwargs = None
            elif op == _OP_POP_JUMP_IF_FALSE:
                value = pop()
                if type(value) is PyInstance:
                    value = self.truthy(value)
                if not value:
                    pc = arg
                value = None
            elif op == _OP_JUMP:
                pc = arg
            elif op == _OP_STORE_FAST:
                slots[arg] = pop()
            elif op == _OP_LOAD_NAME:
                if arg == "super" and super_func is not None:
                    push(super_func)
                else:
                    push(self.lookup_name(arg, env, None))
            elif op == _OP_LOAD_CELL:
                if arg not in env.vars:
                    self.error("UnboundLocalError: cannot access local "
                               "variable %r where it is not associated "
                               "with a value" % arg, None)
                push(env.vars[arg])
            elif op == _OP_STORE_CELL:
                env.vars[arg] = pop()
            elif op == _OP_DEL_CELL:
                if arg not in env.vars:
                    self.error("UnboundLocalError: cannot access local "
                               "variable %r where it is not associated "
                               "with a value" % arg, None)
                del env.vars[arg]
            elif op == _OP_MAKE_COMP_ENV:
                parent_slot, target_names = arg
                parent = slots[parent_slot] \
                    if parent_slot >= 0 else env
                comp_env = Env(parent)
                comp_env.is_comprehension = True
                comp_env.local_names = set(target_names)
                comp_env.qualname_prefix = parent.qualname_prefix
                push(comp_env)
            elif op == _OP_STORE_COMP_CELL:
                env_slot, name = arg
                slots[env_slot].vars[name] = pop()
            elif op == _OP_MAKE_GENEXP:
                gen_code, closure_slot, targets, global_names, \
                    gen_is_async = arg
                iterator = pop()
                # Close over the enclosing comprehension Env when
                # the genexp captures a target, else the cell
                # Env, so enclosing locals are read late.
                closure = slots[closure_slot] \
                    if closure_slot >= 0 else env
                gen_env = Env(closure)
                gen_env.is_comprehension = True
                gen_env.local_names = set(targets)
                gen_env.global_names = set(global_names)
                gen_env.qualname_prefix = \
                    closure.qualname_prefix + "<genexpr>."
                filename = frame.filename
                gen_line = line
                gen_slots = [_UNBOUND] * gen_code.nlocals
                gen_slots[0] = iterator
                # The frame exists from creation, like CPython:
                # gi_frame.f_locals is {".0": iterator} before
                # the first item is pulled.
                record = self._make_record(
                    filename, gen_line, "<genexpr>",
                    _FunctionCode(
                        name="<genexpr>",
                        qualname=closure.qualname_prefix
                        + "<genexpr>",
                        filename=filename,
                        firstlineno=gen_line,
                        varnames=(".0",) + tuple(targets),
                        flags=0x23 | (0x200 if gen_is_async
                                      else 0),
                        freevars=gen_code.scope_free,
                        argcount=1),
                    gen_env.root().vars, None, parked=True)
                provider = self._vm_locals_provider(
                    gen_code, gen_slots, {"env": gen_env}, None,
                    record)
                record.locals_provider = provider

                def clear_locals(_slots=gen_slots):
                    for index in range(len(_slots)):
                        _slots[index] = _UNBOUND

                record.clear_callback = clear_locals

                def executor(yield_fn, _code=gen_code,
                             _slots=gen_slots, _env=gen_env,
                             _is_async=gen_is_async,
                             _record=record, _provider=provider):
                    # Runs on the generator thread, parked at
                    # each YIELD (and each AWAIT, for an async
                    # genexp), like a tree-walker genexp.
                    self._tls.yield_fn = yield_fn
                    self._tls.in_async = _is_async
                    self._push_record(_record)
                    try:
                        return self._run_code(
                            _code, _slots, _env, None,
                            _record, yield_fn,
                            provider=_provider)
                    except BaseException as exc:
                        self._note_raised(exc)
                        if isinstance(exc, (_Raise,
                                            PyroborosError)) and \
                                getattr(exc, "pyro_frames",
                                        None) is None:
                            exc.pyro_frames = \
                                self._snapshot_frames()
                        raise
                    finally:
                        self._pop_record(_record)

                if gen_is_async:
                    agen = PyroAsyncGenerator(self, "<genexpr>",
                                              executor)
                    _attach_frame_record(agen, record)
                    push(agen)
                else:
                    gen = _ThreadGenerator(executor)
                    gen.interp = self
                    _attach_frame_record(gen, record)
                    push(gen)
            elif op == _OP_YIELD:
                # Park this thread until the consumer sends,
                # throws or closes; a throw raises here, at the
                # yield point, like CPython.
                if yield_fn is None:
                    self.error("SyntaxError: 'yield' outside "
                               "function", None)
                push(yield_fn(pop()))
            elif op == _OP_YIELD_FROM:
                if yield_fn is None:
                    self.error("SyntaxError: 'yield' outside "
                               "function", None)
                push(self.yield_from(pop(), yield_fn))
            elif op == _OP_AWAIT:
                # Park this thread on an _AwaitRequest, exactly
                # like the tree-walker's await_value: whoever
                # drives this body (usually asyncio) runs the
                # awaited object and sends the result back, or
                # throws its exception in here.
                if yield_fn is None:
                    self.error("SyntaxError: 'await' outside "
                               "async function", None)
                push(yield_fn(_AwaitRequest(pop())))
            elif op == _OP_GET_AITER:
                iterable = pop()
                aiter = self.get_attr(iterable, "__aiter__", None)
                push(self.call_value(aiter, [], {}, None))
                # Host locals of this frame must not keep the
                # iterable alive past the loop (finalizers).
                iterable = aiter = None
            elif op == _OP_ASYNC_FOR_ITER:
                # The async iterator stays on the stack, like a
                # for loop's iterator; each step calls
                # __anext__ and awaits it, and
                # StopAsyncIteration ends the loop.
                iterator = stack[-1]
                anext_method = self.get_attr(iterator, "__anext__",
                                             None)
                awaitable = self.call_value(anext_method, [], {},
                                            None)
                iterator = anext_method = None
                if yield_fn is None:
                    self.error("SyntaxError: 'async for' outside "
                               "async function", None)
                try:
                    item = yield_fn(_AwaitRequest(awaitable))
                except _Raise as exc:
                    awaitable = None
                    if self.exception_matches(
                            exc.value, StopAsyncIteration):
                        pop()
                        pc = arg
                    else:
                        raise
                else:
                    awaitable = None
                    push(item)
                    item = None
            elif op == _OP_MAKE_FUNCTION:
                node, default_names, kwdefault_names, \
                    closure_slot = arg
                kwdefaults = {}
                for name in reversed(kwdefault_names):
                    kwdefaults[name] = pop()
                defaults = {}
                for name in reversed(default_names):
                    defaults[name] = pop()
                # A lambda inside a comprehension closes over the
                # comprehension Env (its targets are cells there);
                # everything else closes over the cell Env.
                closure = slots[closure_slot] \
                    if closure_slot >= 0 else env
                # Defaults were evaluated as bytecode above, in
                # CPython's order; make_function evaluates the
                # annotations (in the type-parameter scope for a
                # generic def) and builds the function over the
                # closure, exactly like the tree-walker.
                func = self.make_function(
                    node, closure,
                    node.name if node.kind == "def" else "<lambda>",
                    defaults, kwdefaults)
                func.filename = frame.filename
                push(func)
            elif op == _OP_MAKE_CLASS:
                node, nbases, keyword_names = arg
                keywords = {}
                for name in reversed(keyword_names):
                    keywords[name] = pop()
                # Rebuild in source order (dict order is visible
                # to __prepare__/__init_subclass__).
                keywords = {name: keywords[name]
                            for name in keyword_names}
                if nbases:
                    bases = stack[len(stack) - nbases:]
                    stack[len(stack) - nbases:] = []
                else:
                    bases = []
                push(self.build_class(node, list(bases), keywords,
                                      env))
            elif op == _OP_RETURN:
                return pop()
            elif op == _OP_AUGMENTED:
                right = pop()
                left = pop()
                if type(left) is int and type(right) is int and \
                        arg in ("+", "-", "*"):
                    if arg == "+":
                        push(left + right)
                    elif arg == "-":
                        push(left - right)
                    else:
                        push(left * right)
                else:
                    push(self.augmented(arg, left, right, None))
                left = right = None
            elif op == _OP_FOR_ITER:
                item = self._next_or_done(stack[-1])
                if item is _ITER_DONE:
                    pop()
                    pc = arg
                else:
                    push(item)
                item = None
            elif op == _OP_POP:
                pop()
            elif op == _OP_POP_JUMP_IF_TRUE:
                value = pop()
                if type(value) is PyInstance:
                    value = self.truthy(value)
                if value:
                    pc = arg
                value = None
            elif op == _OP_JUMP_IF_FALSE_OR_POP:
                value = stack[-1]
                if type(value) is PyInstance:
                    value = self.truthy(value)
                if not value:
                    pc = arg
                else:
                    pop()
                value = None
            elif op == _OP_JUMP_IF_TRUE_OR_POP:
                value = stack[-1]
                if type(value) is PyInstance:
                    value = self.truthy(value)
                if value:
                    pc = arg
                else:
                    pop()
                value = None
            elif op == _OP_CHAIN_JUMP_IF_FALSE:
                value = stack[-1]
                if type(value) is PyInstance:
                    value = self.truthy(value)
                if not value:
                    result = pop()
                    pop()  # the saved comparator
                    push(result)
                    pc = arg
                else:
                    pop()
                value = result = None
            elif op == _OP_UNARY:
                value = pop()
                if arg == "not":
                    push(not self.truthy(value))
                elif type(value) is int and arg == "-":
                    push(-value)
                elif type(value) is int and arg == "~":
                    push(~value)
                elif type(value) is int and arg == "+":
                    push(value)
                else:
                    push(self.unary(arg, value, None))
                value = None
            elif op == _OP_DUP:
                push(stack[-1])
            elif op == _OP_ROT_TWO:
                stack[-2], stack[-1] = stack[-1], stack[-2]
            elif op == _OP_ROT_THREE:
                # [a, b, c] -> [c, a, b]
                stack[-3], stack[-2], stack[-1] = \
                    stack[-1], stack[-3], stack[-2]
            elif op == _OP_BUILD_LIST:
                if arg:
                    items = stack[len(stack) - arg:]
                    stack[len(stack) - arg:] = []
                    push(list(items))
                else:
                    push([])
            elif op == _OP_BUILD_TUPLE:
                if arg:
                    items = stack[len(stack) - arg:]
                    stack[len(stack) - arg:] = []
                    push(tuple(items))
                else:
                    push(())
            elif op == _OP_BUILD_SET:
                if arg:
                    items = stack[len(stack) - arg:]
                    stack[len(stack) - arg:] = []
                    push(set(items))
                else:
                    push(set())
            elif op == _OP_BUILD_DICT:
                result = {}
                if arg:
                    items = stack[len(stack) - 2 * arg:]
                    stack[len(stack) - 2 * arg:] = []
                    index = 0
                    while index < len(items):
                        result[items[index]] = items[index + 1]
                        index += 2
                push(result)
            elif op == _OP_BUILD_SLICE:
                step = pop()
                upper = pop()
                lower = pop()
                push(slice(lower, upper, step))
            elif op == _OP_LOAD_ATTR:
                push(self.get_attr(pop(), arg, None))
            elif op == _OP_STORE_ATTR:
                value = pop()
                obj = pop()
                self.set_attr(obj, arg, value, None)
            elif op == _OP_BINARY_SUBSCR:
                key = pop()
                obj = pop()
                push(self.get_item(obj, key, None))
            elif op == _OP_STORE_SUBSCR:
                # Compiler emits value, obj, key then ROT_THREE, so
                # the stack top is obj, then value, then key.
                obj = pop()
                value = pop()
                key = pop()
                self.set_item(obj, key, value, None)
            elif op == _OP_GET_ITER:
                stack[-1] = self.iterate(stack[-1], None)
            elif op == _OP_UNPACK:
                count, starred_index = arg
                items = self._unpack_values(pop(), count,
                                            starred_index)
                index = len(items) - 1
                while index >= 0:
                    push(items[index])
                    index -= 1
            elif op == _OP_BUILD_STRING:
                if arg:
                    parts = stack[len(stack) - arg:]
                    stack[len(stack) - arg:] = []
                else:
                    parts = []
                pieces = []
                for part in parts:
                    pieces.append(self.to_str(part))
                push("".join(pieces))
            elif op == _OP_FORMAT_VALUE:
                spec = pop()
                value = pop()
                if arg == "r":
                    value = self.to_repr(value)
                elif arg == "a":
                    value = ascii(self.to_repr(value))
                elif arg == "s":
                    value = self.to_str(value)
                if spec:
                    push(self.format_value(value, spec))
                else:
                    push(self.to_str(value))
            elif op == _OP_RAISE_VALUE:
                value = self._instantiate_exception(pop(), None)
                self._note_context(value, force=True)
                raise _Raise(value)
            elif op == _OP_RAISE_RERAISE:
                if not self.exception_stack:
                    self.error("RuntimeError: No active exception to "
                               "re-raise", None)
                value = self.exception_stack[-1]
                self._note_context(value, force=True)
                wrapper = _Raise(value)
                wrapper.bare = True
                raise wrapper
            elif op == _OP_RAISE_ASSERT:
                value = AssertionError(pop())
                self._note_context(value, force=True)
                raise _Raise(value)
            elif op == _OP_CALL_EX:
                kwargs = pop()
                call_args = pop()
                func = pop()
                if type(func) is PyFunction:
                    push(self.call_function(func, call_args,
                                                    kwargs, None))
                else:
                    push(self.call_value(func, call_args,
                                                 kwargs, None))
            elif op == _OP_LIST_APPEND:
                stack[-2].append(pop())
            elif op == _OP_LIST_EXTEND:
                stack[-2].extend(self.iterate(pop(), None))
            elif op == _OP_SET_ADD:
                stack[-2].add(pop())
            elif op == _OP_SET_UPDATE:
                stack[-2].update(self.iterate(pop(), None))
            elif op == _OP_DICT_SET:
                value = pop()
                key = pop()
                stack[-1][key] = value
            elif op == _OP_DICT_UPDATE:
                self._dict_update(stack[-2], pop(), None)
            elif op == _OP_LIST_TO_TUPLE:
                stack[-1] = tuple(stack[-1])
            elif op == _OP_DUP_TWO:
                push(stack[-2])
                push(stack[-2])
            elif op == _OP_SETUP_EXCEPT:
                handlers.append(("except", arg, len(stack)))
            elif op == _OP_SETUP_FINALLY:
                slots[arg[1]] = None
                handlers.append(("finally", arg[0], len(stack),
                                 arg[1]))
            elif op == _OP_SETUP_WITH:
                handlers.append(("with", arg[0], arg[1], len(stack),
                                 line, arg[2]))
            elif op == _OP_POP_HANDLER:
                handlers.pop()
            elif op == _OP_MATCH_EXC:
                push(self.exception_matches(slots[arg], pop()))
            elif op == _OP_RERAISE_SLOT:
                raise slots[arg]
            elif op == _OP_PUSH_EXC:
                self.exception_stack.append(slots[arg[0]])
                handlers.append(("handler", arg[1], slots[arg[0]]))
            elif op == _OP_SET_HANDLER_BINDING:
                entry = handlers[-1]
                handlers[-1] = (entry[0], arg, entry[2]) + entry[3:]
                _mark_context_noted(entry[2], False)
                _mark_tb_caught(entry[2])
            elif op == _OP_EXC_STAR_BEGIN:
                # Unwind pushed the original wrapper, then its
                # value.  A non-group exception is wrapped in a
                # group with an empty message first, like
                # handle_exception_star.
                value = pop()
                orig = pop()
                was_group = _is_group_value(value)
                working = value if was_group else \
                    self._make_group("", [value])
                _mark_context_noted(value, False)
                slots[arg] = {
                    "orig": orig, "original": value,
                    "was_group": was_group, "working": working,
                    "remaining": working, "handled": {},
                    "new": [], "last_matched": None,
                    "matched": None,
                }
            elif op == _OP_EXC_STAR_PUSH:
                # While the handler type is evaluated the handled
                # exception is the previous matched subgroup, or
                # the original, like CPython.
                state = slots[arg]
                handled = state["last_matched"]
                if handled is None:
                    handled = state["original"]
                self.exception_stack.append(handled)
                handlers.append(("star", (-1, None, None),
                                 handled, arg, None, len(stack)))
            elif op == _OP_EXC_STAR_SPLIT:
                state = slots[arg[0]]
                exc_type = pop()
                self._validate_except_star_type(
                    exc_type, state["original"])
                if state["remaining"] is None:
                    push(False)
                else:
                    matched, remaining = self._split_group(
                        state["remaining"], "type", exc_type)
                    if matched is None:
                        push(False)
                    else:
                        state["remaining"] = remaining
                        state["last_matched"] = matched
                        state["matched"] = matched
                        slots[arg[1]] = matched
                        _mark_context_noted(matched, False)
                        self.exception_stack[-1] = matched
                        entry = handlers[-1]
                        handlers[-1] = (entry[0], entry[1], matched,
                                        entry[3], entry[4],
                                        entry[5])
                        push(True)
            elif op == _OP_EXC_STAR_ARM:
                entry = handlers[-1]
                handlers[-1] = (entry[0], entry[1], entry[2],
                                entry[3], arg, len(stack))
            elif op == _OP_EXC_STAR_DONE:
                state = slots[arg]
                self._record_star_handled(state, state["matched"])
                state["matched"] = None
            elif op == _OP_EXC_STAR_FINISH:
                state = slots[arg]
                slots[arg] = None
                self._finish_exc_star(state)
            elif op == _OP_POP_EXC:
                handlers.pop()
                self.exception_stack.pop()
                self._delete_handler_binding(arg, slots, env)
            elif op == _OP_POP_EXC_STACK:
                if handlers.pop()[1]:
                    self.exception_stack.pop()
            elif op == _OP_END_FINALLY:
                if handlers.pop()[1]:
                    self.exception_stack.pop()
                pending = slots[arg]
                slots[arg] = None
                if pending is not None:
                    raise pending
            elif op == _OP_DEL_FAST:
                if slots[arg] is _UNBOUND:
                    self.error("UnboundLocalError: cannot access "
                               "local variable %r where it is not "
                               "associated with a value"
                               % code.slot_names[arg], None)
                slots[arg] = _UNBOUND
            elif op == _OP_DEL_ATTR:
                self.del_attr(pop(), arg, None)
            elif op == _OP_DEL_SUBSCR:
                key = pop()
                self.del_item(pop(), key, None)
            elif op == _OP_INSTANTIATE_EXC:
                stack[-1] = self._instantiate_exception(stack[-1],
                                                        None)
            elif op == _OP_RAISE_FROM:
                cause = self._prepare_cause(pop())
                value = pop()
                _set_cause(value, cause)
                self._note_context(value, force=True)
                raise _Raise(value)
            elif op == _OP_IMPORT:
                dotted, bind_top = arg
                module = self.import_module(dotted, None)
                if bind_top:
                    module = self.import_module(
                        dotted.split(".")[0], None)
                push(module)
            elif op == _OP_IMPORT_FROM:
                module_name, name = arg
                module = self.import_module(module_name, None) \
                    if module_name else None
                try:
                    value = self.get_attr(module, name, None)
                except (PyroborosError, _Raise):
                    # Maybe a submodule: from package import sub
                    value = self.import_module(
                        (module_name + "." + name) if module_name
                        else name, None)
                push(value)
            elif op == _OP_STORE_GLOBAL:
                env.root().vars[arg] = pop()
            elif op == _OP_STORE_NONLOCAL:
                outer = self._nonlocal_env(env, arg)
                if outer is None:
                    self.error("SyntaxError: no binding for "
                               "nonlocal %r" % arg, None)
                outer.vars[arg] = pop()
            elif op == _OP_DEL_GLOBAL:
                root = env.root()
                if arg not in root.vars:
                    self.error("NameError: name %r is not defined"
                               % arg, None)
                del root.vars[arg]
            elif op == _OP_DEL_NONLOCAL:
                outer = self._nonlocal_env(env, arg)
                if outer is None or arg not in outer.vars:
                    self.error(
                        "NameError: cannot access free variable %r "
                        "where it is not associated with a value in "
                        "enclosing scope" % arg, None)
                del outer.vars[arg]
            elif op == _OP_MATCH_PATTERN:
                pattern, descriptors = arg
                subject = pop()
                # Pattern expressions (value patterns, mapping
                # keys, class patterns) are names/attributes, so
                # they need an Env holding the locals: snapshot the
                # slots into a fresh Env over the same closure.
                # Fresh each time, so recursion and pattern
                # evaluation calling back into this function cannot
                # disturb another activation's locals.
                snapshot = Env(env.parent)
                snapshot.qualname_prefix = env.qualname_prefix
                snapshot.local_names = env.local_names
                snapshot.global_names = set(env.global_names)
                snapshot.nonlocal_names = set(env.nonlocal_names)
                # Captured locals live in the cell Env; the rest
                # come from their slots (a captured name's slot
                # still holds its stale entry value).
                snapshot.vars.update(env.vars)
                for name, slot in code.slot_of.items():
                    if name in code.cell_names:
                        continue
                    value = slots[slot]
                    if value is not _UNBOUND:
                        snapshot.vars[name] = value
                if super_func is not None and \
                        "super" not in snapshot.vars and \
                        "super" not in (env.local_names or ()):
                    snapshot.vars["super"] = super_func
                bindings = self.match_pattern(pattern, subject,
                                              snapshot)
                if bindings is None:
                    push(False)
                else:
                    for name, slot, scope in descriptors:
                        if name not in bindings:
                            continue
                        if scope == "local":
                            slots[slot] = bindings[name]
                        elif scope == "cell":
                            env.vars[name] = bindings[name]
                        elif scope == "global":
                            env.root().vars[name] = bindings[name]
                        else:
                            outer = self._nonlocal_env(env, name)
                            if outer is None:
                                self.error(
                                    "SyntaxError: no binding for "
                                    "nonlocal %r" % name, None)
                            outer.vars[name] = bindings[name]
                    push(True)
            else:
                self.error("unsupported bytecode %r" % (op,), None)

    def _delegate_method(self, iterator, name):
        """A sub-iterator's send/throw/close as a callable, or
        None when it has none.  Interpreted iterators arrive
        wrapped in _PyIterator, which hides the underlying
        object's own methods, so look through it."""
        if isinstance(iterator, _PyIterator):
            inner = iterator.iterator
            if isinstance(inner, PyInstance):
                method = inner.cls.lookup(name)
                if method is None:
                    return None
                bound = self.bind_maybe(method, inner)

                def call_delegate(*args, _bound=bound):
                    try:
                        return self.call_value(_bound, list(args),
                                               {}, None)
                    except _Raise as exc:
                        if self.exception_matches(exc.value,
                                                  StopIteration):
                            # A hand-written sub-iterator
                            # signalling its return value,
                            # subclass included, like CPython.
                            stop = _return_stop_iteration(
                                _stop_value(exc.value))
                            stop._pyro_original = exc.value
                            raise stop
                        raise

                return call_delegate
            return getattr(inner, name, None)
        if isinstance(iterator, PyInstance):
            method = iterator.cls.lookup(name)
            if method is None:
                return None
            bound = self.bind_maybe(method, iterator)

            def call_delegate(*args, _bound=bound):
                try:
                    return self.call_value(_bound, list(args),
                                           {}, None)
                except _Raise as exc:
                    if self.exception_matches(exc.value,
                                              StopIteration):
                        raise _return_stop_iteration(
                            _stop_value(exc.value))
                    raise

            return call_delegate
        return getattr(iterator, name, None)

    def yield_from(self, iterator, yield_fn):
        """Drive a `yield from` sub-iterator, delegating
        send/throw/close exactly like CPython (PEP 380): a sent
        value goes to the sub-iterator's send() (AttributeError
        when it has none), an exception thrown into us goes to
        its throw() and whatever it yields next is yielded on,
        GeneratorExit closes it first, and its return value
        (StopIteration's value) is the yield-from's value."""
        send_value = None
        have_item = False
        item = None
        while True:
            if not have_item:
                try:
                    if send_value is None:
                        item = next(iterator)
                    else:
                        send = self._delegate_method(iterator,
                                                      "send")
                        if send is None:
                            inner = iterator.iterator \
                                if isinstance(iterator,
                                              _PyIterator) \
                                else iterator
                            name = inner.cls.name \
                                if isinstance(inner, PyInstance) \
                                else type(inner).__name__
                            self.error(
                                "AttributeError: %r object has no "
                                "attribute 'send'" % name, None)
                        item = send(send_value)
                except StopIteration as stop:
                    return stop.value
            have_item = False
            try:
                send_value = yield_fn(item)
            except BaseException as exc:
                value = exc.value if isinstance(exc, _Raise) \
                    else exc
                if isinstance(value, GeneratorExit):
                    close = self._delegate_method(iterator,
                                                   "close")
                    if close is not None:
                        close()
                    raise
                throw = self._delegate_method(iterator, "throw")
                if throw is None:
                    raise
                # Pass the original throw() arguments on, like
                # CPython: throw(ValueError) reaches a
                # hand-written sub-iterator as the class itself.
                throw_args = getattr(exc, "throw_args", None) \
                    or (value,)
                if isinstance(value, PyInstance) and not \
                        isinstance(iterator, (_ThreadGenerator,
                                              _PyIterator)):
                    # A host sub-iterator cannot raise an
                    # interpreted exception instance; wrap it
                    # the way _AsyncDriver._throw_into does.
                    throw_args = (_PyroRaised(value),)
                try:
                    item = throw(*throw_args)
                except StopIteration as stop:
                    return stop.value
                have_item = True

    def call_function(self, func, args, kwargs, node):
        params = func.params
        if func.bound_self is not None:
            args = [func.bound_self] + list(args)
        code = func._code
        if code is _CODE_UNSET:
            code = _build_bytecode(func)
            func._code = code
        if code is not None and code.simple_params and not kwargs and \
                len(args) == len(code.param_slots):
            # Fast path: simple signature, bytecode body.  Locals
            # live in slots; LOAD_NAME walks the cached Env to the
            # closure chain, and a zero-argument super is passed in.
            slots = [_UNBOUND] * code.nlocals
            for slot, value in zip(code.param_slots, args):
                slots[slot] = value
            super_func = None
            if func.owner_class is not None and args:
                owner = func.owner_class
                first = args[0]

                def _super(*a, _owner=owner, _first=first):
                    if len(a) == 0:
                        return PySuper(_owner, _first)
                    return PySuper(a[0], a[1])

                if "super" not in func.local_names:
                    super_func = _super
            if func.is_async:
                # Arguments are bound; the body stays lazy.
                return self._make_vm_async(func, code, slots,
                                           super_func)
            if func.is_generator:
                # Arguments are bound; the body stays lazy.
                return self._make_vm_generator(func, code, slots,
                                               super_func)
            return self._execute_vm(func, code, slots, super_func)
        positional = params["posonly"] + params["args"]
        local = Env(func.closure)
        local.local_names = func.local_names
        local.global_names = set(func.global_names)
        local.nonlocal_names = set(func.nonlocal_names)
        local.qualname_prefix = func.qualname + ".<locals>."
        bound = {}
        if len(args) > len(positional) and params["vararg"] is None:
            self.error("TypeError: %s() takes %d positional arguments but "
                       "%d were given" % (func.name, len(positional),
                                          len(args)), node)
        for name, value in zip(positional, args):
            bound[name] = value
        extra = list(args[len(positional):])
        if params["vararg"]:
            bound[params["vararg"]] = tuple(extra)
        remaining_kwargs = dict(kwargs)
        for name in params["args"]:
            if name in remaining_kwargs:
                if name in bound:
                    self.error("TypeError: %s() got multiple values for "
                               "argument %r" % (func.name, name), node)
                bound[name] = remaining_kwargs.pop(name)
        for name in positional:
            if name not in bound:
                if name in func.defaults:
                    bound[name] = func.defaults[name]
                else:
                    self.error("TypeError: %s() missing required argument "
                               "%r" % (func.name, name), node)
        for name in params["kwonly"]:
            if name in remaining_kwargs:
                bound[name] = remaining_kwargs.pop(name)
            elif name in func.kwdefaults:
                bound[name] = func.kwdefaults[name]
            else:
                self.error("TypeError: %s() missing keyword-only argument "
                           "%r" % (func.name, name), node)
        if params["kwarg"]:
            bound[params["kwarg"]] = remaining_kwargs
        elif remaining_kwargs:
            self.error("TypeError: %s() got an unexpected keyword argument "
                       "%r" % (func.name, next(iter(remaining_kwargs))), node)
        local.vars.update(bound)
        if func.owner_class is not None and args:
            owner = func.owner_class
            first = args[0]

            def _super(*a, _owner=owner, _first=first):
                if len(a) == 0:
                    return PySuper(_owner, _first)
                return PySuper(a[0], a[1])

            if "super" not in func.local_names:
                local.vars.setdefault("super", _super)
        if code is not None:
            # Bytecode body (plain, generator, async or async
            # generator).  Binding above already raised any
            # argument error at call time, like CPython.
            slots = [_UNBOUND] * code.nlocals
            for name, value in bound.items():
                slots[code.slot_of[name]] = value
            super_func = None
            if "super" in local.vars and "super" not in bound:
                if "super" in code.slot_of:
                    slots[code.slot_of["super"]] = local.vars["super"]
                else:
                    super_func = local.vars["super"]
            if func.is_async:
                return self._make_vm_async(func, code, slots,
                                           super_func)
            if func.is_generator:
                return self._make_vm_generator(func, code, slots,
                                               super_func)
            return self._execute_vm(func, code, slots, super_func)
        if func.is_generator or func.is_async:
            # The frame exists from call time, like CPython:
            # gi_frame/cr_frame/ag_frame answer before the body
            # starts, with f_back None.
            provider = self._function_locals_provider(func, local)
            record = self._function_record(
                func, local.root().vars, provider, parked=True)
            record.clear_callback = local.vars.clear

            def executor(yield_fn, _func=func, _local=local,
                         _record=record, _provider=provider):
                self._tls.yield_fn = yield_fn
                self._tls.in_async = _func.is_async
                self._push_record(_record)
                self._push_function_scope(_func, _local, _provider)
                try:
                    self.exec_body(_func.body, _local)
                except _Return as ret:
                    return ret.value
                except BaseException as exc:
                    self._note_raised(exc)
                    raise
                finally:
                    self._pop_scope()
                    self._pop_record(_record)
                return None

            if func.is_async and func.is_generator:
                result = PyroAsyncGenerator(self, func.name,
                                            executor)
            elif func.is_async:
                result = PyroCoroutine(self, func.name, executor)
            else:
                result = _ThreadGenerator(executor)
                result.interp = self
            _attach_frame_record(result, record)
            return result
        # A plain function called from inside an async body is not
        # itself async: await in it is an error, like CPython.
        outer_async = getattr(self._tls, "in_async", False)
        self._tls.in_async = False
        provider = self._function_locals_provider(func, local)
        record = self._function_record(
            func, local.root().vars, provider)
        record.clear_callback = local.vars.clear
        self._push_record(record)
        self._push_function_scope(func, local, provider)
        try:
            self.exec_body(func.body, local)
        except _Return as ret:
            return ret.value
        except BaseException as exc:
            # Leaving the function: if nothing inside chained
            # it, the caller's handled exception is its context.
            self._note_raised(exc)
            raise
        finally:
            self._pop_scope()
            self._pop_record(record)
            self._tls.in_async = outer_async
        return None

    def call_value(self, func, args, kwargs, node):
        if isinstance(func, PyFunction):
            return self.call_function(func, args, kwargs, node)
        if isinstance(func, _StaticMethod):
            return self.call_value(func.func, args, kwargs, node)
        if isinstance(func, _ClassMethod):
            self.error("TypeError: classmethod needs a class", node)
        if isinstance(func, PyClass):
            return self.instantiate(func, args, kwargs, node)
        if func is _HOST_EXCEPTION_GROUP or \
                func is _HOST_BASE_EXCEPTION_GROUP:
            # The host type (e.g. from `from builtins import
            # ExceptionGroup`) cannot hold interpreted
            # sub-exceptions; build the interpreted group.
            return self._make_group_from_call(
                EXCEPTION_GROUP_CLASS if func is _HOST_EXCEPTION_GROUP
                else BASE_EXCEPTION_GROUP_CLASS, args, kwargs)
        if _is_generic_alias(func):
            origin = func.__origin__
            if isinstance(origin, PyClass):
                return self.instantiate(origin, args, kwargs, node)
            if _is_type_alias(origin):
                self.error("TypeError: 'typing.TypeAliasType' "
                           "object is not callable", node)
            # list[int]() and friends call the origin.
            return self.call_value(origin, args, kwargs, node)
        if _is_type_alias(func):
            self.error("TypeError: 'typing.TypeAliasType' object "
                       "is not callable", node)
        if isinstance(func, PyInstance):
            call = func.cls.lookup("__call__")
            if call is not None:
                return self.call_value(self.bind_maybe(call, func), args,
                                       kwargs, node)
            self.error("TypeError: %r object is not callable"
                       % func.cls.name, node)
        if callable(func):
            register_owner = getattr(func, "__self__", None)
            if getattr(func, "__name__", None) == "register" and \
                    isinstance(register_owner, type) and \
                    isinstance(register_owner,
                               type(collections.abc.Iterable)) and \
                    len(args) == 1 and \
                    isinstance(args[0], PyClass) and not kwargs:
                # ABCMeta.register only takes real classes; an
                # interpreted class registers in our registry,
                # which isinstance/issubclass consult.
                return _abc_register(register_owner, args[0])
            if isinstance(func, type) or (
                    isinstance(func, types.BuiltinFunctionType)
                    and isinstance(getattr(func, "__self__", None),
                                   types.ModuleType)):
                # A host type constructor (Counter(MyList),
                # Decimal(MyInt), deque(MyStr)) or a host
                # module builtin (math.sqrt(MyInt)) receives
                # payloads, since the host code checks for the
                # real int/list/... .  Bound methods are not
                # unwrapped: list.append(MyInt) stores the
                # subclass instance itself, like CPython.
                args = [_unwrap(arg) for arg in args]
                if not (isinstance(func, type) and
                        issubclass(func, dict)):
                    kwargs = {key: _unwrap(value)
                              for key, value in kwargs.items()}
            try:
                return func(*args, **kwargs)
            except _Raise as exc:
                self._note_raised(exc)
                raise
            except _PyroRaised as exc:
                self._note_raised(exc)
                # An interpreted exception that travelled through host
                # code (e.g. an asyncio Task) comes back as a _Raise.
                wrapped = _Raise(exc.value)
                wrapped.pyro_frames = exc.pyro_frames
                raise wrapped
            except PyroborosError:
                raise
            except Exception as exc:
                self._note_raised(exc)
                # A converted StopIteration/GeneratorExit
                # subclass comes back as the original
                # interpreted exception.
                original = getattr(exc, "_pyro_original", None)
                wrapped = _Raise(original if original is not None
                                 else exc)
                wrapped.pyro_frames = getattr(exc, "pyro_frames", None)
                raise wrapped
        self.error("TypeError: %r object is not callable"
                   % type(func).__name__, node)

    def instantiate(self, cls, args, kwargs, node):
        # A metaclass may intercept instantiation of its classes.
        if cls.metaclass is not None:
            call = cls.metaclass.lookup("__call__")
            if call is not None:
                return self.call_value(self._bind_for_class(call, cls),
                                       args, kwargs, node)
        return self._instantiate_raw(cls, args, kwargs, node)

    def _instantiate_raw(self, cls, args, kwargs, node):
        if cls.is_metaclass:
            # Calling a metaclass creates a class: __new__ builds it,
            # __init__ (of the metaclass) then runs on it.
            if len(args) != 3:
                self.error("TypeError: %s() takes 3 arguments (%d given)"
                           % (cls.name, len(args)), node)
            name, bases, namespace = args
            new = cls.lookup("__new__")
            if new is not None:
                result = self.call_value(self._bind_for_class(new, cls),
                                         args, kwargs, node)
            else:
                result = self._make_class_raw(name, list(bases),
                                              dict(namespace), cls,
                                              kwargs, node)
            if isinstance(result, PyClass):
                init = cls.lookup("__init__")
                if init is not None:
                    self.call_value(self._bind_for_class(init, result),
                                    args, kwargs, node)
            return result
        if cls.is_subclass_of(BASE_EXCEPTION_GROUP_CLASS) and \
                cls.lookup("__new__") is None:
            # ExceptionGroup(message, exceptions) with CPython's
            # validation; a subclass __init__ still runs after,
            # like CPython (message/exceptions already set).
            instance = self._make_group_from_call(cls, args, kwargs)
            init = instance.cls.lookup("__init__")
            if init is not None:
                result = self.call_value(
                    self.bind_maybe(init, instance), args, kwargs,
                    node)
                if result is not None:
                    self.error("TypeError: __init__() should "
                               "return None", node)
            return instance
        abstract = cls.lookup("__abstractmethods__")
        if abstract is None:
            abstract = cls.abstract_methods()
        if abstract:
            names = sorted(abstract)
            if len(names) == 1:
                detail = "abstract method %r" % names[0]
            else:
                detail = "abstract methods %s" % ", ".join(
                    repr(item) for item in names)
            self.error("TypeError: Can't instantiate abstract class %s "
                       "without an implementation for %s"
                       % (cls.name, detail), node)
        new = cls.lookup("__new__")
        host_base = cls._host_base
        if new is not None:
            instance = self.call_value(self._bind_for_class(new, cls),
                                       args, kwargs, node)
            if not (isinstance(instance, PyInstance) and
                    instance.cls.is_subclass_of(cls)):
                return instance
            if host_base is not None and \
                    instance.host_value is _MISSING:
                # A user __new__ that did not go through the
                # host type's __new__ (super().__new__ sets the
                # payload itself) still gets a default payload,
                # so the instance always carries its value.
                instance.host_value = self._host_new(
                    host_base, [], {}, node)
        else:
            instance = PyInstance(cls)
            if host_base is not None:
                # int.__new__/str.__new__/... build the value
                # from the call arguments; list/dict/set
                # __new__ only allocate, their __init__ below
                # fills.  Both receive the original arguments,
                # exactly like CPython's type_call.
                instance.host_value = self._host_new(
                    host_base, args, kwargs, node)
        # Exception subclasses keep their args like real
        # exceptions, indirect subclasses included; a
        # StopIteration subclass also keeps .value.
        for base in cls._full_mro:
            if isinstance(base, type) and \
                    issubclass(base, BaseException):
                instance.dict.setdefault("args", tuple(args))
                instance.dict.setdefault("__cause__", None)
                instance.dict.setdefault("__context__", None)
                instance.dict.setdefault("__suppress_context__",
                                         False)
                if issubclass(base, StopIteration):
                    instance.dict.setdefault(
                        "value", args[0] if args else None)
                break
        init = instance.cls.lookup("__init__")
        if init is not None:
            result = self.call_value(self.bind_maybe(init, instance), args,
                                     kwargs, node)
            if result is not None:
                self.error("TypeError: __init__() should return None", node)
        elif host_base is not None and \
                instance.host_value is not _MISSING:
            # No user __init__: the host type's __init__ runs
            # with the call arguments (fills list/dict/set,
            # a no-op for int/str/tuple/...), including when a
            # user __new__ created the instance.
            self._host_init(host_base, instance.host_value, args,
                            kwargs, node)
        elif new is None and (args or kwargs) and \
                "args" not in instance.dict:
            self.error("TypeError: %s() takes no arguments" % cls.name, node)
        return instance

    def _host_call_args(self, host_base, args, kwargs):
        """Arguments for a host type's __new__/__init__: payload
        instances become their payload (MyInt(MyInt(5)),
        MyList(MyList([1]))), except dict keyword values,
        which are stored as the objects they are."""
        host_args = [_unwrap(arg) for arg in args]
        if issubclass(host_base, dict):
            host_kwargs = dict(kwargs)
        else:
            host_kwargs = {key: _unwrap(value)
                           for key, value in kwargs.items()}
        return host_args, host_kwargs

    def _host_new(self, host_base, args, kwargs, node):
        host_args, host_kwargs = self._host_call_args(
            host_base, args, kwargs)
        try:
            return host_base.__new__(host_base, *host_args,
                                     **host_kwargs)
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def _host_init(self, host_base, payload, args, kwargs, node):
        host_args, host_kwargs = self._host_call_args(
            host_base, args, kwargs)
        try:
            host_base.__init__(payload, *host_args, **host_kwargs)
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def bind_maybe(self, value, instance):
        if isinstance(value, PyFunction):
            return value.bind(instance)
        if isinstance(value, _GeneratedMethod):
            return value.bind(instance)
        if isinstance(value, _StaticMethod):
            return value.func
        if isinstance(value, _ClassMethod):
            return _BoundClassMethod(self, value.func, instance.cls)
        if isinstance(value, types.FunctionType):
            # A plain host function inherited from a host base
            # (an ABC mixin, a library base class) binds like a
            # function defined in the class body.
            return types.MethodType(value, instance)
        if isinstance(value, classmethod):
            return types.MethodType(value.__func__, instance.cls)
        if isinstance(value, staticmethod):
            return value.__func__
        return value


    # -- assignment -------------------------------------------------------------
    def _nonlocal_env(self, env, name):
        outer = env.parent
        while outer is not None:
            if outer.is_class or outer.is_comprehension:
                outer = outer.parent
                continue
            if outer.local_names is not None and \
                    name in outer.local_names:
                return outer
            if outer.local_names is None:
                return None
            outer = outer.parent
        return None

    def assign(self, target, value, env):
        kind = target.kind
        if kind == "name":
            name = target.id
            if name in env.global_names:
                env.root().vars[name] = value
            elif name in env.nonlocal_names:
                outer = self._nonlocal_env(env, name)
                if outer is None:
                    self.error("SyntaxError: no binding for nonlocal %r"
                               % name, target)
                outer.vars[name] = value
            else:
                env.vars[name] = value
            return
        if kind in ("tuple", "list"):
            items = list(self.iterate(value, target))
            starred = [i for i, e in enumerate(target.elts)
                       if e.kind == "starred"]
            if starred:
                idx = starred[0]
                before = target.elts[:idx]
                after = target.elts[idx + 1:]
                if len(items) < len(before) + len(after):
                    self.error("ValueError: not enough values to unpack",
                               target)
                for elt, item in zip(before, items[:len(before)]):
                    self.assign(elt, item, env)
                middle = items[len(before):len(items) - len(after)]
                self.assign(target.elts[idx].value, middle, env)
                for elt, item in zip(after, items[len(items) - len(after):]):
                    self.assign(elt, item, env)
                return
            if len(items) != len(target.elts):
                self.error("ValueError: %s values to unpack (expected %d, "
                           "got %d)" % ("too many" if len(items) >
                                        len(target.elts) else "not enough",
                                        len(target.elts), len(items)),
                           target)
            for elt, item in zip(target.elts, items):
                self.assign(elt, item, env)
            return
        if kind == "attr":
            obj = self.evaluate(target.value, env)
            self.set_attr(obj, target.attr, value, target)
            return
        if kind == "subscript":
            obj = self.evaluate(target.value, env)
            key = self.evaluate(target.slice, env)
            self.set_item(obj, key, value, target)
            return
        if kind == "starred":
            self.assign(target.value, value, env)
            return
        self.error("SyntaxError: cannot assign to %s" % kind, target)

    def delete(self, target, env):
        if target.kind == "name":
            name = target.id
            if name in env.global_names:
                root = env.root()
                if name not in root.vars:
                    self.error("NameError: name %r is not defined" % name,
                               target)
                del root.vars[name]
            elif name in env.nonlocal_names:
                outer = self._nonlocal_env(env, name)
                if outer is None or name not in outer.vars:
                    self.error(
                        "NameError: cannot access free variable %r where "
                        "it is not associated with a value in enclosing "
                        "scope" % name, target)
                del outer.vars[name]
            elif env.local_names is not None and name in env.local_names:
                if name not in env.vars:
                    self.error(
                        "UnboundLocalError: cannot access local variable "
                        "%r where it is not associated with a value"
                        % name, target)
                del env.vars[name]
            elif name in env.vars:
                del env.vars[name]
            else:
                self.error("NameError: name %r is not defined" % name,
                           target)
        elif target.kind == "attr":
            obj = self.evaluate(target.value, env)
            self.del_attr(obj, target.attr, target)
        elif target.kind in ("tuple", "list"):
            for elt in target.elts:
                self.delete(elt, env)
        elif target.kind == "subscript":
            obj = self.evaluate(target.value, env)
            key = self.evaluate(target.slice, env)
            self.del_item(obj, key, target)
        else:
            self.error("SyntaxError: cannot delete", target)

    def del_item(self, obj, key, node):
        if isinstance(obj, PyInstance):
            method = obj.cls.lookup("__delitem__")
            if method is not None:
                self.call_value(self.bind_maybe(method, obj), [key], {},
                                node)
                return
            payload = _payload(obj)
            if payload is not _MISSING:
                try:
                    del payload[self._index_key(payload, key, node)]
                    return
                except _Raise:
                    raise
                except Exception as exc:
                    self._note_raised(exc)
                    raise _Raise(exc)
            self.error("TypeError: %r object does not support "
                       "item deletion" % obj.cls.name, node)
        else:
            try:
                del obj[self._index_key(obj, key, node)]
            except _Raise:
                raise
            except Exception as exc:
                self._note_raised(exc)
                raise _Raise(exc)

    def lookup_name(self, name, env, node):
        # CPython scoping: locals are decided for the whole body, a
        # class namespace is visible only to code directly in the
        # class body (not to methods or nested classes), and
        # comprehension targets live in their own scope.
        if name in env.global_names:
            root = env.root()
            if name in root.vars:
                return root.vars[name]
            if name in self.builtins:
                return self.builtins[name]
            self.error("NameError: name %r is not defined" % name, node)
        if name in env.nonlocal_names:
            outer = self._nonlocal_env(env, name)
            if outer is not None and name in outer.vars:
                return outer.vars[name]
            self.error(
                "NameError: cannot access free variable %r where it is "
                "not associated with a value in enclosing scope" % name,
                node)
        current = env
        first = True
        previous = None
        while current is not None:
            if name == "__class__" and current.is_class \
                    and not first and previous is not None and \
                    not previous.is_comprehension:
                # The implicit __class__ cell: a method (or a
                # nested class body, or a closure inside a
                # method) reads the class it was defined in,
                # shadowing any enclosing or global __class__.
                # A comprehension directly in the class body is
                # the exception -- like the class namespace
                # itself, the cell is invisible to it, so it
                # falls through to the enclosing scope.
                if current.class_cell is not None:
                    return current.class_cell
                self.error(
                    "NameError: cannot access free variable "
                    "'__class__' where it is not associated with "
                    "a value in enclosing scope", node)
            if current.is_class and not first:
                previous = current
                current = current.parent
                continue
            if name in current.vars:
                if name == "super" and not first and \
                        current.local_names is not None and \
                        "super" not in current.local_names:
                    pass  # the method's implicit super: skip it
                else:
                    return current.vars[name]
            if current.local_names is not None and \
                    name in current.local_names:
                if first and current.is_class:
                    self.error("NameError: name %r is not defined" % name,
                               node)
                if first:
                    # Includes a comprehension target read in its own
                    # scope before its generator binds it.
                    self.error(
                        "UnboundLocalError: cannot access local variable "
                        "%r where it is not associated with a value"
                        % name, node)
                self.error(
                    "NameError: cannot access free variable %r where it "
                    "is not associated with a value in enclosing scope"
                    % name, node)
            first = False
            previous = current
            current = current.parent
        if name in self.builtins:
            return self.builtins[name]
        self.error("NameError: name %r is not defined" % name, node)

    # -- evaluation ---------------------------------------------------------------
    def evaluate(self, node, env):
        kind = node.kind
        if kind == "const":
            return node.value
        if kind == "name":
            return self.lookup_name(node.id, env, node)
        if kind == "namedexpr":
            value = self.evaluate(node.value, env)
            # A walrus in a comprehension binds in the containing scope,
            # not the comprehension's own scope (like CPython).
            target_env = env
            while getattr(target_env, "is_comprehension", False) and \
                    target_env.parent is not None:
                target_env = target_env.parent
            self.assign(Node("name", node.line, id=node.target), value,
                        target_env)
            return value
        if kind == "list":
            return self.eval_display(node.elts, env)
        if kind == "tuple":
            return tuple(self.eval_display(node.elts, env))
        if kind == "set":
            return set(self.eval_display(node.elts, env))
        if kind == "dict":
            result = {}
            for key_node, value_node in zip(node.keys, node.values):
                if key_node is None:
                    self._dict_update(result, self.evaluate(value_node, env), node)
                else:
                    key = self.evaluate(key_node, env)
                    result[key] = self.evaluate(value_node, env)
            return result
        if kind == "joinstr":
            return "".join(self.to_str(self.evaluate(part, env))
                           for part in node.parts)
        if kind == "formatted":
            value = self.evaluate(node.value, env)
            if node.conversion == "r":
                value = self.to_repr(value)
            elif node.conversion == "a":
                value = ascii(self.to_repr(value))
            elif node.conversion == "s":
                value = self.to_str(value)
            spec = ""
            if node.spec is not None:
                spec = self.to_str(self.evaluate(node.spec, env))
            if spec:
                return self.format_value(value, spec)
            return self.to_str(value)
        if kind == "boolop":
            left = self.evaluate(node.left, env)
            if node.op == "or":
                return left if self.truthy(left) else self.evaluate(node.right,
                                                                env)
            return self.evaluate(node.right, env) if self.truthy(left) else left
        if kind == "unary":
            value = self.evaluate(node.operand, env)
            if node.op == "not":
                return not self.truthy(value)
            self._set_line(node)
            return self.unary(node.op, value, node)
        if kind == "binop":
            left = self.evaluate(node.left, env)
            right = self.evaluate(node.right, env)
            self._set_line(node)
            return self.binary(node.op, left, right, node)
        if kind == "compare":
            left = self.evaluate(node.left, env)
            for op, comparator in zip(node.ops, node.comparators):
                right = self.evaluate(comparator, env)
                self._set_line(node)
                if not self.compare(op, left, right, node):
                    return False
                left = right
            return True
        if kind == "ifexp":
            if self.truthy(self.evaluate(node.test, env)):
                return self.evaluate(node.body, env)
            return self.evaluate(node.orelse, env)
        if kind == "call":
            func = self.evaluate(node.func, env)
            args = []
            for arg_node in node.args:
                if arg_node.kind == "starred":
                    args.extend(self.iterate(self.evaluate(arg_node.value, env),
                                             node))
                else:
                    args.append(self.evaluate(arg_node, env))
            kwargs = {}
            for name, value_node in node.kwargs:
                if name is None:
                    self._dict_update(kwargs, self.evaluate(value_node, env), node)
                else:
                    kwargs[name] = self.evaluate(value_node, env)
            self._set_line(node)
            return self.call_value(func, args, kwargs, node)
        if kind == "attr":
            obj = self.evaluate(node.value, env)
            self._set_line(node)
            return self.get_attr(obj, node.attr, node)
        if kind == "subscript":
            obj = self.evaluate(node.value, env)
            key = self.evaluate(node.slice, env)
            self._set_line(node)
            return self.get_item(obj, key, node)
        if kind == "slice":
            lower = self.evaluate(node.lower, env) if node.lower else None
            upper = self.evaluate(node.upper, env) if node.upper else None
            step = self.evaluate(node.step, env) if node.step else None
            return slice(lower, upper, step)
        if kind == "await":
            if getattr(self._tls, "yield_fn", None) is None or \
                    not getattr(self._tls, "in_async", False):
                self.error("SyntaxError: 'await' outside async function",
                           node)
            value = self.evaluate(node.value, env)
            self._set_line(node)
            return self.await_value(value, node)
        if kind == "lambda":
            return self.make_function(node, env, "<lambda>")
        if kind in ("listcomp", "setcomp", "dictcomp", "genexp"):
            return self.eval_comprehension(node, env)
        if kind == "yield":
            yield_fn = getattr(self._tls, "yield_fn", None)
            if yield_fn is None:
                self.error("SyntaxError: 'yield' outside function", node)
            value = self.evaluate(node.value, env) if node.value else None
            self._set_line(node)
            return yield_fn(value)
        if kind == "yieldfrom":
            yield_fn = getattr(self._tls, "yield_fn", None)
            if yield_fn is None:
                self.error("SyntaxError: 'yield' outside function", node)
            delegate = self.evaluate(node.value, env)
            iterator = self.iterate(delegate, node)
            self._set_line(node)
            return self.yield_from(iterator, yield_fn)
        if kind == "starred":
            return self.evaluate(node.value, env)
        self.error("unsupported expression %r" % kind, node)

    def eval_display(self, elts, env):
        result = []
        for elt in elts:
            if elt.kind == "starred":
                result.extend(self.iterate(self.evaluate(elt.value, env), elt))
            else:
                result.append(self.evaluate(elt, env))
        return result

    def eval_comprehension(self, node, env):
        comp_env = Env(env)
        comp_env.is_comprehension = True
        comp_env.qualname_prefix = env.qualname_prefix + \
            ("<genexpr>." if node.kind == "genexp" else "")
        # Every target is a local of the comprehension scope from
        # the start (only the outermost iterable runs outside it),
        # so reading one before its generator binds it raises
        # UnboundLocalError instead of seeing the enclosing scope.
        comp_env.local_names = set()
        for gen in node.generators:
            _target_names(gen.target, comp_env.local_names)
        results = []
        # locals() inside an inlined comprehension sees the
        # enclosing locals plus the targets, like CPython.
        parent_scope = self._scope_stack()[-1] \
            if self._scope_stack() else (env.root().vars, {})

        def comp_locals():
            provider = parent_scope[1]
            snapshot = dict(provider() if callable(provider)
                            else provider)
            snapshot.update(comp_env.vars)
            return snapshot

        def walk(index, emit, first=_UNBOUND):
            if index >= len(node.generators):
                if node.kind == "dictcomp":
                    emit((self.evaluate(node.elt.key, comp_env),
                          self.evaluate(node.elt.value, comp_env)))
                else:
                    emit(self.evaluate(node.elt, comp_env))
                return
            gen = node.generators[index]
            if index == 0 and first is not _UNBOUND:
                # A genexp's outermost iterable was already
                # evaluated eagerly (see below); first is its
                # iterator, iter()/__aiter__() included.
                iterable = first
            elif index == 0:
                iterable = self.evaluate(gen.iter, env)
            else:
                iterable = self.evaluate(gen.iter, comp_env)
            if getattr(gen, "is_async", False):
                if index == 0 and first is not _UNBOUND:
                    # __aiter__() already ran eagerly at
                    # creation, like CPython.
                    iterator = iterable
                else:
                    aiter = self.get_attr(iterable, "__aiter__",
                                          node)
                    iterator = self.call_value(aiter, [], {},
                                               node)
                while True:
                    anext_method = self.get_attr(iterator, "__anext__",
                                                 node)
                    awaitable = self.call_value(anext_method, [], {},
                                                node)
                    try:
                        item = self.await_value(awaitable, node)
                    except _Raise as exc:
                        if self.exception_matches(exc.value,
                                                  StopAsyncIteration):
                            break
                        raise
                    self.assign(gen.target, item, comp_env)
                    if all(self.truthy(self.evaluate(cond, comp_env))
                           for cond in gen.ifs):
                        walk(index + 1, emit)
                return
            for item in self.iterate(iterable, node):
                self.assign(gen.target, item, comp_env)
                if all(self.truthy(self.evaluate(cond, comp_env))
                       for cond in gen.ifs):
                    walk(index + 1, emit)

        if node.kind == "genexp":
            # Lazy, like CPython: the element, conditions and
            # later iterables run only as items are pulled.  The
            # outermost iterable is the exception -- it is
            # evaluated and iter()-ed (or __aiter__()-ed, for an
            # async first clause) eagerly, in the enclosing
            # scope, at creation.  An
            # async clause (or await in the element, a
            # condition or a later iterable) makes it an async
            # generator instead, also like CPython.
            parts = [node.elt]
            for gen in node.generators:
                parts += gen.ifs
            for gen in node.generators[1:]:
                parts.append(gen.iter)
            is_async_gen = _contains_kind(parts, ("await",)) or \
                any(getattr(gen, "is_async", False)
                    for gen in node.generators)
            first = self.evaluate(node.generators[0].iter, env)
            if getattr(node.generators[0], "is_async", False):
                aiter = self.get_attr(first, "__aiter__", node)
                first = self.call_value(aiter, [], {}, node)
            else:
                first = self.iterate(first, node)
            filename = env.root().vars.get(
                "__file__",
                getattr(self, "filename", None) or "<pyroboros>")
            refs, targets = _genexp_refs(node)
            ordered_targets = []
            for gen in node.generators:
                names = set()
                _target_names(gen.target, names)
                for name in sorted(names):
                    if name not in ordered_targets:
                        ordered_targets.append(name)

            def genexp_locals(_first=first):
                # A genexp is its own scope: locals() is the
                # outermost iterator as ".0", free variables,
                # plus the targets.
                snapshot = {".0": _first}
                snapshot.update(self._free_var_values(
                    refs - targets, comp_env))
                snapshot.update(comp_env.vars)
                return snapshot

            record = self._make_record(
                filename, node.line, "<genexpr>",
                _FunctionCode(
                    name="<genexpr>",
                    qualname=env.qualname_prefix + "<genexpr>",
                    filename=filename, firstlineno=node.line,
                    varnames=(".0",) + tuple(ordered_targets),
                    flags=0x23 | (0x200 if is_async_gen else 0),
                    freevars=tuple(sorted(refs - targets)),
                    argcount=1),
                parent_scope[0], genexp_locals, parked=True)
            record.clear_callback = comp_env.vars.clear

            def executor(yield_fn, _is_async=is_async_gen,
                         _first=first, _record=record):
                self._tls.yield_fn = yield_fn
                self._tls.in_async = _is_async
                self._push_record(_record)
                self._push_scope(parent_scope[0], genexp_locals)
                try:
                    walk(0, yield_fn, _first)
                except BaseException as exc:
                    self._note_raised(exc)
                    if isinstance(exc, (_Raise,
                                        PyroborosError)) and \
                            getattr(exc, "pyro_frames",
                                    None) is None:
                        exc.pyro_frames = self._snapshot_frames()
                    raise
                finally:
                    self._pop_scope()
                    self._pop_record(_record)
                return None

            if is_async_gen:
                result = PyroAsyncGenerator(self, "<genexpr>",
                                            executor)
            else:
                result = _ThreadGenerator(executor)
                result.interp = self
            _attach_frame_record(result, record)
            return result
        # An inlined comprehension has no frame of its own in
        # CPython: its targets join the enclosing frame's locals
        # for the duration.
        record = self._current_record()
        if record is not None:
            record.overlays.append(comp_env.vars)
        self._push_scope(parent_scope[0], comp_locals)
        try:
            walk(0, results.append)
        finally:
            self._pop_scope()
            if record is not None and comp_env.vars in \
                    record.overlays:
                record.overlays.remove(comp_env.vars)
        if node.kind == "listcomp":
            return results
        if node.kind == "setcomp":
            return set(results)
        return dict(results)

    # -- operators ----------------------------------------------------------------
    def truthy(self, value):
        try:
            return _dunder_truthy(value)
        except _Raise:
            raise
        except Exception as exc:
            # __bool__/__len__ validation, or a host __bool__.
            self._note_raised(exc)
            raise _Raise(exc)

    def hash_value(self, value):
        if isinstance(value, PyInstance):
            method = value.cls.find("__hash__")
            if method is None:
                raise _Raise(TypeError(
                    "unhashable type: %r" % value.cls.name))
            if method is not _MISSING:
                try:
                    return _normalize_hash(_call_instance_dunder(
                        value, method, ()))
                except _Raise:
                    raise
                except Exception as exc:
                    self._note_raised(exc)
                    raise _Raise(exc)
            payload = _payload(value)
            if payload is not _MISSING:
                try:
                    return hash(payload)
                except TypeError:
                    raise _Raise(TypeError(
                        "unhashable type: %r" % value.cls.name))
            return id(value) // 16
        try:
            return hash(value)
        except _Raise:
            # A tuple/frozenset key hashing an interpreted
            # element whose __hash__ raised.
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def unary(self, op, value, node):
        if isinstance(value, PyInstance):
            dunder = {"-": "__neg__", "+": "__pos__", "~": "__invert__"}[op]
            method = value.cls.lookup(dunder)
            if method is not None:
                return self.call_value(self.bind_maybe(method, value), [],
                                       {}, node)
            value = _unwrap(value)
        try:
            if op == "-":
                return -value
            if op == "+":
                return +value
            return ~value
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def binary(self, op, left, right, node):
        dunder = _BINOP_DUNDERS[op]
        if isinstance(left, PyInstance):
            method = left.cls.lookup(dunder)
            if method is not None:
                result = self.call_value(self.bind_maybe(method, left),
                                         [right], {}, node)
                if result is not NotImplemented:
                    return result
        if isinstance(right, PyInstance):
            reflected = "__r" + dunder[2:]
            method = right.cls.lookup(reflected)
            if method is not None:
                result = self.call_value(self.bind_maybe(method, right),
                                         [left], {}, node)
                if result is not NotImplemented:
                    return result
        # No interpreted dunder claimed it: a host-type
        # subclass instance operates through its payload
        # (MyInt(5) + 1 == 6, MyStr("a") + "b" == "ab",
        # MyList([1]) + [2] == [1, 2], all plain host results
        # like CPython).
        left_name = self._type_name(left)
        right_name = self._type_name(right)
        if op == "%" and isinstance(left, (str, bytes)):
            def format_arg(value):
                if isinstance(value, PyInstance) and (
                        value.cls.find("__str__") is not _MISSING
                        or value.cls.find("__repr__")
                        is not _MISSING):
                    return value
                return _unwrap(value)
            if isinstance(right, tuple):
                right = tuple(format_arg(item) for item in right)
            elif isinstance(_payload(right), dict):
                right = {key: format_arg(item) for key, item
                         in _payload(right).items()}
            else:
                right = format_arg(right)
        else:
            left = _unwrap(left)
            right = _unwrap(right)
        try:
            if op == "+":
                return left + right
            if op == "-":
                return left - right
            if op == "*":
                return left * right
            if op == "@":
                return left @ right
            if op == "/":
                return left / right
            if op == "//":
                return left // right
            if op == "%":
                return left % right
            if op == "**":
                return left ** right
            if op == "<<":
                return left << right
            if op == ">>":
                return left >> right
            if op == "&":
                return left & right
            if op == "|":
                return left | right
            if op == "^":
                return left ^ right
        except _Raise:
            # Set/dict arithmetic hashing or comparing an
            # interpreted element whose dunder raised.
            raise
        except Exception as exc:
            self._note_raised(exc)
            if isinstance(exc, TypeError) and \
                    "unsupported operand" in str(exc):
                # Name the interpreted classes, not the
                # payload / PyInstance the host saw.
                raise _Raise(TypeError(
                    "unsupported operand type(s) for %s: %r "
                    "and %r" % (op, left_name, right_name)))
            raise _Raise(exc)
        self.error("unsupported operator %r" % op, node)

    def augmented(self, op, current, value, node):
        # Keep list/dict/set augmented assignment in-place so
        # aliases see the change, like CPython.
        if isinstance(current, PyInstance):
            dunder = "__i" + _BINOP_DUNDERS[op][2:]
            method = current.cls.lookup(dunder)
            if method is not None:
                result = self.call_value(
                    self.bind_maybe(method, current), [value], {},
                    node)
                if result is not NotImplemented:
                    return result
            payload = _payload(current)
            if payload is not _MISSING and isinstance(
                    payload, (list, dict, set, bytearray)):
                # A mutable host-type subclass mutates its
                # payload in place and keeps its identity
                # (MyList += [...] is seen through aliases);
                # immutable payloads (int, str, ...) fall
                # through to binary and rebind, like CPython.
                try:
                    if op == "+" and isinstance(
                            payload, (list, bytearray)):
                        payload.extend(self.iterate(value, node)
                                       if isinstance(payload, list)
                                       else _unwrap(value))
                        return current
                    if op == "*" and isinstance(
                            payload, (list, bytearray)):
                        payload *= _unwrap(value)
                        return current
                    if op == "|" and isinstance(payload, dict):
                        payload.update(_unwrap(value)
                                       if _payload(value)
                                       is not _MISSING
                                       or isinstance(value, dict)
                                       else dict(self.iterate(
                                           value, node)))
                        return current
                    if isinstance(payload, set) and \
                            op in ("|", "&", "-", "^"):
                        other = _unwrap(value)
                        if op == "|":
                            payload |= other
                        elif op == "&":
                            payload &= other
                        elif op == "-":
                            payload -= other
                        else:
                            payload ^= other
                        return current
                except _Raise:
                    raise
                except Exception as exc:
                    self._note_raised(exc)
                    raise _Raise(exc)
            return self.binary(op, current, value, node)
        try:
            if op == "+" and isinstance(current, list):
                current.extend(self.iterate(value, node))
                return current
            if op == "*" and isinstance(current, list):
                current *= _unwrap(value)
                return current
            if op == "|" and isinstance(current, dict):
                current.update(_unwrap(value))
                return current
            if isinstance(current, set) and \
                    op in ("|", "&", "-", "^"):
                other = _unwrap(value)
                if op == "|":
                    current |= other
                elif op == "&":
                    current &= other
                elif op == "-":
                    current -= other
                else:
                    current ^= other
                return current
            inplace = "__i" + _BINOP_DUNDERS[op][2:]
            for klass in type(current).__mro__:
                method = klass.__dict__.get(inplace)
                if isinstance(method, types.FunctionType):
                    # A host mixin __iadd__/... (MutableSequence
                    # +=, MutableSet |=) on a host-built
                    # instance.
                    return method(current, value)
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)
        return self.binary(op, current, value, node)

    def _type_name(self, value):
        if isinstance(value, PyInstance):
            return value.cls.name
        if isinstance(value, PyClass):
            return "type"
        if isinstance(value, PyFunction):
            return "function"
        if isinstance(value, PyModule):
            return "module"
        return type(_resolve_type(value)).__name__ \
            if not isinstance(_resolve_type(value), type) \
            else _resolve_type(value).__name__

    def _identity_or_equal(self, item, other, node):
        # CPython's membership/equality shortcut: identity
        # counts as equal without calling __eq__ (so nan in
        # [nan] is True), otherwise element == other.
        return item is other or self.compare("==", item, other, node)

    def _contains(self, left, right, node):
        if isinstance(right, PyInstance):
            method = right.cls.lookup("__contains__")
            if method is not None:
                return self.truthy(self.call_value(
                    self.bind_maybe(method, right), [left], {}, node))
            payload = _payload(right)
            if payload is not _MISSING:
                # The host type's contains slot (list/dict/str/
                # set/...) wins over a user __iter__/__getitem__,
                # like CPython.  The left operand stays as-is:
                # identity and interpreted __eq__/__hash__ are
                # honoured by the host lookup.
                try:
                    if isinstance(payload,
                                  (str, bytes, bytearray)):
                        left = _unwrap(left)
                    return left in payload
                except _Raise:
                    raise
                except TypeError as exc:
                    if isinstance(payload,
                                  (str, bytes, bytearray)):
                        raise _Raise(TypeError(
                            "'in <%s>' requires %s as left "
                            "operand, not %s"
                            % (type(payload).__name__,
                               type(payload).__name__,
                               self._type_name(left))))
                    if isinstance(payload,
                                  (list, tuple, dict, set,
                                   frozenset)):
                        self._note_raised(exc)
                        raise _Raise(exc)
                    self.error(
                        "TypeError: argument of type %r is not "
                        "iterable" % right.cls.name, node)
                except Exception as exc:
                    self._note_raised(exc)
                    raise _Raise(exc)
            if right.cls.lookup("__iter__") is not None:
                for item in self.iterate(right, node):
                    if self._identity_or_equal(item, left, node):
                        return True
                return False
            getitem = right.cls.lookup("__getitem__")
            if getitem is not None:
                # Old-style sequence protocol, checked lazily so
                # a match early on does not walk the rest.
                index = 0
                while True:
                    try:
                        item = self.call_value(
                            self.bind_maybe(getitem, right), [index],
                            {}, node)
                    except _Raise as exc:
                        if isinstance(exc.value, IndexError):
                            return False
                        raise
                    if self._identity_or_equal(item, left, node):
                        return True
                    index += 1
            self.error("TypeError: argument of type %r is not "
                       "iterable" % right.cls.name, node)
        if isinstance(right, (list, tuple)):
            for item in right:
                if self._identity_or_equal(item, left, node):
                    return True
            return False
        if isinstance(right, (dict, set, frozenset)):
            # A real host lookup: PyInstance.__hash__/__eq__
            # delegate to the interpreted class, so an equal key
            # is found, a differently-hashed one is not, and an
            # unhashable left operand is a TypeError.
            try:
                return left in right
            except _Raise:
                raise
            except Exception as exc:
                self._note_raised(exc)
                raise _Raise(exc)
        if isinstance(right, (str, bytes, bytearray, range)) or \
                any("__contains__" in klass.__dict__
                    for klass in type(right).__mro__):
            try:
                if isinstance(right, (str, bytes, bytearray, range)):
                    left = _unwrap(left)
                return left in right
            except _Raise:
                raise
            except Exception as exc:
                self._note_raised(exc)
                raise _Raise(exc)
        # Any other iterable (generators included, consumed up
        # to the match like CPython).
        try:
            iterator = self.iterate(right, node)
        except _Raise as exc:
            if isinstance(exc.value, TypeError):
                self.error("TypeError: argument of type %r is not "
                           "iterable" % self._type_name(right), node)
            raise
        for item in iterator:
            if self._identity_or_equal(item, left, node):
                return True
        return False

    def _compare_dunder(self, op, obj, other, node):
        """obj's comparison dunder for op: True/False,
        NotImplemented when it declines, or _MISSING when there
        is no dunder to call (so the caller knows a host-side
        reflected comparison would not re-call user code).  An
        explicit ``__eq__ = None`` is not missing: calling it is
        CPython's TypeError."""
        if not isinstance(obj, PyInstance):
            return _MISSING
        method = obj.cls.find(_COMPARE_DUNDERS[op])
        if method is not _MISSING:
            try:
                result = _call_instance_dunder(obj, method, (other,))
            except _Raise:
                raise
            except Exception as exc:
                self._note_raised(exc)
                raise _Raise(exc)
            return NotImplemented if result is NotImplemented \
                else self.truthy(result)
        if op in ("==", "!="):
            # object.__ne__ delegates to __eq__ (and vice versa),
            # so a class defining only one still compares right.
            other_method = obj.cls.find(
                "__ne__" if op == "==" else "__eq__")
            if other_method is not _MISSING:
                try:
                    result = _call_instance_dunder(
                        obj, other_method, (other,))
                except _Raise:
                    raise
                except Exception as exc:
                    self._note_raised(exc)
                    raise _Raise(exc)
                return NotImplemented if result is NotImplemented \
                    else not self.truthy(result)
        return _MISSING

    def _container_equal(self, left, right, node):
        """Equality for two containers of the same kind, with
        interpreted __eq__ honoured for the elements.  Lists and
        tuples compare element-wise here; dict/set equality is
        the host's own, which now sees the interpreted
        __hash__/__eq__ through PyInstance."""
        if isinstance(left, (list, tuple)):
            if len(left) != len(right):
                return False
            for a, b in zip(left, right):
                if not self._identity_or_equal(a, b, node):
                    return False
            return True
        try:
            return left == right
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def _is_subset(self, left, right, node):
        try:
            return left <= right
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def compare(self, op, left, right, node):
        if op in ("is", "is not", "==", "!="):
            # type([]) is list, even though list is a wrapper function.
            left = _resolve_type(left)
            right = _resolve_type(right)
        if op == "is":
            return left is right
        if op == "is not":
            return left is not right
        if op in ("in", "not in"):
            found = self._contains(left, right, node)
            return found if op == "in" else not found
        swapped = {"<": ">", "<=": ">=", ">": "<", ">=": "<=",
                   "==": "==", "!=": "!="}[op]
        # A subclass on the right that overrides the reflected
        # comparison gets first say, like CPython.
        if isinstance(left, PyInstance) and \
                isinstance(right, PyInstance) and \
                right.cls is not left.cls and \
                right.cls.is_subclass_of(left.cls) and \
                right.cls.lookup(_COMPARE_DUNDERS[swapped]) is not \
                left.cls.lookup(_COMPARE_DUNDERS[swapped]):
            result = self._compare_dunder(swapped, right, left, node)
            if result is not NotImplemented and \
                    result is not _MISSING:
                return result
        left_result = self._compare_dunder(op, left, right, node)
        if left_result is not NotImplemented and \
                left_result is not _MISSING:
            return left_result
        right_result = self._compare_dunder(swapped, right, left,
                                           node)
        if right_result is not NotImplemented and \
                right_result is not _MISSING:
            return right_result
        if left_result in (_MISSING, NotImplemented) and \
                right_result in (_MISSING, NotImplemented):
            # No interpreted comparison dunder claimed it
            # (missing, or declined with NotImplemented): a
            # host-type subclass instance compares through
            # its payload (MyInt(5) == 5, MyStr("a") < "b",
            # MyList([1]) == [1]).  A plain instance has no
            # payload and falls through to identity/TypeError
            # below, like CPython.
            try:
                if isinstance(left, PyInstance):
                    payload_result = _payload_compare(
                        left, _COMPARE_DUNDERS[op], right)
                    if payload_result is not _MISSING:
                        return payload_result
                if isinstance(right, PyInstance):
                    payload_result = _payload_compare(
                        right, _COMPARE_DUNDERS[swapped], left)
                    if payload_result is not _MISSING:
                        return payload_result
            except _Raise:
                raise
            except Exception as exc:
                self._note_raised(exc)
                if isinstance(exc, TypeError) and \
                        "not supported between instances" \
                        in str(exc):
                    raise _Raise(TypeError(
                        "%r not supported between instances "
                        "of %r and %r"
                        % (op, self._type_name(left),
                           self._type_name(right))))
                raise _Raise(exc)
        # Containers compare element-wise with interpreted
        # __eq__/__lt__ honoured.
        if type(left) is type(right) and \
                isinstance(left, (list, tuple, dict, set, frozenset)):
            if op in ("==", "!="):
                equal = left is right or self._container_equal(
                    left, right, node)
                return equal if op == "==" else not equal
            if isinstance(left, (list, tuple)):
                for a, b in zip(left, right):
                    if not self._identity_or_equal(a, b, node):
                        return self.compare(op, a, b, node)
                if op == "<":
                    return len(left) < len(right)
                if op == "<=":
                    return len(left) <= len(right)
                if op == ">":
                    return len(left) > len(right)
                return len(left) >= len(right)
            if isinstance(left, (set, frozenset)):
                if op == "<=":
                    return self._is_subset(left, right, node)
                if op == "<":
                    return len(left) < len(right) and \
                        self._is_subset(left, right, node)
                if op == ">=":
                    return self._is_subset(right, left, node)
                return len(left) > len(right) and \
                    self._is_subset(right, left, node)
        if (isinstance(left, PyInstance) or
                isinstance(right, PyInstance)) and \
                (left_result is NotImplemented or
                 right_result is NotImplemented):
            # An interpreted dunder above already declined:
            # identity for ==/!=, TypeError for ordering.  Going
            # through the host operators here would call it a
            # second time.  (When both are simply missing, the
            # host fallback below still runs, so a host object's
            # reflected comparison gets its say.)
            if op == "==":
                return left is right
            if op == "!=":
                return left is not right
            self.error(
                "TypeError: %r not supported between instances "
                "of %r and %r" % (op, self._type_name(left),
                                  self._type_name(right)), node)
        try:
            if op == "==":
                return left == right
            if op == "!=":
                return left != right
            if op == "<":
                return left < right
            if op == "<=":
                return left <= right
            if op == ">":
                return left > right
            return left >= right
        except _Raise:
            raise
        except Exception as exc:
            if isinstance(left, (PyInstance, PyClass, PyFunction,
                                 PyModule)) or \
                    isinstance(right, (PyInstance, PyClass,
                                       PyFunction, PyModule)):
                self.error(
                    "TypeError: %r not supported between instances "
                    "of %r and %r" % (op, self._type_name(left),
                                      self._type_name(right)), node)
            raise _Raise(exc)

    # -- attributes / items ---------------------------------------------------------
    def _default_getstate(self, obj):
        """object.__getstate__ for an interpreted instance: the
        __dict__ itself, (None, slot dict), (dict, slot dict), or
        None when there is nothing to save, like CPython.  The
        exception bookkeeping keys Pyroboros keeps in the dict
        (args/__cause__/... and a group's message/exceptions)
        are not state, exactly as in CPython where they live
        outside __dict__."""
        dict_state = None
        if obj.cls.has_dict and obj.dict:
            if _is_exception_value(obj):
                hidden = ["args", "__cause__", "__context__",
                          "__suppress_context__", "__traceback__"]
                if _is_group_value(obj):
                    hidden += ["message", "exceptions"]
                dict_state = {key: value
                              for key, value in obj.dict.items()
                              if key not in hidden} or None
            else:
                dict_state = obj.dict
        slot_state = {}
        for name in obj.cls.all_slots():
            if name in obj.slot_values:
                slot_state[name] = obj.slot_values[name]
        if dict_state is not None and slot_state:
            return (dict_state, slot_state)
        if slot_state:
            return (None, slot_state)
        return dict_state

    def _instance_reduce_ex(self, obj, protocol):
        """object.__reduce_ex__ for an interpreted instance, the
        protocol copy (and pickle) build on: a user __reduce__
        wins at every protocol, then exceptions reduce to
        (cls, args[, state]), __getnewargs_ex__/__getnewargs__
        feed __newobj_ex__/__newobj__, a host-type subclass
        adapts its payload's own reduce tuple (so a list
        subclass carries a list iterator, an int subclass its
        value, a timedelta subclass no state at all -- CPython
        loses the __dict__ there too), and anything else is
        __newobj__(cls) plus state.  State comes from a user
        __getstate__ when the class defines one."""
        cls = obj.cls
        reduce_method = cls.find("__reduce__")
        if reduce_method is not _MISSING:
            return self.call_value(
                self.bind_maybe(reduce_method, obj), [], {}, None)
        getstate = cls.find("__getstate__")
        if getstate is not _MISSING:
            state = self.call_value(
                self.bind_maybe(getstate, obj), [], {}, None)
        else:
            state = self._default_getstate(obj)
        copyreg = importlib.import_module("copyreg")
        if _is_group_value(obj):
            args = (obj.dict.get("message"),
                    list(obj.dict.get("exceptions", ())))
            if state is not None:
                return (cls, args, state)
            return (cls, args)
        if _is_exception_value(obj):
            args = tuple(obj.dict.get("args", ()))
            if state is not None:
                return (cls, args, state)
            return (cls, args)
        host_base = cls._host_base
        payload = obj.host_value
        # Some host bases define their own __reduce__ (set,
        # frozenset, bytearray, the datetime family, Decimal,
        # OrderedDict, ...): it wins over __getnewargs__ at
        # every protocol, and when its tuple has no state slot
        # (timedelta, Decimal) the instance __dict__ is lost,
        # exactly as in CPython.
        own_reduce = host_base is not None and \
            payload is not _MISSING and any(
                "__reduce_ex__" in klass.__dict__ or
                "__reduce__" in klass.__dict__
                for klass in host_base.__mro__[:-1])
        if own_reduce or (protocol >= 2 and
                          host_base is not None and
                          payload is not _MISSING and
                          cls.find("__getnewargs_ex__") is _MISSING and
                          cls.find("__getnewargs__") is _MISSING):
            try:
                rv = payload.__reduce_ex__(protocol)
            except _Raise:
                raise
            except Exception as exc:
                self._note_raised(exc)
                raise _Raise(exc)
            func, args = rv[0], rv[1]
            if func is host_base:
                func = cls
            args = tuple(cls if arg is host_base else arg
                         for arg in args)
            if len(rv) >= 3:
                return (func, args, state) + tuple(rv[3:])
            return (func, args)
        if protocol < 2:
            # The old _reconstructor form: the solid host base
            # (or object) plus the payload value itself.
            if host_base is not None and payload is not _MISSING:
                if type(payload) in (_host_builtins.list,
                                     _host_builtins.dict,
                                     _host_builtins.set,
                                     _host_builtins.bytearray):
                    recon_state = type(payload)(payload)
                else:
                    recon_state = payload
                return (copyreg._reconstructor,
                        (cls, host_base, recon_state), state)
            return (copyreg._reconstructor,
                    (cls, object, None), state)
        listiter = None
        dictiter = None
        if payload is not _MISSING:
            if type(payload) is _host_builtins.list:
                listiter = iter(payload)
            elif type(payload) is _host_builtins.dict:
                dictiter = iter(payload.items())
        getnewargs_ex = cls.find("__getnewargs_ex__")
        if getnewargs_ex is not _MISSING:
            newargs, kwargs = self.call_value(
                self.bind_maybe(getnewargs_ex, obj), [], {}, None)
            return (copyreg.__newobj_ex__,
                    (cls, tuple(newargs), dict(kwargs)),
                    state, listiter, dictiter)
        getnewargs = cls.find("__getnewargs__")
        if getnewargs is not _MISSING:
            newargs = self.call_value(
                self.bind_maybe(getnewargs, obj), [], {}, None)
            return (copyreg.__newobj__,
                    (cls,) + tuple(newargs),
                    state, listiter, dictiter)
        return (copyreg.__newobj__, (cls,), state, None, None)

    def _object_special(self, name):
        result = self._object_special_impl(name)
        if result is not None:
            # A builtin-like descriptor in CPython, not a
            # function: inspect.isfunction must say False.
            result._pyro_object_attr = True
        return result

    def _object_special_impl(self, name):
        """object.__new__/__init__/__setattr__/... as plain callables."""
        if name == "__new__":
            def object_new(cls, *args, **kwargs):
                if isinstance(cls, PyClass):
                    if cls._host_base is not None:
                        raise TypeError(
                            "object.__new__(%s) is not safe, use "
                            "%s.__new__()" % (cls.name, cls.name))
                    return PyInstance(cls)
                return object.__new__(cls)
            return object_new
        if name == "__init__":
            return lambda self, *args, **kwargs: None
        if name == "__init_subclass__":
            return lambda *args, **kwargs: None
        if name == "__setattr__":
            return lambda obj, attr, value: self._set_attr_default(
                obj, attr, value, None)
        if name == "__getattribute__":
            return lambda obj, attr: self._get_attr(obj, attr, None,
                                                    use_hook=False)
        if name == "__delattr__":
            return lambda obj, attr: self.del_attr(obj, attr, None,
                                                   use_hook=False)
        if name == "__str__":
            def object_str(obj):
                # object.__str__ itself: a str payload is the
                # value, otherwise it delegates to __repr__
                # (a subclass __repr__, or the payload's),
                # never back to a subclass __str__ -- that is
                # what super().__str__() reaches for int/list
                # subclasses, whose host type has no __str__
                # of its own.
                if isinstance(obj, PyInstance):
                    payload = _payload(obj)
                    if isinstance(payload, str):
                        return payload
                    if obj.cls.find("__repr__") is not _MISSING:
                        return self.to_repr(obj)
                    if payload is not _MISSING:
                        if type(payload) in (list, tuple, dict,
                                             set):
                            return self.container_repr(payload)
                        return str(payload)
                    return "<%s object>" % obj.cls.name
                return str(obj)
            return object_str
        if name == "__repr__":
            def object_repr(obj):
                if isinstance(obj, PyInstance):
                    payload = _payload(obj)
                    if payload is not _MISSING:
                        if type(payload) in (list, tuple, dict,
                                             set):
                            return self.container_repr(payload)
                        return repr(payload)
                    return "<%s object>" % obj.cls.name
                return repr(obj)
            return object_repr
        if name == "__eq__":
            return lambda a, b: a is b
        if name == "__ne__":
            return lambda a, b: a is not b
        if name == "__hash__":
            def object_hash(obj):
                payload = _payload(obj)
                if payload is not _MISSING:
                    return hash(payload)
                return id(obj) // 16
            return object_hash
        if name == "__getstate__":
            def object_getstate(obj, *args):
                if args:
                    raise TypeError(
                        "object.__getstate__() takes no arguments "
                        "(%d given)" % len(args))
                if isinstance(obj, PyInstance):
                    return self._default_getstate(obj)
                return obj.__getstate__()
            return object_getstate
        if name == "__reduce_ex__":
            def object_reduce_ex(obj, *args):
                if len(args) != 1:
                    raise TypeError(
                        "object.__reduce_ex__() takes exactly one "
                        "argument (%d given)" % len(args))
                if isinstance(obj, PyInstance):
                    return self._instance_reduce_ex(obj, args[0])
                return obj.__reduce_ex__(args[0])
            return object_reduce_ex
        if name == "__reduce__":
            def object_reduce(obj, *args):
                if args:
                    raise TypeError(
                        "object.__reduce__() takes no arguments "
                        "(%d given)" % len(args))
                if isinstance(obj, PyInstance):
                    return self._instance_reduce_ex(obj, 0)
                return obj.__reduce__()
            return object_reduce
        return None

    def _type_special(self, name):
        """type.__new__/__init__/__call__/... as plain callables."""
        if name == "__new__":
            def type_new(mcls, class_name, bases, namespace, **kwargs):
                return self._make_class_raw(class_name, list(bases),
                                            dict(namespace), mcls,
                                            kwargs, None)
            return type_new
        if name == "__init__":
            return lambda *args, **kwargs: None
        if name == "__prepare__":
            return lambda *args, **kwargs: {}
        return None

    def _weakref_supported(self, cls):
        for base in cls.mro():
            declared = base.namespace.get("__slots__", ())
            if isinstance(declared, str):
                declared = (declared,)
            if "__weakref__" in declared:
                return True
        if not cls.has_dict:
            return False
        # A solid host base (int, list, ...) gives instances a
        # __dict__ in a subclass but no weak references.
        return cls._host_base is None

    def _dir_names(self, obj):
        """dir(obj) for interpreted objects, like CPython: the
        class/instance/function attribute names, honouring a
        custom __dir__."""
        if isinstance(obj, PyInstance):
            custom = obj.cls.find("__dir__")
            if custom is not _MISSING:
                result = self.call_value(
                    self.bind_maybe(custom, obj), [], {}, None)
                return sorted(self.iterate(result, None))
            names = set(obj.dict.keys())
            names.update(_OBJECT_DIR)
            for cls in obj.cls._full_mro:
                if isinstance(cls, PyClass):
                    names.update(cls.namespace.keys())
                    names.update(cls.own_slots)
                elif isinstance(cls, type):
                    names.update(cls.__dict__.keys())
            names.discard("__qualname__")
            names = {name for name in names
                     if not name.startswith("_pyroboros_")}
            if obj.cls.has_dict:
                names.add("__dict__")
            if self._weakref_supported(obj.cls):
                names.add("__weakref__")
            return sorted(names)
        if isinstance(obj, PyClass):
            if obj is OBJECT_CLASS:
                return sorted(_OBJECT_DIR)
            if obj.metaclass is not None:
                custom = obj.metaclass.find("__dir__")
                if custom is not _MISSING:
                    result = self.call_value(
                        self._bind_for_class(custom, obj), [], {},
                        None)
                    return sorted(self.iterate(result, None))
            names = set(_OBJECT_DIR)
            for cls in obj._full_mro:
                if isinstance(cls, PyClass):
                    names.update(cls.namespace.keys())
                    names.update(cls.own_slots)
                elif isinstance(cls, type):
                    names.update(cls.__dict__.keys())
            names.discard("__qualname__")
            names = {name for name in names
                     if not name.startswith("_pyroboros_")}
            if obj.has_dict:
                names.add("__dict__")
            if self._weakref_supported(obj):
                names.add("__weakref__")
            return sorted(names)
        if isinstance(obj, PyFunction):
            names = set(_METHOD_DIR if obj.bound_self is not None
                        else _FUNCTION_DIR)
            names.update(obj.__dict__.keys())
            if obj._unbound is not None:
                names.update(obj._unbound.__dict__.keys())
            return sorted(names)
        if isinstance(obj, PyModule):
            custom = obj.env.vars.get("__dir__")
            if custom is not None:
                result = self.call_value(custom, [], {}, None)
                return sorted(self.iterate(result, None))
            return sorted(obj.env.vars.keys())
        if isinstance(obj, (frame, traceback, _FunctionCode)):
            return obj.__dir__()
        return _host_builtins.dir(obj)

    def _object_attr(self, obj, name, bound=True):
        """An object-level dunder for obj (obj.__dir__,
        obj.__format__, ...), bound to obj for an instance and
        unbound for a class (C.__dir__(c)), like CPython's
        method descriptors.  _MISSING when name is not one.
        Used so dir()/getmembers() names are all readable."""
        if name == "__subclasshook__":
            result = lambda subclass: NotImplemented
            result._pyro_object_attr = True
            return result
        if name == "__dir__":
            if bound:
                result = lambda: self._dir_names(obj)
            else:
                result = lambda target: self._dir_names(target)
            result._pyro_object_attr = True
            return result
        if name == "__format__":
            def object_format(target, spec=""):
                return _host_builtins.format(
                    self.to_str(target), spec)
            result = (lambda spec="": object_format(obj, spec)) \
                if bound else object_format
            result._pyro_object_attr = True
            return result
        if name == "__sizeof__":
            result = (lambda: 16) if bound else \
                (lambda target: 16)
            result._pyro_object_attr = True
            return result
        if name in ("__lt__", "__le__", "__gt__", "__ge__"):
            result = (lambda other: NotImplemented) if bound \
                else (lambda target, other: NotImplemented)
            result._pyro_object_attr = True
            return result
        special = self._object_special(name)
        if special is not None:
            if bound:
                result = lambda *args, **kwargs: special(
                    obj, *args, **kwargs)
            else:
                result = special
            result._pyro_object_attr = True
            return result
        return _MISSING

    def _tag_attr_error(self, exc, obj, name):
        # CPython records name/obj on AttributeError; the
        # traceback module's suggestion reads them.
        if isinstance(exc.value, AttributeError):
            if getattr(exc.value, "name", None) is None:
                try:
                    exc.value.name = name
                except Exception:
                    pass
            if getattr(exc.value, "obj", None) is None:
                try:
                    exc.value.obj = obj
                except Exception:
                    pass

    def get_attr(self, obj, name, node):
        try:
            return self._get_attr(obj, name, node, use_hook=True)
        except _Raise as exc:
            self._tag_attr_error(exc, obj, name)
            raise

    def _get_attr(self, obj, name, node, use_hook=True):
        if isinstance(obj, PyInstance):
            if use_hook:
                hook = obj.cls.find("__getattribute__")
                if hook is not _MISSING:
                    try:
                        return self.call_value(
                            self.bind_maybe(hook, obj), [name], {}, node)
                    except _Raise as exc:
                        if not self._is_attribute_error(exc):
                            raise
                        getattr_method = obj.cls.find("__getattr__")
                        if getattr_method is _MISSING:
                            raise
                        return self.call_value(
                            self.bind_maybe(getattr_method, obj), [name],
                            {}, node)
            try:
                return self._get_attr_instance(obj, name, node)
            except _Raise as exc:
                if not use_hook or not self._is_attribute_error(exc):
                    raise
                getattr_method = obj.cls.find("__getattr__")
                if getattr_method is _MISSING:
                    raise
                return self.call_value(
                    self.bind_maybe(getattr_method, obj), [name], {}, node)
        if isinstance(obj, PyClass):
            return self._get_attr_class(obj, name, node)
        if isinstance(obj, PySuper):
            return self._get_attr_super(obj, name, node)
        if isinstance(obj, PyModule):
            if name in obj.env.vars:
                return obj.env.vars[name]
            if name == "__dict__":
                return obj.env.vars
            module_getattr = obj.env.vars.get("__getattr__")
            if module_getattr is not None:
                return self.call_value(module_getattr, [name], {}, node)
            self.error("AttributeError: module %r has no attribute %r"
                       % (obj.name, name), node)
        if isinstance(obj, _Property):
            if name == "setter":
                return obj.setter
            if name == "getter":
                return obj.getter
            if name == "deleter":
                return obj.deleter
            if name == "fget":
                return obj.fget
            if name == "fset":
                return obj.fset
            if name == "fdel":
                return obj.fdel
        if isinstance(obj, PyFunction):
            # User attributes live in the function's __dict__
            # (a bound method delegates to its function's), and
            # win over the computed attributes below, the way
            # functools.wraps overwriting __name__/__doc__ does.
            # The interpreter's own fields are not visible.
            custom = obj.__dict__
            if name in custom:
                return custom[name]
            if obj.bound_self is not None and obj._unbound is not None \
                    and name in obj._unbound.__dict__:
                return obj._unbound.__dict__[name]
            if name == "__name__":
                return obj.name
            if name == "__qualname__":
                return obj.qualname
            if name == "__doc__":
                return obj.doc
            if name == "__dict__":
                if obj.bound_self is not None and \
                        obj._unbound is not None:
                    return obj._unbound.__dict__
                return custom
            if name == "__module__":
                # The module the function was defined in -- not
                # the host class's __module__, which is wherever
                # pyroboros.py itself was loaded from.
                if obj.module_name is not None:
                    return obj.module_name
                return obj.closure.root().vars.get(
                    "__name__", "__main__")
            if name == "__self__" and obj.bound_self is not None:
                return obj.bound_self
            if name == "__func__" and obj.bound_self is not None:
                return obj._unbound if obj._unbound is not None \
                    else obj
            if name == "__annotations__":
                return obj.annotations
            if name == "__type_params__":
                return obj.type_params
            if name == "__kwdefaults__":
                return _function_kwdefaults_dict(obj)
            if name == "__defaults__":
                return _function_defaults_tuple(obj)
            if name == "__isabstractmethod__":
                return False
            if name == "__code__":
                return _function_code(obj)
            if name == "__globals__":
                return obj.closure.root().vars
            if name == "__builtins__":
                root = obj.closure.root().vars
                return root.get("__builtins__", self.builtins)
            if name == "__closure__":
                if not obj.free_names:
                    return None
                cells = []
                for free in sorted(obj.free_names):
                    env = obj.closure
                    value = None
                    while env is not None:
                        if free in env.vars:
                            value = env.vars[free]
                            break
                        env = env.parent
                    cells.append(_Cell(value))
                return tuple(cells)
            if name == "__get__":
                def function_get(instance, objtype=None):
                    if instance is None and objtype is None:
                        raise _Raise(TypeError(
                            "__get__(None, None) is invalid"))
                    if instance is None:
                        return obj
                    return obj.bind(instance)
                return function_get
            if name == "__call__":
                return lambda *a, **k: self.call_value(
                    obj, list(a), k, node)
            if name == "__class__":
                return types.MethodType if obj.bound_self is not None \
                    else types.FunctionType
            attr = self._object_attr(obj, name)
            if attr is not _MISSING:
                return attr
            self.error(
                "AttributeError: %r object has no attribute %r"
                % ("method" if obj.bound_self is not None
                   else "function", name), node)
        if obj is self.builtins.get("type"):
            special = self._type_special(name)
            if special is not None:
                return special
            if name == "__name__":
                return "type"
        if _resolve_type(obj) is dict and name == "fromkeys":
            # dict is a wrapper function (so it accepts
            # interpreted iterables); its classmethod still has
            # to exist, and insertion honours __hash__/__eq__.
            def fromkeys(iterable, value=None):
                return dict.fromkeys(
                    self.iterate(iterable, node)
                    if isinstance(iterable, PyInstance)
                    else iterable, value)
            return fromkeys
        if name == "__class__":
            if isinstance(obj, frame):
                return types.FrameType
            if isinstance(obj, traceback):
                return types.TracebackType
            if isinstance(obj, _FunctionCode):
                return types.CodeType
        if name == "with_traceback" and _is_exception_value(obj):
            def with_traceback(tb, _obj=obj):
                try:
                    return _set_traceback(_obj, tb)
                except TypeError as exc:
                    raise _Raise(exc)
            return with_traceback
        if obj is sys and name in (
                "exception", "exc_info", "_getframe",
                "_current_frames", "settrace", "gettrace",
                "setprofile", "getprofile"):
            # The host functions would report the interpreter's
            # own _Raise wrapper and host frames; answer from
            # the interpreted exception/frame stacks instead.
            if name == "exception":
                return lambda: self.exception_stack[-1] \
                    if self.exception_stack else None
            if name == "exc_info":
                def exc_info():
                    if not self.exception_stack:
                        return (None, None, None)
                    value = self.exception_stack[-1]
                    exc_type = value.cls \
                        if isinstance(value, PyInstance) \
                        else type(value)
                    return (exc_type, value, _get_traceback(value))
                return exc_info
            if name == "_getframe":
                def getframe(*args):
                    if len(args) > 1:
                        raise _Raise(TypeError(
                            "_getframe expected at most 1 "
                            "argument, got %d" % len(args)))
                    depth = self._index_value(
                        args[0] if args else 0, node)
                    if not isinstance(depth, int):
                        raise _Raise(TypeError(
                            "'%s' object cannot be interpreted "
                            "as an integer"
                            % self._type_name(args[0])))
                    return self._getframe(depth)
                return getframe
            if name == "_current_frames":
                return lambda: self._current_frames()
            if name == "settrace":
                def settrace(func):
                    # CPython: the current frame's f_trace is
                    # unchanged; frames created afterwards
                    # inherit the trace function (see
                    # _FrameRecord).  It is stored and reported
                    # but never invoked.
                    self._trace_func = func
                    return None
                return settrace
            if name == "gettrace":
                return lambda: self._trace_func
            if name == "setprofile":
                def setprofile(func):
                    self._profile_func = func
                    return None
                return setprofile
            return lambda: self._profile_func
        if name in ("__cause__", "__context__") and \
                _is_exception_value(obj):
            return _get_chain(obj, name)
        if name == "__suppress_context__" and \
                _is_exception_value(obj):
            return _get_suppress_context(obj)
        if name == "__traceback__" and _is_exception_value(obj):
            return _get_traceback(obj)
        if name == "join" and isinstance(
                obj, (str, bytes, bytearray)):
            return self._join_method(obj, node)
        if name in ("format", "format_map") and \
                isinstance(obj, str):
            return self._str_format_method(
                obj, node, map_only=name == "format_map")
        try:
            return getattr(obj, name)
        except _Raise:
            raise
        except AttributeError:
            self.error("AttributeError: %r object has no attribute %r"
                       % (type(obj).__name__, name), node)
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def _ascii_value(self, value):
        text = self.to_repr(value)
        pieces = []
        for char in text:
            code = ord(char)
            if code < 128:
                pieces.append(char)
            elif code <= 0xff:
                pieces.append("\\x%02x" % code)
            elif code <= 0xffff:
                pieces.append("\\u%04x" % code)
            else:
                pieces.append("\\U%08x" % code)
        return "".join(pieces)

    def _str_format_method(self, payload, node, map_only=False):
        """str.format/format_map where fields may be host-type
        subclass instances (or plain interpreted objects):
        conversion and format spec go through the interpreter,
        attribute/index access likewise."""
        interp = self

        class Formatter(_host_string.Formatter):
            def get_field(self, field_name, args, kwargs):
                first = field_name
                rest = []
                for index, char in enumerate(field_name):
                    if char in ".[":
                        first = field_name[:index]
                        tail = field_name[index:]
                        break
                else:
                    tail = ""
                while tail:
                    if tail.startswith("."):
                        tail = tail[1:]
                        end = len(tail)
                        for index, char in enumerate(tail):
                            if char in ".[":
                                end = index
                                break
                        rest.append((True, tail[:end]))
                        tail = tail[end:]
                    else:
                        end = tail.index("]")
                        rest.append((False, tail[1:end]))
                        tail = tail[end + 1:]
                if first.isdigit():
                    obj = args[int(first)]
                else:
                    obj = kwargs[first]
                for is_attr, key in rest:
                    if is_attr:
                        obj = interp.get_attr(obj, key, node)
                    else:
                        obj = interp.get_item(
                            obj,
                            int(key) if key.isdigit() else key,
                            node)
                return obj, first

            def convert_field(self, value, conversion):
                if conversion == "r":
                    return interp.to_repr(value)
                if conversion == "s":
                    return interp.to_str(value)
                if conversion == "a":
                    return interp._ascii_value(value)
                return value

            def format_field(self, value, format_spec):
                return interp.format_value(value, format_spec)

        formatter = Formatter()
        if map_only:
            def format_map(mapping):
                values = {}
                self._dict_update(values, mapping, node)
                return formatter.vformat(payload, (), values)
            return format_map

        def format_method(*args, **kwargs):
            return formatter.vformat(payload, args, kwargs)
        return format_method

    def _join_method(self, payload, node):
        """str/bytes join accepting subclass instances as
        items, like CPython."""
        def join(iterable):
            items = []
            for index, item in enumerate(
                    self.iterate(iterable, node)):
                item_payload = _payload(item)
                if item_payload is not _MISSING:
                    item = item_payload
                if not isinstance(item, type(payload)) and \
                        not (isinstance(payload, bytearray)
                             and isinstance(
                                 item, (bytes, bytearray))):
                    self.error(
                        "TypeError: sequence item %d: "
                        "expected %s instance, %s found"
                        % (index, type(payload).__name__,
                           self._type_name(item)), node)
                items.append(item)
            return payload.join(items)
        return join

    def _wrap_payload_result(self, cls, result):
        """A host classmethod result (dict.fromkeys,
        int.from_bytes, datetime.now, ...) as an instance of
        the interpreted subclass, like CPython."""
        if cls._host_base is not None and \
                type(result) is cls._host_base:
            instance = PyInstance(cls)
            instance.host_value = result
            return instance
        return result

    def _host_bound_attr(self, obj, owner, raw, name, node):
        """Attribute `name` found on host class `owner` in the
        MRO of a payload instance, bound to the payload:
        list.append/MyStr.upper/int.real/... operate on the
        real host value.  Raises AttributeError when the
        host attribute itself does."""
        payload = obj.host_value
        if name == "__str__":
            # The host type's __str__ slot: the value itself
            # for str, otherwise it delegates to a subclass
            # __repr__ (int/list/...), never back to a
            # subclass __str__ (super().__str__()).
            def host_str():
                if not isinstance(payload, str) and \
                        obj.cls.find("__repr__") is not _MISSING:
                    return self.to_repr(obj)
                if type(payload) in (list, tuple, dict, set,
                                     frozenset):
                    return self.container_repr(payload)
                return str(payload)
            return host_str
        if name == "__repr__":
            def host_repr():
                if type(payload) in (list, tuple, dict, set,
                                     frozenset):
                    return self.container_repr(payload)
                return repr(payload)
            return host_repr
        if name == "__hash__":
            return lambda: hash(payload)
        value = getattr(payload, name)
        if isinstance(raw, classmethod) or \
                type(raw).__name__ == "classmethod_descriptor":
            bound = value

            def classmethod_call(*args, **kwargs):
                return self._wrap_payload_result(
                    obj.cls, bound(*args, **kwargs))
            return classmethod_call
        if name == "join" and isinstance(
                payload, (str, bytes, bytearray)):
            return self._join_method(payload, node)
        if name in ("format", "format_map") and \
                isinstance(payload, str):
            return self._str_format_method(
                payload, node, map_only=name == "format_map")
        if callable(value) and name in (
                "__add__", "__radd__", "__sub__", "__rsub__",
                "__mul__", "__rmul__", "__matmul__", "__rmatmul__",
                "__truediv__", "__rtruediv__", "__floordiv__",
                "__rfloordiv__", "__mod__", "__rmod__", "__pow__",
                "__rpow__", "__lshift__", "__rlshift__",
                "__rshift__", "__rrshift__", "__and__", "__rand__",
                "__or__", "__ror__", "__xor__", "__rxor__",
                "__eq__", "__ne__", "__lt__", "__le__", "__gt__",
                "__ge__"):
            bound = value
            return lambda *args, **kwargs: bound(
                *[_unwrap(arg) for arg in args], **kwargs)
        if callable(value) and name in ("__getitem__",
                                        "__delitem__"):
            bound = value
            return lambda key: bound(
                self._index_key(payload, key, node))
        if callable(value) and name == "__setitem__":
            bound = value
            return lambda key, item: bound(
                self._index_key(payload, key, node), item)
        return value

    def _payload_attr(self, obj, name, node):
        """The host base's attribute for a payload instance,
        or _MISSING when the host type has no such attribute."""
        if name in ("__setattr__", "__delattr__",
                    "__getattribute__", "__new__",
                    "__reduce_ex__", "__reduce__", "__getstate__"):
            # The payload's own versions would name the host
            # type and lose the subclass and its __dict__; the
            # object specials below adapt the payload instead.
            return _MISSING
        host_base = obj.cls._host_base
        if host_base is None or obj.host_value is _MISSING:
            return _MISSING
        for owner in host_base.__mro__:
            if name in owner.__dict__:
                try:
                    return self._host_bound_attr(
                        obj, owner, owner.__dict__[name], name,
                        node)
                except AttributeError:
                    return _MISSING
        return _MISSING

    def _get_attr_instance(self, obj, name, node):
        class_value = obj.cls.find(name)
        if isinstance(class_value, _Property):
            if class_value.fget is None:
                self.error("AttributeError: unreadable attribute", node)
            return self.call_value(class_value.fget, [obj], {}, node)
        if class_value is not _MISSING and \
                self._is_data_descriptor(class_value):
            get = self._descriptor_method(class_value, "__get__")
            if get is not None:
                return self.call_value(get, [obj, obj.cls], {}, node)
        if class_value is _MISSING and \
                obj.host_value is not _MISSING and \
                obj.cls._host_base is not None:
            # A host data descriptor (int.real, complex.imag,
            # datetime.year, ...) wins over the instance
            # dict, like CPython.
            for owner in obj.cls._host_base.__mro__:
                if name in owner.__dict__:
                    raw = owner.__dict__[name]
                    if hasattr(raw, "__set__") or \
                            hasattr(raw, "__delete__"):
                        try:
                            return getattr(obj.host_value, name)
                        except AttributeError:
                            pass
                    break
        if name == "__dict__" and class_value is _MISSING:
            if obj.cls.has_dict:
                return obj.dict
            self.error("AttributeError: %r object has no attribute "
                       "'__dict__'" % obj.cls.name, node)
        if name == "__class__" and class_value is _MISSING:
            if obj.cls.lookup("_pyroboros_frame") is True:
                return types.FrameType
            if obj.cls.lookup("_pyroboros_traceback") is True:
                return types.TracebackType
            if obj.cls.lookup("_pyroboros_code") is True:
                return types.CodeType
            return obj.cls
        if name in obj.dict:
            return obj.dict[name]
        if name in ("__cause__", "__context__") and \
                _is_exception_value(obj):
            return None
        if name == "__suppress_context__" and \
                _is_exception_value(obj):
            return False
        if name == "__traceback__" and _is_exception_value(obj):
            return _get_traceback(obj)
        if name == "with_traceback" and _is_exception_value(obj) \
                and class_value is _MISSING:
            def with_traceback(tb, _obj=obj):
                try:
                    return _set_traceback(_obj, tb)
                except TypeError as exc:
                    raise _Raise(exc)
            return with_traceback
        if name == "add_note" and _is_exception_value(obj) \
                and class_value is _MISSING:
            def add_note(note, _obj=obj):
                if not isinstance(note, str):
                    raise _Raise(TypeError(
                        "note must be a str, not %r"
                        % self._type_name(note)))
                notes = _obj.dict.get("__notes__")
                if notes is None:
                    _obj.dict["__notes__"] = [note]
                else:
                    notes.append(note)
                return None
            return add_note
        if class_value is not _MISSING:
            get = self._descriptor_method(class_value, "__get__")
            if get is not None:
                return self.call_value(get, [obj, obj.cls], {}, node)
            return self.bind_maybe(class_value, obj)
        payload_value = self._payload_attr(obj, name, node)
        if payload_value is not _MISSING:
            return payload_value
        if name in ("subgroup", "split", "derive") and \
                _is_group_value(obj):
            return self._group_method(obj, name)
        if name == "__init__" and _is_exception_value(obj):
            # BaseException.__init__ only records args; a
            # group's message/exceptions do not change.
            def exception_init(*a, **k):
                obj.dict["args"] = tuple(a)
                return None
            return exception_init
        if name == "__weakref__" and \
                self._weakref_supported(obj.cls):
            return None
        attr = self._object_attr(obj, name)
        if attr is not _MISSING:
            return attr
        self.error("AttributeError: %r object has no attribute %r"
                   % (obj.cls.name, name), node)

    def _get_attr_class(self, obj, name, node):
        if name == "__name__":
            return obj.name
        if name == "__qualname__":
            return obj.namespace.get("__qualname__", obj.name)
        if name == "__bases__":
            return tuple(base if base is OBJECT_CLASS
                         else _resolve_type(base)
                         for base in obj.bases)
        if name == "__base__":
            if not obj.bases:
                return None
            base = obj.bases[0]
            return base if base is OBJECT_CLASS \
                else _resolve_type(base)
        if name == "__mro__":
            return tuple(obj._full_mro)
        if name == "__dict__":
            return types.MappingProxyType(obj.namespace)
        if name == "__class__":
            return obj.metaclass if obj.metaclass is not None else type
        if name == "__type_params__":
            if "__type_params__" in obj.namespace:
                return obj.namespace["__type_params__"]
            return obj.type_params
        if name == "__orig_bases__":
            if "__orig_bases__" in obj.namespace:
                return obj.namespace["__orig_bases__"]
            if obj.orig_bases is not None:
                return obj.orig_bases
            self.error("AttributeError: type object %r has no "
                       "attribute '__orig_bases__'" % obj.name, node)
        if name == "__parameters__":
            if "__parameters__" in obj.namespace:
                return obj.namespace["__parameters__"]
            self.error("AttributeError: type object %r has no "
                       "attribute '__parameters__'" % obj.name, node)
        if name == "__abstractmethods__" and \
                obj.find(name) is _MISSING and any(
                    isinstance(cls, type) and
                    "__abstractmethods__" in cls.__dict__
                    for cls in obj._full_mro):
            return obj.abstract_methods()
        meta_value = _MISSING
        if obj.metaclass is not None:
            meta_value = obj.metaclass.find(name)
            if meta_value is not _MISSING and \
                    self._is_data_descriptor(meta_value):
                get = self._descriptor_method(meta_value, "__get__")
                if get is not None:
                    return self.call_value(get, [obj, obj.metaclass],
                                           {}, node)
                if isinstance(meta_value, _Property):
                    if meta_value.fget is None:
                        self.error("AttributeError: unreadable attribute",
                                   node)
                    return self.call_value(meta_value.fget, [obj], {},
                                           node)
        value = obj.find(name)
        if value is not _MISSING:
            if isinstance(value, _StaticMethod):
                return value.func
            if isinstance(value, _ClassMethod):
                return _BoundClassMethod(self, value.func, obj)
            if isinstance(value, _Property):
                return value
            get = self._descriptor_method(value, "__get__")
            if get is not None:
                return self.call_value(get, [None, obj], {}, node)
            return value
        if name in ("__reduce_ex__", "__reduce__", "__getstate__"):
            # object.__reduce_ex__/... unbound, like CPython's
            # method descriptors: P.__reduce_ex__(p, 4) works,
            # and a host base's own version (datetime's) must
            # not shadow the subclass-aware one.
            return self._object_special(name)
        if obj._host_base is not None and name not in (
                "__setattr__", "__delattr__", "__getattribute__"):
            # Inherited host attributes on the class itself:
            # MyDict.fromkeys (a classmethod returning a
            # MyDict), MyList.append (unbound, takes the
            # instance), MyInt.real (the descriptor).
            if name == "__new__":
                def host_new(cls_arg, *args, **kwargs):
                    instance = PyInstance(cls_arg)
                    if isinstance(cls_arg, PyClass) and \
                            cls_arg._host_base is not None:
                        instance.host_value = self._host_new(
                            cls_arg._host_base, list(args),
                            kwargs, node)
                    return instance
                return host_new
            for owner in obj._host_base.__mro__:
                if name not in owner.__dict__:
                    continue
                raw = owner.__dict__[name]
                if isinstance(raw, classmethod) or \
                        type(raw).__name__ == \
                        "classmethod_descriptor":
                    bound = getattr(owner, name)

                    def classmethod_call(*args, _bound=bound,
                                         **kwargs):
                        return self._wrap_payload_result(
                            obj, _bound(*args, **kwargs))
                    return classmethod_call
                if isinstance(raw, staticmethod):
                    return raw.__func__
                if type(raw).__name__ in (
                        "method_descriptor", "wrapper_descriptor"):
                    return _HostUnboundMethod(raw, owner, name)
                return raw
        if meta_value is not _MISSING:
            if isinstance(meta_value, _Property):
                if meta_value.fget is None:
                    self.error("AttributeError: unreadable attribute",
                               node)
                return self.call_value(meta_value.fget, [obj], {}, node)
            get = self._descriptor_method(meta_value, "__get__")
            if get is not None:
                return self.call_value(get, [obj, obj.metaclass], {},
                                       node)
            return self._bind_for_class(meta_value, obj)
        if name in ("subgroup", "split", "derive") and \
                obj.is_subclass_of(BASE_EXCEPTION_GROUP_CLASS):
            return lambda self_, *a, **k: \
                self._group_method(self_, name)(*a, **k)
        if name == "mro":
            return lambda: list(obj._full_mro)
        if name == "__subclasses__":
            return lambda: list(obj._subclasses)
        if obj.metaclass is not None:
            meta_getattr = obj.metaclass.find("__getattr__")
            if meta_getattr is not _MISSING:
                return self.call_value(
                    self._bind_for_class(meta_getattr, obj), [name], {},
                    node)
        special = self._object_special(name)
        if special is not None and obj is OBJECT_CLASS:
            return special
        if name in ("__eq__", "__ne__", "__hash__"):
            # Inherited from object when the class does not
            # define its own (an __eq__-only class has None in
            # its namespace, found above, like CPython).
            return self._object_special(name)
        if name == "__new__":
            return self._object_special("__new__")
        if name == "__annotations__":
            return {}
        if name == "__weakref__" and self._weakref_supported(obj):
            return member_descriptor("__weakref__", obj.name)
        attr = self._object_attr(obj, name, bound=False)
        if attr is not _MISSING:
            return attr
        self.error("AttributeError: type object %r has no attribute %r"
                   % (obj.name, name), node)

    def _get_attr_super(self, obj, name, node):
        instance = obj.instance
        if not isinstance(instance, (PyInstance, PyClass)):
            # super() inside a host-metaclass class (ABC, Enum, ...):
            # walk the real MRO of the host instance.
            mro = type(instance).__mro__
            start = 0
            for idx, klass in enumerate(mro):
                if klass is obj.cls:
                    start = idx + 1
                    break
            for klass in mro[start:]:
                if name in klass.__dict__:
                    value = klass.__dict__[name]
                    if isinstance(value, PyFunction):
                        return value.bind(instance)
                    get = getattr(value, "__get__", None)
                    if get is not None:
                        return get(instance, type(instance))
                    return value
            special = self._object_special(name)
            if special is not None:
                return lambda *a, **k: special(instance, *a, **k)
            self.error("AttributeError: 'super' object has no attribute "
                       "%r" % name, node)
        if isinstance(instance, PyInstance):
            # Walk the full MRO after obj.cls, interpreted and
            # host entries in order: super().__init__() in a
            # list subclass fills the payload, super().__new__
            # (cls, v) in an int subclass builds it, and a
            # plain interpreted base later in the MRO is found
            # after the host type, like CPython.
            full_mro = instance.cls._full_mro
            start = 0
            for idx, entry in enumerate(full_mro):
                if entry is obj.cls:
                    start = idx + 1
                    break
            if _is_group_value(instance) and name in (
                    "subgroup", "split", "derive", "message",
                    "exceptions") and not any(
                        isinstance(entry, PyClass) and
                        name in entry.namespace
                        for entry in full_mro[start:]):
                if name in ("subgroup", "split", "derive"):
                    return self._group_method(instance, name)
                return instance.dict.get(name)
            for entry in full_mro[start:]:
                if isinstance(entry, PyClass):
                    if name in entry.namespace:
                        value = entry.namespace[name]
                        if isinstance(value, _Property):
                            if value.fget is None:
                                self.error(
                                    "AttributeError: unreadable "
                                    "attribute", node)
                            return self.call_value(
                                value.fget, [instance], {}, node)
                        get = self._descriptor_method(value,
                                                      "__get__")
                        if get is not None:
                            return self.call_value(
                                get, [instance, instance.cls], {},
                                node)
                        return self.bind_maybe(value, instance)
                    if name in entry.own_slots:
                        descriptor = member_descriptor(
                            name, entry.name)
                        return descriptor.__get__(
                            instance, instance.cls)
                    continue
                if name not in entry.__dict__:
                    continue
                if name in ("__reduce_ex__", "__reduce__",
                            "__getstate__"):
                    # The object special below is subclass-aware;
                    # the host entry would reduce the payload.
                    continue
                raw = entry.__dict__[name]
                if name == "__new__":
                    def host_new(cls_arg, *args, **kwargs):
                        created = PyInstance(cls_arg)
                        if isinstance(cls_arg, PyClass) and \
                                cls_arg._host_base is not None:
                            created.host_value = self._host_new(
                                cls_arg._host_base, list(args),
                                kwargs, node)
                        return created
                    return host_new
                if instance.host_value is not _MISSING:
                    try:
                        return self._host_bound_attr(
                            instance, entry, raw, name, node)
                    except AttributeError:
                        continue
                if name == "__init__" and \
                        issubclass(entry, BaseException):
                    def exception_init(*args, **kwargs):
                        instance.dict["args"] = tuple(args)
                        return None
                    return exception_init
                if isinstance(raw, (classmethod, staticmethod)) or \
                        type(raw).__name__ == \
                        "classmethod_descriptor":
                    return getattr(entry, name)
                get = getattr(raw, "__get__", None)
                if get is not None:
                    try:
                        return get(instance, instance.cls)
                    except Exception:
                        continue
                return raw
            special = self._object_special(name)
            if special is not None:
                return lambda *a, **k: special(instance, *a, **k)
            self.error("AttributeError: 'super' object has no "
                       "attribute %r" % name, node)
        if isinstance(instance, PyClass) and \
                instance.metaclass is not None and \
                obj.cls in instance.metaclass.mro():
            mro = instance.metaclass.mro()
        elif isinstance(instance, PyClass):
            mro = instance.mro()
        else:
            mro = []
        start = 0
        for idx, cls in enumerate(mro):
            if cls is obj.cls:
                start = idx + 1
                break
        if isinstance(instance, PyInstance) and \
                _is_group_value(instance) and \
                not any(name in cls.namespace
                        for cls in mro[start:]):
            if name in ("subgroup", "split", "derive"):
                return self._group_method(instance, name)
            if name in ("message", "exceptions"):
                return instance.dict.get(name)
        for cls in mro[start:]:
            if name in cls.namespace:
                value = cls.namespace[name]
                if isinstance(instance, PyInstance):
                    if isinstance(value, _Property):
                        if value.fget is None:
                            self.error("AttributeError: unreadable "
                                       "attribute", node)
                        return self.call_value(value.fget, [instance],
                                               {}, node)
                    get = self._descriptor_method(value, "__get__")
                    if get is not None:
                        return self.call_value(get, [instance,
                                                     instance.cls],
                                               {}, node)
                    return self.bind_maybe(value, instance)
                return self._bind_for_class(value, instance)
            if name in cls.own_slots:
                descriptor = member_descriptor(name, cls.name)
                if isinstance(instance, PyInstance):
                    return descriptor.__get__(instance, instance.cls)
                return descriptor
        # type.__new__/__init__/__call__ via a metaclass super().
        for cls in mro:
            for base in cls.bases:
                if base is self.builtins.get("type") or \
                        _resolve_type(base) is type:
                    if name == "__call__":
                        target = instance
                        return lambda *a, **k: self._instantiate_raw(
                            target, list(a), k, node)
                    special = self._type_special(name)
                    if special is not None:
                        return special
                    if name == "__setattr__":
                        def type_setattr(cls_obj, attr, value):
                            cls_obj.namespace[attr] = value
                        return type_setattr
        # Host base class (e.g. Exception.__init__ via super()).
        for cls in mro:
            for base in cls.bases:
                base = _resolve_type(base)
                if isinstance(base, type) and hasattr(base, name):
                    if name == "__new__":
                        def host_new(cls_arg, *a, **k):
                            created = PyInstance(cls_arg)
                            if isinstance(cls_arg, PyClass) and \
                                    cls_arg._host_base is not None:
                                created.host_value = \
                                    self._host_new(
                                        cls_arg._host_base,
                                        list(a), k, node)
                            return created
                        return host_new
                    host_value = getattr(base, name)

                    def host_method(*a, _name=name, _value=host_value,
                                    _instance=instance, **k):
                        if _name == "__init__" and \
                                isinstance(_instance, PyInstance):
                            _instance.dict["args"] = tuple(a)
                            return None
                        return _value(*a, **k)

                    return host_method
        special = self._object_special(name)
        if special is not None:
            if isinstance(instance, PyInstance):
                return lambda *a, **k: special(instance, *a, **k)
            return special
        self.error("AttributeError: 'super' object has no attribute %r"
                   % name, node)

    def set_attr(self, obj, name, value, node):
        try:
            return self._set_attr(obj, name, value, node)
        except _Raise as exc:
            self._tag_attr_error(exc, obj, name)
            raise

    def _set_attr(self, obj, name, value, node):
        if (isinstance(obj, _FunctionCode) or (
                isinstance(obj, PyInstance)
                and obj.cls.lookup("_pyroboros_code") is True)) \
                and not name.startswith("_co_"):
            if name.startswith("co_") or name in (
                    "replace", "_pyroboros_code"):
                self.error("AttributeError: readonly attribute",
                           node)
            self.error(
                "AttributeError: 'code' object has no "
                "attribute %r" % name, node)
        if name == "__traceback__" and _is_exception_value(obj) \
                and not (isinstance(obj, PyInstance)
                         and obj.cls.find("__traceback__")
                         is not _MISSING):
            try:
                _set_traceback(obj, value)
            except TypeError as exc:
                raise _Raise(exc)
            return
        if isinstance(obj, PyInstance):
            hook = obj.cls.find("__setattr__")
            if hook is not _MISSING:
                self.call_value(self.bind_maybe(hook, obj), [name, value],
                                {}, node)
                return
            self._set_attr_default(obj, name, value, node)
            return
        if isinstance(obj, PyClass):
            if obj.metaclass is not None:
                hook = obj.metaclass.find("__setattr__")
                if hook is not _MISSING:
                    self.call_value(self._bind_for_class(hook, obj),
                                    [name, value], {}, node)
                    return
                meta_value = obj.metaclass.find(name)
                if meta_value is not _MISSING and \
                        self._is_data_descriptor(meta_value):
                    if isinstance(meta_value, _Property):
                        if meta_value.fset is None:
                            self.error("AttributeError: can't set "
                                       "attribute", node)
                        self.call_value(meta_value.fset, [obj, value],
                                        {}, node)
                        return
                    set_method = self._descriptor_method(meta_value,
                                                         "__set__")
                    if set_method is not None:
                        self.call_value(set_method, [obj, value], {},
                                        node)
                        return
            obj.namespace[name] = value
            if name == "__name__" and isinstance(value, str):
                obj.name = value
            if isinstance(value, PyFunction):
                value.owner_class = obj
            return
        if isinstance(obj, PyFunction):
            if obj.bound_self is not None:
                self.error(
                    "AttributeError: 'method' object has no "
                    "attribute %r" % name, node)
            if name in ("__name__", "__qualname__"):
                if not isinstance(value, str):
                    self.error(
                        "TypeError: %s must be set to a string "
                        "object" % name, node)
                if name == "__name__":
                    obj.name = value
                else:
                    obj.qualname = value
                return
            if name == "__doc__":
                obj.doc = value
                return
            if name == "__module__":
                obj.module_name = value
                return
            if name == "__type_params__":
                obj.type_params = value
                return
            if name == "__annotations__":
                if not isinstance(value, dict):
                    self.error(
                        "TypeError: __annotations__ must be set "
                        "to a dict object", node)
                obj.annotations = value
                return
            if name == "__defaults__":
                try:
                    _set_function_defaults(obj, value)
                except TypeError as exc:
                    raise _Raise(exc)
                return
            if name == "__kwdefaults__":
                try:
                    _set_function_kwdefaults(obj, value)
                except TypeError as exc:
                    raise _Raise(exc)
                return
            obj.__dict__[name] = value
            return
        if isinstance(obj, PyModule):
            obj.env.vars[name] = value
            return
        if name in ("__cause__", "__context__",
                    "__suppress_context__") and \
                _is_exception_value(obj):
            self._set_chain_attr(obj, name, value, node)
            return
        try:
            setattr(obj, name, value)
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def _set_chain_attr(self, obj, name, value, node):
        """e.__cause__/__context__/__suppress_context__ = ... with
        CPython's validation; setting __cause__ also suppresses
        the context display."""
        if name == "__suppress_context__":
            if not isinstance(value, bool):
                self.error("TypeError: attribute value type must "
                           "be bool", node)
            _set_suppress_context(obj, value)
            return
        if value is not None and not _is_exception_value(value):
            self.error("TypeError: exception %s must be None or "
                       "derive from BaseException"
                       % name[2:-2], node)
        _set_chain(obj, name, value)
        if name == "__cause__":
            _set_suppress_context(obj, True)

    def _set_attr_default(self, obj, name, value, node):
        class_value = obj.cls.find(name)
        if isinstance(class_value, _Property):
            if class_value.fset is None:
                self.error("AttributeError: can't set attribute", node)
            self.call_value(class_value.fset, [obj, value], {}, node)
            return
        if class_value is not _MISSING and \
                self._is_data_descriptor(class_value):
            set_method = self._descriptor_method(class_value, "__set__")
            if set_method is None:
                self.error("AttributeError: __set__", node)
            self.call_value(set_method, [obj, value], {}, node)
            return
        if class_value is _MISSING and \
                obj.host_value is not _MISSING and \
                obj.cls._host_base is not None:
            # A host data descriptor (int.real, datetime.year)
            # is readonly / set on the payload, never shadowed
            # by the instance dict.
            for owner in obj.cls._host_base.__mro__:
                if name in owner.__dict__:
                    raw = owner.__dict__[name]
                    if hasattr(raw, "__set__") or \
                            hasattr(raw, "__delete__"):
                        try:
                            setattr(obj.host_value, name, value)
                        except Exception as exc:
                            self._note_raised(exc)
                            raise _Raise(exc)
                        return
                    break
        if name in ("message", "exceptions") and \
                _is_group_value(obj):
            self.error("AttributeError: readonly attribute", node)
        if name in ("__cause__", "__context__",
                    "__suppress_context__") and \
                _is_exception_value(obj):
            self._set_chain_attr(obj, name, value, node)
            return
        if name == "__dict__":
            if obj.cls.has_dict and isinstance(value, dict):
                obj.dict = value
                return
            self.error("AttributeError: %r object has no attribute "
                       "'__dict__'" % obj.cls.name, node)
        if not obj.cls.has_dict and name not in obj.cls.all_slots():
            self.error("AttributeError: %r object has no attribute %r"
                       % (obj.cls.name, name), node)
        obj.dict[name] = value

    def del_attr(self, obj, name, node, use_hook=True):
        try:
            return self._del_attr(obj, name, node, use_hook)
        except _Raise as exc:
            self._tag_attr_error(exc, obj, name)
            raise

    def _del_attr(self, obj, name, node, use_hook=True):
        if (isinstance(obj, _FunctionCode) or (
                isinstance(obj, PyInstance)
                and obj.cls.lookup("_pyroboros_code") is True)) \
                and not name.startswith("_co_"):
            if name.startswith("co_") or name in (
                    "replace", "_pyroboros_code"):
                self.error("AttributeError: readonly attribute",
                           node)
            self.error(
                "AttributeError: 'code' object has no "
                "attribute %r" % name, node)
        if isinstance(obj, PyInstance):
            if use_hook:
                hook = obj.cls.find("__delattr__")
                if hook is not _MISSING:
                    self.call_value(self.bind_maybe(hook, obj), [name],
                                    {}, node)
                    return
            class_value = obj.cls.find(name)
            if isinstance(class_value, _Property):
                if class_value.fdel is None:
                    self.error("AttributeError: can't delete attribute",
                               node)
                self.call_value(class_value.fdel, [obj], {}, node)
                return
            if class_value is not _MISSING and \
                    self._is_data_descriptor(class_value):
                delete_method = self._descriptor_method(class_value,
                                                        "__delete__")
                if delete_method is None:
                    self.error("AttributeError: __delete__", node)
                self.call_value(delete_method, [obj], {}, node)
                return
            if name in ("message", "exceptions") and \
                    _is_group_value(obj):
                self.error("AttributeError: readonly attribute",
                           node)
            if name in obj.dict and \
                    (obj.cls.has_dict or name in obj.cls.all_slots()):
                del obj.dict[name]
                return
            if class_value is _MISSING and \
                    obj.host_value is not _MISSING and \
                    obj.cls._host_base is not None:
                for owner in obj.cls._host_base.__mro__:
                    if name in owner.__dict__:
                        raw = owner.__dict__[name]
                        if hasattr(raw, "__set__") or \
                                hasattr(raw, "__delete__"):
                            try:
                                delattr(obj.host_value, name)
                            except Exception as exc:
                                self._note_raised(exc)
                                raise _Raise(exc)
                            return
                        break
            self.error("AttributeError: %r object has no attribute %r"
                       % (obj.cls.name, name), node)
        if isinstance(obj, PyClass):
            if obj.metaclass is not None:
                hook = obj.metaclass.find("__delattr__")
                if hook is not _MISSING:
                    self.call_value(self._bind_for_class(hook, obj),
                                    [name], {}, node)
                    return
            if name in obj.namespace:
                del obj.namespace[name]
                return
            self.error("AttributeError: type object %r has no attribute "
                       "%r" % (obj.name, name), node)
        if isinstance(obj, PyFunction):
            if obj.bound_self is not None:
                self.error(
                    "AttributeError: 'method' object has no "
                    "attribute %r" % name, node)
            if name == "__doc__":
                obj.doc = None
                return
            if name in obj.__dict__:
                del obj.__dict__[name]
                return
            self.error(
                "AttributeError: 'function' object has no "
                "attribute %r" % name, node)
        if isinstance(obj, PyModule):
            if name in obj.env.vars:
                del obj.env.vars[name]
                return
            self.error("AttributeError: module %r has no attribute %r"
                       % (obj.name, name), node)
        try:
            delattr(obj, name)
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def _dict_update(self, target, value, node):
        """target.update(value) for dict displays / **kwargs:
        a dict-subclass payload updates directly, any other
        mapping goes through its keys() protocol, like
        CPython."""
        payload = _payload(value)
        if isinstance(payload, dict):
            target.update(payload)
            return
        if isinstance(value, PyInstance):
            keys = value.cls.lookup("keys")
            if keys is not None:
                for key in self.iterate(self.call_value(
                        self.bind_maybe(keys, value), [], {}, node),
                        node):
                    target[key] = self.get_item(value, key, node)
                return
        target.update(value)

    def _index_value(self, value, node):
        """value as a host index: a payload instance becomes
        its payload, an interpreted __index__ is called and
        validated, anything else passes through for the host
        operation to reject with its own message."""
        payload = _payload(value)
        if payload is not _MISSING:
            return payload
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__index__")
            if method is not None:
                result = self.call_value(
                    self.bind_maybe(method, value), [], {}, node)
                result = _unwrap(result)
                if not isinstance(result, int):
                    self.error(
                        "TypeError: __index__ returned non-int "
                        "(type %s)" % type(result).__name__, node)
                return int(result)
        return value

    def _index_key(self, obj, key, node):
        """A subscript key for a host sequence: payload /
        __index__ keys become plain ints and slice bounds
        likewise, while mapping keys stay the objects they
        are (identity and interpreted __hash__/__eq__ apply)."""
        if isinstance(key, slice):
            return slice(
                None if key.start is None else
                self._index_value(key.start, node),
                None if key.stop is None else
                self._index_value(key.stop, node),
                None if key.step is None else
                self._index_value(key.step, node))
        if isinstance(obj, (list, tuple, str, bytes, bytearray,
                            range)):
            return self._index_value(key, node)
        return key

    def _normalize_generic_key(self, key):
        if isinstance(key, tuple):
            return tuple(self._normalize_generic_key(item)
                         for item in key)
        return _resolve_type(key)

    def get_item(self, obj, key, node):
        if isinstance(obj, PyClass):
            # C[int] goes through __class_getitem__, which CPython
            # treats as an implicit classmethod.  A generic class
            # (or a subclass of one, through typing.Generic) gets
            # a generic alias instead, with CPython's argument
            # count check against __parameters__.
            method = obj.find("__class_getitem__")
            if method is not _MISSING:
                if isinstance(method, _StaticMethod):
                    return self.call_value(method.func, [key], {},
                                           node)
                return self.call_value(
                    self._bind_for_class(method, obj), [key], {},
                    node)
            parameters = obj.namespace.get("__parameters__")
            if parameters is None and obj.type_params:
                parameters = obj.type_params
            if parameters is not None or \
                    _host_typing.Generic in obj._full_mro:
                expected = len(parameters) if parameters else 0
                actual = len(key) if isinstance(key, tuple) else 1
                if expected and actual != expected:
                    self.error(
                        "TypeError: Too %s arguments for %r; "
                        "actual %d, expected %d"
                        % ("many" if actual > expected else "few",
                           obj, actual, expected), node)
                return _PyGenericAlias(
                    obj, self._normalize_generic_key(key))
            self.error("TypeError: type %r is not subscriptable"
                       % obj.name, node)
        resolved = _resolve_type(obj)
        if resolved is not obj:
            # list[int] and friends: the builtin type wrappers
            # subscript like the host types they stand for.
            if any(resolved is kind for kind in
                   (list, tuple, dict, set, type)):
                normalized = self._normalize_generic_key(key)
                flat = normalized if isinstance(normalized, tuple) \
                    else (normalized,)
                if any(isinstance(item, (PyClass, PyInstance)) or
                       getattr(item, "_pyroboros_type_param",
                               False) is True
                       for item in flat):
                    # An interpreted class/type parameter in the
                    # arguments: our alias reprs it the CPython
                    # way (list[__main__.C], list[T] nested).
                    return _PyGenericAlias(resolved, normalized)
                return types.GenericAlias(resolved, normalized)
            self.error("TypeError: type %r is not subscriptable"
                       % resolved.__name__, node)
        if isinstance(obj, PyInstance):
            method = obj.cls.lookup("__getitem__")
            if method is not None:
                return self.call_value(self.bind_maybe(method, obj), [key],
                                       {}, node)
            payload = _payload(obj)
            if payload is not _MISSING:
                try:
                    return payload[self._index_key(payload, key,
                                                   node)]
                except KeyError:
                    missing = obj.cls.lookup("__missing__")
                    if missing is not None and \
                            isinstance(payload, dict):
                        return self.call_value(
                            self.bind_maybe(missing, obj), [key],
                            {}, node)
                    raise _Raise(KeyError(key))
                except _Raise:
                    raise
                except Exception as exc:
                    self._note_raised(exc)
                    raise _Raise(exc)
            self.error("TypeError: %r object is not subscriptable"
                       % obj.cls.name, node)
        try:
            return obj[self._index_key(obj, key, node)]
        except _Raise:
            # Dict/set lookup through an interpreted
            # __hash__/__eq__ that raised.
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def set_item(self, obj, key, value, node):
        if isinstance(obj, PyInstance):
            method = obj.cls.lookup("__setitem__")
            if method is not None:
                self.call_value(self.bind_maybe(method, obj), [key, value],
                                {}, node)
                return
            payload = _payload(obj)
            if payload is not _MISSING:
                try:
                    payload[self._index_key(payload, key, node)] = \
                        value
                    return
                except _Raise:
                    raise
                except Exception as exc:
                    self._note_raised(exc)
                    raise _Raise(exc)
            self.error("TypeError: %r object does not support item "
                       "assignment" % obj.cls.name, node)
        try:
            obj[self._index_key(obj, key, node)] = value
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def iterate(self, value, node):
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__iter__")
            if method is not None:
                iterator = self.call_value(self.bind_maybe(method, value),
                                           [], {}, node)
                return _PyIterator(self, iterator, node)
            payload = _payload(value)
            if payload is not _MISSING:
                # The host type's iterator over the payload
                # itself, so mutations through the instance
                # are seen exactly like CPython.
                try:
                    return iter(payload)
                except TypeError:
                    self.error("TypeError: %r object is not "
                               "iterable" % value.cls.name, node)
            getitem = value.cls.lookup("__getitem__")
            if getitem is not None:
                items = []
                index = 0
                while True:
                    try:
                        items.append(self.call_value(
                            self.bind_maybe(getitem, value), [index], {},
                            node))
                    except _Raise as exc:
                        if isinstance(exc.value, IndexError):
                            break
                        raise
                    index += 1
                return iter(items)
            self.error("TypeError: %r object is not iterable"
                       % value.cls.name, node)
        try:
            return iter(value)
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    # -- string conversion ------------------------------------------------------------
    def to_str(self, value):
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__str__")
            if method is not None:
                return self.call_value(self.bind_maybe(method, value), [],
                                       {}, None)
            # BaseException.__str__ (args / group message) wins
            # over a custom __repr__, like CPython; only plain
            # objects fall back to __repr__ for str().
            if _is_group_value(value):
                count = len(_group_exceptions(value))
                return "%s (%d sub-exception%s)" % (
                    _group_message(value), count,
                    "" if count == 1 else "s")
            if _is_exception_value(value):
                args = value.dict.get("args", ())
                if len(args) == 1:
                    return self.to_str(args[0])
                if args:
                    return self.container_repr(args)
                return ""
            payload = _payload(value)
            if isinstance(payload, str):
                # str.__str__ returns the value itself, even
                # when the subclass overrides __repr__.
                return payload
            method = value.cls.lookup("__repr__")
            if method is not None:
                return self.call_value(self.bind_maybe(method, value),
                                       [], {}, None)
            if payload is not _MISSING:
                if type(payload) is set:
                    return self.to_repr(value)
                if type(payload) in (list, tuple, dict):
                    return self.container_repr(payload)
                return _payload_text(value, str(payload))
            if value.dict.get("args"):
                args = value.dict["args"]
                return self.to_str(args[0]) if len(args) == 1 \
                    else self.container_repr(args)
            return "<%s object>" % value.cls.name
        if isinstance(value, PyClass):
            return repr(value)
        if isinstance(value, PyFunction):
            return "<function %s>" % value.name
        if type(value) in (list, tuple, dict, set, frozenset):
            return self.container_repr(value)
        resolved = _resolve_type(value)
        if resolved is not value:
            return "<class '%s'>" % resolved.__name__
        return str(value)

    def to_repr(self, value):
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__repr__")
            if method is not None:
                return self.call_value(self.bind_maybe(method, value), [],
                                       {}, None)
            if _is_group_value(value):
                return "%s(%r, [%s])" % (
                    value.cls.name, _group_message(value),
                    ", ".join(self.to_repr(item)
                              for item in _group_exceptions(value)))
            if _is_exception_value(value):
                return "%s(%s)" % (
                    value.cls.name,
                    ", ".join(self.to_repr(arg) for arg in
                              value.dict.get("args", ())))
            payload = _payload(value)
            if payload is not _MISSING:
                if type(payload) is set:
                    # A set subclass reprs with its name.
                    if not payload:
                        return value.cls.name + "()"
                    return "%s(%s)" % (
                        value.cls.name,
                        self.container_repr(payload))
                if type(payload) in (list, tuple, dict):
                    return self.container_repr(payload)
                return _payload_text(value, repr(payload))
            return "<%s object>" % value.cls.name
        if type(value) in (list, tuple, dict, set, frozenset):
            return self.container_repr(value)
        resolved = _resolve_type(value)
        if resolved is not value:
            return "<class '%s'>" % resolved.__name__
        return repr(value)

    def format_value(self, value, spec):
        """format(value, spec) / f"{value:spec}": an interpreted
        __format__ wins, a host-type subclass formats through
        its payload (f"{MyInt(5):03d}" == "005"), everything
        else is the host format()."""
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__format__")
            if method is not None:
                result = self.call_value(
                    self.bind_maybe(method, value), [spec], {},
                    None)
                if not isinstance(result, str):
                    self.error(
                        "TypeError: __format__ must return a str, "
                        "not %s" % type(result).__name__, None)
                return result
            payload = _payload(value)
            if payload is not _MISSING:
                try:
                    return format(payload, spec)
                except Exception as exc:
                    self._note_raised(exc)
                    raise _Raise(exc)
        try:
            return format(value, spec)
        except _Raise:
            raise
        except Exception as exc:
            self._note_raised(exc)
            raise _Raise(exc)

    def container_repr(self, value):
        # A container that (transitively) contains itself prints
        # a placeholder for the inner occurrence, like CPython:
        # x = []; x.append(x); repr(x) == "[[...]]".  The guard
        # is per-thread and spans interpreted __repr__ calls, so
        # a list holding an object whose __repr__ shows the list
        # again is covered too.  Sibling occurrences are not
        # affected: the id leaves the set when the outer repr
        # finishes.
        active = getattr(self._tls, "repr_active", None)
        if active is None:
            active = set()
            self._tls.repr_active = active
        if id(value) in active:
            if isinstance(value, list):
                return "[...]"
            if isinstance(value, tuple):
                return "(...)"
            return "{...}"
        active.add(id(value))
        try:
            if isinstance(value, list):
                # List comprehensions, not genexps: at the
                # nested self-hosting level a genexp element
                # runs on its own thread, where the per-thread
                # repr guard above would not see this container.
                return "[" + ", ".join([self.to_repr(v)
                                        for v in value]) + "]"
            if isinstance(value, tuple):
                inner = ", ".join([self.to_repr(v) for v in value])
                if len(value) == 1:
                    inner += ","
                return "(" + inner + ")"
            if isinstance(value, dict):
                return "{" + ", ".join([
                    "%s: %s" % (self.to_repr(k), self.to_repr(v))
                    for k, v in value.items()]) + "}"
            if isinstance(value, (set, frozenset)):
                if not value:
                    return "set()" if isinstance(value, set) \
                        else "frozenset()"
                inner = "{" + ", ".join([self.to_repr(v)
                                         for v in value]) + "}"
                return inner if isinstance(value, set) \
                    else "frozenset(%s)" % inner
            return repr(value)
        finally:
            active.discard(id(value))

    # -- dataclasses ------------------------------------------------------------
    # Implemented against the interpreted object model because the
    # host dataclasses module rejects interpreted classes.  The
    # module factory below is what `import dataclasses` returns.

    def _dc_is_classvar(self, annotation):
        if isinstance(annotation, str):
            return annotation.startswith("ClassVar") or \
                annotation.startswith("typing.ClassVar")
        shown = repr(annotation)
        return shown == "typing.ClassVar" or \
            shown.startswith("typing.ClassVar[")

    def _dc_is_initvar(self, annotation):
        if isinstance(annotation, InitVar) or annotation is InitVar:
            return True
        if isinstance(annotation, str):
            return annotation in ("InitVar", "dataclasses.InitVar") or \
                annotation.startswith("InitVar[") or \
                annotation.startswith("dataclasses.InitVar[")
        return False

    def _dc_callable(self, value):
        if isinstance(value, (PyFunction, PyClass, _GeneratedMethod)):
            return True
        if isinstance(value, PyInstance):
            return value.cls.lookup("__call__") is not None
        return callable(value)

    def _dc_collect_fields(self, cls, kw_only):
        fields = {}
        for base in reversed(cls.mro()[1:]):
            stored = base.namespace.get("__dataclass_fields__")
            if stored:
                for name, field in stored.items():
                    fields[name] = field
        annotations = cls.namespace.get("__annotations__", {})
        seen_kw_only = kw_only
        for name, annotation in annotations.items():
            if annotation is _KW_ONLY:
                seen_kw_only = True
                continue
            if self._dc_is_classvar(annotation):
                fields.pop(name, None)
                continue
            # getattr semantics: an inherited default still counts
            # when a subclass re-annotates the field.
            default = cls.find(name)
            if default is _MISSING:
                default = _MISSING
            if isinstance(default, Field):
                field = Field(
                    default=default.default,
                    default_factory=default.default_factory,
                    init=default.init, repr=default.repr,
                    hash=default.hash, compare=default.compare,
                    metadata=dict(default.metadata),
                    kw_only=default.kw_only)
            else:
                if isinstance(default, (list, dict, set)):
                    raise _Raise(ValueError(
                        "mutable default %r for field %s is not "
                        "allowed: use default_factory"
                        % (type(default), name)))
                field = Field(default=default)
            field.name = name
            field.type = _resolve_type(annotation)
            field._field_type = "_FIELD_INITVAR" \
                if self._dc_is_initvar(annotation) else "_FIELD"
            if field.kw_only is None:
                field.kw_only = seen_kw_only
            if field.default_factory is not _MISSING and \
                    not self._dc_callable(field.default_factory):
                raise _Raise(TypeError(
                    "field %s: default_factory must be a "
                    "zero-argument callable" % name))
            fields[name] = field
        return list(fields.values())

    def _dc_compare_values(self, op, left, right):
        for a, b in zip(left, right):
            if not self.compare("==", a, b, None):
                if op == "==":
                    return False
                if op == "!=":
                    return True
                return self.compare(op, a, b, None)
        return op in ("==", "<=", ">=")

    def _dc_missing_message(self, cls, kind, names):
        quoted = ["%r" % name for name in names]
        if len(quoted) == 1:
            listing = quoted[0]
        elif len(quoted) == 2:
            listing = quoted[0] + " and " + quoted[1]
        else:
            listing = ", ".join(quoted[:-1]) + ", and " + quoted[-1]
        return ("%s.__init__() missing %d required %s argument%s: %s"
                % (cls.name, len(names), kind,
                   "" if len(names) == 1 else "s", listing))

    def _dc_process(self, cls, init, repr_, eq, order, unsafe_hash,
                    frozen, match_args, kw_only, slots):
        interp = self
        if order and not eq:
            raise _Raise(ValueError("eq must be true if order is true"))
        for base in cls.mro()[1:]:
            params = base.namespace.get("__dataclass_params__")
            if params is not None:
                if params.frozen != frozen:
                    raise _Raise(TypeError(
                        "cannot inherit %s dataclass from a %s one"
                        % ("frozen" if frozen else "non-frozen",
                           "frozen" if params.frozen else "non-frozen")))
                break
        if slots and "__slots__" in cls.namespace:
            raise _Raise(TypeError(
                "%s already specifies __slots__" % cls.name))
        if frozen:
            for name in ("__setattr__", "__delattr__"):
                if name in cls.namespace:
                    raise _Raise(TypeError(
                        "Cannot overwrite attribute %s in class %s"
                        % (name, cls.name)))
        if order:
            for name in ("__lt__", "__le__", "__gt__", "__ge__"):
                if name in cls.namespace:
                    raise _Raise(TypeError(
                        "Cannot overwrite attribute %s in class %s. "
                        "Consider using functools.total_ordering"
                        % (name, cls.name)))
        fields = self._dc_collect_fields(cls, kw_only)
        seen_default = False
        for field in fields:
            if not field.init or field.kw_only:
                continue
            if field.default is _MISSING and \
                    field.default_factory is _MISSING:
                if seen_default:
                    raise _Raise(TypeError(
                        "non-default argument %r follows default "
                        "argument" % field.name))
            else:
                seen_default = True
        real_fields = [f for f in fields
                       if f._field_type == "_FIELD"]
        init_fields = [f for f in fields if f.init]
        positional = [f for f in init_fields if not f.kw_only]
        has_post_init = cls.find("__post_init__") is not _MISSING

        if init and "__init__" not in cls.namespace:
            def dc_init(self_obj, *args, **kwargs):
                if len(args) > len(positional):
                    required = len([f for f in positional
                                    if f.default is _MISSING and
                                    f.default_factory is _MISSING])
                    if required < len(positional):
                        takes = "from %d to %d" % (
                            required + 1, len(positional) + 1)
                    else:
                        takes = "%d" % (len(positional) + 1)
                    raise _Raise(TypeError(
                        "%s.__init__() takes %s positional "
                        "argument%s but %d were given"
                        % (cls.name, takes,
                           "" if len(positional) == 0 else "s",
                           len(args) + 1)))
                values = {}
                for field, value in zip(positional, args):
                    values[field.name] = value
                for name in list(kwargs.keys()):
                    if name in values:
                        raise _Raise(TypeError(
                            "%s.__init__() got multiple values for "
                            "argument %r" % (cls.name, name)))
                init_names = [f.name for f in init_fields]
                for name in kwargs:
                    if name not in init_names:
                        raise _Raise(TypeError(
                            "%s.__init__() got an unexpected keyword "
                            "argument %r" % (cls.name, name)))
                values.update(kwargs)
                missing_pos = []
                missing_kw = []
                for field in init_fields:
                    if field.name in values:
                        continue
                    if field.default_factory is not _MISSING:
                        values[field.name] = interp.call_value(
                            field.default_factory, [], {}, None)
                    elif field.default is not _MISSING:
                        values[field.name] = field.default
                    elif field.kw_only:
                        missing_kw.append(field.name)
                    else:
                        missing_pos.append(field.name)
                if missing_pos:
                    raise _Raise(TypeError(interp._dc_missing_message(
                        cls, "positional", missing_pos)))
                if missing_kw:
                    raise _Raise(TypeError(interp._dc_missing_message(
                        cls, "keyword-only", missing_kw)))
                for field in fields:
                    if field._field_type == "_FIELD_INITVAR":
                        continue
                    if field.init:
                        value = values[field.name]
                    elif field.default_factory is not _MISSING:
                        value = interp.call_value(
                            field.default_factory, [], {}, None)
                    else:
                        continue
                    if frozen:
                        interp._set_attr_default(
                            self_obj, field.name, value, None)
                    else:
                        interp.set_attr(
                            self_obj, field.name, value, None)
                if has_post_init:
                    initvars = [values[f.name] for f in fields
                                if f._field_type == "_FIELD_INITVAR"
                                and f.init]
                    post_init = interp.get_attr(
                        self_obj, "__post_init__", None)
                    interp.call_value(post_init, initvars, {}, None)

            dc_params = [("self", "POSITIONAL_OR_KEYWORD",
                          _MISSING, _MISSING)]
            for field in init_fields:
                if field.default_factory is not _MISSING:
                    dc_default = importlib.import_module(
                        "dataclasses")._HAS_DEFAULT_FACTORY
                else:
                    dc_default = field.default
                dc_params.append((
                    field.name,
                    "KEYWORD_ONLY" if field.kw_only
                    else "POSITIONAL_OR_KEYWORD",
                    dc_default, field.type))
            cls.namespace["__init__"] = _GeneratedMethod(
                dc_init, "__init__",
                signature=(dc_params, None))

        if repr_ and "__repr__" not in cls.namespace:
            repr_names = [f.name for f in real_fields if f.repr]

            def dc_repr(self_obj):
                active = getattr(interp, "_dc_repr_active", None)
                if active is None:
                    active = set()
                    interp._dc_repr_active = active
                if id(self_obj) in active:
                    return "..."
                active.add(id(self_obj))
                try:
                    parts = ["%s=%s" % (
                        name, interp.to_repr(interp.get_attr(
                            self_obj, name, None)))
                        for name in repr_names]
                finally:
                    active.discard(id(self_obj))
                return "%s(%s)" % (
                    self_obj.cls.namespace.get(
                        "__qualname__", self_obj.cls.name),
                    ", ".join(parts))

            cls.namespace["__repr__"] = _GeneratedMethod(
                dc_repr, "__repr__")

        compare_names = [f.name for f in real_fields if f.compare]
        if eq and "__eq__" not in cls.namespace:
            def dc_eq(self_obj, other):
                if not isinstance(other, PyInstance) or \
                        other.cls is not self_obj.cls:
                    return NotImplemented
                return interp._dc_compare_values(
                    "==",
                    [interp.get_attr(self_obj, name, None)
                     for name in compare_names],
                    [interp.get_attr(other, name, None)
                     for name in compare_names])

            cls.namespace["__eq__"] = _GeneratedMethod(dc_eq, "__eq__")

        if order:
            for op, dunder in (("<", "__lt__"), ("<=", "__le__"),
                               (">", "__gt__"), (">=", "__ge__")):
                def make_order(op=op):
                    def dc_order(self_obj, other):
                        if not isinstance(other, PyInstance) or \
                                other.cls is not self_obj.cls:
                            return NotImplemented
                        return interp._dc_compare_values(
                            op,
                            [interp.get_attr(self_obj, name, None)
                             for name in compare_names],
                            [interp.get_attr(other, name, None)
                             for name in compare_names])
                    return dc_order

                cls.namespace[dunder] = _GeneratedMethod(
                    make_order(), dunder)

        # An implied __hash__ = None (from defining __eq__) is
        # not an explicit one: frozen/unsafe_hash may replace
        # it, while overwriting an explicit __hash__ with
        # unsafe_hash is CPython's TypeError.
        explicit_hash = "__hash__" in cls.namespace and \
            not getattr(cls, "_hash_implied_none", False)
        if unsafe_hash and explicit_hash:
            raise _Raise(TypeError(
                "Cannot overwrite attribute __hash__ in class %s"
                % cls.name))
        if not explicit_hash:
            if unsafe_hash or (eq and frozen):
                hash_names = [
                    f.name for f in real_fields
                    if f.hash or (f.hash is None and f.compare)]

                def dc_hash(self_obj):
                    return hash(tuple(
                        interp.hash_value(interp.get_attr(
                            self_obj, name, None))
                        for name in hash_names))

                cls.namespace["__hash__"] = _GeneratedMethod(
                    dc_hash, "__hash__")
                cls._hash_implied_none = False
            elif eq:
                cls.namespace["__hash__"] = None
                cls._hash_implied_none = False

        if frozen:
            def dc_setattr(self_obj, name, value):
                raise _Raise(FrozenInstanceError(
                    "cannot assign to field %r" % name))

            def dc_delattr(self_obj, name):
                raise _Raise(FrozenInstanceError(
                    "cannot delete field %r" % name))

            cls.namespace["__setattr__"] = _GeneratedMethod(
                dc_setattr, "__setattr__")
            cls.namespace["__delattr__"] = _GeneratedMethod(
                dc_delattr, "__delattr__")

        if frozen and slots:
            # Like CPython: a frozen slots dataclass gets a
            # generated __getstate__/__setstate__ pair (state is
            # the list of field values), because the frozen
            # __setattr__ would otherwise block copy/pickle from
            # restoring the slots.  Each half is generated even
            # when the class defines the other.
            state_names = [f.name for f in real_fields]
            if "__getstate__" not in cls.namespace:
                def dc_getstate(self_obj):
                    return [interp.get_attr(self_obj, name, None)
                            for name in state_names]

                cls.namespace["__getstate__"] = _GeneratedMethod(
                    dc_getstate, "__getstate__")
            if "__setstate__" not in cls.namespace:
                def dc_setstate(self_obj, state):
                    for name, value in zip(state_names, state):
                        interp._set_attr_default(
                            self_obj, name, value, None)

                cls.namespace["__setstate__"] = _GeneratedMethod(
                    dc_setstate, "__setstate__")

        for field in fields:
            if slots or field._field_type == "_FIELD_INITVAR":
                cls.namespace.pop(field.name, None)
            elif field.default is not _MISSING:
                cls.namespace[field.name] = field.default
            else:
                cls.namespace.pop(field.name, None)
        if slots:
            base_has_dict = False
            for base in cls.mro()[1:]:
                if base is not OBJECT_CLASS and base.has_dict:
                    base_has_dict = True
            for base in cls.bases:
                resolved = _resolve_type(base)
                if isinstance(resolved, type):
                    for klass in resolved.__mro__:
                        if "__dict__" in klass.__dict__:
                            base_has_dict = True
            # Only fields not already slotted by a base get a
            # slot here, like CPython (T.__slots__ == ('z',)
            # when x/y come from the base), which also makes
            # the __getstate__ slot order match.
            base_slots = set()
            for base in cls.mro()[1:]:
                base_slots.update(base.own_slots)
            cls.own_slots = [f.name for f in real_fields
                             if f.name not in base_slots]
            for slot in cls.own_slots:
                cls.namespace[slot] = member_descriptor(
                    slot, cls.name)
            cls.namespace["__slots__"] = tuple(cls.own_slots)
            cls.has_dict = base_has_dict
        cls.namespace["__dataclass_fields__"] = {
            f.name: f for f in fields}
        cls.namespace["__dataclass_params__"] = _DataclassParams(
            init, repr_, eq, order, unsafe_hash, frozen)
        if match_args:
            cls.namespace["__match_args__"] = tuple(
                f.name for f in init_fields if not f.kw_only)
        for value in cls.namespace.values():
            if isinstance(value, _GeneratedMethod):
                value.__qualname__ = "%s.%s" % (
                    cls.namespace.get("__qualname__", cls.name),
                    value.name)
        return cls

    def _dataclasses_module(self):
        interp = self

        def dataclass(_cls=None, *, init=True, repr=True, eq=True,
                      order=False, unsafe_hash=False, frozen=False,
                      match_args=True, kw_only=False, slots=False,
                      weakref_slot=False):
            def wrap(cls):
                if isinstance(cls, type):
                    # A real host class: the real module handles it.
                    host = importlib.import_module("dataclasses")
                    return host.dataclass(
                        init=init, repr=repr, eq=eq, order=order,
                        unsafe_hash=unsafe_hash, frozen=frozen,
                        match_args=match_args, kw_only=kw_only,
                        slots=slots, weakref_slot=weakref_slot)(cls)
                if not isinstance(cls, PyClass):
                    raise _Raise(TypeError(
                        "dataclass() should be called on a class"))
                if weakref_slot and not slots:
                    raise _Raise(ValueError(
                        "weakref_slot is True but slots is False"))
                return interp._dc_process(
                    cls, init, repr, eq, order, unsafe_hash, frozen,
                    match_args, kw_only, slots)

            if _cls is None:
                return wrap
            return wrap(_cls)

        def field(*, default=_MISSING, default_factory=_MISSING,
                  init=True, repr=True, hash=None, compare=True,
                  metadata=None, kw_only=None):
            if default is not _MISSING and \
                    default_factory is not _MISSING:
                raise _Raise(ValueError(
                    "cannot specify both default and default_factory"))
            return Field(default=default,
                         default_factory=default_factory, init=init,
                         repr=repr, hash=hash, compare=compare,
                         metadata=metadata, kw_only=kw_only)

        def is_dataclass(obj):
            if isinstance(obj, PyClass):
                return any("__dataclass_fields__" in base.namespace
                           for base in obj.mro())
            if isinstance(obj, PyInstance):
                return is_dataclass(obj.cls)
            return hasattr(obj, "__dataclass_fields__") or \
                hasattr(type(obj), "__dataclass_fields__")

        def stored_fields(obj):
            cls = obj if isinstance(obj, PyClass) else obj.cls
            for base in cls.mro():
                if "__dataclass_fields__" in base.namespace:
                    return list(
                        base.namespace["__dataclass_fields__"].values())
            return None

        def fields(obj):
            if isinstance(obj, (PyClass, PyInstance)):
                stored = stored_fields(obj)
                if stored is None:
                    raise _Raise(TypeError(
                        "must be called with a dataclass type or "
                        "instance"))
                return tuple(f for f in stored
                             if f._field_type == "_FIELD")
            host = importlib.import_module("dataclasses")
            try:
                return host.fields(obj)
            except TypeError as exc:
                raise _Raise(exc)

        def asdict(obj, *, dict_factory=dict):
            def recurse(value):
                if isinstance(value, PyInstance) and \
                        is_dataclass(value):
                    pairs = [(f.name, recurse(interp.get_attr(
                        value, f.name, None)))
                        for f in stored_fields(value)
                        if f._field_type == "_FIELD"]
                    return interp.call_value(
                        dict_factory, [pairs], {}, None)
                if isinstance(value, list):
                    return [recurse(item) for item in value]
                if isinstance(value, tuple):
                    return tuple(recurse(item) for item in value)
                if isinstance(value, dict):
                    return {recurse(k): recurse(v)
                            for k, v in value.items()}
                return value

            if isinstance(obj, PyInstance) and is_dataclass(obj):
                return recurse(obj)
            if is_dataclass(obj):
                host = importlib.import_module("dataclasses")
                return host.asdict(obj, dict_factory=dict_factory)
            raise _Raise(TypeError(
                "asdict() should be called on dataclass instances"))

        def astuple(obj, *, tuple_factory=tuple):
            def recurse(value):
                if isinstance(value, PyInstance) and \
                        is_dataclass(value):
                    items = [recurse(interp.get_attr(
                        value, f.name, None))
                        for f in stored_fields(value)
                        if f._field_type == "_FIELD"]
                    return interp.call_value(
                        tuple_factory, [items], {}, None)
                if isinstance(value, list):
                    return [recurse(item) for item in value]
                if isinstance(value, tuple):
                    return tuple(recurse(item) for item in value)
                if isinstance(value, dict):
                    return {recurse(k): recurse(v)
                            for k, v in value.items()}
                return value

            if isinstance(obj, PyInstance) and is_dataclass(obj):
                return recurse(obj)
            if is_dataclass(obj):
                host = importlib.import_module("dataclasses")
                return host.astuple(obj, tuple_factory=tuple_factory)
            raise _Raise(TypeError(
                "astuple() should be called on dataclass instances"))

        def replace(obj, **changes):
            if not (isinstance(obj, PyInstance) and
                    is_dataclass(obj)):
                if is_dataclass(obj):
                    host = importlib.import_module("dataclasses")
                    return host.replace(obj, **changes)
                raise _Raise(TypeError(
                    "replace() should be called on dataclass "
                    "instances"))
            stored = stored_fields(obj)
            by_name = {f.name: f for f in stored}
            for name in changes:
                field = by_name.get(name)
                if field is not None and not field.init:
                    raise _Raise(ValueError(
                        "field %s is declared with init=False, it "
                        "cannot be specified with replace()" % name))
            kwargs = {}
            for field in stored:
                if field.name in changes:
                    kwargs[field.name] = changes.pop(field.name)
                elif field._field_type == "_FIELD_INITVAR":
                    if field.default is _MISSING and \
                            field.default_factory is _MISSING:
                        raise _Raise(ValueError(
                            "InitVar %r must be specified with "
                            "replace()" % field.name))
                elif field.init:
                    kwargs[field.name] = interp.get_attr(
                        obj, field.name, None)
            kwargs.update(changes)
            return interp.call_value(obj.cls, [], kwargs, None)

        def make_dataclass(cls_name, fields, *, bases=(),
                           namespace=None, **kwargs):
            annotations = {}
            ns = dict(namespace) if namespace else {}
            for item in fields:
                if isinstance(item, str):
                    name = item
                    annotation = importlib.import_module(
                        "typing").Any
                    default = _MISSING
                elif len(item) == 2:
                    name, annotation = item
                    default = _MISSING
                else:
                    name, annotation, default = item
                annotations[name] = annotation
                if default is not _MISSING:
                    ns[name] = default
            ns["__annotations__"] = annotations
            cls = interp.make_class(
                cls_name, list(bases), ns, None, {}, None)
            return dataclass(cls, **kwargs)

        env = Env()
        env.vars["__name__"] = "dataclasses"
        env.vars["__all__"] = [
            "dataclass", "field", "Field", "fields", "is_dataclass",
            "asdict", "astuple", "replace", "make_dataclass",
            "InitVar", "FrozenInstanceError", "MISSING", "KW_ONLY"]
        env.vars["dataclass"] = dataclass
        env.vars["field"] = field
        env.vars["Field"] = Field
        env.vars["fields"] = fields
        env.vars["is_dataclass"] = is_dataclass
        env.vars["asdict"] = asdict
        env.vars["astuple"] = astuple
        env.vars["replace"] = replace
        env.vars["make_dataclass"] = make_dataclass
        env.vars["InitVar"] = InitVar
        env.vars["FrozenInstanceError"] = FrozenInstanceError
        env.vars["MISSING"] = _MISSING
        env.vars["KW_ONLY"] = _KW_ONLY
        return PyModule("dataclasses", env)

    def _json_module(self):
        # The host json module cannot see interpreted objects: a
        # host-type subclass instance is a PyInstance to it, so
        # json.dumps(MyInt(3)) failed even though CPython encodes
        # an int subclass as an int.  `import json` therefore
        # returns a module implemented here, in Pyroboros itself,
        # against the interpreted object model -- payloads encode
        # as their host value, a subclass's items()/__iter__
        # override is honoured the way CPython honours it, and
        # default/object_hook/parse_* may be interpreted
        # callables.  Decoding still runs on the host scanner, so
        # JSONDecodeError messages and positions are CPython's.
        interp = self
        host_json = importlib.import_module("json")
        host_encoder = importlib.import_module("json.encoder")
        host_decoder = importlib.import_module("json.decoder")
        quote_ascii = host_encoder.encode_basestring_ascii
        quote_plain = host_encoder.encode_basestring
        decode_error = host_decoder.JSONDecodeError
        host_int = _host_builtins.int
        host_float = _host_builtins.float

        def type_name(value):
            name = interp._type_name(value)
            if name == "_ThreadGenerator":
                return "generator"
            if name == "PyroCoroutine":
                return "coroutine"
            if name == "PyroAsyncGenerator":
                return "async_generator"
            return name

        def call_any(func, args, kwargs=None):
            """Call a user-supplied callable (default, a hook, a
            cls, fp.write, ...) whatever shape it has."""
            if isinstance(func, (PyFunction, PyClass, PyInstance,
                                 _GeneratedMethod, _StaticMethod)):
                return interp.call_value(func, list(args),
                                         kwargs or {}, None)
            if func is str:
                return interp.to_str(args[0])
            if func is repr:
                return interp.to_repr(args[0])
            try:
                return func(*args, **(kwargs or {}))
            except _Raise:
                raise
            except Exception as exc:
                interp._note_raised(exc)
                raise _Raise(exc)

        def wrap_hook(hook, none_means_none=True):
            if hook is None and none_means_none:
                return None
            return lambda arg: call_any(hook, [arg])

        def kind_of(value):
            """'scalar', 'list', 'dict' or 'other' (goes through
            default), by the value CPython would see."""
            payload = _payload(value)
            seen = value if payload is _MISSING else payload
            if seen is None or isinstance(seen, (bool, int, float,
                                                 str)):
                return "scalar"
            if isinstance(seen, (list, tuple)):
                return "list"
            if isinstance(seen, dict):
                return "dict"
            return "other"

        def float_text(value, allow_nan):
            if value != value:
                text = "NaN"
            elif value == float("inf"):
                text = "Infinity"
            elif value == float("-inf"):
                text = "-Infinity"
            else:
                return host_float.__repr__(value)
            if not interp.truthy(allow_nan):
                raise _Raise(ValueError(
                    "Out of range float values are not JSON "
                    "compliant: " + repr(value)))
            return text

        def scalar_text(value, quote, allow_nan):
            payload = _payload(value)
            seen = value if payload is _MISSING else payload
            if seen is None:
                return "null"
            if seen is True:
                return "true"
            if seen is False:
                return "false"
            if isinstance(seen, str):
                return quote(seen)
            if isinstance(seen, int):
                return host_int.__repr__(seen)
            return float_text(seen, allow_nan)

        def list_items(value):
            if isinstance(value, PyInstance):
                return list(interp.iterate(value, None))
            return list(value)

        def dict_items(value):
            if isinstance(value, PyInstance):
                # CPython's encoder calls items() on a dict
                # subclass (but ignores a keys() override).
                if value.cls.lookup("items") is not None:
                    pairs = call_any(
                        interp.get_attr(value, "items", None), [])
                    return [tuple(interp.iterate(pair, None))
                            if isinstance(pair, PyInstance)
                            else tuple(pair)
                            for pair in interp.iterate(pairs, None)]
                return list(_payload(value).items())
            return list(value.items())

        def make_chunks(instance, obj):
            # Options are read now, like CPython's iterencode;
            # the encoding itself is lazy, chunk by chunk, with
            # CPython's chunk boundaries (a scalar element is
            # merged with its prefix, a container is not).
            check_circular = interp.get_attr(
                instance, "check_circular", None)
            ensure_ascii = interp.get_attr(
                instance, "ensure_ascii", None)
            allow_nan = interp.get_attr(instance, "allow_nan", None)
            indent = interp.get_attr(instance, "indent", None)
            key_separator = interp.get_attr(
                instance, "key_separator", None)
            item_separator = interp.get_attr(
                instance, "item_separator", None)
            sort_keys = interp.get_attr(instance, "sort_keys", None)
            skipkeys = interp.get_attr(instance, "skipkeys", None)
            default = interp.get_attr(instance, "default", None)
            quote = quote_ascii if interp.truthy(ensure_ascii) \
                else quote_plain
            if indent is None:
                indent_text = None
            elif isinstance(_unwrap(indent), str):
                indent_text = _unwrap(indent)
            else:
                count = interp._index_value(indent, None)
                try:
                    indent_text = " " * count
                except TypeError:
                    raise _Raise(TypeError(
                        "can't multiply sequence by non-int of "
                        "type '%s'" % type_name(indent)))
            markers = {} if interp.truthy(check_circular) else None

            def convert_key(key):
                payload = _payload(key)
                seen = key if payload is _MISSING else payload
                if isinstance(seen, str):
                    return quote(seen)
                if seen is True:
                    return '"true"'
                if seen is False:
                    return '"false"'
                if seen is None:
                    return '"null"'
                if isinstance(seen, int):
                    return '"' + host_int.__repr__(seen) + '"'
                if isinstance(seen, float):
                    return '"' + float_text(seen, allow_nan) + '"'
                if interp.truthy(skipkeys):
                    return None
                raise _Raise(TypeError(
                    "keys must be str, int, float, bool or None, "
                    "not %s" % type_name(key)))

            def mark(value):
                if markers is None:
                    return
                if id(value) in markers:
                    raise _Raise(ValueError(
                        "Circular reference detected"))
                markers[id(value)] = value

            def unmark(value):
                if markers is not None:
                    markers.pop(id(value), None)

            def chunks(value, level, depth=0):
                # The CLI raises the host recursion limit far
                # past CPython's, so a circular structure with
                # check_circular=False needs the encoder's own
                # depth cap to raise RecursionError like
                # CPython instead of recursing for minutes.
                if depth > 5000:
                    raise _Raise(RecursionError(
                        "maximum recursion depth exceeded while "
                        "encoding a JSON object"))
                kind = kind_of(value)
                if kind == "scalar":
                    yield scalar_text(value, quote, allow_nan)
                    return
                if kind == "list":
                    items = list_items(value)
                    if not items:
                        yield "[]"
                        return
                    mark(value)
                    try:
                        for index, item in enumerate(items):
                            prefix = "[" if index == 0 \
                                else item_separator
                            if indent_text is not None:
                                prefix += "\n" + indent_text * (
                                    level + 1)
                            if kind_of(item) == "scalar":
                                yield prefix + scalar_text(
                                    item, quote, allow_nan)
                            else:
                                yield prefix
                                yield from chunks(item, level + 1, depth + 1)
                        if indent_text is not None:
                            yield "\n" + indent_text * level
                        yield "]"
                    finally:
                        unmark(value)
                    return
                if kind == "dict":
                    items = dict_items(value)
                    if not items:
                        yield "{}"
                        return
                    mark(value)
                    try:
                        yield "{"
                        if indent_text is not None:
                            yield "\n" + indent_text * (level + 1)
                        if interp.truthy(sort_keys):
                            try:
                                items = sorted(items)
                            except _Raise:
                                raise
                            except Exception as exc:
                                interp._note_raised(exc)
                                raise _Raise(exc)
                        first = True
                        for key, item in items:
                            converted = convert_key(key)
                            if converted is None:
                                continue
                            if not first:
                                prefix = item_separator
                                if indent_text is not None:
                                    prefix += "\n" + indent_text * (
                                        level + 1)
                                yield prefix
                            first = False
                            yield converted
                            yield key_separator
                            if kind_of(item) == "scalar":
                                yield scalar_text(
                                    item, quote, allow_nan)
                            else:
                                yield from chunks(item, level + 1, depth + 1)
                        if indent_text is not None:
                            yield "\n" + indent_text * level
                        yield "}"
                    finally:
                        unmark(value)
                    return
                mark(value)
                try:
                    yield from chunks(call_any(default, [value]),
                                      level, depth + 1)
                finally:
                    unmark(value)

            def guarded():
                try:
                    yield from chunks(obj, 0)
                except RecursionError as exc:
                    if "while" in str(exc):
                        raise
                    raise _Raise(RecursionError(
                        "maximum recursion depth exceeded while "
                        "encoding a JSON object"))

            return guarded()

        def check_no_positional(name, args, allowed=0):
            # args excludes the instance; CPython's message
            # counts it.
            if len(args) > allowed:
                raise _Raise(TypeError(
                    "%s takes %d positional argument%s but %d "
                    "were given" % (
                        name, allowed + 1,
                        "" if allowed == 0 else "s",
                        len(args) + 1)))

        def check_kwargs(name, kwargs, allowed):
            for key in kwargs:
                if key not in allowed:
                    raise _Raise(TypeError(
                        "%s got an unexpected keyword argument "
                        "%r" % (name, key)))

        def encoder_init(instance, *args, **kwargs):
            check_no_positional("JSONEncoder.__init__()", args)
            check_kwargs("JSONEncoder.__init__()", kwargs, (
                "skipkeys", "ensure_ascii", "check_circular",
                "allow_nan", "sort_keys", "indent", "separators",
                "default"))
            instance.dict["skipkeys"] = kwargs.get("skipkeys", False)
            instance.dict["ensure_ascii"] = kwargs.get(
                "ensure_ascii", True)
            instance.dict["check_circular"] = kwargs.get(
                "check_circular", True)
            instance.dict["allow_nan"] = kwargs.get("allow_nan", True)
            instance.dict["sort_keys"] = kwargs.get(
                "sort_keys", False)
            indent = kwargs.get("indent", None)
            instance.dict["indent"] = indent
            separators = kwargs.get("separators", None)
            if separators is not None:
                if isinstance(separators, PyInstance) and \
                        _payload(separators) is _MISSING:
                    separators = list(
                        interp.iterate(separators, None))
                else:
                    separators = _unwrap(separators)
                try:
                    item_separator, key_separator = separators
                except _Raise:
                    raise
                except Exception as exc:
                    interp._note_raised(exc)
                    raise _Raise(exc)
                instance.dict["item_separator"] = item_separator
                instance.dict["key_separator"] = key_separator
            elif indent is not None:
                instance.dict["item_separator"] = ","
            default = kwargs.get("default", None)
            if default is not None:
                instance.dict["default"] = default
            return None

        def encoder_default(instance, *args):
            if not args:
                raise _Raise(TypeError(
                    "JSONEncoder.default() missing 1 required "
                    "positional argument: 'o'"))
            check_no_positional("JSONEncoder.default()", args, 1)
            raise _Raise(TypeError(
                "Object of type %s is not JSON serializable"
                % type_name(args[0])))

        def encoder_iterencode(instance, *args, **kwargs):
            if not args:
                raise _Raise(TypeError(
                    "JSONEncoder.iterencode() missing 1 required "
                    "positional argument: 'o'"))
            check_no_positional(
                "JSONEncoder.iterencode()", args, 2)
            check_kwargs("JSONEncoder.iterencode()", kwargs,
                         ("_one_shot",))
            one_shot = args[1] if len(args) > 1 else kwargs.get(
                "_one_shot", False)
            chunks = make_chunks(instance, args[0])
            if interp.truthy(one_shot):
                return iter(["".join(chunks)])
            return chunks

        def encoder_encode(instance, *args):
            if not args:
                raise _Raise(TypeError(
                    "JSONEncoder.encode() missing 1 required "
                    "positional argument: 'o'"))
            check_no_positional("JSONEncoder.encode()", args, 1)
            obj = args[0]
            if kind_of(obj) == "scalar" and isinstance(
                    _unwrap(obj), str):
                # CPython's fast path, bypassing an iterencode
                # override for a plain string.
                ensure_ascii = interp.get_attr(
                    instance, "ensure_ascii", None)
                quote = quote_ascii if interp.truthy(ensure_ascii) \
                    else quote_plain
                return quote(_unwrap(obj))
            iterencode = interp.get_attr(instance, "iterencode", None)
            chunks = call_any(iterencode, [obj], {"_one_shot": True})
            if isinstance(chunks, (list, tuple)):
                return "".join(_unwrap(chunk) for chunk in chunks)
            return "".join(
                _unwrap(chunk)
                for chunk in interp.iterate(chunks, None))

        encoder_class = interp.make_class("JSONEncoder", [], {
            "__module__": "json.encoder",
            "__qualname__": "JSONEncoder",
            "item_separator": ", ",
            "key_separator": ": ",
            "__init__": _GeneratedMethod(
                encoder_init, "__init__",
                signature=([("self", "POSITIONAL_OR_KEYWORD", _MISSING, _MISSING), ("skipkeys", "KEYWORD_ONLY", False, _MISSING), ("ensure_ascii", "KEYWORD_ONLY", True, _MISSING), ("check_circular", "KEYWORD_ONLY", True, _MISSING), ("allow_nan", "KEYWORD_ONLY", True, _MISSING), ("sort_keys", "KEYWORD_ONLY", False, _MISSING), ("indent", "KEYWORD_ONLY", None, _MISSING), ("separators", "KEYWORD_ONLY", None, _MISSING), ("default", "KEYWORD_ONLY", None, _MISSING)], _MISSING)),
            "default": _GeneratedMethod(encoder_default, "default"),
            "iterencode": _GeneratedMethod(
                encoder_iterencode, "iterencode"),
            "encode": _GeneratedMethod(encoder_encode, "encode"),
        })

        def make_scan_once(instance):
            # CPython's scanner captures the hooks when the
            # decoder is built; mutating object_hook afterwards
            # has no effect, so snapshot them here too.
            snapshot = {
                name: interp.get_attr(instance, name, None)
                for name in ("object_hook", "parse_float",
                             "parse_int", "parse_constant",
                             "strict", "object_pairs_hook", "memo")}

            def scan_once(s, idx=0):
                host = host_decoder.JSONDecoder(
                    object_hook=wrap_hook(snapshot["object_hook"]),
                    parse_float=wrap_hook(
                        snapshot["parse_float"], False),
                    parse_int=wrap_hook(snapshot["parse_int"], False),
                    parse_constant=wrap_hook(
                        snapshot["parse_constant"], False),
                    strict=interp.truthy(snapshot["strict"]),
                    object_pairs_hook=wrap_hook(
                        snapshot["object_pairs_hook"]))
                if isinstance(snapshot["memo"], dict):
                    host.memo = snapshot["memo"]
                return host.raw_decode(
                    _unwrap(s), interp._index_value(idx, None))

            return scan_once

        def decoder_init(instance, *args, **kwargs):
            check_no_positional("JSONDecoder.__init__()", args)
            check_kwargs("JSONDecoder.__init__()", kwargs, (
                "object_hook", "parse_float", "parse_int",
                "parse_constant", "strict", "object_pairs_hook"))
            instance.dict["object_hook"] = kwargs.get(
                "object_hook", None)
            instance.dict["parse_float"] = kwargs.get(
                "parse_float", None) or float
            instance.dict["parse_int"] = kwargs.get(
                "parse_int", None) or int
            instance.dict["parse_constant"] = kwargs.get(
                "parse_constant", None) or \
                host_decoder._CONSTANTS.__getitem__
            instance.dict["strict"] = kwargs.get("strict", True)
            instance.dict["object_pairs_hook"] = kwargs.get(
                "object_pairs_hook", None)
            instance.dict["parse_object"] = host_decoder.JSONObject
            instance.dict["parse_array"] = host_decoder.JSONArray
            instance.dict["parse_string"] = host_decoder.scanstring
            instance.dict["memo"] = {}
            instance.dict["scan_once"] = make_scan_once(instance)
            return None

        def decoder_raw_decode(instance, *args, **kwargs):
            if not args:
                raise _Raise(TypeError(
                    "JSONDecoder.raw_decode() missing 1 required "
                    "positional argument: 's'"))
            check_no_positional(
                "JSONDecoder.raw_decode()", args, 2)
            check_kwargs("JSONDecoder.raw_decode()", kwargs,
                         ("idx",))
            s = args[0]
            idx = args[1] if len(args) > 1 else kwargs.get("idx", 0)
            scan_once = interp.get_attr(instance, "scan_once", None)
            try:
                result = call_any(scan_once, [s, idx])
            except _Raise as exc:
                if interp.exception_matches(exc.value, StopIteration):
                    raise _Raise(decode_error(
                        "Expecting value", _unwrap(s),
                        _stop_value(exc.value)))
                raise
            except StopIteration as exc:
                raise _Raise(decode_error(
                    "Expecting value", _unwrap(s), exc.value))
            obj, end = result
            return obj, _unwrap(end)

        def decoder_decode(instance, *args):
            if not args:
                raise _Raise(TypeError(
                    "JSONDecoder.decode() missing 1 required "
                    "positional argument: 's'"))
            check_no_positional("JSONDecoder.decode()", args, 2)
            s = _unwrap(args[0])
            if isinstance(s, (bytes, bytearray)):
                raise _Raise(TypeError(
                    "cannot use a string pattern on a bytes-like "
                    "object"))
            if not isinstance(s, str):
                raise _Raise(TypeError(
                    "cannot use a string pattern on a %s object"
                    % type_name(args[0])))
            if len(args) > 1:
                matcher = args[1]
                start = call_any(matcher, [s, 0]).end()
            else:
                start = 0
                while start < len(s) and s[start] in " \t\n\r":
                    start += 1
            raw_decode = interp.get_attr(
                instance, "raw_decode", None)
            obj, end = call_any(raw_decode, [s], {"idx": start})
            end = _unwrap(end)
            if len(args) > 1:
                end = call_any(matcher, [s, end]).end()
            else:
                while end < len(s) and s[end] in " \t\n\r":
                    end += 1
            if end != len(s):
                raise _Raise(decode_error("Extra data", s, end))
            return obj

        decoder_class = interp.make_class("JSONDecoder", [], {
            "__module__": "json.decoder",
            "__qualname__": "JSONDecoder",
            "__init__": _GeneratedMethod(
                decoder_init, "__init__",
                signature=([("self", "POSITIONAL_OR_KEYWORD", _MISSING, _MISSING), ("object_hook", "KEYWORD_ONLY", None, _MISSING), ("parse_float", "KEYWORD_ONLY", None, _MISSING), ("parse_int", "KEYWORD_ONLY", None, _MISSING), ("parse_constant", "KEYWORD_ONLY", None, _MISSING), ("strict", "KEYWORD_ONLY", True, _MISSING), ("object_pairs_hook", "KEYWORD_ONLY", None, _MISSING)], _MISSING)),
            "decode": _GeneratedMethod(decoder_decode, "decode"),
            "raw_decode": _GeneratedMethod(
                decoder_raw_decode, "raw_decode"),
        })

        def dump(obj, fp, *, skipkeys=False, ensure_ascii=True,
                 check_circular=True, allow_nan=True, cls=None,
                 indent=None, separators=None, default=None,
                 sort_keys=False, **kw):
            if cls is None:
                cls = encoder_class
            encoder = call_any(cls, [], dict(
                skipkeys=skipkeys, ensure_ascii=ensure_ascii,
                check_circular=check_circular, allow_nan=allow_nan,
                indent=indent, separators=separators,
                default=default, sort_keys=sort_keys, **kw))
            iterable = call_any(
                interp.get_attr(encoder, "iterencode", None), [obj])
            for chunk in interp.iterate(iterable, None):
                call_any(interp.get_attr(fp, "write", None), [chunk])

        def dumps(obj, *, skipkeys=False, ensure_ascii=True,
                  check_circular=True, allow_nan=True, cls=None,
                  indent=None, separators=None, default=None,
                  sort_keys=False, **kw):
            if cls is None:
                cls = encoder_class
            encoder = call_any(cls, [], dict(
                skipkeys=skipkeys, ensure_ascii=ensure_ascii,
                check_circular=check_circular, allow_nan=allow_nan,
                indent=indent, separators=separators,
                default=default, sort_keys=sort_keys, **kw))
            return call_any(
                interp.get_attr(encoder, "encode", None), [obj])

        def load(fp, *, cls=None, object_hook=None, parse_float=None,
                 parse_int=None, parse_constant=None,
                 object_pairs_hook=None, **kw):
            return loads(
                call_any(interp.get_attr(fp, "read", None), []),
                cls=cls, object_hook=object_hook,
                parse_float=parse_float, parse_int=parse_int,
                parse_constant=parse_constant,
                object_pairs_hook=object_pairs_hook, **kw)

        def loads(s, *, cls=None, object_hook=None, parse_float=None,
                  parse_int=None, parse_constant=None,
                  object_pairs_hook=None, **kw):
            seen = _unwrap(s)
            if isinstance(seen, str):
                if seen.startswith("\ufeff"):
                    raise _Raise(decode_error(
                        "Unexpected UTF-8 BOM (decode using "
                        "utf-8-sig)", seen, 0))
                text = seen
            elif isinstance(seen, (bytes, bytearray)):
                text = seen.decode(
                    host_json.detect_encoding(seen), "surrogatepass")
            else:
                raise _Raise(TypeError(
                    "the JSON object must be str, bytes or "
                    "bytearray, not %s" % type_name(s)))
            if cls is None:
                cls = decoder_class
            if object_hook is not None:
                kw["object_hook"] = object_hook
            if object_pairs_hook is not None:
                kw["object_pairs_hook"] = object_pairs_hook
            if parse_float is not None:
                kw["parse_float"] = parse_float
            if parse_int is not None:
                kw["parse_int"] = parse_int
            if parse_constant is not None:
                kw["parse_constant"] = parse_constant
            decoder = call_any(cls, [], kw)
            return call_any(
                interp.get_attr(decoder, "decode", None), [text])

        for _func in (dump, dumps, load, loads):
            _func.__qualname__ = _func.__name__

        def make_scanner(context):
            if isinstance(context, PyInstance) and \
                    "scan_once" in context.dict:
                return context.dict["scan_once"]
            return importlib.import_module(
                "json.scanner").make_scanner(context)

        encoder_env = Env()
        encoder_env.vars["__name__"] = "json.encoder"
        encoder_env.vars["__package__"] = "json"
        encoder_env.vars["JSONEncoder"] = encoder_class
        encoder_env.vars["encode_basestring"] = quote_plain
        encoder_env.vars["encode_basestring_ascii"] = quote_ascii
        encoder_env.vars["py_encode_basestring"] = quote_plain
        encoder_env.vars["py_encode_basestring_ascii"] = quote_ascii
        encoder_env.vars["c_encode_basestring"] = quote_plain
        encoder_env.vars["c_encode_basestring_ascii"] = quote_ascii
        encoder_env.vars["INFINITY"] = float("inf")
        encoder_module = PyModule("json.encoder", encoder_env)

        decoder_env = Env()
        decoder_env.vars["__name__"] = "json.decoder"
        decoder_env.vars["__package__"] = "json"
        decoder_env.vars["JSONDecoder"] = decoder_class
        decoder_env.vars["JSONDecodeError"] = decode_error
        decoder_env.vars["JSONObject"] = host_decoder.JSONObject
        decoder_env.vars["JSONArray"] = host_decoder.JSONArray
        decoder_env.vars["scanstring"] = host_decoder.scanstring
        decoder_env.vars["py_scanstring"] = host_decoder.scanstring
        decoder_env.vars["c_scanstring"] = host_decoder.scanstring
        decoder_module = PyModule("json.decoder", decoder_env)

        scanner_env = Env()
        scanner_env.vars["__name__"] = "json.scanner"
        scanner_env.vars["__package__"] = "json"
        scanner_env.vars["make_scanner"] = make_scanner
        scanner_env.vars["py_make_scanner"] = make_scanner
        scanner_env.vars["c_make_scanner"] = make_scanner
        scanner_module = PyModule("json.scanner", scanner_env)

        env = Env()
        env.vars["__name__"] = "json"
        env.vars["__package__"] = "json"
        env.vars["__all__"] = [
            "dump", "dumps", "load", "loads", "JSONDecoder",
            "JSONDecodeError", "JSONEncoder"]
        env.vars["__author__"] = "Bob Ippolito <bob@redivi.com>"
        env.vars["__version__"] = "2.0.9"
        env.vars["dump"] = dump
        env.vars["dumps"] = dumps
        env.vars["load"] = load
        env.vars["loads"] = loads
        env.vars["JSONDecoder"] = decoder_class
        env.vars["JSONDecodeError"] = decode_error
        env.vars["JSONEncoder"] = encoder_class
        env.vars["encoder"] = encoder_module
        env.vars["decoder"] = decoder_module
        env.vars["scanner"] = scanner_module
        env.vars["detect_encoding"] = host_json.detect_encoding
        module = PyModule("json", env)
        return module, {
            "json.encoder": encoder_module,
            "json.decoder": decoder_module,
            "json.scanner": scanner_module,
        }

    def _copy_module(self):
        # The host copy module cannot see interpreted objects:
        # deepcopy of an instance recursed into the PyInstance
        # bookkeeping and died with "cannot pickle 'module'
        # object", and a shallow copy aliased the instance
        # __dict__ instead of copying it.  `import copy`
        # therefore returns a module implemented here, in
        # Pyroboros itself, following CPython's copy.py: the
        # atomic types, the list/dict/tuple dispatch, __copy__/
        # __deepcopy__, copyreg.dispatch_table (the very same
        # dict, so registering a reducer for an interpreted
        # class works), and reconstruction from the reduce
        # tuple -- which interpreted instances now produce
        # through object.__reduce_ex__/__getstate__ above, so
        # __getstate__/__setstate__, slots, host-type payloads
        # and exceptions all copy the way CPython copies them.
        # Host values reconstruct from their own reduce tuple
        # too, so an OrderedDict or deque holding interpreted
        # objects deep-copies instead of failing in the host.
        interp = self
        host_copy = importlib.import_module("copy")
        host_copyreg = importlib.import_module("copyreg")
        dispatch_table = host_copyreg.dispatch_table
        copy_error = host_copy.Error

        # Host types by name through _host_builtins: when
        # Pyroboros runs Pyroboros the bare names here are the
        # inner builtin wrappers, while type(x) still answers
        # the host type, so identity checks must use these.
        host = _host_builtins
        copy_atomic = {
            types.NoneType, host.int, host.float, host.bool,
            host.complex, host.str, host.tuple, host.bytes,
            host.frozenset, host.type, host.range, host.slice,
            host.property, types.BuiltinFunctionType,
            types.EllipsisType, types.NotImplementedType,
            types.FunctionType, types.CodeType, weakref.ref,
        }
        deepcopy_atomic = {
            types.NoneType, types.EllipsisType,
            types.NotImplementedType, host.int, host.float,
            host.bool, host.complex, host.bytes, host.str,
            types.CodeType, host.type, host.range,
            types.BuiltinFunctionType, types.FunctionType,
            weakref.ref, host.property,
        }

        def call_any(func, args, kwargs=None):
            """Call a user-supplied callable (a copier, a reducer,
            the callable in a reduce tuple, ...) whatever shape
            it has."""
            if isinstance(func, (PyFunction, PyClass, PyInstance,
                                 _GeneratedMethod, _StaticMethod)):
                return interp.call_value(func, list(args),
                                         kwargs or {}, None)
            try:
                return func(*args, **(kwargs or {}))
            except _Raise:
                raise
            except Exception as exc:
                interp._note_raised(exc)
                raise _Raise(exc)

        def new_instance(cls, args, kwargs):
            """copyreg.__newobj__/__newobj_ex__: allocate without
            running __init__ (a host-type subclass still gets
            its payload built from the arguments)."""
            if isinstance(cls, PyClass):
                instance = PyInstance(cls)
                if cls._host_base is not None:
                    instance.host_value = interp._host_new(
                        cls._host_base, list(args), kwargs or {},
                        None)
                if _is_exception_value(instance):
                    instance.dict.setdefault("args", ())
                    instance.dict.setdefault("__cause__", None)
                    instance.dict.setdefault("__context__", None)
                    instance.dict.setdefault(
                        "__suppress_context__", False)
                    for base in cls._full_mro:
                        if isinstance(base, type) and \
                                issubclass(base, StopIteration):
                            instance.dict.setdefault("value", None)
                            break
                return instance
            cls = _resolve_type(cls)
            try:
                return cls.__new__(
                    cls, *[_unwrap(arg) for arg in args],
                    **{key: _unwrap(value)
                       for key, value in (kwargs or {}).items()})
            except _Raise:
                raise
            except Exception as exc:
                interp._note_raised(exc)
                raise _Raise(exc)

        def reconstructor(cls, base, recon_state):
            """copyreg._reconstructor, the protocol 0/1 form."""
            if isinstance(cls, PyClass):
                instance = PyInstance(cls)
                if cls._host_base is not None:
                    if base is object or recon_state is None:
                        instance.host_value = interp._host_new(
                            cls._host_base, [], {}, None)
                    else:
                        try:
                            payload = cls._host_base.__new__(
                                cls._host_base,
                                _unwrap(recon_state))
                            if getattr(base, "__init__", None) \
                                    is not object.__init__:
                                cls._host_base.__init__(
                                    payload, _unwrap(recon_state))
                        except _Raise:
                            raise
                        except Exception as exc:
                            interp._note_raised(exc)
                            raise _Raise(exc)
                        instance.host_value = payload
                if _is_exception_value(instance):
                    instance.dict.setdefault("args", ())
                    instance.dict.setdefault("__cause__", None)
                    instance.dict.setdefault("__context__", None)
                    instance.dict.setdefault(
                        "__suppress_context__", False)
                return instance
            try:
                return host_copyreg._reconstructor(
                    _resolve_type(cls), _resolve_type(base),
                    recon_state)
            except _Raise:
                raise
            except Exception as exc:
                interp._note_raised(exc)
                raise _Raise(exc)

        def reconstruct(x, memo, func, args, state=None,
                        listiter=None, dictiter=None):
            """CPython copy._reconstruct, against the interpreted
            object model: build y from the reduce tuple, memoize
            it before restoring state (so cycles close), then
            __setstate__ or __dict__/slot state, then the list
            and dict items."""
            deep = memo is not None
            if deep and args:
                args = tuple(deepcopy(arg, memo) for arg in args)
            if func is host_copyreg.__newobj__:
                y = new_instance(args[0], args[1:], None)
            elif func is host_copyreg.__newobj_ex__:
                y = new_instance(args[0], args[1], args[2])
            elif func is host_copyreg._reconstructor:
                y = reconstructor(args[0], args[1], args[2])
            elif func is _host_builtins.getattr and isinstance(
                    args[0], (PyInstance, PyClass, PyModule)):
                # A bound method reduces to getattr(obj, name).
                y = interp.get_attr(args[0], args[1], None)
            else:
                y = call_any(func, list(args))
            if deep:
                memo[id(x)] = y
            if state is not None:
                state = _strip_pyro_state(state)
                if deep:
                    state = deepcopy(state, memo)
                setstate = _MISSING
                if isinstance(y, PyInstance):
                    try:
                        setstate = interp.get_attr(
                            y, "__setstate__", None)
                    except _Raise as exc:
                        if not interp._is_attribute_error(exc):
                            raise
                elif hasattr(y, "__setstate__"):
                    setstate = y.__setstate__
                if setstate is not _MISSING:
                    call_any(setstate, [state])
                else:
                    if isinstance(state, tuple) and \
                            len(state) == 2:
                        state, slotstate = state
                    else:
                        slotstate = None
                    if state is not None:
                        if isinstance(y, PyInstance) and \
                                not y.cls.has_dict:
                            raise _Raise(AttributeError(
                                "%r object has no attribute "
                                "'__dict__'" % y.cls.name))
                        try:
                            if isinstance(y, PyInstance):
                                y.dict.update(state)
                            else:
                                y.__dict__.update(state)
                        except _Raise:
                            raise
                        except Exception as exc:
                            interp._note_raised(exc)
                            raise _Raise(exc)
                    if slotstate is not None:
                        for key, value in slotstate.items():
                            if isinstance(y, PyInstance):
                                interp.set_attr(y, key, value, None)
                            else:
                                setattr(y, key, value)
            if listiter is not None:
                for item in listiter:
                    if deep:
                        item = deepcopy(item, memo)
                    if isinstance(y, PyInstance):
                        call_any(
                            interp.get_attr(y, "append", None),
                            [item])
                    else:
                        y.append(item)
            if dictiter is not None:
                for key, value in dictiter:
                    if deep:
                        key = deepcopy(key, memo)
                        value = deepcopy(value, memo)
                    if isinstance(y, PyInstance):
                        interp.set_item(y, key, value, None)
                    else:
                        y[key] = value
            return y

        def reduce_value(x, kind):
            """The reduce tuple to reconstruct from, after the
            __copy__/__deepcopy__ checks: a copyreg dispatch
            entry first, then __reduce_ex__(4), then __reduce__,
            like CPython.  kind is "shallow" or "deep" for the
            uncopyable error message."""
            if isinstance(x, PyInstance):
                reductor = dispatch_table.get(x.cls)
                if reductor is not None:
                    return call_any(reductor, [x])
                reduce_ex = x.cls.find("__reduce_ex__")
                if reduce_ex is not _MISSING:
                    if reduce_ex is not None:
                        return call_any(
                            interp.bind_maybe(reduce_ex, x), [4])
                    # __reduce_ex__ = None falls back to
                    # __reduce__ (object's, when not overridden).
                    reduce_method = x.cls.find("__reduce__")
                    if reduce_method is _MISSING:
                        return interp._instance_reduce_ex(x, 0)
                    if reduce_method is None:
                        raise _Raise(copy_error(
                            "un(%s)copyable object of type %s"
                            % (kind, x.cls)))
                    return call_any(
                        interp.bind_maybe(reduce_method, x), [])
                return interp._instance_reduce_ex(x, 4)
            reductor = dispatch_table.get(type(x))
            if reductor is not None:
                return call_any(reductor, [x])
            reductor = getattr(x, "__reduce_ex__", None)
            if reductor is not None:
                try:
                    return reductor(4)
                except _Raise:
                    raise
                except Exception as exc:
                    interp._note_raised(exc)
                    raise _Raise(exc)
            reductor = getattr(x, "__reduce__", None)
            if reductor:
                return call_any(reductor, [])
            raise _Raise(copy_error(
                "un(%s)copyable object of type %s"
                % (kind, type(x))))

        def uncopyable(x):
            """The TypeError CPython raises for values that
            cannot be copied at all, or None."""
            if isinstance(x, PyModule):
                return "cannot pickle 'module' object"
            if isinstance(x, _ThreadGenerator):
                return "cannot pickle 'generator' object"
            if isinstance(x, PyroCoroutine):
                return "cannot pickle 'coroutine' object"
            if isinstance(x, PyroAsyncGenerator):
                return "cannot pickle 'async_generator' object"
            if isinstance(x, _StaticMethod):
                return "cannot pickle 'staticmethod' object"
            if isinstance(x, _ClassMethod):
                return "cannot pickle 'classmethod' object"
            if isinstance(x, frame):
                return "cannot pickle 'frame' object"
            if isinstance(x, traceback):
                return "cannot pickle 'traceback' object"
            return None

        def copy(x):
            if isinstance(x, PyInstance):
                # __copy__ is looked up on the class, like
                # CPython: an instance attribute does not count.
                copier = x.cls.find("__copy__")
                if copier is not _MISSING and copier is not None:
                    return call_any(
                        interp.bind_maybe(copier, x), [])
                if x.host_value is not _MISSING and getattr(
                        type(x.host_value), "__copy__",
                        None) is not None:
                    # A host base __copy__ (Decimal's returns
                    # self, so a subclass copy is the instance
                    # itself); one that builds a new host value
                    # would lose the subclass, so only the
                    # identity result is honoured and anything
                    # else falls through to the reduce tuple.
                    if x.host_value.__copy__() is x.host_value:
                        return x
                rv = reduce_value(x, "shallow")
                if isinstance(rv, str):
                    return x
                return reconstruct(x, None, *rv)
            if isinstance(x, (PyClass, _Property, TypeVar,
                              TypeVarTuple, ParamSpec,
                              TypeAliasType, _PyGenericAlias,
                              _FunctionCode)):
                return x
            if isinstance(x, PyFunction):
                if x.bound_self is not None:
                    return x.bind(x.bound_self)
                return x
            if isinstance(x, _BoundClassMethod):
                return _BoundClassMethod(interp, x.func, x.cls)
            if isinstance(x, _BoundGeneratedMethod):
                return x.method.bind(x.__self__)
            message = uncopyable(x)
            if message is not None:
                raise _Raise(TypeError(message))
            cls = type(x)
            if cls in copy_atomic:
                return x
            if cls in (host.list, host.dict, host.set,
                       host.bytearray):
                return x.copy()
            if issubclass(cls, host.type):
                # A host class (or metaclass instance) is atomic.
                return x
            if getattr(cls, "__copy__", None) is not None:
                return call_any(x.__copy__, [])
            rv = reduce_value(x, "shallow")
            if isinstance(rv, str):
                return x
            return reconstruct(x, None, *rv)

        def keep_alive(x, memo):
            # CPython: x must live at least as long as the memo,
            # since the memo is keyed by id.
            try:
                memo[id(memo)].append(x)
            except KeyError:
                memo[id(memo)] = [x]

        def deepcopy(x, memo=None, _nil=[]):
            if memo is None:
                memo = {}
            d = id(x)
            y = memo.get(d, _nil)
            if y is not _nil:
                return y
            # The CLI raises the host recursion limit far past
            # CPython's, so guard the depth here: a structure
            # nested deeper than CPython could copy raises
            # RecursionError instead of exhausting the stack.
            depth = getattr(interp, "_copy_depth", 0) + 1
            if depth > 1000:
                raise _Raise(RecursionError(
                    "maximum recursion depth exceeded "
                    "while deepcopying"))
            interp._copy_depth = depth
            try:
                y = deepcopy_inner(x, memo)
            finally:
                interp._copy_depth = depth - 1
            if y is not x:
                memo[d] = y
                keep_alive(x, memo)
            return y

        def deepcopy_inner(x, memo):
            if isinstance(x, PyInstance):
                # __deepcopy__ is looked up on the instance,
                # like CPython: an instance attribute counts
                # (unlike __copy__).
                try:
                    copier = interp.get_attr(
                        x, "__deepcopy__", None)
                except _Raise as exc:
                    if not interp._is_attribute_error(exc):
                        raise
                    copier = None
                if copier is not None:
                    result = call_any(copier, [memo])
                    if result is x.host_value and \
                            x.host_value is not _MISSING:
                        # A host base __deepcopy__ returning
                        # self (Decimal): the copy is the
                        # instance itself, not its payload.
                        return x
                    return result
                rv = reduce_value(x, "deep")
                if isinstance(rv, str):
                    return x
                return reconstruct(x, memo, *rv)
            if isinstance(x, (PyClass, _Property, TypeVar,
                              TypeVarTuple, ParamSpec,
                              TypeAliasType, _PyGenericAlias,
                              _FunctionCode)):
                return x
            if isinstance(x, PyFunction):
                if x.bound_self is not None:
                    return x.bind(deepcopy(x.bound_self, memo))
                return x
            if isinstance(x, _BoundClassMethod):
                return _BoundClassMethod(
                    interp, x.func, deepcopy(x.cls, memo))
            if isinstance(x, _BoundGeneratedMethod):
                return x.method.bind(deepcopy(x.__self__, memo))
            message = uncopyable(x)
            if message is not None:
                raise _Raise(TypeError(message))
            cls = type(x)
            if cls in deepcopy_atomic:
                return x
            if cls is host.list:
                y = []
                memo[id(x)] = y
                for item in x:
                    y.append(deepcopy(item, memo))
                return y
            if cls is host.dict:
                y = {}
                memo[id(x)] = y
                for key, value in x.items():
                    y[deepcopy(key, memo)] = deepcopy(value, memo)
                return y
            if cls is host.tuple:
                y = [deepcopy(item, memo) for item in x]
                # The tuple itself is not memoized, but a
                # recursive structure inside may have memoized
                # a copy of it; check before rebuilding.
                try:
                    return memo[id(x)]
                except KeyError:
                    pass
                for original, copied in zip(x, y):
                    if original is not copied:
                        return tuple(y)
                return x
            if cls is types.MethodType:
                return cls(x.__func__,
                           deepcopy(x.__self__, memo))
            if issubclass(cls, host.type):
                return x
            copier = getattr(x, "__deepcopy__", None)
            if copier is not None:
                return call_any(copier, [memo])
            rv = reduce_value(x, "deep")
            if isinstance(rv, str):
                return x
            return reconstruct(x, memo, *rv)

        for _func in (copy, deepcopy):
            _func.__qualname__ = _func.__name__

        env = Env()
        env.vars["__name__"] = "copy"
        env.vars["__package__"] = ""
        env.vars["__all__"] = ["Error", "copy", "deepcopy"]
        env.vars["__doc__"] = host_copy.__doc__
        env.vars["Error"] = copy_error
        env.vars["error"] = copy_error
        env.vars["copy"] = copy
        env.vars["deepcopy"] = deepcopy
        env.vars["dispatch_table"] = dispatch_table
        return PyModule("copy", env)

    def _pickle_module(self):
        # The host pickle module cannot see interpreted objects:
        # dumps() of an instance recursed into the PyInstance
        # bookkeeping and died with "cannot pickle 'module'
        # object".  `import pickle` therefore returns a module
        # implemented here, in Pyroboros itself, speaking the
        # real pickle protocols 0-5 (the same opcodes, framing
        # and memoization as CPython, so the bytes match for
        # ordinary values): interpreted classes and functions
        # pickle by module + qualname (looked up in the
        # interpreted modules, __main__ included), instances
        # through the reduce protocol copy already uses
        # (__reduce__/__reduce_ex__, __getstate__/__setstate__,
        # slots, host-type payloads, exceptions), bound methods
        # through getattr, and host values through their own
        # __reduce_ex__ -- whose arguments and state may hold
        # interpreted objects.  Loading resolves globals in the
        # interpreted modules first (builtins answers with the
        # interpreter's own wrappers, so loads(dumps(int)) is
        # int), then host modules, and calls reduce callables
        # through the interpreter, with copyreg.__newobj__ /
        # __newobj_ex__ / _reconstructor allocating interpreted
        # instances without __init__.
        interp = self
        host_pickle = importlib.import_module("pickle")
        host_copyreg = importlib.import_module("copyreg")
        host_io = importlib.import_module("io")
        host_struct = importlib.import_module("struct")
        host_operator = importlib.import_module("_operator")
        try:
            compat = importlib.import_module("_compat_pickle")
            name_mapping = compat.NAME_MAPPING
            import_mapping = compat.IMPORT_MAPPING
            reverse_name_mapping = compat.REVERSE_NAME_MAPPING
            reverse_import_mapping = \
                compat.REVERSE_IMPORT_MAPPING
        except Exception:
            name_mapping = {}
            import_mapping = {}
            reverse_name_mapping = {}
            reverse_import_mapping = {}
        pickle_error = host_pickle.PickleError
        pickling_error = host_pickle.PicklingError
        unpickling_error = host_pickle.UnpicklingError
        pickle_buffer_type = host_pickle.PickleBuffer
        host = _host_builtins
        # Opcode bytes by name, from the host module so they
        # stay right when Pyroboros runs Pyroboros.
        op = {}
        for _name in host_pickle.__all__:
            _value = getattr(host_pickle, _name, None)
            if isinstance(_value, bytes):
                op[_name] = _value

        def call_any(func, args, kwargs=None):
            """Call a reduce callable / hook / file method
            whatever shape it has, allocating interpreted
            instances for the copyreg constructors."""
            if func is host_copyreg.__newobj__:
                return new_instance(args[0], args[1:], None)
            if func is host_copyreg.__newobj_ex__:
                return new_instance(args[0], args[1], args[2])
            if func is host_copyreg._reconstructor:
                return reconstructor(args[0], args[1], args[2])
            if func is host.getattr or \
                    func is interp.builtins.get("getattr"):
                return interp.get_attr(args[0], args[1], None)
            if func is host_operator.getitem and isinstance(
                    args[0], (PyClass, PyInstance, TypeAliasType)):
                return interp.get_item(args[0], args[1], None)
            return interp.call_value(func, list(args),
                                     kwargs or {}, None)

        def new_instance(cls, args, kwargs):
            """copyreg.__newobj__/__newobj_ex__: allocate
            without running __init__ (a host-type subclass
            still gets its payload built from the arguments)."""
            if isinstance(cls, PyClass):
                instance = PyInstance(cls)
                if cls._host_base is not None:
                    instance.host_value = interp._host_new(
                        cls._host_base, list(args), kwargs or {},
                        None)
                if _is_exception_value(instance):
                    instance.dict.setdefault("args", ())
                    instance.dict.setdefault("__cause__", None)
                    instance.dict.setdefault("__context__", None)
                    instance.dict.setdefault(
                        "__suppress_context__", False)
                    for base in cls._full_mro:
                        if isinstance(base, type) and \
                                issubclass(base, StopIteration):
                            instance.dict.setdefault("value", None)
                            break
                return instance
            try:
                return cls.__new__(
                    cls, *[_unwrap(arg) for arg in args],
                    **{key: _unwrap(value)
                       for key, value in (kwargs or {}).items()})
            except _Raise:
                raise
            except Exception as exc:
                interp._note_raised(exc)
                raise _Raise(exc)

        def reconstructor(cls, base, recon_state):
            """copyreg._reconstructor, the protocol 0/1 form."""
            if isinstance(cls, PyClass):
                instance = PyInstance(cls)
                if cls._host_base is not None:
                    if base is object or recon_state is None:
                        instance.host_value = interp._host_new(
                            cls._host_base, [], {}, None)
                    else:
                        try:
                            payload = cls._host_base.__new__(
                                cls._host_base,
                                _unwrap(recon_state))
                            if getattr(base, "__init__", None) \
                                    is not object.__init__:
                                cls._host_base.__init__(
                                    payload, _unwrap(recon_state))
                        except _Raise:
                            raise
                        except Exception as exc:
                            interp._note_raised(exc)
                            raise _Raise(exc)
                        instance.host_value = payload
                if _is_exception_value(instance):
                    instance.dict.setdefault("args", ())
                    instance.dict.setdefault("__cause__", None)
                    instance.dict.setdefault("__context__", None)
                    instance.dict.setdefault(
                        "__suppress_context__", False)
                return instance
            try:
                return host_copyreg._reconstructor(
                    cls, base, recon_state)
            except _Raise:
                raise
            except Exception as exc:
                interp._note_raised(exc)
                raise _Raise(exc)

        def build_state(obj, state):
            """The BUILD opcode: __setstate__ when defined,
            else __dict__ update plus slot state."""
            setstate = _MISSING
            if isinstance(obj, PyInstance):
                try:
                    setstate = interp.get_attr(
                        obj, "__setstate__", None)
                except _Raise as exc:
                    if not interp._is_attribute_error(exc):
                        raise
            elif hasattr(obj, "__setstate__"):
                setstate = obj.__setstate__
            if setstate is not _MISSING:
                call_any(setstate, [state])
                return obj
            if isinstance(state, tuple) and len(state) == 2:
                dict_state, slot_state = state
            else:
                dict_state, slot_state = state, None
            if dict_state is not None:
                if isinstance(obj, PyInstance):
                    if not obj.cls.has_dict:
                        raise _Raise(AttributeError(
                            "%r object has no attribute '__dict__'"
                            % obj.cls.name))
                    obj.dict.update(dict_state)
                else:
                    try:
                        obj.__dict__.update(dict_state)
                    except Exception as exc:
                        interp._note_raised(exc)
                        raise _Raise(exc)
            if slot_state is not None:
                for key, value in slot_state.items():
                    interp.set_attr(obj, key, value, None)
            return obj

        def repr_obj(obj):
            try:
                return interp.to_repr(obj)
            except Exception:
                return repr(obj)

        # -- global lookup ------------------------------------------------
        def traverse(module, qualname):
            """module.qualname through the interpreter, or
            _MISSING when any step is absent."""
            parts = qualname.split(".")
            if "<locals>" in parts:
                return _MISSING
            if isinstance(module, PyModule):
                if parts[0] not in module.env.vars:
                    return _MISSING
                value = module.env.vars[parts[0]]
            else:
                value = getattr(module, parts[0], _MISSING)
                if value is _MISSING:
                    return _MISSING
            for part in parts[1:]:
                try:
                    value = interp.get_attr(value, part, None)
                except (_Raise, PyroborosError):
                    return _MISSING
            return value

        def find_global(module_name, qualname):
            """The object a GLOBAL/STACK_GLOBAL names, or raise
            ModuleNotFoundError / AttributeError like CPython's
            Unpickler.find_class."""
            if module_name == "builtins":
                if "." not in qualname and \
                        qualname in interp.builtins:
                    return interp.builtins[qualname]
                value = traverse(_host_builtins, qualname)
                if value is _MISSING:
                    raise _Raise(AttributeError(
                        "Can't get attribute %r on <module "
                        "'builtins' (built-in)>" % qualname))
                return value
            if module_name == "_pickle":
                # CPython's pickle functions and Pickler /
                # Unpickler live in _pickle; ours are the shim.
                module_name = "pickle"
            module = interp.modules.get(module_name)
            if module is None:
                try:
                    module = interp.import_module(module_name, None)
                except (_Raise, PyroborosError):
                    raise _Raise(ModuleNotFoundError(
                        "No module named %r" % module_name))
            value = traverse(module, qualname)
            if value is _MISSING:
                raise _Raise(AttributeError(
                    "Can't get attribute %r on %s"
                    % (qualname, repr_obj(module))))
            return value

        def scan_modules(obj, only_shims=False):
            """(module, qualname) when obj sits in an
            interpreted module (top level, or in a class
            namespace there) -- how the shim functions and
            classes, whose host closures carry no useful
            __module__, pickle by their real names."""
            shims = ("dataclasses", "inspect", "json",
                     "json.encoder",
                     "json.decoder", "json.scanner", "copy",
                     "pickle", "traceback")
            for module_name, module in list(
                    interp.modules.items()):
                if only_shims and module_name not in shims:
                    continue
                if not isinstance(module, PyModule):
                    continue
                for attr, value in list(module.env.vars.items()):
                    if value is obj:
                        if module_name == "pickle" and attr in (
                                "dump", "dumps", "load", "loads",
                                "Pickler", "Unpickler"):
                            return "_pickle", attr
                        return module_name, attr
                    if isinstance(value, PyClass):
                        for sub, sub_value in list(
                                value.namespace.items()):
                            if sub_value is obj:
                                qualname = value.namespace.get(
                                    "__qualname__", value.name)
                                return module_name, \
                                    qualname + "." + sub
            return None

        def equivalent(found, obj):
            if found is obj:
                return True
            # The interpreter's own object / exception-group
            # classes stand for the host types of the same name.
            pairs = ((OBJECT_CLASS, object),
                     (EXCEPTION_GROUP_CLASS,
                      _HOST_EXCEPTION_GROUP),
                     (BASE_EXCEPTION_GROUP_CLASS,
                      _HOST_BASE_EXCEPTION_GROUP))
            for interpreted, host_type in pairs:
                if (found is interpreted and obj is host_type) or \
                        (found is host_type and
                         obj is interpreted):
                    return True
            if _resolve_type(found) is _resolve_type(obj) and \
                    (_resolve_type(found) is not found or
                     _resolve_type(obj) is not obj):
                return True
            for attr, value in interp.builtins.items():
                host_value = getattr(_host_builtins, attr, None)
                if (value is found and host_value is obj) or \
                        (value is obj and host_value is found):
                    return True
            if isinstance(found, _BoundClassMethod) and \
                    isinstance(obj, _BoundClassMethod):
                return found.cls is obj.cls and \
                    found.func is obj.func
            if isinstance(found, _BoundGeneratedMethod) and \
                    isinstance(obj, _BoundGeneratedMethod):
                return found.__self__ is obj.__self__ and \
                    found.method is obj.method
            return False

        def verify_global(obj, module_name, qualname):
            """Check module.qualname really is obj, raising
            CPython's PicklingError / local-object
            AttributeError when it is not."""
            if "<locals>" in qualname.split("."):
                raise _Raise(AttributeError(
                    "Can't pickle local object %r" % qualname))
            try:
                found = find_global(module_name, qualname)
            except _Raise as exc:
                if isinstance(exc.value, ModuleNotFoundError):
                    raise _Raise(pickling_error(
                        "Can't pickle %s: import of module %r "
                        "failed" % (repr_obj(obj), module_name)))
                raise _Raise(pickling_error(
                    "Can't pickle %s: attribute lookup %s on %s "
                    "failed" % (repr_obj(obj), qualname,
                                module_name)))
            if not equivalent(found, obj):
                raise _Raise(pickling_error(
                    "Can't pickle %s: it's not the same object "
                    "as %s.%s" % (repr_obj(obj), module_name,
                                  qualname)))
            return module_name, qualname

        def global_name(obj):
            """(module, qualname) to pickle obj by reference,
            verified against the interpreted modules."""
            if obj is host.open:
                # open is _io.open in CPython, not builtins.
                return verify_global(obj, "_io", "open")
            for attr, value in interp.builtins.items():
                if value is obj:
                    return "builtins", attr
            resolved = _resolve_type(obj)
            if resolved is not obj:
                return verify_global(
                    obj, resolved.__module__,
                    resolved.__qualname__)
            found = scan_modules(obj, only_shims=True)
            if found is not None:
                return found
            if isinstance(obj, PyClass):
                return verify_global(
                    obj,
                    obj.namespace.get("__module__", "__main__"),
                    obj.namespace.get("__qualname__", obj.name))
            if isinstance(obj, PyFunction):
                return verify_global(
                    obj,
                    obj.closure.root().vars.get(
                        "__name__", "__main__"),
                    obj.qualname)
            if isinstance(obj, TypeAliasType):
                try:
                    return verify_global(obj, obj._module,
                                         obj._name)
                except _Raise:
                    found = scan_modules(obj)
                    if found is not None:
                        return found
                    raise
            module_name = getattr(obj, "__module__", None)
            qualname = getattr(obj, "__qualname__", None)
            if module_name is not None and qualname is not None:
                try:
                    return verify_global(obj, module_name,
                                         qualname)
                except _Raise:
                    # A TypeVar and friends: declared in typing,
                    # bound in the user's module.
                    found = scan_modules(obj)
                    if found is not None:
                        return found
                    raise
            found = scan_modules(obj)
            if found is not None:
                return found
            raise _Raise(pickling_error(
                "Can't pickle %r object: %s"
                % (interp._type_name(obj), repr_obj(obj))))

        # -- pickling -----------------------------------------------------
        def check_protocol(protocol):
            if protocol is None:
                return host_pickle.DEFAULT_PROTOCOL
            protocol = _unwrap(protocol)
            if isinstance(protocol, PyInstance):
                protocol = interp._index_value(protocol, None)
            if not isinstance(protocol, int):
                raise _Raise(TypeError(
                    "%r object cannot be interpreted as an "
                    "integer" % interp._type_name(protocol)))
            if protocol < 0:
                protocol = host_pickle.HIGHEST_PROTOCOL
            if protocol > host_pickle.HIGHEST_PROTOCOL:
                raise _Raise(ValueError(
                    "pickle protocol must be <= %d"
                    % host_pickle.HIGHEST_PROTOCOL))
            return int(protocol)

        def pickler_state(instance, file, protocol, fix_imports,
                          buffer_callback):
            return {
                "instance": instance,
                "file": file,
                "proto": check_protocol(protocol),
                "fix_imports": interp.truthy(fix_imports),
                "buffer_callback": buffer_callback,
                "memo": {},
                "dispatch_table": _MISSING,
                "fast": 0,
                "frame": None,
                "framing": False,
            }

        def write(state, data):
            if state["framing"]:
                state["frame"].extend(data)
                if len(state["frame"]) >= 64 * 1024:
                    commit_frame(state)
                return
            write_raw(state, data)

        def write_raw(state, data):
            file = state["file"]
            try:
                writer = interp.get_attr(file, "write", None)
            except _Raise:
                raise _Raise(AttributeError(
                    "%r object has no attribute 'write'"
                    % interp._type_name(file)))
            result = call_any(writer, [data])
            if isinstance(result, int) and result < len(data):
                # A short write: keep going, like CPython's
                # file write loop is the caller's problem --
                # but a text file returns a count for str and
                # rejects bytes before this point.
                pass

        def write_large(state, header, data):
            """A big str/bytes payload: CPython writes it
            outside any frame when it reaches the frame
            target size."""
            if state["framing"] and len(data) >= 64 * 1024:
                commit_frame(state, force=True)
                write_raw(state, header)
                write_raw(state, data)
                state["frame"] = bytearray()
            else:
                write(state, header + data)

        def commit_frame(state, force=False):
            frame = state["frame"]
            if frame is None:
                return
            if len(frame) >= 64 * 1024 or force:
                if len(frame) >= 4:
                    write_raw(state, op["FRAME"] +
                              len(frame).to_bytes(8, "little"))
                write_raw(state, bytes(frame))
                state["frame"] = bytearray()

        def memoize(state, obj):
            if state["fast"]:
                return
            memo = state["memo"]
            if id(obj) not in memo:
                memo[id(obj)] = (len(memo), obj)
                write(state, put(state, len(memo) - 1))

        def put(state, index):
            proto = state["proto"]
            if proto >= 4:
                return op["MEMOIZE"]
            if proto >= 1:
                if index < 256:
                    return op["BINPUT"] + bytes([index])
                return op["LONG_BINPUT"] + \
                    index.to_bytes(4, "little")
            return op["PUT"] + str(index).encode("ascii") + b"\n"

        def get_op(state, index):
            proto = state["proto"]
            if proto >= 1:
                if index < 256:
                    return op["BINGET"] + bytes([index])
                return op["LONG_BINGET"] + \
                    index.to_bytes(4, "little")
            return op["GET"] + str(index).encode("ascii") + b"\n"

        def save_global(state, obj, name=None):
            if name is not None:
                # __reduce__ returned a string: a global in the
                # object's own module.
                if isinstance(obj, PyInstance):
                    module_name = obj.cls.namespace.get(
                        "__module__", "__main__")
                elif isinstance(obj, PyClass):
                    module_name = obj.namespace.get(
                        "__module__", "__main__")
                else:
                    module_name = getattr(
                        obj, "__module__", "__main__")
                qualname = name
                # The object's declared module may be the host
                # caller's (a TypeVar created by interpreted
                # code); when the object itself sits in an
                # interpreted module under this name, that
                # module is the right one.
                for mod_name, module in list(
                        interp.modules.items()):
                    if isinstance(module, PyModule) and \
                            module.env.vars.get(name) is obj:
                        module_name = mod_name
                        break
                # Verify the named global is the object, like
                # CPython.
                try:
                    found = find_global(module_name, qualname)
                except _Raise:
                    raise _Raise(pickling_error(
                        "Can't pickle %s: attribute lookup %s on "
                        "%s failed" % (repr_obj(obj), qualname,
                                       module_name)))
                if not equivalent(found, obj):
                    raise _Raise(pickling_error(
                        "Can't pickle %s: it's not the same "
                        "object as %s.%s"
                        % (repr_obj(obj), module_name, qualname)))
            else:
                module_name, qualname = global_name(obj)
            if state["proto"] < 3 and state["fix_imports"]:
                if (module_name, qualname) in \
                        reverse_name_mapping:
                    module_name, qualname = reverse_name_mapping[
                        (module_name, qualname)]
                elif module_name in reverse_import_mapping:
                    module_name = reverse_import_mapping[
                        module_name]
            proto = state["proto"]
            if proto >= 4:
                save(state, module_name)
                save(state, qualname)
                write(state, op["STACK_GLOBAL"])
            else:
                write(state, op["GLOBAL"] +
                      module_name.encode("utf-8") + b"\n" +
                      qualname.encode("utf-8") + b"\n")
            memoize(state, obj)

        def save_pers(state, pid):
            if isinstance(pid, str):
                write(state, op["PERSID"] +
                      pid.encode("utf-8") + b"\n")
            else:
                save(state, pid)
                write(state, op["BINPERSID"])

        def batch_appends(state, items):
            items = list(items)
            if not items:
                return
            proto = state["proto"]
            if proto > 0 and len(items) > 1:
                for start in range(0, len(items), 1000):
                    batch = items[start:start + 1000]
                    write(state, op["MARK"])
                    for item in batch:
                        save(state, item)
                    write(state, op["APPENDS"])
            else:
                for item in items:
                    save(state, item)
                    write(state, op["APPEND"])

        def batch_setitems(state, items):
            items = list(items)
            if not items:
                return
            proto = state["proto"]
            if proto > 0 and len(items) > 1:
                for start in range(0, len(items), 1000):
                    batch = items[start:start + 1000]
                    write(state, op["MARK"])
                    for key, value in batch:
                        save(state, key)
                        save(state, value)
                    write(state, op["SETITEMS"])
            else:
                for key, value in items:
                    save(state, key)
                    save(state, value)
                    write(state, op["SETITEM"])

        def batch_additems(state, items):
            items = list(items)
            if not items:
                return
            for start in range(0, len(items), 1000):
                batch = items[start:start + 1000]
                write(state, op["MARK"])
                for item in batch:
                    save(state, item)
                write(state, op["ADDITEMS"])

        def save_reduce(state, obj, func, args, state_arg=None,
                        listitems=None, dictitems=None,
                        state_setter=None):
            if not isinstance(args, tuple):
                raise _Raise(pickling_error(
                    "args from save_reduce() must be a tuple"))
            proto = state["proto"]
            func_name = getattr(func, "__name__", None)
            if isinstance(func, PyFunction):
                func_name = func.name
            if proto >= 4 and func is host_copyreg.__newobj_ex__:
                cls, new_args, kwargs = args
                save(state, cls)
                save(state, tuple(new_args))
                save(state, dict(kwargs))
                write(state, op["NEWOBJ_EX"])
            elif proto >= 2 and func is host_copyreg.__newobj__:
                cls = args[0]
                save(state, cls)
                save(state, tuple(args[1:]))
                write(state, op["NEWOBJ"])
            else:
                save(state, func)
                save(state, args)
                write(state, op["REDUCE"])
            if obj is not None:
                if id(obj) in state["memo"]:
                    write(state, op["POP"] + get_op(
                        state, state["memo"][id(obj)][0]))
                else:
                    memoize(state, obj)
            if listitems is not None:
                batch_appends(state, listitems)
            if dictitems is not None:
                batch_setitems(state, dictitems)
            if state_arg is not None:
                state_arg = _strip_pyro_state(state_arg)
                if state_setter is None:
                    save(state, state_arg)
                    write(state, op["BUILD"])
                else:
                    save(state, state_setter)
                    save(state, obj)
                    save(state, state_arg)
                    write(state, op["TUPLE2"])
                    write(state, op["REDUCE"])
                    write(state, op["POP"])

        def reduce_tuple(state, obj):
            """The reduce tuple for a non-exact-dispatch
            object, or a string, or NotImplemented when the
            object pickles by global reference."""
            proto = state["proto"]
            # A dispatch table entry first, like CPython:
            # the Pickler's own when set, else copyreg's.
            table = state["dispatch_table"]
            if table is _MISSING:
                table = host_copyreg.dispatch_table
            if isinstance(obj, PyInstance):
                key = obj.cls
            elif isinstance(obj, PyClass):
                key = None
            else:
                key = type(obj)
            if key is not None and isinstance(table, dict):
                reductor = table.get(key)
                if reductor is None:
                    # A table keyed by a builtin wrapper
                    # (complex, int, ...) means the host type.
                    for table_key, table_value in table.items():
                        if _resolve_type(table_key) is key:
                            reductor = table_value
                            break
                if reductor is not None:
                    return call_any(reductor, [obj])
            if isinstance(obj, (PyClass, TypeAliasType)):
                return NotImplemented
            if isinstance(obj, PyFunction):
                if obj.bound_self is not None:
                    return (interp.builtins["getattr"],
                            (obj.bound_self, obj.name))
                return NotImplemented
            if isinstance(obj, _BoundClassMethod):
                return (interp.builtins["getattr"],
                        (obj.cls, obj.__name__))
            if isinstance(obj, _BoundGeneratedMethod):
                return (interp.builtins["getattr"],
                        (obj.__self__, obj.__name__))
            if isinstance(obj, _GeneratedMethod):
                return NotImplemented
            if isinstance(obj, _PyGenericAlias):
                args = obj.__args__
                key_arg = args[0] if len(args) == 1 else args
                return (host_operator.getitem,
                        (obj.__origin__, key_arg))
            if isinstance(obj, PyModule):
                raise _Raise(TypeError(
                    "cannot pickle 'module' object"))
            if isinstance(obj, _ThreadGenerator):
                raise _Raise(TypeError(
                    "cannot pickle 'generator' object"))
            if isinstance(obj, PyroCoroutine):
                raise _Raise(TypeError(
                    "cannot pickle 'coroutine' object"))
            if isinstance(obj, PyroAsyncGenerator):
                raise _Raise(TypeError(
                    "cannot pickle 'async_generator' object"))
            if isinstance(obj, _StaticMethod):
                raise _Raise(TypeError(
                    "cannot pickle 'staticmethod' object"))
            if isinstance(obj, _ClassMethod):
                raise _Raise(TypeError(
                    "cannot pickle 'classmethod' object"))
            if isinstance(obj, frame):
                raise _Raise(TypeError(
                    "cannot pickle 'frame' object"))
            if isinstance(obj, traceback):
                raise _Raise(TypeError(
                    "cannot pickle 'traceback' object"))
            if isinstance(obj, _FunctionCode):
                raise _Raise(TypeError(
                    "cannot pickle code objects"))
            if isinstance(obj, PyInstance):
                reduce_ex = obj.cls.find("__reduce_ex__")
                if reduce_ex is not _MISSING and \
                        reduce_ex is not None:
                    return call_any(
                        interp.bind_maybe(reduce_ex, obj), [proto])
                if reduce_ex is None:
                    reduce_method = obj.cls.find("__reduce__")
                    if reduce_method is _MISSING:
                        return interp._instance_reduce_ex(obj, 0)
                    if reduce_method is None:
                        raise _Raise(pickling_error(
                            "Can't pickle %r object: %s"
                            % (obj.cls.name, repr_obj(obj))))
                    return call_any(
                        interp.bind_maybe(reduce_method, obj), [])
                if proto < 2 and obj.cls.all_slots() and \
                        obj.cls.find("__getstate__") is _MISSING \
                        and obj.cls.find("__reduce__") is _MISSING:
                    raise _Raise(TypeError(
                        "a class that defines __slots__ without "
                        "defining __getstate__ cannot be pickled"))
                return interp._instance_reduce_ex(obj, proto)
            if isinstance(obj, type) or \
                    isinstance(obj, types.BuiltinFunctionType) or \
                    isinstance(obj, types.FunctionType):
                return NotImplemented
            if obj is Ellipsis or obj is NotImplemented:
                return NotImplemented
            # Host values: their own reduce protocol.  A bound
            # method reduces to getattr, a class to a global.
            reductor = getattr(obj, "__reduce_ex__", None)
            if reductor is not None:
                try:
                    return reductor(proto)
                except _Raise:
                    raise
                except Exception as exc:
                    interp._note_raised(exc)
                    raise _Raise(exc)
            reductor = getattr(obj, "__reduce__", None)
            if reductor is not None:
                return call_any(reductor, [])
            raise _Raise(pickling_error(
                "Can't pickle %r object: %s"
                % (interp._type_name(obj), repr_obj(obj))))

        def save(state, obj):
            proto = state["proto"]
            instance = state["instance"]
            # persistent_id, when a subclass overrides it.
            if instance is not None:
                method = instance.cls.find("persistent_id")
                if method is not _MISSING and \
                        method is not generated["persistent_id"]:
                    pid = call_any(
                        interp.bind_maybe(method, instance), [obj])
                    if pid is not None:
                        save_pers(state, pid)
                        return
            memo = state["memo"]
            if not state["fast"] and id(obj) in memo:
                write(state, get_op(state, memo[id(obj)][0]))
                return
            exact = type(obj)
            dispatch = (
                obj is None or exact is host.bool or
                exact is host.int or exact is host.float or
                exact is host.str or exact is host.bytes or
                exact is host.tuple or exact is host.list or
                exact is host.dict or exact is host.set or
                exact is host.frozenset or
                exact is host.bytearray)
            if not dispatch and instance is not None:
                method = instance.cls.find("reducer_override")
                if method is not _MISSING:
                    rv = call_any(
                        interp.bind_maybe(method, instance), [obj])
                    if rv is not NotImplemented:
                        save_reduced(state, obj, rv,
                                     "reducer_override")
                        return
            if obj is None:
                write(state, op["NONE"])
                return
            if exact is host.bool:
                if proto >= 2:
                    write(state, op["NEWTRUE"] if obj
                          else op["NEWFALSE"])
                else:
                    write(state, op["INT"] +
                          (b"01\n" if obj else b"00\n"))
                return
            if exact is host.int:
                save_int(state, obj)
                return
            if exact is host.float:
                if proto >= 1:
                    write(state, op["BINFLOAT"] +
                          host_struct.pack(">d", obj))
                else:
                    write(state, op["FLOAT"] +
                          repr(obj).encode("ascii") + b"\n")
                return
            if exact is host.str:
                save_str(state, obj)
                memoize(state, obj)
                return
            if exact is host.bytes:
                if not obj and proto < 3:
                    # CPython pickles b"" as bytes() there.
                    save_reduce(state, obj, host.bytes, ())
                else:
                    save_bytes(state, obj)
                    memoize(state, obj)
                return
            if exact is host.bytearray:
                if proto >= 5:
                    data = bytes(obj)
                    write_large(
                        state,
                        op["BYTEARRAY8"] +
                        len(data).to_bytes(8, "little"), data)
                    memoize(state, obj)
                else:
                    save_reduce(state, obj, host.bytearray,
                                (bytes(obj),))
                return
            if exact is host.tuple:
                save_tuple(state, obj)
                return
            if exact is host.list:
                if proto >= 1:
                    write(state, op["EMPTY_LIST"])
                else:
                    write(state, op["MARK"] + op["LIST"])
                memoize(state, obj)
                batch_appends(state, obj)
                return
            if exact is host.dict:
                if proto >= 1:
                    write(state, op["EMPTY_DICT"])
                else:
                    write(state, op["MARK"] + op["DICT"])
                memoize(state, obj)
                batch_setitems(state, list(obj.items()))
                return
            if exact is host.set and proto >= 4:
                write(state, op["EMPTY_SET"])
                memoize(state, obj)
                batch_additems(state, list(obj))
                return
            if exact is host.frozenset and proto >= 4:
                write(state, op["MARK"])
                for item in obj:
                    save(state, item)
                write(state, op["FROZENSET"])
                memoize(state, obj)
                return
            if isinstance(obj, pickle_buffer_type):
                save_pickle_buffer(state, obj)
                return
            rv = reduce_tuple(state, obj)
            if rv is NotImplemented:
                save_global(state, obj)
                return
            save_reduced(state, obj, rv, "__reduce__")

        def save_reduced(state, obj, rv, source):
            if isinstance(rv, str):
                save_global(state, obj, rv)
                return
            if not isinstance(rv, tuple):
                raise _Raise(pickling_error(
                    "%s must return a string or tuple" % source))
            if not 2 <= len(rv) <= 6:
                raise _Raise(pickling_error(
                    "tuple returned by %s must contain 2 "
                    "through 6 elements" % source))
            save_reduce(state, obj, *rv)

        def save_pickle_buffer(state, obj):
            if state["proto"] < 5:
                raise _Raise(pickling_error(
                    "PickleBuffer can only be pickled with "
                    "protocol >= 5"))
            callback = state["buffer_callback"]
            if callback is not None:
                call_any(callback, [obj])
                write(state, op["NEXT_BUFFER"] +
                      op["READONLY_BUFFER"])
                return
            data = bytes(obj.raw()) \
                if hasattr(obj, "raw") else bytes(obj)
            save_bytes(state, data)
            memoize(state, obj)

        def save_int(state, obj):
            proto = state["proto"]
            if proto == 0:
                if -(2 ** 31) <= obj < 2 ** 31:
                    write(state, op["INT"] +
                          str(obj).encode("ascii") + b"\n")
                else:
                    write(state, op["LONG"] +
                          str(obj).encode("ascii") + b"L\n")
                return
            if 0 <= obj < 256:
                write(state, op["BININT1"] + bytes([obj]))
            elif 0 <= obj < 65536:
                write(state, op["BININT2"] +
                      obj.to_bytes(2, "little"))
            elif -(2 ** 31) <= obj < 2 ** 31:
                write(state, op["BININT"] +
                      obj.to_bytes(4, "little", signed=True))
            elif proto >= 2:
                # LONG1: little-endian two's complement, the
                # shortest form with the sign bit right.
                length = 1
                while not (-(1 << (8 * length - 1)) <= obj <
                           (1 << (8 * length - 1))):
                    length += 1
                data = obj.to_bytes(length, "little",
                                    signed=True)
                if length < 256:
                    write(state, op["LONG1"] + bytes([length]) +
                          data)
                else:
                    write(state, op["LONG4"] +
                          length.to_bytes(4, "little") + data)
            else:
                write(state, op["LONG"] +
                      str(obj).encode("ascii") + b"L\n")

        def save_str(state, obj):
            proto = state["proto"]
            if proto >= 4:
                data = obj.encode("utf-8", "surrogatepass")
                if len(data) < 256:
                    write(state, op["SHORT_BINUNICODE"] +
                          bytes([len(data)]) + data)
                elif len(data) <= 0xFFFFFFFF:
                    write_large(
                        state,
                        op["BINUNICODE"] +
                        len(data).to_bytes(4, "little"), data)
                else:
                    write_large(
                        state,
                        op["BINUNICODE8"] +
                        len(data).to_bytes(8, "little"), data)
            elif proto >= 1:
                data = obj.encode("utf-8", "surrogatepass")
                write(state, op["BINUNICODE"] +
                      len(data).to_bytes(4, "little") + data)
            else:
                # UNICODE: raw-unicode-escape, with backslash
                # and control characters escaped the way
                # CPython's encoder does.
                pieces = []
                for char in obj:
                    code = ord(char)
                    if char in ("\\", "\n", "\r", "\x00"):
                        pieces.append("\\u%04x" % code)
                    elif code <= 0xFF:
                        pieces.append(char)
                    elif code <= 0xFFFF:
                        pieces.append("\\u%04x" % code)
                    else:
                        pieces.append("\\U%08x" % code)
                data = "".join(pieces).encode("latin-1")
                write(state, op["UNICODE"] + data + b"\n")

        def save_bytes(state, obj):
            proto = state["proto"]
            if proto >= 3:
                if len(obj) < 256:
                    write(state, op["SHORT_BINBYTES"] +
                          bytes([len(obj)]) + obj)
                elif len(obj) <= 0xFFFFFFFF:
                    write_large(
                        state,
                        op["BINBYTES"] +
                        len(obj).to_bytes(4, "little"), obj)
                else:
                    write_large(
                        state,
                        op["BINBYTES8"] +
                        len(obj).to_bytes(8, "little"), obj)
            else:
                # _codecs.encode(str, 'latin1'), like CPython.
                codecs = importlib.import_module("_codecs")
                save_reduce(
                    state, obj, codecs.encode,
                    (obj.decode("latin-1"), "latin1"))
                # save_reduce memoized obj; the caller would
                # memoize again, which is a no-op.

        def save_tuple(state, obj):
            proto = state["proto"]
            if not obj:
                if proto >= 1:
                    write(state, op["EMPTY_TUPLE"])
                else:
                    write(state, op["MARK"] + op["TUPLE"])
                return
            if proto >= 2 and len(obj) <= 3:
                for item in obj:
                    save(state, item)
                write(state, op["TUPLE%d" % len(obj)])
            else:
                write(state, op["MARK"])
                for item in obj:
                    save(state, item)
                write(state, op["TUPLE"])
            memoize(state, obj)

        def dump_with_state(state, obj):
            if state["proto"] >= 2:
                write_raw(state, op["PROTO"] +
                          bytes([state["proto"]]))
            if state["proto"] >= 4:
                state["framing"] = True
                state["frame"] = bytearray()
            try:
                save(state, obj)
                write(state, op["STOP"])
            finally:
                if state["framing"]:
                    commit_frame(state, force=True)
                    state["framing"] = False
                    state["frame"] = None

        # -- unpickling ---------------------------------------------------
        def unpickler_state(instance, file, fix_imports, encoding,
                            errors, buffers):
            return {
                "instance": instance,
                "file": file,
                "data": None,
                "pos": 0,
                "fix_imports": interp.truthy(fix_imports),
                "encoding": encoding,
                "errors": errors,
                "buffers": iter(buffers)
                if buffers is not None else None,
                "memo": {},
                "stack": [],
                "marks": [],
                "proto": 0,
            }

        def read_exact(state, count):
            if count == 0:
                return b""
            if state["data"] is not None:
                start = state["pos"]
                chunk = state["data"][start:start + count]
                state["pos"] = start + len(chunk)
                if len(chunk) < count:
                    raise _Raise(EOFError("Ran out of input"))
                return bytes(chunk)
            pieces = []
            remaining = count
            while remaining > 0:
                reader = interp.get_attr(
                    state["file"], "read", None)
                chunk = call_any(reader, [remaining])
                chunk = _unwrap(chunk)
                if isinstance(chunk, str):
                    raise _Raise(TypeError(
                        "a bytes-like object is required, not "
                        "'str'"))
                if not chunk:
                    raise _Raise(EOFError("Ran out of input"))
                pieces.append(bytes(chunk))
                remaining -= len(chunk)
            return b"".join(pieces)

        def read_line(state):
            if state["data"] is not None:
                start = state["pos"]
                end = state["data"].find(b"\n", start)
                if end < 0:
                    raise _Raise(EOFError("Ran out of input"))
                state["pos"] = end + 1
                return bytes(state["data"][start:end + 1])
            try:
                reader = interp.get_attr(
                    state["file"], "readline", None)
            except _Raise:
                reader = None
            if reader is not None:
                line = _unwrap(call_any(reader, []))
                if isinstance(line, str):
                    raise _Raise(TypeError(
                        "a bytes-like object is required, not "
                        "'str'"))
                if not line:
                    raise _Raise(EOFError("Ran out of input"))
                return bytes(line)
            pieces = []
            while True:
                char = read_exact(state, 1)
                pieces.append(char)
                if char == b"\n":
                    return b"".join(pieces)

        def load_find_class(state, module_name, qualname):
            instance = state["instance"]
            if instance is not None:
                method = instance.cls.find("find_class")
                if method is not _MISSING and \
                        method is not generated["find_class"]:
                    return call_any(
                        interp.bind_maybe(method, instance),
                        [module_name, qualname])
            return find_class(state, module_name, qualname)

        def find_class(state, module_name, qualname):
            if state["fix_imports"]:
                if (module_name, qualname) in name_mapping:
                    module_name, qualname = name_mapping[
                        (module_name, qualname)]
                elif module_name in import_mapping:
                    module_name = import_mapping[module_name]
            return find_global(module_name, qualname)

        def load_persistent(state, pid):
            instance = state["instance"]
            if instance is not None:
                method = instance.cls.find("persistent_load")
                if method is not _MISSING and \
                        method is not generated["persistent_load"]:
                    return call_any(
                        interp.bind_maybe(method, instance), [pid])
            raise _Raise(unpickling_error(
                "A load persistent id instruction was "
                "encountered, but no persistent_load function "
                "was specified."))

        def mark_items(state):
            index = state["marks"].pop()
            items = state["stack"][index:]
            del state["stack"][index:]
            return items

        def append_items(obj, items):
            if isinstance(obj, PyInstance):
                append = interp.get_attr(obj, "append", None)
                for item in items:
                    call_any(append, [item])
            else:
                for item in items:
                    obj.append(item)

        def set_items(obj, items):
            for key, value in items:
                interp.set_item(obj, key, value, None)

        def decode_string(state, data):
            # STRING / BINSTRING: a repr-style quoted string in
            # protocol 0/1 pickles of str; bytes when the
            # encoding says so.
            if data[:1] in (b"'", b'"') and \
                    data[-1:] == data[:1] and len(data) >= 2:
                data = data[1:-1]
            encoding = _unwrap(state["encoding"])
            errors = _unwrap(state["errors"])
            if encoding == "bytes":
                return data
            return data.decode(encoding, errors)

        def load_with_state(state):
            stack = state["stack"]
            memo = state["memo"]
            while True:
                key = read_exact(state, 1)
                code = key[0]
                if key == op["STOP"]:
                    if not stack:
                        raise _Raise(unpickling_error(
                            "unpickling stack underflow"))
                    return stack.pop()
                elif key == op["PROTO"]:
                    proto = read_exact(state, 1)[0]
                    if proto > host_pickle.HIGHEST_PROTOCOL:
                        raise _Raise(ValueError(
                            "unsupported pickle protocol: %d"
                            % proto))
                    state["proto"] = proto
                elif key == op["FRAME"]:
                    read_exact(state, 8)
                elif key == op["MARK"]:
                    state["marks"].append(len(stack))
                elif key == op["POP"]:
                    if state["marks"] and \
                            len(stack) == state["marks"][-1]:
                        state["marks"].pop()
                    else:
                        stack.pop()
                elif key == op["POP_MARK"]:
                    mark_items(state)
                elif key == op["DUP"]:
                    stack.append(stack[-1])
                elif key == op["NONE"]:
                    stack.append(None)
                elif key == op["NEWTRUE"]:
                    stack.append(True)
                elif key == op["NEWFALSE"]:
                    stack.append(False)
                elif key == op["INT"]:
                    line = read_line(state).strip()
                    if line == b"01":
                        stack.append(True)
                    elif line == b"00":
                        stack.append(False)
                    else:
                        stack.append(int(line))
                elif key == op["BININT"]:
                    stack.append(int.from_bytes(
                        read_exact(state, 4), "little",
                        signed=True))
                elif key == op["BININT1"]:
                    stack.append(read_exact(state, 1)[0])
                elif key == op["BININT2"]:
                    stack.append(int.from_bytes(
                        read_exact(state, 2), "little"))
                elif key == op["LONG"]:
                    line = read_line(state).strip()
                    if line.endswith(b"L"):
                        line = line[:-1]
                    stack.append(int(line))
                elif key == op["LONG1"]:
                    length = read_exact(state, 1)[0]
                    stack.append(int.from_bytes(
                        read_exact(state, length), "little",
                        signed=True))
                elif key == op["LONG4"]:
                    length = int.from_bytes(
                        read_exact(state, 4), "little",
                        signed=True)
                    if length < 0:
                        raise _Raise(unpickling_error(
                            "LONG pickle has negative byte "
                            "count"))
                    stack.append(int.from_bytes(
                        read_exact(state, length), "little",
                        signed=True))
                elif key == op["FLOAT"]:
                    stack.append(float(read_line(state)))
                elif key == op["BINFLOAT"]:
                    stack.append(host_struct.unpack(
                        ">d", read_exact(state, 8))[0])
                elif key == op["STRING"]:
                    stack.append(decode_string(
                        state, read_line(state).rstrip(b"\n")))
                elif key == op["BINSTRING"]:
                    length = int.from_bytes(
                        read_exact(state, 4), "little",
                        signed=True)
                    if length < 0:
                        raise _Raise(unpickling_error(
                            "BINSTRING pickle has negative byte "
                            "count"))
                    stack.append(decode_string(
                        state, read_exact(state, length)))
                elif key == op["SHORT_BINSTRING"]:
                    length = read_exact(state, 1)[0]
                    stack.append(decode_string(
                        state, read_exact(state, length)))
                elif key == op["UNICODE"]:
                    line = read_line(state)
                    if line.endswith(b"\n"):
                        line = line[:-1]
                    stack.append(line.decode(
                        "raw-unicode-escape"))
                elif key == op["BINUNICODE"]:
                    length = int.from_bytes(
                        read_exact(state, 4), "little")
                    stack.append(read_exact(
                        state, length).decode(
                            "utf-8", "surrogatepass"))
                elif key == op["SHORT_BINUNICODE"]:
                    length = read_exact(state, 1)[0]
                    stack.append(read_exact(
                        state, length).decode(
                            "utf-8", "surrogatepass"))
                elif key == op["BINUNICODE8"]:
                    length = int.from_bytes(
                        read_exact(state, 8), "little")
                    stack.append(read_exact(
                        state, length).decode(
                            "utf-8", "surrogatepass"))
                elif key == op["BINBYTES"]:
                    length = int.from_bytes(
                        read_exact(state, 4), "little")
                    stack.append(read_exact(state, length))
                elif key == op["SHORT_BINBYTES"]:
                    length = read_exact(state, 1)[0]
                    stack.append(read_exact(state, length))
                elif key == op["BINBYTES8"]:
                    length = int.from_bytes(
                        read_exact(state, 8), "little")
                    stack.append(read_exact(state, length))
                elif key == op["BYTEARRAY8"]:
                    length = int.from_bytes(
                        read_exact(state, 8), "little")
                    stack.append(bytearray(
                        read_exact(state, length)))
                elif key == op["EMPTY_LIST"]:
                    stack.append([])
                elif key == op["EMPTY_DICT"]:
                    stack.append({})
                elif key == op["EMPTY_TUPLE"]:
                    stack.append(())
                elif key == op["EMPTY_SET"]:
                    stack.append(set())
                elif key == op["LIST"]:
                    stack.append(list(mark_items(state)))
                elif key == op["DICT"]:
                    items = mark_items(state)
                    result = {}
                    for index in range(0, len(items), 2):
                        result[items[index]] = items[index + 1]
                    stack.append(result)
                elif key == op["TUPLE"]:
                    stack.append(tuple(mark_items(state)))
                elif key in (op["TUPLE1"], op["TUPLE2"],
                             op["TUPLE3"]):
                    count = code - op["TUPLE1"][0] + 1
                    items = stack[-count:]
                    del stack[-count:]
                    stack.append(tuple(items))
                elif key == op["FROZENSET"]:
                    stack.append(frozenset(mark_items(state)))
                elif key == op["APPEND"]:
                    item = stack.pop()
                    append_items(stack[-1], [item])
                elif key == op["APPENDS"]:
                    items = mark_items(state)
                    append_items(stack[-1], items)
                elif key == op["SETITEM"]:
                    value = stack.pop()
                    item_key = stack.pop()
                    set_items(stack[-1], [(item_key, value)])
                elif key == op["SETITEMS"]:
                    items = mark_items(state)
                    pairs = [(items[i], items[i + 1])
                             for i in range(0, len(items), 2)]
                    set_items(stack[-1], pairs)
                elif key == op["ADDITEMS"]:
                    items = mark_items(state)
                    target = stack[-1]
                    if isinstance(target, PyInstance):
                        add = interp.get_attr(target, "add", None)
                        for item in items:
                            call_any(add, [item])
                    else:
                        for item in items:
                            target.add(item)
                elif key == op["GET"]:
                    index = int(read_line(state))
                    stack.append(memo[index])
                elif key == op["BINGET"]:
                    stack.append(memo[read_exact(state, 1)[0]])
                elif key == op["LONG_BINGET"]:
                    index = int.from_bytes(
                        read_exact(state, 4), "little")
                    stack.append(memo[index])
                elif key == op["PUT"]:
                    memo[int(read_line(state))] = stack[-1]
                elif key == op["BINPUT"]:
                    memo[read_exact(state, 1)[0]] = stack[-1]
                elif key == op["LONG_BINPUT"]:
                    index = int.from_bytes(
                        read_exact(state, 4), "little")
                    memo[index] = stack[-1]
                elif key == op["MEMOIZE"]:
                    memo[len(memo)] = stack[-1]
                elif key == op["GLOBAL"]:
                    module_name = read_line(state).strip() \
                        .decode("utf-8")
                    qualname = read_line(state).strip() \
                        .decode("utf-8")
                    stack.append(load_find_class(
                        state, module_name, qualname))
                elif key == op["STACK_GLOBAL"]:
                    qualname = stack.pop()
                    module_name = stack.pop()
                    stack.append(load_find_class(
                        state, _unwrap(module_name),
                        _unwrap(qualname)))
                elif key in (op["EXT1"], op["EXT2"], op["EXT4"]):
                    if key == op["EXT1"]:
                        ext_code = read_exact(state, 1)[0]
                    elif key == op["EXT2"]:
                        ext_code = int.from_bytes(
                            read_exact(state, 2), "little")
                    else:
                        ext_code = int.from_bytes(
                            read_exact(state, 4), "little",
                            signed=True)
                    cache = host_copyreg.__extension_cache__
                    if ext_code in cache:
                        stack.append(cache[ext_code])
                    else:
                        registry = \
                            host_copyreg._inverted_registry
                        if ext_code not in registry:
                            raise _Raise(ValueError(
                                "unregistered extension code %d"
                                % ext_code))
                        module_name, qualname = \
                            registry[ext_code]
                        value = load_find_class(
                            state, module_name, qualname)
                        cache[ext_code] = value
                        stack.append(value)
                elif key == op["REDUCE"]:
                    args = stack.pop()
                    func = stack.pop()
                    stack.append(call_any(func, list(args)))
                elif key == op["NEWOBJ"]:
                    args = stack.pop()
                    cls = stack.pop()
                    stack.append(new_instance(
                        cls, list(args), None))
                elif key == op["NEWOBJ_EX"]:
                    kwargs = stack.pop()
                    args = stack.pop()
                    cls = stack.pop()
                    stack.append(new_instance(
                        cls, list(args), dict(kwargs)))
                elif key == op["BUILD"]:
                    state_arg = stack.pop()
                    build_state(stack[-1], state_arg)
                elif key == op["INST"]:
                    module_name = read_line(state).strip() \
                        .decode("utf-8")
                    qualname = read_line(state).strip() \
                        .decode("utf-8")
                    cls = load_find_class(
                        state, module_name, qualname)
                    args = mark_items(state)
                    stack.append(call_any(cls, args))
                elif key == op["OBJ"]:
                    items = mark_items(state)
                    cls, args = items[0], items[1:]
                    stack.append(call_any(cls, args))
                elif key == op["PERSID"]:
                    pid = read_line(state)
                    if pid.endswith(b"\n"):
                        pid = pid[:-1]
                    stack.append(load_persistent(
                        state, pid.decode("utf-8")))
                elif key == op["BINPERSID"]:
                    stack.append(load_persistent(
                        state, stack.pop()))
                elif key == op["NEXT_BUFFER"]:
                    if state["buffers"] is None:
                        raise _Raise(unpickling_error(
                            "pickle stream refers to "
                            "out-of-band data but no *buffers* "
                            "argument was given"))
                    try:
                        stack.append(next(state["buffers"]))
                    except StopIteration:
                        raise _Raise(unpickling_error(
                            "not enough out-of-band buffers"))
                elif key == op["READONLY_BUFFER"]:
                    value = stack[-1]
                    if isinstance(value, pickle_buffer_type):
                        pass
                    elif isinstance(value, (bytes, bytearray)):
                        stack[-1] = memoryview(bytes(value))
                    elif isinstance(value, memoryview):
                        if not value.readonly:
                            stack[-1] = memoryview(
                                value.tobytes())
                else:
                    raise _Raise(unpickling_error(
                        "invalid load key, %r."
                        % chr(code)))

        # -- Pickler / Unpickler classes ----------------------------------
        generated = {}

        def state_of(instance, kind):
            state = instance.dict.get("_pickle_state") \
                if isinstance(instance, PyInstance) else None
            if state is None:
                raise _Raise(pickling_error(
                    "%s.__init__() was not called by %s.__init__()"
                    % (kind, instance.cls.name
                       if isinstance(instance, PyInstance)
                       else type(instance).__name__)))
            return state

        def check_kwargs(func_name, kwargs, allowed):
            for key in kwargs:
                if key not in allowed:
                    raise _Raise(TypeError(
                        "%s got an unexpected keyword argument "
                        "%r" % (func_name, key)))

        def pickler_init(instance, *args, **kwargs):
            check_kwargs("Pickler()", kwargs,
                         ("protocol", "fix_imports",
                          "buffer_callback"))
            if not args:
                raise _Raise(TypeError(
                    "Pickler() missing required argument 'file' "
                    "(pos 1)"))
            if len(args) > 2:
                raise _Raise(TypeError(
                    "Pickler() takes at most 2 arguments "
                    "(%d given)" % len(args)))
            protocol = args[1] if len(args) > 1 else \
                kwargs.get("protocol")
            instance.dict["_pickle_state"] = pickler_state(
                instance, args[0], protocol,
                kwargs.get("fix_imports", True),
                kwargs.get("buffer_callback"))
            return None

        def pickler_dump(instance, *args, **kwargs):
            if len(args) != 1 or kwargs:
                raise _Raise(TypeError(
                    "dump() takes exactly one argument "
                    "(%d given)" % len(args)))
            dump_with_state(state_of(instance, "Pickler"),
                            args[0])
            return None

        def pickler_clear_memo(instance, *args, **kwargs):
            state_of(instance, "Pickler")["memo"].clear()
            return None

        def pickler_persistent_id(instance, *args, **kwargs):
            return None

        def pickler_bin_get(instance):
            return 1 if state_of(instance, "Pickler")["proto"] \
                > 0 else 0

        def pickler_bin_set(instance, value):
            state = state_of(instance, "Pickler")
            if interp.truthy(value):
                if state["proto"] == 0:
                    state["proto"] = 1
            else:
                state["proto"] = 0

        def pickler_fast_get(instance):
            return state_of(instance, "Pickler")["fast"]

        def pickler_fast_set(instance, value):
            state_of(instance, "Pickler")["fast"] = \
                1 if interp.truthy(value) else 0

        def pickler_memo_get(instance):
            return state_of(instance, "Pickler")["memo"]

        def pickler_dispatch_get(instance):
            state = state_of(instance, "Pickler")
            if state["dispatch_table"] is _MISSING:
                raise _Raise(AttributeError("dispatch_table"))
            return state["dispatch_table"]

        def pickler_dispatch_set(instance, value):
            state_of(instance, "Pickler")["dispatch_table"] = \
                _MISSING if value is None else value

        generated["persistent_id"] = _GeneratedMethod(
            pickler_persistent_id, "persistent_id")
        pickler_class = interp.make_class("Pickler", [], {
            "__module__": "_pickle",
            "__qualname__": "Pickler",
            "__init__": _GeneratedMethod(
                pickler_init, "__init__",
                signature=([("self", "POSITIONAL_OR_KEYWORD", _MISSING, _MISSING), ("file", "POSITIONAL_OR_KEYWORD", _MISSING, _MISSING), ("protocol", "POSITIONAL_OR_KEYWORD", None, _MISSING), ("fix_imports", "POSITIONAL_OR_KEYWORD", True, _MISSING), ("buffer_callback", "POSITIONAL_OR_KEYWORD", None, _MISSING)], _MISSING)),
            "dump": _GeneratedMethod(pickler_dump, "dump"),
            "clear_memo": _GeneratedMethod(
                pickler_clear_memo, "clear_memo"),
            "persistent_id": generated["persistent_id"],
            "bin": _Property(pickler_bin_get, pickler_bin_set),
            "fast": _Property(pickler_fast_get,
                              pickler_fast_set),
            "memo": _Property(pickler_memo_get),
            "dispatch_table": _Property(
                pickler_dispatch_get, pickler_dispatch_set),
        })

        def unpickler_init(instance, *args, **kwargs):
            check_kwargs("Unpickler()", kwargs,
                         ("fix_imports", "encoding", "errors",
                          "buffers"))
            if not args:
                raise _Raise(TypeError(
                    "Unpickler() missing required argument "
                    "'file' (pos 1)"))
            if len(args) > 1:
                raise _Raise(TypeError(
                    "Unpickler() takes at most 1 argument "
                    "(%d given)" % len(args)))
            instance.dict["_pickle_state"] = unpickler_state(
                instance, args[0],
                kwargs.get("fix_imports", True),
                kwargs.get("encoding", "ASCII"),
                kwargs.get("errors", "strict"),
                kwargs.get("buffers"))
            return None

        def unpickler_load(instance, *args, **kwargs):
            if args or kwargs:
                raise _Raise(TypeError(
                    "load() takes no arguments (%d given)"
                    % len(args)))
            return load_with_state(
                state_of(instance, "Unpickler"))

        def unpickler_find_class(instance, *args, **kwargs):
            if len(args) != 2:
                raise _Raise(TypeError(
                    "find_class() takes exactly two arguments "
                    "(%d given)" % len(args)))
            state = state_of(instance, "Unpickler")
            return find_class(state, _unwrap(args[0]),
                              _unwrap(args[1]))

        def unpickler_persistent_load(instance, *args, **kwargs):
            raise _Raise(unpickling_error(
                "A load persistent id instruction was "
                "encountered, but no persistent_load function "
                "was specified."))

        def unpickler_memo_get(instance):
            return state_of(instance, "Unpickler")["memo"]

        generated["find_class"] = _GeneratedMethod(
            unpickler_find_class, "find_class")
        generated["persistent_load"] = _GeneratedMethod(
            unpickler_persistent_load, "persistent_load")
        unpickler_class = interp.make_class("Unpickler", [], {
            "__module__": "_pickle",
            "__qualname__": "Unpickler",
            "__init__": _GeneratedMethod(
                unpickler_init, "__init__",
                signature=([("self", "POSITIONAL_OR_KEYWORD", _MISSING, _MISSING), ("file", "POSITIONAL_OR_KEYWORD", _MISSING, _MISSING), ("fix_imports", "KEYWORD_ONLY", True, _MISSING), ("encoding", "KEYWORD_ONLY", 'ASCII', _MISSING), ("errors", "KEYWORD_ONLY", 'strict', _MISSING), ("buffers", "KEYWORD_ONLY", (), _MISSING)], _MISSING)),
            "load": _GeneratedMethod(unpickler_load, "load"),
            "find_class": generated["find_class"],
            "persistent_load": generated["persistent_load"],
            "memo": _Property(unpickler_memo_get),
        })

        # -- module functions ---------------------------------------------
        def dumps(obj, protocol=None, *args, **kwargs):
            if args:
                raise _Raise(TypeError(
                    "dumps() takes at most 2 positional "
                    "arguments (%d given)" % (len(args) + 2)))
            check_kwargs("dumps()", kwargs,
                         ("fix_imports", "buffer_callback"))
            buffer = host_io.BytesIO()
            state = pickler_state(
                None, buffer, protocol,
                kwargs.get("fix_imports", True),
                kwargs.get("buffer_callback"))
            dump_with_state(state, obj)
            return buffer.getvalue()

        def dump(obj, file, protocol=None, *args, **kwargs):
            if args:
                raise _Raise(TypeError(
                    "dump() takes at most 3 positional "
                    "arguments (%d given)" % (len(args) + 3)))
            check_kwargs("dump()", kwargs,
                         ("fix_imports", "buffer_callback"))
            state = pickler_state(
                None, file, protocol,
                kwargs.get("fix_imports", True),
                kwargs.get("buffer_callback"))
            dump_with_state(state, obj)
            return None

        def loads(data, *args, **kwargs):
            if args:
                raise _Raise(TypeError(
                    "loads() takes 1 positional argument but "
                    "%d were given" % (len(args) + 1)))
            check_kwargs("loads()", kwargs,
                         ("fix_imports", "encoding", "errors",
                          "buffers"))
            data = _unwrap(data)
            if isinstance(data, str):
                raise _Raise(TypeError(
                    "a bytes-like object is required, not "
                    "'str'"))
            if isinstance(data, (bytearray, memoryview)):
                data = bytes(data)
            if not isinstance(data, bytes):
                raise _Raise(TypeError(
                    "a bytes-like object is required, not %r"
                    % interp._type_name(data)))
            state = unpickler_state(
                None, None, kwargs.get("fix_imports", True),
                kwargs.get("encoding", "ASCII"),
                kwargs.get("errors", "strict"),
                kwargs.get("buffers"))
            state["data"] = data
            return load_with_state(state)

        def load(file, *args, **kwargs):
            if args:
                raise _Raise(TypeError(
                    "load() takes 1 positional argument but "
                    "%d were given" % (len(args) + 1)))
            check_kwargs("load()", kwargs,
                         ("fix_imports", "encoding", "errors",
                          "buffers"))
            state = unpickler_state(
                None, file, kwargs.get("fix_imports", True),
                kwargs.get("encoding", "ASCII"),
                kwargs.get("errors", "strict"),
                kwargs.get("buffers"))
            return load_with_state(state)

        for _func in (dump, dumps, load, loads):
            _func.__module__ = "_pickle"
            _func.__qualname__ = _func.__name__
        env = Env()
        env.vars["__name__"] = "pickle"
        env.vars["__package__"] = ""
        env.vars["__all__"] = list(host_pickle.__all__)
        env.vars["__doc__"] = host_pickle.__doc__
        env.vars["PickleError"] = pickle_error
        env.vars["PicklingError"] = pickling_error
        env.vars["UnpicklingError"] = unpickling_error
        env.vars["Pickler"] = pickler_class
        env.vars["Unpickler"] = unpickler_class
        env.vars["_Pickler"] = pickler_class
        env.vars["_Unpickler"] = unpickler_class
        env.vars["dump"] = dump
        env.vars["dumps"] = dumps
        env.vars["load"] = load
        env.vars["loads"] = loads
        env.vars["PickleBuffer"] = pickle_buffer_type
        env.vars["DEFAULT_PROTOCOL"] = \
            host_pickle.DEFAULT_PROTOCOL
        env.vars["HIGHEST_PROTOCOL"] = \
            host_pickle.HIGHEST_PROTOCOL
        for _name, _value in op.items():
            env.vars[_name] = _value
        return PyModule("pickle", env)

    def _inspect_module(self):
        # The host inspect module cannot see interpreted objects:
        # signature() died with "no signature found for builtin",
        # isfunction/isclass answered False, and getmembers()
        # leaked the interpreter's own fields.  `import inspect`
        # therefore returns a module implemented here, in
        # Pyroboros itself: signature/getfullargspec are built
        # from the interpreted parameters (real host
        # Signature/Parameter objects, so bind() and friends
        # work), the predicates recognise interpreted
        # functions/methods/classes/modules, and
        # getmembers/getattr_static walk the interpreted
        # namespaces.  Host objects are delegated to the real
        # inspect module.
        interp = self
        host = importlib.import_module("inspect")
        host_functools = importlib.import_module("functools")
        host_linecache = importlib.import_module("linecache")
        Parameter = host.Parameter
        Signature = host.Signature
        empty = Parameter.empty
        kinds = {
            "POSITIONAL_ONLY": Parameter.POSITIONAL_ONLY,
            "POSITIONAL_OR_KEYWORD":
                Parameter.POSITIONAL_OR_KEYWORD,
            "VAR_POSITIONAL": Parameter.VAR_POSITIONAL,
            "KEYWORD_ONLY": Parameter.KEYWORD_ONLY,
            "VAR_KEYWORD": Parameter.VAR_KEYWORD,
        }

        def is_interpreted(obj):
            return isinstance(obj, (
                PyFunction, PyClass, PyInstance, PyModule,
                _GeneratedMethod, _BoundGeneratedMethod,
                _BoundClassMethod, _StaticMethod, _ClassMethod,
                _Property, member_descriptor, _FunctionCode, _Cell,
                frame, traceback))

        def builtin_name(obj):
            # A builtin wrapper (len, print, int, ...) stands
            # for the host builtin of the same name.
            for name, value in interp.builtins.items():
                if value is obj:
                    return name
            # When Pyroboros runs Pyroboros, a value like
            # C.__class__ can be the outer layer's builtin
            # wrapper function instead of this layer's.
            if isinstance(obj, types.FunctionType) and \
                    getattr(obj, "__module__", None) in (
                        "__main__", "pyroboros", "builtins") and \
                    getattr(obj, "__name__", None) in \
                    interp.builtins:
                return obj.__name__
            return None

        def host_builtin(obj):
            name = builtin_name(obj)
            if name is not None and hasattr(_host_builtins, name):
                return getattr(_host_builtins, name)
            return None

        def call_any(func, args, kwargs=None):
            if is_interpreted(func) or isinstance(func, PyInstance):
                return interp.call_value(func, list(args),
                                         kwargs or {}, None)
            try:
                return func(*args, **(kwargs or {}))
            except _Raise:
                raise
            except Exception as exc:
                interp._note_raised(exc)
                raise _Raise(exc)

        def wrapped_of(obj):
            if isinstance(obj, PyFunction):
                if "__wrapped__" in obj.__dict__:
                    return obj.__dict__["__wrapped__"]
                if obj._unbound is not None and \
                        "__wrapped__" in obj._unbound.__dict__:
                    return obj._unbound.__dict__["__wrapped__"]
                return _MISSING
            if isinstance(obj, PyInstance):
                if "__wrapped__" in obj.dict:
                    return obj.dict["__wrapped__"]
                raw = obj.cls.find("__wrapped__")
                if raw is not _MISSING:
                    return interp.bind_maybe(raw, obj)
                return _MISSING
            if isinstance(obj, PyClass):
                raw = obj.find("__wrapped__")
                return _MISSING if raw is _MISSING else raw
            return getattr(obj, "__wrapped__", _MISSING)

        def unwrap(obj, *, stop=None):
            seen = []
            while True:
                if stop is not None and \
                        interp.truthy(call_any(stop, [obj])):
                    return obj
                wrapped = wrapped_of(obj)
                if wrapped is _MISSING:
                    return obj
                if any(wrapped is item for item in seen):
                    raise _Raise(ValueError(
                        "wrapper loop when unwrapping %r"
                        % (interp.to_repr(obj),)))
                seen.append(obj)
                obj = wrapped

        def signature_override(obj):
            if isinstance(obj, PyFunction):
                if "__signature__" in obj.__dict__:
                    return obj.__dict__["__signature__"]
                if obj._unbound is not None and \
                        "__signature__" in obj._unbound.__dict__:
                    return obj._unbound.__dict__["__signature__"]
                return _MISSING
            if isinstance(obj, PyClass):
                raw = obj.find("__signature__")
                return raw
            if isinstance(obj, PyInstance):
                if "__signature__" in obj.dict:
                    return obj.dict["__signature__"]
                raw = obj.cls.find("__signature__")
                if raw is not _MISSING:
                    return interp.bind_maybe(raw, obj)
                return _MISSING
            if isinstance(obj, (_GeneratedMethod,
                                _BoundGeneratedMethod,
                                _BoundClassMethod)):
                return _MISSING
            return getattr(obj, "__signature__", _MISSING)

        def make_parameter(name, kind, default, annotation):
            return Parameter(
                name, kinds[kind],
                default=empty if default is _MISSING
                else _resolve_type(default),
                annotation=empty if annotation is _MISSING
                else _resolve_type(annotation))

        def bound_adjust(parameters):
            # A bound method drops its first parameter, like
            # CPython: *args stays, a keyword-only first
            # parameter is an invalid method signature.
            if not parameters:
                return parameters
            first = parameters[0]
            if first.kind is Parameter.VAR_POSITIONAL:
                return parameters
            if first.kind in (Parameter.POSITIONAL_ONLY,
                              Parameter.POSITIONAL_OR_KEYWORD):
                return parameters[1:]
            raise _Raise(ValueError("invalid method signature"))

        def function_parameters(func):
            params = func.params
            result = []
            for name in params["posonly"]:
                result.append(make_parameter(
                    name, "POSITIONAL_ONLY",
                    func.defaults.get(name, _MISSING),
                    func.annotations.get(name, _MISSING)))
            for name in params["args"]:
                result.append(make_parameter(
                    name, "POSITIONAL_OR_KEYWORD",
                    func.defaults.get(name, _MISSING),
                    func.annotations.get(name, _MISSING)))
            if params["vararg"]:
                result.append(make_parameter(
                    params["vararg"], "VAR_POSITIONAL", _MISSING,
                    func.annotations.get(params["vararg"],
                                         _MISSING)))
            for name in params["kwonly"]:
                result.append(make_parameter(
                    name, "KEYWORD_ONLY",
                    func.kwdefaults.get(name, _MISSING),
                    func.annotations.get(name, _MISSING)))
            if params["kwarg"]:
                result.append(make_parameter(
                    params["kwarg"], "VAR_KEYWORD", _MISSING,
                    func.annotations.get(params["kwarg"],
                                         _MISSING)))
            return result

        def generated_parameters(method):
            if method.signature is not None:
                declared, return_annotation = method.signature
                return [make_parameter(name, kind, default,
                                       annotation)
                        for name, kind, default, annotation
                        in declared], return_annotation
            # Derive from the host function, renaming its first
            # parameter to self.
            try:
                host_sig = host.signature(method.func)
            except (TypeError, ValueError):
                return [make_parameter(
                    "self", "POSITIONAL_OR_KEYWORD", _MISSING,
                    _MISSING),
                    make_parameter("args", "VAR_POSITIONAL",
                                   _MISSING, _MISSING),
                    make_parameter("kwargs", "VAR_KEYWORD",
                                   _MISSING, _MISSING)], _MISSING
            result = []
            for index, param in enumerate(
                    host_sig.parameters.values()):
                name = "self" if index == 0 else param.name
                result.append(Parameter(
                    name, param.kind, default=param.default,
                    annotation=param.annotation))
            return result, host_sig.return_annotation

        def eval_annotation(value, globals_dict, locals_dict,
                            fallback_globals):
            if not isinstance(value, str):
                return value
            env = Env()
            env.vars.update(fallback_globals or {})
            if globals_dict:
                env.vars.update(globals_dict)
            if locals_dict:
                env.vars.update(locals_dict)
            tree = parse(value, "<annotation>")
            if len(tree.body) == 1 and \
                    tree.body[0].kind == "expr":
                return _resolve_type(
                    interp.evaluate(tree.body[0].value, env))
            raise _Raise(ValueError(
                "invalid annotation %r" % value))

        def finish_signature(parameters, return_annotation,
                             eval_str, globals_dict, locals_dict,
                             fallback_globals):
            if eval_str:
                parameters = [
                    Parameter(
                        param.name, param.kind,
                        default=param.default,
                        annotation=eval_annotation(
                            param.annotation, globals_dict,
                            locals_dict, fallback_globals)
                        if param.annotation is not empty else empty)
                    for param in parameters]
                if return_annotation is not _MISSING and \
                        return_annotation is not empty:
                    return_annotation = eval_annotation(
                        return_annotation, globals_dict,
                        locals_dict, fallback_globals)
            return Signature(
                parameters,
                return_annotation=empty
                if return_annotation is _MISSING
                else _resolve_type(return_annotation))

        def raw_in_mro(full_mro, name):
            for entry in full_mro:
                if isinstance(entry, PyClass):
                    if name in entry.namespace:
                        return entry.namespace[name], entry
                elif isinstance(entry, type):
                    if name in entry.__dict__:
                        return entry.__dict__[name], entry
            return _MISSING, None

        def user_defined_method(raw):
            return isinstance(raw, (PyFunction, _GeneratedMethod,
                                    _StaticMethod, _ClassMethod,
                                    types.FunctionType,
                                    _host_builtins.classmethod,
                                    _host_builtins.staticmethod))

        def class_signature(cls, follow, skip_bound, eval_str,
                            globals_dict, locals_dict):
            # A metaclass __call__ wins, like CPython.
            if cls.metaclass is not None:
                raw, _owner = raw_in_mro(
                    cls.metaclass._full_mro, "__call__")
                if raw is not _MISSING and user_defined_method(raw):
                    bound = interp._bind_for_class(raw, cls)
                    return sig_of(bound, follow, skip_bound,
                                  eval_str, globals_dict,
                                  locals_dict)
            new_raw, _new_owner = raw_in_mro(cls._full_mro,
                                             "__new__")
            init_raw, _init_owner = raw_in_mro(cls._full_mro,
                                               "__init__")
            for entry in cls._full_mro:
                if isinstance(entry, PyClass):
                    namespace = entry.namespace
                elif isinstance(entry, type):
                    namespace = entry.__dict__
                else:
                    continue
                if "__new__" in namespace and \
                        user_defined_method(new_raw):
                    return sig_of(new_raw, follow, skip_bound,
                                  eval_str, globals_dict,
                                  locals_dict, force_skip_first=skip_bound)
                if "__init__" in namespace and \
                        user_defined_method(init_raw):
                    return sig_of(init_raw, follow, skip_bound,
                                  eval_str, globals_dict,
                                  locals_dict, force_skip_first=skip_bound)
            # No user __new__/__init__: a host base may still
            # carry a signature (list), or none at all (int,
            # Exception), which CPython reports as a ValueError
            # naming the subclass.
            for entry in cls._full_mro[1:]:
                if isinstance(entry, type) and entry is not object:
                    try:
                        return host.signature(entry)
                    except (TypeError, ValueError):
                        raise _Raise(ValueError(
                            "no signature found for builtin type "
                            "<class '%s.%s'>"
                            % (cls.namespace.get(
                                "__module__", "__main__"),
                               cls.namespace.get(
                                   "__qualname__", cls.name))))
            return Signature([])

        def sig_of(obj, follow=True, skip_bound=True,
                   eval_str=False, globals_dict=None,
                   locals_dict=None, force_skip_first=False):
            if isinstance(obj, (_ClassMethod, _Property)):
                raise _Raise(TypeError(
                    "%r is not a callable object"
                    % interp.to_repr(obj)))
            if follow:
                obj = unwrap(obj, stop=lambda f:
                             signature_override(f) is not _MISSING
                             or (isinstance(f, PyFunction)
                                 and f.bound_self is not None)
                             or isinstance(f, _BoundClassMethod))
            override = signature_override(obj)
            if override is not _MISSING and override is not None:
                if callable(override) and not isinstance(
                        override, Signature):
                    override = call_any(override, [])
                if isinstance(override, str):
                    override = host._signature_fromstr(
                        Signature, obj, override)
                if not isinstance(override, Signature):
                    raise _Raise(TypeError(
                        "unexpected object %r in __signature__ "
                        "attribute" % (override,)))
                return override
            if isinstance(obj, host_functools.partial):
                wrapped = sig_of(obj.func, follow, skip_bound,
                                 eval_str, globals_dict, locals_dict)
                return host._signature_get_partial(wrapped, obj)
            if isinstance(obj, PyFunction):
                parameters = function_parameters(obj)
                if force_skip_first or (skip_bound and
                                        obj.bound_self is not None):
                    parameters = bound_adjust(parameters)
                return finish_signature(
                    parameters,
                    obj.annotations.get("return", _MISSING),
                    eval_str, globals_dict, locals_dict,
                    obj.closure.root().vars)
            if isinstance(obj, _GeneratedMethod):
                parameters, return_annotation = \
                    generated_parameters(obj)
                if force_skip_first:
                    parameters = bound_adjust(parameters)
                return finish_signature(
                    parameters, return_annotation, eval_str,
                    globals_dict, locals_dict, {})
            if isinstance(obj, _BoundGeneratedMethod):
                parameters, return_annotation = \
                    generated_parameters(obj.method)
                if skip_bound or force_skip_first:
                    parameters = bound_adjust(parameters)
                return finish_signature(
                    parameters, return_annotation, eval_str,
                    globals_dict, locals_dict, {})
            if isinstance(obj, _BoundClassMethod):
                if isinstance(obj.func, PyFunction):
                    parameters = function_parameters(obj.func)
                    if skip_bound or force_skip_first:
                        parameters = bound_adjust(parameters)
                    return finish_signature(
                        parameters,
                        obj.func.annotations.get("return",
                                                 _MISSING),
                        eval_str, globals_dict, locals_dict,
                        obj.func.closure.root().vars)
                host_sig = host.signature(obj.func)
                if skip_bound or force_skip_first:
                    return host._signature_bound_method(host_sig)
                return host_sig
            if isinstance(obj, _StaticMethod):
                return sig_of(obj.func, follow, skip_bound,
                              eval_str, globals_dict, locals_dict)
            if isinstance(obj, PyClass):
                return class_signature(obj, follow, skip_bound,
                                       eval_str, globals_dict,
                                       locals_dict)
            if isinstance(obj, PyInstance):
                raw, _owner = raw_in_mro(obj.cls._full_mro,
                                         "__call__")
                if raw is _MISSING or not user_defined_method(raw):
                    raise _Raise(TypeError(
                        "%r is not a callable object"
                        % interp.to_repr(obj)))
                bound = interp.bind_maybe(raw, obj)
                return sig_of(bound, follow, skip_bound, eval_str,
                              globals_dict, locals_dict,
                              force_skip_first=force_skip_first
                              and not skip_bound)
            builtin = host_builtin(obj)
            if builtin is not None:
                obj = builtin
            if not callable(obj):
                raise _Raise(TypeError(
                    "%r is not a callable object" % (obj,)))
            try:
                return host.signature(
                    obj, follow_wrapped=follow,
                    globals=globals_dict, locals=locals_dict,
                    eval_str=eval_str)
            except (TypeError, ValueError) as exc:
                raise _Raise(exc)

        def signature(obj, *, follow_wrapped=True, globals=None,
                      locals=None, eval_str=False):
            return sig_of(obj, follow_wrapped, True, eval_str,
                          globals, locals)

        class _Signature(Signature):
            @classmethod
            def from_callable(cls, obj, *, follow_wrapped=True,
                              globals=None, locals=None,
                              eval_str=False):
                sig = sig_of(obj, follow_wrapped, True, eval_str,
                             globals, locals)
                return cls(list(sig.parameters.values()),
                           return_annotation=sig.return_annotation)

        def getfullargspec(obj):
            # Unlike signature(), this does not follow
            # __wrapped__, and bound methods/classes keep their
            # first parameter, like CPython.
            if isinstance(obj, (_ClassMethod, _Property)) or \
                    not callable(obj):
                raise _Raise(TypeError("unsupported callable"))
            builtin = host_builtin(obj)
            if builtin is not None and not isinstance(
                    obj, (PyFunction, PyClass, PyInstance)):
                try:
                    return host.getfullargspec(builtin)
                except TypeError as exc:
                    raise _Raise(exc)
            if not is_interpreted(obj) and not isinstance(
                    obj, host_functools.partial):
                try:
                    return host.getfullargspec(obj)
                except TypeError as exc:
                    raise _Raise(exc)
            try:
                sig = sig_of(obj, follow=False, skip_bound=False)
            except _Raise as exc:
                if isinstance(exc.value, TypeError):
                    raise _Raise(TypeError("unsupported callable"))
                raise
            args = []
            defaults = []
            varargs = None
            varkw = None
            kwonlyargs = []
            kwonlydefaults = {}
            annotations = {}
            if sig.return_annotation is not empty:
                annotations["return"] = sig.return_annotation
            for param in sig.parameters.values():
                if param.annotation is not empty:
                    annotations[param.name] = param.annotation
                if param.kind in (Parameter.POSITIONAL_ONLY,
                                  Parameter.POSITIONAL_OR_KEYWORD):
                    args.append(param.name)
                    if param.default is not empty:
                        defaults.append(param.default)
                elif param.kind is Parameter.VAR_POSITIONAL:
                    varargs = param.name
                elif param.kind is Parameter.KEYWORD_ONLY:
                    kwonlyargs.append(param.name)
                    if param.default is not empty:
                        kwonlydefaults[param.name] = param.default
                elif param.kind is Parameter.VAR_KEYWORD:
                    varkw = param.name
            return host.FullArgSpec(
                args, varargs, varkw,
                tuple(defaults) if defaults else None,
                kwonlyargs,
                kwonlydefaults if kwonlydefaults else None,
                annotations)

        def getcallargs(func, *positional, **named):
            # CPython's deprecated algorithm, including the
            # order arguments land in the result dict.
            spec = getfullargspec(func)
            args = spec.args
            arg2value = {}
            assigned = []
            for index, arg in enumerate(args):
                if index < len(positional):
                    arg2value[arg] = positional[index]
                    assigned.append(arg)
            if spec.varargs:
                arg2value[spec.varargs] = \
                    positional[len(args):]
            elif len(positional) > len(args):
                raise _Raise(TypeError(
                    "too many positional arguments"))
            if spec.varkw:
                arg2value[spec.varkw] = {}
            for arg in assigned:
                if arg in named:
                    raise _Raise(TypeError(
                        "got multiple values for argument %r"
                        % arg))
            for arg in args[len(assigned):]:
                if arg in named:
                    arg2value[arg] = named.pop(arg)
            for arg in spec.kwonlyargs:
                if arg in named:
                    arg2value[arg] = named.pop(arg)
            if spec.varkw:
                arg2value[spec.varkw].update(named)
            elif named:
                raise _Raise(TypeError(
                    "got an unexpected keyword argument %r"
                    % next(iter(named))))
            if spec.defaults:
                for arg, value in zip(reversed(args),
                                      reversed(spec.defaults)):
                    if arg not in arg2value:
                        arg2value[arg] = value
            if spec.kwonlydefaults:
                for arg, value in spec.kwonlydefaults.items():
                    if arg not in arg2value:
                        arg2value[arg] = value
            missing = [arg for arg in args + spec.kwonlyargs
                       if arg not in arg2value]
            if missing:
                raise _Raise(TypeError(
                    "missing a required argument: %r"
                    % missing[0]))
            return arg2value

        # -- predicates -------------------------------------------------
        def isfunction(obj):
            if _host_builtins.isinstance(obj, _host_builtins.type):
                return False
            if builtin_name(obj) is not None or getattr(
                    obj, "_pyro_object_attr", False):
                return False
            return (isinstance(obj, PyFunction)
                    and obj.bound_self is None) or \
                isinstance(obj, _GeneratedMethod) or \
                isinstance(obj, types.FunctionType)

        def ismethod(obj):
            return (isinstance(obj, PyFunction)
                    and obj.bound_self is not None) or \
                isinstance(obj, (_BoundClassMethod,
                                 _BoundGeneratedMethod,
                                 types.MethodType))

        def isclass(obj):
            if isinstance(obj, PyClass) or \
                    _host_builtins.isinstance(
                        obj, _host_builtins.type):
                return True
            builtin = host_builtin(obj)
            return builtin is not None and isinstance(builtin, type)

        def ismodule(obj):
            return isinstance(obj, (PyModule, types.ModuleType))

        def isbuiltin(obj):
            if getattr(obj, "_pyro_object_attr", False):
                return True
            builtin = host_builtin(obj)
            if builtin is not None:
                return host.isbuiltin(builtin)
            if is_interpreted(obj):
                return False
            return host.isbuiltin(obj)

        def isroutine(obj):
            return isfunction(obj) or ismethod(obj) or \
                isbuiltin(obj) or \
                (not is_interpreted(obj) and host.isroutine(obj))

        def _function_kind(obj):
            # (is_async, is_generator) for a function-like
            # object, following partial, else None.
            if isinstance(obj, host_functools.partial):
                return _function_kind(obj.func)
            if isinstance(obj, PyFunction):
                return obj.is_async, obj.is_generator
            if isinstance(obj, _BoundClassMethod):
                return _function_kind(obj.func)
            return None

        def iscoroutinefunction(obj):
            kind = _function_kind(obj)
            if kind is not None:
                return kind[0] and not kind[1]
            return host.iscoroutinefunction(obj)

        def isgeneratorfunction(obj):
            kind = _function_kind(obj)
            if kind is not None:
                return kind[1] and not kind[0]
            return host.isgeneratorfunction(obj)

        def isasyncgenfunction(obj):
            kind = _function_kind(obj)
            if kind is not None:
                return kind[0] and kind[1]
            return host.isasyncgenfunction(obj)

        def iscoroutine(obj):
            return isinstance(obj, PyroCoroutine) or \
                host.iscoroutine(obj)

        def isgenerator(obj):
            return (isinstance(obj, _ThreadGenerator)
                    and obj._kind == "generator") or \
                host.isgenerator(obj)

        def isasyncgen(obj):
            return isinstance(obj, PyroAsyncGenerator) or \
                host.isasyncgen(obj)

        def isawaitable(obj):
            if isinstance(obj, PyInstance):
                return obj.cls.find("__await__") is not _MISSING
            return host.isawaitable(obj)

        def isabstract(obj):
            if isinstance(obj, PyClass):
                return bool(obj.abstract_methods()) or bool(
                    obj.namespace.get("__abstractmethods__"))
            return host.isabstract(obj)

        def isdatadescriptor(obj):
            if isinstance(obj, (_Property, member_descriptor)):
                return True
            if isinstance(obj, PyInstance):
                return obj.cls.find("__get__") is not _MISSING and \
                    (obj.cls.find("__set__") is not _MISSING or
                     obj.cls.find("__delete__") is not _MISSING)
            return host.isdatadescriptor(obj)

        def ismemberdescriptor(obj):
            return isinstance(obj, member_descriptor) or \
                host.ismemberdescriptor(obj)

        def isgetsetdescriptor(obj):
            if is_interpreted(obj):
                return False
            return host.isgetsetdescriptor(obj)

        def ismethoddescriptor(obj):
            if isinstance(obj, _HostUnboundMethod):
                return True
            if is_interpreted(obj):
                return False
            return host.ismethoddescriptor(obj)

        def ismethodwrapper(obj):
            if is_interpreted(obj):
                return False
            return host.ismethodwrapper(obj)

        def iscode(obj):
            return isinstance(obj, _FunctionCode) or \
                host.iscode(obj)

        # -- members ------------------------------------------------------
        def getmembers(obj, predicate=None):
            results = []
            for name in interp._dir_names(obj):
                try:
                    value = interp.get_attr(obj, name, None)
                except _Raise as exc:
                    if interp._is_attribute_error(exc):
                        continue
                    raise
                if predicate is None or interp.truthy(
                        call_any(predicate, [value])):
                    results.append((name, value))
            return results

        def getmembers_static(obj, predicate=None):
            results = []
            for name in interp._dir_names(obj):
                try:
                    value = getattr_static(obj, name)
                except _Raise as exc:
                    if interp._is_attribute_error(exc):
                        continue
                    raise
                if predicate is None or interp.truthy(
                        call_any(predicate, [value])):
                    results.append((name, value))
            return results

        def getattr_static(obj, name, default=_MISSING):
            result = _getattr_static(obj, name)
            if result is _MISSING:
                if default is not _MISSING:
                    return default
                raise _Raise(AttributeError(name))
            return result

        def _getattr_static(obj, name):
            if isinstance(obj, PyInstance):
                raw, _owner = raw_in_mro(obj.cls._full_mro, name)
                if raw is not _MISSING and isdatadescriptor(raw):
                    return raw
                if name in obj.dict:
                    return obj.dict[name]
                if raw is not _MISSING:
                    return raw
                for cls in obj.cls.mro():
                    if name in cls.own_slots:
                        return member_descriptor(name, cls.name)
                if name == "__dict__" and obj.cls.has_dict:
                    return obj.dict
                if name == "__class__":
                    return obj.cls
                return _MISSING
            if isinstance(obj, PyClass):
                raw, _owner = raw_in_mro(obj._full_mro, name)
                if raw is not _MISSING:
                    return raw
                for cls in obj.mro():
                    if name in cls.own_slots:
                        return member_descriptor(name, cls.name)
                if obj.metaclass is not None:
                    raw, _owner = raw_in_mro(
                        obj.metaclass._full_mro, name)
                    if raw is not _MISSING:
                        return raw
                if name == "__name__":
                    return obj.name
                if name == "__qualname__":
                    return obj.namespace.get("__qualname__",
                                             obj.name)
                if name == "__dict__":
                    return types.MappingProxyType(obj.namespace)
                if name == "__weakref__" and \
                        interp._weakref_supported(obj):
                    return member_descriptor("__weakref__", obj.name)
                if name == "__annotations__":
                    return obj.namespace.get("__annotations__", {})
                if name == "__bases__":
                    return tuple(
                        object if base is OBJECT_CLASS
                        else _resolve_type(base)
                        for base in obj.bases)
                if name == "__mro__":
                    return tuple(obj._full_mro)
                return _MISSING
            if isinstance(obj, PyModule):
                return obj.env.vars.get(name, _MISSING)
            if isinstance(obj, PyFunction):
                if name in obj.__dict__:
                    return obj.__dict__[name]
                try:
                    return interp.get_attr(obj, name, None)
                except _Raise:
                    return _MISSING
            try:
                return host.getattr_static(obj, name)
            except AttributeError:
                return _MISSING

        def classify_class_attrs(cls):
            if not isinstance(cls, PyClass):
                return host.classify_class_attrs(cls)
            results = []
            for name in interp._dir_names(cls):
                raw = _getattr_static(cls, name)
                if raw is _MISSING:
                    continue
                _found, owner = raw_in_mro(cls._full_mro, name)
                if owner is None:
                    owner = cls if name in ("__dict__",
                                            "__weakref__") \
                        else object
                if owner is OBJECT_CLASS:
                    owner = object
                if isinstance(raw, _ClassMethod) or isinstance(
                        raw, _host_builtins.classmethod):
                    kind = "class method"
                elif isinstance(raw, _StaticMethod) or isinstance(
                        raw, _host_builtins.staticmethod):
                    kind = "static method"
                elif isinstance(raw, _Property) or isinstance(
                        raw, _host_builtins.property):
                    kind = "property"
                elif isinstance(raw, (PyFunction, _GeneratedMethod,
                                      types.FunctionType)):
                    kind = "method"
                else:
                    kind = "data"
                results.append(host.Attribute(name, kind, owner,
                                              raw))
            return results

        # -- doc / annotations -------------------------------------------
        def getdoc(obj):
            if isinstance(obj, PyFunction):
                doc = obj.doc
            elif isinstance(obj, _BoundClassMethod):
                doc = obj.func.doc if isinstance(
                    obj.func, PyFunction) else getattr(
                        obj.func, "__doc__", None)
            elif isinstance(obj, _Property):
                doc = obj.doc
            elif isinstance(obj, PyClass):
                doc = None
                for entry in obj._full_mro:
                    if isinstance(entry, PyClass):
                        candidate = entry.namespace.get("__doc__")
                    elif isinstance(entry, type):
                        candidate = entry.__dict__.get("__doc__")
                    else:
                        candidate = None
                    if candidate is not None:
                        doc = candidate
                        break
            elif isinstance(obj, PyInstance):
                raw, _owner = raw_in_mro(obj.cls._full_mro,
                                         "__doc__")
                doc = None if raw is _MISSING else raw
            elif isinstance(obj, PyModule):
                doc = obj.env.vars.get("__doc__")
            elif isinstance(obj, _GeneratedMethod):
                doc = None
            else:
                return host.getdoc(obj)
            if isinstance(doc, str):
                return host.cleandoc(doc)
            return None

        def get_annotations(obj, *, globals=None, locals=None,
                            eval_str=False):
            if isinstance(obj, PyFunction):
                annotations = dict(obj.annotations)
                fallback = obj.closure.root().vars
            elif isinstance(obj, PyClass):
                annotations = dict(
                    obj.namespace.get("__annotations__", {}))
                module = interp.modules.get(
                    obj.namespace.get("__module__"))
                fallback = module.env.vars if isinstance(
                    module, PyModule) else {}
            elif isinstance(obj, PyModule):
                annotations = dict(
                    obj.env.vars.get("__annotations__", {}))
                fallback = obj.env.vars
            else:
                return host.get_annotations(
                    obj, globals=globals, locals=locals,
                    eval_str=eval_str)
            if eval_str:
                annotations = {
                    name: eval_annotation(value, globals, locals,
                                          fallback)
                    for name, value in annotations.items()}
            return annotations

        # -- mro / file / module ------------------------------------------
        def getmro(cls):
            if isinstance(cls, PyClass):
                return tuple(
                    object if entry is OBJECT_CLASS else entry
                    for entry in cls._full_mro)
            return host.getmro(cls)

        def getclasstree(classes, unique=False):
            classes = list(classes)
            if not any(isinstance(cls, PyClass) for cls in classes):
                return host.getclasstree(classes, unique=unique)
            # CPython's algorithm: order by MRO, then nest each
            # class under its bases.
            def bases_of(cls):
                if isinstance(cls, PyClass):
                    return tuple(
                        object if base is OBJECT_CLASS
                        else _resolve_type(base)
                        for base in cls.bases)
                return cls.__bases__

            def mro_of(cls):
                return list(getmro(cls)) if isinstance(
                    cls, PyClass) else list(cls.__mro__)

            ordered = []
            for cls in classes:
                for entry in mro_of(cls):
                    if not any(entry is seen for seen in ordered):
                        ordered.append(entry)
            children = {}
            for cls in ordered:
                for base in bases_of(cls) if cls is not object \
                        else ():
                    children.setdefault(base, [])
                    if not any(cls is seen
                               for seen in children[base]):
                        children[base].append(cls)

            def build(cls, seen):
                result = [(cls, bases_of(cls)
                           if cls is not object else ())]
                kids = []
                for child in children.get(cls, []):
                    if unique and any(child is item
                                      for item in seen):
                        continue
                    kids.extend(build(child, seen + [child]))
                if kids:
                    result.append(kids)
                return result

            roots = [cls for cls in ordered
                     if cls is object or not any(
                         base in ordered
                         for base in bases_of(cls))]
            result = []
            for root in roots:
                result.extend(build(root, [root]))
            return result

        def getfile(obj):
            if isinstance(obj, frame):
                return obj.f_code.co_filename
            if isinstance(obj, PyFunction):
                return obj.filename
            if isinstance(obj, _BoundClassMethod) and isinstance(
                    obj.func, PyFunction):
                return obj.func.filename
            if isinstance(obj, PyClass):
                if obj.filename is not None:
                    return obj.filename
                raise _Raise(TypeError(
                    "%r is a built-in class"
                    % interp.to_repr(obj)))
            if isinstance(obj, PyModule):
                filename = obj.env.vars.get("__file__")
                if filename is not None:
                    return filename
                raise _Raise(TypeError(
                    "%r is a built-in module" % (obj.name,)))
            try:
                return host.getfile(obj)
            except TypeError as exc:
                raise _Raise(exc)

        def getsourcefile(obj):
            filename = getfile(obj)
            if filename.endswith((".py", ".pyw")):
                return filename
            raise _Raise(TypeError(
                "source code not available for %r" % (filename,)))

        def getmodule(obj):
            name = None
            if isinstance(obj, frame):
                name = obj.f_globals.get("__name__")
            elif isinstance(obj, PyFunction):
                name = obj.module_name
            elif isinstance(obj, PyClass):
                name = obj.namespace.get("__module__")
            elif isinstance(obj, PyInstance):
                name = obj.cls.namespace.get("__module__")
            elif isinstance(obj, PyModule):
                return obj
            if name is not None:
                module = interp.modules.get(name)
                if module is not None:
                    return module
                return sys.modules.get(name)
            return host.getmodule(obj)

        def getsourcelines(obj):
            filename = None
            line = None
            if isinstance(obj, frame):
                # CPython cannot get source lines for a frame.
                raise _Raise(OSError("could not get source code"))
            if isinstance(obj, PyFunction):
                filename, line = obj.filename, obj.line
            elif isinstance(obj, PyClass):
                filename, line = obj.filename, obj.line
            elif isinstance(obj, _BoundClassMethod) and isinstance(
                    obj.func, PyFunction):
                filename, line = obj.func.filename, obj.func.line
            if filename is None or not line:
                try:
                    return host.getsourcelines(obj)
                except (TypeError, OSError) as exc:
                    raise _Raise(exc)
            try:
                with open(filename, "r",
                          encoding="utf-8") as handle:
                    lines = handle.readlines()
            except OSError:
                raise _Raise(OSError("could not get source code"))
            start = line - 1
            if start >= len(lines):
                raise _Raise(OSError("could not get source code"))
            indent = len(lines[start]) - len(
                lines[start].lstrip())
            # Include decorators directly above.
            while start > 0:
                previous = lines[start - 1]
                stripped = previous.strip()
                prev_indent = len(previous) - len(
                    previous.lstrip())
                if stripped.startswith("@") and \
                        prev_indent == indent:
                    start -= 1
                else:
                    break
            end = start + 1
            while end < len(lines):
                text = lines[end]
                if text.strip():
                    text_indent = len(text) - len(text.lstrip())
                    if text_indent <= indent:
                        break
                end += 1
            while end > start + 1 and not lines[end - 1].strip():
                end -= 1
            return lines[start:end], start + 1

        def getsource(obj):
            lines, _start = getsourcelines(obj)
            return "".join(lines)

        def getgeneratorstate(gen):
            if isinstance(gen, _ThreadGenerator):
                if gen._finished:
                    return host.GEN_CLOSED
                if gen._started:
                    return host.GEN_SUSPENDED
                return host.GEN_CREATED
            return host.getgeneratorstate(gen)

        # -- frames ---------------------------------------------------
        # Only interpreted frames exist here: the shim's own host
        # frames never appear, so stack()[0] is the caller and
        # currentframe() is the interpreted frame running now.
        def isframe(obj):
            return isinstance(obj, frame) or host.isframe(obj)

        def currentframe():
            record = interp._current_record()
            return record.materialize() if record is not None \
                else None

        def frame_info(record, lineno, context):
            code_context = None
            index = None
            if context > 0:
                start = lineno - 1 - context // 2
                try:
                    lines = host_linecache.getlines(
                        record.filename)[start:start + context]
                except Exception:
                    lines = None
                if lines:
                    code_context = lines
                    index = min(lineno - 1 - start,
                                len(lines) - 1)
            return host.FrameInfo(record.materialize(),
                                  record.filename, lineno,
                                  record.name, code_context,
                                  index)

        def getframeinfo(frm, context=1):
            if isinstance(frm, frame):
                record = frm._record
                return frame_info(record, record.line, context)
            return host.getframeinfo(frm, context)

        def getouterframes(frm, context=1):
            if isinstance(frm, frame):
                result = []
                record = frm._record
                while record is not None:
                    result.append(frame_info(
                        record, record.line, context))
                    record = record.back
                return result
            return host.getouterframes(frm, context)

        def getinnerframes(tb, context=1):
            if isinstance(tb, traceback):
                result = []
                while tb is not None:
                    if isinstance(tb, traceback):
                        frm = tb.tb_frame
                        if frm is not None:
                            result.append(frame_info(
                                frm._record, tb.tb_lineno,
                                context))
                        tb = tb.tb_next
                    else:
                        result.extend(
                            host.getinnerframes(tb, context))
                        break
                return result
            return host.getinnerframes(tb, context)

        def stack(context=1):
            record = interp._current_record()
            result = []
            while record is not None:
                result.append(frame_info(
                    record, record.line, context))
                record = record.back
            return result

        def trace(context=1):
            if not interp.exception_stack:
                return []
            entries = _traceback_entries(
                interp.exception_stack[-1])
            if not entries:
                return []
            return [frame_info(entry[3], entry[1], context)
                    for entry in entries if len(entry) > 3
                    and entry[3] is not None]

        def getargvalues(frm):
            if isinstance(frm, frame):
                code = frm.f_code
                varnames = code.co_varnames
                count = code.co_argcount + code.co_kwonlyargcount
                args = list(varnames[:count])
                varargs = None
                keywords = None
                if code.co_flags & 0x04:  # CO_VARARGS
                    varargs = varnames[count]
                    count += 1
                if code.co_flags & 0x08:  # CO_VARKEYWORDS
                    keywords = varnames[count]
                return host.ArgInfo(args, varargs, keywords,
                                    frm.f_locals)
            return host.getargvalues(frm)

        def getclosurevars(func):
            if not isinstance(func, PyFunction):
                return host.getclosurevars(func)
            # CPython's algorithm: nonlocals from co_freevars,
            # globals/builtins/unbound from co_names.
            nonlocals = {}
            for name in _true_freevars(func):
                if name == "__class__" and \
                        func.owner_class is not None:
                    nonlocals[name] = func.owner_class
                    continue
                env = func.closure
                while env is not None and env.parent is not None:
                    if not env.is_class and name in env.vars:
                        nonlocals[name] = env.vars[name]
                        break
                    env = env.parent
            globals_dict = func.closure.root().vars \
                if func.closure is not None else {}
            globals_found = {}
            builtins_found = {}
            unbound = set()
            for name in _code_names(func):
                if name in ("None", "True", "False"):
                    continue
                if name in globals_dict:
                    globals_found[name] = globals_dict[name]
                elif name in interp.builtins:
                    builtins_found[name] = interp.builtins[name]
                else:
                    unbound.add(name)
            return host.ClosureVars(nonlocals, globals_found,
                                    builtins_found, unbound)

        env = Env()
        env.vars["__name__"] = "inspect"
        env.vars["__package__"] = ""
        env.vars["__doc__"] = host.__doc__
        env.vars["__all__"] = list(host.__all__)
        # Everything else from the host module first (the
        # constants, Parameter, BoundArguments, cleandoc,
        # iskeyword, ...), then the interpreted-aware overrides.
        for name, value in vars(host).items():
            if not name.startswith("__"):
                env.vars[name] = value
        overrides = {
            "Signature": _Signature,
            "signature": signature,
            "getfullargspec": getfullargspec,
            "getcallargs": getcallargs,
            "unwrap": unwrap,
            "isfunction": isfunction,
            "ismethod": ismethod,
            "isclass": isclass,
            "ismodule": ismodule,
            "isbuiltin": isbuiltin,
            "isroutine": isroutine,
            "iscoroutinefunction": iscoroutinefunction,
            "isgeneratorfunction": isgeneratorfunction,
            "isasyncgenfunction": isasyncgenfunction,
            "iscoroutine": iscoroutine,
            "isgenerator": isgenerator,
            "isasyncgen": isasyncgen,
            "isawaitable": isawaitable,
            "isabstract": isabstract,
            "isdatadescriptor": isdatadescriptor,
            "ismemberdescriptor": ismemberdescriptor,
            "isgetsetdescriptor": isgetsetdescriptor,
            "ismethoddescriptor": ismethoddescriptor,
            "ismethodwrapper": ismethodwrapper,
            "iscode": iscode,
            "getmembers": getmembers,
            "getmembers_static": getmembers_static,
            "getattr_static": getattr_static,
            "classify_class_attrs": classify_class_attrs,
            "getdoc": getdoc,
            "get_annotations": get_annotations,
            "getmro": getmro,
            "getclasstree": getclasstree,
            "getfile": getfile,
            "getsourcefile": getsourcefile,
            "getmodule": getmodule,
            "getsourcelines": getsourcelines,
            "getsource": getsource,
            "getgeneratorstate": getgeneratorstate,
            "isframe": isframe,
            "currentframe": currentframe,
            "getframeinfo": getframeinfo,
            "getouterframes": getouterframes,
            "getinnerframes": getinnerframes,
            "stack": stack,
            "trace": trace,
            "getargvalues": getargvalues,
            "getclosurevars": getclosurevars,
        }
        for name, value in overrides.items():
            if hasattr(value, "__name__"):
                value.__module__ = "inspect"
                value.__qualname__ = name
            env.vars[name] = value
        return PyModule("inspect", env)


    def _traceback_module(self):
        # The host traceback module cannot see interpreted
        # exceptions or frames: format_exc() answered
        # "NoneType: None" inside an except block (the host
        # exception state is empty), extract_stack() leaked
        # the interpreter's own host frames, and a chained
        # exception printed Pyroboros internals.  `import
        # traceback` therefore returns a module implemented
        # here, in Pyroboros itself, over the interpreted
        # frame/traceback objects: only interpreted frames
        # ever appear, chaining and exception groups format
        # like CPython, and source lines come from linecache
        # (shared with the interpreted program, so a program
        # that registers lines there is honoured).
        interp = self
        host = importlib.import_module("traceback")
        host_linecache = importlib.import_module("linecache")

        class _Sentinel:
            def __repr__(self):
                return "<implicit>"

        sentinel = _Sentinel()
        cause_message = (
            "\nThe above exception was the direct cause "
            "of the following exception:\n\n")
        context_message = (
            "\nDuring handling of the above exception, "
            "another exception occurred:\n\n")

        def get(obj, name, default=None):
            if isinstance(obj, (PyInstance, PyClass, PyModule,
                                PyFunction)):
                try:
                    return interp.get_attr(obj, name, None)
                except _Raise:
                    return default
            return getattr(obj, name, default)

        def type_of(value):
            if isinstance(value, PyInstance):
                return value.cls
            if isinstance(value, PyClass):
                return type
            return type(value)

        def type_name_of(value):
            if isinstance(value, PyInstance):
                return value.cls.name
            return type(value).__name__

        def exc_is(value, host_cls):
            if isinstance(value, PyInstance):
                return any(isinstance(klass, type) and
                           issubclass(klass, host_cls)
                           for klass in value.cls._full_mro)
            return isinstance(value, host_cls)

        def type_is(exc_type, host_cls):
            if isinstance(exc_type, PyClass):
                return any(isinstance(klass, type) and
                           issubclass(klass, host_cls)
                           for klass in exc_type._full_mro)
            return isinstance(exc_type, type) and \
                issubclass(exc_type, host_cls)

        def safe_string(value, what, use_repr=False):
            try:
                if use_repr:
                    return interp.to_repr(value)
                return interp.to_str(value)
            except (_Raise, Exception):
                return "<%s %s() failed>" % (
                    what, "repr" if use_repr else "str")

        def write_to(file, text):
            # CPython's print functions write each chunk with
            # print(chunk, file=file, end=""), which is a
            # write of the chunk and a write of the empty end.
            if file is None:
                file = sys.stderr
            if isinstance(file, PyInstance):
                write = interp.get_attr(file, "write", None)
                interp.call_value(write, [text], {}, None)
                interp.call_value(write, [""], {}, None)
            else:
                file.write(text)
                file.write("")

        # -- FrameSummary / StackSummary ------------------------

        class FrameSummary:
            __slots__ = ("filename", "lineno", "end_lineno",
                         "colno", "end_colno", "name", "_line",
                         "locals")
            __module__ = "traceback"

            def __init__(self, filename, lineno, name, *,
                         lookup_line=True, locals=None, line=None,
                         end_lineno=None, colno=None,
                         end_colno=None):
                self.filename = filename
                self.lineno = lineno
                self.name = name
                self._line = line
                if lookup_line:
                    self.line
                self.locals = {
                    key: safe_string(value, "local", True)
                    for key, value in locals.items()} \
                    if locals else None
                self.end_lineno = end_lineno
                self.colno = colno
                self.end_colno = end_colno

            def __eq__(self, other):
                if isinstance(other, FrameSummary) or \
                        isinstance(other, host.FrameSummary):
                    return (self.filename == other.filename and
                            self.lineno == other.lineno and
                            self.name == other.name and
                            self.locals == other.locals)
                if isinstance(other, tuple):
                    return (self.filename, self.lineno,
                            self.name, self.line) == other
                return NotImplemented

            def __getitem__(self, pos):
                return (self.filename, self.lineno, self.name,
                        self.line)[pos]

            def __iter__(self):
                return iter([self.filename, self.lineno,
                             self.name, self.line])

            def __repr__(self):
                return ("<FrameSummary file %s, line %s in %s>"
                        % (self.filename, self.lineno, self.name))

            def __len__(self):
                return 4

            @property
            def _original_line(self):
                self.line
                return self._line

            @property
            def line(self):
                if self._line is None:
                    if self.lineno is None:
                        return None
                    self._line = host_linecache.getline(
                        self.filename, self.lineno)
                return self._line.strip()

        def frame_summary_of(frm, lineno, lookup_lines,
                             capture_locals):
            code = get(frm, "f_code")
            filename = get(code, "co_filename")
            name = get(code, "co_name")
            locals_dict = None
            if capture_locals:
                locals_dict = get(frm, "f_locals")
            return FrameSummary(
                filename, lineno, name, lookup_line=False,
                locals=locals_dict), filename

        def extract_frames(frame_gen, limit, lookup_lines,
                           capture_locals, cls=None):
            # Limit semantics follow CPython's extract: it
            # applies to the generator's order (walk_tb is
            # outermost first, walk_stack innermost first,
            # and extract_stack reverses afterwards), so a
            # positive limit keeps the first entries the
            # generator yields and a negative limit the last.
            if limit is None:
                limit = getattr(sys, "tracebacklimit", None)
                if limit is not None and limit < 0:
                    limit = 0
            if limit is not None:
                limit = interp._index_value(limit, None)
                if not isinstance(limit, int):
                    # CPython's islice/deque reject these with
                    # these messages.
                    if limit >= 0:
                        raise _Raise(ValueError(
                            "Stop argument for islice() must be "
                            "None or an integer: 0 <= x <= "
                            "sys.maxsize."))
                    raise _Raise(TypeError(
                        "an integer is required"))
                limit = int(limit)
            pairs = []
            if limit is not None and limit == 0:
                return (cls or StackSummary)()
            for frm, lineno in frame_gen:
                pairs.append((frm, lineno))
                if limit is not None and limit >= 0 and \
                        len(pairs) >= limit:
                    break
            if limit is not None and limit < 0:
                pairs = pairs[limit:]
            result = (cls or StackSummary)()
            filenames = set()
            for frm, lineno in pairs:
                summary, filename = frame_summary_of(
                    frm, lineno, lookup_lines, capture_locals)
                filenames.add(filename)
                result.append(summary)
            for filename in filenames:
                try:
                    host_linecache.checkcache(filename)
                except Exception:
                    pass
            if lookup_lines:
                for summary in result:
                    summary.line
            return result

        class StackSummary(list):
            __module__ = "traceback"

            @classmethod
            def extract(cls, frame_gen, *, limit=None,
                        lookup_lines=True, capture_locals=False):
                return extract_frames(frame_gen, limit,
                                      lookup_lines,
                                      capture_locals, cls)

            @classmethod
            def from_list(cls, a_list):
                result = StackSummary()
                for entry in interp.iterate(a_list, None):
                    if isinstance(entry, FrameSummary):
                        result.append(entry)
                    elif isinstance(entry, host.FrameSummary):
                        result.append(FrameSummary(
                            entry.filename, entry.lineno,
                            entry.name, lookup_line=False,
                            line=entry._original_line,
                            locals=None,
                            end_lineno=entry.end_lineno,
                            colno=entry.colno,
                            end_colno=entry.end_colno))
                        result[-1].locals = entry.locals
                    else:
                        filename, lineno, name, line = \
                            interp.iterate(entry, None) \
                            if isinstance(entry, PyInstance) \
                            else entry
                        result.append(FrameSummary(
                            filename, lineno, name, line=line))
                return result

            def format_frame_summary(self, frame_summary):
                row = []
                row.append('  File "%s", line %s, in %s\n' % (
                    frame_summary.filename,
                    frame_summary.lineno, frame_summary.name))
                if frame_summary.line:
                    stripped = frame_summary.line.strip()
                    row.append("    %s\n" % stripped)
                    line = frame_summary._original_line
                    if frame_summary.colno is not None and \
                            frame_summary.end_colno is not None \
                            and line:
                        # Column carets for a summary that
                        # carries positions (Pyroboros frames
                        # have none, so this is for summaries
                        # the program built itself).
                        start = len(line.encode("utf-8")[
                            :frame_summary.colno].decode(
                                "utf-8", "replace"))
                        end = len(line.encode("utf-8")[
                            :frame_summary.end_colno].decode(
                                "utf-8", "replace"))
                        if frame_summary.lineno != \
                                frame_summary.end_lineno:
                            end = len(line.rstrip())
                        if end - start < len(stripped):
                            stripped_chars = len(line) - len(
                                frame_summary.line.lstrip())
                            row.append("    " + " " * (
                                start + 1 - stripped_chars)
                                + "^" * max(end - start, 1)
                                + "\n")
                if frame_summary.locals:
                    for key in sorted(frame_summary.locals):
                        row.append("    %s = %s\n" % (
                            key, frame_summary.locals[key]))
                return "".join(row)

            def format(self):
                # Long runs of the same frame (recursion)
                # collapse after the first few, like CPython.
                result = []
                last_file = None
                last_line = None
                last_name = None
                count = 0
                for summary in self:
                    formatted = self.format_frame_summary(
                        summary)
                    if formatted is None:
                        continue
                    if last_file is None or \
                            last_file != summary.filename or \
                            last_line is None or \
                            last_line != summary.lineno or \
                            last_name is None or \
                            last_name != summary.name:
                        if count > 3:
                            count -= 3
                            result.append(
                                "  [Previous line repeated %d "
                                "more time%s]\n" % (
                                    count,
                                    "s" if count > 1 else ""))
                        last_file = summary.filename
                        last_line = summary.lineno
                        last_name = summary.name
                        count = 0
                    count += 1
                    if count > 3:
                        continue
                    result.append(formatted)
                if count > 3:
                    count -= 3
                    result.append(
                        "  [Previous line repeated %d more "
                        "time%s]\n" % (
                            count, "s" if count > 1 else ""))
                return result

        # -- "Did you mean" suggestions -------------------------

        def substitution_cost(a, b):
            if a == b:
                return 0
            if a.lower() == b.lower():
                return 1
            return 2

        def levenshtein(a, b, max_cost):
            if a == b:
                return 0
            pre = 0
            while pre < len(a) and pre < len(b) and \
                    a[pre] == b[pre]:
                pre += 1
            a = a[pre:]
            b = b[pre:]
            post = 0
            while post < len(a) and post < len(b) and \
                    a[-1 - post] == b[-1 - post]:
                post += 1
            if post:
                a = a[:-post]
                b = b[:-post]
            if not a or not b:
                return 2 * (len(a) + len(b))
            if len(a) > 40 or len(b) > 40:
                return max_cost + 1
            if len(b) < len(a):
                a, b = b, a
            if (len(b) - len(a)) * 2 > max_cost:
                return max_cost + 1
            row = [2 * i for i in range(len(a) + 1)]
            result = 0
            for bindex in range(len(b)):
                bchar = b[bindex]
                distance = result = bindex * 2
                minimum = None
                for index in range(len(a)):
                    substitute = distance + substitution_cost(
                        bchar, a[index])
                    distance = row[index]
                    insert_delete = min(result, distance) + 2
                    result = min(insert_delete, substitute)
                    row[index] = result
                    if minimum is None or result < minimum:
                        minimum = result
                if minimum is not None and minimum > max_cost:
                    return max_cost + 1
            return result

        def suggestion_for(wrong_name, candidates):
            if not wrong_name or not isinstance(wrong_name, str):
                return None
            if len(candidates) > 750 or len(wrong_name) > 40:
                return None
            best_distance = len(wrong_name)
            suggestion = None
            for candidate in candidates:
                if candidate == wrong_name or \
                        not isinstance(candidate, str):
                    continue
                max_distance = (len(candidate) +
                                len(wrong_name) + 3) * 2 // 6
                max_distance = min(max_distance,
                                   best_distance - 1)
                current = levenshtein(wrong_name, candidate,
                                      max_distance)
                if current > max_distance:
                    continue
                if suggestion is None or \
                        current < best_distance:
                    suggestion = candidate
                    best_distance = current
            return suggestion

        def compute_suggestion(value, tb, wrong_name):
            if not wrong_name or not isinstance(wrong_name, str):
                return None
            if exc_is(value, AttributeError):
                obj = get(value, "obj")
                if obj is None:
                    return None
                try:
                    candidates = interp.builtins["dir"](obj)
                except (_Raise, Exception):
                    return None
                return suggestion_for(wrong_name, candidates)
            if exc_is(value, ImportError):
                module_name = get(value, "name")
                module = interp.modules.get(module_name)
                if module is None:
                    try:
                        module = importlib.import_module(
                            module_name)
                    except Exception:
                        return None
                return suggestion_for(
                    wrong_name, interp.module_names(module))
            # NameError: names visible in the innermost frame.
            if tb is None:
                return None
            innermost = tb
            while get(innermost, "tb_next") is not None:
                innermost = get(innermost, "tb_next")
            frm = get(innermost, "tb_frame")
            if frm is None:
                return None
            locals_dict = get(frm, "f_locals") or {}
            globals_dict = get(frm, "f_globals") or {}
            builtins_dict = get(frm, "f_builtins") or {}
            if isinstance(builtins_dict, PyModule):
                builtins_dict = builtins_dict.env.vars
            candidates = (list(locals_dict) + list(globals_dict)
                          + list(builtins_dict))
            if "self" in locals_dict:
                try:
                    interp.get_attr(locals_dict["self"],
                                    wrong_name, None)
                except (_Raise, Exception):
                    pass
                else:
                    return "self." + wrong_name
            return suggestion_for(wrong_name, candidates)

        # -- TracebackException ---------------------------------

        class _PrintContext:
            def __init__(self):
                self.exception_group_depth = 0
                self.need_close = False

            def indent(self):
                return " " * (2 * self.exception_group_depth)

            def emit(self, text, margin_char=None):
                if margin_char is None:
                    margin_char = "|"
                prefix = self.indent()
                if self.exception_group_depth:
                    prefix += margin_char + " "
                if isinstance(text, str):
                    pieces = [text]
                else:
                    pieces = text
                for piece in pieces:
                    # One chunk per piece, every line indented,
                    # like CPython's emit.
                    yield "".join(prefix + line for line in
                                  piece.splitlines(True))

        def final_exc_line(etype, value_str):
            if value_str is None or not value_str:
                return "%s\n" % etype
            return "%s: %s\n" % (etype, value_str)

        class TracebackException:
            __module__ = "traceback"

            def __init__(self, exc_type, exc_value,
                         exc_traceback, *, limit=None,
                         lookup_lines=True, capture_locals=False,
                         compact=False, max_group_width=15,
                         max_group_depth=10, _seen=None):
                is_recursive = _seen is not None
                if _seen is None:
                    _seen = set()
                _seen.add(id(exc_value))
                self.max_group_width = max_group_width
                self.max_group_depth = max_group_depth
                self.stack = extract_frames(
                    walk_tb(exc_traceback), limit, lookup_lines,
                    capture_locals)
                self.exc_type = exc_type
                self._str = safe_string(exc_value, "exception")
                try:
                    if isinstance(exc_value, PyInstance):
                        self.__notes__ = exc_value.dict.get(
                            "__notes__")
                    else:
                        self.__notes__ = getattr(
                            exc_value, "__notes__", None)
                except Exception as exc:
                    self.__notes__ = [
                        "Ignored error getting __notes__: %s"
                        % safe_string(exc, "__notes__", True)]
                if exc_type is not None and \
                        type_is(exc_type, SyntaxError):
                    self.filename = get(exc_value, "filename")
                    lineno = get(exc_value, "lineno")
                    self.lineno = str(lineno) \
                        if lineno is not None else None
                    end_lineno = get(exc_value, "end_lineno")
                    self.end_lineno = str(end_lineno) \
                        if end_lineno is not None else None
                    self.text = get(exc_value, "text")
                    self.offset = get(exc_value, "offset")
                    self.end_offset = get(exc_value, "end_offset")
                    msg = get(exc_value, "msg")
                    if msg is None and isinstance(
                            exc_value, PyInstance):
                        args = exc_value.dict.get("args", ())
                        msg = args[0] if args else None
                    self.msg = msg
                elif exc_type is not None and \
                        type_is(exc_type, ImportError) and \
                        get(exc_value, "name_from") is not None:
                    suggestion = compute_suggestion(
                        exc_value, exc_traceback,
                        get(exc_value, "name_from"))
                    if suggestion:
                        self._str += ". Did you mean: '%s'?" \
                            % suggestion
                elif exc_type is not None and \
                        (type_is(exc_type, NameError) or
                         type_is(exc_type, AttributeError)) and \
                        get(exc_value, "name") is not None:
                    wrong_name = get(exc_value, "name")
                    suggestion = compute_suggestion(
                        exc_value, exc_traceback, wrong_name)
                    if suggestion:
                        self._str += ". Did you mean: '%s'?" \
                            % suggestion
                    if type_is(exc_type, NameError) and \
                            isinstance(wrong_name, str) and \
                            wrong_name in \
                            sys.stdlib_module_names:
                        if suggestion:
                            self._str += (" Or did you forget "
                                          "to import '%s'"
                                          % wrong_name)
                        else:
                            self._str += (". Did you forget to "
                                          "import '%s'"
                                          % wrong_name)
                if lookup_lines:
                    for summary in self.stack:
                        summary.line
                self.__suppress_context__ = \
                    _get_suppress_context(exc_value) \
                    if exc_value is not None else False
                if not is_recursive:
                    queue = [(self, exc_value)]
                    while queue:
                        te, value = queue.pop()
                        cause_value = _get_chain(
                            value, "__cause__") \
                            if value is not None else None
                        if cause_value is not None and \
                                id(cause_value) not in _seen:
                            cause = TracebackException(
                                type_of(cause_value), cause_value,
                                _get_traceback(cause_value),
                                limit=limit,
                                lookup_lines=lookup_lines,
                                capture_locals=capture_locals,
                                max_group_width=max_group_width,
                                max_group_depth=max_group_depth,
                                _seen=_seen)
                        else:
                            cause = None
                        if compact:
                            need_context = (
                                cause is None and
                                value is not None and
                                not _get_suppress_context(value))
                        else:
                            need_context = True
                        context_value = _get_chain(
                            value, "__context__") \
                            if value is not None else None
                        if context_value is not None and \
                                need_context and \
                                id(context_value) not in _seen:
                            context = TracebackException(
                                type_of(context_value),
                                context_value,
                                _get_traceback(context_value),
                                limit=limit,
                                lookup_lines=lookup_lines,
                                capture_locals=capture_locals,
                                max_group_width=max_group_width,
                                max_group_depth=max_group_depth,
                                _seen=_seen)
                        else:
                            context = None
                        if value is not None and \
                                _is_group_value(value):
                            exceptions = []
                            for sub in _group_exceptions(value):
                                exceptions.append(
                                    TracebackException(
                                        type_of(sub), sub,
                                        _get_traceback(sub),
                                        limit=limit,
                                        lookup_lines=lookup_lines,
                                        capture_locals=
                                        capture_locals,
                                        max_group_width=
                                        max_group_width,
                                        max_group_depth=
                                        max_group_depth,
                                        _seen=_seen))
                        else:
                            exceptions = None
                        te.__cause__ = cause
                        te.__context__ = context
                        te.exceptions = exceptions
                        if cause is not None:
                            queue.append((cause, cause_value))
                        if context is not None:
                            queue.append((context, context_value))
                        if exceptions is not None:
                            queue.extend(zip(
                                exceptions,
                                _group_exceptions(value)))

            @classmethod
            def from_exception(cls, exc, *args, **kwargs):
                return cls(type_of(exc), exc,
                           _get_traceback(exc)
                           if _is_exception_value(exc) else None,
                           *args, **kwargs)

            def __eq__(self, other):
                if isinstance(other, TracebackException):
                    return self.__dict__ == other.__dict__
                return NotImplemented

            def __str__(self):
                return self._str

            def format_exception_only(self):
                if self.exc_type is None:
                    yield final_exc_line(None, self._str)
                    return
                stype = get(self.exc_type, "__qualname__") or \
                    get(self.exc_type, "__name__") or \
                    str(self.exc_type)
                smod = get(self.exc_type, "__module__")
                if smod not in ("__main__", "builtins"):
                    if not isinstance(smod, str):
                        smod = "<unknown>"
                    stype = smod + "." + stype
                if not type_is(self.exc_type, SyntaxError):
                    yield final_exc_line(stype, self._str)
                else:
                    for line in self._format_syntax_error(stype):
                        yield line
                notes = self.__notes__
                if isinstance(notes, (list, tuple)):
                    for note in notes:
                        text = safe_string(note, "note")
                        for line in text.split("\n"):
                            yield line + "\n"
                elif notes is not None:
                    yield "%s\n" % safe_string(
                        notes, "__notes__", True)

            def _format_syntax_error(self, stype):
                filename_suffix = ""
                if self.lineno is not None:
                    yield '  File "%s", line %s\n' % (
                        self.filename or "<string>", self.lineno)
                elif self.filename is not None:
                    filename_suffix = " (%s)" % self.filename
                text = self.text
                if text is not None:
                    rtext = text.rstrip("\n")
                    ltext = rtext.lstrip(" \n\f")
                    spaces = len(rtext) - len(ltext)
                    yield "    %s\n" % ltext
                    if self.offset is not None:
                        offset = self.offset
                        end_offset = self.end_offset \
                            if self.end_offset not in (None, 0) \
                            else offset
                        if offset == end_offset or \
                                end_offset == -1:
                            end_offset = offset + 1
                        colno = offset - 1 - spaces
                        end_colno = end_offset - 1 - spaces
                        if colno >= 0:
                            caretspace = "".join(
                                char if char.isspace() else " "
                                for char in ltext[:colno])
                            yield "    %s%s\n" % (
                                caretspace,
                                "^" * (end_colno - colno))
                msg = self.msg or "<no detail available>"
                yield "%s: %s%s\n" % (stype, msg, filename_suffix)

            def format(self, *, chain=True, _ctx=None):
                if _ctx is None:
                    _ctx = _PrintContext()
                output = []
                exc = self
                if chain:
                    while exc is not None:
                        if exc.__cause__ is not None:
                            chained_msg = cause_message
                            chained_exc = exc.__cause__
                        elif exc.__context__ is not None and \
                                not exc.__suppress_context__:
                            chained_msg = context_message
                            chained_exc = exc.__context__
                        else:
                            chained_msg = None
                            chained_exc = None
                        output.append((chained_msg, exc))
                        exc = chained_exc
                else:
                    output.append((None, exc))
                for msg, exc in reversed(output):
                    if msg is not None:
                        for line in _ctx.emit(msg):
                            yield line
                    if exc.exceptions is None:
                        if exc.stack:
                            for line in _ctx.emit(
                                    "Traceback (most recent "
                                    "call last):\n"):
                                yield line
                            for line in _ctx.emit(
                                    exc.stack.format()):
                                yield line
                        for line in _ctx.emit(
                                exc.format_exception_only()):
                            yield line
                    elif _ctx.exception_group_depth > \
                            self.max_group_depth:
                        for line in _ctx.emit(
                                "... (max_group_depth is %s)\n"
                                % self.max_group_depth):
                            yield line
                    else:
                        is_toplevel = \
                            _ctx.exception_group_depth == 0
                        if is_toplevel:
                            _ctx.exception_group_depth += 1
                        if exc.stack:
                            for line in _ctx.emit(
                                    "Exception Group Traceback "
                                    "(most recent call last):\n",
                                    margin_char="+" if is_toplevel
                                    else None):
                                yield line
                            for line in _ctx.emit(
                                    exc.stack.format()):
                                yield line
                        for line in _ctx.emit(
                                exc.format_exception_only()):
                            yield line
                        num_excs = len(exc.exceptions)
                        if self.max_group_width is None or \
                                num_excs <= self.max_group_width:
                            count = num_excs
                        else:
                            count = self.max_group_width + 1
                        _ctx.need_close = False
                        for index in range(count):
                            last = index == count - 1
                            if last:
                                _ctx.need_close = True
                            truncated = \
                                self.max_group_width is not None \
                                and index >= self.max_group_width
                            title = "..." if truncated \
                                else str(index + 1)
                            yield (_ctx.indent() +
                                   ("+-" if index == 0 else "  ") +
                                   "+---------------- %s "
                                   "----------------\n" % title)
                            _ctx.exception_group_depth += 1
                            if not truncated:
                                for line in exc.exceptions[
                                        index].format(
                                            chain=chain, _ctx=_ctx):
                                    yield line
                            else:
                                remaining = num_excs - \
                                    self.max_group_width
                                plural = "s" if remaining > 1 \
                                    else ""
                                for line in _ctx.emit(
                                        "and %d more exception%s\n"
                                        % (remaining, plural)):
                                    yield line
                            if last and _ctx.need_close:
                                yield (_ctx.indent() +
                                       "+----------------------"
                                       "--------------\n")
                                _ctx.need_close = False
                            _ctx.exception_group_depth -= 1
                        if is_toplevel:
                            _ctx.exception_group_depth = 0

            def print(self, *, file=None, chain=True):
                for line in self.format(chain=chain):
                    write_to(file, line)

        # -- walking / extracting --------------------------------

        def walk_tb(tb):
            while tb is not None:
                yield get(tb, "tb_frame"), get(tb, "tb_lineno")
                tb = get(tb, "tb_next")

        def walk_stack(f):
            if f is None:
                record = interp._current_record()
                f = record.materialize() \
                    if record is not None else None
            while f is not None:
                yield f, get(f, "f_lineno")
                f = get(f, "f_back")

        def extract_tb(tb, limit=None):
            return extract_frames(walk_tb(tb), limit, True, False)

        def extract_stack(f=None, limit=None):
            if f is None:
                record = interp._current_record()
                f = record.materialize() \
                    if record is not None else None
            stack = extract_frames(walk_stack(f), limit, True,
                                   False)
            stack.reverse()
            return stack

        def format_list(extracted_list):
            return StackSummary.from_list(extracted_list).format()

        def print_list(extracted_list, file=None):
            for item in StackSummary.from_list(
                    extracted_list).format():
                write_to(file, item)

        def format_tb(tb, limit=None):
            return extract_tb(tb, limit=limit).format()

        def print_tb(tb, limit=None, file=None):
            print_list(extract_tb(tb, limit=limit), file=file)

        def format_stack(f=None, limit=None):
            return format_list(extract_stack(f, limit=limit))

        def print_stack(f=None, limit=None, file=None):
            print_list(extract_stack(f, limit=limit), file=file)

        def clear_frames(tb):
            while tb is not None:
                frm = get(tb, "tb_frame")
                if frm is not None:
                    try:
                        if isinstance(frm, PyInstance):
                            interp.call_value(
                                interp.get_attr(frm, "clear",
                                                None),
                                [], {}, None)
                        else:
                            frm.clear()
                    except (_Raise, RuntimeError):
                        pass
                tb = get(tb, "tb_next")

        # -- exception formatting --------------------------------

        def parse_value_tb(exc, value, tb):
            if (value is sentinel) != (tb is sentinel):
                raise _Raise(ValueError(
                    "Both or neither of value and tb must "
                    "be given"))
            if value is sentinel:
                if exc is not None:
                    if _is_exception_value(exc):
                        return exc, _get_traceback(exc)
                    raise _Raise(TypeError(
                        "Exception expected for value, %s found"
                        % type_name_of(exc)))
                return None, None
            return value, tb

        def print_exception(exc, /, value=sentinel, tb=sentinel,
                            limit=None, file=None, chain=True):
            value, tb = parse_value_tb(exc, value, tb)
            te = TracebackException(type_of(value), value, tb,
                                    limit=limit, compact=True)
            te.print(file=file, chain=chain)

        def format_exception(exc, /, value=sentinel, tb=sentinel,
                             limit=None, chain=True):
            value, tb = parse_value_tb(exc, value, tb)
            te = TracebackException(type_of(value), value, tb,
                                    limit=limit, compact=True)
            return list(te.format(chain=chain))

        def format_exception_only(exc, /, value=sentinel):
            if value is sentinel:
                value = exc
            te = TracebackException(type_of(value), value, None,
                                    compact=True)
            return list(te.format_exception_only())

        def current_exception():
            if interp.exception_stack:
                return interp.exception_stack[-1]
            return None

        def print_exc(limit=None, file=None, chain=True):
            print_exception(current_exception(), limit=limit,
                            file=file, chain=chain)

        def format_exc(limit=None, chain=True):
            return "".join(format_exception(
                current_exception(), limit=limit, chain=chain))

        def print_last(limit=None, file=None, chain=True):
            if not hasattr(sys, "last_exc") and \
                    not hasattr(sys, "last_type"):
                raise _Raise(ValueError("no last exception"))
            if hasattr(sys, "last_exc"):
                print_exception(sys.last_exc, limit, file, chain)
            else:
                print_exception(sys.last_type, sys.last_value,
                                sys.last_traceback, limit, file,
                                chain)

        env = Env()
        env.vars["__name__"] = "traceback"
        env.vars["__package__"] = ""
        env.vars["__doc__"] = host.__doc__
        env.vars["__all__"] = list(host.__all__)
        # Everything else from the host module first, then the
        # interpreted-aware overrides.
        for name, value in vars(host).items():
            if not name.startswith("__"):
                env.vars[name] = value
        overrides = {
            "FrameSummary": FrameSummary,
            "StackSummary": StackSummary,
            "TracebackException": TracebackException,
            "extract_tb": extract_tb,
            "extract_stack": extract_stack,
            "format_list": format_list,
            "print_list": print_list,
            "format_tb": format_tb,
            "print_tb": print_tb,
            "format_stack": format_stack,
            "print_stack": print_stack,
            "clear_frames": clear_frames,
            "walk_tb": walk_tb,
            "walk_stack": walk_stack,
            "print_exception": print_exception,
            "format_exception": format_exception,
            "format_exception_only": format_exception_only,
            "print_exc": print_exc,
            "format_exc": format_exc,
            "print_last": print_last,
        }
        for name, value in overrides.items():
            try:
                value.__module__ = "traceback"
                value.__qualname__ = name
            except Exception:
                pass
            env.vars[name] = value
        return PyModule("traceback", env)


    # -- imports ------------------------------------------------------------------------
    def module_names(self, module):
        if isinstance(module, PyModule):
            return list(module.env.vars.keys())
        return dir(module)

    def import_module(self, dotted, node):
        if dotted in self.modules:
            return self.modules[dotted]
        parts = dotted.split(".")
        # Local .py files are interpreted by Pyroboros itself.
        path = os.path.join(self.base_dir, *parts) + ".py"
        package_init = os.path.join(self.base_dir, *parts, "__init__.py")
        if os.path.isfile(path) or os.path.isfile(package_init):
            filename = path if os.path.isfile(path) else package_init
            env = Env()
            env.vars["__name__"] = dotted
            env.vars["__file__"] = filename
            module = PyModule(dotted, env)
            self.modules[dotted] = module
            with open(filename, "r", encoding="utf-8") as handle:
                source = handle.read()
            old_base = self.base_dir
            self.base_dir = os.path.dirname(os.path.abspath(filename))
            try:
                self.run(source, filename, env)
            finally:
                self.base_dir = old_base
            return module
        if dotted == "dataclasses":
            # The host module cannot process interpreted classes;
            # serve the shim implemented above instead.  A local
            # dataclasses.py (checked just above) still wins.
            module = self._dataclasses_module()
            self.modules[dotted] = module
            return module
        if dotted in ("json", "json.encoder", "json.decoder",
                      "json.scanner"):
            # Same reason: the host encoder rejects interpreted
            # host-type subclass instances.  A local json.py
            # (checked just above) still wins.
            module, submodules = self._json_module()
            self.modules["json"] = module
            self.modules.update(submodules)
            return self.modules[dotted]
        if dotted == "copy":
            # Same reason: the host module cannot see interpreted
            # objects (deepcopy died on the instance bookkeeping,
            # a shallow copy aliased the instance __dict__).  A
            # local copy.py (checked just above) still wins.
            module = self._copy_module()
            self.modules[dotted] = module
            return module
        if dotted == "inspect":
            # Same reason: the host module cannot see interpreted
            # functions/classes.  A local inspect.py (checked
            # just above) still wins.
            module = self._inspect_module()
            self.modules[dotted] = module
            return module
        if dotted == "traceback":
            # Same reason: the host module cannot see
            # interpreted exceptions or frames.  A local
            # traceback.py (checked just above) still wins.
            module = self._traceback_module()
            self.modules[dotted] = module
            return module
        if dotted == "pickle":
            # Same reason: the host module cannot see interpreted
            # objects (dumps died on the instance bookkeeping).
            # A local pickle.py (checked just above) still wins.
            module = self._pickle_module()
            self.modules[dotted] = module
            return module
        try:
            module = importlib.import_module(dotted)
        except Exception as exc:
            raise _Raise(exc)
        self.modules[dotted] = module
        return module


class _BoundClassMethod:
    def __init__(self, interp, func, cls):
        self.interp = interp
        self.func = func
        self.cls = cls
        # Like a real bound method, so copy/pickle can reduce
        # it to getattr(cls, name).
        self.__self__ = cls
        self.__func__ = func
        self.__name__ = func.name if isinstance(func, PyFunction) \
            else getattr(func, "__name__", None)
        self.__qualname__ = func.qualname \
            if isinstance(func, PyFunction) \
            else getattr(func, "__qualname__", self.__name__)

    def __call__(self, *args, **kwargs):
        return _host_call(self.interp.call_value, self.func,
                          [self.cls] + list(args), kwargs, None)

    def __repr__(self):
        return "<bound method %s of %r>" % (
            self.__qualname__, self.cls)


class _PyIterator:
    def __init__(self, interp, iterator, node):
        self.interp = interp
        self.iterator = iterator
        self.node = node

    def __iter__(self):
        return self

    def __next__(self):
        if isinstance(self.iterator, PyInstance):
            method = self.iterator.cls.lookup("__next__")
            if method is None:
                raise TypeError("iterator has no __next__")
            try:
                return self.interp.call_value(
                    self.interp.bind_maybe(method, self.iterator), [], {},
                    self.node)
            except _Raise as exc:
                if self.interp.exception_matches(exc.value,
                                                 StopIteration):
                    # Keep the value: `yield from` returns it.
                    # A subclass counts too, like CPython, and
                    # next() re-raises the original with its
                    # real type (see _next).
                    stop = _return_stop_iteration(
                        _stop_value(exc.value))
                    stop._pyro_original = exc.value
                    raise stop
                raise
        return next(self.iterator)

    def send(self, value):
        # Lets a hand-written __await__ iterator be driven like a
        # generator: send(None) is next(), send(v) goes to its send().
        if isinstance(self.iterator, PyInstance):
            method = self.iterator.cls.lookup("send")
            if method is not None:
                try:
                    return self.interp.call_value(
                        self.interp.bind_maybe(method, self.iterator),
                        [value], {}, self.node)
                except _Raise as exc:
                    if self.interp.exception_matches(
                            exc.value, StopIteration):
                        stop = _return_stop_iteration(
                            _stop_value(exc.value))
                        stop._pyro_original = exc.value
                        raise stop
                    raise
        if value is not None:
            raise TypeError("can't send non-None value to this iterator")
        return next(self)

    def throw(self, exc):
        if isinstance(self.iterator, PyInstance):
            method = self.iterator.cls.lookup("throw")
            if method is not None:
                try:
                    return self.interp.call_value(
                        self.interp.bind_maybe(method,
                                               self.iterator),
                        [exc], {}, self.node)
                except _Raise as raised:
                    if self.interp.exception_matches(
                            raised.value, StopIteration):
                        stop = _return_stop_iteration(
                            _stop_value(raised.value))
                        stop._pyro_original = raised.value
                        raise stop
                    raise
        _raise_value(exc)


# -- collections.abc virtual subclasses -------------------------------------
# An interpreted class cannot be registered with a host ABC
# (ABCMeta.register only takes real classes) and the host
# __subclasshook__ cannot see its methods, so registration and
# the subclasshook checks are kept here, keyed by the ABC.
# Registration propagates to the ABC's superclasses and to
# subclasses of the registered class, like CPython.

_ABC_REGISTRY = {}

_ABC_HOOK_REQUIREMENTS = {
    "Iterable": ("__iter__",),
    "Iterator": ("__iter__", "__next__"),
    "Sized": ("__len__",),
    "Container": ("__contains__",),
    "Callable": ("__call__",),
    "Awaitable": ("__await__",),
    "AsyncIterable": ("__aiter__",),
    "AsyncIterator": ("__aiter__", "__anext__"),
    "Buffer": ("__buffer__",),
}


def _abc_register(abc, cls):
    entry = _ABC_REGISTRY.setdefault(id(abc), (abc, []))
    if not any(registered is cls for registered in entry[1]):
        entry[1].append(cls)
    return cls


def _abc_is_registered(abc, cls):
    """True when cls (or a base of it) was registered with abc
    or with a subclass of abc."""
    for registered_abc, classes in _ABC_REGISTRY.values():
        if not (isinstance(registered_abc, type) and
                isinstance(abc, type) and
                issubclass(registered_abc, abc)):
            continue
        for registered in classes:
            if registered is cls:
                return True
            if isinstance(cls, PyClass) and \
                    isinstance(registered, PyClass) and \
                    cls.is_subclass_of(registered):
                return True
    return False


def _abc_hook_matches(abc, cls):
    """The __subclasshook__ verdict for an interpreted class:
    Hashable is about __hash__ not being None, the rest about
    the required methods being defined (not None)."""
    if not isinstance(abc, type) or \
            abc.__module__ != "collections.abc":
        return False
    if abc.__qualname__ == "Hashable":
        return cls.find("__hash__") is not None
    requirements = _ABC_HOOK_REQUIREMENTS.get(abc.__qualname__)
    if requirements is None:
        return False
    return all(cls.find(name) is not _MISSING and
               cls.find(name) is not None
               for name in requirements)


def _abc_class_matches(abc, cls):
    """issubclass(cls, abc) for an interpreted cls and a host
    ABC: a real base, a registration, or the subclasshook."""
    for klass in cls._full_mro:
        if isinstance(klass, type) and isinstance(abc, type) and \
                issubclass(klass, abc):
            return True
    return _abc_is_registered(abc, cls) or \
        _abc_hook_matches(abc, cls)


# --------------------------------------------------------------------------
# Builtins
# --------------------------------------------------------------------------

def make_builtins(interp):
    def _print(*args, sep=" ", end="\n", file=None, flush=False):
        text = sep.join(interp.to_str(arg) for arg in args) + end
        (file or sys.stdout).write(text)
        if flush:
            (file or sys.stdout).flush()

    def _len(value):
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__len__")
            if method is not None:
                result = interp.call_value(
                    interp.bind_maybe(method, value), [], {}, None)
                result = _unwrap(result)
                if not isinstance(result, int):
                    raise TypeError(
                        "%r object cannot be interpreted as an "
                        "integer" % type(result).__name__)
                if result < 0:
                    raise ValueError("__len__() should return >= 0")
                return int(result)
            payload = _payload(value)
            if payload is not _MISSING:
                try:
                    return len(payload)
                except TypeError:
                    raise TypeError(
                        "object of type %r has no len()"
                        % value.cls.name)
            raise TypeError(
                "object of type %r has no len()" % value.cls.name)
        return len(value)

    def _str(value="", *args):
        if args:
            return str(_unwrap(value), *args)
        return interp.to_str(value)

    def _repr(value):
        return interp.to_repr(value)

    def _type(value, bases=None, namespace=None, **kwargs):
        if bases is not None or namespace is not None:
            # type(name, bases, namespace) builds a class.
            namespace = dict(namespace or {})
            namespace.setdefault(
                "__module__",
                interp.current_globals().get("__name__", "__main__"))
            namespace.setdefault("__qualname__", value)
            return interp.make_class(value, list(bases or []),
                                     namespace, None, kwargs, None)
        if isinstance(value, PyInstance):
            return value.cls
        if isinstance(value, PyClass):
            return value.metaclass if value.metaclass is not None \
                else type
        if isinstance(value, PyFunction):
            return types.MethodType if value.bound_self is not None \
                else types.FunctionType
        if isinstance(value, (_BoundClassMethod,
                              _BoundGeneratedMethod)):
            return types.MethodType
        if isinstance(value, _GeneratedMethod):
            return types.FunctionType
        if isinstance(value, PyModule):
            return types.ModuleType
        if isinstance(value, _Property):
            return _host_builtins.property
        if isinstance(value, _StaticMethod):
            return _host_builtins.staticmethod
        if isinstance(value, _ClassMethod):
            return _host_builtins.classmethod
        if isinstance(value, member_descriptor):
            return types.MemberDescriptorType
        if isinstance(value, _FunctionCode):
            return types.CodeType
        if isinstance(value, frame):
            return types.FrameType
        if isinstance(value, traceback):
            return types.TracebackType
        if isinstance(value, _Cell):
            return types.CellType
        pyro_class = getattr(value, "_pyroboros_class", None)
        if pyro_class is not None:
            return pyro_class
        resolved = _resolve_type(value)
        if resolved is not value:
            return type
        return type(value)

    def _isinstance(value, cls):
        if isinstance(cls, tuple):
            return any(_isinstance(value, c) for c in cls)
        if _is_generic_alias(cls):
            raise TypeError("Subscripted generics cannot be used "
                            "with class and instance checks")
        if _is_type_alias(cls):
            raise TypeError("isinstance() arg 2 must be a type, a "
                            "tuple of types, or a union")
        if cls is _type:
            return isinstance(value, (PyClass, type))
        if cls is OBJECT_CLASS:
            return True
        if isinstance(value, _HOST_BASE_EXCEPTION_GROUP) and \
                (cls is EXCEPTION_GROUP_CLASS or
                 cls is BASE_EXCEPTION_GROUP_CLASS):
            return cls is BASE_EXCEPTION_GROUP_CLASS or \
                isinstance(value, _HOST_EXCEPTION_GROUP)
        if _is_group_value(value) and \
                (cls is _HOST_EXCEPTION_GROUP or
                 cls is _HOST_BASE_EXCEPTION_GROUP):
            return cls is _HOST_BASE_EXCEPTION_GROUP or \
                value.cls.is_subclass_of(EXCEPTION_GROUP_CLASS)
        cls = _resolve_type(cls)
        if isinstance(value, PyClass) and isinstance(cls, PyClass):
            metaclass = value.metaclass
            return metaclass is not None and \
                metaclass.is_subclass_of(cls)
        if isinstance(value, PyInstance) and isinstance(cls, PyClass):
            return value.cls.is_subclass_of(cls)
        pyro_class = getattr(value, "_pyroboros_class", None)
        if pyro_class is not None and isinstance(cls, PyClass):
            return pyro_class.is_subclass_of(cls)
        if isinstance(value, PyInstance) and isinstance(cls, type):
            if cls is object:
                return True
            # A host ABC matches through a real base, a
            # registration, or its __subclasshook__ seeing the
            # interpreted class's methods.
            return _abc_class_matches(cls, value.cls)
        if isinstance(value, PyClass) and isinstance(cls, type):
            if cls is collections.abc.Callable:
                return True
            return cls is object or cls is type
        if cls is types.FunctionType:
            return (isinstance(value, PyFunction)
                    and value.bound_self is None) or \
                isinstance(value, _GeneratedMethod) or \
                isinstance(value, types.FunctionType)
        if cls is types.MethodType:
            return (isinstance(value, PyFunction)
                    and value.bound_self is not None) or \
                isinstance(value, (_BoundClassMethod,
                                   _BoundGeneratedMethod,
                                   types.MethodType))
        if cls is types.ModuleType:
            return isinstance(value, (PyModule, types.ModuleType))
        if cls is _host_builtins.property:
            return isinstance(value, (_Property,
                                       _host_builtins.property))
        if cls is types.MemberDescriptorType:
            return isinstance(value, member_descriptor) or \
                isinstance(value, types.MemberDescriptorType)
        if cls is types.FrameType:
            return isinstance(value, (frame, types.FrameType))
        if cls is types.TracebackType:
            return isinstance(value, (traceback,
                                      types.TracebackType))
        if cls is types.CodeType:
            return isinstance(value, (_FunctionCode,
                                      types.CodeType))
        if isinstance(cls, type):
            return isinstance(value, cls)
        return False

    def _issubclass(cls, base):
        if isinstance(base, tuple):
            return any(_issubclass(cls, b) for b in base)
        if _is_generic_alias(base) or _is_generic_alias(cls):
            raise TypeError("Subscripted generics cannot be used "
                            "with class and instance checks")
        if _is_type_alias(base) or _is_type_alias(cls):
            raise TypeError("issubclass() arg 1 must be a class")
        if base is _type:
            if isinstance(cls, PyClass):
                return cls.is_metaclass
            return isinstance(cls, type) and issubclass(cls, type)
        if base is OBJECT_CLASS:
            return True
        if isinstance(cls, type) and \
                issubclass(cls, _HOST_BASE_EXCEPTION_GROUP) and \
                (base is EXCEPTION_GROUP_CLASS or
                 base is BASE_EXCEPTION_GROUP_CLASS):
            return base is BASE_EXCEPTION_GROUP_CLASS or \
                issubclass(cls, _HOST_EXCEPTION_GROUP)
        if isinstance(cls, PyClass) and \
                cls.is_subclass_of(BASE_EXCEPTION_GROUP_CLASS) and \
                (base is _HOST_EXCEPTION_GROUP or
                 base is _HOST_BASE_EXCEPTION_GROUP):
            return base is _HOST_BASE_EXCEPTION_GROUP or \
                cls.is_subclass_of(EXCEPTION_GROUP_CLASS)
        cls = _resolve_type(cls)
        base = _resolve_type(base)
        if isinstance(cls, PyClass) and isinstance(base, PyClass):
            return cls.is_subclass_of(base)
        if isinstance(cls, PyClass) and isinstance(base, type):
            if base is object:
                return True
            return _abc_class_matches(base, cls)
        if isinstance(cls, type) and isinstance(base, type):
            return issubclass(cls, base)
        return False

    def _iter(value):
        return interp.iterate(value, None)

    def _next(iterator, *default):
        try:
            return next(interp.iterate(iterator, None)
                        if isinstance(iterator, PyInstance) else iterator)
        except StopIteration as stop:
            if default:
                return default[0]
            original = getattr(stop, "_pyro_original", None)
            if original is not None:
                # A hand-written iterator raised a StopIteration
                # subclass: next() propagates it with its real
                # type, like CPython.
                interp._note_context(original)
                raise _Raise(original)
            interp._note_context(stop)
            raise

    def _aiter(*args):
        if len(args) != 1:
            raise TypeError("aiter expected 1 argument, got %d"
                            % len(args))
        value = args[0]
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__aiter__")
            if method is None:
                raise TypeError("'%s' object is not an async "
                                "iterable" % value.cls.name)
            return interp.call_value(
                interp.bind_maybe(method, value), [], {}, None)
        method = getattr(value, "__aiter__", None)
        if method is None:
            raise TypeError("'%s' object is not an async iterable"
                            % type(value).__name__)
        return method()

    def _anext(*args):
        if not 1 <= len(args) <= 2:
            raise TypeError("anext expected at most 2 arguments, "
                            "got %d" % len(args))
        iterator = args[0]
        if isinstance(iterator, PyInstance):
            method = iterator.cls.lookup("__anext__")
            if method is None:
                raise TypeError("'%s' object is not an async "
                                "iterator" % iterator.cls.name)
            awaitable = interp.call_value(
                interp.bind_maybe(method, iterator), [], {}, None)
        else:
            method = getattr(iterator, "__anext__", None)
            if method is None:
                raise TypeError("'%s' object is not an async "
                                "iterator"
                                % type(iterator).__name__)
            awaitable = method()
        if len(args) == 2:
            return _AnextDefault(interp, awaitable, args[1])
        return awaitable

    def _sorted(iterable, key=None, reverse=False):
        items = list(interp.iterate(iterable, None)) \
            if isinstance(iterable, PyInstance) else list(iterable)
        if key is not None:
            return sorted(items, key=lambda v: interp.call_value(
                key, [v], {}, None), reverse=reverse)
        # User objects need their __lt__ honoured: sort via comparisons.
        if items and isinstance(items[0], PyInstance):
            from functools import cmp_to_key

            def compare(a, b):
                if interp.compare("<", a, b, None):
                    return -1
                if interp.compare("<", b, a, None):
                    return 1
                return 0

            return sorted(items, key=cmp_to_key(compare), reverse=reverse)
        return sorted(items, reverse=reverse)

    def _getattr(obj, name, *default):
        try:
            return interp.get_attr(obj, name, None)
        except _Raise as exc:
            if interp._is_attribute_error(exc):
                if default:
                    return default[0]
                raise _Raise(AttributeError(
                    "%r object has no attribute %r"
                    % (type(obj).__name__, name)))
            raise

    def _hasattr(obj, name):
        try:
            interp.get_attr(obj, name, None)
            return True
        except _Raise as exc:
            if interp._is_attribute_error(exc):
                return False
            raise

    def _globals():
        return interp.current_globals()

    def _locals():
        return interp.current_locals()

    def _vars(*args):
        if len(args) > 1:
            raise TypeError("vars expected at most 1 argument, "
                            "got %d" % len(args))
        if not args:
            # vars() without arguments is locals(), like CPython.
            return interp.current_locals()
        obj = args[0]
        if isinstance(obj, PyInstance):
            if not obj.cls.has_dict:
                raise TypeError("vars() argument must have __dict__")
            return obj.dict
        if isinstance(obj, PyClass):
            return types.MappingProxyType(obj.namespace)
        if isinstance(obj, PyModule):
            return obj.env.vars
        return vars(obj)

    def _dir(*args):
        if len(args) > 1:
            raise TypeError("dir expected at most 1 argument, "
                            "got %d" % len(args))
        if not args:
            # dir() without arguments lists the local names.
            return sorted(interp.current_locals())
        return interp._dir_names(args[0])

    def _callable(value):
        if isinstance(value, (PyFunction, PyClass)):
            return True
        if isinstance(value, PyInstance):
            return value.cls.lookup("__call__") is not None
        return callable(value)

    def _super(cls=None, instance=None):
        if cls is None:
            raise RuntimeError("super(): no arguments")
        return PySuper(_resolve_type(cls), instance)

    def _items(value):
        return list(interp.iterate(value, None))

    def _all(iterable):
        return all(interp.truthy(item) for item in _items(iterable))

    def _any(iterable):
        return any(interp.truthy(item) for item in _items(iterable))

    def _list(value=()):
        return _items(value)

    def _tuple(value=()):
        return tuple(_items(value))

    def _set(value=()):
        return set(_items(value))

    def _dict(*args, **kwargs):
        result = {}
        if args:
            source = args[0]
            if isinstance(source, PyModule):
                result.update(source.env.vars)
            elif isinstance(source, PyInstance):
                interp._dict_update(result, source, None)
            elif isinstance(source, dict):
                result.update(source)
            elif hasattr(source, "keys"):
                # A host mapping (an ABCMeta-built Mapping
                # subclass instance): the keys() protocol,
                # like CPython's dict().
                for key in source.keys():
                    result[key] = source[key]
            else:
                for key, value in _items(source):
                    result[key] = value
        result.update(kwargs)
        return result

    def _int(value=0, base=None):
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__int__")
            if method is not None:
                return _unwrap(interp.call_value(
                    interp.bind_maybe(method, value), [], {}, None))
            if base is None and \
                    value.cls.lookup("__index__") is not None:
                return interp._index_value(value, None)
            value = _unwrap(value)
        if base is not None:
            return int(value, _unwrap(base))
        return int(value)

    def _float(value=0.0):
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__float__")
            if method is not None:
                return _unwrap(interp.call_value(
                    interp.bind_maybe(method, value), [], {}, None))
            if value.cls.lookup("__index__") is not None:
                return float(interp._index_value(value, None))
            value = _unwrap(value)
        return float(value)

    def _bool(value=False):
        return interp.truthy(value)

    def _min(*args, **kwargs):
        if len(args) == 1:
            args = (_items(args[0]),)
        return min(*args, **kwargs)

    def _max(*args, **kwargs):
        if len(args) == 1:
            args = (_items(args[0]),)
        return max(*args, **kwargs)

    def _sum(iterable, start=0):
        total = start
        for item in _items(iterable):
            total = interp.binary("+", total, item, None)
        return total

    def _enumerate(iterable, start=0):
        start = interp._index_value(start, None)
        return iter([(index + start, item)
                     for index, item in enumerate(_items(iterable))])

    def _zip(*iterables):
        return iter(list(zip(*[_items(item) for item in iterables])))

    def _map(func, *iterables):
        columns = [_items(item) for item in iterables]
        return iter([interp.call_value(func, list(row), {}, None)
                     for row in zip(*columns)])

    def _filter(func, iterable):
        if func is None:
            return iter([item for item in _items(iterable)
                         if interp.truthy(item)])
        return iter([item for item in _items(iterable)
                     if interp.truthy(interp.call_value(func, [item], {},
                                                         None))])

    def _reversed(value):
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__reversed__")
            if method is not None:
                return interp.iterate(interp.call_value(
                    interp.bind_maybe(method, value), [], {}, None), None)
            payload = _payload(value)
            if payload is not _MISSING:
                try:
                    return reversed(payload)
                except TypeError:
                    raise TypeError(
                        "%r object is not reversible"
                        % value.cls.name)
            # The sequence protocol: __len__ + __getitem__ with
            # descending indices, bounded by the length taken
            # now (an __iter__-only object is not reversible,
            # like CPython).
            if value.cls.lookup("__len__") is not None and \
                    value.cls.lookup("__getitem__") is not None:
                length = _len(value)
                if not isinstance(length, int):
                    raise TypeError(
                        "%r object cannot be interpreted as an "
                        "integer" % type(length).__name__)
                if length < 0:
                    raise ValueError("__len__() should return >= 0")

                def descending():
                    index = length - 1
                    while index >= 0:
                        yield interp.get_item(value, index, None)
                        index -= 1

                return descending()
            raise TypeError("%r object is not reversible"
                            % value.cls.name)
        return reversed(value)

    def _eval_env(globals_dict, locals_dict):
        """Env + scope for eval/exec: with no dicts given, the
        caller's globals and locals, like CPython."""
        env = Env()
        if globals_dict is None and locals_dict is None:
            caller_globals = interp.current_globals()
            caller_locals = interp.current_locals()
            env.vars.update(caller_globals)
            env.vars.update(caller_locals)
            return env, caller_globals, dict(caller_locals), \
                caller_locals
        if globals_dict:
            env.vars.update(globals_dict)
        if locals_dict:
            env.vars.update(locals_dict)
        scope_globals = globals_dict if globals_dict is not None \
            else interp.current_globals()
        scope_locals = locals_dict if locals_dict is not None \
            else scope_globals
        return env, scope_globals, scope_locals, None

    def _eval_record(scope_globals, scope_locals, live_locals):
        # eval/exec run in their own <module> frame, like
        # CPython, with the caller as f_back.  At module level
        # its locals are the live module dict.
        provider = scope_globals if live_locals is scope_globals \
            else scope_locals
        record = interp._make_record(
            "<string>", 1, "<module>",
            _FunctionCode(name="<module>", filename="<string>",
                          firstlineno=1),
            scope_globals, provider)
        return record, provider

    def _evaluate_builtin(source, globals_dict=None, locals_dict=None):
        # Interpreted by Pyroboros itself, never by the host evaluator.
        env, scope_globals, scope_locals, live_locals = _eval_env(
            globals_dict, locals_dict)
        tree = parse(source, "<eval>")
        record, provider = _eval_record(
            scope_globals, scope_locals, live_locals)
        interp._push_record(record)
        interp._push_scope(scope_globals, provider)
        try:
            if len(tree.body) == 1 and tree.body[0].kind == "expr":
                return interp.evaluate(tree.body[0].value, env)
            return interp.exec_body(tree.body, env)
        finally:
            interp._pop_scope()
            interp._pop_record(record)

    def _execute_builtin(source, globals_dict=None, locals_dict=None):
        env, scope_globals, scope_locals, live_locals = _eval_env(
            globals_dict, locals_dict)
        record, provider = _eval_record(
            scope_globals, scope_locals, live_locals)
        interp._push_record(record)
        interp._push_scope(scope_globals, provider)
        try:
            interp.exec_body(parse(source, "<exec>").body, env)
        finally:
            interp._pop_scope()
            interp._pop_record(record)
        if globals_dict is not None:
            globals_dict.update(env.vars)
        elif live_locals is scope_globals:
            # Module-level exec: assignments land in the live
            # module dict and are visible afterwards.
            live_locals.update(env.vars)
        return None

    # Host builtins that take a value: an interpreted
    # __abs__/__round__/... wins, a host-type subclass
    # instance goes through its payload, and __index__
    # objects work where CPython accepts them.
    def _abs(value):
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__abs__")
            if method is not None:
                return interp.call_value(
                    interp.bind_maybe(method, value), [], {}, None)
        return abs(_unwrap(value))

    def _round(value, ndigits=None):
        if isinstance(value, PyInstance):
            method = value.cls.lookup("__round__")
            if method is not None:
                args = [] if ndigits is None else [ndigits]
                return interp.call_value(
                    interp.bind_maybe(method, value), args, {},
                    None)
        if ndigits is None:
            return round(_unwrap(value))
        return round(_unwrap(value), _unwrap(ndigits))

    def _divmod(left, right):
        if isinstance(left, PyInstance):
            method = left.cls.lookup("__divmod__")
            if method is not None:
                result = interp.call_value(
                    interp.bind_maybe(method, left), [right], {},
                    None)
                if result is not NotImplemented:
                    return result
        if isinstance(right, PyInstance):
            method = right.cls.lookup("__rdivmod__")
            if method is not None:
                result = interp.call_value(
                    interp.bind_maybe(method, right), [left], {},
                    None)
                if result is not NotImplemented:
                    return result
        return divmod(_unwrap(left), _unwrap(right))

    def _pow(base, exp, mod=None):
        if mod is None:
            return interp.binary("**", base, exp, None)
        return pow(_unwrap(base), _unwrap(exp), _unwrap(mod))

    def _chr(value):
        return chr(interp._index_value(value, None))

    def _ord(value):
        return ord(_unwrap(value))

    def _hex(value):
        return hex(interp._index_value(value, None))

    def _bin(value):
        return bin(interp._index_value(value, None))

    def _oct(value):
        return oct(interp._index_value(value, None))

    def _format(value, spec=""):
        return interp.format_value(value, spec)

    def _ascii(value):
        text = interp.to_repr(value)
        pieces = []
        for char in text:
            code = ord(char)
            if code < 128:
                pieces.append(char)
            elif code <= 0xff:
                pieces.append("\\x%02x" % code)
            elif code <= 0xffff:
                pieces.append("\\u%04x" % code)
            else:
                pieces.append("\\U%08x" % code)
        return "".join(pieces)

    def _range(*args):
        return range(*[interp._index_value(arg, None)
                       for arg in args])

    def _frozenset(value=()):
        return frozenset(_items(value))

    def _bytes(*args):
        if len(args) == 1 and isinstance(args[0], PyInstance) and \
                _payload(args[0]) is _MISSING:
            return bytes(_items(args[0]))
        return bytes(*[_unwrap(arg) for arg in args])

    def _bytearray(*args):
        if len(args) == 1 and isinstance(args[0], PyInstance) and \
                _payload(args[0]) is _MISSING:
            return bytearray(_items(args[0]))
        return bytearray(*[_unwrap(arg) for arg in args])

    def _complex(*args):
        if len(args) == 1 and isinstance(args[0], PyInstance):
            method = args[0].cls.lookup("__complex__")
            if method is not None:
                return _unwrap(interp.call_value(
                    interp.bind_maybe(method, args[0]), [], {},
                    None))
        return complex(*[_unwrap(arg) for arg in args])

    _TYPE_WRAPPERS.update({
        _list: type([]), _tuple: type(()), _dict: type({}),
        _set: type(set()), _int: type(1), _float: type(1.0),
        _str: type(""), _bool: type(True), _type: type,
        _range: range, _frozenset: frozenset, _bytes: bytes,
        _bytearray: bytearray, _complex: complex,
    })
    for _wrapper, _wrapper_name in (
            (_list, "list"), (_tuple, "tuple"), (_dict, "dict"),
            (_set, "set"), (_int, "int"), (_float, "float"),
            (_str, "str"), (_bool, "bool"), (_type, "type"),
            (_range, "range"), (_frozenset, "frozenset"),
            (_bytes, "bytes"), (_bytearray, "bytearray"),
            (_complex, "complex")):
        _wrapper.__name__ = _wrapper_name
        _wrapper.__qualname__ = _wrapper_name

    def _staticmethod(func):
        return _StaticMethod(func)

    def _classmethod(func):
        return _ClassMethod(func)

    def _property(fget=None, fset=None, fdel=None, doc=None):
        return _Property(fget, fset, fdel, doc)

    _TYPE_WRAPPERS.update({
        _staticmethod: _host_builtins.staticmethod,
        _classmethod: _host_builtins.classmethod,
        _property: _host_builtins.property,
    })
    for _wrapper, _wrapper_name in (
            (_staticmethod, "staticmethod"),
            (_classmethod, "classmethod"),
            (_property, "property")):
        _wrapper.__name__ = _wrapper_name
        _wrapper.__qualname__ = _wrapper_name

    builtins = {
        "print": _print, "len": _len, "str": _str, "repr": _repr,
        "type": _type, "isinstance": _isinstance, "issubclass": _issubclass,
        "iter": _iter, "next": _next, "sorted": _sorted,
        "aiter": _aiter, "anext": _anext,
        "getattr": _getattr, "hasattr": _hasattr, "callable": _callable,
        "super": _super, "object": OBJECT_CLASS,
        "staticmethod": _staticmethod,
        "classmethod": _classmethod,
        "property": _property,
        "all": _all, "any": _any, "slice": slice,
        "memoryview": memoryview,
        "eval": _evaluate_builtin, "exec": _execute_builtin,
        "__import__": lambda name, *a, **k: interp.import_module(name, None),
        "range": _range, "int": _int, "float": _float, "bool": _bool,
        "list": _list, "tuple": _tuple, "dict": _dict, "set": _set,
        "frozenset": _frozenset, "bytes": _bytes,
        "bytearray": _bytearray,
        "complex": _complex, "abs": _abs, "min": _min, "max": _max,
        "sum": _sum, "enumerate": _enumerate, "zip": _zip, "map": _map,
        "filter": _filter, "reversed": _reversed, "input": input,
        "open": open, "chr": _chr, "ord": _ord, "hex": _hex,
        "bin": _bin,
        "oct": _oct, "round": _round, "divmod": _divmod, "pow": _pow,
        "id": id, "hash": lambda value: interp.hash_value(value),
        "format": _format, "ascii": _ascii,
        "vars": _vars, "dir": _dir,
        "globals": _globals, "locals": _locals,
        "setattr": lambda obj, name, value:
            interp.set_attr(obj, name, value, None),
        "delattr": lambda obj, name: interp.del_attr(obj, name, None),
        "NotImplemented": NotImplemented, "Ellipsis": Ellipsis,
        "ExceptionGroup": EXCEPTION_GROUP_CLASS,
        "BaseExceptionGroup": BASE_EXCEPTION_GROUP_CLASS,
    }
    # The wrappers above are the builtins as far as the
    # interpreted program is concerned: len.__name__ is 'len',
    # not '_len', and pickle writes builtins.len.
    for _builtin_name, _builtin_value in builtins.items():
        if callable(_builtin_value) and not isinstance(
                _builtin_value, (type, PyClass)):
            try:
                _builtin_value.__name__ = _builtin_name
                _builtin_value.__qualname__ = _builtin_name
                _builtin_value.__module__ = "builtins"
            except Exception:
                pass
    for exc_name in (
            "BaseException", "Exception", "ArithmeticError", "AssertionError",
            "AttributeError", "EOFError", "ImportError", "IndexError",
            "KeyError", "KeyboardInterrupt", "LookupError", "MemoryError",
            "NameError", "UnboundLocalError", "NotImplementedError",
            "OSError", "OverflowError",
            "RecursionError", "RuntimeError", "StopIteration", "SyntaxError",
            "SystemExit", "TypeError", "ValueError", "ZeroDivisionError",
            "FileNotFoundError", "PermissionError", "TimeoutError",
            "GeneratorExit", "StopAsyncIteration",
            "ConnectionError", "ModuleNotFoundError", "IndentationError"):
        builtins[exc_name] = getattr(_host_builtins, exc_name)
    return builtins


# --------------------------------------------------------------------------
# CLI / REPL
# --------------------------------------------------------------------------

def _install_threading_hook(interp):
    """threading.excepthook that prints an interpreted
    thread's uncaught exception with interpreted frames
    only; the host default would print Pyroboros's own host
    frames and the _Raise wrapper chain.  A hook the program
    itself installed is left alone."""
    current = threading.excepthook
    if current is not _HOST_THREADING_EXCEPTHOOK and \
            not getattr(current, "_pyroboros_hook", False):
        return
    default = getattr(current, "_pyroboros_default", current)

    def hook(args):
        value = args.exc_value
        if isinstance(value, _PyroRaised):
            value = value.value
        if _is_exception_value(value) and (
                isinstance(value, PyInstance) or
                getattr(value, "_pyro_frames", None) or
                getattr(value, "pyro_frames", None)):
            thread = args.thread
            name = thread.name if thread is not None else \
                threading.current_thread().name
            print("Exception in thread %s:" % name,
                  file=sys.stderr)
            wrapper = _Raise(value)
            wrapper.pyro_frames = _traceback_entries(value)
            print(format_error(wrapper, interp), file=sys.stderr)
            return
        default(args)

    hook._pyroboros_hook = True
    hook._pyroboros_default = default
    threading.excepthook = hook


def format_error(exc, interp, _seen=None):
    """An uncaught exception as CPython would print it: the
    traceback shim's formatting (interpreted frames only,
    source lines, chaining banners, exception groups), with
    no trailing newline.  Syntax errors from the parser,
    which interpreted code cannot catch, print the file and
    line like CPython's (no caret: the parser tracks no
    column)."""
    if isinstance(exc, PyroborosError):
        lines = []
        frames = getattr(exc, "pyro_frames", None)
        if frames:
            module = _traceback_shim(interp)
            stack = module.env.vars["StackSummary"].from_list(
                [(entry[0], entry[1], entry[2], None)
                 for entry in frames])
            lines.append("Traceback (most recent call last):")
            lines.extend(chunk.rstrip("\n")
                         for chunk in stack.format())
        if exc.filename and exc.line:
            lines.append('  File "%s", line %d'
                         % (exc.filename, exc.line))
            try:
                import linecache
                source_line = linecache.getline(
                    exc.filename, exc.line).strip()
            except Exception:
                source_line = ""
            if source_line:
                lines.append("    " + source_line)
        lines.append(exc.message)
        return "\n".join(lines)
    value = exc.value if isinstance(exc, _Raise) else exc
    if _is_exception_value(value):
        interp._tb_arrive(
            value, getattr(exc, "pyro_frames", None),
            bare=isinstance(exc, _Raise) and exc.bare, top=True)
        module = _traceback_shim(interp)
        te = module.env.vars["TracebackException"] \
            .from_exception(value)
        text = "".join(te.format())
        return text[:-1] if text.endswith("\n") else text
    return "%s: %s" % (type(exc).__name__, exc)


def _traceback_shim(interp):
    module = getattr(interp, "_traceback_module_cache", None)
    if module is None:
        module = interp.modules.get("traceback")
        if not isinstance(module, PyModule) or \
                "TracebackException" not in module.env.vars:
            module = interp._traceback_module()
        interp._traceback_module_cache = module
    return module


def run_source(source, filename="<pyroboros>", base_dir=None):
    interp = Interpreter(base_dir=base_dir)
    env = Env()
    env.vars["__name__"] = "__main__"
    env.vars["__file__"] = filename
    interp.run(source, filename, env)
    return env


def repl():
    interp = Interpreter()
    env = Env()
    env.vars["__name__"] = "__main__"
    print("Pyroboros %s -- Python, written in Python. "
          "Ctrl-D to exit." % VERSION)
    buffer = []
    while True:
        try:
            line = input("... " if buffer else ">>> ")
        except EOFError:
            print()
            return 0
        except KeyboardInterrupt:
            print()
            buffer = []
            continue
        buffer.append(line)
        source = "\n".join(buffer)
        if line.strip() and (line.endswith(":") or line[:1] in " \t"):
            continue
        buffer = []
        if not source.strip():
            continue
        try:
            tree = parse(source, "<stdin>")
            record = interp._make_record(
                "<stdin>", 1, "<module>",
                _FunctionCode(name="<module>",
                              filename="<stdin>",
                              firstlineno=1),
                env.vars, env.vars)
            interp._push_record(record)
            interp._push_scope(env.vars, env.vars)
            try:
                result = interp.exec_body(tree.body, env)
            finally:
                interp._pop_scope()
                interp._pop_record(record)
            if result is not None:
                print(interp.to_repr(result))
        except (_Raise, PyroborosError) as exc:
            print(format_error(exc, interp), file=sys.stderr)
            if isinstance(exc, _Raise) and \
                    _is_exception_value(exc.value):
                # Like CPython's REPL: traceback.print_last()
                # and sys.last_exc see the last exception.
                sys.last_exc = exc.value
                sys.last_type = exc.value.cls \
                    if isinstance(exc.value, PyInstance) \
                    else type(exc.value)
                sys.last_value = exc.value
                sys.last_traceback = _get_traceback(exc.value)
        except RecursionError:
            print("RecursionError: maximum recursion depth exceeded",
                  file=sys.stderr)


def main(argv=None):
    # Interpreted calls use several host frames each; give them room.
    # This is also what lets Pyroboros run Pyroboros run Pyroboros.
    sys.setrecursionlimit(200000)
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("--version", "-V"):
        print("Pyroboros %s" % VERSION)
        return 0
    if argv and argv[0] in ("--help", "-h"):
        print("usage: pyroboros.py [file.py | -c code | -]")
        print("       pyroboros.py            start the REPL")
        return 0
    interp = Interpreter()
    env = Env()
    env.vars["__name__"] = "__main__"
    try:
        if not argv:
            return repl()
        if argv[0] == "-c":
            if len(argv) < 2:
                print("pyroboros: -c needs code", file=sys.stderr)
                return 2
            env.vars["__file__"] = "<string>"
            interp.run(argv[1], "<string>", env)
        elif argv[0] == "-":
            env.vars["__file__"] = "<stdin>"
            interp.run(sys.stdin.read(), "<stdin>", env)
        else:
            filename = argv[0]
            try:
                with open(filename, "r",
                          encoding="utf-8") as handle:
                    source = handle.read()
            except OSError as exc:
                print("pyroboros: can't open file %r: "
                      "[Errno %d] %s" % (filename, exc.errno or 0,
                                         exc.strerror or exc),
                      file=sys.stderr)
                return 2
            env.vars["__file__"] = filename
            interp.base_dir = os.path.dirname(os.path.abspath(filename))
            sys.argv = [filename] + argv[1:]
            interp.run(source, filename, env)
    except _Raise as exc:
        if isinstance(exc.value, SystemExit):
            return exc.value.code or 0
        if isinstance(exc.value, PyInstance) and any(
                isinstance(klass, type) and
                issubclass(klass, SystemExit)
                for klass in exc.value.cls._full_mro):
            args = exc.value.dict.get("args", ())
            return args[0] if args else 0
        if sys.excepthook is not sys.__excepthook__:
            # The program installed its own hook, like
            # CPython it gets the uncaught exception.
            value = exc.value
            interp._tb_arrive(value, exc.pyro_frames,
                              bare=exc.bare, top=True)
            exc_type = value.cls \
                if isinstance(value, PyInstance) else type(value)
            sys.last_exc = value
            sys.last_type = exc_type
            sys.last_value = value
            sys.last_traceback = _get_traceback(value)
            try:
                interp.call_value(
                    sys.excepthook,
                    [exc_type, value, sys.last_traceback],
                    {}, None)
            except _Raise as hook_exc:
                print(format_error(hook_exc, interp),
                      file=sys.stderr)
            return 1
        print(format_error(exc, interp), file=sys.stderr)
        return 1
    except PyroborosError as exc:
        print(format_error(exc, interp), file=sys.stderr)
        return 1
    except KeyboardInterrupt as exc:
        print(format_error(exc, interp), file=sys.stderr)
        return 130
    except RecursionError as exc:
        if getattr(exc, "pyro_frames", None) or \
                getattr(exc, "_pyro_frames", None):
            print(format_error(exc, interp), file=sys.stderr)
        else:
            print("RecursionError: maximum recursion depth "
                  "exceeded", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
