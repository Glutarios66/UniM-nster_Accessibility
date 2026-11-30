import unicodedata


def corrupt_text_ratio(texts):
    tokens = [t for t in texts if t.strip()]
    bad = sum(t.startswith("(cid:") or "\ufffd" in t or
              any(unicodedata.category(c) in {"Cc", "Cs", "Cn"} for c in t) for t in tokens)
    return bad, bad / max(1, len(tokens))
