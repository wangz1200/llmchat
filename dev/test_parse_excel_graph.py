from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import openpyxl

from parse_excel_graph import ParseExcelGraph


class FakeModel:
    def extract_structured(self, messages, **kwargs):
        payload = json.loads(messages[1]["content"])
        sheets = []
        for sheet in payload:
            region = sheet["regions"][0]
            start = region["min_row"]
            sample = region["sample"]
            header_index = next(
                (index for index, item in enumerate(sample)
                 if any(str(value).strip() == "项目" for value in item["values"])),
                0,
            )
            header = sample[header_index]
            numeric_policy = (
                "review" if any(item.startswith("B") for item in region["merged_ranges"])
                else "per_row"
            )
            fields = [
                {"column": column + 1, "key": f"c{column + 1}",
                 "header": str(value), "meaning": str(value),
                 "type": "decimal" if value == "金额" else "text",
                 "unit": "元" if value == "金额" else "",
                 "sum_policy": numeric_policy if value == "金额" else "none"}
                for column, value in enumerate(header["values"])
                if value is not None
            ]
            end = region["max_row"]
            sheets.append({"name": sheet["name"], "tables": [{
                "name": "明细", "range": f"A{start}:B{end}",
                "kind": "detail", "header_rows": [header["row"]],
                "data_start": header["row"] + 1, "confidence": 0.95,
                "fields": fields, "row_types": [], "reason": "样例测试",
            }]})
        return {"sheets": sheets}


class ParseExcelGraphTest(unittest.IsolatedAsyncioTestCase):
    async def test_graph_builds_generic_records_and_preserves_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sample.xlsx"
            output = root / "parsed.json"
            book = openpyxl.Workbook()
            sheet = book.active
            sheet.title = "流水"
            sheet.append(["说明行"])
            sheet.append(["项目", "金额"])
            sheet.append(["办公用品", 125.5])
            sheet.append(["差旅费", 300])
            book.save(source)

            graph = ParseExcelGraph(
                state=SimpleNamespace(lm={"fake": FakeModel()}),
            )
            final = None
            async for mode, event in graph.run(str(source), "fake", str(output)):
                if mode == "updates" and "save" in event:
                    final = event["save"]

            saved = json.loads(output.read_text(encoding="utf-8"))
            table = saved["tables"][0]
            self.assertEqual(saved["format"], "excel_rows_v1")
            self.assertEqual(table["status"], "parsed")
            self.assertEqual(table["record_count"], 2)
            self.assertEqual(table["records"][0]["fields"]["c1"]["raw"], "办公用品")
            self.assertEqual(table["records"][1]["fields"]["c2"]["value"], "300")
            self.assertEqual(table["records"][0]["source"]["row"], 3)
            self.assertIsNotNone(final)

    async def test_all_merged_cells_are_filled_and_numeric_sum_policy_is_tracked(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "merged.xlsx"
            book = openpyxl.Workbook()
            sheet = book.active
            sheet.append(["项目", "金额"])
            sheet.append(["设备组", 100])
            sheet.append([None, None])
            sheet.append(["设备甲", None])
            sheet.append(["设备乙", None])
            sheet.merge_cells("A2:A5")
            sheet.merge_cells("B2:B5")
            book.save(source)

            graph = ParseExcelGraph(
                state=SimpleNamespace(lm={"fake": FakeModel()}),
            )
            final = None
            async for mode, event in graph.run(str(source), "fake"):
                if mode == "updates" and "save" in event:
                    final = event["save"]

            table = final["results"][0]
            rows = table["records"]
            self.assertEqual(len(rows), 4)
            first_value = rows[0]["fields"]["c1"]
            last_value = rows[-1]["fields"]["c1"]
            self.assertEqual(first_value["raw"], "设备组")
            self.assertEqual(last_value["raw"], "设备组")
            self.assertEqual(last_value["merge_range"], "A2:A5")
            self.assertEqual(rows[0]["fields"]["c2"]["sum_policy"], "review")
            self.assertEqual(rows[1]["fields"]["c2"]["raw"], 100)

    async def test_formula_without_cached_value_is_sent_to_review(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "formula.xlsx"
            book = openpyxl.Workbook()
            sheet = book.active
            sheet.append(["项目", "金额"])
            sheet.append(["设备", "=100+20"])
            book.save(source)

            graph = ParseExcelGraph(
                state=SimpleNamespace(lm={"fake": FakeModel()}),
            )
            final = None
            async for mode, event in graph.run(str(source), "fake"):
                if mode == "updates" and "save" in event:
                    final = event["save"]

            table = final["results"][0]
            self.assertEqual(table["status"], "needs_review")
            self.assertIn("缓存结果", " ".join(table["issues"]))
            self.assertEqual(table["formula_cells"][0]["formula"], "=100+20")

    def test_merge_fill_and_type_conversion(self):
        rows = [["group", "amount"], ["A", "12.50"], [None, None]]
        expanded, metadata = ParseExcelGraph._fill_merges(rows, ["A2:A3", "B2:B3"])
        self.assertEqual(expanded[2][0], "A")
        self.assertEqual(metadata["A3"]["anchor_cell"], "A2")
        self.assertEqual(ParseExcelGraph._typed_value("1,250.50", "decimal"), "1250.50")


if __name__ == "__main__":
    unittest.main()
