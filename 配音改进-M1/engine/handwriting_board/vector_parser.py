"""Parse a deliberately bounded TeX math dialect into an ordered semantic tree.

Reject syntax outside the dialect so that the caller can preserve the original.
"""
import re
from dataclasses import dataclass


class VectorFallback(ValueError):
    """The caller must preserve the source or request review for this element."""


@dataclass(frozen=True)
class Node:
    kind: str
    value: str = ""
    children: tuple = ()


SYMBOLS = {
    "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮", "sum": "∑", "prod": "∏",
    "partial": "∂", "infty": "∞", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥",
    "neq": "≠", "ne": "≠", "mid": "|", "vert": "|", "lvert": "|", "rvert": "|",
    "Vert": "‖", "lVert": "‖", "rVert": "‖", "cdot": "·", "times": "×",
    "pm": "±", "mp": "∓", "div": "÷", "to": "→", "rightarrow": "→",
    "Rightarrow": "⇒", "Longrightarrow": "⟹", "leftarrow": "←", "in": "∈",
    "notin": "∉", "approx": "≈", "equiv": "≡", "cup": "∪", "cap": "∩",
    "forall": "∀", "exists": "∃", "ldots": "…", "cdots": "⋯", "dots": "…",
    "omicron": "ο", "varkappa": "ϰ",
    "nabla": "∇", "ell": "ℓ", "langle": "⟨", "rangle": "⟩", "lbrace": "{",
    "rbrace": "}", "lbrack":"[", "rbrack":"]", "{": "{", "}": "}", "|":"‖", "%": "%",
    "#": "#", "&": "&", "_": "_", "$": "$", "backslash":"∖",
}
for _name, _glyph in zip(
    "alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Upsilon Phi Psi Omega".split(),
    "αβγδϵεζηθϑικλμνξπϖρϱσςτυϕφχψωΓΔΘΛΞΠΣΥΦΨΩ",
):
    SYMBOLS[_name] = _glyph
FUNCTIONS = set("lim limsup liminf sin cos tan cot sec csc sinh cosh tanh log ln exp max min sup inf det gcd mod".split())
ENVIRONMENTS = set("matrix pmatrix bmatrix Bmatrix vmatrix Vmatrix cases aligned align align* gathered gather gather* split smallmatrix".split())
TOKEN = re.compile(r"\\[a-zA-Z]+|\\[\s\S]|[\s\S]")


class Parser:
    def __init__(self, source):
        self.source = source
        self.ts = TOKEN.findall(source)
        self.i = 0

    def peek(self):
        return self.ts[self.i] if self.i < len(self.ts) else ""

    def take(self):
        if not self.peek():
            raise VectorFallback("公式提前结束，缺少参数或闭合符号")
        self.i += 1
        return self.ts[self.i - 1]

    def skip_spaces(self):
        while self.peek().isspace():
            self.i += 1

    def literal_group(self):
        self.skip_spaces()
        if self.take() != "{":
            raise VectorFallback("缺少花括号参数")
        text, depth = [], 1
        while depth:
            t = self.take()
            depth += (t == "{") - (t == "}")
            if depth:
                text.append(t)
        return "".join(text)

    def sequence(self, stop=()):
        children = []
        self.skip_spaces()
        while self.peek() and self.peek() not in stop:
            if self.peek() in ("^", "_"):
                raise VectorFallback("上下标缺少主符号")
            base = self.atom()
            self.skip_spaces()
            sub = sup = None
            while self.peek() in ("^", "_"):
                marker = self.take()
                arg = self.atom()
                if marker == "^" and sup is None:
                    sup = arg
                elif marker == "_" and sub is None:
                    sub = arg
                else:
                    raise VectorFallback("重复上下标")
                self.skip_spaces()
            if sub or sup:
                base = Node("script", children=(base, sub or Node("empty"), sup or Node("empty")))
            children.append(base)
            self.skip_spaces()
        return Node("row", children=tuple(children))

    def environment(self):
        env = self.literal_group()
        if env not in ENVIRONMENTS:
            raise VectorFallback(f"暂未支持环境 {env}")
        rows, cells = [], []
        while True:
            cells.append(self.sequence(("&", r"\\", r"\end")))
            delim = self.take()
            if delim == "&":
                continue
            rows.append(Node("cells", children=tuple(cells)))
            cells = []
            if delim == r"\end":
                if self.literal_group() != env:
                    raise VectorFallback("环境的起止名称不一致")
                break
        return Node("grid", env, tuple(rows))

    def delimiter(self):
        self.skip_spaces()
        t = self.take()
        if t.startswith("\\"):
            t = SYMBOLS.get(t[1:], "")
        if t not in tuple("()[]{}|‖.⟨⟩"):
            raise VectorFallback("不支持的可伸缩定界符")
        return t

    def atom(self):
        self.skip_spaces()
        t = self.take()
        if t == "{":
            row = self.sequence(("}",))
            if self.take() != "}":
                raise VectorFallback("分组未闭合")
            return row
        if t in ("}", "&", "^", "_", "$", "%", "#"):
            raise VectorFallback(f"意外的 TeX 字符 {t}")
        if not t.startswith("\\"):
            return Node("glyph", t)
        cmd = t[1:]
        if cmd in ("frac", "tfrac", "dfrac"):
            return Node("fraction", children=(self.atom(), self.atom()))
        if cmd == "sqrt":
            self.skip_spaces()
            index = Node("empty")
            if self.peek() == "[":
                self.take()
                index = self.sequence(("]",))
                self.take()
            return Node("radical", children=(index, self.atom()))
        if cmd in ("vec", "bar", "overline", "hat", "dot", "ddot", "underline"):
            return Node("accent", cmd, (self.atom(),))
        if cmd in ("text", "operatorname", "textrm"):
            return Node("literal", self.literal_group())
        if cmd in ("mathrm", "mathit", "mathbf", "mathsf", "mathtt"):
            return Node("font", cmd, (self.atom(),))
        if cmd in ("quad", "qquad", ",", ":", ";", " ", "!", "enspace"):
            return Node("space", cmd)
        if cmd == "begin":
            return self.environment()
        if cmd == "left":
            left = self.delimiter()
            body = self.sequence((r"\right",))
            self.take()
            return Node("delimited", left + self.delimiter(), (body,))
        if cmd in FUNCTIONS:
            return Node("operator", cmd)
        if cmd in SYMBOLS:
            return Node("glyph", SYMBOLS[cmd])
        raise VectorFallback(f"暂未支持命令 {t}")


def parse_math(source):
    """AST in reading order; paired scripts explicitly reference their base."""
    source = source.strip()
    for left, right in (("$$", "$$"), (r"\[", r"\]"), (r"\(", r"\)"), ("$", "$")):
        if source.startswith(left) and source.endswith(right):
            source = source[len(left):-len(right)]
            break
    return Parser(source).sequence()
