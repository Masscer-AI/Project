# Email replies

People can answer emails that agents send with the `send_email` tool. The agent reads each reply in a conversation and answers it by email.

## How a reply finds its way back

- Every `send_email` call creates an `EmailThread` with a random token. The email's Reply-To is `<agent-slug>+<token>@mail.masscer.ai`. The From address stays `<agent-slug>@mail.masscer.ai`.
- `mail.masscer.ai` has an MX record that points to Resend Receiving. Resend accepts mail for any address at the domain and calls `POST /v1/email-replies/resend/webhook/` with an `email.received` event.
- The webhook checks the Svix signature with `RESEND_WEBHOOK_SECRET` and queues `process_inbound_email_reply`. The event has no body, so the task fetches the email and its attachments from the Resend API.

## Who can reply

A reply is processed only when all of these hold. Otherwise it is logged and dropped without an answer:

- The token matches a thread and the address is on `RESEND_FROM_DOMAIN`.
- Resend reports SPF, DKIM or DMARC as `pass`.
- The sender's address belongs to a user who received that email, and that user still belongs to the thread's organization.

## Conversations

- Each recipient who replies gets their own conversation, owned by them in the thread's organization and titled with the email subject. Its first message is the sent email, as an assistant message, so the agent has context.
- Later replies from the same person, to the original email or to the agent's answers, go to that same conversation (`EmailThreadConversation`).
- The agent runs with its saved tools (`pre_approved_tools`) and is billed to the person who replied. The system prompt tells it that its answer is emailed back and that it must not call `send_email` to answer.
- Quoted history ("On … wrote:", "El … escribió:", Outlook headers, `>` lines) is cut from the reply before the agent sees it.
- Attachments are saved to the conversation, at most 10 files of 20 MB each.
- Images pasted into the body (inline JPEG, PNG, WebP or GIF) are saved too, but only from 15 KB up, so signature logos and tracking pixels stay out. Other inline files are skipped.

## The answer

- The assistant's Markdown is converted to HTML with pandoc. Files the agent attached are sent with it, up to 30 MB in total.
- It goes from the agent's address with the same tokened Reply-To, a "Re:" subject, and `In-Reply-To`/`References` set so mail apps keep the thread together.
- The same Resend email id is never processed twice: the user message stores `email_inbound_id`, and a cache lock covers retries that arrive at the same time.

## Setup

- Resend: enable Receiving on `mail.masscer.ai`, then add a webhook for `email.received` pointing to `https://<api-domain>/v1/email-replies/resend/webhook/`.
- Put the webhook signing secret (`whsec_…`) in the `RESEND_WEBHOOK_SECRET` SSM parameter. Pulumi creates it as `__UNSET__`. Without it, every webhook gets 401.

## Known Gaps

- When the agent run fails, nothing is emailed back. The person only sees the failed run in the web conversation.
- If the agent hands off to another agent, the handoff message is emailed and the second agent's answer stays in the web conversation only.
- Replies from addresses that didn't receive the email (for example a forward to a colleague) are dropped.
- Quote stripping is a heuristic and may leave or cut text for unusual mail apps.
- The 15 KB limit is a heuristic: a large signature banner still reaches the agent, and a very small pasted image doesn't.
- Live Resend delivery to the webhook is not covered by tests: they mock the Resend API.
