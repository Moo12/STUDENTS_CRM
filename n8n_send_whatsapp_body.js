// Paste this into the "JSON Body" field of the "Send WhatsApp" HTTP Request node.
//
// IMPORTANT: Do NOT include the leading = sign — paste exactly what's below the line.
// The {{ }} expressions are n8n syntax and will be evaluated automatically.
// The \\n in the replace() escapes newlines so the JSON stays valid.
// ─────────────────────────────────────────────────────────────────────────────

{"number": "{{ String($json.phone) }}", "text": "{{ $json.message.replace(/\n/g, '\\n') }}"}
