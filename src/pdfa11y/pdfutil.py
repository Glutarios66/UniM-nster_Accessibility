"""Small PDF helpers shared by parser, writer and validators."""

from __future__ import annotations

from typing import Any, Iterator

import pikepdf

# ISO 32000-1:2008 14.8.4 standard structure types (PDF 1.7 / PDF/UA-1).
STANDARD_ROLES_17 = {
    "Document", "Part", "Art", "Sect", "Div", "BlockQuote", "Caption", "TOC", "TOCI", "Index",
    "NonStruct", "Private", "P", "H", "H1", "H2", "H3", "H4", "H5", "H6", "L", "LI", "Lbl", "LBody",
    "Table", "TR", "TH", "TD", "THead", "TBody", "TFoot", "Span", "Quote", "Note", "Reference",
    "BibEntry", "Code", "Link", "Annot", "Ruby", "RB", "RT", "RP", "Warichu", "WT", "WP", "Figure",
    "Formula", "Form",
}
# Additional PDF 2.0 standard structure types (ISO 32000-2 14.8.4).
STANDARD_ROLES_20 = {"DocumentFragment", "Aside", "Title", "FENote", "Sub", "Em", "Strong", "Artifact"}
STANDARD_ROLES = STANDARD_ROLES_17 | STANDARD_ROLES_20


def pdf_text(obj: Any) -> str:
    """Decode a PDF text string (PDFDocEncoding / UTF-16) to str; '' if absent."""
    if obj is None:
        return ""
    try:
        if isinstance(obj, pikepdf.String):
            return str(obj)
        if isinstance(obj, pikepdf.Name):
            return str(obj).lstrip("/")
        return str(obj)
    except Exception:
        try:
            return bytes(obj).decode("latin-1", "replace")
        except Exception:
            return ""


def number_tree_items(node: Any, depth: int = 0) -> Iterator[tuple[int, Any]]:
    """Iterate (key, value) pairs of a PDF number tree."""
    if depth > 32 or node is None:
        return
    nums = node.get("/Nums")
    if nums is not None:
        for i in range(0, len(nums) - 1, 2):
            yield int(nums[i]), nums[i + 1]
    kids = node.get("/Kids")
    if kids is not None:
        for k in kids:
            yield from number_tree_items(k, depth + 1)


def page_objgen_index(pdf: pikepdf.Pdf) -> dict[tuple[int, int], int]:
    return {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
