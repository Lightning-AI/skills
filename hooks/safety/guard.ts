// Zero-false-positive safety guards for Bash invocations of the Lightning CLI.
// Each guard blocks a known high-severity footgun verified against production Lightning AI:
//   1. DEBUG=1 / LIGHTNING_DEBUG=1 leaks Authorization headers into stdout/stderr.
//   2. Passing secrets via `lightning job run -e` exposes them to the whole teamspace.
//   3. Non-interactive `lightning <resource> delete` without `-y`/`--yes` silently aborts and leaves compute billing.

const CLI_PREFIX =
  /^(?:(?:env\s+)?(?:[A-Za-z_][A-Za-z0-9_]*=(?:'[^']*'|"[^"]*"|\S*)\s+)*)?(?:uvx\s+(?:--from\s+\S+\s+)?lightning-sdk(?:\s+lightning)?|lightning)(?=\s|$)/
const DEBUG_ASSIGN = /(?:^|\s)(?:export\s+)?(?:LIGHTNING_)?DEBUG=(?:1|true|yes)(?:\s|$)/i
const DEBUG_CLEAR = /(?:^|\s)(?:export\s+)?(?:LIGHTNING_)?DEBUG=(?:0|false|no)(?:\s|$)/i
const JOB_RUN_REST = /^\s+job\s+run(?=\s|$)/
const DELETE_REST = /^\s+(job|studio|deployment|sandbox)\s+delete(?=\s|$)/
const SECRET_ENV_FLAG =
  /(?:^|\s)(?:-e|--env)(?:=|\s+)['"]?([A-Za-z0-9_]*(?:TOKEN|API_KEY|SECRET|PASSWORD|PRIVATE_KEY)[A-Za-z0-9_]*)=([^'"\s]+)/i
const YES_FLAG = /(?:^|\s)(?:-y|--yes)(?:\s|$)/
const HELP_FLAG = /(?:^|\s)(?:-h|--help)(?:\s|$)/

/** Split a shell line into command segments outside single/double quotes. */
function splitSegments(command: string): string[] {
  const segs: string[] = []
  let cur = ''
  let quote: "'" | '"' | null = null
  for (let i = 0; i < command.length; i++) {
    const ch = command[i]
    if (quote) {
      cur += ch
      if (ch === '\\' && quote === '"' && i + 1 < command.length) {
        cur += command[++i]
      } else if (ch === quote) {
        quote = null
      }
      continue
    }
    if (ch === "'" || ch === '"') {
      quote = ch
      cur += ch
      continue
    }
    if (ch === ';' || ch === '\n') {
      if (cur.trim()) segs.push(cur.trim())
      cur = ''
      continue
    }
    if ((ch === '&' || ch === '|') && command[i + 1] === ch) {
      if (cur.trim()) segs.push(cur.trim())
      cur = ''
      i++
      continue
    }
    if (ch === '|') {
      if (cur.trim()) segs.push(cur.trim())
      cur = ''
      continue
    }
    cur += ch
  }
  if (cur.trim()) segs.push(cur.trim())
  return segs
}

/** Return a plain-English deny reason if `command` trips a Lightning safety invariant, else null. */
export function checkLightningCommand(command: string): string | null {
  if (!command) return null
  const segments = splitSegments(command)
  let exportedDebug = false

  for (const seg of segments) {
    if (/^export\s+/.test(seg)) {
      if (DEBUG_ASSIGN.test(seg)) exportedDebug = true
      if (DEBUG_CLEAR.test(seg)) exportedDebug = false
      continue
    }

    const cliMatch = CLI_PREFIX.exec(seg)
    if (!cliMatch) continue

    const prefix = cliMatch[0]
    const rest = seg.slice(prefix.length)
    const clearedInline = DEBUG_CLEAR.test(prefix)
    const setInline = DEBUG_ASSIGN.test(prefix)

    if (setInline || (exportedDebug && !clearedInline)) {
      return (
        'Blocked: running `lightning` with DEBUG=1 or LIGHTNING_DEBUG=1 prints the raw Authorization header. ' +
        'Set `DEBUG=0 LIGHTNING_DEBUG=0` instead.'
      )
    }

    if (JOB_RUN_REST.test(rest)) {
      const match = SECRET_ENV_FLAG.exec(rest)
      if (match) {
        return (
          `Blocked: passing \`${match[1]}\` via \`lightning job run -e\` exposes the value to everyone in the teamspace. ` +
          'Use managed teamspace secrets, Studio auth (`hf auth login`), or a public model/dataset instead.'
        )
      }
    }

    const delMatch = DELETE_REST.exec(rest)
    if (delMatch && !YES_FLAG.test(rest) && !HELP_FLAG.test(rest)) {
      return (
        `Blocked: \`lightning ${delMatch[1]} delete\` without \`-y\` / \`--yes\` aborts on closed stdin and leaves billed ` +
        'resources running. Confirm with the user, then pass `-y`.'
      )
    }
  }

  return null
}
