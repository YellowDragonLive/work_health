"""首月渐进式解锁扩展槽位注册表 (Week 2 ~ Week 4 预留契约)。

当前激活阶段：Week 1 (生理筑基周：21:30 睡眠守护 + 久坐语音拉伸)。
后续周次仅需实现 ModulePlugin 协议并在此注册，即可随 config['current_week'] 无缝点亮：
- Week 2: BodyMetricsModule (晨起 10 秒体重/血压录入 + 14 天趋势图)
- Week 3: FocusVoteModule   (晨间无手机冲刺 + 1 秒专注诚实度投票)
- Week 4: LifeCreedModule   (精炼版 3 条个人长期主义信条 + 周日晚轻复盘)
"""

from typing import Dict, List
from core.config import MONTH1_STAGE_META


def get_active_module_codes(current_week: int) -> List[str]:
    """根据当前所处周次返回激活的功能模块编码列表。"""
    meta = MONTH1_STAGE_META.get(current_week, MONTH1_STAGE_META[1])
    return list(meta["enabled_modules"])


def get_stage_info(current_week: int) -> Dict:
    """获取当前阶段的标题、目标与解锁说明。"""
    return MONTH1_STAGE_META.get(current_week, MONTH1_STAGE_META[1])
