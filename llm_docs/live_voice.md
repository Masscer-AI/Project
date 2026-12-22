# Live voice

A person talks out loud with one agent in the web chat. A fast voice model (OpenAI Live API) does the talking. It only answers small talk and questions about itself: every other question or request goes to the conversation's agent as a normal agent task, and the voice says the agent's answer when it arrives.

## Rules

- **Who can use it:** users with the `live-voice-chat` feature flag, in the web chat only. It is not in the widget or WhatsApp.
- **Which agents:** one conversational agent per session. With several agents selected in the chat, the person picks one when starting, and tasks go only to that agent. Platform and compliance assistants can't be used.
- **Agent prompt:** the voice model gets the agent's formatted prompt (`Agent.format_prompt()`, cut at `PROMPT_CHARS`), so it knows who it is and how to talk, and answers questions about itself directly. Everything else is still handed off.
- **Models and voices:** each agent can choose its live model and voice in the agent settings (`Agent.live_model`, `Agent.live_voice`). An empty value means the default. The choices and defaults are in `server/api/ai_layers/live_voice.py`, and a new live model also needs a price in `LIVE_MODEL_PRICING_USD_PER_MINUTE`. The helper ("delegate") model is the same for everyone. The agent's own model and tools are unchanged, so an agent on a Gemini model works.
- **Hand-off:** the delegate model has one tool, `send_to_agent`. It starts the same agent task a typed message starts, with the person's own token, so the same access rules apply. The task text becomes a user message in the conversation and the agent's reply becomes an assistant message.
- **Spoken turns:** turns that were not handed off (small talk, goodbyes) are saved as normal chat messages with `metadata.source = "live_voice"`, through `live/messages/` with the person's token. Handed-off turns are skipped, because the task and the agent's answer are already messages. They are saved before a task starts, after 5 quiet seconds and when the session ends, and the browser then reloads the conversation.
- **One task at a time:** a request made while a task runs waits in the live session and starts when the first one finishes.
- **Answers:** the session hears about a finished task from the Redis `notifications` channel (`agent_loop_finished`, or an `error` on `agent_events_channel`). It waits for a pause before speaking it. If the session has ended, the answer is only in the chat.
- **Ending:** the person ends the call with the End button or by saying goodbye. On a goodbye the delegate model calls `end_call`, and the session closes once the voice has finished its goodbye. A task still running keeps going, and its answer is only in the chat.
- **Limits:** a session ends after 2 minutes with no speech and no running task, and after 60 minutes in any case. Starting a second session in the same conversation ends the first.
- **Billing:** Masscer's OpenAI key pays. When a session ends, the streaming server reports its length and the delegate model's tokens to Django, which charges the conversation's organization (`live_voice` and `llm_interaction` consumption). Per-minute prices are in `LIVE_MODEL_PRICING_USD_PER_MINUTE`. A blocked subscription or empty wallet refuses the session before it starts.
- **Setup:** the streaming server needs `OPENAI_API_KEY`, and both servers need the same `INTERNAL_MCP_INTROSPECT_TOKEN`. Without them the session is refused as unavailable, so that no unbilled session can run.

## Testing

Backend rules: `./taskfile.sh test api.ai_layers.tests_live_voice --keepdb`.

The session itself needs the real OpenAI Live API. Connect a WebSocket client to `/live/ws`, send `{"type": "start", "token", "conversation_id", "agent_slug", "timezone", "locale"}`, then stream 16 kHz mono 16-bit PCM in binary frames (speech made with the speech API works). Expect `ready`, `line`, `task` and `ended` events and binary audio back. Each run costs real money.

## Known Gaps

- A running task can't be changed or stopped by voice.
- A finished task is matched to the live session by conversation only. A typed message sent in the same conversation while a voice task runs can be spoken as that task's answer.
- There is no record of a live session besides its messages and charges. What the voice says about a task (the acknowledgement and the spoken summary) is not saved.
- Which turns were handed off is worked out from the order of transcript lines, so a turn can occasionally be saved twice or not at all.
- Billing is checked only when the session starts.
- The price for `gpt-live-1.2` was copied from `gpt-live-1` and not confirmed on OpenAI's pricing page.
- A chosen voice can't be previewed in the agent settings.
- There are no automated tests for the streaming server's session code or the browser audio code.
