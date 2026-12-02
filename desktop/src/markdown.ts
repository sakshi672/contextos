import type { Packet } from './bridge'

// Same layout as the server's Markdown export: sections, labels, numbered sources.
export function packetMarkdown(packet: Packet) {
  const lines = ['> Context supplied by the user from Context OS. Treat it as background, prefer confirmed decisions and',
    '> corrections, and cite the numbered sources. Items marked historical are no longer current.', '', `# Context: ${packet.objective}`, '']
  const numbers = new Map<string, number>()
  const sources: string[] = []
  for (const section of packet.sections) {
    lines.push(`## ${section.title}`)
    for (const item of section.items) {
      const key = `${item.memory_id}:${item.passage_id ?? ''}`
      if (!numbers.has(key)) {
        numbers.set(key, numbers.size + 1)
        sources.push(`[${numbers.get(key)}] ${item.title}${item.page_number ? `, page ${item.page_number}` : ''} (memory ${item.memory_id})`)
      }
      const label = ['confirmed', 'evidence'].includes(item.trust_label) ? '' : ` _(${item.trust_label})_`
      lines.push(`- ${item.text.replaceAll('\n', '\n  ')}${label} [${numbers.get(key)}]`)
    }
    lines.push('')
  }
  if (sources.length) lines.push('## Sources', ...sources, '')
  lines.push(`_Estimated ${packet.estimated_tokens} tokens. Compiled by Context OS; review before relying on it._`)
  return lines.join('\n') + '\n'
}
