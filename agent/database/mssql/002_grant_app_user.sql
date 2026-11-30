/*
  Document Agent - rights for the agent's database user (optional).

  The agent only reads and writes rows; it needs no DDL rights. Run this in the agent's
  database after 001_create_schema.sql, naming an existing database user:

      sqlcmd -S <server> -d doc_agent -v AppUser="doc_agent_app" -i 002_grant_app_user.sql

  It needs sqlcmd (for the $(AppUser) variable). Creating the login and the user is left to
  the DBA, because how that is done differs between SQL logins and Microsoft Entra identities.
*/
GRANT SELECT, INSERT                 ON [dbo].[chat_sessions]     TO [$(AppUser)];
GRANT SELECT, INSERT, DELETE         ON [dbo].[files]             TO [$(AppUser)];
GRANT SELECT, INSERT, DELETE         ON [dbo].[file_versions]     TO [$(AppUser)];
GRANT SELECT, INSERT, DELETE         ON [dbo].[file_blobs]        TO [$(AppUser)];
GRANT SELECT, INSERT, UPDATE, DELETE ON [dbo].[checkpoints]       TO [$(AppUser)];
GRANT SELECT, INSERT, UPDATE, DELETE ON [dbo].[checkpoint_writes] TO [$(AppUser)];
GO
