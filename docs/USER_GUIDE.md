# User Guide

Follow the [startup steps](../README.md) and sign in to the local workspace.

- **Chat** saves each sent message in conversation history and puts completed
  turns under one session ID per chat. Starting or switching chats, signing out,
  or leaving a chat idle for 15 minutes queues an episodic recap. Continuing the
  same chat updates its recap after it ends again. The Companion saves useful details from new messages
  to permanent memory in the background and retries failed writes automatically.
  Use the options beside a saved chat to rename or delete it, or edit a message.
  Saving a message edit replaces the conversation from that message onward and
  generates a new reply. Deleting a chat clears its session memory and any
  permanent memories linked to its turns. Older unlinked notes can be deleted
  individually in Memory.
- **Memory** groups recent turns by chat and lists episodic recaps, events, semantic facts,
  procedural routines, and general notes. You can delete individual permanent
  memories here. The count beside the composer estimates tokens in
  session and categorized permanent memories. The Memory view gives the breakdown.
  After memory or indexed content changes, the app groups updates into a short
  background batch. Cognee reviews conflicting facts and refreshes document
  and dataset summaries that help guide chat search.
- **Library** lists originals uploaded through Chat or Data Sources.
- **Data Sources** lets you choose individual files or a folder. Re-select a
  stored file to retry pending indexing. Deleting an original removes it from
  Library. Its indexed content remains in Cognee.
