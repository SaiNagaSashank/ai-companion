# Memory architecture

Cognee stores recent question-and-answer pairs in an account-scoped session cache. Each chat has its own session ID. Permanent memory uses a private `companion` dataset per account with categories for episodic events and recaps, semantic facts and preferences, procedural routines, and general notes. Indexed documents live in the account’s knowledge dataset.

1. After a chat turn completes, the API records it in session memory and queues the user’s message for permanent memory extraction. A SQLite job queue tracks progress and retries failed writes.
2. Ending or leaving a chat idle queues an episodic recap. Continuing that chat allows the recap to be updated after it ends again.
3. Background graph jobs batch changes so Cognee can refresh summaries and review conflicting facts.
4. During chat, the Strands agent recalls relevant entries and searches indexed documents when useful. Ratings on eligible responses can adjust the account’s retrieval preferences through Cognee.
5. Deleting a chat removes its saved transcript and cancels queued work for that chat. Existing session and permanent memories remain available. Individual permanent entries can be deleted in Memory.
