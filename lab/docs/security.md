# Security

| Threat | Protection | Checked by |
| --- | --- | --- |
| Stolen password database | Argon2id | Code review |
| Stolen password | Optional two-factor login; encrypted secret, each code works once, 8 hashed recovery codes | Tests, RFC 6238 vectors |
| Password guessing | Limits per account and address, same message for unknown accounts | Test |
| Stolen session | HttpOnly, Secure, SameSite=Strict cookie; expiry; only a digest is stored; remote sign-out | Tests |
| Reading another team's data | Workspace check on every object; outsiders get "not found" | Tests |
| New route without a check | A test calls every route while signed out | Test |
| Cross-site requests | Origin check and CSRF token | Test |
| Script injection | React escaping, strict content policy without inline code | Browser run |
| SQL injection | Parameterised queries only | Code review |
| Hostile result file | Size limit while reading, strict schema, all or nothing | Tests |
| Formula hidden in an answer, run by Excel | Escaped in the CSV export | Test |
| Regular expression that hangs the server | 0.2 s limit per pattern | Code review |
| Leaked notebook token | Can only add results to one workspace; expires; revocable; dies with its owner's role | Test |
| Invitation used to hijack an account | Never changes an existing password; single use; 7 days | Tests |
| Simultaneous uploads | Row locks | 6 parallel uploads, 5 rounds, PostgreSQL |
| Reading a colleague's private document | Rights are part of the database query, before any ranking. The uploader alone reads a new document, and an owner has no right to read it | Tests, 105 questions with random rights, and 8 protections removed one by one: a test fails for each |
| Guessing that a hidden document exists | Same "not found" answer; word statistics are computed from permitted passages only; the activity log and the owner see a number, not a name | Tests |
| A right that was withdrawn still works | Rights are read again at each question; leaving the team erases them | Tests |
| Another person's private answer served from memory | Answers from documents are never remembered | Test |
| Private text sent to a cloud model | Refused by default for any model outside the network. The question and the conversation are not sent either | Test |
| Traceability shows a hidden document | The graph, its gaps, its suggestions and the decisions of colleagues are computed from readable documents only | Tests, and 8 protections removed one by one |
| Documents leave by any other path (a library, a name lookup, a stolen program) | Offline mode: network rules, a guard at start, and a command that tries to get out | On a real cluster, before and after ([ops](../../ops/README.md)) |
| Hostile PDF | Read in a separate process with 1 GB of memory, 60 s of processor time, and no key or database address. On Windows only the time limit applies | Tests for damaged files; the limits themselves are not tested |
| A stranger uses up the language model | Limits per person and per day, in the database; 2 answers at a time; questions of 500 characters | Tests |
| Instructions hidden in a question or a text | The agent can only read public regulations. Its output is checked, and a person approves what is saved | Tests with a scripted model |
| Agent that never stops | 6 steps, a repeated step ends the search, one retry | Tests |
| A false "approved" report | The server stores what the agent wrote; the browser can only approve it by number | Test |
| Leaked model key | Read from the environment, never sent to the browser or written in a log | Code review |
| Unsafe configuration | Production refuses to start without HTTPS and PostgreSQL | Test |

Sensitive actions are written to the activity log with the user, time and address.

## Not covered

- **Two-factor login is optional.** Owners see on the Team page who has it on. Nothing forces it yet.
- **Questions leave the server** when a hosted language model is connected. The page names the receiver. Use a model on your own network for confidential work.
- **A question in "Regulations" goes to the model** even if you type private text into it. The page says so.
- **Text of private documents is not encrypted by the application**, so a database administrator can read it. Encrypt the disk.
- **Instructions hidden in a private PDF** are not specially filtered. The model has no tool in Ask, and its sentences must match the cited passage.
- **No independent security audit.** Do not store export-controlled or classified data.
- Invitations are links you send yourself; the Lab does not send email.
- Backups are not automatic.
- The activity log is protected by the application, not against a database administrator.
