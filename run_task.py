from app.task.core.launcher import main


if __name__ == "__main__":
    raise SystemExit(main())


"""
在项目根目录使用 GX 开发配置启动文件同步任务
    python run_task.py -c config/config.yaml --concurrency 1

调试时开启 DEBUG 日志
    python run_task.py -c config/config.yaml --concurrency 1 --log-level DEBUG
"""