"""Deterministic spoken text for a LaTeX formula (fallback /Alt when no VLM is used).

A small recursive reader for the constructs of typical documents: fractions, roots, powers and indices, sums,
products, integrals, limits, functions, Greek letters, relations. It reads unambiguously rather than elegantly
("open paren ... close paren"; since D60 "end fraction" / "end root" when a compound fraction or root is followed by
more terms); results are flagged for review by the caller. Languages: en, de.
"""

from __future__ import annotations

import re

TOKEN = re.compile(r"\\[a-zA-Z]+|\\.|[{}^_]|\d+(?:\.\d+)?|[a-zA-Z]|\S")

WORDS = {
    "en": {"=": "equals", "+": "plus", "-": "minus", "−": "minus", "\\cdot": "times", "\\times": "times", "*": "times",
           "/": "divided by", "\\pm": "plus or minus", "<": "is less than", ">": "is greater than",
           "\\le": "is less than or equal to", "\\leq": "is less than or equal to", "\\ge": "is greater than or equal to",
           "\\geq": "is greater than or equal to", "\\neq": "is not equal to", "\\ne": "is not equal to",
           "\\approx": "is approximately", "\\mid": "given", "|": "given", "\\infty": "infinity", "\\to": "to",
           "\\rightarrow": "to", "\\partial": "partial", "\\in": "in", ",": ",", "(": "open paren", ")": "close paren",
           "[": "open bracket", "]": "close bracket", "!": "factorial", "\\ldots": "dot dot dot", "\\dots": "dot dot dot",
           "of": "of", "squared": "squared", "cubed": "cubed", "power": "to the power of", "sub": "sub",
           "frac": "the fraction with numerator {a} and denominator {b}", "over": "{a} over {b}",
           "sqrt": "the square root of {a}", "root": "the {n} root of {a}", "sum": "the sum", "prod": "the product",
           "int": "the integral", "from": "from {a}", "to_": "to {b}", "of_": "of", "lim": "the limit as {a} of",
           "end_frac": "end fraction", "end_root": "end root"},
    "de": {"=": "gleich", "+": "plus", "-": "minus", "−": "minus", "\\cdot": "mal", "\\times": "mal", "*": "mal",
           "/": "geteilt durch", "\\pm": "plus minus", "<": "kleiner als", ">": "größer als",
           "\\le": "kleiner oder gleich", "\\leq": "kleiner oder gleich", "\\ge": "größer oder gleich",
           "\\geq": "größer oder gleich", "\\neq": "ungleich", "\\ne": "ungleich", "\\approx": "ungefähr gleich",
           "\\mid": "unter der Bedingung", "|": "unter der Bedingung", "\\infty": "unendlich", "\\to": "gegen",
           "\\rightarrow": "gegen", "\\partial": "partiell", "\\in": "Element von", ",": ",", "(": "Klammer auf",
           ")": "Klammer zu", "[": "eckige Klammer auf", "]": "eckige Klammer zu", "!": "Fakultät",
           "\\ldots": "Punkt Punkt Punkt", "\\dots": "Punkt Punkt Punkt", "of": "von", "squared": "zum Quadrat",
           "cubed": "hoch drei", "power": "hoch", "sub": "Index", "frac": "Bruch mit Zähler {a} und Nenner {b}",
           "over": "{a} durch {b}", "sqrt": "Wurzel aus {a}", "root": "{n}-te Wurzel aus {a}", "sum": "die Summe",
           "prod": "das Produkt", "int": "das Integral", "from": "von {a}", "to_": "bis {b}", "of_": "über",
           "lim": "der Grenzwert für {a} von", "end_frac": "Ende des Bruchs", "end_root": "Ende der Wurzel"},
}
FUNCS = {"en": {"sin": "sine", "cos": "cosine", "tan": "tangent", "log": "log", "ln": "natural log", "exp": "exp",
                "det": "determinant", "max": "maximum", "min": "minimum", "gcd": "gcd", "Pr": "probability"},
         "de": {"sin": "Sinus", "cos": "Kosinus", "tan": "Tangens", "log": "Logarithmus", "ln": "natürlicher Logarithmus",
                "exp": "Exponentialfunktion", "det": "Determinante", "max": "Maximum", "min": "Minimum",
                "gcd": "größter gemeinsamer Teiler", "Pr": "Wahrscheinlichkeit"}}
GREEK = {"alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta", "epsilon": "epsilon",
         "varepsilon": "epsilon", "zeta": "zeta", "eta": "eta", "theta": "theta", "iota": "iota", "kappa": "kappa",
         "lambda": "lambda", "mu": "mu", "nu": "nu", "xi": "xi", "pi": "pi", "rho": "rho", "sigma": "sigma", "tau": "tau",
         "phi": "phi", "varphi": "phi", "chi": "chi", "psi": "psi", "omega": "omega", "Gamma": "capital gamma",
         "Delta": "capital delta", "Theta": "capital theta", "Lambda": "capital lambda", "Sigma": "capital sigma",
         "Phi": "capital phi", "Psi": "capital psi", "Omega": "capital omega", "Pi": "capital pi"}
IGNORE = {"\\left", "\\right", "\\displaystyle", "\\textstyle", "\\limits", "\\nolimits", "\\,", "\\;", "\\:", "\\!",
          "\\quad", "\\qquad", "\\ ", "\\big", "\\Big", "\\bigg", "\\Bigg", "&", "\\\\"}
STYLE = {"\\mathrm", "\\mathit", "\\mathbf", "\\mathsf", "\\mathcal", "\\text", "\\operatorname", "\\boldsymbol"}


def _simple(s: str) -> bool:
    return len(s.split()) == 1


class _Reader:
    def __init__(self, latex: str, lang: str):
        latex = re.sub(r"\\begin\{array\}\{[a-z]*\}|\\end\{array\}", "", latex)
        self.t = [x for x in TOKEN.findall(latex) if x not in IGNORE]
        self.i = 0
        self.w = WORDS.get(lang, WORDS["en"])
        self.f = FUNCS.get(lang, FUNCS["en"])

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self):
        x = self.peek()
        self.i += 1
        return x

    def group(self) -> str:
        if self.peek() == "{":
            self.take()
            out = self.seq(stop="}")
            self.take()
            return out
        return self.atom(scripts=False)

    def seq(self, stop=None) -> str:
        parts = []
        while self.peek() is not None and self.peek() != stop:
            parts.append(self.atom())
        return " ".join(p for p in parts if p)

    def _func_name(self, skip: bool = False) -> str:
        """Name inside a style group ({d e t} -> det) without consuming it unless skip."""
        j, name = self.i + 1, ""
        while j < len(self.t) and self.t[j] != "}":
            name += self.t[j]
            j += 1
        if skip:
            self.i = j + 1
        return name

    def _func(self, name: str) -> str:
        base = self.f[name] + " " + self.w["of"]
        if self.peek() == "(":  # "sine of x", not "sine of open paren x close paren"
            self.take()
            inner = self.seq(stop=")")
            self.take()
            base += " " + inner
        return base

    def _end(self, key: str) -> str:
        """D60: ", end fraction" / ", end root" when more of the same expression follows (not at the end of a group)."""
        return f", {self.w[key]}," if self.peek() not in (None, "}", "]", ")", ",") else ""  # ")" and "," close it anyway

    def limits(self) -> tuple[str, str]:
        lo = hi = ""
        while self.peek() in ("_", "^"):
            if self.take() == "_":
                lo = self.group()
            else:
                hi = self.group()
        return lo, hi

    def atom(self, scripts=True) -> str:
        x = self.take()
        w = self.w
        if x is None:
            return ""
        if x == "{":
            base = self.seq(stop="}")
            self.take()
        elif x in ("\\frac", "\\dfrac", "\\tfrac"):
            a, b = self.group(), self.group()
            if _simple(a) and _simple(b):
                base = w["over"].format(a=a, b=b)
            else:  # D60: without an end marker "v squared over 2 g plus z" cannot be told from v^2/(2g+z)
                base = w["frac"].format(a=a, b=b) + self._end("end_frac")
        elif x == "\\sqrt":
            n = ""
            if self.peek() == "[":
                self.take()
                n = self.seq(stop="]")
                self.take()
            a = self.group()
            base = w["root"].format(n=n, a=a) if n else w["sqrt"].format(a=a)
            if not _simple(a):
                base += self._end("end_root")
        elif x in ("\\sum", "\\prod", "\\int", "\\oint"):
            lo, hi = self.limits()
            base = w[{"\\sum": "sum", "\\prod": "prod"}.get(x, "int")]
            if lo:
                base += " " + w["from"].format(a=lo)
            if hi:
                base += " " + w["to_"].format(b=hi)
            return base + " " + w["of_"]
        elif x == "\\lim":
            lo, _ = self.limits()
            return w["lim"].format(a=lo)
        elif x in STYLE and self.peek() == "{" and self._func_name() in self.f:
            base = self._func(self._func_name(skip=True))
        elif x in STYLE and self.peek() == "{" and len(self._func_name()) > 1 and self._func_name().isalpha():
            base = self._func_name(skip=True)  # D62: \mathrm{softmax} is the word "softmax", not "s o f t m a x"
        elif x in STYLE:
            base = self.group()
        elif x.startswith("\\") and x[1:] in self.f:
            base = self._func(x[1:])
        elif x.startswith("\\") and x[1:] in GREEK:
            base = GREEK[x[1:]]
        elif x in w:
            base = w[x]
        elif x.startswith("\\"):
            base = x[1:]
        else:
            base = x
        if not scripts:
            return base
        while self.peek() in ("^", "_"):
            op = self.take()
            arg = self.group()
            if op == "^":
                base += " " + (w["squared"] if arg == "2" else w["cubed"] if arg == "3" else f"{w['power']} {arg}")
            else:
                base += f" {w['sub']} {arg}"
        return base


def latex_to_speech(latex: str, lang: str = "en") -> str:
    lang = (lang or "en").split("-")[0].lower()
    out = _Reader(latex, lang).seq()
    return re.sub(r",(\s*,)+", ",", re.sub(r"\s+", " ", out.replace(" ,", ","))).strip()
