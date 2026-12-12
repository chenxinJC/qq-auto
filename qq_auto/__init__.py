"""QQ 每日任务自动化（GitHub Actions 版）。

设计原则：
1. 只走已确认可用的 HTTP 通道，不编造接口；
2. 每个任务必须拿到服务端的成功响应才算完成，绝不无条件 return True；
3. 无法通过 HTTP 完成的任务明确标记为 SKIP（需 QQ App 内操作），不做假动作。
"""

__version__ = "2.0.0"
