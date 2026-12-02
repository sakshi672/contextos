// Same rules as backend/contextos/secret_scan.py, applied again before anything is copied.
const PATTERNS: [string, RegExp][] = [
  ['private key', /-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----/g],
  ['AWS access key', /\b(?:AKIA|ASIA)[0-9A-Z]{16}\b/g],
  ['GitHub token', /\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b/g],
  ['Slack token', /\bxox[abprs]-[A-Za-z0-9-]{10,}\b/g],
  ['Google API key', /\bAIza[0-9A-Za-z_-]{35}\b/g],
  ['API key', /\b(?:sk|rk|pk)-(?:live-|test-|proj-)?[A-Za-z0-9_-]{20,}\b/g],
  ['Context OS token', /\bctx_[A-Za-z0-9_-]{30,}\b/g],
  ['signed token (JWT)', /\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/g],
  ['password in a URL', /\b[a-z][a-z0-9+.-]*:\/\/[^\s/:@]+:[^\s/@]+@/g],
  ['password or secret value', /\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\b\s*[:=]\s*['"]?[^\s'"]{6,}/gi],
]

function luhn(digits: string) {
  let total = 0
  for (let index = 0; index < digits.length; index += 1) {
    let value = Number(digits[digits.length - 1 - index]) * (index % 2 ? 2 : 1)
    if (value > 9) value -= 9
    total += value
  }
  return total % 10 === 0
}

export function scan(text: string): string[] {
  const found = PATTERNS.filter(([, pattern]) => { pattern.lastIndex = 0; return pattern.test(text) }).map(([kind]) => kind)
  for (const match of text.matchAll(/\b(?:\d[ -]?){13,19}\b/g)) {
    const digits = match[0].replace(/\D/g, '')
    if (digits.length >= 13 && digits.length <= 19 && luhn(digits) && new Set(digits).size > 1) { found.push('payment card number'); break }
  }
  return found
}
