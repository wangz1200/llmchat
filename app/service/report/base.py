from __future__ import annotations

import sqlalchemy as sa

from app import shared
from app.state import State
from app.store import ReportTable, ReportTemplateTable


class QueryReportFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            report_id: str | int | list[str | int] | None = None,
            report_name: str = "",
            type_: str | list[str] | None = None,
            status: str | list[str] | None = None,
            user_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        t_report = self.state.dao.table.get(ReportTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_report.c.id.label("report_id"),
            t_report.c.name.label("report_name"),
            t_report.c.type.label("report_type"),
            t_report.c.status.label("report_status"),
            t_report.c.template_id.label("template_id"),
            t_report.c.task_id.label("task_id"),
            t_report.c.content.label("content"),
            t_report.c.path.label("report_path"),
            t_report.c.extra.label("extra"),
            t_report.c.remark.label("report_remark"),
            t_report.c.created_by.label("user_id"),
            t_report.c.created_at.label("datetime"),
        )
        conditions = []
        if report_id:
            v_ = shared.util.list_(report_id)
            conditions.append(t_report.c.id.in_(v_))
        if report_name:
            conditions.append(t_report.c.name.like(f"%{report_name.strip()}%"))
        if type_:
            v_ = shared.util.list_(type_)
            conditions.append(t_report.c.type.in_(v_))
        if status:
            v_ = shared.util.list_(status)
            conditions.append(t_report.c.status.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_report.c.created_by.in_(v_))
        if not conditions:
            raise Exception("查询参数不能为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            rows = tx_.execute(stmt)
        return self.state.dao.list_(
            rows=rows,
        )


class QueryReportListFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            report_id: str | int | list[str | int] | None = None,
            report_name: str = "",
            type_: str | list[str] | None = None,
            status: str | list[str] | None = None,
            user_id: str | int | list[str | int] | None = None,
            page_no: int = 1,
            page_size: int = 30,
            tx: sa.Connection | None = None,
    ) -> tuple[int, list[dict]]:
        page_no = page_no or 1
        page_size = page_size or 30
        t_report = self.state.dao.table.get(ReportTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_report.c.id.label("report_id"),
            t_report.c.name.label("report_name"),
            t_report.c.type.label("report_type"),
            t_report.c.status.label("report_status"),
            t_report.c.template_id.label("template_id"),
            t_report.c.task_id.label("task_id"),
            t_report.c.path.label("report_path"),
            t_report.c.remark.label("report_remark"),
            t_report.c.extra.label("extra"),
            t_report.c.created_by.label("user_id"),
            t_report.c.created_at.label("datetime"),
        )
        conditions = []
        if report_id:
            v_ = shared.util.list_(report_id)
            conditions.append(t_report.c.id.in_(v_))
        if report_name:
            conditions.append(t_report.c.name.like(f"%{report_name.strip()}%"))
        if type_:
            v_ = shared.util.list_(type_)
            conditions.append(t_report.c.type.in_(v_))
        if status:
            v_ = shared.util.list_(status)
            conditions.append(t_report.c.status.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_report.c.created_by.in_(v_))
        stmt = stmt.where(*conditions)
        total_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_report.c.created_at.desc(),
            t_report.c.id.desc(),
        ).offset(
            page_size * (page_no - 1),
        ).limit(
            page_size,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            total = tx_.execute(total_stmt).scalar() or 0
            rows = tx_.execute(stmt)
        list_ = self.state.dao.list_(
            rows=rows,
        )
        return total, list_


class AddReportToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        items = shared.util.list_(data)
        if not items:
            raise ValueError("报告数据不能为空")
        t_report = self.state.dao.table.get(
            name=ReportTable.TABLE_NAME,
        )
        columns = set(t_report.c.keys())
        created_at = shared.util.date.now()
        values = []
        for item in items:
            item = dict(item)
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in columns
            }
            value["id"] = value.get("id") or item.get("report_id") or shared.sid.new()
            value["created_at"] = value.get("created_at") or created_at
            values.append(value)
        stmt = self.state.dao.insert(
            t_report,
            update=update,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for index in range(0, len(values), 500):
                tx_.execute(
                    stmt.values(values[index:index + 500]),
                )
        return values


class UpdateReportToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            tx: sa.Connection | None = None,
    ) -> None:
        data = shared.util.list_(data)
        if not data:
            raise ValueError("报告数据不能为空")
        t_report = self.state.dao.table.get(
            name=ReportTable.TABLE_NAME,
        )
        fields = set(t_report.c.keys()) - {
            "id",
            "created_by",
            "created_at",
        }
        updates = []
        for item in data:
            id_ = item.get("id") or item.get("report_id")
            if not id_:
                raise ValueError("report_id 不能为空")
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in fields
            }
            if not value:
                raise ValueError("报告更新字段不能为空")
            updates.append({
                "id": id_,
                "value": value,
            })
        stmt = self.state.dao.update(t_report)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for v_ in updates:
                tx_.execute(
                    stmt.where(
                        t_report.c.id == v_["id"],
                    ).values(
                        **v_["value"],
                    )
                )


class DeleteReportFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            report_id: str | int | list[str | int] | None = None,
            user_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> None:
        t_report = self.state.dao.table.get(
            name=ReportTable.TABLE_NAME,
        )
        stmt = self.state.dao.delete(
            t_report,
        )
        conditions = []
        if report_id:
            v_ = shared.util.list_(report_id)
            conditions.append(t_report.c.id.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_report.c.created_by.in_(v_))
        if not conditions:
            raise ValueError("report_id 和 user_id 不能同时为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            tx_.execute(stmt)


class QueryReportTemplateFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            template_id: str | int | list[str | int] | None = None,
            template_name: str = "",
            type_: str | list[str] | None = None,
            user_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        t_template = self.state.dao.table.get(ReportTemplateTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_template.c.id.label("template_id"),
            t_template.c.name.label("template_name"),
            t_template.c.type.label("template_type"),
            t_template.c.ext.label("template_ext"),
            t_template.c.path.label("template_path"),
            t_template.c.content.label("content"),
            t_template.c.remark.label("template_remark"),
            t_template.c.created_by.label("user_id"),
            t_template.c.created_at.label("datetime"),
        )
        conditions = []
        if template_id:
            v_ = shared.util.list_(template_id)
            conditions.append(t_template.c.id.in_(v_))
        if template_name:
            conditions.append(
                t_template.c.name.like(f"%{template_name.strip()}%")
            )
        if type_:
            v_ = shared.util.list_(type_)
            conditions.append(t_template.c.type.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_template.c.created_by.in_(v_))
        if not conditions:
            raise Exception("查询参数不能为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            rows = tx_.execute(stmt)
        return self.state.dao.list_(
            rows=rows,
        )


class QueryReportTemplateListFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            template_id: str | int | list[str | int] | None = None,
            template_name: str = "",
            type_: str | list[str] | None = None,
            user_id: str | int | list[str | int] | None = None,
            page_no: int = 1,
            page_size: int = 30,
            tx: sa.Connection | None = None,
    ) -> tuple[int, list[dict]]:
        page_no = page_no or 1
        page_size = page_size or 30
        t_template = self.state.dao.table.get(ReportTemplateTable.TABLE_NAME)
        stmt = self.state.dao.select(
            t_template.c.id.label("template_id"),
            t_template.c.name.label("template_name"),
            t_template.c.type.label("template_type"),
            t_template.c.ext.label("template_ext"),
            t_template.c.path.label("template_path"),
            t_template.c.remark.label("template_remark"),
            t_template.c.created_by.label("user_id"),
            t_template.c.created_at.label("datetime"),
        )
        conditions = []
        if template_id:
            v_ = shared.util.list_(template_id)
            conditions.append(t_template.c.id.in_(v_))
        if template_name:
            conditions.append(
                t_template.c.name.like(f"%{template_name.strip()}%")
            )
        if type_:
            v_ = shared.util.list_(type_)
            conditions.append(t_template.c.type.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_template.c.created_by.in_(v_))
        stmt = stmt.where(*conditions)
        total_stmt = self.state.dao.select(
            sa.func.count(),
        ).select_from(
            stmt.subquery(),
        )
        stmt = stmt.order_by(
            t_template.c.created_at.desc(),
            t_template.c.id.desc(),
        ).offset(
            page_size * (page_no - 1),
        ).limit(
            page_size,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            total = tx_.execute(total_stmt).scalar() or 0
            rows = tx_.execute(stmt)
        list_ = self.state.dao.list_(
            rows=rows,
        )
        return total, list_


class AddReportTemplateToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            update: bool | None = None,
            tx: sa.Connection | None = None,
    ) -> list[dict]:
        items = shared.util.list_(data)
        if not items:
            raise ValueError("报告模板数据不能为空")
        t_template = self.state.dao.table.get(
            name=ReportTemplateTable.TABLE_NAME,
        )
        columns = set(t_template.c.keys())
        created_at = shared.util.date.now()
        values = []
        for item in items:
            item = dict(item)
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in columns
            }
            value["id"] = (
                value.get("id")
                or item.get("template_id")
                or shared.sid.new()
            )
            value["created_at"] = value.get("created_at") or created_at
            values.append(value)
        stmt = self.state.dao.insert(
            t_template,
            update=update,
        )
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for index in range(0, len(values), 500):
                tx_.execute(
                    stmt.values(values[index:index + 500]),
                )
        return values


class UpdateReportTemplateToDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            data: dict | list[dict],
            tx: sa.Connection | None = None,
    ) -> None:
        data = shared.util.list_(data)
        if not data:
            raise ValueError("报告模板数据不能为空")
        t_template = self.state.dao.table.get(
            name=ReportTemplateTable.TABLE_NAME,
        )
        fields = set(t_template.c.keys()) - {
            "id",
            "created_by",
            "created_at",
        }
        updates = []
        for item in data:
            id_ = item.get("id") or item.get("template_id")
            if not id_:
                raise ValueError("template_id 不能为空")
            value = {
                key: field_value
                for key, field_value in item.items()
                if key in fields
            }
            if not value:
                raise ValueError("报告模板更新字段不能为空")
            updates.append({
                "id": id_,
                "value": value,
            })
        stmt = self.state.dao.update(t_template)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            for v_ in updates:
                tx_.execute(
                    stmt.where(
                        t_template.c.id == v_["id"],
                    ).values(
                        **v_["value"],
                    )
                )


class DeleteReportTemplateFromDao:

    def __init__(
            self,
            state: State,
    ):
        self.state = state

    def __call__(
            self,
            template_id: str | int | list[str | int] | None = None,
            user_id: str | int | list[str | int] | None = None,
            tx: sa.Connection | None = None,
    ) -> None:
        t_template = self.state.dao.table.get(
            name=ReportTemplateTable.TABLE_NAME,
        )
        stmt = self.state.dao.delete(
            t_template,
        )
        conditions = []
        if template_id:
            v_ = shared.util.list_(template_id)
            conditions.append(t_template.c.id.in_(v_))
        if user_id:
            v_ = shared.util.list_(user_id)
            conditions.append(t_template.c.created_by.in_(v_))
        if not conditions:
            raise ValueError("template_id 和 user_id 不能同时为空")
        stmt = stmt.where(*conditions)
        with self.state.dao.begin(
            tx=tx,
        ) as tx_:
            tx_.execute(stmt)


class ReportStore:

    def __init__(
            self,
            state: State,
    ):
        self.state = state
        self.query_report_from_dao = QueryReportFromDao(
            state=self.state,
        )
        self.query_report_list_from_dao = QueryReportListFromDao(
            state=self.state,
        )
        self.add_report_to_dao = AddReportToDao(
            state=self.state,
        )
        self.update_report_to_dao = UpdateReportToDao(
            state=self.state,
        )
        self.delete_report_from_dao = DeleteReportFromDao(
            state=self.state,
        )
        self.query_report_template_from_dao = QueryReportTemplateFromDao(
            state=self.state,
        )
        self.query_report_template_list_from_dao = QueryReportTemplateListFromDao(
            state=self.state,
        )
        self.add_report_template_to_dao = AddReportTemplateToDao(
            state=self.state,
        )
        self.update_report_template_to_dao = UpdateReportTemplateToDao(
            state=self.state,
        )
        self.delete_report_template_from_dao = DeleteReportTemplateFromDao(
            state=self.state,
        )
