# Agent phrases

An agent with a voice says a short phrase out loud when it starts a task, finishes it or fails. The phrases match the agent's personality. They are recorded once and the recordings are reused.

## Rules

- **Which agents:** conversational agents with an active `default_voice`. Every other agent keeps the notification tones.
- **What is stored:** three phrases for each moment (start, finish, fail) in Spanish and English, 18 per agent (`AgentPhrase`). The audio is an MP3 in the default file storage.
- **When they are generated:** saving an agent through the API queues `refresh_agent_phrases_task` when something is outdated. It redoes only what changed:
  - No phrases, or a changed `act_as` or `system_prompt`: new texts and new audio.
  - Another voice: the same texts with new audio.
  - Audio that could not be recorded: only that audio, on the next save.
- **How "outdated" is known:** each phrase keeps a fingerprint of the prompt it was written from and the voice it was recorded with. If the agent changes while a task runs, that task throws its result away, and the task queued by the newer save does the work.
- **Edited phrases:** a person who can edit the agent can change a phrase, and it is recorded at once. Edited phrases survive a prompt change and "Regenerate phrases". A new voice records them again.
- **When they play:** only in the web chat, for the conversation whose task the browser is following, in the person's app language.
  - Start: 3 seconds after the agent begins, so quick answers don't get one. Only the first agent of a handoff says it.
  - Finish and fail: instead of the tone, never with it. In a handoff the last agent speaks.
  - Stopped tasks are silent.
- **When a tone plays instead:** the agent has no voice, the audio is missing, was made with another voice or can't be played, the phrases take over 2 seconds to load, a live voice call is on, or the person turned agent voices off.
- **Settings:** in Settings, Notification sounds, `agent_voice` and `agent_voice_volume` in `UserPreferences.notification_settings`. Turning notification sounds off silences the phrases too.
- **Wording:** a recording is used for any task, so phrases never mention a specific task or claim that the result is correct.
- **Billing:** writing the texts is charged as `llm_interaction` to the agent's organization, or to the person for personal agents.

## Testing

Backend rules: `./taskfile.sh test api.ai_layers.tests_agent_phrases`.

In the running app, restart the Celery worker, choose a voice for an agent, save, and open "View phrases" in the agent's settings. Then send it a message that takes over 3 seconds. ElevenLabs voices need `ELEVENLABS_API_KEY`.

## Known Gaps

- Recording speech is not charged, like the rest of the app's speech generation.
- Agents that already had a voice get phrases on their next save, or with "Generate phrases". Changes made in the Django admin don't queue anything.
- The website widget and WhatsApp don't use the phrases.
- An edited phrase can't be turned back into an automatic one.
- There are no automated tests for the browser code.
