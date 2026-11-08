import json, sys, time
from importlib.metadata import version
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
opts = PdfPipelineOptions(do_ocr=False, do_table_structure=False, do_formula_enrichment=True)
conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
t = time.perf_counter()
doc = conv.convert(sys.argv[1], page_range=(6, 6)).document
fs = [it for it in doc.texts if str(it.label).endswith("formula") and it.prov[0].bbox.l < 400]  # labels at x>400
fs.sort(key=lambda it: -it.prov[0].bbox.t)
items = {f"f{i}": {"latex": it.text, "s": None} for i, it in enumerate(fs, 1)}
json.dump({"tool": "docling-pdf", "version": f"docling {version('docling')} CodeFormula (PDF input)", "items": items,
           "load_s": round(time.perf_counter() - t, 2)}, open(sys.argv[2], "w"), indent=1)
