"""跨项目守夜人 / Agent 待确认工单账本与全局电源栅栏协调器 (Single Control Plane)。

核心职责：
1. 单一真源账本（agent_jobs.json，独立于 habit_data.json）：
   - 任意项目 Agent 开工前登记为 running（或干完活直接投递为 pending_review）；
   - 完工产出实物对比图后交卷更新为 pending_review，附带 artifact_path 与诚实摘要；
   - 主人在 Work Health 收件箱审完实物一键点击「已确认销账」归档为 resolved。
2. 多窗口电源栅栏（Job Barrier）：
   - 只要全机器仍有任意 1 条活跃 running 工单，Work Health 绝不自动睡眠/关机；
   - 当最后一个 running 工单交卷（running 归零），且本批全部未消费工单均显式授权休息
     （无任一条要求 none，且无超时崩溃僵尸单）时，原子消费 power_handled=True 并下发统一电源收尾。
3. 僵尸工单自愈：
   - 若 running 工单超过 cutoff_at + 20 分钟仍未交卷，自动转态为 stale_timeout 归入收件箱标红提醒，
     同时抑制自动关机以保留排查现场。
"""

import json
import logging
import os
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from core.config import AGENT_JOBS_FILE
from core.file_lock import atomic_write_json, cross_process_lock

VALID_POWER_POLICIES = ("none", "sleep", "hibernate", "shutdown")
STALE_GRACE_MINUTES = 20


def _default_jobs_root() -> Dict[str, Any]:
    return {"schema_version": 1, "jobs": []}


def _parse_iso(ts_str: Optional[str]) -> Optional[datetime]:
    if not ts_str or not isinstance(ts_str, str):
        return None
    try:
        return datetime.fromisoformat(ts_str.strip())
    except ValueError:
        return None


def _compute_next_cutoff(cutoff_hhmm: str, now: datetime) -> str:
    """将 'HH:MM'（如 '09:15'）转为距离 now 最近的未来（或当天）ISO 截止时间戳。"""
    try:
        parts = cutoff_hhmm.strip().split(":")
        h, m = int(parts[0]), int(parts[1])
        cand = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if cand <= now:
            cand = cand + timedelta(days=1)
        return cand.isoformat(timespec="seconds")
    except (ValueError, IndexError, AttributeError):
        return (now + timedelta(hours=12)).isoformat(timespec="seconds")


class AgentJobRepository:
    """跨进程安全的 Agent 工单与待人类确认收件箱仓储。"""

    def __init__(self, filepath: str = AGENT_JOBS_FILE):
        self.filepath = filepath

    def _read_unlocked(self) -> Dict[str, Any]:
        if not os.path.exists(self.filepath):
            return _default_jobs_root()
        try:
            with open(self.filepath, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("jobs"), list):
                return data
        except (OSError, json.JSONDecodeError):
            logging.error("加载 agent_jobs.json 失败，回退空账本: %s", self.filepath, exc_info=True)
        return _default_jobs_root()

    def _sweep_stale_running_unlocked(self, root: Dict[str, Any], now: datetime) -> bool:
        """将超过 cutoff_at + 20m 仍未交卷的僵尸 running 工单自动转为 stale_timeout（保留现场不关机）。"""
        changed = False
        grace = timedelta(minutes=STALE_GRACE_MINUTES)
        for job in root.get("jobs", []):
            if not isinstance(job, dict) or job.get("status") != "running":
                continue
            cutoff_dt = _parse_iso(job.get("cutoff_at"))
            if cutoff_dt is not None and now > (cutoff_dt + grace):
                job["status"] = "stale_timeout"
                job["outcome"] = "timeout"
                job["finished_at"] = now.isoformat(timespec="seconds")
                # 异常超时工单不触发自动关机：置 power_policy="none" 且 power_handled=False，
                # 确保无论哪个入口率先 sweep，在同批 running 归零时仍能被 consume_ready_power_action 捕获并阻断同批关机
                job["power_policy"] = "none"
                job["power_handled"] = False
                if not job.get("summary"):
                    job["summary"] = (
                        f"已超过截止时刻 ({job.get('cutoff_at')}) {STALE_GRACE_MINUTES} 分钟未收到交卷，"
                        "已自动移入待确认收件箱并保留现场供主人核查。"
                    )
                changed = True
        return changed

    def _prune_old_history_unlocked(self, root: Dict[str, Any], max_archive: int = 80) -> None:
        """保留所有活跃/待确认工单，仅将过旧的已归档（resolved/canceled）记录裁剪在上限内防文件膨胀。"""
        jobs = root.get("jobs", [])
        if len(jobs) <= max_archive + 20:
            return
        active = [j for j in jobs if isinstance(j, dict) and j.get("status") not in ("resolved", "canceled")]
        archived = [j for j in jobs if isinstance(j, dict) and j.get("status") in ("resolved", "canceled")]
        root["jobs"] = archived[-max_archive:] + active

    def register_job(
        self,
        project: str,
        title: str,
        power_policy: str = "none",
        cutoff_hhmm: str = "09:15",
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """守夜人封单发车时登记一条 running 工单，返回完整工单字典（含唯一 id）。"""
        now_dt = now or datetime.now()
        policy = power_policy if power_policy in VALID_POWER_POLICIES else "none"
        job_id = f"job_{now_dt.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        entry: Dict[str, Any] = {
            "id": job_id,
            "project": (project or "未命名项目").strip(),
            "title": (title or "无人值守任务").strip(),
            "status": "running",
            "power_policy": policy,
            "power_handled": False,
            "registered_at": now_dt.isoformat(timespec="seconds"),
            "cutoff_at": _compute_next_cutoff(cutoff_hhmm, now_dt),
            "finished_at": None,
            "resolved_at": None,
            "artifact_path": "",
            "summary": "",
            "outcome": "running",
        }
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            self._sweep_stale_running_unlocked(root, now_dt)
            root["jobs"].append(entry)
            self._prune_old_history_unlocked(root)
            atomic_write_json(self.filepath, root)
        return entry

    def submit_pending_review(
        self,
        project: str,
        title: str,
        artifact_path: str = "",
        summary: str = "",
        outcome: str = "pass",
        power_policy: str = "none",
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """任意普通对话中的 Agent 干完活直接投递一条待人类确认工单（无需事先 register）。"""
        now_dt = now or datetime.now()
        policy = power_policy if power_policy in VALID_POWER_POLICIES else "none"
        job_id = f"rev_{now_dt.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        entry: Dict[str, Any] = {
            "id": job_id,
            "project": (project or "未命名项目").strip(),
            "title": (title or "待人类确认成果").strip(),
            "status": "pending_review",
            "power_policy": policy,
            "power_handled": (policy == "none"),
            "registered_at": now_dt.isoformat(timespec="seconds"),
            "cutoff_at": None,
            "finished_at": now_dt.isoformat(timespec="seconds"),
            "resolved_at": None,
            "artifact_path": (artifact_path or "").strip(),
            "summary": (summary or "").strip(),
            "outcome": outcome if outcome in ("pass", "partial", "blocked") else "pass",
        }
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            self._sweep_stale_running_unlocked(root, now_dt)
            root["jobs"].append(entry)
            self._prune_old_history_unlocked(root)
            atomic_write_json(self.filepath, root)
        return entry

    def finish_job(
        self,
        job_id: str,
        artifact_path: str = "",
        summary: str = "",
        outcome: str = "pass",
        now: Optional[datetime] = None,
    ) -> Optional[Dict[str, Any]]:
        """守夜人干完活交卷打卡：running -> pending_review（携带实物对比图/审核包路径）。"""
        now_dt = now or datetime.now()
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            self._sweep_stale_running_unlocked(root, now_dt)
            target = None
            for job in root["jobs"]:
                if isinstance(job, dict) and job.get("id") == job_id:
                    target = job
                    break
            if target is None:
                return None
            cur_status = target.get("status")
            # 终态守卫：绝不允许滞后 Agent 复活已被主人手动取消或已销账的工单
            if cur_status not in ("running", "stale_timeout"):
                return dict(target)
            was_stale = cur_status == "stale_timeout"
            target["status"] = "pending_review"
            target["finished_at"] = now_dt.isoformat(timespec="seconds")
            target["artifact_path"] = (artifact_path or "").strip()
            target["summary"] = (summary or "").strip()
            target["outcome"] = outcome if outcome in ("pass", "partial", "blocked") else "pass"
            # 若遇严重阻塞或曾超时，降级策略为 none 且保留 power_handled=False 阻断同批自动关机
            if target["outcome"] == "blocked" or was_stale:
                target["power_policy"] = "none"
                target["power_handled"] = False
            atomic_write_json(self.filepath, root)
            return dict(target)

    def park_job(self, job_id: str, reason: str = "", now: Optional[datetime] = None) -> bool:
        """将待确认工单暂存搁置（parked）：不计入 pending、彻底退出每 35m 巡检提醒，且永不被历史裁剪误删。

        电源栅栏安全不变量：若待暂存工单本身携带未消费的阻断语义（stale_timeout / blocked / power_policy=="none"），
        则在同一把锁内同步将同批未消费的已完结兄弟单置为 power_handled=True，防止抽走阻断毒丸后意外触发兄弟单休眠。
        """
        now_dt = now or datetime.now()
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            self._sweep_stale_running_unlocked(root, now_dt)
            jobs = root.get("jobs", [])
            target = None
            for job in jobs:
                if isinstance(job, dict) and job.get("id") == job_id:
                    target = job
                    break
            if target is None or target.get("status") not in ("pending_review", "stale_timeout", "parked"):
                return False

            is_blocker = (
                not target.get("power_handled", False)
                and (
                    target.get("status") == "stale_timeout"
                    or target.get("outcome") == "blocked"
                    or target.get("power_policy", "none") == "none"
                )
            )
            target["status"] = "parked"
            target["parked_at"] = now_dt.isoformat(timespec="seconds")
            target["park_reason"] = (reason or "暂存搁置").strip()
            target["power_handled"] = True

            if is_blocker:
                for sibling in jobs:
                    if (
                        isinstance(sibling, dict)
                        and sibling is not target
                        and not sibling.get("power_handled", False)
                        and sibling.get("status") in ("pending_review", "resolved", "stale_timeout")
                    ):
                        sibling["power_handled"] = True

            atomic_write_json(self.filepath, root)
            return True

    def unpark_job(self, job_id: str, now: Optional[datetime] = None) -> bool:
        """将暂存搁置工单移回待审核队列（pending_review），绝不重新触发旧电源策略。"""
        _ = now
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            for job in root["jobs"]:
                if isinstance(job, dict) and job.get("id") == job_id:
                    if job.get("status") != "parked":
                        return False
                    job["status"] = "pending_review"
                    job["parked_at"] = None
                    job["park_reason"] = ""
                    job["power_handled"] = True
                    atomic_write_json(self.filepath, root)
                    return True
            return False

    def resolve_job(self, job_id: str, now: Optional[datetime] = None) -> bool:
        """主人审完实物拍板后一键销账归档（resolved）。"""
        now_dt = now or datetime.now()
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            for job in root["jobs"]:
                if isinstance(job, dict) and job.get("id") == job_id:
                    job["status"] = "resolved"
                    job["resolved_at"] = now_dt.isoformat(timespec="seconds")
                    job["power_handled"] = True
                    atomic_write_json(self.filepath, root)
                    return True
            return False

    def cancel_job(self, job_id: str, now: Optional[datetime] = None) -> bool:
        """手动中止/取消某个误登记或不再执行的 running 工单（同时阻止其触发关机）。"""
        now_dt = now or datetime.now()
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            for job in root["jobs"]:
                if isinstance(job, dict) and job.get("id") == job_id:
                    job["status"] = "canceled"
                    job["finished_at"] = now_dt.isoformat(timespec="seconds")
                    job["power_policy"] = "none"
                    job["power_handled"] = True
                    atomic_write_json(self.filepath, root)
                    return True
            return False

    def list_jobs(self, now: Optional[datetime] = None) -> Dict[str, List[Dict[str, Any]]]:
        """按状态分组返回所有活跃/待确认/近期已销账工单。"""
        now_dt = now or datetime.now()
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            if self._sweep_stale_running_unlocked(root, now_dt):
                atomic_write_json(self.filepath, root)
            jobs = [dict(j) for j in root.get("jobs", []) if isinstance(j, dict)]

        running = [j for j in jobs if j.get("status") == "running"]
        pending = [j for j in jobs if j.get("status") in ("pending_review", "stale_timeout")]
        parked = [j for j in jobs if j.get("status") == "parked"]
        resolved = [j for j in jobs if j.get("status") in ("resolved", "canceled")][-15:]
        pending.reverse()
        parked.reverse()
        resolved.reverse()
        return {"running": running, "pending": pending, "parked": parked, "resolved": resolved}

    def get_counts(self, now: Optional[datetime] = None) -> Dict[str, int]:
        grouped = self.list_jobs(now=now)
        return {
            "running": len(grouped["running"]),
            "pending": len(grouped["pending"]),
            "parked": len(grouped["parked"]),
        }

    def consume_ready_power_action(self, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
        """全局多窗口栅栏判定：是否所有守夜人均已交卷且全员授权休息？

        安全不变量：
        1. 只要仍有任意 1 条 running 工单（未超僵尸宽限期），立刻返回 None（严禁关机！）；
        2. 只要本批刚交卷的未消费工单中存在任意一条要求 power_policy == "none"（含 blocked/timeout 自动降级为 none），
           一律保守不关机，但仍将 power_handled 原子置 True 避免反复扫描；
        3. 若本批全部显式授权休息，原子置 power_handled=True 落盘（杜绝唤醒后再次循环休眠），
           并按保守优先原则（sleep > hibernate > shutdown）返回统一电源指令。
        """
        now_dt = now or datetime.now()
        with cross_process_lock(self.filepath):
            root = self._read_unlocked()
            swept = self._sweep_stale_running_unlocked(root, now_dt)
            jobs = [j for j in root.get("jobs", []) if isinstance(j, dict)]

            # 1. 栅栏未齐平：还有兄弟窗口正在跑 -> 绝不关机
            if any(j.get("status") == "running" for j in jobs):
                if swept:
                    atomic_write_json(self.filepath, root)
                return None

            # 2. 收集本批所有已完结（含正常交卷、已销账及超时僵尸单）但尚未消费电源标志的工单
            unhandled = [
                j
                for j in jobs
                if (not j.get("power_handled", False))
                and j.get("status") in ("pending_review", "resolved", "stale_timeout")
            ]
            if not unhandled:
                if swept:
                    atomic_write_json(self.filepath, root)
                return None

            policies = [str(j.get("power_policy", "none")) for j in unhandled]
            has_stale = any(j.get("status") == "stale_timeout" for j in unhandled)
            # 原子消费全部 power_handled，防止唤醒后或用户取消后重复触发
            for j in unhandled:
                j["power_handled"] = True
            atomic_write_json(self.filepath, root)

            if has_stale or any(p not in ("sleep", "hibernate", "shutdown") for p in policies):
                return None

            # 保守优先：只要有任一任务只授权 sleep，统一走 sleep；全部授权 shutdown 才走温和软关机
            if "sleep" in policies:
                effective = "sleep"
            elif "hibernate" in policies:
                effective = "hibernate"
            else:
                effective = "shutdown"

            return {
                "mode": effective,
                "jobs": [
                    {
                        "id": j.get("id", ""),
                        "project": j.get("project", ""),
                        "title": j.get("title", ""),
                    }
                    for j in unhandled
                ],
            }


job_repo = AgentJobRepository()
