"""Work Health 极速静默保活入口（供 Antigravity 全局 Lifecycle Hook 调用）。

职责：
1. 接收 Hook stdin JSON（SessionStart / PreInvocation），通过尝试绑定单例锁端口
   127.0.0.1:45678（不发起 TCP connect，绝不污染 listen backlog）毫秒级判断 Work Health 存活。
2. 若未运行（且距上次拉起超过 10 秒防并发抖动），以 CREATE_NO_WINDOW | DETACHED_PROCESS
   静默无窗拉起 pythonw.exe src/main.py --autostart --nowindow，不打扰当前聊天窗口。
3. 正常在跑或成功拉起均输出空 JSON {}（零 Token 上下文污染）；仅在环境缺失或拉起失败时
   注入 systemMessage 通知主智能体向用户汇报。
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, Optional

SINGLETON_HOST = "127.0.0.1"
SINGLETON_PORT = 45678
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN_SCRIPT = os.path.join(PROJECT_ROOT, "src", "main.py")
PYTHONW_EXE = r"C:\Users\13410\.conda\envs\work_health\pythonw.exe"
LAUNCH_STAMP_FILE = os.path.join(tempfile.gettempdir(), "work_health_hook_launch.ts")
LAUNCH_COOLDOWN_SEC = 10.0


def is_work_health_running(host: str = SINGLETON_HOST, port: int = SINGLETON_PORT) -> bool:
    """尝试 bind 单例端口：被占用即确认存活，零网络握手、不消耗 backlog。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
        return False
    except OSError:
        return True
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _recently_launched(stamp_path: Optional[str] = None, cooldown: float = LAUNCH_COOLDOWN_SEC) -> bool:
    target = stamp_path or LAUNCH_STAMP_FILE
    try:
        if not os.path.exists(target):
            return False
        raw = open(target, "r", encoding="utf-8").read().strip()
        ts = float(raw)
        return (time.time() - ts) < cooldown
    except (OSError, ValueError):
        return False


def _record_launch_stamp(stamp_path: Optional[str] = None) -> None:
    target = stamp_path or LAUNCH_STAMP_FILE
    try:
        with open(target, "w", encoding="utf-8") as f:
            f.write(f"{time.time():.3f}")
    except OSError:
        pass


def launch_work_health_silent(
    pythonw_exe: str = PYTHONW_EXE,
    main_script: str = MAIN_SCRIPT,
    cwd: str = PROJECT_ROOT,
) -> tuple[bool, str]:
    """静默分离拉起 Work Health 后台守护进程。"""
    if not os.path.exists(pythonw_exe):
        return False, f"未找到 pythonw 解释器: {pythonw_exe}"
    if not os.path.exists(main_script):
        return False, f"未找到入口脚本: {main_script}"

    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS

    try:
        subprocess.Popen(
            [pythonw_exe, main_script, "--autostart", "--nowindow"],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
        return True, "launched"
    except OSError as exc:
        return False, str(exc)


def handle_hook_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """处理 Antigravity Hook JSON 负载并返回符合契约的输出字典。"""
    _ = payload  # 无论第几轮对话均实时校验单例端口，确保中途退出也能秒级自愈
    if is_work_health_running():
        return {}

    if _recently_launched():
        return {}

    _record_launch_stamp()
    ok, msg = launch_work_health_silent()
    if ok:
        return {}

    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": f"[Work Health 保活异常] 检测到 work_health 未运行且自动拉起失败：{msg}。请提醒用户检查。",
                }
            }
        ]
    }


def main() -> None:
    payload: Dict[str, Any] = {}
    try:
        raw = sys.stdin.read()
        if raw and raw.strip():
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                payload = parsed
    except Exception:
        payload = {}

    result = handle_hook_payload(payload)
    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
