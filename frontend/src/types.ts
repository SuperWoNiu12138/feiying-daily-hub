import plainIcon from './plain-brand.png'
export interface Task { id: string; name: string; label: string; status?: string; reason?: string }
export interface Profile { id: string; game: string; name: string; instance_id: string; timeout_seconds: number; enabled: boolean; tasks: Task[] }
export interface Instance { id: string; name: string; controller: string; tasks: Task[]; supported: boolean }
export interface Game { id: string; name: string; short: string; adapter: string | null; available: boolean; profiles: Profile[] }
export interface Run { id: string; profile_id: string; profile_name: string; game: string; status: string; created_at: string; started_at: string | null; finished_at: string | null; message: string; items: Task[] }
export interface Tool { launcher_path?: string; available: boolean; path: string; version: string | null; instances: Instance[]; current_instance_id?: string | null; message: string; web_enabled?: boolean }
export interface Preferences { theme: 'feiying' | 'plain'; games: string[]; close_after_daily?: string[]; run_order?: string[]; avatar?: string | null }
/** The plain theme's header picture: the user's own when saved (the version reloads it after a change), else the neutral one. */
export const avatarSrc = (prefs: Preferences) => prefs.avatar ? `/api/preferences/avatar?v=${prefs.avatar}` : plainIcon
export interface Overview { games: Game[]; runs: Run[]; queue_hold: string | null; tool: Tool; tools?: Record<string, Tool>; autorun_pending?: { deadline: number; games: string[]; source?: string } | null; shutdown_pending?: { deadline: number; reason: string } | null; expired_logins?: { game: string; id: string; name: string }[] }
export interface Log { seq: number; timestamp: string; level: string; message: string }

declare global {
  interface Window { pywebview?: { api: { select_folder: () => Promise<string | null>; select_executable: () => Promise<string | null>; notify?: (message:string,title:string)=>Promise<void> } } }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, { ...options, headers: { 'Content-Type': 'application/json', ...options.headers } })
  const data = await response.json()
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail) ? data.detail.map((entry: {msg:string})=>entry.msg.replace('Value error, ', '')).join('；') : '请求失败，请检查填写内容')
  return data as T
}
