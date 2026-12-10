"""离席检测、系统休眠断层（Modern Standby / S3）与抗鼠标微抖复工状态机。

从 `HealthScheduler` 抽离的纯时间/状态组件，职责单一、零外部 I/O、独立可单测：
1. `check_suspend(...)`: 识别系统睡眠/现代待机唤醒瞬间的墙钟或单调钟跳变（过滤 NTP 校时误判）；
2. `check_away_or_return(...)`: 处理锁屏或长离席累计，并在桌面出现 1~2s 鼠标光头微抖时
   要求连续真实操作（`idle_sec < 3.0` 累计满 6s）才确认复工；观察期内只冻结久坐扣减
   （`skip_work_tick=True`），绝不阻断晨起/午休/22:00 睡前与 03:00 防早醒拦截。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class AwayOutcome:
    """离席/挂起检测单步结论。"""

    reset_reason: Optional[str] = None
    away_sec: float = 0.0
    should_return: bool = False
    skip_work_tick: bool = False


class AwayAndSuspendTracker:
    """封装墙钟断层、离席累加与 6 秒抗鼠标微抖复工确认状态。"""

    def __init__(self) -> None:
        self._last_wall_dt: Optional[datetime] = None
        self.away_accumulated_sec: float = 0.0
        self._away_carry_sec: float = 0.0
        self._in_away_segment: bool = False
        self._active_return_sec: float = 0.0
        self.away_reset_logged: bool = False

    def clear(self) -> None:
        """清空离席/抗微抖累计态（所有模态关闭/推迟或确认真实复工时调用）。"""
        self.away_accumulated_sec = 0.0
        self._away_carry_sec = 0.0
        self._in_away_segment = False
        self._active_return_sec = 0.0
        self.away_reset_logged = False

    def check_suspend(
        self,
        now: datetime,
        elapsed_sec: float,
        raw_mono_gap: Optional[float],
        locked: bool,
        idle_sec: float,
        idle_reset_sec: float,
    ) -> AwayOutcome:
        """检测系统睡眠/现代待机挂起断层（必须在全屏模态短路之前更新 `_last_wall_dt`）。"""
        wall_gap = 0.0
        if self._last_wall_dt is not None:
            delta_w = (now - self._last_wall_dt).total_seconds()
            if delta_w > 0.0:
                wall_gap = delta_w
        self._last_wall_dt = now

        mono_gap = float(raw_mono_gap) if raw_mono_gap is not None else 0.0
        # 守护线程未挂起（raw_mono_gap < 15s）且用户持续在操作电脑时，墙钟跳变属 NTP 校时而非休眠
        if raw_mono_gap is not None and mono_gap < 15.0 and (not locked) and idle_sec < 15.0:
            effective_wall_gap = 0.0
        else:
            effective_wall_gap = wall_gap

        suspend_gap = max(effective_wall_gap, mono_gap)
        if suspend_gap < max(60.0, elapsed_sec + 30.0):
            return AwayOutcome()

        total_away_after_wake = max(
            suspend_gap,
            idle_sec,
            self.away_accumulated_sec + suspend_gap,
        )
        self.away_accumulated_sec = total_away_after_wake
        self._active_return_sec = 0.0

        if total_away_after_wake >= idle_reset_sec:
            if not locked and idle_sec < 60.0:
                self.clear()
                return AwayOutcome(
                    reset_reason="检测到系统休眠/长时间挂起唤醒",
                    away_sec=total_away_after_wake,
                    should_return=False,
                    skip_work_tick=True,
                )
            self._away_carry_sec = max(0.0, total_away_after_wake - idle_sec)
            self._in_away_segment = True
            return AwayOutcome(
                reset_reason="检测到系统休眠/长时间挂起唤醒",
                away_sec=total_away_after_wake,
                should_return=True,
                skip_work_tick=True,
            )

        if locked or idle_sec >= 60.0:
            # 短休眠（< idle_reset_sec）后无人自唤醒：剥离与当前 idle_sec 重叠时长并结束本 tick，严防重复累加
            self._away_carry_sec = max(0.0, total_away_after_wake - idle_sec)
            self._in_away_segment = True
            return AwayOutcome(should_return=True)

        return AwayOutcome()

    def check_away_or_return(
        self,
        elapsed_sec: float,
        locked: bool,
        idle_sec: float,
        idle_reset_sec: float,
    ) -> AwayOutcome:
        """处理持续锁屏/离席累加，以及复工前 6 秒抗鼠标微抖观察期。"""
        if locked or idle_sec >= 60.0:
            self._active_return_sec = 0.0
            if not self._in_away_segment:
                # 若刚经历短暂 1~2s 鼠标微抖（未达真复工阈值），将此前攒下的离席基数结转至 _away_carry_sec
                self._away_carry_sec = self.away_accumulated_sec
                self._in_away_segment = True
            away_span = max(
                self._away_carry_sec + idle_sec,
                self.away_accumulated_sec + elapsed_sec,
            )
            self.away_accumulated_sec = away_span
            if away_span >= idle_reset_sec:
                return AwayOutcome(
                    reset_reason="检测到持续离席/锁屏",
                    away_sec=away_span,
                    should_return=True,
                )
            return AwayOutcome(should_return=True)

        self._in_away_segment = False
        if self.away_accumulated_sec > 0.0:
            if idle_sec < 3.0:
                self._active_return_sec += elapsed_sec
                if self._active_return_sec >= 6.0:
                    self.clear()
                    return AwayOutcome()
                return AwayOutcome(skip_work_tick=True)
            if idle_sec >= 5.0:
                # 断开离散微抖跨分钟累加：间歇性震动绝不凑满 6s 复工门槛
                self._active_return_sec = 0.0
            return AwayOutcome(skip_work_tick=True)

        self.clear()
        return AwayOutcome()
