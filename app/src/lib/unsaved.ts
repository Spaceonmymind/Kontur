export function hasUnsavedChanges() {
  return Boolean(document.querySelector('[data-unsaved="true"]:not([hidden], [hidden] *)'))
}

export function confirmNavigation() {
  return !hasUnsavedChanges() || window.confirm('Есть несохранённые изменения. Перейти без сохранения?')
}
