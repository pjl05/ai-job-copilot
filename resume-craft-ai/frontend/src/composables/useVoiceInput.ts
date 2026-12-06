/**
 * useVoiceInput — 浏览器原生 MediaRecorder + 后端 NLS 一句话识别代理
 *
 * 用法（在简历分析对话面板内）：
 *   const voice = useVoiceInput({
 *     onResult: (text) => { newMessage.value = (newMessage.value + ' ' + text).trim() },
 *   })
 *
 *   <button @mousedown.prevent="voice.start"
 *           @mouseup.prevent="voice.stop"
 *           @touchstart.prevent="voice.start"
 *           @touchend.prevent="voice.stop">🎙</button>
 *
 * 设计：
 *  - 长按录音，松手识别；60s 自动停止（与阿里云一句话识别 REST 上限一致）。
 *  - 上行格式：浏览器录出的 webm/opus 在前端用 Web Audio API 解码 +
 *    重采样为 16kHz mono 16-bit PCM WAV，再以 fmt=WAV 上传给后端。
 *    （直接上传 webm/opus 会被阿里云拒绝——它要求 OPUS 用 Ogg/Opus 容器，
 *    浏览器 MediaRecorder 不支持该封装。）
 *  - 错误全部通过 toast 提示，**不**抛出；输入框已有文字不被覆盖。
 *  - onResult 回调只接收文字，与父组件如何处理（拼接/替换/自动发送）解耦。
 */
import { reactive } from 'vue'
import axios from 'axios'
import { toast } from '@/utils/toast'

/**
 * 把 MediaRecorder 录出的 webm/opus blob 解码 → 重采样到 16kHz 单声道 →
 * 编码为 16-bit PCM WAV。
 *
 * 阿里云一句话识别 REST 对 OPUS 要求 Ogg/Opus 容器，但浏览器 MediaRecorder
 * 只能产出 webm/opus 或 mp4 容器，二者不兼容（直接上传会返回 NO_VALID_AUDIO_ERROR）。
 * WAV 16-bit/16kHz/mono 是阿里云一句话识别明确支持的格式，且转码逻辑纯前端、
 * 无需 ffmpeg / 服务器端处理。
 *
 * @returns Blob (audio/wav) 或抛异常由调用方降级处理
 */
async function encodeToWav16kMono(input: Blob): Promise<Blob> {
  const arrayBuffer = await input.arrayBuffer()

  const AudioCtxCtor: typeof AudioContext | undefined =
    (window as any).AudioContext || (window as any).webkitAudioContext
  const OfflineCtxCtor: typeof OfflineAudioContext | undefined =
    (window as any).OfflineAudioContext || (window as any).webkitOfflineAudioContext
  if (!AudioCtxCtor || !OfflineCtxCtor) {
    throw new Error('浏览器不支持 Web Audio API，无法转码录音')
  }

  // 1) 用普通 AudioContext 解码任意容器（webm/opus、mp4 等）为 AudioBuffer
  const decodeCtx = new AudioCtxCtor()
  let audioBuffer: AudioBuffer
  try {
    audioBuffer = await decodeCtx.decodeAudioData(arrayBuffer.slice(0))
  } finally {
    // decodeAudioData 完成后立刻关闭上下文，避免占用音频资源
    void decodeCtx.close().catch(() => { /* noop */ })
  }

  // 2) 用 OfflineAudioContext 把采样率重采样到 16kHz 单声道
  const targetSampleRate = 16000
  const targetChannels = 1
  const length = Math.max(1, Math.ceil(audioBuffer.duration * targetSampleRate))
  const offlineCtx = new OfflineCtxCtor(targetChannels, length, targetSampleRate)
  const source = offlineCtx.createBufferSource()
  source.buffer = audioBuffer
  source.connect(offlineCtx.destination)
  source.start(0)
  const rendered = await offlineCtx.startRendering()

  // 3) Float32 PCM → 16-bit little-endian PCM + WAV header
  const samples = rendered.getChannelData(0)
  const wavBuffer = encodePcm16Wav(samples, targetSampleRate)
  return new Blob([wavBuffer], { type: 'audio/wav' })
}

function encodePcm16Wav(samples: Float32Array, sampleRate: number): ArrayBuffer {
  const buffer = new ArrayBuffer(44 + samples.length * 2)
  const view = new DataView(buffer)
  // RIFF chunk
  writeAscii(view, 0, 'RIFF')
  view.setUint32(4, 36 + samples.length * 2, true) // chunk size
  writeAscii(view, 8, 'WAVE')
  // fmt sub-chunk
  writeAscii(view, 12, 'fmt ')
  view.setUint32(16, 16, true) // sub-chunk size
  view.setUint16(20, 1, true) // PCM
  view.setUint16(22, 1, true) // mono
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true) // byte rate = sample * channels * bits/8
  view.setUint16(32, 2, true) // block align
  view.setUint16(34, 16, true) // bits per sample
  // data sub-chunk
  writeAscii(view, 36, 'data')
  view.setUint32(40, samples.length * 2, true)
  let offset = 44
  for (let i = 0; i < samples.length; i++) {
    // clamp + convert float [-1, 1] to int16 [-32768, 32767]
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true)
    offset += 2
  }
  return buffer
}

function writeAscii(view: DataView, offset: number, str: string) {
  for (let i = 0; i < str.length; i++) {
    view.setUint8(offset + i, str.charCodeAt(i))
  }
}

export interface UseVoiceInputOptions {
  onResult: (text: string) => void
  /** 服务端音频大小上限（字节），默认 5MB；前端在 size 校验时也使用同一个值 */
  maxBytes?: number
  /** 录音自动停止的最长时长（毫秒），默认 60000（60s） */
  maxDurationMs?: number
  /** 后端路径，默认 /api/v1/asr/recognize */
  endpoint?: string
  /** 错误回调；不传则降级为 toast.warning */
  onError?: (message: string, kind: AsrErrorKind) => void
}

export type AsrErrorKind =
  | 'permission_denied'
  | 'not_supported'
  | 'audio_empty'
  | 'too_long'
  | 'rate_limited'
  | 'timeout'
  | 'provider'
  | 'network'
  | 'unknown'

export function useVoiceInput(options: UseVoiceInputOptions) {
  const {
    onResult,
    maxBytes = 2 * 1024 * 1024,
    maxDurationMs = 60_000,
    endpoint = '/api/v1/asr/recognize',
    onError,
  } = options

  // 用 reactive 而非多个 ref：reactive 对象在模板中属性访问会自动解包为
  // 普通 boolean/string，避免「voice.isRecognizing 是 ref 对象 → v-if 永远
  // truthy → spinner 永久显示」的常见坑（voice 不是 reactive 顶层 ref，
  // 模板不会自动解包嵌套 ref）。
  const state = reactive({
    isRecording: false,
    isRecognizing: false,
    errorMessage: '',
  })

  let recorder: MediaRecorder | null = null
  let stream: MediaStream | null = null
  const chunks: Blob[] = []
  let recordingStart = 0
  let autoStopTimer: ReturnType<typeof setTimeout> | null = null
  // 识别请求的 AbortController + 客户端超时定时器。
  // 之前未声明导致 sendForRecognition 内引用直接抛 ReferenceError，
  // finally 块因此中断，isRecognizing 永不复位 → 按钮一直转圈。
  let controller: AbortController | null = null
  let clientTimeout: ReturnType<typeof setTimeout> | null = null

  function clearAutoStop() {
    if (autoStopTimer) {
      clearTimeout(autoStopTimer)
      autoStopTimer = null
    }
  }

  function clearClientTimeout() {
    if (clientTimeout) {
      clearTimeout(clientTimeout)
      clientTimeout = null
    }
  }

  function abortInflightRecognition() {
    if (controller) {
      try {
        controller.abort()
      } catch {
        /* noop */
      }
      controller = null
    }
    clearClientTimeout()
  }

  function reportError(message: string, kind: AsrErrorKind) {
    state.errorMessage = message
    if (onError) onError(message, kind)
    else toast.warning(message)
  }

  function pickMimeType(): string | null {
    const candidates = [
      'audio/webm; codecs=opus',
      'audio/webm',
      'audio/ogg; codecs=opus',
      'audio/mp4',
    ]
    if (typeof MediaRecorder === 'undefined') return null
    for (const c of candidates) {
      if (MediaRecorder.isTypeSupported(c)) return c
    }
    return null
  }

  async function start() {
    if (state.isRecording || state.isRecognizing) return
    state.errorMessage = ''

    if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
      reportError('当前浏览器不支持语音输入', 'not_supported')
      return
    }
    const mimeType = pickMimeType()
    if (!mimeType) {
      reportError('当前浏览器不支持录音（MediaRecorder）', 'not_supported')
      return
    }

    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch (e: any) {
      const denied = e?.name === 'NotAllowedError' || e?.name === 'SecurityError'
      reportError(
        denied ? '麦克风权限被拒绝，请在浏览器设置中允许' : '无法访问麦克风',
        denied ? 'permission_denied' : 'not_supported',
      )
      return
    }

    chunks.length = 0
    try {
      recorder = new MediaRecorder(stream, { mimeType })
    } catch {
      reportError('初始化录音器失败', 'not_supported')
      stream.getTracks().forEach((t) => t.stop())
      stream = null
      return
    }

    recorder.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) chunks.push(e.data)
    }

    recordingStart = performance.now()
    recorder.start(100) // 每 100ms 产出一个 chunk，stop 时拿到全部数据
    state.isRecording = true
    console.info('[voice] recording started')

    autoStopTimer = setTimeout(() => {
      // 超时自动停止并触发识别
      void stop()
    }, maxDurationMs)
  }

  async function stop() {
    clearAutoStop()
    state.isRecording = false
    console.info('[voice] stop() called, recorder=', !!recorder)
    if (!recorder) return
    const mr = recorder
    const startedAt = recordingStart

    const stopPromise = new Promise<void>((resolve) => {
      mr.onstop = () => resolve()
    })
    try {
      mr.stop()
      if (stream) stream.getTracks().forEach((t) => t.stop())
    } catch {
      // ignore — already stopped
    }
    await stopPromise
    stream = null
    recorder = null

    const blob = new Blob(chunks, { type: mr.mimeType || 'audio/webm' })
    chunks.length = 0

    const durationMs = Math.round(performance.now() - startedAt)
    if (blob.size === 0) {
      reportError('没有录到声音，请重试', 'audio_empty')
      return
    }
    if (blob.size > maxBytes) {
      reportError('录音文件过大，请缩短录音时长', 'too_long')
      return
    }
    if (durationMs > maxDurationMs + 500) {
      reportError(`录音超过 ${Math.round(maxDurationMs / 1000)} 秒`, 'too_long')
      return
    }

    // 阿里云一句话识别 REST 不接受浏览器默认的 webm/opus 容器（OPUS 必须
    // Ogg/Opus 封装），直接上传会返回 NO_VALID_AUDIO_ERROR (400)。
    // 这里先把 webm/opus 转码为 16kHz mono 16-bit PCM WAV，再以 fmt=WAV 上传。
    let wavBlob: Blob
    try {
      wavBlob = await encodeToWav16kMono(blob)
    } catch (e: any) {
      console.error('[voice] encodeToWav failed', e)
      reportError(
        e?.message || '录音转码失败，请改用键盘输入',
        'not_supported',
      )
      return
    }
    if (wavBlob.size === 0) {
      reportError('录音转码失败，请改用键盘输入', 'audio_empty')
      return
    }
    // WAV 体积比 webm/opus 大 ~10x（PCM 无压缩），转码后可能超出 maxBytes。
    // 这里放宽 4x 阈值（默认 2MB → 8MB WAV）再判断，避免误报过大。
    const wavMaxBytes = maxBytes * 4
    if (wavBlob.size > wavMaxBytes) {
      reportError('录音文件过大，请缩短录音时长', 'too_long')
      return
    }

    await sendForRecognition(wavBlob, durationMs, 'WAV')
  }

  function cancel() {
    console.info('[voice] cancel() called, recorder=', !!recorder)
    clearAutoStop()
    if (recorder) {
      try {
        recorder.stop()
      } catch {
        /* noop */
      }
      recorder = null
    }
    if (stream) {
      stream.getTracks().forEach((t) => t.stop())
      stream = null
    }
    chunks.length = 0
    // 取消时也要中止任何在飞的识别请求，否则 controller/clientTimeout
    // 残留会导致后续状态紊乱 + 资源泄漏。
    abortInflightRecognition()
    state.isRecording = false
    state.isRecognizing = false
    state.errorMessage = ''
    // 注意：识别请求一旦发出，必须让 sendForRecognition 的 finally 把它复位，
    // 但 mouseleave 触发的取消场景（误触）应该立刻把 spinner 关掉，UX 优先。
  }

  async function sendForRecognition(blob: Blob, durationMs: number, fmt: 'WAV' | 'OPUS' | 'PCM' = 'WAV') {
    state.isRecognizing = true
    const fd = new FormData()
    const filename = fmt === 'WAV' ? 'recording.wav' : 'recording.bin'
    fd.append('audio', blob, filename)
    fd.append('duration_ms', String(durationMs))
    fd.append('fmt', fmt)

    // 每次识别前新建一份 controller + 客户端超时定时器；
    // finally 中统一清理，避免遗留状态导致下次按钮卡死。
    controller = new AbortController()
    // 客户端 30s 超时保护：后端 hang 时前端能自动结束 spinner。
    // 选 30s 是因为后端 NLS 一句话识别通常 ≤5s，30s 足以覆盖网络抖动。
    clientTimeout = setTimeout(() => {
      if (controller) {
        try {
          controller.abort()
        } catch {
          /* noop */
        }
      }
    }, 30_000)

    try {
      console.info('[voice] POST', endpoint, 'fmt=', fmt, 'size=', blob.size, 'duration_ms=', durationMs)
      const { data } = await axios.post<{ text: string; duration_ms: number }>(
        endpoint,
        fd,
        { signal: controller.signal },
      )
      console.info('[voice] response', data)
      const text = (data?.text || '').trim()
      if (!text) {
        reportError('未识别到有效语音', 'unknown')
        return
      }
      onResult(text)
    } catch (e: any) {
      // 客户端超时 / cancel() 主动 abort：axios 会抛 ERR_CANCELED
      if (e?.code === 'ERR_CANCELED' || e?.name === 'CanceledError' || e?.name === 'AbortError') {
        // 如果是用户主动 cancel 触发，isRecognizing 已在 cancel 中复位，
        // 这里仅在用户未主动取消（超时）时提示。
        reportError('识别超时，请重试', 'timeout')
        return
      }
      const detail = e?.response?.data?.detail
      const code = typeof detail === 'object' ? detail?.code : detail
      const message =
        typeof detail === 'object' ? detail?.message || '' : ''
      const providerCode =
        typeof detail === 'object' ? detail?.provider_code || '' : ''
      let kind: AsrErrorKind = 'unknown'
      let userMsg = '识别失败，请重试或改用键盘输入'
      if (code === 'rate_limited' || e?.response?.status === 429) {
        kind = 'rate_limited'
        userMsg = '识别太频繁，请稍后再试'
      } else if (code === 'asr_timeout' || e?.response?.status === 504) {
        kind = 'timeout'
        userMsg = '识别超时，请重试'
      } else if (code === 'asr_not_configured' || e?.response?.status === 503) {
        kind = 'provider'
        userMsg = '语音识别暂未配置，请联系管理员'
      } else if (code === 'asr_provider_error' || e?.response?.status === 502) {
        kind = 'provider'
        userMsg = message ? `识别服务异常：${message}` : '识别服务异常，请重试'
      } else if (code === 'asr_rejected' || e?.response?.status === 400) {
        // 阿里云 NLS 返回 4xx，常见的是 NO_VALID_AUDIO_ERROR /
        // SENTENCE_TOO_LONG / INVALID_AUDIO_FORMAT 等，把 provider_code 透传
        // 方便用户/管理员定位（是格式问题还是音频质量）。
        kind = 'audio_empty'
        userMsg = providerCode
          ? `音频无法识别（${providerCode}），请清晰说话后重试`
          : '音频无法识别，请清晰说话后重试'
      } else if (code === 'audio_too_long') {
        kind = 'too_long'
        userMsg = '录音超过 60 秒，请缩短'
      } else if (code === 'audio_empty') {
        kind = 'audio_empty'
        userMsg = '没有录到声音'
      } else if (!e?.response) {
        kind = 'network'
        userMsg = '网络异常，请检查连接后重试'
      }
      reportError(userMsg, kind)
    } finally {
      // 关键：之前 finally 块引用了未声明的 clientTimeout，抛 ReferenceError
      // 会中断后续语句执行，导致 isRecognizing 永不复位 → 按钮永久转圈。
      clearClientTimeout()
      controller = null
      state.isRecognizing = false
    }
  }

  return {
    // 返回 reactive state —— 模板里访问 voice.isRecording 直接得到 boolean，
    // 不需要也不应该写 .value。script 内部访问同样直接用属性语法。
    state,
    start,
    stop,
    cancel,
    /** 组件 mount 时调用：清掉跨组件实例化的遗留识别状态。
     *  composable 本身是组件级，理论上不存在这个问题，但保险起见。 */
    reset: () => {
      if (recorder) {
        try { recorder.stop() } catch { /* noop */ }
        recorder = null
      }
      if (stream) {
        stream.getTracks().forEach((t) => t.stop())
        stream = null
      }
      chunks.length = 0
      abortInflightRecognition()
      state.isRecording = false
      state.isRecognizing = false
      state.errorMessage = ''
    },
  }
}
