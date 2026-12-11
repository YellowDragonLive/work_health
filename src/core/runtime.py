"""Windows 系统运行原语：单例锁、旧进程抢占清理、无窗口切换、开机自启、空闲与锁屏控制。"""

import ctypes
import logging
import os
import socket
import subprocess
import sys
import time
import winreg
from logging.handlers import RotatingFileHandler
from typing import Optional, Set

from core.config import LOG_FILE, PROJECT_ROOT, SINGLETON_HOST, SINGLETON_PORT, SRC_DIR

AUTOSTART_APP_NAME = "HealthAssistant"
AUTOSTART_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
USER_ENV_KEY_PATH = r"Environment"
WORK_HEALTH_ENV_PYTHONW = r"C:\Users\13410\.conda\envs\work_health\pythonw.exe"


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint),
        ("dwTime", ctypes.c_uint),
    ]


def setup_logging(level: int = logging.INFO) -> None:
    """初始化标准 UTF-8 滚动日志，避免重写全量文件导致的性能损耗。"""
    root = logging.getLogger()
    root.setLevel(level)
    for h in root.handlers[:]:
        root.removeHandler(h)

    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=2 * 1024 * 1024,
        backupCount=2,
        encoding="utf-8",
    )
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    if "--test" in sys.argv or "--debug" in sys.argv:
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)


def hide_console_if_needed() -> None:
    """正式运行时自动切换为 pythonw 无黑窗模式；--test/--foreground 保留当前进程。"""
    if "--test" in sys.argv or "--debug" in sys.argv or "--foreground" in sys.argv:
        return

    if "--nowindow" in sys.argv:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd != 0:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
        return

    current_exe = sys.executable
    if current_exe.lower().endswith("python.exe"):
        pythonw = current_exe[:-10] + "pythonw.exe"
        if os.path.exists(pythonw):
            logging.info("切换至 pythonw 无窗口后台进程...")
            subprocess.Popen(
                [pythonw] + sys.argv + ["--nowindow"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
            )
            sys.exit(0)


def _port_is_bound(port: int = SINGLETON_PORT, host: str = SINGLETON_HOST) -> bool:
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


def _find_old_pids() -> Set[int]:
    pids: Set[int] = set()
    ps_cmd = (
        "Get-CimInstance Win32_Process -Filter \"Name LIKE 'python%'\" | "
        "Where-Object { $_.CommandLine -like '*main.py*' } | "
        "ForEach-Object { $_.ProcessId }"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            creationflags=subprocess.CREATE_NO_WINDOW,
            stderr=subprocess.DEVNULL,
            timeout=15,
        ).decode("utf-8", errors="ignore")
        for token in out.split():
            if token.isdigit():
                pids.add(int(token))
    except (subprocess.SubprocessError, OSError) as exc:
        logging.debug("CIM 扫描旧实例异常: %s", exc)
    return pids


def acquire_singleton_socket() -> Optional[socket.socket]:
    """抢占式获取单例端口锁（若旧实例存活则先清理再绑定）。"""
    my_pid = os.getpid()
    if _port_is_bound():
        old_pids = {p for p in _find_old_pids() if p not in (0, my_pid)}
        for pid in old_pids:
            logging.info("终止旧版后台进程 PID=%d", pid)
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        time.sleep(0.8)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((SINGLETON_HOST, SINGLETON_PORT))
        sock.listen(1)
        return sock
    except OSError as exc:
        logging.error("无法绑定单例端口 %d: %s", SINGLETON_PORT, exc)
        sock.close()
        return None


def is_autostart_enabled() -> bool:
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY_PATH, 0, winreg.KEY_READ)
        try:
            val, _ = winreg.QueryValueEx(key, AUTOSTART_APP_NAME)
            return bool(val)
        except FileNotFoundError:
            return False
        finally:
            winreg.CloseKey(key)
    except OSError as exc:
        logging.error("读取注册表自启动状态失败: %s", exc)
        return False


def set_autostart(enable: bool = True) -> bool:
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY_PATH, 0, winreg.KEY_SET_VALUE)
        try:
            if enable:
                target_exe = WORK_HEALTH_ENV_PYTHONW
                if not os.path.exists(target_exe):
                    exe_path = sys.executable
                    target_exe = exe_path.replace("python.exe", "pythonw.exe")
                    if not os.path.exists(target_exe):
                        target_exe = exe_path
                script_path = os.path.join(SRC_DIR, "main.py")
                cmd = f'"{target_exe}" "{script_path}" --nowindow --autostart'
                winreg.SetValueEx(key, AUTOSTART_APP_NAME, 0, winreg.REG_SZ, cmd)
                logging.info("已开启开机自启: %s", cmd)
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_APP_NAME)
                    logging.info("已关闭开机自启")
                except FileNotFoundError:
                    pass
            return True
        finally:
            winreg.CloseKey(key)
    except OSError as exc:
        logging.error("设置注册表开机自启失败: %s", exc)
        return False


def get_idle_seconds() -> float:
    """获取距离用户最后一次键盘或鼠标输入的秒数。"""
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        # 处理 32位 GetTickCount 溢出回绕掩码
        tick = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        elapsed_ms = (tick - info.dwTime) & 0xFFFFFFFF
        return max(0.0, elapsed_ms / 1000.0)
    return 0.0


def is_workstation_locked() -> bool:
    """判断 Windows 当前是否处于锁屏界面。"""
    try:
        user32 = ctypes.windll.user32
        # OpenInputDesktop 在锁屏桌面(Winlogon)下对普通进程返回 0，比 GetForegroundWindow==0 更准确
        hdesk = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP = 0x0100
        if hdesk == 0:
            return True
        user32.CloseDesktop(hdesk)
        return False
    except Exception:
        return False


def ensure_riding_env_bridge(
    project_root: str = PROJECT_ROOT,
    src_dir: str = SRC_DIR,
) -> bool:
    """幂等注册用户级 WORK_HEALTH_ROOT / WORK_HEALTH_SRC，供现代 /riding 母舰自动挂载总台沙漏与收件箱。"""
    norm_root = os.path.normpath(project_root)
    norm_src = os.path.normpath(src_dir)
    os.environ["WORK_HEALTH_ROOT"] = norm_root
    os.environ["WORK_HEALTH_SRC"] = norm_src
    if sys.platform != "win32":
        return True
    try:
        key = winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, USER_ENV_KEY_PATH, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
        )
        changed = False
        try:
            for env_name, target_val in (("WORK_HEALTH_ROOT", norm_root), ("WORK_HEALTH_SRC", norm_src)):
                try:
                    cur_val, _ = winreg.QueryValueEx(key, env_name)
                except FileNotFoundError:
                    cur_val = ""
                if os.path.normcase(str(cur_val).strip()) != os.path.normcase(target_val):
                    winreg.SetValueEx(key, env_name, 0, winreg.REG_SZ, target_val)
                    changed = True
        finally:
            winreg.CloseKey(key)
        if changed:
            # 带 500ms 超时广播 WM_SETTINGCHANGE，通知新进程立即感知环境变量，防止卡死主线程
            try:
                HWND_BROADCAST = 0xFFFF
                WM_SETTINGCHANGE = 0x001A
                SMTO_ABORTIFHUNG = 0x0002
                ctypes.windll.user32.SendMessageTimeoutW(
                    HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", SMTO_ABORTIFHUNG, 500, None
                )
            except Exception as exc:
                logging.debug("广播 WM_SETTINGCHANGE 失败: %s", exc)
            logging.info("已自动桥接 /riding 用户级环境变量: WORK_HEALTH_ROOT=%s", norm_root)
        return True
    except OSError as exc:
        logging.debug("注册 /riding 环境变量桥接失败: %s", exc)
        return False


def lock_workstation() -> bool:
    """立即调用系统原生锁屏 LockWorkStation，切断夜间屏幕诱惑。"""
    try:
        logging.info("执行系统锁屏 LockWorkStation()")
        res = ctypes.windll.user32.LockWorkStation()
        return bool(res)
    except Exception as exc:
        logging.error("调用 LockWorkStation 失败: %s", exc)
        return False
