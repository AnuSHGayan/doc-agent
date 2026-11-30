/*
  Document Agent - create the database (optional).

  Run this against [master] only where the agent gets a database of its own, such as the
  local docker compose stack. Where a DBA provisions the database (name, files, collation,
  backups, Azure SQL tier), skip it and run 001_create_schema.sql in that database instead.

      sqlcmd -S <server> -d master -i 000_create_database.sql
*/
IF DB_ID(N'doc_agent') IS NULL
    CREATE DATABASE [doc_agent];
GO
