"""Structure tree construction by OpenDataLoader (``format=tagged-pdf``, Apache-2.0) as an alternative writer.

OpenDataLoader tags the *input* PDF itself (its own layout analysis; the pdfa11y IR is not used). With
``postprocess: pdfa11y`` the document-level steps and the deterministic PDF/UA repairs of pdfa11y (ua_fixups,
language, title, DisplayDocTitle, Tabs) are applied on top - this isolates the tagging itself from the
document-level settings when comparing writers. The conformance gate and the validators run as usual.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Literal, Optional

from pdfa11y.ir.models import DocumentIR
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus


class ODLWriterParams(AdapterParams):
    postprocess: Literal["none", "pdfa11y"] = "none"
    use_struct_tree: bool = False


class OpenDataLoaderTaggedWriter(StageAdapter):
    name = "opendataloader_tagged_pdf"
    stage = Stage.WRITE
    version = "1.0"
    description = "OpenDataLoader auto-tagging (tagged-pdf) as the writer; optional pdfa11y post-processing."
    requires = ("opendataloader",)
    Params = ODLWriterParams

    def run(self, ir: Optional[DocumentIR], ctx, params: ODLWriterParams) -> StageResult:  # type: ignore[override]
        import opendataloader_pdf
        from importlib.metadata import version
        out_path = ctx.path("output.pdf")
        with tempfile.TemporaryDirectory() as td:
            opendataloader_pdf.convert(input_path=[str(ctx.working_pdf)], output_dir=td, format="tagged-pdf", quiet=True,
                                       use_struct_tree=params.use_struct_tree)
            tagged = next(Path(td).glob("*_tagged.pdf"))
            shutil.copy(tagged, out_path)
        report = {"writer": "opendataloader-pdf", "version": version("opendataloader-pdf"), "postprocess": params.postprocess}
        if params.postprocess == "pdfa11y" and ir is not None:
            import pikepdf
            from pdfa11y.adapters.writer import ua_fixups
            from pdfa11y.adapters.writer.pikepdf_writer import WriterParams, _document_level, _pdfa_part
            with pikepdf.open(out_path, allow_overwriting_input=True) as pdf:
                ua_fixups.apply(pdf, ir, report, {}, pdfa_part=_pdfa_part(pdf), source_pdf=Path(ctx.working_pdf))
                _document_level(pdf, ir, WriterParams(generate_bookmarks=False), report)
                pdf.save(out_path)
        ctx.output_pdf = out_path
        if ir is not None:
            ir.stage_state["write.mode"] = "opendataloader"
            ir.add_decision(stage="write", rule="writer.opendataloader", outcome="applied",
                            reason=f"tagged by OpenDataLoader {report['version']} (postprocess={params.postprocess})",
                            features={k: v for k, v in report.items() if isinstance(v, (str, int, float))})
        return StageResult(ir=ir, status=StageStatus.OK, artifacts={"output_pdf": out_path},
                           summary=f"OpenDataLoader {report['version']} tagged-pdf, postprocess={params.postprocess}")
