"""Qt preview engine for timeline-accurate multi-track raw frames.

FFmpeg decoding runs in QThread workers with bounded stdout reads. The GUI only
receives QImage frames and never waits on a subprocess. Decoded frames are held
in a bounded LRU cache keyed by timeline revision, frame and preview mode.
"""

from __future__ import annotations

import math
from collections import deque
from functools import partial
from typing import Any, Callable, Dict, Optional, Tuple

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from src.core.preview_audio import (
    DEFAULT_CHANNELS,
    DEFAULT_SAMPLE_RATE,
    PcmStreamBuffer,
    audio_segments,
    build_preview_audio_command,
)
from src.core.preview_cache import PreviewFrameCache, preview_frame_key
from src.core.preview_command import (
    PreviewCommand,
    auto_preview_mode,
    build_composed_preview_command,
    normalize_mode,
    preview_dimensions,
)
from src.core.ffmpeg_runner import no_window_creationflags, wait_bounded
from src.core.preview_pacing import FramePacer
from src.core.preview_timeline import map_frame, timeline_revision
from src.core.timeline_ops import ms_from_frame
from src.core.undo import TimelineState
from src.ui.colors import active_palette

SEEK_THROTTLE_MS = 12

# Bounded QThread waits on the shutdown path: no single wait exceeds 3 s,
# so closing the app never hangs on a stuck preview worker.
WORKER_WAIT_MS = 2000
WORKER_TERMINATE_WAIT_MS = 1000


class FrameDisplayWidget(QWidget):
    """Minimal QImage sink used by the Program Monitor."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._image = QImage()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(160, 90)
        self.setObjectName("preview_frame")

    def set_frame(self, image: QImage) -> None:
        self._image = QImage(image)
        self.update()

    def clear(self) -> None:
        self._image = QImage()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(active_palette()["preview-black"]))
        if self._image.isNull():
            return
        scaled = self._image.scaled(
            self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        origin_x = (self.width() - scaled.width()) // 2
        origin_y = (self.height() - scaled.height()) // 2
        painter.drawImage(origin_x, origin_y, scaled)


class PreviewDecodeWorker(QThread):
    """Decode bounded raw RGB24 frames from one FFmpeg process."""

    frame_ready = Signal(int, int, object)
    job_finished = Signal(int, bool, str, int)

    def __init__(
        self,
        command: PreviewCommand,
        generation: int,
        fps: float,
        start_frame: int,
        frame_limit: Optional[int] = None,
        pacing: bool = True,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.command = command
        self.generation = generation
        self.fps = fps
        self.start_frame = start_frame
        self.frame_limit = frame_limit
        self.pacing = pacing
        self._cancelled = False
        self._process = None

    def cancel(self) -> None:
        self._cancelled = True
        process = self._process
        if process is not None and process.poll() is None:
            process.terminate()

    def _wait_until(self, seconds: float) -> bool:
        """Sleep in short slices so cancellation stays responsive."""
        import time

        end = time.monotonic() + max(0.0, seconds)
        while not self._cancelled:
            remaining = end - time.monotonic()
            if remaining <= 0:
                return False
            time.sleep(min(remaining, 0.05))
        return True

    def run(self) -> None:
        import subprocess
        import time

        emitted = 0
        success = False
        message = ""
        process = None
        cap = self.frame_limit
        pacer = FramePacer(self.fps) if self.pacing else None
        index = 0
        try:
            process = subprocess.Popen(
                self.command.argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                creationflags=no_window_creationflags(),
            )
            self._process = process
            assert process.stdout is not None
            frame_size = self.command.frame_size
            while not self._cancelled and (cap is None or emitted < cap):
                chunks = bytearray()
                while len(chunks) < frame_size and not self._cancelled:
                    chunk = process.stdout.read(frame_size - len(chunks))
                    if not chunk:
                        break
                    chunks.extend(chunk)
                if len(chunks) < frame_size:
                    break
                if pacer is not None:
                    sleep, drop, index = pacer.schedule(time.monotonic())
                    if sleep and self._wait_until(sleep):
                        break
                    if drop:
                        continue
                else:
                    index = emitted
                self.frame_ready.emit(self.generation, index, bytes(chunks))
                emitted += 1
            if process.poll() is None:
                process.terminate()
            wait_bounded(process)
            stderr = b""
            if process.stderr is not None:
                stderr = process.stderr.read()
            returncode = process.returncode or 0
            success = self._cancelled or emitted > 0 or returncode == 0
            message = stderr.decode("utf-8", "replace")[-500:]
        except Exception as exc:
            success = False
            message = str(exc)
            if process is not None and process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
                wait_bounded(process)
        finally:
            if process is not None:
                if process.stdout is not None:
                    process.stdout.close()
                if process.stderr is not None:
                    process.stderr.close()
        self.job_finished.emit(self.generation, success, message, emitted)


class PreviewAudioWorker(QThread):
    """Probe, mix and stream one preview audio window off the GUI thread."""

    no_audio = Signal(int)

    def __init__(
        self,
        state,
        position_ms: int,
        fps: float,
        window_ms: int,
        track_types,
        ffprobe_bin: str,
        ffmpeg_bin: str,
        defaults,
        buffer,
        generation: int,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.position_ms = int(position_ms)
        self.fps = float(fps)
        self.window_ms = int(window_ms)
        self.track_types = dict(track_types or {})
        self.ffprobe_bin = str(ffprobe_bin)
        self.ffmpeg_bin = str(ffmpeg_bin)
        self.defaults = dict(defaults or {})
        self.buffer = buffer
        self.generation = generation
        self._cancelled = False
        self._process = None

    def cancel(self) -> None:
        self._cancelled = True
        process = self._process
        if process is not None and process.poll() is None:
            process.terminate()

    def run(self) -> None:
        import subprocess

        process = None
        try:
            segments, _warnings = audio_segments(
                self.state,
                self.position_ms,
                self.fps,
                self.window_ms,
                self.track_types,
                self.ffprobe_bin,
                defaults=self.defaults,
            )
            if not segments:
                self.no_audio.emit(self.generation)
                return
            command = build_preview_audio_command(
                segments, self.window_ms, self.ffmpeg_bin
            )
            process = subprocess.Popen(
                command.argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=no_window_creationflags(),
            )
            self._process = process
            assert process.stdout is not None
            while not self._cancelled:
                chunk = process.stdout.read(65536)
                if not chunk:
                    break
                if not self.buffer.write(chunk):
                    break
            if process.poll() is None:
                process.terminate()
            wait_bounded(process)
        except Exception:
            if process is not None and process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
                wait_bounded(process)
        finally:
            if process is not None and process.stdout is not None:
                process.stdout.close()
            self.buffer.close()


class PreviewEngine(QObject):
    """Owns timeline preview playback and hands QImage frames to the GUI."""

    frame_ready = Signal(object)
    position_changed = Signal(int)
    error = Signal(str)
    playing_changed = Signal(bool)
    mode_changed = Signal(str)
    # Phase 2: live per-channel PCM peaks (linear 0..1) tapped from the
    # exact bytes written to the audio sink; (0.0, 0.0) when audio stops.
    audio_level_changed = Signal(float, float)

    def __init__(
        self,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        fps: float = 30.0,
        resolution: str = "1920x1080",
        cache_bytes: int = 192 * 1024 * 1024,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.ffmpeg_bin = str(ffmpeg_bin)
        self.ffprobe_bin = str(ffprobe_bin)
        self._fps = self._normalise_fps(fps, 30.0)
        self._resolution = str(resolution or "1920x1080")
        self._mode = auto_preview_mode(self._resolution)
        self._explicit_mode = False
        self._pending = deque(maxlen=3)
        self._dropped_frames = 0
        self._display_timer = QTimer(self)
        self._display_timer.timeout.connect(self._drain_pending)
        self._frame = 0
        self._display_frame = 0
        self._duration_frames = 0
        self._generation = 0
        self._seek_token = 0
        self._worker: Optional[PreviewDecodeWorker] = None
        self._playing = False
        self._ended = False
        self._state_provider: Optional[Callable[[], Optional[Dict[str, Any]]]] = None
        self._cache = PreviewFrameCache(cache_bytes)
        self._context: Optional[Tuple[str, int, int, str, Dict[str, str]]] = None
        self._audio_worker: Optional[PreviewAudioWorker] = None
        self._audio_generation = 0
        self._audio_stream: Optional[PcmStreamBuffer] = None
        self._audio_sink = None
        self._audio_io = None
        self._audio_timer = QTimer(self)
        self._audio_timer.setInterval(20)
        self._audio_timer.timeout.connect(self._pump_audio)
        # Phase 3 J/K/L shuttle: rates other than 0/1 step frame-by-frame
        # (single seeks, audio off) — the decode worker has no native
        # reverse playback, so stepping is the genuine mechanism.
        self._shuttle_rate = 0.0
        self._shuttle_timer = QTimer(self)
        self._shuttle_timer.timeout.connect(self._shuttle_tick)

    def set_state_provider(self, provider: Callable[[], Optional[Dict[str, Any]]]) -> None:
        self._state_provider = provider

    @staticmethod
    def _normalise_fps(value: Any, fallback: float) -> float:
        """Reject absurd frame rates; Signal(int) positions are 32-bit."""
        try:
            rate = float(value)
        except (TypeError, ValueError):
            return fallback
        if not math.isfinite(rate) or not 1.0 <= rate <= 240.0:
            return fallback
        return rate

    def _refresh_auto_mode(self, resolution: str) -> bool:
        """Adopt the scaled default mode for ``resolution`` when the user
        has not explicitly chosen one; emits ``mode_changed`` on change."""
        if self._explicit_mode:
            return False
        new_mode = auto_preview_mode(resolution)
        if new_mode == self._mode:
            return False
        self._mode = new_mode
        self.mode_changed.emit(new_mode)
        return True

    def set_project(self, fps: float, resolution: str) -> None:
        rate = self._normalise_fps(fps, self._fps)
        if rate != self._fps or str(resolution) != self._resolution:
            self._fps = rate
            self._resolution = str(resolution or self._resolution)
            self._refresh_auto_mode(self._resolution)
            self.invalidate_cache()

    def set_bins(self, ffmpeg_bin: str, ffprobe_bin: str) -> None:
        self.ffmpeg_bin = str(ffmpeg_bin)
        self.ffprobe_bin = str(ffprobe_bin)

    def set_mode(self, mode: str) -> None:
        mode = normalize_mode(mode)
        self._explicit_mode = True
        if mode != self._mode:
            self._mode = mode
            self.mode_changed.emit(mode)
            self.invalidate_cache()

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def fps(self) -> float:
        return self._fps

    @property
    def current_frame(self) -> int:
        return self._display_frame

    @property
    def is_playing(self) -> bool:
        return self._playing

    def cache_stats(self) -> Dict[str, int]:
        stats = self._cache.stats()
        stats["dropped_frames"] = self._dropped_frames
        return stats

    def invalidate_cache(self) -> None:
        self._cache.clear()
        self._context = None
        target = self._display_frame if self._playing else self._frame
        self.seek(target)

    def _cancel_worker(self) -> None:
        self._pending.clear()
        self._display_timer.stop()
        self._generation += 1
        worker = self._worker
        if worker is not None:
            try:
                worker.frame_ready.disconnect()
                worker.job_finished.disconnect()
            except (RuntimeError, TypeError):
                pass
            worker.cancel()
            self._worker = None

    def _emit_position(self, frame: int) -> None:
        self._display_frame = max(0, int(frame))
        if self._duration_frames > 0:
            self._display_frame = min(self._display_frame, self._duration_frames)
        position_ms = ms_from_frame(self._display_frame, self._fps)
        # Signal(int) is a 32-bit C++ int; huge frames must not overflow it.
        # (Last-resort guard only: seeks/frames are clamped to the
        # timeline duration above, so this should never engage.)
        self.position_changed.emit(min(position_ms, 2147483647))

    @staticmethod
    def _channel_peaks(data: bytes, channels: int = 2) -> tuple:
        """Per-channel peaks (linear 0..1) of interleaved Int16 PCM."""
        from array import array

        usable = len(data) - (len(data) % 2)
        if usable <= 0:
            return (0.0, 0.0)
        samples = array("h")
        samples.frombytes(bytes(data[:usable]))
        if channels and channels > 1:
            peaks = []
            for channel in range(min(channels, 2)):
                chunk = samples[channel::channels]
                peaks.append((max(map(abs, chunk)) / 32768.0) if chunk else 0.0)
            while len(peaks) < 2:
                peaks.append(peaks[0] if peaks else 0.0)
            return (peaks[0], peaks[1])
        peak = (max(map(abs, samples)) / 32768.0) if samples else 0.0
        return (peak, peak)

    def _stop_audio(self, wait: bool = False) -> None:
        self.audio_level_changed.emit(0.0, 0.0)
        self._audio_timer.stop()
        self._audio_generation += 1
        worker = self._audio_worker
        self._audio_worker = None
        stream = self._audio_stream
        self._audio_stream = None
        if stream is not None:
            stream.close()
        if worker is not None:
            worker.cancel()
            if wait and not worker.wait(WORKER_WAIT_MS):
                worker.terminate()
                worker.wait(WORKER_TERMINATE_WAIT_MS)
        sink = self._audio_sink
        self._audio_sink = None
        self._audio_io = None
        if sink is not None:
            try:
                sink.stop()
            except Exception:
                pass
            sink.deleteLater()

    def _start_audio(self, frame: int, data) -> None:
        self._stop_audio()
        if data is None:
            return
        _raw, state, fps, resolution, track_types, defaults = data
        rate = fps if fps and fps > 0 else self._fps
        position_ms = ms_from_frame(frame, rate)
        sequence_end = max(
            [
                int(clip.get("start", 0)) + int(clip.get("duration", 0))
                for clip in state.clips
            ]
            or [position_ms]
        )
        window_ms = max(1, sequence_end - position_ms)
        if not self._open_audio_sink(DEFAULT_SAMPLE_RATE, DEFAULT_CHANNELS):
            return
        generation = self._audio_generation
        stream = PcmStreamBuffer()
        worker = PreviewAudioWorker(
            state,
            position_ms,
            rate,
            window_ms,
            track_types,
            self.ffprobe_bin,
            self.ffmpeg_bin,
            defaults,
            stream,
            generation,
            parent=self,
        )
        self._audio_stream = stream
        self._audio_worker = worker
        worker.no_audio.connect(partial(self._on_audio_empty, generation))
        worker.start()
        self._audio_timer.start()

    def _on_audio_empty(
        self, generation: int, empty_generation: int
    ) -> None:
        if generation != empty_generation or generation != self._audio_generation:
            return
        self._audio_timer.stop()
        sink = self._audio_sink
        self._audio_sink = None
        self._audio_io = None
        if sink is not None:
            try:
                sink.stop()
            except Exception:
                pass
            sink.deleteLater()
        self._audio_stream = None

    def _open_audio_sink(self, rate: int, channels: int) -> bool:
        try:
            from PySide6.QtMultimedia import (
                QAudioFormat,
                QAudioSink,
                QMediaDevices,
            )
        except ImportError:
            return False
        fmt = QAudioFormat()
        fmt.setSampleRate(rate)
        fmt.setChannelCount(channels)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        device = QMediaDevices.defaultAudioOutput()
        if device is None or device.isNull() or not device.isFormatSupported(fmt):
            return False
        sink = QAudioSink(device, fmt, self)
        sink.setBufferSize(max(4096, rate * channels * 2 // 5))
        io = sink.start()
        if io is None:
            sink.deleteLater()
            return False
        self._audio_sink = sink
        self._audio_io = io
        return True

    def _pump_audio(self) -> None:
        stream = self._audio_stream
        sink = self._audio_sink
        io = self._audio_io
        if stream is None or sink is None or io is None:
            return
        free = int(sink.bytesFree())
        if free <= 0:
            return
        data = stream.read(free)
        if data:
            left, right = self._channel_peaks(bytes(data), DEFAULT_CHANNELS)
            self.audio_level_changed.emit(left, right)
            io.write(data)
        if stream.closed and stream.buffered_bytes == 0:
            self._audio_timer.stop()

    def _timeline_data(self):
        provider = self._state_provider
        data = provider() if provider is not None else None
        if not data or not data.get("clips"):
            return None
        fps = self._normalise_fps(data.get("fps", self._fps), self._fps)
        resolution = str(data.get("resolution", self._resolution) or self._resolution)
        state = TimelineState(
            clips=[dict(clip) for clip in data.get("clips", [])],
            transitions=[dict(item) for item in data.get("transitions", [])],
            muted_tracks=list(data.get("muted_tracks", [])),
            solo_tracks=list(data.get("solo_tracks", [])),
            hidden_tracks=list(data.get("hidden_tracks", [])),
            subtitles=[
                dict(cue) for cue in (data.get("subtitles", []) or [])
            ],
        )
        track_types = {
            int(index): str(value)
            for index, value in dict(data.get("track_types", {})).items()
        }
        defaults = dict(data.get("defaults") or {})
        return data, state, fps, resolution, track_types, defaults

    def _update_context(
        self,
        state: TimelineState,
        fps: float,
        resolution: str,
        track_types: Dict[int, str],
        defaults: Optional[Dict[str, Any]] = None,
    ) -> None:
        # Adopt the sequence fps so position echoes and the display-timer
        # pacing stay in sync with the media (e.g. a 100 fps clip imported
        # into a 30 fps project must still play at true 1.0x).
        rate = self._normalise_fps(fps, self._fps)
        if rate != self._fps:
            self._fps = rate
            if self._display_timer.isActive():
                self._display_timer.setInterval(max(1, int(1000.0 / rate)) if rate > 0 else 33)
        self._refresh_auto_mode(resolution)
        width, height = preview_dimensions(resolution, self._mode)
        revision = timeline_revision(state, track_types, defaults)
        self._context = (revision, width, height, self._mode, dict(track_types))
        # Timeline end in frames (0 = unknown/empty): seeks and emitted
        # positions are clamped to it so a bogus huge frame can never
        # reach the timeline as a 596-hour timecode.
        end_ms = 0
        for clip in getattr(state, "clips", ()) or ():
            try:
                start = int(clip.get("start", clip.get("start_ms", 0)) or 0)
                dur = int(clip.get("duration", clip.get("duration_ms", 0)) or 0)
            except (TypeError, ValueError, AttributeError):
                continue
            end_ms = max(end_ms, start + dur)
        rate = float(fps) if fps and float(fps) > 0 else 30.0
        self._duration_frames = int(math.ceil(end_ms * rate / 1000.0)) if end_ms > 0 else 0

    def _key_for(self, frame: int) -> Optional[str]:
        if self._context is None:
            return None
        revision, width, height, mode, track_types = self._context
        return preview_frame_key(
            revision,
            frame,
            width,
            height,
            mode,
            {"track_types": track_types},
        )

    def _emit_bytes(self, raw: bytes) -> None:
        if self._context is None:
            return
        _revision, width, height, _mode, _track_types = self._context
        image = QImage(raw, width, height, QImage.Format_RGB888).copy()
        self.frame_ready.emit(image)

    def _show_cached(self, frame: int) -> bool:
        key = self._key_for(frame)
        if key is None:
            return False
        cached = self._cache.get(key)
        if cached is None:
            return False
        self._emit_bytes(cached.data)
        return True

    def seek(self, frame: int) -> None:
        self._frame = max(0, int(frame))
        if self._duration_frames > 0:
            self._frame = min(self._frame, self._duration_frames)
        self._ended = False
        self._cancel_worker()
        self._seek_token += 1
        token = self._seek_token
        QTimer.singleShot(
            SEEK_THROTTLE_MS,
            partial(self._perform_seek, token),
        )

    def _perform_seek(self, token: int) -> None:
        if token != self._seek_token:
            return
        generation = self._generation
        data = self._timeline_data()
        if self._playing:
            self._start_audio(self._frame, data)
        if data is None:
            self._context = None
            if self._playing:
                self._playing = False
                self._stop_audio()
                self.playing_changed.emit(False)
            width, height = preview_dimensions(self._resolution, self._mode)
            self.frame_ready.emit(self._black_frame(width, height))
            self._emit_position(self._frame)
            return
        _raw, state, fps, resolution, track_types, defaults = data
        self._update_context(state, fps, resolution, track_types, defaults)
        if self._show_cached(self._frame):
            self._emit_position(self._frame)
            if not self._playing:
                return
        mapping = map_frame(
            state,
            self._frame,
            fps,
            self._mode,
            track_types=track_types,
            defaults=defaults,
        )
        if (
            (mapping.gap is not None or not mapping.video_clips)
            and not self._playing
        ):
            width, height = preview_dimensions(resolution, self._mode)
            self.frame_ready.emit(self._black_frame(width, height))
            self._emit_position(self._frame)
            return

        limit = 1 if not self._playing else None
        command = build_composed_preview_command(
            state,
            self._frame,
            fps,
            resolution,
            self._mode,
            self.ffmpeg_bin,
            track_types=track_types,
            frame_limit=limit,
            defaults=defaults,
            continuous=self._playing,
        )
        worker = PreviewDecodeWorker(
            command,
            generation,
            fps,
            self._frame,
            frame_limit=limit,
            pacing=self._playing,
            parent=self,
        )
        worker.frame_ready.connect(
            partial(self._on_frame, generation, self._frame)
        )
        worker.job_finished.connect(partial(self._on_finished, generation))
        self._worker = worker
        worker.start()

    def _black_frame(self, width: int, height: int) -> QImage:
        image = QImage(width, height, QImage.Format_RGB888)
        image.fill(QColor(0, 0, 0))
        return image

    def _on_frame(
        self,
        generation: int,
        start_frame: int,
        frame_generation: int,
        offset: int,
        raw: bytes,
    ) -> None:
        if generation != frame_generation or generation != self._generation:
            return
        display_frame = start_frame + offset
        if self._playing:
            # Bounded prefetch ring: buffer at most 3 frames and let the
            # display timer show the newest, dropping stale frames when
            # decode cannot keep up with the wall clock (4K60 lag).
            if len(self._pending) == self._pending.maxlen:
                self._dropped_frames += 1
            self._pending.append((display_frame, raw))
            if not self._display_timer.isActive():
                self._display_timer.setInterval(
                    max(1, int(1000.0 / self._fps)) if self._fps > 0 else 33
                )
                self._display_timer.start()
            return
        self._display_raw(display_frame, raw)

    def _display_raw(self, display_frame: int, raw: bytes) -> None:
        key = self._key_for(display_frame)
        if key is not None:
            self._cache.put(
                key,
                raw,
                self._context[1] if self._context else 0,
                self._context[2] if self._context else 0,
                self._context[0] if self._context else "",
                display_frame,
            )
        self._emit_position(display_frame)
        self._emit_bytes(raw)

    def _drain_pending(self) -> None:
        """Show only the newest buffered frame; discard the rest as dropped."""
        if not self._pending:
            self._display_timer.stop()
            return
        display_frame, raw = self._pending.pop()
        if self._pending:
            self._dropped_frames += len(self._pending)
            self._pending.clear()
        self._display_raw(display_frame, raw)

    def _on_finished(
        self,
        generation: int,
        job_generation: int,
        success: bool,
        message: str,
        emitted: int,
    ) -> None:
        if generation != job_generation or generation != self._generation:
            return
        if self._pending:
            self._drain_pending()
            self._display_timer.stop()
        if message and not success:
            self.error.emit(message)
        if self._playing:
            self._playing = False
            self._ended = True
            self._stop_audio()
            self.playing_changed.emit(False)

    def _stop_shuttle(self) -> None:
        """Cancel stepping shuttle mode (timer + rate), leaving _playing."""
        self._shuttle_timer.stop()
        self._shuttle_rate = 0.0

    def set_shuttle_rate(self, rate: float) -> float:
        """Apply a J/K/L shuttle rate; returns the applied rate.

        0 pauses, 1 plays normally. Other rates (including negative)
        step the playhead by ``int(rate)`` frames per frame-time tick
        with audio stopped; hitting either end stops the shuttle.
        """
        try:
            rate = float(rate)
        except (TypeError, ValueError):
            rate = 0.0
        if rate == 0.0:
            self._stop_shuttle()
            self.pause()
            return 0.0
        if rate == 1.0:
            self._stop_shuttle()
            self.play()
            return 1.0
        if self._playing:
            self.pause()
        self._stop_shuttle()
        self._shuttle_rate = rate
        interval = max(1, int(round(1000.0 / self._fps))) if self._fps > 0 else 33
        self._shuttle_timer.setInterval(interval)
        self._shuttle_timer.start()
        return rate

    def get_shuttle_rate(self) -> float:
        return self._shuttle_rate

    def _shuttle_tick(self) -> None:
        step = int(self._shuttle_rate)
        if step == 0:
            self._stop_shuttle()
            return
        target = self._frame + step
        if target < 0:
            target = 0
        if self._duration_frames > 0:
            target = min(target, self._duration_frames)
        if target == self._frame:
            self._stop_shuttle()
            return
        self.seek(target)

    def play(self) -> None:
        if self._playing:
            return
        self._stop_shuttle()
        self._playing = True
        self.playing_changed.emit(True)
        self.seek(0 if self._ended else self._display_frame)

    def pause(self) -> None:
        self._stop_shuttle()
        if not self._playing:
            return
        self._playing = False
        self._cancel_worker()
        self._stop_audio()
        self.playing_changed.emit(False)

    def stop(self) -> None:
        self._stop_shuttle()
        self._playing = False
        self._ended = False
        self._cancel_worker()
        self._stop_audio()
        self._frame = 0
        self._display_frame = 0
        self.playing_changed.emit(False)
        width, height = preview_dimensions(self._resolution, self._mode)
        self.frame_ready.emit(self._black_frame(width, height))
        self._emit_position(0)

    def shutdown(self) -> None:
        self._stop_shuttle()
        self._playing = False
        worker = self._worker
        self._cancel_worker()
        if worker is not None and not worker.wait(WORKER_WAIT_MS):
            worker.terminate()
            worker.wait(WORKER_TERMINATE_WAIT_MS)
        self._stop_audio(wait=True)
        self._seek_token += 1
        self._state_provider = None
        self._cache.clear()


__all__ = [
    "FrameDisplayWidget",
    "PreviewAudioWorker",
    "PreviewDecodeWorker",
    "PreviewEngine",
]
