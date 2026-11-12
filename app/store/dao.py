from __future__ import annotations

import sqlalchemy as sa

from app.state import State


class TableSchema:

    TABLE_NAME = ""
    TABLE_COMMENT = ""

    def __init__(
            self,
            state: State,
    ) -> None:
        self.state = state

    @classmethod
    def columns(cls):
        raise NotImplementedError

    def get_table(
            self,
            name: str = "",
    ) -> sa.Table:
        table_name = name or self.TABLE_NAME
        table = self.state.dao.table.get(table_name)
        if table is None:
            raise ValueError(f"{table_name} 表未注册")
        return table

    def create_table(
            self,
            name: str = "",
            comment: str = "",
            checkfirst: bool = True,
    ) -> None:
        self.state.dao.table.create(
            name=name or self.TABLE_NAME,
            columns=self.columns(),
            comment=comment or self.TABLE_COMMENT,
            checkfirst=checkfirst,
        )


class ConfigTable(TableSchema):

    TABLE_NAME = "sys_config"
    TABLE_COMMENT = "系统配置"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, comment="配置ID"),
            sa.Column("name", sa.VARCHAR(128), nullable=False, default="", comment="配置名称"),
            sa.Column("type", sa.VARCHAR(128), nullable=False, default="", comment="配置类型，包括server.port db.dao.postgres db.vector.milvus db.graph.neo4j db.cache.redis等等"),
            sa.Column("data", sa.JSON, nullable=False, default={}, comment="配置信息"),
            sa.Column("remark", sa.TEXT, nullable=False, default="", comment="备注"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.BIGINT, nullable=False, default=0, comment="创建时间戳"),
            sa.PrimaryKeyConstraint("id"),
        )


class DeptTable(TableSchema):

    TABLE_NAME = "dept"
    TABLE_COMMENT = "机构信息表"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, comment="机构ID"),
            sa.Column("pid", sa.BIGINT, nullable=False, default="", comment="上级机构ID"),
            sa.Column("name", sa.VARCHAR(128), nullable=False, default="", comment="机构名称"),
            sa.Column("type", sa.VARCHAR(128), nullable=False, default="", comment="机构类型"),
            sa.Column("remark", sa.TEXT, nullable=False, default="", comment="备注"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.BIGINT, nullable=False, default=0, comment="创建时间戳"),
            sa.PrimaryKeyConstraint("id"),
        )


class UserTable(TableSchema):

    TABLE_NAME = "user"
    TABLE_COMMENT = "用户信息表"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, comment="用户ID"),
            sa.Column("user", sa.VARCHAR(128), nullable=False, default="", comment="用户名"),
            sa.Column("name", sa.VARCHAR(128), nullable=False, default="", comment="用户显示名"),
            sa.Column("type", sa.VARCHAR(128), nullable=False, default="", comment="用户类型"),
            sa.Column("extra", sa.JSON, nullable=False, default={}, comment="扩展信息"),
            sa.Column("remark", sa.TEXT, nullable=False, default="", comment="备注"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.BIGINT, nullable=False, default=0, comment="创建时间戳"),
            sa.PrimaryKeyConstraint("id"),
        )


class PasswordTable(TableSchema):

    TABLE_NAME = "password"
    TABLE_COMMENT = "用户密码表"

    @classmethod
    def columns(cls):
        return (
            sa.Column("user_id", sa.BIGINT, nullable=False, default=0, comment="用户ID"),
            sa.Column("password", sa.VARCHAR(512), nullable=False, default="", comment="密码"),
            sa.UniqueConstraint("user_id"),
        )


class MenuTable(TableSchema):

    TABLE_NAME = "menu"
    TABLE_COMMENT = "菜单"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, default=0, comment="菜单ID"),
            sa.Column("pid", sa.BIGINT, nullable=False, default=0, comment="上级ID"),
            sa.Column("name", sa.VARCHAR(512), nullable=False, default="", comment="菜单名称"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.BIGINT, nullable=False, default=0, comment="创建时间戳"),
            sa.PrimaryKeyConstraint("id"),
        )


class PriTable(TableSchema):

    TABLE_NAME = "pri"
    TABLE_COMMENT = "权限描述表"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, default=0, comment="权限ID"),
            sa.Column("type", sa.VARCHAR(128), nullable=False, default="", comment="权限类型，如：dept、menu、kb、db等"),
            sa.Column("key", sa.VARCHAR(128), nullable=False, default="", comment="权限主键"),
            sa.Column("value", sa.JSON, nullable=False, default="", comment="权限内容"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.BIGINT, nullable=False, default=0, comment="创建时间戳"),
            sa.PrimaryKeyConstraint("id"),
        )


class ChatSessionTable(TableSchema):

    TABLE_NAME = "chat_session"
    TABLE_COMMENT = "会话信息表"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, comment="会话ID"),
            sa.Column("name", sa.VARCHAR(128), nullable=False, default=0, comment="对话名称"),
            sa.Column("remark", sa.VARCHAR(512), nullable=False, default="", comment="备注"),
            sa.Column("summary", sa.TEXT, nullable=False, default="", comment="当前会话最新的对话汇总"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.BIGINT, nullable=False, default=0, comment="创建时间戳"),
            sa.PrimaryKeyConstraint("id"),
        )


class ChatLogTable(TableSchema):

    TABLE_NAME = "chat_log"
    TABLE_COMMENT = "对话记录表"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.VARCHAR(512), nullable=False, default=0, comment="对话ID", ),
            sa.Column("session_id", sa.BIGINT, nullable=False, default=0, comment="会话ID", ),
            sa.Column("type", sa.VARCHAR(512), nullable=False, default="", comment="类型", ),
            sa.Column("prompt", sa.TEXT, nullable=False, default="", comment="提示词", ),
            sa.Column("role", sa.VARCHAR(512), nullable=False, default="", comment="角色", ),
            sa.Column("content", sa.TEXT, nullable=False, default="", comment="内容", ),
            sa.Column("extra", sa.JSON, nullable=False, default="", comment="附加", ),
            sa.Column("score", sa.INT, nullable=False, default=0, comment="评分", ),
            sa.Column("order", sa.BIGINT, nullable=False, default=0, comment="排序", ),
            sa.Column("remark", sa.TEXT, nullable=False, default="", comment="备注", ),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID", ),
            sa.Column("created_at", sa.INT, nullable=False, default=0, comment="创建时间", ),
            sa.PrimaryKeyConstraint("id"),
        )


class FileTable(TableSchema):

    TABLE_NAME = "file"
    TABLE_COMMENT = "文件信息"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, default=0, comment="文件ID", ),
            sa.Column("name", sa.VARCHAR(512), nullable=False, default="", comment="文件名称", ),
            sa.Column("ext", sa.VARCHAR(16), nullable=False, default="", comment="文件扩展名", ),
            sa.Column("type", sa.VARCHAR(512), nullable=False, default="", comment="类别：知识库（kb）、对话（chat）", ),
            sa.Column("md5", sa.VARCHAR(512), nullable=False, default="", comment="文件md5", ),
            sa.Column("url", sa.TEXT, nullable=False, default="", comment="路径：本地、网络", ),
            sa.Column("extra", sa.JSON, nullable=False, default="", comment="文件信息，以json存储", ),
            sa.Column("wiki", sa.TEXT, nullable=False, default="", comment="文件Wiki，描述文档的主题、时间、地点、人物、事务、关键词", ),
            sa.Column("remark", sa.TEXT, nullable=False, default="", comment="备注", ),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID", ),
            sa.Column("created_at", sa.BIGINT, nullable=False, default=0, comment="创建时间戳", ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("md5"),
        )


class FileChunkTable(TableSchema):

    TABLE_NAME = "file_chunk"
    TABLE_COMMENT = "文件块"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, comment="Chunk ID"),
            sa.Column("pid", sa.BIGINT, nullable=False, default=0, comment="Chunk PID"),
            sa.Column("type", sa.VARCHAR(128), nullable=False, default="", comment="Chunk类型，file.text、file.image"),
            sa.Column("file_id", sa.BIGINT, nullable=False, default=0, comment="文件ID"),
            sa.Column("keyword", sa.TEXT, nullable=False, default="", comment="关键字，图像名称"),
            sa.Column("text", sa.TEXT, nullable=False, default="", comment="片段内容，图像url"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者"),
            sa.Column("created_at", sa.BIGINT, nullable=False, default=0, comment="创建时间"),
            sa.PrimaryKeyConstraint("id"),
        )


class TaskTable(TableSchema):

    TABLE_NAME = "task"
    TABLE_COMMENT = "任务表"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, default=0, comment="任务ID"),
            sa.Column("name", sa.VARCHAR(512), nullable=False, default="", comment="任务名称"),
            sa.Column("type", sa.VARCHAR(512), nullable=False, default="", comment="任务类型"),
            sa.Column("status", sa.VARCHAR(512), nullable=False, default="", comment="任务状态"),
            sa.Column("data", sa.JSON, nullable=False, default=lambda: {}, comment="任务数据"),
            sa.Column("remark", sa.TEXT, nullable=False, default="", comment="任务备注"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.INT, nullable=False, default=0, comment="创建时间"),
            sa.PrimaryKeyConstraint("id"),
        )


class TaskLogTable(TableSchema):

    TABLE_NAME = "task_log"
    TABLE_COMMENT = "任务日志表"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, default=0, comment="任务日志ID"),
            sa.Column("task_id", sa.BIGINT, nullable=False, default=0, comment="任务ID"),
            sa.Column("status", sa.VARCHAR(512), nullable=False, default="", comment="任务状态"),
            sa.Column("remark", sa.TEXT, nullable=False, default="", comment="日志内容"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.INT, nullable=False, default=0, comment="创建时间"),
            sa.PrimaryKeyConstraint("id"),
        )


class ReportTable(TableSchema):

    TABLE_NAME = "report"
    TABLE_COMMENT = "报告生成记录"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, default=0, comment="报告ID"),
            sa.Column("name", sa.VARCHAR(512), nullable=False, default="", comment="报告名称"),
            sa.Column("type", sa.VARCHAR(128), nullable=False, default="", comment="报告类型：single（单井）、group（井组）、block（区块）"),
            sa.Column("status", sa.VARCHAR(128), nullable=False, default="draft", comment="报告状态：draft（草稿）、finished（已完成）"),
            sa.Column("template_id", sa.BIGINT, nullable=False, default=0, comment="报告模板ID"),
            sa.Column("task_id", sa.BIGINT, nullable=False, default=0, comment="生成报告的任务ID"),
            sa.Column("content", sa.TEXT, nullable=False, default="", comment="报告正文，Markdown 草稿"),
            sa.Column("path", sa.VARCHAR(1024), nullable=False, default="", comment="报告 Word 文档路径，相对项目根目录"),
            sa.Column("extra", sa.JSON, nullable=False, default=dict, comment="报告元数据，包含分析对象、分析时段、数据来源等"),
            sa.Column("remark", sa.TEXT, nullable=False, default="", comment="备注"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.INT, nullable=False, default=0, comment="创建时间"),
            sa.PrimaryKeyConstraint("id"),
        )


class ReportTemplateTable(TableSchema):

    TABLE_NAME = "report_template"
    TABLE_COMMENT = "报告生成模板"

    @classmethod
    def columns(cls):
        return (
            sa.Column("id", sa.BIGINT, nullable=False, default=0, comment="报告模板ID"),
            sa.Column("name", sa.VARCHAR(512), nullable=False, default="", comment="报告模板名称"),
            sa.Column("type", sa.VARCHAR(128), nullable=False, default="", comment="报告类型：single（单井）、group（井组）、block（区块）"),
            sa.Column("ext", sa.VARCHAR(16), nullable=False, default="", comment="模板文件扩展名"),
            sa.Column("path", sa.VARCHAR(1024), nullable=False, default="", comment="模板文件路径，相对项目根目录"),
            sa.Column("content", sa.TEXT, nullable=False, default="", comment="报告模板正文，Markdown"),
            sa.Column("remark", sa.TEXT, nullable=False, default="", comment="备注"),
            sa.Column("created_by", sa.BIGINT, nullable=False, default=0, comment="创建者ID"),
            sa.Column("created_at", sa.INT, nullable=False, default=0, comment="创建时间"),
            sa.PrimaryKeyConstraint("id"),
        )
