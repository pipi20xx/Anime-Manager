/** AniBT 种子浏览的展示格式化工具。 */
import type { AniBtSeed } from '@/api/anibt'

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

export function fileIcon(kind: string): string {
  if (kind === 'video') return 'mdi-video-outline'
  if (kind === 'subtitle') return 'mdi-subtitles-outline'
  if (kind === 'font') return 'mdi-format-font'
  return 'mdi-file-outline'
}
