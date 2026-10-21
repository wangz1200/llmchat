from __future__ import annotations

from pathlib import Path
import base64

from .base import *


class ReadFileReportTemplateTool(Tool):

    name = "file_report_template_read"
    description = "读取文件"
    registered = True

    def run(
            self,
            template_id: Annotated[str, Field(description="报告模板ID")],
    ) -> str:
        ...
