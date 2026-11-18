from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.pipeline.standard_pdf_pipeline import StandardPdfPipeline
from docling.pipeline.vlm_pipeline import VlmPipeline
from docling_core.types.doc import DescriptionMetaField, DocItemLabel, DoclingDocument, ImageRef, PictureMeta, Size, TableCell, TableData
from PIL import Image

from app.shared.file import parser


class FileToHtmlTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()

    def document(self, *, describe=False) -> DoclingDocument:
        document = DoclingDocument(name="HTML 解析")
        document.add_heading("维修说明", level=1)
        document.add_text(label=DocItemLabel.TEXT, text="表格前 <标签> & 正文。")
        document.add_table(data=TableData(num_rows=1, num_cols=2, table_cells=[
            TableCell(text="维修费用汇总", col_span=2, start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=0, end_col_offset_idx=2),
        ]))
        image = ImageRef.from_pil(Image.new("RGB", (48, 32), "red"), dpi=72)
        picture = document.add_picture(image=image)
        if describe:
            picture.meta = PictureMeta(description=DescriptionMetaField(text="独立图片识别结果", created_by="vision-model"))
        document.add_page(page_no=1, size=Size(width=48, height=32), image=image)
        document.add_text(label=DocItemLabel.TEXT, text="图片后正文。")
        return document

    def test_pdf_and_image_keep_optional_vlm_page_range_and_relative_images(self) -> None:
        vlm = Mock(url="https://models.example/v1", key="test-key", model="vision-model", max_tokens=4096)
        for suffix, format_ in (("pdf", InputFormat.PDF), ("png", InputFormat.IMAGE)):
            for model in (None, vlm):
                pipeline = parser._PdfPipeline if suffix == "pdf" else VlmPipeline if model is not None else StandardPdfPipeline
                with self.subTest(format=suffix, vlm=model is not None):
                    source = self.root / f"source.{suffix}"
                    source.write_bytes(b"input for mocked converter")
                    output = self.root / "nested" / f"{suffix}-{model is not None}.html"
                    converter = Mock()
                    converter.convert.return_value = SimpleNamespace(status=ConversionStatus.SUCCESS, document=self.document(describe=suffix == "pdf" and model is not None))
                    with patch.object(parser, "DocumentConverter", return_value=converter) as factory:
                        html = parser.convert_file_to_html(source, output, vlm=model, page_range=(2, 3))
                    self.assertEqual(html, output.read_text(encoding="utf-8"))
                    self.assertIs(factory.call_args.kwargs["format_options"][format_].pipeline_cls, pipeline)
                    converter.convert.assert_called_once_with(source.resolve(), page_range=(2, 3))
                    soup = BeautifulSoup(html, "html.parser")
                    self.assertEqual(soup.find("td")["colspan"], "2")
                    self.assertIn("表格前 <标签> & 正文。", soup.get_text())
                    self.assertLess(soup.get_text().index("表格前"), soup.get_text().index("维修费用汇总"))
                    self.assertLess(soup.get_text().index("维修费用汇总"), soup.get_text().index("图片后正文"))
                    for picture in soup.find_all("img"):
                        uri = Path(picture["src"])
                        self.assertFalse(uri.is_absolute())
                        self.assertEqual((output.parent / uri).resolve().parent, source.parent / "media")
                        self.assertTrue((output.parent / uri).is_file())
                        self.assertRegex(uri.name, r"^\d{6}\.png$")
                    tables = list((source.parent / "table").glob("*.html"))
                    self.assertTrue(tables)
                    for path in tables:
                        self.assertRegex(path.name, r"^\d{6}\.html$")
                    self.assertFalse(output.with_suffix(".json").exists())

    def test_html_input_gets_separate_default_output(self) -> None:
        source = self.root / "input.html"
        source.write_text("<html><body><h1>原始标题</h1><p>原始正文。</p></body></html>", encoding="utf-8")
        original = source.read_bytes()
        html = parser.convert_file_to_html(source)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(html, (self.root / "input_converted.html").read_text(encoding="utf-8"))
        self.assertIn("原始正文。", BeautifulSoup(html, "html.parser").get_text())

    def test_invalid_output_and_source_overwrite_fail_before_conversion(self) -> None:
        source = self.root / "input.html"
        source.write_text("<html><body>原文</body></html>", encoding="utf-8")
        with patch.object(parser, "DocumentConverter") as converter:
            for output in (source, self.root / "output.json"):
                with self.subTest(output=output), self.assertRaises(ValueError):
                    parser.convert_html_to_html(source, output)
            with self.assertRaises(ValueError):
                parser.convert_file_to_html(source, page_range=(1, 1))
            with self.assertRaises(ValueError):
                parser.convert_file_to_html(self.root / "input.doc")
            converter.assert_not_called()

    def test_failed_conversion_keeps_existing_html(self) -> None:
        source = self.root / "input.pdf"
        source.write_bytes(b"input for mocked converter")
        output = self.root / "result.html"
        output.write_text("previous HTML", encoding="utf-8")
        converter = Mock()
        converter.convert.return_value = SimpleNamespace(status=ConversionStatus.PARTIAL_SUCCESS, errors=["incomplete"])
        with patch.object(parser, "DocumentConverter", return_value=converter):
            with self.assertRaisesRegex(ValueError, "解析不完整"):
                parser.convert_pdf_to_html(source, output)
            converter.convert.side_effect = RuntimeError("VLM request failed")
            vlm = Mock(url="https://models.example/v1", key="test-key", model="vision-model", max_tokens=4096)
            with self.assertRaisesRegex(RuntimeError, "VLM request failed"):
                parser.convert_pdf_to_html(source, output, vlm=vlm)
        self.assertEqual(output.read_text(encoding="utf-8"), "previous HTML")
