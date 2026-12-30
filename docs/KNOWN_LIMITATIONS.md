# Known limitations

- The documented setup runs on one machine with one API worker and local databases.
- Chat generation, memory extraction, and document embeddings depend on Bedrock access, model availability, and network connectivity.
- Indexing and background memory updates can take time. Re-select a stored file in Data Sources to retry pending indexing.
- Deleting an original from Library leaves previously indexed document content in Cognee.
- The live API evaluation checks route registration and unauthenticated requests. Retrieval quality and authenticated cross-account isolation need live testing with disposable accounts.
