/*
  Document Agent - schema for Microsoft SQL Server (2019 or later, or Azure SQL Database).

  Run it in the agent's database BEFORE the agent starts: the agent does not create or alter
  tables on SQL Server. It checks they exist and refuses to start when one is missing.

      sqlcmd -S <server> -d doc_agent -i 001_create_schema.sql

  Safe to run again: every object is created only when it is absent, and nothing is dropped
  or altered. Tables go in [dbo], which must be the default schema of the agent's user.

  Keep in step with src/doc_agent/storage/models.py in the agent directory (tests/test_storage.py
  checks that every table and column here matches the models).

  Tables
    chat_sessions      one row per conversation
    files              a logical file in a conversation
    file_versions      one immutable revision of a file; edits add rows, never update them
    file_blobs         the bytes of each version (up to MAX_UPLOAD_MB, default 25 MB)
    checkpoints        LangGraph conversation state: one row per step of a conversation
    checkpoint_writes  writes of a step that is not yet part of a checkpoint

  The id columns of the two checkpoint tables use a binary collation. LangGraph finds the
  latest checkpoint by sorting checkpoint ids as plain strings, and a binary collation gives
  the same order whatever the database's default collation is.
*/
SET NOCOUNT ON;
GO

IF OBJECT_ID(N'[dbo].[chat_sessions]', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[chat_sessions] (
        [id]         NVARCHAR(36)      NOT NULL,
        [created_at] DATETIMEOFFSET(6) NOT NULL
            CONSTRAINT [DF_chat_sessions_created_at] DEFAULT SYSDATETIMEOFFSET(),
        CONSTRAINT [PK_chat_sessions] PRIMARY KEY CLUSTERED ([id])
    );
END;
GO

IF OBJECT_ID(N'[dbo].[files]', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[files] (
        [id]         NVARCHAR(36)      NOT NULL,
        [session_id] NVARCHAR(36)      NOT NULL,
        [name]       NVARCHAR(255)     NOT NULL,
        [kind]       NVARCHAR(16)      NOT NULL,
        [created_at] DATETIMEOFFSET(6) NOT NULL
            CONSTRAINT [DF_files_created_at] DEFAULT SYSDATETIMEOFFSET(),
        CONSTRAINT [PK_files] PRIMARY KEY CLUSTERED ([id]),
        CONSTRAINT [FK_files_chat_sessions] FOREIGN KEY ([session_id])
            REFERENCES [dbo].[chat_sessions] ([id]) ON DELETE CASCADE
    );
END;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE [name] = N'IX_files_session_id' AND [object_id] = OBJECT_ID(N'[dbo].[files]')
)
    CREATE NONCLUSTERED INDEX [IX_files_session_id] ON [dbo].[files] ([session_id]);
GO

IF OBJECT_ID(N'[dbo].[file_versions]', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[file_versions] (
        [id]         INT IDENTITY(1, 1) NOT NULL,
        [file_id]    NVARCHAR(36)       NOT NULL,
        [version]    INT                NOT NULL,
        [blob_key]   NVARCHAR(32)       NOT NULL,
        [mime]       NVARCHAR(127)      NOT NULL,
        [extension]  NVARCHAR(16)       NOT NULL,
        [size_bytes] INT                NOT NULL,
        [sha256]     NVARCHAR(64)       NOT NULL,
        [page_count] INT                NULL,
        [created_by] NVARCHAR(16)       NOT NULL,
        [note]       NVARCHAR(1000)     NULL,
        [created_at] DATETIMEOFFSET(6)  NOT NULL
            CONSTRAINT [DF_file_versions_created_at] DEFAULT SYSDATETIMEOFFSET(),
        CONSTRAINT [PK_file_versions] PRIMARY KEY CLUSTERED ([id]),
        -- Also serves lookups by file: file_id is its leading column.
        CONSTRAINT [uq_file_version] UNIQUE ([file_id], [version]),
        CONSTRAINT [FK_file_versions_files] FOREIGN KEY ([file_id])
            REFERENCES [dbo].[files] ([id]) ON DELETE CASCADE
    );
END;
GO

IF OBJECT_ID(N'[dbo].[file_blobs]', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[file_blobs] (
        [blob_key]   NVARCHAR(32)      NOT NULL,
        [data]       VARBINARY(MAX)    NOT NULL,
        [created_at] DATETIMEOFFSET(6) NOT NULL
            CONSTRAINT [DF_file_blobs_created_at] DEFAULT SYSDATETIMEOFFSET(),
        CONSTRAINT [PK_file_blobs] PRIMARY KEY CLUSTERED ([blob_key])
    );
END;
GO

IF OBJECT_ID(N'[dbo].[checkpoints]', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[checkpoints] (
        [thread_id]            NVARCHAR(64)  COLLATE Latin1_General_100_BIN2 NOT NULL,
        [checkpoint_ns]        NVARCHAR(200) COLLATE Latin1_General_100_BIN2 NOT NULL
            CONSTRAINT [DF_checkpoints_checkpoint_ns] DEFAULT N'',
        [checkpoint_id]        NVARCHAR(64)  COLLATE Latin1_General_100_BIN2 NOT NULL,
        [parent_checkpoint_id] NVARCHAR(64)  COLLATE Latin1_General_100_BIN2 NULL,
        [type]                 NVARCHAR(64)      NOT NULL,
        [checkpoint]           VARBINARY(MAX)    NOT NULL,
        [metadata]             NVARCHAR(MAX)     NOT NULL,
        [created_at]           DATETIMEOFFSET(6) NOT NULL
            CONSTRAINT [DF_checkpoints_created_at] DEFAULT SYSDATETIMEOFFSET(),
        CONSTRAINT [PK_checkpoints]
            PRIMARY KEY CLUSTERED ([thread_id], [checkpoint_ns], [checkpoint_id])
    );
END;
GO

IF OBJECT_ID(N'[dbo].[checkpoint_writes]', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[checkpoint_writes] (
        [thread_id]     NVARCHAR(64)  COLLATE Latin1_General_100_BIN2 NOT NULL,
        [checkpoint_ns] NVARCHAR(200) COLLATE Latin1_General_100_BIN2 NOT NULL
            CONSTRAINT [DF_checkpoint_writes_checkpoint_ns] DEFAULT N'',
        [checkpoint_id] NVARCHAR(64)  COLLATE Latin1_General_100_BIN2 NOT NULL,
        [task_id]       NVARCHAR(64)  COLLATE Latin1_General_100_BIN2 NOT NULL,
        [idx]           INT               NOT NULL,
        [task_path]     NVARCHAR(MAX)     NOT NULL
            CONSTRAINT [DF_checkpoint_writes_task_path] DEFAULT N'',
        [channel]       NVARCHAR(255)     NOT NULL,
        [type]          NVARCHAR(64)      NOT NULL,
        [value]         VARBINARY(MAX)    NULL,
        [created_at]    DATETIMEOFFSET(6) NOT NULL
            CONSTRAINT [DF_checkpoint_writes_created_at] DEFAULT SYSDATETIMEOFFSET(),
        CONSTRAINT [PK_checkpoint_writes]
            PRIMARY KEY CLUSTERED ([thread_id], [checkpoint_ns], [checkpoint_id], [task_id], [idx])
    );
END;
GO
