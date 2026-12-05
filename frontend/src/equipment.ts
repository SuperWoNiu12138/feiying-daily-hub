export type Icon = {url:string;label:string}
export type Option = { value: string; label: string; group?: string; icon?:Icon }
export type EquipmentCatalog = {
  imported_at: string
  icon_notice?: string
  sets: Option[]
  slots: (Option & { mains: string[] })[]
  mains: Option[]
  substats: Option[]
  sources: { repository: string; revision: string }[]
}
export type SubstatConditions = { required: string[]; any_of: string[]; minimum_matches: number; minimum_values: Record<string, number> }
export type Rule = SubstatConditions & { name: string; sets: string[]; slots: string[]; mains: string[]; mains_by_slot?: Record<string, string[]>; substats_by_slot?: Record<string, SubstatConditions> }
