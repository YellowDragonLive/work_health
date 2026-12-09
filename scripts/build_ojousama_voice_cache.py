"""批量合成 Work Health 全套 ojousama 温柔声线播报语音缓存（IndexTTS 1.5 GPU）。

核心设计：
1. 自动扫描 config.py、stretches.py、sleep_window.py、review_inbox_window.py、
   main.py、memo_window.py、stretch_window.py 以及当前 voice_memos.json 中的全部播报语句；
2. 采用与 VoiceAnnouncer 严格一致的 `voice_cache_key(text, slow_mode)` 哈希寻址
   （写入 `src/assets/voice_cache/<hash>.mp3` + 可读索引 `index.json`）；
3. 超过 42 字的长播报自动按中文句末标点切分后再以 260ms 自然换气无缝拼接，彻底规避
   IndexTTS 1.5 的 50-token 断词告警；
4. 沿用双盲验证的 ojousama 温柔贴耳去齿音 EQ 配方（日间清晰温润 0.96x / 睡前午休 0.90x），
   支持增量跳过已缓存语句，也支持 `--text "新句子"` 单句即时克隆。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.config import (
    ASSETS_DIR,
    BP_RELIEF_PROMPT_VOICE_SCRIPT,
    CONFIG_FILE,
    DEFAULT_CONFIG,
    FREE_REST_DONE_VOICE_SCRIPT,
    HEAVY_SCAN_VOICE_SCRIPT,
    NAP_PROMPT_VOICE_SCRIPT,
    NAP_START_VOICE_SCRIPT,
    NAP_WAKE_VOICE_SCRIPT,
    NIGHTWATCH_POWER_VOICE_SCRIPT,
    STRETCH_PRE_ALERT_VOICE_SCRIPT,
    VOICE_MEMOS_FILE,
    XUNXIANG_MASTER_MINUTES,
    XUNXIANG_MASTER_VOICE_SCRIPT,
    deep_merge_config,
)
from core.media import VOICE_CACHE_DIR as _MEDIA_VOICE_CACHE_DIR
from core.media import normalize_voice_text, voice_cache_key
from core.stretches import COOLING_FIREFIGHT_ROUTINE, STRETCH_ROUTINES

CV3_PY = Path(r"X:\ai_tool\tts_lab\cv3_t451\Scripts\python.exe")
INDEXTTS_BATCH = Path(r"X:\ai_tool\mmd-media\pipeline\indextts_batch.py")
OJOUSAMA_REF = Path(r"X:\ai_tool\mmd-media\assets\voices\ref_claude_ojousama_v1.wav")

VOICE_CACHE_DIR = Path(_MEDIA_VOICE_CACHE_DIR)
WORK_TMP_DIR = PROJECT_ROOT / "scratch" / "voice_cache_build"
SR = 44100


def to_tts_pronunciation(text: str) -> str:
    """将时间、数字与英文缩写转写为中文口语读法（仅用于喂给 IndexTTS 合成，不影响缓存哈希键）。"""
    s = normalize_voice_text(text)
    replacements = [
        ("20:30", "晚上八点半"),
        ("21:00", "晚上九点"),
        ("21:30", "晚上九点半"),
        ("22:00", "晚上十点"),
        ("06:00", "六点"),
        ("Q10", "Q十"),
        ("等长靠墙浅蹲是医学界公认降舒张压效果第一的温和运动", "等长靠墙浅蹲，是医学界公认、降低舒张压效果第一的温和运动"),
        (" 1 项", "一项"),
        (" 2 项", "两项"),
        (" 3 项", "三项"),
        (" 4 项", "四项"),
        (" 5 项", "五项"),
        (" 6 项", "六项"),
        (" 7 项", "七项"),
        (" 8 项", "八项"),
        (" 9 项", "九项"),
        (" 10 项", "十项"),
        (" 11 项", "十一项"),
        (" 12 项", "十二项"),
        (" 13 项", "十三项"),
        (" 14 项", "十四项"),
        (" 15 项", "十五项"),
    ]
    for old, new in replacements:
        s = s.replace(old, new)
    # 兜底将剩余 HH:MM 转为中文读法
    def _hm_sub(m: re.Match) -> str:
        hh, mm = int(m.group(1)), int(m.group(2))
        if mm == 0:
            return f"{hh}点"
        if mm == 30:
            return f"{hh}点半"
        return f"{hh}点{mm}分"
    s = re.sub(r"\b(\d{1,2}):(\d{2})\b", _hm_sub, s)
    return s


def split_tts_clauses(text: str, max_len: int = 38) -> List[str]:
    """将长句按自然标点拆分为 <= max_len 字的短句块，避免 IndexTTS 50-token 断词。"""
    norm = normalize_voice_text(text)
    if len(norm) <= max_len:
        return [norm]

    # 先按句号/感叹号/问号/分号拆分
    raw_parts = re.split(r"(?<=[。！？；])", norm)
    sentences = [p.strip() for p in raw_parts if p.strip()]

    chunks: List[str] = []
    for sent in sentences:
        if len(sent) <= max_len:
            chunks.append(sent)
            continue
        # 若单句仍超长，按逗号/冒号/顿号二次安全切分
        sub_parts = re.split(r"(?<=[，,：:、])", sent)
        buf = ""
        for sp in sub_parts:
            sp = sp.strip()
            if not sp:
                continue
            if buf and len(buf) + len(sp) > max_len:
                chunks.append(buf)
                buf = sp
            else:
                buf += sp
        if buf:
            chunks.append(buf)
    return chunks or [norm]


def _load_runtime_cfg() -> dict:
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
                return deep_merge_config(json.load(fh))
        except (OSError, json.JSONDecodeError):
            pass
    return deep_merge_config(DEFAULT_CONFIG)


def collect_all_work_health_phrases() -> List[Tuple[str, bool, str]]:
    """收集全仓播报语句，返回 [(text, slow_mode, label), ...]。"""
    cfg = _load_runtime_cfg()
    sleep_cfg = cfg["sleep"]
    calm_time = sleep_cfg["calm_time"]
    bath_time = sleep_cfg["bath_time"]
    wind_down_time = sleep_cfg["wind_down_time"]
    target_bedtime = sleep_cfg["target_bedtime"]
    curfew_end = sleep_cfg["curfew_end"]

    items: List[Tuple[str, bool, str]] = []

    def add(txt: str, slow: bool, label: str) -> None:
        norm = normalize_voice_text(txt)
        if norm:
            items.append((norm, slow, label))

    # 1. config.py 核心长脚本（含慢语速与标准双份兜底）
    add(HEAVY_SCAN_VOICE_SCRIPT, True, "config.HEAVY_SCAN_VOICE_SCRIPT[slow]")
    add(HEAVY_SCAN_VOICE_SCRIPT, False, "config.HEAVY_SCAN_VOICE_SCRIPT[std]")
    add(NAP_START_VOICE_SCRIPT, True, "config.NAP_START_VOICE_SCRIPT[slow]")
    add(NAP_START_VOICE_SCRIPT, False, "config.NAP_START_VOICE_SCRIPT[std]")
    add(NAP_PROMPT_VOICE_SCRIPT, False, "config.NAP_PROMPT_VOICE_SCRIPT")
    add(NAP_WAKE_VOICE_SCRIPT, False, "config.NAP_WAKE_VOICE_SCRIPT")
    add(BP_RELIEF_PROMPT_VOICE_SCRIPT, False, "config.BP_RELIEF_PROMPT_VOICE_SCRIPT")
    add(NIGHTWATCH_POWER_VOICE_SCRIPT, False, "config.NIGHTWATCH_POWER_VOICE_SCRIPT")
    add(XUNXIANG_MASTER_VOICE_SCRIPT, False, "config.XUNXIANG_MASTER_VOICE_SCRIPT")
    add(STRETCH_PRE_ALERT_VOICE_SCRIPT, False, "config.STRETCH_PRE_ALERT_VOICE_SCRIPT")
    add(FREE_REST_DONE_VOICE_SCRIPT, False, "config.FREE_REST_DONE_VOICE_SCRIPT")

    # 2. main.py / memo_window.py / stretch_window.py 固定提示语
    fixed_status = [
        ("总台十分钟批阅沙漏已销账，去放松吧。", "main.xunxiang_cancel"),
        ("总台十分钟批阅与发包沙漏已开启，各子仓请五分钟内聊完封单。", "main.xunxiang_start"),
        ("语音播报引导已开启。", "main.voice_enabled"),
        ("好的，已为您推迟十分钟后再提醒。", "memo.snooze_10m"),
        ("脑电哨兵确认你的前额紧绷已退回绿区，物理灭火完成！", "stretch.eeg_green"),
        ("本轮十分钟带练完成，已为你点亮勋章，现在进入二十五分钟自由活动时间，去好好放松吧。", "stretch.completed_10m"),
        ("休息时间结束。检测到期间仍在操作键鼠，本次未自动点亮勋章。", "stretch.unfinished"),
    ]
    for txt, lbl in fixed_status:
        add(txt, False, lbl)

    # 3. sleep_window.py 晚间脱屏四步 + 宵禁/黎明守卫（覆盖当前 config.json 与默认时间）
    time_sets = {
        (calm_time, bath_time, wind_down_time, target_bedtime, curfew_end),
        ("20:30", "21:00", "21:30", "22:00", "06:00"),
    }
    for ct, bt, wt, tb, ce in sorted(time_sets):
        add(
            f"现在是 {ct}，脱屏着陆第一步。请随水服下一粒茶氨酸，不再拆开任何新盲盒。"
            f"接下来半小时可以清理桌面，把明天早上运动的衣服和水壶准备好。",
            False,
            f"sleep.calm_{ct}",
        )
        add(
            f"现在是 {bt}，脱屏着陆第二步。强烈建议现在就锁掉电脑离开书房！"
            "去洗个温水澡或泡脚十五分钟，顺便揉按放松今天运动后的小腿肌肉，让身体自然升温散热产生睡意。",
            False,
            f"sleep.bath_{bt}",
        )
        add(
            f"现在是 {wt}，脱屏着陆第三步。请把手机留在客厅充电，随温水服下一到两粒甘氨酸镁，"
            f"拧开床头暖光灯翻十页纸质书，{tb} 准时关灯冥想入睡。",
            False,
            f"sleep.wind_down_{wt}",
        )
        add(
            f"现在还不到早上 {ce}，凌晨醒来只是睡眠周期切换的正常微浪。"
            "请按下回车锁屏回床，把耳朵轻轻放向窗外安静的夜色，哪怕只是闭眼静静躺着，身体就已经在继续修复了。",
            False,
            f"sleep.dawn_guard_{ce}",
        )
        add(
            "已经进入深夜宵禁时间。硬撑睡意会消耗明天的自控力。请把想做的事寄存到框里，按下回车立即锁屏睡觉。",
            False,
            "sleep.curfew",
        )
        add(
            f"十点到了，正是你自然睡意浮现的黄金窗口。如果心里还惦记着想试的新东西，"
            f"请用十秒钟写进大象停车场留给明早 {ce} 后享用，现在按回车锁屏去冥想入睡吧。",
            False,
            f"sleep.bedtime_{ce}",
        )

    # 4. review_inbox_window.py 驯象人巡检 & 25m 自由活动结束播报（1~15 项待批阅）
    for count in range(1, 16):
        add(
            f"工作确认节拍到了，收件箱里有 {count} 项新交付物待批阅，"
            f"点开收件箱将自动开启总台{XUNXIANG_MASTER_MINUTES}分钟批阅发包沙漏。",
            False,
            f"inbox.digest_{count}",
        )
        add(
            f"二十五分钟自由活动结束了，收件箱里有 {count} 项新交付物，"
            f"可以回桌开启新一轮十五分钟工作啦。",
            False,
            f"free_rest.done_{count}",
        )

    # 5. stretches.py 全部 8 套拉伸处方 + 脑电红灯灭火处方
    # 注意 stretch_window.py 第 1 步播报的是 `f"{intro_voice} {step0_voice}"`，重播播报的是 `step0_voice`，均需入库
    for routine in list(STRETCH_ROUTINES) + [COOLING_FIREFIGHT_ROUTINE]:
        rid = routine["id"]
        intro = routine.get("intro_voice", "")
        steps = routine.get("steps", [])
        if intro and steps:
            add(f"{intro} {steps[0].get('voice', '')}", False, f"stretch.{rid}.intro_step1")
        for idx, st in enumerate(steps, 1):
            if st.get("voice"):
                add(st["voice"], False, f"stretch.{rid}.step{idx}")
            if st.get("mid_voice"):
                add(st["mid_voice"], False, f"stretch.{rid}.step{idx}_mid")

    # 6. voice_memos.json 中现有的所有自定义语音备忘（含每日定时提醒等用户备忘）
    if os.path.exists(VOICE_MEMOS_FILE):
        try:
            with open(VOICE_MEMOS_FILE, "r", encoding="utf-8") as fh:
                memo_root = json.load(fh)
            for m in memo_root.get("memos", []):
                if isinstance(m, dict) and m.get("speak_text"):
                    add(str(m["speak_text"]), False, f"memo.{m.get('id', 'custom')}")
        except (OSError, json.JSONDecodeError):
            pass

    # 按 key 去重保留顺序
    dedup: Dict[str, Tuple[str, bool, str]] = {}
    for txt, slow, lbl in items:
        k = voice_cache_key(txt, slow)
        if k not in dedup:
            dedup[k] = (txt, slow, lbl)
    return list(dedup.values())


def master_voice_mp3(clause_wavs: List[Path], out_mp3: Path, slow_mode: bool) -> None:
    """将一条播报的 1~N 个 IndexTTS 子句拼合，并施加 ojousama 温润播报母带滤镜输出为 MP3。"""
    tempo = "0.90" if slow_mode else "0.96"
    pause_sec = 0.30 if slow_mode else 0.24
    # 沿用双盲验证胜出的 ojousama 干声贴耳基因，针对桌面清晰播报微调响度与自然空气感（彻底去除尖硬刺耳高频）
    af_chain = (
        f"atempo={tempo},"
        "highpass=f=90,"
        "equalizer=f=260:t=q:w=1.2:g=-1.5,"
        "equalizer=f=3200:t=q:w=1.4:g=-1.6,"
        "treble=g=-3.8:f=5600,"
        "lowpass=f=8200,"
        "aecho=0.8:0.88:22|36:0.05|0.025,"
        "loudnorm=I=-16.5:TP=-1.5:LRA=7,"
        "afade=t=in:st=0:d=0.04"
    )

    if len(clause_wavs) == 1:
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(clause_wavs[0]),
                "-af", af_chain,
                "-ac", "1", "-ar", str(SR),
                "-c:a", "libmp3lame", "-b:a", "112k",
                str(out_mp3),
            ],
            check=True,
        )
        return

    # 多句用 silence 填充间隔无缝拼接后统一响度与软起音母带处理
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for w in clause_wavs:
        cmd += ["-i", str(w)]
    # 构造 filter_complex: 每个输入后接固定静音段，最后 concat 再接 af_chain
    fc_parts = []
    concat_inputs = []
    for i in range(len(clause_wavs)):
        fc_parts.append(f"[{i}:a]aformat=sample_rates={SR}:channel_layouts=mono[s{i}]")
        concat_inputs.append(f"[s{i}]")
        if i < len(clause_wavs) - 1:
            fc_parts.append(f"aevalsrc=0:s={SR}:c=mono:d={pause_sec:.2f}[p{i}]")
            concat_inputs.append(f"[p{i}]")
    fc_parts.append(f"{''.join(concat_inputs)}concat=n={len(concat_inputs)}:v=0:a=1[joined]")
    fc_parts.append(f"[joined]{af_chain}[out]")
    cmd += [
        "-filter_complex", ";".join(fc_parts),
        "-map", "[out]",
        "-ac", "1", "-ar", str(SR),
        "-c:a", "libmp3lame", "-b:a", "112k",
        str(out_mp3),
    ]
    subprocess.run(cmd, check=True)


def build_cache(phrases: List[Tuple[str, bool, str]], force: bool = False, prune: bool = False) -> None:
    VOICE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    raw_dir = WORK_TMP_DIR / "raw_clauses"
    raw_dir.mkdir(parents=True, exist_ok=True)

    index_path = VOICE_CACHE_DIR / "index.json"
    index_data: Dict[str, Dict[str, object]] = {}
    if not prune and index_path.exists():
        try:
            loaded = json.loads(index_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("entries"), dict):
                index_data = loaded["entries"]
        except (OSError, json.JSONDecodeError):
            pass

    active_keys = {voice_cache_key(txt, slow) for txt, slow, _ in phrases}
    pending: List[Tuple[str, str, bool, str, List[Tuple[str, str]]]] = []
    batch_lines: List[Dict[str, str]] = []
    seen_clause_ids = set()

    for txt, slow, label in phrases:
        key = voice_cache_key(txt, slow)
        out_mp3 = VOICE_CACHE_DIR / f"{key}.mp3"
        if out_mp3.exists() and out_mp3.stat().st_size > 1024 and not force:
            index_data[key] = {
                "filename": f"{key}.mp3",
                "slow": slow,
                "label": label,
                "text": txt,
            }
            continue

        clauses = split_tts_clauses(to_tts_pronunciation(txt))
        clause_specs: List[Tuple[str, str]] = []
        for idx, ctxt in enumerate(clauses):
            cid = "c_" + hashlib.sha1(ctxt.encode("utf-8")).hexdigest()[:16]
            clause_specs.append((cid, ctxt))
            if cid not in seen_clause_ids:
                seen_clause_ids.add(cid)
                batch_lines.append({"id": cid, "text": ctxt})
        pending.append((key, txt, slow, label, clause_specs))

    print(
        f"[voice-cache] 总句数={len(phrases)}, 待合成={len(pending)}, 唯一子句={len(batch_lines)}",
        flush=True,
    )

    if batch_lines:
        for req_path, desc in (
            (CV3_PY, "IndexTTS python"),
            (INDEXTTS_BATCH, "indextts_batch.py"),
            (OJOUSAMA_REF, "ojousama ref wav"),
        ):
            if not req_path.is_file():
                raise FileNotFoundError(f"{desc} not found: {req_path}")

        batch_json = WORK_TMP_DIR / "batch_clauses.json"
        batch_json.write_text(
            json.dumps({"lines": batch_lines}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tts_env = {**os.environ, "XFORMERS_DISABLED": "1"}
        subprocess.run(
            [
                str(CV3_PY),
                str(INDEXTTS_BATCH),
                "--batch",
                str(batch_json),
                "--ref",
                str(OJOUSAMA_REF),
                "--outdir",
                str(raw_dir),
                "--skip-existing",
            ],
            check=True,
            env=tts_env,
        )

    for idx, (key, txt, slow, label, clause_specs) in enumerate(pending, 1):
        wavs = [raw_dir / f"{cid}.wav" for cid, _ in clause_specs]
        for w in wavs:
            if not w.is_file():
                raise FileNotFoundError(f"Missing synthesized clause wav: {w}")
        out_mp3 = VOICE_CACHE_DIR / f"{key}.mp3"
        tmp_mp3 = VOICE_CACHE_DIR / f".{key}.tmp.mp3"
        master_voice_mp3(wavs, tmp_mp3, slow_mode=slow)
        os.replace(tmp_mp3, out_mp3)
        index_data[key] = {
            "filename": f"{key}.mp3",
            "slow": slow,
            "label": label,
            "text": txt,
        }
        if idx % 15 == 0 or idx == len(pending):
            print(f"[voice-cache] 已完成母带封装 {idx}/{len(pending)}", flush=True)

    if prune:
        for stale in list(VOICE_CACHE_DIR.glob("*.mp3")):
            if stale.stem not in active_keys:
                stale.unlink(missing_ok=True)

    index_payload = {
        "schema_version": 1,
        "voice_profile": "ojousama_indextts15_warm_v1",
        "ref_wav": str(OJOUSAMA_REF),
        "count": len(index_data),
        "entries": index_data,
    }
    tmp_idx = VOICE_CACHE_DIR / ".index.tmp.json"
    tmp_idx.write_text(json.dumps(index_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_idx, index_path)
    total_mb = sum(p.stat().st_size for p in VOICE_CACHE_DIR.glob("*.mp3")) / (1024 * 1024)
    print(f"[voice-cache] 全部就绪: {len(index_data)} 条 ojousama 语音 ({total_mb:.2f} MB)", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="构建 Work Health ojousama 声线播报缓存")
    parser.add_argument("--text", action="append", default=[], help="额外单句克隆文本（可重复传参）")
    parser.add_argument("--slow", action="store_true", help="配合 --text 使用慢语速 0.90x")
    parser.add_argument("--force", action="store_true", help="强制重建已有缓存")
    args = parser.parse_args()

    if args.text:
        phrases = [(t, bool(args.slow), "cli.custom") for t in args.text if t.strip()]
        build_cache(phrases, force=bool(args.force), prune=False)
    else:
        phrases = collect_all_work_health_phrases()
        build_cache(phrases, force=bool(args.force), prune=True)


if __name__ == "__main__":
    main()
