## Context
We need a simple, clear and correct Search API that powers Nevis Wealth services. The API must allow for client and their document upload, but the core feature is the search.


## Functional requirements
1. Create a client
2. Upload a document for client existing in the database
3. Search for clients via normalized substring match (meaning does not matter)
4. Search for documents via semantic search (meaning does matter)
5. (optional) Return a summary of the document


### Out of scope
1. Updating the document content
2. Scoping the client/document search per tenant. I assume that if the API is used by multiple advisory firms, then we don’t want to allow firm A to search through the documents of the client from firm B, because that’s a security risk. However that was not explicitly stated in the task doc, so in order to keep the solution simple I will treat that as out of scope.
3. Authentication


## Non-functional requirements
1. Reads (searches) are more common than writes
2. Low latency for document retrieval path (p95 under 300ms for cache hit, 600ms for cache miss)
3. Simplicity and elegance of the solution as asked in the task PDF
4. For single DB node CAP is not applicable, but if we want to scale and build DB replicas, then we choose availability over consistency for search path.


## Assumptions
1. Search query contains at least 3 characters (so that we can use pg_trgm)
2. Firm-scoping is not applicable (see “Out of scope” -> 2)
3. Uploaded documents are not changed


## Selected architecture
Selected application architecture is modular monolith, because it produces one deployable unit (simple to deploy) while strictly guarding boundaries between sub-modules, so that when load gets heavy on one of the services, we can easily extract it as a separate microservice that scales independently.

The deployable unit consists of multiple modules:
1. API: exposes HTTP endpoints, validates the requests and routes it to appropriate service. Endpoints will be provided as OpenAPI specification. `GET /search?q=` searches clients and documents, as the task's contract requires. Clients and documents use different relevance models and their scores can't be compared, so results are not interleaved by score: clients come first, then documents, and every result carries a `type` discriminator (`client` | `document`). The optional `?type=client|document` narrows the search to one entity type. `?limit=` (default 10, max 50) caps the results per entity type, so clients can never crowd documents out of the response. Max document size was chosen to be 500KB plain UTF-8 or 200k characters (~50k tokens)
2. Upload Service: handles database writes. Creates clients and documents in the database. Calls OpenAI to get document embeddings
3. Search Service: handles search requests. Uses Redis to cache embeddings requests to OpenAI

Additional services
1. PostgreSQL: main data storage for clients and documents. Uses pg_trgm, tsvector and pgvector extensions to handle search tasks efficiently.
2. Redis: cache database to save on OpenAI requests

Addressing the search problem
- Client search: use pg_trgm: efficient for fuzzy/simillarity search, built-in in postgres. 
- Document search: use hybrid approach, merge search results using RRF
    - pgvector for semantic search
    - tsvector for keyword search (eg. invoice numbers)
- Postgres will have a normalization column, written by application code (transliteration, lowercasing and stripping non-alphanumeric characters). Postgres does not do the normalizing, so the `unaccent` extension is not used.
- Use OpenAI for embedding, but keep the code open for change there
Reasoning: OpenAI is one of the leading providers and I have some credits there :). Ksenia mentioned in the screening interview that Nevis uses different providers for different agents, so I want to be open for potential change here. The provider must have zero-data retention policy or should be hosted locally because it presents significant security risk (PII reaching third-party provider)
- there will be selected similarity threshold to avoid returning documents for nonsense query


## Decisions
- We won't use a dedicated worker to generate embeddings.
- Social links are not normalized and stored as a single column on the Clients model. They are never queried individually, never updated, always red together with the client.
- We will use Postgres for standard data storage and handling search. Search strategy for document will be two fold: keyword search (`tsvector`) + semantic search (`pgvector`) and the results will be merged. For client search we will use fuzzy search (`pg_trgm`)
- We will use OpenAI `text-embedding-3-small` at 1,536 dimensions with cosine distance. It's cheap, takes long inputs and handles multiple languages reasonably well. This was chosen over a local embedding model to not make the image bigger and to make the deployment easier.
- Search results are a single array with a `type` discriminator instead of a `{clients, documents}` object, to keep the response an array as the task's contract defines it. Clients are listed before documents because client matches are exact substring matches while document matches are ranked guesses.
- Document results carry a `score`: the reciprocal rank fusion score that ranks them (higher is more relevant, at most 2/61 ≈ 0.033 when a document is first in both rankings). It is comparable only between documents of the same search. Client results have no score: a client either contains the query or it doesn't. The full document `content` is returned, not a snippet of the matching chunk.
- A request the embedding provider rejects outright (bad credentials, invalid input) fails the upload with `502 Bad Gateway`; it is not retried. Transient failures are retried and end in `503` once the retries are exhausted.
- Chunking strategy: 400 tokens (~300 words), with 15% overlap, split on paragraphs/sentence boundaries to keep the meaning; document tittle appended before each chunk text. Number of tokens and overlap chosen according to recommended industry standards: 400 tokens as starting point and the overlap that ensures that the sentence appears fully in at least one chunk.
- HNSW index settings were chosen as defaults until we measure recall / latency data and further optimize for that
- RRF function with industry defaults to combine results of keyword + semantic search

## Consequences
- The application won't support the queries containing less than 3 characters
- If update endpoint is added in the future, the `search_text` column must be rebuilt for the `Clients` table
- Documents with very large content will be rejected



## Alternatives Considered

| Option                                    | Why it is interesting                                                                                                                                                                                                                                                                          | Why it was rejected                                                                                                                                                               |
|-------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Using PostgreSQL without extensions for search queries | Provides the simplest possible architecture                                                                                                                                                                                                                                                    | Postgres does not support semantic search. Extensions allow for more sophisticated search without adding too much complexity |
| Using PostgreSQL + Elasticsearch          | Elasticsearch capacity is larger, it’s a dedicated tool for search.                                                                                                                                                                                                                            | Adds the problem of keeping two stores in sync, postgres does well for millions of chunks; to consider when scale gets bigger                                                     |
| Using cache for retrieval from Postgres   | Makes the search result extremely fast for common searches                                                                                                                                                                                                                                     | Adds the cache invalidation problem with potentially low gain; the most expensive and latent part (embeddings) is already cached                                                  |
| Using a separate worker for embeddings    | In case of high latency of OpenAI service, the client experience is worse because  the connection to Search API is held hostage for a longer period of time effectively blocking that process. By introducing dedicated worker, we can respond immediately with HTTP 202 and process in the background | The task called for simplicity so I accepted that as known risk and proceeded with simpler version without the dedicated worker; this remains as possible extension in the future |
|                                           |                                                                                                                                                                                                                                                                                                |                                                                                                                                                                                   |