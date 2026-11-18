import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.types.doc import (
    BoundingBox,
    DescriptionMetaField,
    DocItemLabel,
    DoclingDocument,
    FloatingMeta,
    ImageRef,
    PictureMeta,
    ProvenanceItem,
    RefItem,
    Size,
    TableCell,
    TableData,
)
from PIL import Image
from tokenizers import Tokenizer, models, pre_tokenizers
from transformers import PreTrainedTokenizerFast

from app.shared.file import parser


class JsonToChunkTests(TestCase):

    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "document.json"

    def tokenizer(self, max_tokens: int) -> HuggingFaceTokenizer:
        engine = Tokenizer(models.WordLevel(vocab={"[UNK]": 0}, unk_token="[UNK]"))
        engine.pre_tokenizer = pre_tokenizers.Split("", behavior="isolated")
        return HuggingFaceTokenizer(
            tokenizer=PreTrainedTokenizerFast(tokenizer_object=engine, unk_token="[UNK]", model_max_length=1_000_000),
            max_tokens=max_tokens,
        )

    def provenance(self, page: int, text: str) -> ProvenanceItem:
        return ProvenanceItem(
            page_no=page,
            bbox=BoundingBox(l=0, t=0, r=100, b=10),
            charspan=(0, len(text)),
        )

    def document(self) -> DoclingDocument:
        document = DoclingDocument(name="维修手册")
        document.add_page(page_no=1, size=Size(width=100, height=100))
        document.add_page(page_no=2, size=Size(width=100, height=100))
        heading = document.add_heading("维修费用", level=1)
        document.add_text(label=DocItemLabel.TEXT, text="表格之前的处理说明。", parent=heading, prov=self.provenance(1, "表格之前的处理说明。"))
        rows = [["项目", "金额"]] + [[f"维修项目{index:02d}", str(100 + index)] for index in range(1, 17)]
        cells = [
            TableCell(text=value, column_header=row == 0, start_row_offset_idx=row, end_row_offset_idx=row + 1, start_col_offset_idx=column, end_col_offset_idx=column + 1)
            for row, values in enumerate(rows)
            for column, value in enumerate(values)
        ]
        table = document.add_table(data=TableData(num_rows=len(rows), num_cols=2, table_cells=cells), parent=heading, prov=self.provenance(1, "费用表"))
        table.meta = FloatingMeta()
        table.meta.set_custom_field(namespace="llmchat", name="file", value={"uri": "table/000001.html", "mimetype": "text/html"})
        image = Image.new("RGB", (20, 10), "red")
        (self.root / "media").mkdir()
        image.save(self.root / "media" / "000001.png")
        reference = ImageRef.from_pil(image, dpi=72)
        reference.uri = Path("media/000001.png")
        picture = document.add_picture(image=reference, parent=heading, prov=self.provenance(1, "维修流程图"))
        picture.meta = PictureMeta(description=DescriptionMetaField(text="图片识别：登记、审批、维修、报销。", created_by="vision-model"))
        other = document.add_heading("其它事项", level=1)
        document.add_text(label=DocItemLabel.TEXT, text="其它事项的独立正文。", parent=other, prov=self.provenance(2, "其它事项的独立正文。"))
        self.write(document)
        return document

    def write(self, document: DoclingDocument) -> None:
        self.source.write_text(json.dumps(document.export_to_dict(), ensure_ascii=False), encoding="utf-8")

    def test_content_order_headings_pages_and_asset_references_are_preserved(self) -> None:
        document = self.document()
        original = self.source.read_bytes()
        chunks = parser.convert_json_to_chunk(self.source, tokenizer=self.tokenizer(4096))
        self.assertEqual([chunk["index"] for chunk in chunks], list(range(len(chunks))))
        text = "\n".join(chunk["text"] for chunk in chunks)
        self.assertLess(text.index("表格之前"), text.index("维修项目01"))
        self.assertLess(text.index("维修项目16"), text.index("图片识别"))
        self.assertLess(text.index("图片识别"), text.index("其它事项的独立正文"))
        first = [chunk for chunk in chunks if "维修费用" in chunk["headings"]]
        second = [chunk for chunk in chunks if "其它事项" in chunk["headings"]]
        self.assertTrue(first)
        self.assertTrue(second)
        self.assertTrue(all(chunk["pages"] == [1] for chunk in first))
        self.assertTrue(all(chunk["pages"] == [2] for chunk in second))
        assets = [asset for chunk in chunks for asset in chunk["assets"]]
        self.assertEqual({asset["type"] for asset in assets}, {"picture", "table"})
        self.assertIn("media/000001.png", [asset["uri"].replace("\\", "/") for asset in assets])
        self.assertIn("table/000001.html", [asset["uri"] for asset in assets])
        for chunk in chunks:
            self.assertEqual(len(chunk["refs"]), len(set(chunk["refs"])))
            for ref in chunk["refs"]:
                RefItem(cref=ref).resolve(document)
            for heading in chunk["headings"]:
                self.assertIn(heading, chunk["embedding_text"])
            self.assertNotIn("media/000001.png", chunk["embedding_text"])
        self.assertEqual(self.source.read_bytes(), original)
        json.dumps(chunks, ensure_ascii=False)

    def test_long_table_repeats_headers_and_keeps_every_row_within_budget(self) -> None:
        document = self.document()
        tokenizer = self.tokenizer(160)
        chunks = parser.convert_json_to_chunk(self.source, tokenizer=tokenizer)
        tables = [chunk for chunk in chunks if document.tables[0].self_ref in chunk["refs"]]
        self.assertGreater(len(tables), 1)
        for chunk in tables:
            self.assertIn("项目", chunk["text"])
            self.assertIn("金额", chunk["text"])
            self.assertTrue(any(asset["type"] == "table" for asset in chunk["assets"]))
        combined = "\n".join(chunk["text"] for chunk in tables)
        for index in range(1, 17):
            self.assertIn(f"维修项目{index:02d}", combined)
        for chunk in chunks:
            self.assertLessEqual(tokenizer.count_tokens(chunk["embedding_text"]), 160)

    def test_long_paragraph_splits_without_losing_text(self) -> None:
        document = DoclingDocument(name="长正文")
        heading = document.add_heading("维修说明", level=1)
        text = "维修费用需要登记。维修费用需要审批。维修完成以后报销。" * 20
        document.add_text(label=DocItemLabel.TEXT, text=text, parent=heading)
        self.write(document)
        tokenizer = self.tokenizer(80)
        chunks = parser.convert_json_to_chunk(self.source, tokenizer=tokenizer)
        self.assertGreater(len(chunks), 1)
        self.assertEqual("".join(chunk["text"] for chunk in chunks).replace("\n", ""), text)
        self.assertTrue(all(tokenizer.count_tokens(chunk["embedding_text"]) <= 80 for chunk in chunks))

    def test_nested_table_in_picture_preserves_content_and_inherits_page(self) -> None:
        document = DoclingDocument(name="图中表格")
        document.add_page(page_no=7, size=Size(width=100, height=100))
        picture = document.add_picture(prov=self.provenance(7, "生产曲线"))
        picture.meta = PictureMeta(description=DescriptionMetaField(text="生产曲线和拟合公式。", created_by="vision-model"))
        rows = [["组别", "公式"]] + [[f"拟合公式第{index:02d}组", f"q={index}.01e-0.0001t"] for index in range(1, 17)]
        cells = [
            TableCell(text=value, column_header=row == 0, start_row_offset_idx=row, end_row_offset_idx=row + 1, start_col_offset_idx=column, end_col_offset_idx=column + 1)
            for row, values in enumerate(rows)
            for column, value in enumerate(values)
        ]
        table = document.add_table(data=TableData(num_rows=len(rows), num_cols=2, table_cells=cells), parent=picture)
        self.write(document)
        chunks = parser.convert_json_to_chunk(self.source, tokenizer=self.tokenizer(160))
        tables = [chunk for chunk in chunks if table.self_ref in chunk["refs"]]
        self.assertGreater(len(tables), 1)
        self.assertTrue(all(chunk["pages"] == [7] for chunk in tables))
        combined = "\n".join(chunk["text"] for chunk in tables)
        for index in range(1, 17):
            self.assertIn(f"拟合公式第{index:02d}组", combined)

    def test_default_uses_docling_chunker_and_empty_document_returns_empty_list(self) -> None:
        self.document()
        tokenizer = self.tokenizer(160)
        with patch.object(parser, "HybridChunker", side_effect=lambda **options: HybridChunker(tokenizer=tokenizer, **options)) as factory:
            chunks = parser.convert_json_to_chunk(str(self.source))
        self.assertTrue(chunks)
        self.assertNotIn("tokenizer", factory.call_args.kwargs)
        self.write(DoclingDocument(name="空文档"))
        self.assertEqual(parser.convert_json_to_chunk(self.source, tokenizer=tokenizer), [])

    def test_invalid_inputs_fail_before_initializing_chunker(self) -> None:
        wrong = self.root / "input.txt"
        wrong.write_text("正文", encoding="utf-8")
        self.source.write_text('{"broken":', encoding="utf-8")
        with patch.object(parser, "HybridChunker") as factory:
            with self.assertRaises(FileNotFoundError):
                parser.convert_json_to_chunk(self.root / "missing.json")
            with self.assertRaises(ValueError):
                parser.convert_json_to_chunk(wrong)
            with self.assertRaises(ValueError):
                parser.convert_json_to_chunk(self.source)
            factory.assert_not_called()
