"""不启用 MCP 的启动入口。

与 run.py 的区别：
- 不初始化 Skill 服务，不注册 /skill 路由；
- 不依赖 script/mcp/run.py 提供的 MCP 服务；
- 知识库问答（KbGraph）、登录、用户、文件、任务、报告元数据照常提供。

注意：报告生成（GenerateReportTask）依赖 MCP 工具，在无 MCP 模式下调用会失败。

用法：
python run_without_mcp.py --config config/config.oversea.dev.yaml --workers 1
"""

import argparse
import multiprocessing
import os
from pathlib import Path


def positive_int(value: str) -> int:
    value = int(value)
    if value <= 0:
        raise argparse.ArgumentTypeError("workers 必须大于 0")
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="启动 llmchat 服务（不启用 MCP）",
    )
    parser.add_argument(
        "-c",
        "--config",
        default=os.getenv("CONFIG_PATH", "./config/config.oversea.yaml"),
        help="配置文件路径，默认读取 CONFIG_PATH 或 ./config/config.oversea.yaml",
    )
    parser.add_argument(
        "-w",
        "--workers",
        type=positive_int,
        default=1,
        help="Uvicorn Worker 数量，默认 1",
    )
    parser.add_argument(
        "-d",
        "--debug",
        action="store_true",
        default=False,
        help="调试模式：开启代码热重载与 DEBUG 日志",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    os.environ["CONFIG_PATH"] = str(
        Path(args.config).expanduser().resolve()
    )
    os.environ["LLMCHAT_DISABLE_MCP"] = "1"

    import run

    multiprocessing.set_start_method(
        method="spawn",
        force=True,
    )
    run.main(
        workers=args.workers,
        debug=args.debug,
    )
