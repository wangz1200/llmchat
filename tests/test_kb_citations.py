from __future__ import annotations

import unittest
from unittest.mock import Mock, call

from app.agent.qa.kb import KbAgent
from app.state import State


class KbCitationTest(unittest.TestCase):

    def setUp(self) -> None:
        self.agent = KbAgent(state=State())
        self.first = [
            {"file_id": 11, "file_name": "计划手册", "id": 8, "text": "由主管提交"},
            {"file_id": 11, "file_name": "计划手册", "id": 7, "text": "计划详情"},
        ]
        self.second = [
            {"file_id": 22, "file_name": "审批手册", "id": 7, "text": "经理审批"},
        ]

    def test_every_rewrite_receives_all_previous_answers(self) -> None:
        self.agent._search = Mock(side_effect=[self.first, self.second, self.first])
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"谁提交？"},{"question":"之后谁审批？"},{"question":"两人分别做什么？"}]}',
            '{"question":"计划由谁提交？","keywords":"计划 提交人"}',
            '{"answer":"主管提交","sources":[1,1]}',
            '{"question":"主管提交的计划由谁审批？","keywords":"主管提交的计划 审批人"}',
            '{"answer":"经理审批","sources":[1]}',
            '{"question":"主管和经理在计划流程中分别负责什么？","keywords":"主管 经理 计划职责"}',
            '{"answer":"主管负责提交计划","sources":[2]}',
            "主管提交计划，再由经理审批。",
        ])
        result = self.agent.chat(question="计划流转时两人分别做什么？", model="test")
        calls = self.agent._invoke.call_args_list
        self.assertEqual(
            [
                call.kwargs["prompt"]
                for call in calls
            ],
            [
                self.agent.ANALYSE_PROMPT,
                self.agent.REWRITE_PROMPT,
                self.agent.REVIEW_PROMPT,
                self.agent.REWRITE_PROMPT,
                self.agent.REVIEW_PROMPT,
                self.agent.REWRITE_PROMPT,
                self.agent.REVIEW_PROMPT,
                self.agent.ANSWER_PROMPT,
            ],
        )
        self.assertEqual(
            self.agent._search.call_args_list,
            [
                call("计划由谁提交？", "计划 提交人"),
                call("主管提交的计划由谁审批？", "主管提交的计划 审批人"),
                call("主管和经理在计划流程中分别负责什么？", "主管 经理 计划职责"),
            ],
        )
        for position, count in ((1, 0), (3, 1), (5, 2), (7, 3)):
            payload = calls[position].kwargs["content"]
            self.assertEqual(
                [
                    item["answer"]
                    for item in payload["history"]
                ],
                ["主管提交", "经理审批", "主管负责提交计划"][:count],
            )
            self.assertNotIn("sources", payload)
        self.assertEqual(
            calls[4].kwargs["content"]["sources"],
            [{"id": 1, "file": "审批手册", "text": "经理审批"}],
        )
        self.assertEqual(result["answer"], "主管提交计划，再由经理审批。（来源为计划手册、审批手册）")
        self.assertEqual(
            result["plan"][0]["references"],
            [{"file_id": 11, "file_name": "计划手册", "chunk_id": 8}],
        )
        self.assertEqual(result["plan"][1]["references"][0]["file_id"], 22)

    def test_invalid_citations_cannot_cross_steps_or_trigger_retries(self) -> None:
        self.agent._search = Mock(side_effect=[self.first, self.second])
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"谁提交？"},{"question":"谁审批？"}]}',
            '{"question":"计划由谁提交？","keywords":"计划 提交人"}',
            '{"answer":"主管提交","sources":[1]}',
            '{"question":"谁审批主管提交的计划？","keywords":"计划 审批人"}',
            '{"answer":"错误答案","sources":[1,2]}',
            "主管提交，审批人未能核实。",
        ])
        result = self.agent.chat(question="谁提交和审批？", model="test")
        self.assertEqual(self.agent._invoke.call_count, 6)
        self.assertEqual(result["plan"][0]["status"], "completed")
        self.assertEqual(result["plan"][1]["status"], "insufficient")
        self.assertEqual(result["plan"][1]["references"], [])
        summary = self.agent._invoke.call_args.kwargs["content"]
        self.assertNotIn("错误答案", str(summary))
        self.assertNotIn("审批手册", result["answer"])

    def test_empty_retrieval_does_not_block_the_next_question(self) -> None:
        self.agent._search = Mock(side_effect=[[], [], [], self.second])
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"何时提交？"},{"question":"谁审批？"}]}',
            '{"question":"计划提交的时间要求？","keywords":"计划 提交期限"}',
            '{"question":"计划最迟何时提报？","keywords":"计划 提报 截止时间"}',
            '{"question":"计划申报的截止日期是哪天？","keywords":"计划 申报 截止日期"}',
            '{"question":"计划由谁审批？","keywords":"计划 审批人"}',
            '{"answer":"经理审批","sources":[1]}',
            "提交时间未查到，由经理审批。",
        ])
        result = self.agent.chat(question="何时提交，谁审批？", model="test")
        calls = self.agent._invoke.call_args_list
        queries = result["plan"][0]["queries"]
        self.assertEqual(queries, ["计划 提交期限", "计划 提报 截止时间", "计划 申报 截止日期"])
        self.assertEqual(
            calls[2].kwargs["content"]["previous_attempt"],
            {"question": "计划提交的时间要求？", "keywords": "计划 提交期限"},
        )
        self.assertEqual(
            calls[3].kwargs["content"]["previous_attempt"],
            {"question": "计划最迟何时提报？", "keywords": "计划 提报 截止时间"},
        )
        history = calls[4].kwargs["content"]["history"]
        self.assertEqual(history[0]["status"], "insufficient")
        self.assertEqual(history[0]["question"], "计划申报的截止日期是哪天？")
        self.assertEqual(result["plan"][1]["answer"], "经理审批")
        self.assertEqual(self.agent._search.call_count, 4)

    def test_second_retry_can_recover_after_empty_search_and_empty_rerank(self) -> None:
        self.agent.rag._search = Mock(side_effect=[[], self.first, self.first])
        self.agent.rag._rerank = Mock(side_effect=[[], [{"index": 0, "score": 0.95}]])
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"计划谁交？"}]}',
            '{"question":"谁提交计划？","keywords":"计划 提交人"}',
            '{"question":"谁负责提报计划？","keywords":"计划 提报职责"}',
            '{"question":"计划申报由谁负责？","keywords":"计划 申报 负责人"}',
            '{"answer":"主管提交","sources":[1]}',
        ])
        result = self.agent.chat(question="计划谁交？", model="test")
        step = result["plan"][0]
        self.assertEqual(step["queries"], ["计划 提交人", "计划 提报职责", "计划 申报 负责人"])
        self.assertEqual(step["resolved_question"], "计划申报由谁负责？")
        self.assertEqual(self.agent.rag._rerank.call_args.kwargs["query"], step["resolved_question"])
        self.assertEqual(step["status"], "completed")

    def test_second_retry_skips_a_repeat_of_the_first_pair(self) -> None:
        self.agent._search = Mock(return_value=[])
        first = '{"question":"谁提交计划？","keywords":"计划 提交人"}'
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"计划谁交？"}]}',
            first,
            '{"question":"谁负责提报计划？","keywords":"计划 提报职责"}',
            first,
        ])
        result = self.agent.chat(question="计划谁交？", model="test")
        self.assertEqual(self.agent._search.call_count, 2)
        self.assertEqual(result["plan"][0]["queries"], ["计划 提交人", "计划 提报职责"])
        self.assertEqual(result["plan"][0]["resolved_question"], "谁负责提报计划？")

    def test_search_preserves_question_project_and_thresholds(self) -> None:
        agent = KbAgent(state=State(), chunk_score=0.75, rerank_score=0.85)
        agent.rag._search = Mock(return_value=self.first)
        agent.rag._rerank = Mock(return_value=[
            {"index": 1, "score": 0.99},
            {"index": 0, "score": 0.9},
        ])
        agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"谁提交？","project":"计划"}]}',
            '{"question":"计划的提交职责属于谁？","keywords":"提报责任人"}',
            '{"answer":"主管提交","sources":[2]}',
        ])
        result = agent.chat(question="计划由谁提交？", model="test")
        agent.rag._search.assert_called_once_with(text="计划 提报责任人", score=0.75)
        agent.rag._rerank.assert_called_once_with(
            query="计划的提交职责属于谁？",
            texts=["由主管提交", "计划详情"],
            score=0.85,
        )
        self.assertEqual(result["plan"][0]["queries"], ["计划 提报责任人"])
        _, rewrite, review = agent._invoke.call_args_list
        self.assertEqual(rewrite.kwargs["prompt"], agent.REWRITE_PROMPT)
        self.assertEqual(review.kwargs["content"]["question"], "计划的提交职责属于谁？")
        self.assertEqual(review.kwargs["content"]["sources"][0]["text"], "计划详情")
        self.assertEqual(result["plan"][0]["references"][0]["chunk_id"], 8)

    def test_empty_rerank_rewrites_both_inputs(self) -> None:
        self.agent.rag._search = Mock(return_value=self.first)
        self.agent.rag._rerank = Mock(side_effect=[[], [{"index": 0, "score": 0.9}]])
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"谁提交？"}]}',
            '{"question":"计划的提交人是谁？","keywords":"计划提报人"}',
            '{"question":"谁负责提报计划？","keywords":"计划提报 流程职责"}',
            '{"answer":"主管提交","sources":[1]}',
        ])
        result = self.agent.chat(question="谁提交？", model="test")
        self.assertEqual(result["plan"][0]["queries"], ["计划提报人", "计划提报 流程职责"])
        self.assertEqual(
            self.agent.rag._search.call_args_list,
            [
                call(text="计划提报人", score=0.7),
                call(text="计划提报 流程职责", score=0.7),
            ],
        )
        self.assertEqual(
            [
                (request.kwargs["query"], request.kwargs["score"])
                for request in self.agent.rag._rerank.call_args_list
            ],
            [("计划的提交人是谁？", 0.8), ("谁负责提报计划？", 0.8)],
        )
        self.assertEqual(self.agent._invoke.call_args.kwargs["content"]["question"], "谁负责提报计划？")

    def test_exploration_uses_prior_answers_and_skips_repeated_pair(self) -> None:
        self.agent._search = Mock(side_effect=[self.first, []])
        rewrite = '{"question":"主管提交的计划谁审批？","keywords":"计划 审批人"}'
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"谁提交？"},{"question":"谁审批？"}]}',
            '{"question":"计划由谁提交？","keywords":"计划 提交人"}',
            '{"answer":"主管提交","sources":[1]}',
            rewrite,
            rewrite,
            "主管提交，审批人未查到。",
        ])
        result = self.agent.chat(question="谁提交，谁审批？", model="test")
        explore = self.agent._invoke.call_args_list[4].kwargs["content"]
        self.assertEqual(explore["history"][0]["answer"], "主管提交")
        self.assertEqual(explore["previous_attempt"]["keywords"], "计划 审批人")
        self.assertEqual(result["plan"][1]["queries"], ["计划 审批人"])
        self.assertEqual(self.agent._search.call_count, 2)

    def test_single_question_searches_keywords_and_reviews_complete_question(self) -> None:
        self.agent._search = Mock(return_value=self.first)
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"谁提交？","project":"计划"}]}',
            '{"question":"11月的计划应当由谁提交？","keywords":"计划 提交人"}',
            '{"answer":"主管提交","sources":[1]}',
        ])
        result = self.agent.chat(question="计划11月谁交？", model="test")
        self.assertEqual(result["plan"][0]["queries"], ["计划 提交人"])
        self.assertEqual(self.agent._invoke.call_count, 3)
        review = self.agent._invoke.call_args.kwargs["content"]
        self.assertEqual(len(review["sources"]), 2)
        self.assertEqual(review["original_question"], "计划11月谁交？")
        self.assertEqual(review["question"], "11月的计划应当由谁提交？")
        self.assertEqual(result["plan"][0]["resolved_question"], review["question"])
        self.assertEqual(result["answer"], "主管提交（来源为计划手册）")

    def test_empty_retrieval_uses_new_keywords_and_question(self) -> None:
        self.agent.rag._search = Mock(side_effect=[[], self.first])
        self.agent.rag._rerank = Mock(return_value=[{"index": 0, "score": 0.95}])
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"计划谁交？"}]}',
            '{"question":"计划谁交？","keywords":"计划 提交人"}',
            '{"question":"谁有权提交计划？","keywords":"计划提报职责"}',
            '{"answer":"主管提交","sources":[1]}',
        ])
        result = self.agent.chat(question="计划谁交？", model="test")
        self.assertEqual(result["plan"][0]["queries"], ["计划 提交人", "计划提报职责"])
        self.agent.rag._rerank.assert_called_once_with(
            query="谁有权提交计划？",
            texts=["由主管提交", "计划详情"],
            score=0.8,
        )

    def test_same_parent_id_in_different_files(self) -> None:
        self.agent._search = Mock(return_value=self.first + self.second)
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"谁来办？"}]}',
            '{"question":"计划的提交和审批分别由谁负责？","keywords":"计划 提交 审批 责任人"}',
            '{"answer":"主管提交，经理审批","sources":[1,3]}',
        ])
        result = self.agent.chat(question="谁来办？", model="test")
        content = self.agent._invoke.call_args.kwargs["content"]
        self.assertEqual(
            [
                item["text"]
                for item in content["sources"]
            ],
            ["由主管提交", "计划详情", "经理审批"],
        )
        self.assertEqual(
            [
                item["file_id"]
                for item in result["plan"][0]["references"]
            ],
            [11, 22],
        )

    def test_equivalent_queries_are_only_searched_once(self) -> None:
        self.agent._search = Mock(return_value=self.first)
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"谁来办？"}]}',
            '{"question":"计划谁提交？","keywords":"计划 谁提交"}',
            '{"answer":"主管提交","sources":[1]}',
        ])
        self.agent.chat(question="谁来办？", model="test")
        self.agent._search.assert_called_once_with("计划谁提交？", "计划 谁提交")

    def test_project_match_applies_to_ranked_chunks(self) -> None:
        self.agent._search = Mock(return_value=self.first + self.second)
        self.agent._invoke = Mock(side_effect=[
            '{"plan":[{"question":"计划谁交？","project":"计划"}]}',
            '{"question":"计划提交的负责人是谁？","keywords":"计划 提交人"}',
            '{"answer":"主管提交","sources":[1]}',
        ])
        self.agent.chat(question="计划谁交？", model="test")
        content = self.agent._invoke.call_args.kwargs["content"]
        self.assertEqual(
            {
                item["file"]
                for item in content["sources"]
            },
            {"计划手册"},
        )

    def test_invalid_source_types_are_never_exposed(self) -> None:
        self.agent._search = Mock(return_value=self.first)
        for numbers in ([], [1, True], [1, 1.0], [0], [99], ["1"], [{}], None):
            self.agent._invoke_json = Mock(side_effect=[
                {"plan": [{"question": "谁提交？"}]},
                {"question": "计划由谁提交？", "keywords": "计划 提交人"},
                {"answer": "未核实的回答", "sources": numbers},
            ])
            result = self.agent.chat(question="谁提交？", model="test")
            self.assertEqual(self.agent._invoke_json.call_count, 3)
            self.assertNotIn("未核实的回答", result["answer"])
            self.assertEqual(result["plan"][0]["references"], [])
