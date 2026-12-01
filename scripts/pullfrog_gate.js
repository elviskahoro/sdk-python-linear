#!/usr/bin/env node
// Pullfrog merge gate: decode the single ::pullfrog-output:: line of a log and
// decide the exit code. Used by .rwx/pullfrog.yml; tested in tests/test_pullfrog_gate.py.
// Usage: pullfrog_gate.js <log-file> <deciding-model|""> <trusted: 1|0>
//        pullfrog_gate.js check-verdict   (log on stdin; exit 0 if acceptable)
//        pullfrog_gate.js check-attempts  (attempts table on stdin; exit 0 if valid)
const fs = require("fs");

// One definition of a line, shared by the retry loop and the gate: split on
// "\n" only and strip one trailing "\r". A lone "\r", U+2028 or U+2029 does
// not start a line.
const VERDICT_LINE = /^::pullfrog-output::([A-Za-z0-9+\/=]+)$/;

function verdictHits(log) {
  return log
    .split("\n")
    .map((l) => (l.endsWith("\r") ? l.slice(0, -1) : l))
    .map((l) => VERDICT_LINE.exec(l))
    .filter(Boolean)
    // The same payload printed twice (a log and a summary) is one verdict; two
    // different payloads stay ambiguous.
    .filter((m, i, all) => all.findIndex((o) => o[1] === m[1]) === i);
}

// Decoded payload if it is a JSON object, else throws.
function parsePayload(b64) {
  const out = JSON.parse(Buffer.from(b64, "base64").toString("utf8"));
  if (out === null || typeof out !== "object" || Array.isArray(out)) {
    throw new TypeError("payload is not a JSON object");
  }
  return out;
}

// True if the log holds exactly one bare verdict line that decodes to an object.
function verdictAcceptable(log) {
  const hits = verdictHits(log);
  if (hits.length !== 1) return false;
  try {
    parsePayload(hits[0][1]);
    return true;
  } catch {
    return false;
  }
}

// Attempts table: model|context|max-output|trusted|timeout per line. An
// untrusted entry must be last; the trusted flag must be 1 or 0. Gateway
// (non-kilo) entries need positive-integer limits; a timeout is empty or
// a non-zero number plus s, m or h (GNU timeout treats 0 as no limit). The untrusted path is reserved for future entries
// (the current table has none), so it is not dead code.
function validateAttempts(table) {
  let seenUntrusted = false;
  for (const line of table.split("\n")) {
    const fields = line.split("|");
    const [model = "", ctx = "", maxout = "", trusted = "", timeout = ""] = fields;
    const m = model.trim();
    if (!m) continue;
    if (fields.length !== 5) return `entry ${m} has ${fields.length} fields, expected 5`;
    if (m !== "kilo") {
      if (!/^[1-9][0-9]*$/.test(ctx)) return `entry ${m} has invalid context '${ctx}'`;
      if (!/^[1-9][0-9]*$/.test(maxout)) return `entry ${m} has invalid max-output '${maxout}'`;
    }
    if (timeout !== "" && !/^[1-9][0-9]*[smh]$/.test(timeout)) return `entry ${m} has invalid timeout '${timeout}'`;
    if (seenUntrusted) return `entry ${m} follows an untrusted entry`;
    if (trusted === "0") seenUntrusted = true;
    else if (trusted !== "1") return `entry ${m} has invalid trusted flag '${trusted}'`;
  }
  return null;
}

function decide(log, model, trusted) {
  const hits = verdictHits(log);
  if (!hits.length) {
    return { code: 1, label: "NO VERDICT", text: "Pullfrog produced no verdict" };
  }
  if (hits.length > 1) {
    return { code: 1, label: "AMBIGUOUS VERDICT", text: "AMBIGUOUS VERDICT: more than one verdict line in the log" };
  }
  let out;
  try {
    out = parsePayload(hits[0][1]);
  } catch (err) {
    return { code: 1, label: "MALFORMED VERDICT", text: `MALFORMED VERDICT: cannot decode the verdict payload (${err.message})` };
  }
  const summary = typeof out.summary === "string" ? out.summary : "";
  const approve = out.approve === true;
  const approved = approve && trusted;
  const label = approved ? "APPROVE" : approve ? "APPROVAL NOT TRUSTED" : "CHANGES NEEDED";
  let text = `\n===== Pullfrog verdict: ${label} (model: ${model || "none"}) =====\n${summary}\n`;
  if (approve && !trusted && !model) {
    text += "no attempt produced an accepted verdict (runner failed, timed out or the time budget ran out); rerun or review manually\n";
  } else if (approve && !trusted) {
    text += `approval from untrusted fallback model ${model} does not count; rerun or review manually\n`;
  }
  return { code: approved ? 0 : 1, label, text };
}

module.exports = { decide, verdictAcceptable, validateAttempts };

if (require.main === module && process.argv[2] === "check-verdict") {
  process.exit(verdictAcceptable(fs.readFileSync(0, "utf8")) ? 0 : 1);
} else if (require.main === module && process.argv[2] === "check-attempts") {
  const err = validateAttempts(fs.readFileSync(0, "utf8"));
  if (err) console.error(`error: ${err}`);
  process.exit(err ? 1 : 0);
} else if (require.main === module) {
  const [logPath, model = "", trusted = "0"] = process.argv.slice(2);
  const r = decide(fs.readFileSync(logPath, "utf8"), model, trusted === "1");
  (r.code === 0 ? console.log : console.error)(r.text);
  process.exit(r.code);
}
