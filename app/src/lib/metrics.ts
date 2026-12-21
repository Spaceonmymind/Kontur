export type Metrics = Record<string, { value: number | null; error?: string | null }>
export const keys = ['NPV', 'XIRR', 'ROI', 'PI', 'PP', 'FCF']
export const caption = (k: string) => (k === 'PP' ? 'Окупаемость' : k)
export function metric(k: string, v?: number | null) {
  if (v == null || !Number.isFinite(v)) return 'Нет данных'
  const percent = ['XIRR', 'ROI'].includes(k)
  return (
    v.toLocaleString('ru-RU', { style: percent ? 'percent' : 'decimal', minimumFractionDigits: ['NPV','FCF'].includes(k)?2:0, maximumFractionDigits: 2 }) +
    (['NPV', 'FCF'].includes(k) ? ' ₽' : k === 'PP' ? ' мес.' : '')
  )
}
