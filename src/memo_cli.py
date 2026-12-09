"""Work Health 语音定时备忘命令行工具（供 AI 对话或终端一键增删查语音提醒）。

用法示例：
  python src/memo_cli.py add --title "测晚间血压" --at "2026-12-08 20:30" --speak "现在是晚上八点半，请静坐五分钟测一次晚间血压和心率。"
  python src/memo_cli.py add --title "晨起先测压再吃药" --daily "07:00" --start-date "2026-12-10" --speak "早上七点了，请先测晨起血压，再吃降压药和燕麦早餐。"
  python src/memo_cli.py list
  python src/memo_cli.py done <memo_id>
  python src/memo_cli.py delete <memo_id>
"""

import argparse
import json
import os
import sys

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from core.config import VOICE_MEMOS_FILE
from core.memo_store import VoiceMemoRepository


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Work Health 语音定时备忘 CLI")
    parser.add_argument(
        "--file",
        default=VOICE_MEMOS_FILE,
        help="自定义 voice_memos.json 路径（默认项目根目录）",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add", help="新增一条单次或每日语音定时备忘")
    p_add.add_argument("--title", required=True, help="备忘简短标题")
    grp = p_add.add_mutually_exclusive_group(required=True)
    grp.add_argument("--at", help="单次触发时间，如 '2026-12-08 20:30' 或 '20:30'")
    grp.add_argument("--daily", help="每日重复时间，如 '07:00'")
    p_add.add_argument("--start-date", default="", help="每日重复生效起始日期，如 '2026-12-10'")
    p_add.add_argument("--speak", default="", help="到点中文语音播报文案（留空则自动按标题生成）")
    p_add.add_argument("--no-chime", action="store_true", help="关闭播报前的清脆提示音")

    p_list = sub.add_parser("list", help="查看当前语音备忘清单")
    p_list.add_argument("--all", action="store_true", help="包含已完成/已过期的历史记录")
    p_list.add_argument("--json", action="store_true", help="以 JSON 格式输出")

    p_done = sub.add_parser("done", help="标记备忘已完成")
    p_done.add_argument("memo_id", help="备忘 ID")

    p_snooze = sub.add_parser("snooze", help="将备忘推迟 N 分钟再响")
    p_snooze.add_argument("memo_id", help="备忘 ID")
    p_snooze.add_argument("--minutes", type=int, default=10, help="推迟分钟数（默认 10）")

    p_del = sub.add_parser("delete", help="删除一条备忘")
    p_del.add_argument("memo_id", help="备忘 ID")

    return parser


def main(argv=None) -> int:
    _ensure_utf8_stdio()
    args = build_parser().parse_args(argv)
    repo = VoiceMemoRepository(filepath=args.file)

    if args.cmd == "add":
        repeat = "daily" if args.daily else "once"
        trigger_at = args.daily if args.daily else args.at
        try:
            entry = repo.add_memo(
                title=args.title,
                trigger_at=trigger_at,
                speak_text=args.speak,
                repeat=repeat,
                start_date=args.start_date,
                chime=not args.no_chime,
            )
        except ValueError as exc:
            print(f"参数错误: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "list":
        items = repo.list_memos(include_archived=args.all)
        if args.json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return 0
        if not items:
            print("（暂无活跃语音定时备忘）")
            return 0
        for m in items:
            tag = f"每天 {m['trigger_at']}" if m.get("repeat") == "daily" else f"单次 {m['trigger_at']}"
            if m.get("start_date"):
                tag += f" (自 {m['start_date']} 起)"
            snooze = f" [推迟至 {m['snooze_until']}]" if m.get("snooze_until") else ""
            state = "暂停" if not m.get("enabled", True) else m.get("status", "pending")
            print(f"- [{m['id']}] ({tag} | {state}{snooze}) {m['title']} -> 播报: {m['speak_text']}")
        return 0

    if args.cmd == "done":
        res = repo.mark_done(args.memo_id)
        if res is None:
            print(f"未找到备忘: {args.memo_id}", file=sys.stderr)
            return 1
        print(f"已标记完成: {res['id']} ({res['title']})")
        return 0

    if args.cmd == "snooze":
        clamped = max(1, min(240, int(args.minutes)))
        res = repo.snooze_memo(args.memo_id, minutes=clamped)
        if res is None:
            print(f"无法推迟备忘（不存在或已归档）: {args.memo_id}", file=sys.stderr)
            return 1
        print(f"已推迟 {clamped} 分钟至 {res['snooze_until']}: {res['title']}")
        return 0

    if args.cmd == "delete":
        ok = repo.delete_memo(args.memo_id)
        if not ok:
            print(f"未找到备忘: {args.memo_id}", file=sys.stderr)
            return 1
        print(f"已删除备忘: {args.memo_id}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
