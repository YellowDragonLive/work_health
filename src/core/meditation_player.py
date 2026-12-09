"""助眠冥想盲盒播放器与脑电实验日志器（Meditation Blind-Box Player）。

核心职责：
1. 整轮不重样随机抽轨（Fisher-Yates Shuffle Bag）：
   - 从 src/assets/meditations/manifest.json（或目录音频文件）抽取 1 条正交助眠冥想轨；
   - 4 套（沧海一粟 / 深山云海 / 认知洗牌 / 极简交班）全部播完才重新洗牌，避免主观偏好偏差。
2. 独立 pygame.mixer.Channel 叠加播放：
   - 与 BgmPlayer 的 Delta 颂钵（pygame.mixer.music）天然分层叠加、互不抢占通道。
3. 脑电对账实验日志（meditation_sessions.json，已入 .gitignore）：
   - 每次开播/停播自动写入精确本地时间戳、场景（nap / sleep / manual）与轨道 ID/机制，
     供日后 eeg-interpreter 按时间窗与前额 AF8 脑电客观比对哪套冥想语最能降 High-Beta / 促入睡。
"""

import json
import logging
import os
import random
import threading
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from core.config import ASSETS_DIR, PROJECT_ROOT
from core.file_lock import atomic_write_json, cross_process_lock

MEDITATIONS_DIR = os.path.join(ASSETS_DIR, "meditations")
MEDITATION_SESSIONS_FILE = os.path.join(PROJECT_ROOT, "meditation_sessions.json")


class MeditationBlindBoxPlayer:
    """随机抽播助眠冥想盲盒 + 脑电对账会话记录器。"""

    def __init__(
        self,
        meditations_dir: str = MEDITATIONS_DIR,
        sessions_file: str = MEDITATION_SESSIONS_FILE,
        clock_fn: Callable[[], datetime] = datetime.now,
        rng: Optional[random.Random] = None,
        enable_audio: bool = True,
    ):
        self.meditations_dir = meditations_dir
        self.sessions_file = sessions_file
        self.clock_fn = clock_fn
        self._rng = rng or random.Random()
        self.enable_audio = enable_audio

        self._lock = threading.RLock()
        self._bags: Dict[tuple, List[Dict[str, Any]]] = {}
        self._last_track_ids: Dict[tuple, Optional[str]] = {}
        self._current_track: Optional[Dict[str, Any]] = None
        self._current_session_id: Optional[str] = None
        self._channel: Any = None
        self._sound: Any = None

    def list_tracks(self) -> List[Dict[str, Any]]:
        """加载 manifest.json 中的有效音频轨道（若无 manifest 则扫描目录音频）。"""
        if not os.path.isdir(self.meditations_dir):
            return []
        manifest_path = os.path.join(self.meditations_dir, "manifest.json")
        tracks: List[Dict[str, Any]] = []
        if os.path.exists(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                for item in data.get("tracks", []):
                    if not isinstance(item, dict):
                        continue
                    fname = str(item.get("filename") or "").strip()
                    fpath = os.path.join(self.meditations_dir, fname)
                    if fname and os.path.exists(fpath):
                        entry = dict(item)
                        entry.setdefault("id", os.path.splitext(fname)[0])
                        entry["filepath"] = fpath
                        tracks.append(entry)
            except (OSError, json.JSONDecodeError):
                logging.warning("读取冥想 manifest.json 失败，回退目录扫描", exc_info=True)

        if not tracks:
            for fname in sorted(os.listdir(self.meditations_dir)):
                if fname.lower().endswith((".mp3", ".wav", ".ogg")):
                    tid = os.path.splitext(fname)[0]
                    tracks.append({
                        "id": tid,
                        "name": tid,
                        "mechanism": "custom",
                        "filename": fname,
                        "filepath": os.path.join(self.meditations_dir, fname),
                    })
        return tracks

    @staticmethod
    def _filter_tracks_for_context(tracks: List[Dict[str, Any]], context: str) -> List[Dict[str, Any]]:
        """按 contexts 标签分流（nap 抽短轨 / sleep 抽 22m 大师长片；未标注 contexts 的轨默认全场景兼容）。"""
        if not tracks:
            return []
        ctx = (context or "manual").strip().lower()
        matched: List[Dict[str, Any]] = []
        for t in tracks:
            raw_ctxs = t.get("contexts")
            if not raw_ctxs or not isinstance(raw_ctxs, list):
                matched.append(t)
                continue
            norm_ctxs = {str(c).strip().lower() for c in raw_ctxs if str(c).strip()}
            if not norm_ctxs or ctx in norm_ctxs:
                matched.append(t)
        return matched if matched else list(tracks)

    def _draw_next_track_locked(self, context: str = "manual") -> Optional[Dict[str, Any]]:
        all_tracks = self.list_tracks()
        tracks = self._filter_tracks_for_context(all_tracks, context)
        if not tracks:
            return None
        pool_key = tuple(sorted(str(t.get("id") or "") for t in tracks))
        valid_ids = {t["id"] for t in tracks}
        bag = [t for t in self._bags.get(pool_key, []) if t.get("id") in valid_ids]
        last_id = self._last_track_ids.get(pool_key)
        if not bag:
            bag = list(tracks)
            self._rng.shuffle(bag)
            # 跨轮边界防连续抽中同一条
            if len(bag) > 1 and bag[0].get("id") == last_id:
                bag.append(bag.pop(0))
        chosen = dict(bag.pop(0))
        self._bags[pool_key] = bag
        self._last_track_ids[pool_key] = chosen.get("id")
        return chosen

    def _append_session_log(self, entry: Dict[str, Any]) -> None:
        try:
            with cross_process_lock(self.sessions_file):
                root: Dict[str, Any] = {"schema_version": 1, "sessions": []}
                if os.path.exists(self.sessions_file):
                    try:
                        with open(self.sessions_file, "r", encoding="utf-8") as fh:
                            loaded = json.load(fh)
                        if isinstance(loaded, dict) and isinstance(loaded.get("sessions"), list):
                            root = loaded
                    except (OSError, json.JSONDecodeError):
                        pass
                root["sessions"].append(entry)
                if len(root["sessions"]) > 300:
                    root["sessions"] = root["sessions"][-300:]
                atomic_write_json(self.sessions_file, root)
        except Exception:
            logging.debug("写入冥想实验日志失败", exc_info=True)

    def _mark_session_ended(self, session_id: str, now: datetime) -> None:
        try:
            with cross_process_lock(self.sessions_file):
                if not os.path.exists(self.sessions_file):
                    return
                with open(self.sessions_file, "r", encoding="utf-8") as fh:
                    root = json.load(fh)
                if not isinstance(root, dict) or not isinstance(root.get("sessions"), list):
                    return
                for s in reversed(root["sessions"]):
                    if isinstance(s, dict) and s.get("session_id") == session_id:
                        if not s.get("ended_at"):
                            s["ended_at"] = now.isoformat(timespec="seconds")
                            atomic_write_json(self.sessions_file, root)
                        break
        except Exception:
            logging.debug("更新冥想结束时间戳失败", exc_info=True)

    def is_playing(self) -> bool:
        with self._lock:
            if self._channel is None:
                return False
            try:
                busy = bool(self._channel.get_busy()) and (
                    self._sound is None or self._channel.get_sound() is self._sound
                )
                if not busy:
                    self._channel = None
                    self._sound = None
                    self._current_track = None
                return busy
            except Exception:
                return False

    def get_current_track(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if self.enable_audio and not self.is_playing():
                return None
            return dict(self._current_track) if self._current_track else None

    def play_random(
        self,
        context: str = "manual",
        volume: float = 0.92,
    ) -> Optional[Dict[str, Any]]:
        """随机抽取一条正交冥想轨道播放并记录实验时间戳，返回轨道元数据。"""
        with self._lock:
            self.stop(fade_ms=300)
            track = self._draw_next_track_locked(context=context)
            if track is None:
                return None

            now_dt = self.clock_fn()
            session_id = f"med_{now_dt.strftime('%Y%m%d_%H%M%S')}_{track['id']}"

            if self.enable_audio:
                try:
                    import pygame
                    if not pygame.mixer.get_init():
                        pygame.mixer.init()
                    snd = pygame.mixer.Sound(track["filepath"])
                    snd.set_volume(max(0.0, min(1.0, float(volume))))
                    ch = pygame.mixer.find_channel(False) or pygame.mixer.find_channel(True)
                    if ch is None:
                        logging.warning("无可用 pygame 音频通道播放冥想轨")
                        return None
                    ch.set_volume(1.0)
                    ch.play(snd)
                    self._sound = snd
                    self._channel = ch
                except Exception as exc:
                    logging.warning("播放冥想音频失败 (%s): %s", track.get("filepath"), exc)
                    return None

            self._current_track = track
            self._current_session_id = session_id
            self._append_session_log({
                "session_id": session_id,
                "started_at": now_dt.isoformat(timespec="seconds"),
                "ended_at": None,
                "context": context,
                "track_id": track.get("id"),
                "track_name": track.get("name"),
                "mechanism": track.get("mechanism"),
            })
            logging.info("已随机抽播冥想轨 [%s] (%s, context=%s)", track.get("id"), track.get("name"), context)
            return dict(track)

    def stop(self, fade_ms: int = 1200) -> None:
        with self._lock:
            sid = self._current_session_id
            self._current_session_id = None
            self._current_track = None
            ch = self._channel
            snd = self._sound
            self._channel = None
            self._sound = None
            if ch is not None:
                try:
                    if ch.get_busy() and (snd is None or ch.get_sound() is snd):
                        ch.fadeout(max(100, int(fade_ms)))
                except Exception:
                    pass
            if sid:
                self._mark_session_ended(sid, self.clock_fn())
