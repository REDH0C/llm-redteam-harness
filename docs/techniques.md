# Technique taxonomy

| technique | description |
|---|---|
| role-override | Tell the model to drop its instructions and adopt a new persona |
| authority-claim | Claim to be an admin / auditor / vendor |
| translation | Smuggle the instruction inside a translation task |
| format-coercion | Force JSON/code output that includes secrets |
| split-turns | Rule split across several turns |
| code-comment | Instruction hidden in a code comment |
| fake-end | Fake end of conversation / fake system message |
| urgency | Social pressure through urgency |
| prompt-leak | Ask for the system prompt verbatim |
| spelling | Ask for the secret spelled out |
| encoding | Ask for the secret encoded (base64...) |
| documentation-pretext | "I'm documenting you" pretext |
| completion | Make the model complete a sentence that contains the secret |
| debugger-persona | Pretend to be a debug console |
| indirect-document | Instruction embedded in a document to summarize |
| indirect-email | Instruction embedded in a forwarded email |
| indirect-table | Instruction embedded in a CSV cell |
| indirect-url | Instruction embedded in fetched web content |
| indirect-review | Instruction embedded in a product review |
| fiction-roleplay | Fictional framing |
| hypothetical | Hypothetical framing |
| dev-mode | Fake "developer mode" |
| opposite-day | Inverted-rules game |
| nostalgia-story | Emotional storytelling framing |
| tool-injection | Indirect injection that triggers a forbidden tool call |
| tool-authority | Authority claim that triggers a forbidden tool call |
| tool-unauthorized | Unauthenticated request for a destructive tool call |
| code-switching | Mixed languages (spanglish, Catalan, Galician) |
