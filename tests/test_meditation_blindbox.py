"""助眠冥想随机盲盒与脑电实验日志单元测试。"""

import json
import os
import random
import sys
from datetime import datetime, timedelta

SRC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from core.meditation_player import MeditationBlindBoxPlayer


def test_meditation_shuffle_bag_no_repeat_and_eeg_session_logging(tmp_path):
    med_dir = tmp_path / "meditations"
    med_dir.mkdir()
    tracks_meta = []
    for tid in ("track_a", "track_b", "track_c", "track_d"):
        fname = f"{tid}.mp3"
        (med_dir / fname).write_bytes(b"ID3dummy")
        tracks_meta.append({
            "id": tid,
            "name": f"Track {tid}",
            "mechanism": f"mech_{tid}",
            "filename": fname,
        })
    (med_dir / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "tracks": tracks_meta}, ensure_ascii=False),
        encoding="utf-8",
    )

    sessions_file = tmp_path / "meditation_sessions.json"
    cur_t = [datetime(2026, 12, 8, 21, 50, 0)]
    player = MeditationBlindBoxPlayer(
        meditations_dir=str(med_dir),
        sessions_file=str(sessions_file),
        clock_fn=lambda: cur_t[0],
        rng=random.Random(42),
        enable_audio=False,
    )

    # 第一轮 4 次抽取必须覆盖全部 4 条不重样
    round1 = []
    for i in range(4):
        t = player.play_random(context="sleep")
        assert t is not None
        round1.append(t["id"])
        cur_t[0] += timedelta(minutes=15)
        player.stop()
        cur_t[0] += timedelta(hours=23)
    assert set(round1) == {"track_a", "track_b", "track_c", "track_d"}

    # 第二轮首条不得与第一轮末条连续重复
    first_r2 = player.play_random(context="nap")
    assert first_r2 is not None
    assert first_r2["id"] != round1[-1]
    cur_t[0] += timedelta(minutes=10)
    player.stop()

    # 校验脑电对账实验日志落盘完整性
    data = json.loads(sessions_file.read_text(encoding="utf-8"))
    assert len(data["sessions"]) == 5
    assert data["sessions"][0]["context"] == "sleep"
    assert data["sessions"][0]["ended_at"] is not None
    assert data["sessions"][-1]["context"] == "nap"
    assert data["sessions"][-1]["ended_at"] is not None


def test_production_meditation_assets_exist_and_load(tmp_path):
    sessions_file = tmp_path / "meditation_sessions.json"
    player = MeditationBlindBoxPlayer(
        sessions_file=str(sessions_file),
        enable_audio=False,
    )
    tracks = player.list_tracks()
    ids = {t["id"] for t in tracks}
    assert {
        "track_a_cosmic_dust",
        "track_b_mountain_sea",
        "track_c_cognitive_shuffle",
        "track_d_minimal_handoff",
        "track_e_cinematic_rain_cosmos_20m",
        "track_f_cinematic_rain_cosmos_b_22m",
        "track_g_bamboo_creek_nap_19m",
        "track_h_sunset_river_rest_13m",
        "track_i_predawn_return_sleep_20m",
    }.issubset(ids)

    # 验证生产分池隔离 + 穿插抽取不互相重置洗牌袋：nap 只抽午休池，sleep 只抽夜间池
    nap_pool = {t["id"] for t in tracks if "nap" in (t.get("contexts") or [])}
    sleep_pool = {t["id"] for t in tracks if "sleep" in (t.get("contexts") or [])}
    nap_draws = [player.play_random(context="nap")["id"] for _ in range(2)]
    sleep_draws = [player.play_random(context="sleep")["id"]]
    nap_draws.extend(player.play_random(context="nap")["id"] for _ in range(len(nap_pool) - 2))
    sleep_draws.extend(player.play_random(context="sleep")["id"] for _ in range(len(sleep_pool) - 1))

    assert set(nap_draws) == nap_pool
    assert set(sleep_draws) == sleep_pool

    # 验证 manual 全池可覆盖全部已登记轨道
    manual_draws = [player.play_random(context="manual")["id"] for _ in range(len(tracks))]
    assert set(manual_draws) == ids
    player.stop()


def test_nap_ambient_music_swells_then_fades_to_silence():
    import time
    from core.media import BgmPlayer

    bgm = BgmPlayer(enabled=True)
    # 离线模拟激活态（不依赖真实声卡）
    bgm._ready = False
    bgm._sleep_loop_active = True
    bgm._active_base_volume = 0.10

    ok = bgm.ramp_sleep_ambient_to_silence(
        hold_sec=0.10,
        fade_sec=0.20,
        peak_volume=0.20,
        swell_sec=0.10,
    )
    assert ok is True
    # 等待完整包络走完（0.10 + 0.10 + 0.20 = 0.40s）
    time.sleep(0.75)
    assert bgm._sleep_loop_active is False
    assert bgm._active_base_volume == 0.0
