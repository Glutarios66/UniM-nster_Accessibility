"""Rewrite one page content stream so that grounded content becomes marked content.

Invariants enforced here (checked again by the independent structural checker):

* every painting operator (text showing, path painting, XObject, inline image,
  shading) ends up inside exactly one marked-content sequence that is either a
  structure MCID or an /Artifact;
* marked-content sequences never straddle q/Q, BT/ET or pre-existing BMC/BDC/EMC
  boundaries, never start inside a path object;
* text-showing operators shared by several owners are split at glyph level
  (Tj/TJ/'/" with simple or Identity-H/V fonts) - this does not change rendering
  because text-space advances are cumulative.  Unsplittable cases fall back to
  the majority owner and are reported.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

import pikepdf

from pdfa11y.adapters.layout.grounded import INLINE_IMAGE_OP, PATH_PAINT_OPS, TEXT_SHOW_OPS, OpCharMap

BOUNDARY_OPS = {"q", "Q", "BT", "ET", "BX", "EX"}
PAINT_OPS = TEXT_SHOW_OPS | PATH_PAINT_OPS | {"Do", "sh", INLINE_IMAGE_OP}


@dataclass(frozen=True)
class Owner:
    kind: str  # "S" structure element | "A" artifact
    eid: str
    tag: str  # BDC tag: role name for S, "Artifact" for A
    art_type: Optional[str] = None
    art_subtype: Optional[str] = None


@dataclass
class TextClaim:
    char_start: int
    char_end: int
    owner: Owner
    seq: int


@dataclass
class Fragment:
    mcid: int
    owner: Owner
    seq: int


@dataclass
class TagPageResult:
    ops: list
    fragments: list[Fragment] = field(default_factory=list)
    split_ops: int = 0
    unsplittable_conflicts: int = 0
    default_artifact_ops: int = 0
    default_artifact_text_ops: int = 0
    stripped_mc: int = 0
    warnings: list[str] = field(default_factory=list)


def _instr(operands: list, operator: str):
    return pikepdf.ContentStreamInstruction(operands, pikepdf.Operator(operator))


def _name(op) -> str:
    return INLINE_IMAGE_OP if isinstance(op, pikepdf.ContentStreamInlineImage) else str(op.operator)


def _is_existing_semantic_mc(op) -> bool:
    """BDC with an MCID, or Artifact BMC/BDC (pre-existing tagging to be replaced)."""
    name = _name(op)
    if name not in ("BDC", "BMC"):
        return False
    ops = list(op.operands)
    tag = str(ops[0]) if ops else ""
    if tag == "/Artifact":
        return True
    if name == "BDC" and len(ops) > 1 and isinstance(ops[1], pikepdf.Dictionary) and "/MCID" in ops[1]:
        return True
    return False


def tag_page(
    ops: list,
    text_claims: dict[int, list[TextClaim]],
    unit_claims: dict[int, tuple[int, Owner, int]],
    char_maps: dict[int, OpCharMap],
    strip_existing: bool = True,
    default_owner: Optional[Owner] = None,
    color_overrides: Optional[dict[int, tuple[list, list]]] = None,
) -> TagPageResult:
    """Return new operator list with marked content inserted.

    text_claims: op_index -> claims over glyph ranges of that operator.
    unit_claims: op_start -> (op_end, owner, seq) for graphic units (paths, Do, sh, inline images).
    """
    default_owner = default_owner or Owner("A", "_default", "Artifact", "Layout")
    out: list = []
    res = TagPageResult(ops=out)
    next_mcid = 0
    cur: Optional[Owner] = None
    cur_frag: Optional[Fragment] = None
    orig_stack: list[bool] = []  # True if the original MC was stripped

    def close() -> None:
        nonlocal cur, cur_frag
        if cur is not None:
            out.append(_instr([], "EMC"))
        cur = None
        cur_frag = None

    def ensure(owner: Owner, seq: int) -> None:
        nonlocal cur, cur_frag, next_mcid
        if cur == owner:
            if cur_frag is not None and seq < cur_frag.seq:
                cur_frag.seq = seq
            return
        close()
        if owner.kind == "S":
            out.append(_instr([pikepdf.Name("/" + owner.tag), pikepdf.Dictionary(MCID=next_mcid)], "BDC"))
            cur_frag = Fragment(mcid=next_mcid, owner=owner, seq=seq)
            res.fragments.append(cur_frag)
            next_mcid += 1
        else:
            props = {}
            if owner.art_type:
                props["/Type"] = pikepdf.Name("/" + owner.art_type)
            if owner.art_subtype:
                props["/Subtype"] = pikepdf.Name("/" + owner.art_subtype)
            if props:
                out.append(_instr([pikepdf.Name.Artifact, pikepdf.Dictionary(props)], "BDC"))
            else:
                out.append(_instr([pikepdf.Name.Artifact], "BMC"))
            cur_frag = None
        cur = owner

    i = 0
    n = len(ops)
    while i < n:
        op = ops[i]
        name = _name(op)
        if name in ("BMC", "BDC"):
            stripped = strip_existing and _is_existing_semantic_mc(op)
            orig_stack.append(stripped)
            close()
            if stripped:
                res.stripped_mc += 1
            else:
                out.append(op)
            i += 1
            continue
        if name == "EMC":
            close()
            stripped = orig_stack.pop() if orig_stack else False
            if not stripped:
                out.append(op)
            i += 1
            continue
        if name in BOUNDARY_OPS:
            close()
            out.append(op)
            i += 1
            continue
        if i in unit_claims and not (name == "Do" and text_claims.get(i)):
            end, owner, seq = unit_claims[i]
            ensure(owner, seq)
            # a path unit includes construction + optional clip + painting operator
            for k in range(i, min(end, n - 1) + 1):
                out.append(ops[k])
            i = end + 1
            continue
        if name in TEXT_SHOW_OPS:
            claims = text_claims.get(i, [])
            recolor = (color_overrides or {}).get(i)  # D34: (set ops, restore ops) around this operator
            if recolor:
                out.extend(recolor[0])
            if not claims:
                ensure(default_owner, 10**9)
                res.default_artifact_ops += 1
                res.default_artifact_text_ops += 1
                out.append(op)
                if recolor:
                    out.extend(recolor[1])
                i += 1
                continue
            owners = {c.owner for c in claims}
            if len(owners) == 1:
                ensure(claims[0].owner, min(c.seq for c in claims))
                out.append(op)
            else:
                cm = char_maps.get(i)
                pieces = _split_text_op(op, name, claims, cm) if cm is not None and cm.splittable else None
                if pieces is None:
                    res.unsplittable_conflicts += 1
                    major = Counter()
                    for c in claims:
                        major[c.owner] += c.char_end - c.char_start
                    owner = major.most_common(1)[0][0]
                    res.warnings.append(f"op {i}: glyphs of {len(owners)} elements in unsplittable operator; "
                                        f"assigned to {owner.eid}")
                    ensure(owner, min(c.seq for c in claims))
                    out.append(op)
                else:
                    res.split_ops += 1
                    for piece_op, owner, seq in pieces:
                        ensure(owner, seq)
                        out.append(piece_op)
            if recolor:
                out.extend(recolor[1])
            i += 1
            continue
        if name in PAINT_OPS and name not in ("n",):
            claims = text_claims.get(i)  # Do of a form XObject containing text
            if claims:
                major = Counter()
                for c in claims:
                    major[c.owner] += c.char_end - c.char_start
                owner = major.most_common(1)[0][0]
                if len(major) > 1:
                    res.unsplittable_conflicts += 1
                    res.warnings.append(f"op {i}: form XObject text belongs to {len(major)} elements; assigned to {owner.eid}")
                ensure(owner, min(c.seq for c in claims))
            else:
                ensure(default_owner, 10**9)
                res.default_artifact_ops += 1
            out.append(op)
            i += 1
            continue
        out.append(op)
        i += 1
    close()
    if orig_stack:
        res.warnings.append(f"{len(orig_stack)} unbalanced original marked-content sequences")
    return res


def _split_text_op(op, name: str, claims: list[TextClaim], cm: OpCharMap):
    """Split a text-showing operator into per-owner pieces; None if not possible."""
    nglyph = len(cm.glyphs)
    if nglyph == 0 or any(g[1] < 0 for g in cm.glyphs):
        return None
    owner_of: list[Optional[Owner]] = [None] * nglyph
    seq_of: list[int] = [10**9] * nglyph
    for c in claims:
        if c.char_end > nglyph:
            return None
        for k in range(c.char_start, c.char_end):
            owner_of[k] = c.owner
            seq_of[k] = c.seq
    # whitespace / unclaimed glyphs follow the previous owner (or the next one at the start)
    first = next((o for o in owner_of if o is not None), None)
    last = first
    for k in range(nglyph):
        if owner_of[k] is None:
            owner_of[k] = last
        else:
            last = owner_of[k]
    operands = list(op.operands)
    if name == "TJ":
        arr = list(operands[0])
        prefix: list = []
    else:
        arr = [operands[-1]]
        prefix = operands[:-1]
    # map (seq_index, byte_offset) -> glyph index
    by_seq: dict[int, list[tuple[int, int, int]]] = {}
    for gi, (si, off, ln) in enumerate(cm.glyphs):
        by_seq.setdefault(si, []).append((gi, off, ln))
    pieces: list[tuple[list, Owner, int]] = []  # (elements, owner, seq)

    def push(elem, owner: Owner, seq: int) -> None:
        if pieces and pieces[-1][1] == owner:
            pieces[-1][0].append(elem)
            pieces[-1] = (pieces[-1][0], owner, min(pieces[-1][2], seq))
        else:
            pieces.append(([elem], owner, seq))

    cur_owner = owner_of[0]
    for si, elem in enumerate(arr):
        if isinstance(elem, pikepdf.String) or (isinstance(elem, pikepdf.Object) and elem._type_code == pikepdf.ObjectType.string):
            data = bytes(elem)
            glyphs = by_seq.get(si, [])
            if not glyphs:
                push(elem, cur_owner, 10**9)
                continue
            start = 0
            run_owner = owner_of[glyphs[0][0]]
            run_seq = seq_of[glyphs[0][0]]
            for gi, off, ln in glyphs:
                o = owner_of[gi]
                if o != run_owner:
                    push(pikepdf.String(data[start:off]), run_owner, run_seq)
                    start = off
                    run_owner = o
                    run_seq = seq_of[gi]
                else:
                    run_seq = min(run_seq, seq_of[gi])
            push(pikepdf.String(data[start:]), run_owner, run_seq)
            cur_owner = run_owner
        else:
            push(elem, cur_owner, 10**9)  # kerning number: stays with current piece
    out = []
    for idx, (elems, owner, seq) in enumerate(pieces):
        if name == "TJ":
            out.append((_instr([pikepdf.Array(elems)], "TJ"), owner, seq))
        else:
            strings = [e for e in elems if not isinstance(e, (int, float))]
            s = pikepdf.String(b"".join(bytes(e) for e in strings))
            if idx == 0 and name in ("'", '"'):
                out.append((_instr(prefix + [s], name), owner, seq))
            else:
                out.append((_instr([s], "Tj"), owner, seq))
    return out


def artifact_untagged_graphics(ops: list) -> tuple[list, int, int]:
    """Preserve mode: wrap painting operators that are outside ANY marked content as /Artifact.

    Text-showing operators outside marked content are left untouched (hiding text
    would lose content) and only counted.  Existing marked content is never changed.
    Returns (new_ops, wrapped_units, untagged_text_ops).
    """
    out: list = []
    depth = 0
    wrapped = 0
    untagged_text = 0
    path_buf: list = []
    from pdfa11y.adapters.layout.grounded import PATH_CONSTRUCT_OPS

    def wrap(seq: list) -> None:
        nonlocal wrapped
        out.append(_instr([pikepdf.Name.Artifact], "BMC"))
        out.extend(seq)
        out.append(_instr([], "EMC"))
        wrapped += 1

    for op in ops:
        name = _name(op)
        if name in ("BMC", "BDC"):
            depth += 1
            out.append(op)
            continue
        if name == "EMC":
            depth = max(0, depth - 1)
            out.append(op)
            continue
        if depth == 0 and (name in PATH_CONSTRUCT_OPS or path_buf):
            path_buf.append(op)
            if name in PATH_PAINT_OPS:
                if name == "n":
                    out.extend(path_buf)
                else:
                    wrap(path_buf)
                path_buf = []
            continue
        if depth == 0 and name in ("Do", "sh", INLINE_IMAGE_OP):
            wrap([op])
            continue
        if depth == 0 and name in TEXT_SHOW_OPS:
            untagged_text += 1
        out.append(op)
    out.extend(path_buf)
    return out, wrapped, untagged_text


def marked_content_state_errors(ops: list) -> list[str]:
    """Marked-content operators where ISO 32000-1 forbids them: inside a path object (between the first path
    construction operator and the painting operator) or unbalanced BDC/EMC."""
    from pdfa11y.adapters.layout.grounded import PATH_CONSTRUCT_OPS
    errors: list[str] = []
    in_path = False
    depth = 0
    for i, op in enumerate(ops):
        name = _name(op)
        if name in PATH_CONSTRUCT_OPS:
            in_path = True
        elif name in PATH_PAINT_OPS:
            in_path = False
        elif name in ("BDC", "BMC", "EMC", "MP", "DP"):
            if in_path:
                errors.append(f"op {i}: {name} inside a path object")
            if name in ("BDC", "BMC"):
                depth += 1
            elif name == "EMC":
                depth -= 1
                if depth < 0:
                    errors.append(f"op {i}: EMC without BDC")
                    depth = 0
    if depth:
        errors.append(f"{depth} marked-content sequence(s) not closed")
    return errors


def mcids_to_artifact(ops: list, mcids: set[int]) -> tuple[list, int]:
    """Replace ``BDC <</MCID n>>`` for the given MCIDs by ``/Artifact BMC`` (content unchanged)."""
    out = []
    n = 0
    for op in ops:
        if _name(op) == "BDC":
            operands = list(op.operands)
            props = operands[1] if len(operands) > 1 else None
            if isinstance(props, pikepdf.Dictionary) and "/MCID" in props and int(props.MCID) in mcids:
                out.append(_instr([pikepdf.Name.Artifact], "BMC"))
                n += 1
                continue
        out.append(op)
    return out, n
