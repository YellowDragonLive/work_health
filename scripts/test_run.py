#!/usr/bin/env python3
"""测试 report.py 执行"""
import sys
import os
import codecs

sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, errors='replace')

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

def test_direct_run():
    """直接运行 report.py"""
    print("=== 测试: 直接运行 report.py ===")
    import subprocess
    import time

    script_path = os.path.join(SCRIPT_DIR, "report.py")

    print(f"脚本路径: {script_path}")
    print(f"脚本存在: {os.path.exists(script_path)}")

    # 直接运行脚本
    print("\n执行 report.py...")
    result = subprocess.run(
        [sys.executable, script_path],
        capture_output=True,
        text=True,
        encoding='utf-8',
        cwd=SCRIPT_DIR
    )

    print(f"返回码: {result.returncode}")
    print(f"stdout: {result.stdout}")
    if result.stderr:
        print(f"stderr: {result.stderr}")

    # 检查输出文件
    output_file = os.path.join(SCRIPT_DIR, "..", "assets", "health_report.png")
    print(f"\n输出文件: {output_file}")
    print(f"存在: {os.path.exists(output_file)}")
    if os.path.exists(output_file):
        print(f"大小: {os.path.getsize(output_file)} bytes")

    return result.returncode == 0

def test_detached_run():
    """测试 DETACHED_PROCESS 运行方式"""
    print("\n=== 测试: DETACHED_PROCESS 运行 ===")
    import subprocess
    import time

    script_path = os.path.join(SCRIPT_DIR, "report.py")

    print("使用 DETACHED_PROCESS 启动...")
    proc = subprocess.Popen(
        [sys.executable, script_path],
        creationflags=subprocess.DETACHED_PROCESS
    )
    print(f"进程已启动, PID: {proc.pid}")

    # 等待一会儿
    time.sleep(2)

    # 检查文件
    output_file = os.path.join(SCRIPT_DIR, "..", "assets", "health_report.png")
    print(f"输出文件存在: {os.path.exists(output_file)}")

    return True

if __name__ == '__main__':
    print("=" * 60)
    test_direct_run()
    print("=" * 60)
    test_detached_run()
    print("=" * 60)
