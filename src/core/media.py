"""语音播报与音频媒体控制模块（支持广播级 Audio Ducking 语音闪避与日/午/夜三轨声景）。

核心特性：
1. VoiceAnnouncer：常驻隐藏 PowerShell System.Speech 守护管道 + Base64 UTF-8 通信 + .NET 原生
   ConcurrentDictionary<Prompt, int> 精确事件桥接，毫秒级开口、串行化回调杜绝状态反转、看门狗兜底。
2. BgmPlayer：
   - 日间奇幻史诗 RPG 盲盒洗牌（Fisher-Yates 整轮不重样）；
   - 午休 20 分钟轻柔颂钵/静谧护航；
   - 晚间 21:00 Delta 颂钵自动循环与代数令牌防误停；
   - 广播级语音闪避（Audio Ducking）：教练开口前 80ms 平滑压低背景乐至 18%，播毕后 480ms 丝滑回升。
"""

import base64
import ctypes
import hashlib
import logging
import os
import random
import re
import subprocess
import threading
import time
from typing import Any, Callable, List, Optional

from core.config import ASSETS_DIR

VOICE_CACHE_DIR = os.path.join(ASSETS_DIR, "voice_cache")


def normalize_voice_text(text: str) -> str:
    """规范化播报文本空白字符，确保与离线声纹缓存哈希键严格一致。"""
    return re.sub(r"\s+", " ", (text or "").strip())


def voice_cache_key(text: str, slow_mode: bool = False) -> str:
    """计算播报文本对应的内容寻址声纹缓存键（16 位 SHA-1 十六进制前缀）。"""
    norm = normalize_voice_text(text)
    prefix = "slow" if slow_mode else "std"
    return hashlib.sha1(f"{prefix}|{norm}".encode("utf-8")).hexdigest()[:16]

_PS_TTS_WORKER_SCRIPT = r"""
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech

Add-Type -ReferencedAssemblies 'System.Speech' -TypeDefinition @"
using System;
using System.Collections.Concurrent;
using System.Speech.Synthesis;

public sealed class TtsStateBridge {
    private readonly ConcurrentDictionary<Prompt, int> _promptSeqs =
        new ConcurrentDictionary<Prompt, int>();

    public Prompt SpeakWithSeq(SpeechSynthesizer synth, int seq, string text) {
        Prompt prompt = new Prompt(text);
        _promptSeqs[prompt] = seq;
        synth.SpeakAsync(prompt);
        return prompt;
    }

    public void Attach(SpeechSynthesizer synth) {
        synth.SpeakStarted += (s, e) => {
            int seq;
            if (e.Prompt != null && _promptSeqs.TryGetValue(e.Prompt, out seq)) {
                try {
                    Console.Out.WriteLine("STATE|SPEAKING|" + seq);
                    Console.Out.Flush();
                } catch {}
            }
        };
        synth.SpeakCompleted += (s, e) => {
            int seq = 0;
            bool found = (e.Prompt != null && _promptSeqs.TryRemove(e.Prompt, out seq));
            if (e.Cancelled || !found) {
                return;
            }
            try {
                Console.Out.WriteLine("STATE|IDLE|" + seq);
                Console.Out.Flush();
            } catch {}
        };
    }
}
"@

$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$bridge = New-Object TtsStateBridge
$bridge.Attach($synth)

# 优先挑选简体中文语音（Yaoyao / Huihui / Kangkang）
$voices = $synth.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'zh-CN' }
if ($voices) {
    $preferred = $voices | Where-Object { $_.VoiceInfo.Name -match 'Yaoyao|Huihui' } | Select-Object -First 1
    if ($preferred) {
        $synth.SelectVoice($preferred.VoiceInfo.Name)
    } else {
        $synth.SelectVoice(($voices | Select-Object -First 1).VoiceInfo.Name)
    }
}

[Console]::Out.WriteLine("STATE|READY|0")
[Console]::Out.Flush()

while ($null -ne ($line = [Console]::In.ReadLine())) {
    if ($line -eq 'EXIT') {
        $synth.SpeakAsyncCancelAll()
        break
    }
    elseif ($line.StartsWith('STOP')) {
        $synth.SpeakAsyncCancelAll()
    }
    elseif ($line.StartsWith('CFG|')) {
        $parts = $line.Split('|')
        if ($parts.Length -ge 3) {
            $synth.Rate = [int]$parts[1]
            $synth.Volume = [int]$parts[2]
        }
    }
    elseif ($line.StartsWith('SPEAK|')) {
        $parts = $line.Split('|', 3)
        if ($parts.Length -eq 3) {
            $seq = 0
            try {
                $seq = [int]$parts[1]
                $text = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($parts[2]))
                $synth.SpeakAsyncCancelAll()
                [void]$bridge.SpeakWithSeq($synth, $seq, $text)
            } catch {
                if ($seq -gt 0) {
                    try {
                        [Console]::Out.WriteLine("STATE|IDLE|" + $seq)
                        [Console]::Out.Flush()
                    } catch {}
                }
            }
        }
    }
}
$synth.Dispose()
"""


def pause_external_media() -> None:
    """发送全局媒体停止键 (VK_MEDIA_STOP 0xB2)，自动暂停浏览器/音乐软件正在播放的音视频。"""
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(0xB2, 0, 0, 0)
        user32.keybd_event(0xB2, 0, 2, 0)
    except Exception as exc:
        logging.debug("发送全局媒体暂停失败: %s", exc)


class VoiceAnnouncer:
    """温柔声纹缓存优先 + 离线中文 SAPI5 兜底的语音播报器（支持实时打断、Audio Ducking 与看门狗）。

    工作流：
    1. 优先命中 `src/assets/voice_cache/<sha1>.mp3` 中的预合成 ojousama 温柔声线，经独立
       `pygame.mixer.Channel` 零延迟播放（与 BgmPlayer 互不抢占通道，精确联动语音闪避）；
    2. 未命中缓存的新增动态文本自动无缝回退至常驻 PowerShell System.Speech 离线引擎，
       保证任何时刻都能立即发声且不阻塞主线程。
    """

    def __init__(
        self,
        enabled: bool = True,
        rate: int = 0,
        volume: int = 95,
        on_speaking_change: Optional[Callable[[bool], None]] = None,
        cache_dir: Optional[str] = VOICE_CACHE_DIR,
    ):
        self.enabled = enabled
        self.rate = max(-5, min(5, int(rate)))
        self.volume = max(0, min(100, int(volume)))
        self.cache_dir: Optional[str] = cache_dir if cache_dir else None
        self._proc: Optional[subprocess.Popen] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._clip_channel: Any = None
        self._clip_sound: Any = None
        self._lock = threading.Lock()
        # 严格锁序：_notify_lock -> _lock（_lock 内绝不等待 _notify_lock），彻底杜绝锁外回调状态反转
        self._notify_lock = threading.Lock()
        self._on_speaking_change: Optional[Callable[[bool], None]] = on_speaking_change
        self._speak_seq: int = 0
        self._is_speaking: bool = False
        self._shutdown: bool = False
        self._last_notified_speaking: Optional[bool] = None
        self._watchdog_timer: Optional[threading.Timer] = None

    def set_speaking_callback(self, cb: Optional[Callable[[bool], None]]) -> None:
        with self._lock:
            self._on_speaking_change = cb
            self._last_notified_speaking = None

    def _sync_notify_speaking(self) -> None:
        """在 _notify_lock 下读取最新 _is_speaking 并串行化派发，杜绝并发乱序导致的永久压低。"""
        with self._notify_lock:
            with self._lock:
                cur = self._is_speaking
                cb = self._on_speaking_change
                if cb is None or self._last_notified_speaking == cur:
                    return
                self._last_notified_speaking = cur
            try:
                cb(cur)
            except Exception as exc:
                logging.debug("语音状态回调异常: %s", exc)

    def _cancel_watchdog_locked(self) -> None:
        if self._watchdog_timer is not None:
            try:
                self._watchdog_timer.cancel()
            except Exception:
                pass
            self._watchdog_timer = None

    def _arm_watchdog_locked(
        self,
        seq: int,
        text_len: int,
        duration_hint: Optional[float] = None,
    ) -> None:
        self._cancel_watchdog_locked()
        if duration_hint is not None and duration_hint > 0.0:
            timeout_sec = max(4.0, min(90.0, float(duration_hint) + 3.0))
        else:
            timeout_sec = max(14.0, min(45.0, text_len * 0.45 + 6.0))

        def _timeout_release() -> None:
            changed = False
            with self._lock:
                if self._speak_seq == seq and self._is_speaking:
                    self._stop_clip_locked()
                    self._is_speaking = False
                    self._watchdog_timer = None
                    changed = True
            if changed:
                self._sync_notify_speaking()

        timer = threading.Timer(timeout_sec, _timeout_release)
        timer.daemon = True
        timer.start()
        self._watchdog_timer = timer

    def _resolve_cached_clip(self, text: str, target_rate: int) -> Optional[str]:
        """按内容哈希优先匹配预合成 ojousama 温柔语音缓存（支持 slow/std 互为兜底）。"""
        cdir = self.cache_dir
        if not cdir or not os.path.isdir(cdir):
            return None
        slow_pref = target_rate <= -2
        order = (True, False) if slow_pref else (False, True)
        for is_slow in order:
            key = voice_cache_key(text, slow_mode=is_slow)
            for ext in (".mp3", ".wav", ".ogg"):
                candidate = os.path.join(cdir, f"{key}{ext}")
                try:
                    if os.path.isfile(candidate) and os.path.getsize(candidate) > 0:
                        return candidate
                except OSError:
                    continue
        return None

    def _stop_clip_locked(self) -> None:
        """在持有 _lock 时安全停播当前预合成缓存音轨（校验 sound 归属防误杀其他音频通道）。"""
        ch = self._clip_channel
        snd = self._clip_sound
        self._clip_channel = None
        self._clip_sound = None
        if ch is not None:
            try:
                if ch.get_busy() and (snd is None or ch.get_sound() is snd):
                    ch.stop()
            except Exception:
                pass

    def _clip_monitor_loop(self, seq: int, ch: Any, snd: Any, dur_sec: float) -> None:
        """轻量监控预合成声纹音频播放结束，精准释放 Audio Ducking 并回收看门狗。"""
        deadline = time.monotonic() + max(4.0, min(90.0, dur_sec + 3.0))
        while time.monotonic() < deadline:
            time.sleep(0.04)
            with self._lock:
                if self._speak_seq != seq or self._clip_channel is not ch:
                    return
                try:
                    still_playing = bool(ch.get_busy()) and (ch.get_sound() is snd)
                except Exception:
                    still_playing = False
                if not still_playing:
                    self._clip_channel = None
                    self._clip_sound = None
                    self._cancel_watchdog_locked()
                    changed = False
                    if self._is_speaking:
                        self._is_speaking = False
                        changed = True
                    break
        else:
            changed = False
            with self._lock:
                if self._speak_seq == seq:
                    self._stop_clip_locked()
                    self._cancel_watchdog_locked()
                    if self._is_speaking:
                        self._is_speaking = False
                        changed = True
        if changed:
            self._sync_notify_speaking()

    def _speak_via_sapi_locked(self, seq: int, cleaned: str, target_rate: int) -> bool:
        """在已持锁且已递增 seq 的前提下走 PowerShell SAPI5 兜底通道。"""
        if not self._ensure_worker():
            self._cancel_watchdog_locked()
            if self._is_speaking:
                self._is_speaking = False
                return True
            return False
        b64 = base64.b64encode(cleaned.encode("utf-8")).decode("ascii")
        ok_cfg = self._send_raw(f"CFG|{target_rate}|{self.volume}")
        ok_spk = ok_cfg and self._send_raw(f"SPEAK|{seq}|{b64}")
        if ok_spk:
            self._is_speaking = True
            self._arm_watchdog_locked(seq, len(cleaned))
            return True
        self._cancel_watchdog_locked()
        if self._is_speaking:
            self._is_speaking = False
            return True
        return False

    def _stdout_reader_loop(self, proc: subprocess.Popen) -> None:
        stdout = proc.stdout
        if stdout is None:
            return
        try:
            for raw_line in stdout:
                line = raw_line.strip()
                if not line.startswith("STATE|"):
                    continue
                parts = line.split("|")
                if len(parts) < 3:
                    continue
                state = parts[1]
                try:
                    seq = int(parts[2])
                except ValueError:
                    continue
                changed = False
                with self._lock:
                    if self._proc is not proc:
                        break
                    # 严格校验精确 seq 匹配，禁止 seq==0 通配误杀新语音看门狗
                    if state == "SPEAKING" and seq > 0 and seq == self._speak_seq:
                        if not self._is_speaking:
                            self._is_speaking = True
                            changed = True
                    elif state == "IDLE" and seq > 0 and seq == self._speak_seq:
                        self._cancel_watchdog_locked()
                        if self._is_speaking:
                            self._is_speaking = False
                            changed = True
                if changed:
                    self._sync_notify_speaking()
        except Exception as exc:
            logging.debug("TTS stdout 监听线程退出: %s", exc)
        finally:
            changed_on_exit = False
            with self._lock:
                if self._proc is proc:
                    self._proc = None
                    self._cancel_watchdog_locked()
                    if self._is_speaking:
                        self._is_speaking = False
                        changed_on_exit = True
            if changed_on_exit:
                self._sync_notify_speaking()

    def _ensure_worker(self) -> bool:
        if self._proc is not None and self._proc.poll() is None:
            return True
        try:
            proc = subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    _PS_TTS_WORKER_SCRIPT,
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self._proc = proc
            t = threading.Thread(
                target=self._stdout_reader_loop,
                args=(proc,),
                daemon=True,
                name="TTSStateReader",
            )
            t.start()
            self._reader_thread = t
            self._send_raw(f"CFG|{self.rate}|{self.volume}")
            logging.info("离线中文 TTS 语音引擎已就绪 (PID=%s)", proc.pid)
            return True
        except (OSError, subprocess.SubprocessError) as exc:
            logging.error("启动 TTS 语音子进程失败: %s", exc)
            self._proc = None
            return False

    def _send_raw(self, command_line: str) -> bool:
        if self._proc and self._proc.stdin:
            try:
                self._proc.stdin.write(command_line + "\n")
                self._proc.stdin.flush()
                return True
            except (OSError, ValueError):
                self._proc = None
                return False
        return False

    def update_settings(self, enabled: bool, rate: int = 0, volume: int = 95) -> None:
        need_sync = False
        with self._lock:
            if self._shutdown:
                return
            self.enabled = enabled
            self.rate = max(-5, min(5, int(rate)))
            self.volume = max(0, min(100, int(volume)))
            if not enabled:
                self._speak_seq += 1
                self._stop_clip_locked()
                if self._proc and self._proc.poll() is None:
                    self._send_raw(f"STOP|{self._speak_seq}")
                self._cancel_watchdog_locked()
                if self._is_speaking:
                    self._is_speaking = False
                    need_sync = True
            else:
                if self._clip_sound is not None:
                    try:
                        self._clip_sound.set_volume(self.volume / 100.0)
                    except Exception:
                        pass
                if self._proc and self._proc.poll() is None:
                    self._send_raw(f"CFG|{self.rate}|{self.volume}")
        if need_sync:
            self._sync_notify_speaking()

    def speak(self, text: str, rate_override: Optional[int] = None) -> None:
        """异步播报中文语音句子（优先零延迟 ojousama 温柔声纹缓存，未命中回退 SAPI5；自动打断上一句并触发闪避）。"""
        if not text or not text.strip():
            return
        cleaned = normalize_voice_text(text)
        need_sync = False
        clip_path: Optional[str] = None
        seq = 0
        target_rate = 0

        with self._lock:
            if not self.enabled or self._shutdown:
                return
            target_rate = (
                max(-5, min(5, int(rate_override)))
                if rate_override is not None
                else self.rate
            )
            clip_path = self._resolve_cached_clip(cleaned, target_rate)
            self._speak_seq += 1
            seq = self._speak_seq
            self._stop_clip_locked()
            if self._proc and self._proc.poll() is None:
                self._send_raw(f"STOP|{seq}")

            if clip_path is not None:
                # 抢先进入 speaking 状态并压低背景乐，音频解码放到锁外避免阻塞 UI/stop()
                self._is_speaking = True
                self._arm_watchdog_locked(seq, len(cleaned))
                need_sync = True
            else:
                need_sync = self._speak_via_sapi_locked(seq, cleaned, target_rate)

        if need_sync:
            self._sync_notify_speaking()

        if clip_path is None:
            return

        # 锁外加载并播放预合成 ojousama 音轨；若加载期间已被新 speak()/stop()/shutdown()/看门狗抢占则安全丢弃
        fallback_sync = False
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            snd = pygame.mixer.Sound(clip_path)
            dur_sec = max(0.15, float(snd.get_length()))
            with self._lock:
                if (
                    self._speak_seq != seq
                    or not self.enabled
                    or self._shutdown
                    or not self._is_speaking
                ):
                    return
                # 预留并独占 Channel(0) 给语音播报，避免抢占或污染 MeditationBlindBoxPlayer 的 SDL 通道
                if pygame.mixer.get_num_channels() >= 2:
                    pygame.mixer.set_reserved(1)
                    ch = pygame.mixer.Channel(0)
                else:
                    ch = pygame.mixer.find_channel(False) or pygame.mixer.find_channel(True)
                if ch is None:
                    raise RuntimeError("No available pygame mixer channel")
                ch.set_volume(1.0)
                snd.set_volume(self.volume / 100.0)
                ch.play(snd)
                self._clip_channel = ch
                self._clip_sound = snd
                self._arm_watchdog_locked(seq, len(cleaned), duration_hint=dur_sec)
            threading.Thread(
                target=self._clip_monitor_loop,
                args=(seq, ch, snd, dur_sec),
                daemon=True,
                name="VoiceClipMonitor",
            ).start()
            return
        except Exception as exc:
            logging.warning("预合成声纹播放失败 (%s)，自动回退系统 TTS: %s", os.path.basename(clip_path), exc)
            with self._lock:
                if (
                    self._speak_seq != seq
                    or not self.enabled
                    or self._shutdown
                    or not self._is_speaking
                ):
                    return
                fallback_sync = self._speak_via_sapi_locked(seq, cleaned, target_rate)
        if fallback_sync:
            self._sync_notify_speaking()

    def stop(self) -> None:
        """立即中断正在进行的语音播报并释放背景音闪避。"""
        need_sync = False
        with self._lock:
            self._speak_seq += 1
            self._cancel_watchdog_locked()
            self._stop_clip_locked()
            if self._proc and self._proc.poll() is None:
                self._send_raw(f"STOP|{self._speak_seq}")
            if self._is_speaking:
                self._is_speaking = False
                need_sync = True
        if need_sync:
            self._sync_notify_speaking()

    def shutdown(self) -> None:
        """应用退出时优雅销毁 TTS 守护进程与缓存音轨（锁外等待进程回收，避免阻塞其他线程）。"""
        proc = None
        need_sync = False
        with self._lock:
            self._shutdown = True
            self._speak_seq += 1
            self._cancel_watchdog_locked()
            self._stop_clip_locked()
            proc = self._proc
            if proc and proc.poll() is None:
                self._send_raw("EXIT")
            self._proc = None
            if self._is_speaking:
                self._is_speaking = False
                need_sync = True
        if proc is not None and proc.poll() is None:
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
        if need_sync:
            self._sync_notify_speaking()


class BgmPlayer:
    """日间盲盒原声 + 午休轻颂钵 + 晚间 Delta 颂钵循环播放器（内置广播级 Audio Ducking 平滑闪避）。"""

    def __init__(
        self,
        enabled: bool = True,
        volume: float = 0.18,
        custom_path: Optional[str] = None,
        surprise_dir: Optional[str] = None,
        sleep_ambient_path: Optional[str] = None,
        sleep_ambient_volume: float = 0.24,
        duck_ratio: float = 0.18,
    ):
        self.enabled = enabled
        self.volume = max(0.0, min(1.0, float(volume)))
        self.sleep_ambient_volume = max(0.0, min(1.0, float(sleep_ambient_volume)))
        self.duck_ratio = max(0.05, min(0.5, float(duck_ratio)))
        self._ready = False
        self._lock = threading.Lock()
        self._sleep_loop_active = False
        self._sleep_gen: int = 0
        self._sleep_fade_timer: Optional[threading.Timer] = None
        self._active_base_volume: float = self.volume
        self._ducked: bool = False
        self._current_effective_volume: float = self.volume
        self._ramp_gen: int = 0
        self.surprise_dir = surprise_dir
        self._surprise_bag: List[str] = []
        self._last_played_path: Optional[str] = None
        self.current_track_name: str = ""
        self.bgm_path = self._resolve_music_path(custom_path)
        self.sleep_ambient_path = self._resolve_sleep_ambient_path(sleep_ambient_path)
        self._init_mixer()

    def _effective_target_volume_locked(self) -> float:
        return self._active_base_volume * (self.duck_ratio if self._ducked else 1.0)

    def _apply_mixer_volume_locked(self, vol: float) -> None:
        clamped = max(0.0, min(1.0, float(vol)))
        self._current_effective_volume = clamped
        if not self._ready:
            return
        try:
            import pygame
            pygame.mixer.music.set_volume(clamped)
        except Exception:
            pass

    def _start_volume_ramp_locked(self, target_vol: float, duration_ms: int) -> None:
        self._ramp_gen += 1
        gen = self._ramp_gen
        start_vol = self._current_effective_volume
        target = max(0.0, min(1.0, float(target_vol)))
        if duration_ms <= 20 or abs(target - start_vol) < 0.005 or not self._ready:
            self._apply_mixer_volume_locked(target)
            return

        steps = max(4, min(16, int(duration_ms // 25)))
        step_sleep = (duration_ms / 1000.0) / float(steps)

        def _ramp_worker() -> None:
            for idx in range(1, steps + 1):
                time.sleep(step_sleep)
                with self._lock:
                    if self._ramp_gen != gen:
                        return
                    v = start_vol + (target - start_vol) * (idx / float(steps))
                    self._apply_mixer_volume_locked(v)

        threading.Thread(target=_ramp_worker, daemon=True, name="BgmDuckRamp").start()

    def set_ducked(self, ducked: bool) -> None:
        """语音闪避开关：教练开口时 100ms 快压背景乐至 18%，说完 480ms 丝滑回升。"""
        with self._lock:
            flag = bool(ducked)
            if self._ducked == flag:
                return
            self._ducked = flag
            target = self._effective_target_volume_locked()
            self._start_volume_ramp_locked(target, duration_ms=100 if flag else 480)

    def is_ducked(self) -> bool:
        with self._lock:
            return self._ducked

    def set_daytime_volume(self, new_volume: float) -> float:
        """实时调整日间原声音量并同步生效。"""
        with self._lock:
            self.volume = max(0.04, min(0.60, float(new_volume)))
            if not self._sleep_loop_active:
                self._active_base_volume = self.volume
                self._start_volume_ramp_locked(self._effective_target_volume_locked(), duration_ms=80)
            return self.volume

    def adjust_daytime_volume(self, delta: float) -> float:
        return self.set_daytime_volume(self.volume + delta)

    def _collect_daytime_tracks(self) -> List[str]:
        """收集日间盲盒曲库（优先用户奇幻史诗目录 + 内置 assets/audio，严禁混入 sleep_audio）。"""
        tracks: List[str] = []
        seen = set()
        for folder in (self.surprise_dir, os.path.join(ASSETS_DIR, "audio")):
            if not folder or not os.path.isdir(folder):
                continue
            try:
                for fname in sorted(os.listdir(folder)):
                    if fname.lower().endswith((".mp3", ".wav", ".ogg")):
                        full = os.path.join(folder, fname)
                        if os.path.isfile(full) and full not in seen:
                            seen.add(full)
                            tracks.append(full)
            except OSError:
                continue
        if not tracks and self.bgm_path and os.path.exists(self.bgm_path):
            tracks.append(self.bgm_path)
        return tracks

    def _draw_next_surprise_track_locked(self) -> Optional[str]:
        """Fisher-Yates 洗牌袋抽取：一整轮全部听完前绝不重样，次次开盲盒都有新鲜感。"""
        if not self._surprise_bag:
            pool = self._collect_daytime_tracks()
            if not pool:
                return None
            random.shuffle(pool)
            if len(pool) > 1 and self._last_played_path and pool[0] == self._last_played_path:
                pool.append(pool.pop(0))
            self._surprise_bag = pool
        picked = self._surprise_bag.pop(0)
        self._last_played_path = picked
        return picked

    def _resolve_music_path(self, custom_path: Optional[str]) -> Optional[str]:
        if custom_path and os.path.exists(custom_path):
            return custom_path
        audio_dir = os.path.join(ASSETS_DIR, "audio")
        if os.path.isdir(audio_dir):
            for fname in sorted(os.listdir(audio_dir)):
                if fname.lower().endswith((".mp3", ".wav")):
                    return os.path.join(audio_dir, fname)
        fallback = os.path.join(ASSETS_DIR, "default_music.wav")
        return fallback if os.path.exists(fallback) else None

    def _resolve_sleep_ambient_path(self, custom_path: Optional[str]) -> Optional[str]:
        if custom_path and os.path.exists(custom_path):
            return custom_path
        sleep_dir = os.path.join(ASSETS_DIR, "sleep_audio")
        if os.path.isdir(sleep_dir):
            for fname in sorted(os.listdir(sleep_dir)):
                if fname.lower().endswith((".mp3", ".wav", ".ogg")):
                    return os.path.join(sleep_dir, fname)
        return None

    def _init_mixer(self) -> None:
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            self._ready = True
        except Exception as exc:
            logging.warning("Pygame 音频初始化跳过: %s", exc)
            self._ready = False

    def _cancel_sleep_timer_locked(self) -> None:
        self._sleep_gen += 1
        if self._sleep_fade_timer is not None:
            try:
                self._sleep_fade_timer.cancel()
            except Exception:
                pass
            self._sleep_fade_timer = None

    def is_sleep_ambient_playing(self) -> bool:
        with self._lock:
            if not self._sleep_loop_active or not self._ready:
                return False
            try:
                import pygame
                busy = bool(pygame.mixer.music.get_busy())
                if not busy:
                    self._sleep_loop_active = False
                return busy
            except Exception:
                return False

    def play_sleep_ambient_loop(
        self,
        auto_stop_minutes: int = 75,
        volume: Optional[float] = None,
    ) -> bool:
        """21:00 脱屏着陆或午休小憩循环播放低音量 Delta 颂钵，带代数令牌防旧定时器误停。"""
        with self._lock:
            if not self.enabled or not self._ready or not self.sleep_ambient_path or not os.path.exists(self.sleep_ambient_path):
                return False
            try:
                import pygame
                self._cancel_sleep_timer_locked()
                gen = self._sleep_gen
                vol = self.sleep_ambient_volume if volume is None else max(0.0, min(1.0, float(volume)))
                self._active_base_volume = vol
                self._ramp_gen += 1
                pygame.mixer.music.load(self.sleep_ambient_path)
                self._apply_mixer_volume_locked(self._effective_target_volume_locked())
                pygame.mixer.music.play(-1)
                self._sleep_loop_active = True
                if auto_stop_minutes > 0:
                    timer = threading.Timer(
                        float(auto_stop_minutes) * 60.0,
                        self.stop_sleep_ambient,
                        kwargs={"fade_ms": 4000, "expected_gen": gen},
                    )
                    timer.daemon = True
                    timer.start()
                    self._sleep_fade_timer = timer
                logging.info(
                    "已启动 Delta 颂钵循环外放: %s (基准音量=%.2f, %d分钟后自动淡出)",
                    os.path.basename(self.sleep_ambient_path),
                    vol,
                    auto_stop_minutes,
                )
                return True
            except Exception as exc:
                logging.warning("Delta 颂钵循环播放失败: %s", exc)
                self._sleep_loop_active = False
                return False

    def play_nap_ambient(self, duration_minutes: int = 20, volume: float = 0.16) -> bool:
        """午休 20 分钟专享轻柔颂钵底噪（比夜间更轻，到点前提前淡出迎接唤醒语音）。"""
        return self.play_sleep_ambient_loop(auto_stop_minutes=max(1, int(duration_minutes)), volume=volume)

    def ramp_sleep_ambient_to_silence(
        self,
        hold_sec: float = 150.0,
        fade_sec: float = 210.0,
        peak_volume: float = 0.18,
        swell_sec: float = 4.0,
    ) -> bool:
        """冥想人声播毕后的午休声景过渡：先柔和上浮至温润音乐 ➔ 稳稳托底 hold_sec ➔ 极慢淡出至彻底静音。"""
        with self._lock:
            if not self.enabled or not self._sleep_loop_active:
                return False
            gen = self._sleep_gen
            start_vol = max(0.0, float(self._active_base_volume))
            target_peak = max(0.02, min(0.5, float(peak_volume)))
            swell_s = max(0.0, float(swell_sec))
            hold_s = max(0.0, float(hold_sec))
            fade_s = max(0.5, float(fade_sec))

        def _envelope_worker() -> None:
            step = 0.25 if (swell_s + hold_s + fade_s) > 10.0 else 0.05

            def _apply_if_current(vol: float) -> bool:
                with self._lock:
                    if self._sleep_gen != gen or not self._sleep_loop_active:
                        return False
                    self._active_base_volume = max(0.0, vol)
                    if self._ready:
                        self._apply_mixer_volume_locked(self._effective_target_volume_locked())
                    return True

            # 1. 轻柔上浮至温润音乐音量
            if swell_s > 0.0:
                steps = max(1, int(round(swell_s / step)))
                for i in range(1, steps + 1):
                    v = start_vol + (target_peak - start_vol) * (i / float(steps))
                    if not _apply_if_current(v):
                        return
                    time.sleep(step)
            else:
                if not _apply_if_current(target_peak):
                    return

            # 2. 温润音乐稳稳托底陪伴进入浅睡
            rem_hold = hold_s
            while rem_hold > 0.0:
                with self._lock:
                    if self._sleep_gen != gen or not self._sleep_loop_active:
                        return
                dt = min(step, rem_hold)
                time.sleep(dt)
                rem_hold -= dt

            # 3. 极慢指数曲线淡出至彻底静音，绝不突兀切断
            fade_steps = max(1, int(round(fade_s / step)))
            for i in range(1, fade_steps + 1):
                prog = i / float(fade_steps)
                v = target_peak * ((1.0 - prog) ** 1.6)
                if not _apply_if_current(v):
                    return
                time.sleep(step)

            # 4. 彻底静音停播
            with self._lock:
                if self._sleep_gen != gen or not self._sleep_loop_active:
                    return
                self._active_base_volume = 0.0
                self._sleep_loop_active = False
                if self._ready:
                    try:
                        import pygame
                        pygame.mixer.music.set_volume(0.0)
                        if pygame.mixer.music.get_busy():
                            pygame.mixer.music.stop()
                    except Exception:
                        pass
                logging.info("午休过渡音乐已缓慢淡出至彻底静音")

        threading.Thread(target=_envelope_worker, daemon=True, name="NapMusicFadeOut").start()
        return True

    def stop_sleep_ambient(self, fade_ms: int = 2500, expected_gen: Optional[int] = None) -> None:
        """优雅淡出停止 Delta 颂钵循环外放（支持代数校验防旧定时器竞态误停新音轨）。"""
        with self._lock:
            if expected_gen is not None and self._sleep_gen != expected_gen:
                return
            self._cancel_sleep_timer_locked()
            self._ramp_gen += 1
            was_active = self._sleep_loop_active
            self._sleep_loop_active = False
            if not self._ready or not was_active:
                return
            try:
                import pygame
                if pygame.mixer.music.get_busy():
                    pygame.mixer.music.fadeout(max(200, int(fade_ms)))
                logging.info("Delta 颂钵循环外放已淡出停止")
            except Exception:
                pass

    def play_soft_chime(self) -> str:
        """抽取一首不重样的奇幻原声盲盒播放，返回曲目名（自动遵循当前语音闪避态）。"""
        with self._lock:
            if not self.enabled or not self._ready:
                self.current_track_name = ""
                return ""
            self._cancel_sleep_timer_locked()
            self._sleep_loop_active = False
            self._active_base_volume = self.volume
            self._ramp_gen += 1
            import pygame

            for _ in range(3):
                track = self._draw_next_surprise_track_locked()
                if not track or not os.path.exists(track):
                    continue
                try:
                    pygame.mixer.music.load(track)
                    self._apply_mixer_volume_locked(self._effective_target_volume_locked())
                    pygame.mixer.music.play(0)
                    name = os.path.splitext(os.path.basename(track))[0]
                    self.current_track_name = name
                    logging.info("日间盲盒原声播放: %s", name)
                    return name
                except Exception as exc:
                    logging.debug("背景音播放跳过(%s): %s", track, exc)
            self.current_track_name = ""
            return ""

    def stop(self) -> None:
        with self._lock:
            self._cancel_sleep_timer_locked()
            self._sleep_loop_active = False
            self._ramp_gen += 1
            if not self._ready:
                return
            try:
                import pygame
                if pygame.mixer.music.get_busy():
                    pygame.mixer.music.fadeout(400)
            except Exception:
                pass
