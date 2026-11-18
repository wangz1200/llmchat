from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from docling.datamodel.base_models import Cluster, ConversionStatus, LayoutPrediction, Page, Table, TableStructurePrediction
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.models.base_table_model import BaseTableStructureModel
from docling.models.stages.table_structure.table_structure_model import TableStructureModel
from docling_core.types.doc import BoundingBox, DocItemLabel, DoclingDocument, Size, TableCell, TableData
from PIL import Image, ImageDraw
import pymupdf as fitz
from requests import Response

from app.shared.file import parser
from tests.test_pdf_picture_description import create_native_pdf


class PdfCombinedPipelineTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.vlm = Mock(url="https://models.example/v1", key="test-key", model="vision-model", max_tokens=4096)
        self.api = parser._document_format_option(
            parser.InputFormat.PDF, self.vlm, temperature=0.25, provider="deepseek",
        ).pipeline_options.picture_description_options

    def image_bytes(self) -> bytes:
        image = Image.new("RGB", (200, 120), "white")
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    def response(self, *, finish_reason="stop") -> Response:
        html = '<div data-label="Table" data-bbox="0 0 1000 1000"><table><tr><th colspan="2">费用汇总</th></tr><tr><td>维修费</td><td>100</td></tr></table></div>'
        response = Response()
        response.status_code = 200
        response.headers["content-type"] = "application/json"
        response._content = json.dumps({
            "id": "table-test", "object": "chat.completion", "created": 0, "model": "vision-model",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": html}, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 40, "total_tokens": 60},
        }, ensure_ascii=False).encode("utf-8")
        return response

    def merged_pdf(self) -> Path:
        source = self.root / "merged.pdf"
        with fitz.open() as document:
            page = document.new_page(width=600, height=800)
            page.draw_rect(fitz.Rect(60, 100, 540, 190))
            for y in (130, 160):
                page.draw_line((60 if y == 130 else 220, y), (540, y))
            for x in (220, 380):
                page.draw_line((x, 130), (x, 190))
            for x, y, text in ((75, 120, "费用汇总"), (75, 150, "汽车"), (235, 150, "维修费"),
                               (395, 150, "100"), (235, 180, "保养费"), (395, 180, "200")):
                page.insert_text((x, y), text, fontname="china-s", fontsize=11)
            page.insert_text((60, 250), "Unruled native region", fontsize=12)
            document.save(source)
        return source

    def test_native_cells_keep_rowspan_colspan_and_exact_values(self) -> None:
        source = self.merged_pdf()
        data, image, region = parser._PDF_EXECUTOR.submit(
            parser._read_pdf_table, source, 1, BoundingBox(l=58, t=98, r=542, b=192), False,
        ).result()
        self.assertIsNone(image)
        self.assertEqual((data.num_rows, data.num_cols), (3, 3))
        self.assertEqual([[cell.text for cell in row] for row in data.grid], [
            ["费用汇总", "费用汇总", "费用汇总"], ["汽车", "维修费", "100"], ["汽车", "保养费", "200"],
        ])
        header = next(cell for cell in data.table_cells if cell.text == "费用汇总")
        car = next(cell for cell in data.table_cells if cell.text == "汽车")
        self.assertEqual(header.col_span, 3)
        self.assertEqual(car.row_span, 2)

    def test_pdf_table_adapter_only_delegates_unhandled_regions(self) -> None:
        source = self.merged_pdf()
        native = Cluster(id=1, label=DocItemLabel.TABLE, bbox=BoundingBox(l=58, t=98, r=542, b=192), confidence=1)
        unruled = Cluster(id=2, label=DocItemLabel.TABLE, bbox=BoundingBox(l=55, t=225, r=545, b=275), confidence=1)
        text = Cluster(id=3, label=DocItemLabel.TEXT, bbox=BoundingBox(l=0, t=0, r=50, b=50), confidence=1)
        page = Page(page_no=1, size=Size(width=600, height=800))
        page.predictions.layout = LayoutPrediction(clusters=[native, unruled, text])
        original = Mock(spec=BaseTableStructureModel)
        original.enabled = True
        original.options = parser.TableStructureOptions()
        original.predict_tables.return_value = [TableStructurePrediction(table_map={2: Table(
            id=2, page_no=1, label=DocItemLabel.TABLE, cluster=unruled,
            otsl_seq=[], num_rows=1, num_cols=1, table_cells=[TableCell(
                text="Unruled native region", start_row_offset_idx=0, end_row_offset_idx=1,
                start_col_offset_idx=0, end_col_offset_idx=1,
            )],
        )})]
        model = parser._PdfTableModel(original, PdfPipelineOptions(do_ocr=False))
        prediction = model.predict_tables(SimpleNamespace(input=SimpleNamespace(file=source)), [page])[0]
        self.assertEqual(set(prediction.table_map), {1, 2})
        self.assertEqual((prediction.table_map[1].num_rows, prediction.table_map[1].num_cols), (3, 3))
        original.predict_tables.assert_called_once()
        delegated_page = original.predict_tables.call_args.args[1][0]
        self.assertEqual([cluster.id for cluster in delegated_page.predictions.layout.clusters], [2, 3])
        self.assertEqual([cluster.id for cluster in page.predictions.layout.clusters], [1, 2, 3])

    def test_raster_table_render_restores_transparency_and_full_bounds(self) -> None:
        buffer = BytesIO()
        image = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
        ImageDraw.Draw(image).text((40, 40), "Header", fill="black")
        image.save(buffer, format="PNG")
        source = self.root / "raster.pdf"
        with fitz.open() as document:
            page = document.new_page(width=600, height=800)
            page.insert_text((40, 60), "Native text outside table")
            page.insert_image(fitz.Rect(90, 120, 390, 420), stream=buffer.getvalue())
            document.save(source)
        data, encoded, region = parser._PDF_EXECUTOR.submit(
            parser._read_pdf_table, source, 1, BoundingBox(l=95, t=125, r=385, b=415), True,
        ).result()
        self.assertIsNone(data)
        self.assertEqual((region.l, region.t, region.r, region.b), (90, 120, 390, 420))
        with Image.open(BytesIO(encoded)) as rendered:
            self.assertEqual(rendered.size, (600, 600))
            self.assertEqual(rendered.getpixel((15, 15))[:3], (255, 255, 255))
        data, encoded, _ = parser._PDF_EXECUTOR.submit(
            parser._read_pdf_table, source, 1, BoundingBox(l=95, t=125, r=385, b=415), False,
        ).result()
        self.assertIsNone(data)
        self.assertIsNone(encoded)

    def test_image_table_uses_docling_vlm_and_keeps_merged_headers(self) -> None:
        with patch("requests.Session.post", return_value=self.response()) as request:
            data = parser._image_table_data(self.image_bytes(), self.api)
        request.assert_called_once()
        self.assertEqual((data.num_rows, data.num_cols), (2, 2))
        self.assertEqual([[cell.text for cell in row] for row in data.grid], [["费用汇总", "费用汇总"], ["维修费", "100"]])
        self.assertEqual(data.table_cells[0].col_span, 2)
        self.assertTrue(all(cell.bbox is None and getattr(cell, "ref", None) is None for cell in data.table_cells))
        payload = request.call_args.kwargs["json"]
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertEqual(payload["temperature"], 0.25)
        self.vlm.extract.assert_not_called()

    def test_truncated_image_table_is_rejected(self) -> None:
        with (
            patch("requests.Session.post", return_value=self.response(finish_reason="length")),
            self.assertRaisesRegex(ValueError, "图片表格解析不完整"),
        ):
            parser._image_table_data(self.image_bytes(), self.api)

    def test_image_table_flattens_foreign_document_references(self) -> None:
        document = DoclingDocument(name="rich cell")
        group = document.add_group(name="cell")
        document.add_text(label=DocItemLabel.TEXT, text="维修", parent=group)
        document.add_text(label=DocItemLabel.TEXT, text="100元", parent=group)
        data = TableData.model_validate({
            "num_rows": 1, "num_cols": 1, "table_cells": [{
                "text": "", "ref": {"$ref": group.self_ref},
                "start_row_offset_idx": 0, "end_row_offset_idx": 1,
                "start_col_offset_idx": 0, "end_col_offset_idx": 1,
            }],
        })
        document.add_table(data=data)
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)
        with patch.object(parser, "DocumentConverter", return_value=converter):
            result = parser._image_table_data(self.image_bytes(), self.api)
        self.assertEqual(result.table_cells[0].text, "维修\n100元")
        self.assertIsNone(result.table_cells[0].ref)
        self.assertIsNotNone(data.table_cells[0].ref)

    def test_image_table_rejects_ambiguous_empty_and_partial_results(self) -> None:
        for count in (0, 2):
            document = DoclingDocument(name="test")
            for _ in range(count):
                document.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[TableCell(
                    text="value", start_row_offset_idx=0, end_row_offset_idx=1,
                    start_col_offset_idx=0, end_col_offset_idx=1,
                )]))
            converter = Mock()
            converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)
            with self.subTest(count=count), patch.object(parser, "DocumentConverter", return_value=converter):
                with self.assertRaisesRegex(ValueError, "一个表格"):
                    parser._image_table_data(self.image_bytes(), self.api)
        document = DoclingDocument(name="empty")
        document.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[TableCell(
            text="", start_row_offset_idx=0, end_row_offset_idx=1,
            start_col_offset_idx=0, end_col_offset_idx=1,
        )]))
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=document)
        with patch.object(parser, "DocumentConverter", return_value=converter), self.assertRaisesRegex(ValueError, "结果为空"):
            parser._image_table_data(self.image_bytes(), self.api)

    def test_public_conversion_bypasses_tableformer_and_keeps_source_page(self) -> None:
        original = self.root / "original.pdf"
        create_native_pdf(original)
        source = self.root / "source.pdf"
        with fitz.open(original) as input_document, fitz.open() as document:
            document.new_page(width=600, height=800)
            document.insert_pdf(input_document, from_page=0, to_page=0)
            document.save(source)
        with patch.object(TableStructureModel, "predict_tables", side_effect=AssertionError("原生线框表不应调用 TableFormer")):
            result = parser.convert_pdf_to_json(source, self.root / "document.json", page_range=(2, 2))
        self.assertEqual(set(result["pages"]), {"2"})
        document = DoclingDocument.load_from_json(self.root / "document.json")
        table = document.tables[0]
        self.assertEqual((table.data.num_rows, table.data.num_cols), (3, 2))
        self.assertEqual([prov.page_no for prov in table.prov], [2])
        self.assertEqual(table.children, [])
        self.assertTrue((self.root / str(table.image.uri)).is_file())
        self.assertEqual([[cell.text for cell in row] for row in table.data.grid], [
            ["Item", "Amount"], ["Maintenance", "100.00"], ["Tax", "13.00"],
        ])
