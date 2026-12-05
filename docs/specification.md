
## Endpoints specification
| Method | Endpoint | Description | Parameters / Request Body | Success Response |
| :--- | :--- | :--- | :--- | :--- |
| **POST** | `/clients` | Create a new client | **Body (`application/json`):**<br>• `first_name` (string, required)<br>• `last_name` (string, required)<br>• `email` (string/email, required)<br>• `description` (string, optional)<br>• `social_links` (array of strings, optional) | **`201 Created`**<br>`Client` object (`id`, `first_name`, `last_name`, `email`, `description`, `social_links`) |
| **POST** | `/clients/{id}/documents` | Upload/create a document for a client | **Path:** `id` (string, required — Client ID)<br>**Body (`application/json`):**<br>• `title` (string, required)<br>• `content` (string, required) | **`201 Created`**<br>`Document` object (`id`, `client_id`, `title`, `content`, `created_at`) |
| **GET** | `/search` | Search across clients and documents | **Query:**<br>• `q` (string, required — Search query, at least 3 characters)<br>• `type` (`"client"` \| `"document"`, optional — search one entity type only; omitted searches both)<br>• `limit` (integer 1–50, optional, default 10 — maximum results per entity type) | **`200 OK`**<br>Array of results, clients first, then documents. Each result has a `type` discriminator: `"client"` results are `Client` objects, `"document"` results are `Document` objects with a `score` (reciprocal rank fusion score, higher is more relevant) |

## Data flow paths
1. Client upload: accept and validate client data in HTTP layer -> normalize each field (lowercase + unaccent + strip non-alphanum) -> concat each field in a single string -> save standard client data to postgres + save the concatenated string into search_text column -> return http response
2. Document upload: accept and validate document data in HTTP layer -> verify if the related client exists -> split into chunks -> embedd each chunk using OpenAI (batched) with retry and timeout -> save document + chunks to the database (atomic transaction) -> return http response
3. 


## Implementation rules
- for retry use tenacity with exponential backoff
- keep the hexagonal app architecture: define clear infrastructure layer, ports, adapters and API. I want to have a port for embedder, with two adapters implementing it: fake + actual openai embedder; I also want to have a port for database with two adapters: fake + postgres adapter, then I want the cache port with redis adapter + fake adapter used later in tests.
- clear dependency injection place, do not use any framework for dependency injection
- use SQLAlchemy 2.0 (async) + Alembic + pgvector.sqlalchemy.
- the API layer only accepts the request, converts it into service DTO, calls service with DTO and returns HTTP response, no business logic, no ORM imports
- there should be two separate service modules: "upload" and "search"
- the normalization happens on both upload and search query. Normalization should be done in application code. Write one normalize() function and call it in two places: when creating a client and in search. Postgres only stores the column and indexes it with a GIN trigram index. Normalize the client fields only. Don't normalize documents. Normalization pipeline: 1) Transliterate to ASCII (ł→l, ü→u, ß→ss), 2) Lowercase, 3) Strip everything except [a-z0-9], including spaces, so "Nevis Wealth" → neviswealth. The search_text will be queried by: `sql WHERE search_text ILIKE '%' || :q || '%' `  -- :q already normalized
- clean runtime configuration (preferably JSON). Example things that will be defined there: max document size in KB, max document size in tokens, embedding model used, embedding provider


## db table schema
table Clients:
    id: int, primary key
    first_name: str, not null
    last_name: str, not null
    email: str, not null, unique constraint
    description: str | None
    social_links: str
    search_text: str, GIN trigram index, this would store the result of `"|".join(normalize(f) for f in [first_name + last_name, last_name + first_name, email, description, *social_links])`. The full name is stored in both orders so a query for the full name matches either way ("Rafał Stępień" and "Stępień Rafał"); a first or last name alone is a substring of both.


table Documents:
    id: int, primary key
    client_id: int, foreign key to clients table, on delete cascade
    title: str
    content: text


table Chunks:
    id: int, primary key
    document_id: int, foreign key to Document table, on delete cascade
    chunk_id: int
    chunk_text: str
    document_title: str
    embedding: vector(1536), HNSW index
    tsvector: ...

    unique (document_id + chunk_id)



## Implementation parameters:
- retry strategy for openai: 3 retries, exponential backoff, timeout after 5 seconds; use tenacity
- max payload size is (500 KB UTF-8 byte or 200k characters cap on content)
- normalization function is written in Python
- title of the document is embedded and glued with each chunks text. Prefix the title only to the text you embed. Store the original chunk text separately for display.
- embedding model and dimension: text-embedding-3-small, 1,536 dimensions, cosine; fake adapter for tests
- HNSW index settings:
    - vector_cosine_ops
    - ef_construction, m, ef_search are defaults
- RRF k = 60
- top k per retriever = 50
- the similarity threshold = 0.3


## Open questions
Redis key format, e.g. hash(model + normalized query), and TTL


## What not to build
No worker, Celery or queue
No authentication or tenancy
No summary feature yet
No cache of Postgres results
No extra endpoints
