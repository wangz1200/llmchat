"""用登记表问题批量测试 dev/KbGraph，并保存逐题运行结果。

用法：
    python dev/test_kb_graph_questions.py \
        --config config/config.gx.dev.yaml \
        --model qwen3_5-122b-a10b-ali \
        --xlsx "doc/共享东分/享问提问问题登记表_1023.xlsx"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.state import Config, State
from kb_graph import KbGraph


def read_questions(path: str) -> list[dict[str, Any]]:
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheet = workbook.active
    questions = []
    for row in sheet.iter_rows(min_row=3, values_only=True):
        question = str(row[2] or "").strip()
        if not question:
            continue
        questions.append({
            "number": row[0],
            "category": str(row[1] or "").strip(),
            "question": question,
            "expected_accurate": str(row[3] or "").strip(),
            "expected_reason": str(row[5] or "").strip(),
            "department": str(row[6] or "").strip(),
        })
    workbook.close()
    return questions


async def test_question(
        graph: KbGraph,
        question: dict[str, Any],
        model: str,
        vector: str,
        score: float,
        thinking: bool,
) -> dict[str, Any]:
    result = {
        **question,
        "model": model,
        "vector": vector,
        "score": score,
        "route": "",
        "search_rounds": 0,
        "attempted_queries": [],
        "references": [],
        "answer": "",
        "elapsed_seconds": 0,
        "error": "",
    }
    started = time.monotonic()
    try:
        async for event in graph.stream(
                query=question["question"],
                model=model,
                vector=vector,
                wiki_score=score,
                thinking=thinking,
                history=[],
        ):
            if event.get("type") == "content":
                if not event.get("thinking"):
                    result["answer"] += str(event.get("content") or "")
                continue
            node = str(event.get("node") or "")
            values = event.get("values") or {}
            if node == "route":
                result["route"] = values.get("route", "")
                result["data_operation"] = values.get("data_operation", "")
            elif node == "pages":
                result["search_rounds"] += 1
                query = str(values.get("query") or "")
                if query:
                    result["attempted_queries"].append(query)
                result["references"].extend(values.get("references") or [])
            elif node == "review_pages":
                result.setdefault("reviews", []).append({
                    "evidence_found": values.get("evidence_found"),
                    "continue_search": values.get("continue_search"),
                    "reason": values.get("search_feedback", ""),
                })
        result["answer"] = result["answer"].strip()
    except Exception as ex:  # Capture per-question failures and continue the batch.
        result["error"] = f"{type(ex).__name__}: {ex}"
    result["elapsed_seconds"] = round(time.monotonic() - started, 2)
    return result


async def run(args: argparse.Namespace) -> None:
    config = Config.load_from_yaml(args.config)
    state = State()
    state.init_from_config(config)
    graph = KbGraph(state=state)
    vector = args.vector or graph.resolve_vector()
    questions = read_questions(args.xlsx)
    if args.limit:
        questions = questions[:args.limit]
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("", encoding="utf-8")
    summary = {"total": len(questions), "ok": 0, "failed": 0, "by_route": {}}

    for index, question in enumerate(questions, start=1):
        result = await test_question(
            graph=graph,
            question=question,
            model=args.model,
            vector=vector,
            score=args.score,
            thinking=args.thinking,
        )
        with output.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(result, ensure_ascii=False) + "\n")
        route = str(result.get("route") or "unknown")
        summary["by_route"][route] = summary["by_route"].get(route, 0) + 1
        if result["error"]:
            summary["failed"] += 1
            status = "FAILED"
        else:
            summary["ok"] += 1
            status = "OK"
        short_answer = result["answer"].replace("\n", " ")[:180]
        print(
            f"[{index}/{len(questions)}] {status} #{question['number']} "
            f"route={route} rounds={result['search_rounds']} "
            f"refs={len(result['references'])} elapsed={result['elapsed_seconds']}s"
        )
        print(f"  Q: {question['question']}")
        print(f"  A: {short_answer}")
        if result["error"]:
            print(f"  ERROR: {result['error']}")
    print("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    print(f"RESULTS {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description="用登记表问题测试 dev KbGraph")
    parser.add_argument("--config", default="config/config.gx.dev.yaml")
    parser.add_argument("--xlsx", default="doc/共享东分/享问提问问题登记表_1023.xlsx")
    parser.add_argument("--model", default="qwen3_5-122b-a10b-ali")
    parser.add_argument("--vector", default="")
    parser.add_argument("--score", type=float, default=0.3)
    parser.add_argument("--thinking", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="只测试前 N 题；默认全部")
    parser.add_argument("--out", default="tmp/gx_kb_graph_questions_1023.jsonl")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
