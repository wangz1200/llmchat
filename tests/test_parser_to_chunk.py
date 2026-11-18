import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from docling_core.types.doc import (
    DescriptionMetaField,
    DocItemLabel,
    DoclingDocument,
    Formatting,
    ImageRef,
    PictureMeta,
    Size,
    TableCell,
    TableData,
)

from app.shared.file.parser import Parser


class ParserToChunkTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / "document.docx"
        self.output = self.source.with_suffix(".json")

    def write(self, document: DoclingDocument) -> None:
        self.output.write_text(
            json.dumps(document.export_to_dict(), ensure_ascii=False),
            encoding="utf-8",
        )

    def test_threshold_is_checked_after_adding_a_complete_paragraph(self) -> None:
        for second in ("乙" * 4, "乙" * 5):
            with self.subTest(second=second):
                document = DoclingDocument(name="字符窗口")
                for text in ("甲" * 4, second, "丙"):
                    document.add_text(label=DocItemLabel.TEXT, text=text)
                self.write(document)
                self.assertEqual(Parser(self.source).to_chunk(max_chars=10), [
                    "甲" * 4 + "\n\n" + second,
                    "丙",
                ])

    def test_long_paragraph_is_kept_whole_and_top_heading_repeats(self) -> None:
        document = DoclingDocument(name="完整段落")
        document.add_text(label=DocItemLabel.TEXT, text="前言。")
        heading = document.add_heading("第一章", level=1)
        section = document.add_heading("第一节", level=2, parent=heading)
        paragraph = "完整段落，不应被截断。" * 10
        document.add_text(label=DocItemLabel.TEXT, text=paragraph, parent=section)
        document.add_text(label=DocItemLabel.TEXT, text="下一段。", parent=section)
        other = document.add_heading("第二章", level=1)
        document.add_text(label=DocItemLabel.TEXT, text="另一章正文。", parent=other)
        self.write(document)
        chunks = Parser(self.source).to_chunk(max_chars=40)
        self.assertEqual(chunks, [
            "前言。",
            "# 第一章\n\n## 第一节\n\n" + paragraph,
            "# 第一章\n\n下一段。",
            "# 第二章\n\n另一章正文。",
        ])

    def test_inline_runs_keep_superscript_and_stay_in_one_chunk(self) -> None:
        document = DoclingDocument(name="行内文字")
        heading = document.add_heading("构造特征", level=1)
        inline = document.add_inline_group(parent=heading)
        document.add_text(label=DocItemLabel.TEXT, text="面积66Km", parent=inline)
        document.add_text(
            label=DocItemLabel.TEXT, text="2", parent=inline,
            formatting=Formatting(script="super"),
        )
        document.add_text(label=DocItemLabel.TEXT, text="，受断层控制。", parent=inline)
        document.add_text(label=DocItemLabel.TEXT, text="后续段落。", parent=heading)
        self.write(document)
        chunks = Parser(self.source).to_chunk(max_chars=1)
        self.assertEqual(len(chunks), 2)
        self.assertTrue(chunks[0].startswith("# 构造特征\n\n"))
        self.assertIn("面积66Km<sup>2</sup>，受断层控制。", chunks[0])
        self.assertEqual(chunks[1], "# 构造特征\n\n后续段落。")

    def test_picture_description_and_nested_merged_table_are_indivisible(self) -> None:
        document = DoclingDocument(name="图表")
        heading = document.add_heading("费用说明", level=1)
        picture = document.add_picture(
            parent=heading,
            image=ImageRef(
                mimetype="image/png", dpi=72, size=Size(width=10, height=10),
                uri=Path("media/000001.png"),
            ),
        )
        picture.meta = PictureMeta(description=DescriptionMetaField(
            text="图中说明第一段。\n\n图中说明第二段。", created_by="vision-model",
        ))
        document.add_table(parent=picture, data=TableData(
            num_rows=2, num_cols=2,
            table_cells=[
                TableCell(text="费用汇总", col_span=2, column_header=True,
                          start_row_offset_idx=0, end_row_offset_idx=1,
                          start_col_offset_idx=0, end_col_offset_idx=2),
                TableCell(text="维修费", start_row_offset_idx=1, end_row_offset_idx=2,
                          start_col_offset_idx=0, end_col_offset_idx=1),
                TableCell(text="100元", start_row_offset_idx=1, end_row_offset_idx=2,
                          start_col_offset_idx=1, end_col_offset_idx=2),
            ],
        ))
        document.add_text(label=DocItemLabel.TEXT, text="图表之后。", parent=heading)
        self.write(document)
        original = self.output.read_bytes()
        with patch("docling_core.types.doc.PictureItem.get_image", side_effect=AssertionError("图片无需重新加载")):
            chunks = Parser(self.source).to_chunk(max_chars=1)
        self.assertEqual(len(chunks), 2)
        self.assertIn("![Image](media/000001.png)", chunks[0])
        self.assertIn("图中说明第一段。", chunks[0])
        self.assertIn("图中说明第二段。", chunks[0])
        self.assertIn('colspan="2"', chunks[0])
        for text in ("费用汇总", "维修费", "100元", "<table>", "</table>"):
            self.assertEqual(chunks[0].count(text), 1)
        self.assertEqual(chunks[1], "# 费用说明\n\n图表之后。")
        self.assertEqual(self.output.read_bytes(), original)

    def test_loads_json_once_and_reuses_the_in_memory_document(self) -> None:
        document = DoclingDocument(name="JSON来源")
        document.add_text(label=DocItemLabel.TEXT, text="磁盘里的正文。")
        self.write(document)
        instance = Parser(self.source)
        with patch("app.shared.file.parser.DocumentConverter") as converter:
            self.assertEqual(instance.to_chunk(), ["磁盘里的正文。"])
            self.output.unlink()
            self.assertEqual(instance.to_chunk(), ["磁盘里的正文。"])
        converter.assert_not_called()
        self.write(document)
        self.assertEqual(Parser(self.output).to_chunk(), ["磁盘里的正文。"])

    def test_inline_html_tags_do_not_trigger_early_splitting(self) -> None:
        document = DoclingDocument(name="行内计数")
        inline = document.add_inline_group()
        document.add_text(label=DocItemLabel.TEXT, text="甲" * 4, parent=inline)
        document.add_text(
            label=DocItemLabel.TEXT, text="2", parent=inline,
            formatting=Formatting(script="super"),
        )
        document.add_text(label=DocItemLabel.TEXT, text="乙" * 4, parent=inline)
        for text in ("丙", "丁", "戊"):
            document.add_text(label=DocItemLabel.TEXT, text=text)
        self.write(document)
        chunks = Parser(self.source).to_chunk(max_chars=15)
        self.assertEqual(len(chunks), 2)
        self.assertIn("甲甲甲甲<sup>2</sup>乙乙乙乙", chunks[0])
        self.assertTrue(chunks[0].endswith("\n\n丙\n\n丁"))
        self.assertEqual(chunks[1], "戊")

    def test_table_is_counted_as_compact_markdown_but_keeps_merged_cells(self) -> None:
        document = DoclingDocument(name="表格计数")
        document.add_table(data=TableData(
            num_rows=2, num_cols=2,
            table_cells=[
                TableCell(text="汇总", col_span=2, column_header=True,
                          start_row_offset_idx=0, end_row_offset_idx=1,
                          start_col_offset_idx=0, end_col_offset_idx=2),
                TableCell(text="甲", start_row_offset_idx=1, end_row_offset_idx=2,
                          start_col_offset_idx=0, end_col_offset_idx=1),
                TableCell(text="1", start_row_offset_idx=1, end_row_offset_idx=2,
                          start_col_offset_idx=1, end_col_offset_idx=2),
            ],
        ))
        paragraph = "乙" * 90
        document.add_text(label=DocItemLabel.TEXT, text=paragraph)
        document.add_text(label=DocItemLabel.TEXT, text="末尾")
        self.write(document)
        chunks = Parser(self.source).to_chunk(max_chars=100)
        self.assertEqual(len(chunks), 2)
        self.assertIn('colspan="2"', chunks[0])
        self.assertIn("<table>", chunks[0])
        self.assertTrue(chunks[0].endswith("\n\n" + paragraph))
        self.assertEqual(chunks[1], "末尾")

    def test_empty_document_heading_only_and_invalid_threshold(self) -> None:
        document = DoclingDocument(name="空文档")
        self.write(document)
        self.assertEqual(Parser(self.source).to_chunk(), [])
        document.add_heading("只有标题", level=1)
        self.write(document)
        self.assertEqual(Parser(self.source).to_chunk(), ["# 只有标题"])
        for value in (0, -1):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "max_chars"):
                Parser(self.source).to_chunk(max_chars=value)
