## Context
We need a simple, clear and correct Search API that powers Nevis Wealth services. The API must allow for client and their document upload, but the core feature is the search.


## Functional requirements
1. Create a client
2. Upload a document for client existing in the database
3. Search for clients (case- and accent-insensitive substring match)
4. Search for documents (semantic meaning + keyword search, eg. searching for invoices by their exact numbers)
5. (optional) Return a summary of the document


### Out of scope
1. Updating the document content
2. Scoping the client/document search per tenant. I assume that if the API is used by multiple advisory firms, then we don’t want to allow firm A to search through the documents of the client from firm B, because that’s a security risk. However that was not explicitly stated in the task doc, so in order to keep the solution simple I will treat that as out of scope.
3. Authentication
4. Summary of the document (just because I havent found time for it)


## Non-functional requirements
1. Reads (searches) are more common than writes
2. Low latency for document retrieval path (p95 under 100ms for cache hit, under 400ms for cache miss)
3. Simplicity and elegance of the solution. Adjusting the architecture to the scale that the solution will be used at, avoiding overengineering, keeping the API open for changes.


## Assumptions
1. Search query contains at least 3 characters (so that we can use postgres trigram)
2. Firm-scoping is not applicable (see “Out of scope” -> 2)
3. Uploaded documents are not changed (no update path)


## Selected architecture

### Application structure design
- Modular monolith. Reasoning: produces one deployable unit (simple to deploy) while strictly guarding boundaries between sub-modules, so that when load gets heavy on one of the services, we can easily extract it as a separate microservice that scales independently.
- Hexagonal app architecture (ports and adapters). Reasoning: makes testability of core domain logic easy, replacement of the individual providers (postgres, redis, OpenAI) are simple and safe
![High level design](high-level-design.png)

Client upload path
- 1.1: API routes POST `/clients` to Upload Service
- 1.2: Upload Service saves the client in the database

Document upload path
- 2.1: API routes POST `/clients/{client_id}/documents` to Upload Service
- 2.2: Upload Service chunks the document into smaller parts, and creates embedding for each of them
- 2.3: Upload Service saves the document in the database

Client search path
- 3.1: API routes GET `/search?q=...&type=client` to Search Service
- 3.2: Search Service calls Postgres to retrieve clients matching query and returns the clients to the API

Document search path
- 4.1: API routes GET `/search?q=...&type=document` to Search Service
- 4.2: Cache is checked, whether embedding for that query already exists
- 4.3: If cache miss, then Search Service calls OpenAI to get the query vector
- 4.4: If cache miss, then Search Service saves that vector to cache
- 4.5: Search Service runs semantic + keyword search against Postgres that returns matching documents, Search Service uses RRF to merge rankings and return documents to the API

Components of the app:
1. API ([spec](openapi.json)): validates the request and routes to relevant downstream service. The initial design for `/search` endpoint was extended with `type` and `limit` params. API is capped with max document size equal to 500KB plain UTF-8 or 200k characters (~50k tokens) to avoid unexpected cost blowup. Document titles are capped at 300 characters, because the title is embedded with every chunk: an unbounded title could push one upload past OpenAI's 300k-tokens-per-request limit.
2. Upload service: handles client and document uploads. Uses third-party embedder to obtain vectors for semantic search part.
3. Search Service: handles search requests, optimizes cost and latency by caching embedding query with embedding vector.

Additional services
1. PostgreSQL: main data storage for clients and documents. Uses pg_trgm, tsvector and pgvector extensions to handle search tasks efficiently.
2. Redis: cache database to save on OpenAI requests

### Config
Runtime configuration lives in [config](config/app.json)
Secrets live in `.env`


### Search design
#### Client search
Fuzzy/similarity search using postgres trigram over all client attributes.

#### Document search
Hybrid approach that accounts for two kinds of documents queries, such as:
- Search for document based on semantic meaning of its content. For example "address proof document". Using built-in `pgvector` extension. Chunks that score less than 0.3 are filtered out from the search results, to avoid nonsense queries returning documents.
- Search for document based on the keyword appearing inside. For example "invoice number is `INV-2024-0042`". That kind of query won't perform well when having semantic search alone, so I decided to use separate mechanism (`tsvector`) for keyword-based search.

> Note: Normalization function
Removes whitespaces, non-alphanumeric characters, transliterates to ASCII and lowercases.
Normalization drops non-Latin scripts instead of transliterating them.

Example: "Rafał Stępień ,.." -- becomes ---> "rafalstepien"

In practice the `Client` entity in the database contains `search_text` column that concats all normalized client attributes, indexed with GIN index that speeds up `LIKE %pattern%` queries. Each `Chunk` is linked with its parent `Document` and contains two vectors: tsvector and embedding. Each chunk is prefixed with its parent document title before embedding.


Both retrievers rank documents, not chunks: each document is scored by its best-matching chunk (`GROUP BY document_id`), so one long document split into hundreds of chunks cannot fill all the result slots. The trade-off is that the semantic query is an exact scan over every chunk, since the HNSW index only serves a plain `ORDER BY distance LIMIT k`. That is fast enough up to roughly a million chunks; past that, the nearest chunks should be taken in an index-served subquery (with `hnsw.iterative_scan`, so `hnsw.ef_search` does not cap the results) and grouped afterwards.

#### Combining the search results
Both search results produce separate rankings of matched documents that are then combined using RRF that basically puts higher in the final ranking documents that score high in both search results.
The document results additionally contain `score` attribute that explains results ranking. Client results do not contain `score`.


#### Embedding
Using OpenAI with industry standard defaults (see [config](config/app.json)).
It's cheap, takes long inputs and handles multiple languages reasonably well. This was chosen over a local embedding model to not make the image bigger and to make the deployment easier.

When OpenAI is unavailable:
- the search path runs only keyword search part (after 5s timeout)
- the upload path returns 503 or 502 error


#### Chunking
Chunking strategy: 400 tokens (~300 words), with 15% overlap, split on paragraphs/sentence boundaries to keep the meaning; document tittle prepended before each chunk text. Number of tokens and overlap chosen according to recommended industry standards: 400 tokens as starting point and the overlap that ensures that the sentence appears fully in at least one chunk.


## Consequences
- The application won't support the queries containing less than 3 characters
- If update endpoint is added in the future, the `search_text` column must be rebuilt for the `Clients` table. Additonally it requires to re-embedd all chunks belonging to that document.
- Documents with very large content will be rejected
- Cyrillic names can't be searched
- Changing the embedding model or dimensions means re-embedding every chunk currently present in the db



## Alternatives Considered

### Normalizing the social links column into a separate table
- **Why it is interesting:** Follows database design best practices
- **Why it was rejected:** They are never queried individually, never updated, and always read together with the client. Keeping it in not normalized state is the right choice here.


### PostgreSQL without extensions for search queries
- **Why it is interesting:** Provides the simplest possible architecture
- **Why it was rejected:** Postgres does not support semantic search. Extensions allow for more sophisticated search without adding too much complexity

### PostgreSQL + Elasticsearch
- **Why it is interesting:** Elasticsearch capacity is larger, it’s a dedicated tool for search.
- **Why it was rejected:** Adds the problem of keeping two stores in sync, postgres does well for millions of chunks; to consider when scale gets bigger

### Cache for retrieval from Postgres
- **Why it is interesting:** Makes the search result extremely fast for common searches
- **Why it was rejected:** Adds the cache invalidation problem with potentially low gain; the most expensive and latent part (embeddings) is already cached


### BM25 ranking for keyword search
- **Why it is interesting:** Better keyword relevance than `ts_rank`: rare terms weigh more (IDF) and long chunks are not favoured just for being long.
- **Why it was rejected:** The keyword retriever exists mainly for exact tokens (invoice numbers, names), which match only a handful of chunks, so ranking among them matters little; RRF also uses only rank positions. Postgres has no built-in BM25, so it would need an extension (e.g. pg_search, VectorChord-bm25) that is not in the pgvector image, adding operational complexity. To revisit if keyword relevance for natural-language queries becomes a problem.


### Separate worker for embeddings
- **Why it is interesting:** In case of high latency of OpenAI service, the client experience is worse because the connection to Search API is held hostage for a longer period of time effectively blocking that process. By introducing dedicated worker, we can respond immediately with HTTP 202 and process in the background
- **Why it was rejected:** The task called for simplicity so I accepted that as known risk and proceeded with simpler version without the dedicated worker; this remains as possible extension in the future

