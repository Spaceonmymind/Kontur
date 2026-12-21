import type { Research } from '../ResearchModel'
export const running = (m: Research) =>
  !!m.progress &&
  ['RUNNING', 'QUEUED', 'CREATED', 'WAITING_FOR_INPUT'].includes(
    m.progress.state,
  )
