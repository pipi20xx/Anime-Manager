/** AniBT 种子浏览的展示格式化工具。 */
import type { AniBtFile, AniBtSeed } from '@/api/anibt'

export function formatBytes(bytes?: number | null): string {
  if (!bytes || bytes <= 0) return ''
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let index = 0
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024
    index += 1
  }
  const fixed = index === 0 ? 0 : value >= 10 ? 1 : 2
  return `${value.toFixed(fixed)} ${units[index]}`
}

export function formatDate(value?: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (isNaN(date.getTime())) return String(value).slice(0, 16)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** 种子的稳定唯一键：优先 guid，其次链接。 */
export function seedKey(seed: AniBtSeed): string {
  return seed.guid || seed.link
}

/**
 * 合集「自动顺序对齐」偏移：
 * 当合集区间为 17-35，而文件按文件名解析为连续序列（如 1..19）时，整体平移映射到区间
 * （1..19 → 17..35）。有手动覆盖或非合集时返回 0。
 */
export function computeAlignOffset(
  seed: AniBtSeed,
  files: AniBtFile[] | undefined,
  hasManualOverride = false,
): number {
  if (hasManualOverride || !seed.is_batch) return 0
  const parts = String(seed.episode || '').split('-')
  if (parts.length !== 2) return 0
  const begin = Number(parts[0])
  if (!Number.isFinite(begin)) return 0
  const videos = (files || []).filter((f) => f.kind === 'video')
  if (!videos.length) return 0
  const guesses: number[] = []
  for (const file of videos) {
    const guess = file.episode_guess
    if (guess === null || guess === undefined) return 0
    guesses.push(guess)
  }
  const lo = Math.min(...guesses)
  const hi = Math.max(...guesses)
  if (hi - lo + 1 !== guesses.length) return 0
  return begin - lo
}

export function fileIcon(kind: string): string {
  if (kind === 'video') return 'mdi-video-outline'
  if (kind === 'subtitle') return 'mdi-subtitles-outline'
  if (kind === 'font') return 'mdi-format-font'
  return 'mdi-file-outline'
}
