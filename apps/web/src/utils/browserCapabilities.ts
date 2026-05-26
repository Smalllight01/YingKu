export interface BrowserCaps {
  hevc: boolean
  h264: boolean
  av1: boolean
  aac: boolean
  ac3: boolean
  eac3: boolean
  mp3: boolean
  opus: boolean
}

function mseOk(mime: string): boolean {
  try {
    return (window.MediaSource?.isTypeSupported?.(mime) as boolean) ?? false
  } catch {
    return false
  }
}

function canPlay(video: HTMLVideoElement, mime: string): boolean {
  try {
    return video.canPlayType(mime) !== ''
  } catch {
    return false
  }
}

export function detectBrowserCapabilities(): BrowserCaps {
  const video = document.createElement('video')

  const hevc = Boolean(
    canPlay(video, 'video/mp4; codecs="hvc1.1.6.L120.B0"') ||
    canPlay(video, 'video/mp4; codecs="hev1.1.6.L120.B0"') ||
    canPlay(video, 'video/mp4; codecs="hvc1"') ||
    canPlay(video, 'video/mp4; codecs="hev1"') ||
    canPlay(video, 'video/x-matroska; codecs="hvc1"') ||
    canPlay(video, 'video/x-matroska; codecs="hev1"') ||
    mseOk('video/mp4; codecs="hvc1.1.6.L120.B0"')
  )

  const h264 = Boolean(
    canPlay(video, 'video/mp4; codecs="avc1.64001e"') ||
    canPlay(video, 'video/mp4; codecs="avc1.42E01E"')
  )

  const av1 = Boolean(
    canPlay(video, 'video/mp4; codecs="av01.0.08M.08"') ||
    mseOk('video/mp4; codecs="av01.0.08M.08"')
  )

  const aac = Boolean(
    canPlay(video, 'video/mp4; codecs="avc1.64001e,mp4a.40.2"')
  )

  const ac3 = Boolean(
    canPlay(video, 'video/mp4; codecs="ac-3"') ||
    canPlay(video, 'video/mp4; codecs="ec-3"') ||
    mseOk('video/mp4; codecs="ac-3"')
  )

  const eac3 = Boolean(
    canPlay(video, 'video/mp4; codecs="ec-3"') ||
    mseOk('video/mp4; codecs="ec-3"')
  )

  const mp3 = Boolean(
    canPlay(video, 'audio/mpeg') ||
    canPlay(video, 'video/mp4; codecs="mp3"')
  )

  const opus = Boolean(
    canPlay(video, 'audio/webm; codecs="opus"') ||
    mseOk('audio/webm; codecs="opus"')
  )

  return { hevc, h264, av1, aac, ac3, eac3, mp3, opus }
}
