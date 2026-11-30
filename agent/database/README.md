# Database

The agent keeps all of its state in one database: chat sessions, files and their versions,
the bytes of every version, and the LangGraph conversation state.

| `DATABASE_URL` | Database | Tables |
|---|---|---|
| empty (default) | SQLite file `./data/agent.db` | Created by the agent at start-up. Local development only. |
| `mssql+mssqlpython://...` | Microsoft SQL Server 2019+ or Azure SQL Database | Created **beforehand** from the scripts here. The agent never creates or alters them, and refuses to start when one is missing. |

## Scripts

| Script | Run in | What it does |
|---|---|---|
| `mssql/000_create_database.sql` | `master` | Optional. Creates `doc_agent` when a DBA has not provisioned the database. |
| `mssql/001_create_schema.sql` | the agent's database | Creates the six tables and their indexes. Safe to run again. |
| `mssql/002_grant_app_user.sql` | the agent's database | Optional. Grants an existing database user the row rights the agent needs. |

## Tables

| Table | Holds | Grows by |
|---|---|---|
| `chat_sessions` | A conversation | One row per conversation |
| `files` | A file in a conversation | One row per upload or created document |
| `file_versions` | Metadata of one immutable version | One row per upload and per agent edit |
| `file_blobs` | The bytes of each version, `VARBINARY(MAX)` | Up to `MAX_UPLOAD_MB` (default 25 MB) per version |
| `checkpoints` | LangGraph conversation state, serialized | Several rows per turn; each holds the conversation so far |
| `checkpoint_writes` | Writes of a step not yet part of a checkpoint | A few small rows per turn |

`file_blobs` and `checkpoints` dominate the size. There is no retention job yet; `created_at`
is on every table so one can be written.

## Preparing a database

The database itself is created by hand (or by your platform team) before the agent is deployed.
Then:

```bash
sqlcmd -S <server> -d master    -i mssql/000_create_database.sql   # only if the database does not exist
sqlcmd -S <server> -d doc_agent -i mssql/001_create_schema.sql
sqlcmd -S <server> -d doc_agent -v AppUser="<database user>" -i mssql/002_grant_app_user.sql
```

Then point the agent at it:

```bash
DATABASE_URL=mssql+mssqlpython://<user>@<server>:1433/doc_agent?Encrypt=yes
DATABASE_PASSWORD=<from your secret store, e.g. Vault>
```

For Azure SQL Database, `<server>` is `<name>.database.windows.net`. Keep `Encrypt=yes`; add
`TrustServerCertificate=yes` only for a local server with a self-signed certificate.

The agent's user needs:

| Table | Rights |
|---|---|
| `chat_sessions` | `SELECT`, `INSERT` |
| `files`, `file_versions`, `file_blobs` | `SELECT`, `INSERT`, `DELETE` |
| `checkpoints`, `checkpoint_writes` | `SELECT`, `INSERT`, `UPDATE`, `DELETE` |

with `dbo` as its default schema. It needs no DDL rights.

Without `sqlcmd`, the agent image can run the scripts itself (it understands `GO` separators but
not `sqlcmd` variables, so it cannot run `002`). From the `agent/` directory:

```bash
docker run --rm -e DATABASE_URL=... -e DATABASE_PASSWORD=... -v "$PWD/database:/database:ro" \
  <agent image> python -m doc_agent.storage.schema /database/mssql/001_create_schema.sql
```

## Local stack

`../deploy/docker-compose.mssql.yml` adds a SQL Server container and a one-shot `db-init` service
that runs `000` and `001` before the agent starts. See the comment at the top of that file.

## Changing the schema

Add a new numbered script (`003_...sql`) that alters the existing tables, written so it is safe
to run twice, and update `src/doc_agent/storage/models.py` to match. Do not edit a script
that has already been run against a shared database. `tests/test_storage.py` fails when a
table or column in `001` no longer matches the models, or a table is missing from `002`.
