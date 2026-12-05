import idle from './feiying/idle.webp'
import working from './feiying/working.webp'
import success from './feiying/success.webp'
import attention from './feiying/attention.webp'
import error from './feiying/error.webp'
import rewards from './feiying/rewards.webp'
import inspect from './feiying/inspect.webp'

export type Mood = 'idle' | 'working' | 'success' | 'attention' | 'error' | 'rewards' | 'inspect'

export const moodImages: Record<Mood, string> = { idle, working, success, attention, error, rewards, inspect }
const byStatus: Record<string, Mood> = {
  queued: 'working', running: 'working', cancelling: 'working',
  succeeded: 'success', needs_attention: 'attention', unknown: 'attention', failed: 'error', cancelled: 'idle',
}
export const statusMood = (status?: string): Mood => byStatus[status || ''] || 'idle'

const byLevel: Record<string, Mood> = { success: 'success', error: 'error', warning: 'attention' }
export const levelMood = (level: string): Mood => byLevel[level] || 'idle'
