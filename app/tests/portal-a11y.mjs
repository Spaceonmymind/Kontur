import assert from 'node:assert/strict'

export async function auditAccessibility(page, screen) {
  const script = process.env.KONTUR_F14_AXE_MODULE
  if (!script) return
  const loaded = await page.evaluate(() => Boolean(window.axe))
  if (!loaded) await page.addScriptTag({ path: script })
  const findings = await page.evaluate(async () => {
    const { violations } = await window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] },
    })
    return violations.map(item => ({
      rule: item.id, impact: item.impact, targets: item.nodes.flatMap(node => node.target),
    }))
  })
  console.log(JSON.stringify({ accessibility: screen, findings }))
  assert.deepEqual(findings, [], screen)
}
