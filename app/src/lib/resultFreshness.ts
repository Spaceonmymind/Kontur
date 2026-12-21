type Inputs = Record<string, string | number>

export function outdated(
  result: { draft_revision: number | null; assumptions?: Inputs | null },
  draft: { revision: number; data: Inputs },
) {
  if (result.draft_revision != null) return result.draft_revision !== draft.revision
  // Automatic scenarios store the complete snapshot instead of a draft revision.
  const inputs = result.assumptions
  return !inputs || Object.keys(inputs).length !== Object.keys(draft.data).length ||
    Object.entries(inputs).some(([key, value]) => draft.data[key] !== value)
}
