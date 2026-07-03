"""
Embedded video player widget using imageio + Pillow + pygame audio.
Video frames rendered in Tkinter Canvas; audio via pygame.mixer (independent channel).
"""
import tkinter as tk
import logging
import threading
import queue
import os

_imageio = None
_PIL_Image = None
_PIL_ImageTk = None
_pygame_mixer = None


def _get_deps():
    global _imageio, _PIL_Image, _PIL_ImageTk, _pygame_mixer
    if _imageio is None:
        import imageio
        from PIL import Image, ImageTk
        import pygame.mixer
        _imageio = imageio
        _PIL_Image = Image
        _PIL_ImageTk = ImageTk
        _pygame_mixer = pygame.mixer
    return _imageio, _PIL_Image, _PIL_ImageTk, _pygame_mixer


def _get_screen_size(root_win):
    """Get 80% of screen size from any ancestor Tk window."""
    try:
        # Walk up to root window to get real screen dimensions
        top = root_win
        while top.winfo_parent():
            top = top._nametowidget(top.winfo_parent())
        sw = top.winfo_screenwidth()
        sh = top.winfo_screenheight()
        return int(sw * 0.80), int(sh * 0.80)
    except Exception:
        return 1280, 720


class VideoPlayer(tk.Frame):
    """Embeddable video player with audio via pygame dedicated channel.

    Audio uses a reserved Channel (3) so it never conflicts with
    AudioManager's pygame.mixer.music stream.
    """

    _AUDIO_CHANNEL = 3  # reserved channel for video audio

    def __init__(self, parent, video_path=None, on_end=None, bg="black"):
        super().__init__(parent, bg=bg)

        self.video_path = video_path
        self.on_end = on_end

        self._reader = None
        self._playing = False
        self._paused = False
        self._closed = False
        self._photo = None
        self._job_id = None
        self._thread = None
        self._frame_queue = queue.Queue(maxsize=4)
        self._audio_loaded = False
        self._audio_sound = None
        self._audio_channel = None

        # Query 80% of screen as target size (used for image resizing)
        self._target_width, self._target_height = _get_screen_size(parent)
        self._width = self._target_width  # Will be updated to actual canvas size
        self._height = self._target_height

        # Canvas: no fixed size, will expand to fill parent
        self.canvas = tk.Canvas(
            self,
            bg=bg,
            highlightthickness=0,
            cursor="none",
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        # Update _width/_height after canvas is packed
        self._update_canvas_size()

        # Loading placeholder
        self._placeholder_id = None

        if video_path and os.path.exists(video_path):
            self.load(video_path)
        else:
            logging.warning(f"VideoPlayer: file not found {video_path}")

        # Bind resize event to update canvas dimensions
        self.bind("<Configure>", self._on_resize)

    def _update_canvas_size(self):
        """Update canvas size after packing."""
        self.canvas.update_idletasks()
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if cw > 1 and ch > 1:
            self._width = cw
            self._height = ch
            # Show loading text
            if self._placeholder_id is None:
                self._placeholder_id = self.canvas.create_text(
                    self._width // 2, self._height // 2,
                    text="🎬",
                    fill="#64748b",
                    font=("Arial", 48),
                    anchor="center",
                )

    def _on_resize(self, event):
        """Update canvas dimensions when window resizes."""
        if event.width > 1 and event.height > 1:
            self._width = event.width
            self._height = event.height

    # ── Public API ─────────────────────────────────────────────────────────────

    def load(self, path):
        if not os.path.exists(path):
            logging.warning(f"VideoPlayer.load: file not found {path}")
            return False
        self.video_path = path
        # 预热：提前导入依赖库，消除播放时的首次导入延迟
        try:
            _get_deps()
            logging.info(f"VideoPlayer.loaded: {path}")
        except Exception as e:
            logging.warning(f"VideoPlayer.load warmup failed: {e}")
        return True

    def play(self):
        if self._playing:
            self._paused = False
            self._resume_audio()
            return
        if not self.video_path:
            return
        self._playing = True
        self._paused = False
        self._closed = False

        # Update canvas size before starting
        self.update_idletasks()
        self.update()
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if cw > 1 and ch > 1:
            self._width = cw
            self._height = ch
            logging.info(f"VideoPlayer: canvas size updated to {cw}x{ch}")

        self._thread = threading.Thread(target=self._play_thread, daemon=True)
        self._thread.start()
        self._schedule_frame()

    def pause(self):
        self._paused = True
        self._pause_audio()

    def stop(self):
        self._playing = False
        self._closed = True
        self._stop_audio()
        if self._job_id:
            try:
                self.after_cancel(self._job_id)
            except Exception:
                pass
            self._job_id = None

    def destroy(self):
        self.stop()
        super().destroy()

    # ── Audio helpers ──────────────────────────────────────────────────────────

    def _init_audio(self):
        """Load video's audio using imageio-ffmpeg and play via pygame Channel."""
        if self._audio_loaded:
            return
        try:
            _, _, _, mixer = _get_deps()
            import imageio_ffmpeg as ffmpeg

            # Initialize mixer if not already done
            try:
                mixer.init()
            except Exception:
                pass  # Already initialized

            mixer.set_reserved(self._AUDIO_CHANNEL)
            self._audio_channel = mixer.Channel(self._AUDIO_CHANNEL)

            # Build a temp WAV via ffmpeg
            import tempfile, subprocess, struct, wave, io

            try:
                # Try loading directly as Sound (works for MP3/OGG/WAV)
                self._audio_sound = mixer.Sound(self.video_path)
                self._audio_channel.play(self._audio_sound)
                self._audio_loaded = True
                logging.info("VideoPlayer: audio started (direct load)")
                return
            except Exception:
                pass

            # Fallback: convert to WAV via imageio-ffmpeg pipeline
            try:
                import subprocess, tempfile, os as _os
                tmp_wav = tempfile.mktemp(suffix=".wav")

                ffmpeg_path = ffmpeg.get_ffmpeg_exe()
                cmd = [
                    ffmpeg_path,
                    "-y", "-i", self.video_path,
                    "-vn", "-acodec", "pcm_s16le",
                    "-ar", "44100", "-ac", "2",
                    tmp_wav,
                ]
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    timeout=30,
                )
                if result.returncode == 0 and _os.path.exists(tmp_wav):
                    self._audio_sound = mixer.Sound(tmp_wav)
                    self._audio_channel.play(self._audio_sound)
                    self._audio_loaded = True
                    logging.info("VideoPlayer: audio started (ffmpeg WAV convert)")
                    # Schedule temp file cleanup
                    try:
                        _os.remove(tmp_wav)
                    except Exception:
                        pass
                    return
            except Exception as e:
                logging.warning(f"VideoPlayer: ffmpeg audio convert failed: {e}")

            logging.info("VideoPlayer: no audio available, video-only mode")
        except Exception as e:
            logging.warning(f"VideoPlayer: audio init failed: {e}")

    def _pause_audio(self):
        if self._audio_channel:
            try:
                self._audio_channel.pause()
            except Exception:
                pass

    def _resume_audio(self):
        if self._audio_channel:
            try:
                self._audio_channel.unpause()
            except Exception:
                pass

    def _stop_audio(self):
        if self._audio_channel:
            try:
                self._audio_channel.stop()
            except Exception:
                pass

    # ── Internal ───────────────────────────────────────────────────────────────

    def _play_thread(self):
        """Background thread: decode frames; start audio on first frame."""
        import time as _time
        t0 = _time.time()
        try:
            logging.info(f"VideoPlayer._play_thread: starting with {self.video_path}")
            io, Image, ImageTk, _ = _get_deps()
            t1 = _time.time()
            logging.info(f"VideoPlayer._play_thread: deps loaded in {t1-t0:.3f}s")
            reader = io.get_reader(self.video_path)
            t2 = _time.time()
            logging.info(f"VideoPlayer._play_thread: reader opened in {t2-t1:.3f}s")
            self._reader = reader

            fps = reader.get_meta_data().get("fps", 30)
            frame_duration = 1.0 / fps

            def start_audio():
                if not self._closed:
                    self._init_audio()
            self.after_idle(start_audio)

            frame_count = 0

            while self._playing and not self._closed:
                if self._paused:
                    _time.sleep(0.05)
                    continue

                try:
                    frame = reader.get_next_data()
                except StopIteration:
                    logging.info("VideoPlayer: video ended")
                    self._playing = False
                    self._stop_audio()
                    self.after_idle(self._on_video_end)
                    break

                # Debug: log first frame attempt
                if frame_count == 0:
                    logging.info(f"Frame 0: got frame shape={frame.shape}, creating PhotoImage...")

                t3 = _time.time()
                img = Image.fromarray(frame)
                t4 = _time.time()
                img = img.resize((self._width, self._height), Image.LANCZOS)
                t5 = _time.time()
                photo = ImageTk.PhotoImage(img)
                t6 = _time.time()
                if frame_count == 0:
                    logging.info(f"Frame 0: timings - fromarray={t4-t3:.3f}s resize={t5-t4:.3f}s PhotoImage={t6-t5:.3f}s")

                if frame_count == 0:
                    logging.info(f"Frame 0: PhotoImage created, queuing...")

                try:
                    self._frame_queue.put_nowait((photo, frame_count))
                    if frame_count == 0:
                        logging.info(f"Frame 0: queued successfully, queue_size=1")
                except queue.Full:
                    try:
                        self._frame_queue.get_nowait()
                        self._frame_queue.put_nowait((photo, frame_count))
                    except queue.Empty:
                        pass

                frame_count += 1
                _time.sleep(frame_duration * 0.92)

            reader.close()
        except Exception as e:
            logging.error(f"VideoPlayer thread error: {e}", exc_info=True)
            self._stop_audio()
            self.after_idle(self._on_video_error, str(e))

    def _schedule_frame(self):
        """Pump frames from queue to canvas (runs on main thread)."""
        if self._closed:
            return
        try:
            photo, frame_count = self._frame_queue.get_nowait()
            self._photo = photo  # keep reference alive

            if self._placeholder_id:
                self.canvas.delete(self._placeholder_id)
                self._placeholder_id = None

            self.canvas.delete("all")
            img_id = self.canvas.create_image(
                self._width // 2, self._height // 2,
                image=photo, anchor="center",
            )

            # Debug: log first few frames
            if frame_count < 3:
                logging.info(f"Frame {frame_count}: canvas {self._width}x{self._height}, image_id={img_id}")

            self.canvas.update_idletasks()
        except queue.Empty:
            if self._playing:
                logging.debug("Frame queue empty, waiting...")
            pass

        if self._playing:
            self._job_id = self.after(16, self._schedule_frame)

    def _on_video_end(self):
        if self.on_end:
            self.on_end()

    def _on_video_error(self, msg):
        self.canvas.delete("all")
        self.canvas.create_text(
            self._width // 2, self._height // 2,
            text=f"视频播放失败\n{msg}",
            fill="#ef4444",
            font=("Microsoft YaHei UI", 16),
            anchor="center",
        )
