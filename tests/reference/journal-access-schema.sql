-- The access tables made by the journal's migrations at 6ef01aa (BR2.3).
-- Made by checks/make_schema_reference.py. Table and index definitions and
-- migration names only; no rows.
-- migrations
-- access 0001_initial
-- access 0002_passcode_lock
-- access 0003_people_and_invites
-- table access_account
CREATE TABLE "access_account" ("accountId" char(32) NOT NULL PRIMARY KEY, "internalName" varchar(40) NOT NULL UNIQUE, "passwordHash" varchar(128) NOT NULL, "createdAt" datetime NOT NULL, "passwordChangedAt" datetime NOT NULL, "email" varchar(254) DEFAULT '' NOT NULL, "isOwner" bool DEFAULT 0 NOT NULL, CONSTRAINT "account_email_lower_case" CHECK ("email" = (LOWER("email"))));
-- table access_invite
CREATE TABLE "access_invite" ("inviteId" char(32) NOT NULL PRIMARY KEY, "email" varchar(254) NOT NULL, "linkHash" varchar(64) NOT NULL UNIQUE, "createdAt" datetime NOT NULL, "expiresAt" datetime NOT NULL, "usedAt" datetime NULL, "replacedAt" datetime NULL, CONSTRAINT "invite_email_lower_case" CHECK ("email" = (LOWER("email"))));
-- table access_passcode
CREATE TABLE "access_passcode" ("accountId" char(32) NOT NULL PRIMARY KEY REFERENCES "access_account" ("accountId") DEFERRABLE INITIALLY DEFERRED, "passcodeHash" varchar(128) NOT NULL, "setAt" datetime NOT NULL, "changedAt" datetime NOT NULL, "wrongInARow" smallint unsigned NOT NULL CHECK ("wrongInARow" >= 0));
-- table access_sessionlockstate
CREATE TABLE "access_sessionlockstate" ("sessionKey" varchar(40) NOT NULL PRIMARY KEY, "unlockedAt" datetime NULL, "lastRequestAt" datetime NOT NULL, "recheckedAt" datetime NULL, "accountId" char(32) NOT NULL REFERENCES "access_account" ("accountId") DEFERRABLE INITIALLY DEFERRED);
-- index access_invite_email_dc6d435f
CREATE INDEX "access_invite_email_dc6d435f" ON "access_invite" ("email");
-- index access_sessionlockstate_accountId_620f8d75
CREATE INDEX "access_sessionlockstate_accountId_620f8d75" ON "access_sessionlockstate" ("accountId");
-- index account_email_unique_when_set
CREATE UNIQUE INDEX "account_email_unique_when_set" ON "access_account" ("email") WHERE NOT ("email" = '');
-- index account_one_owner
CREATE UNIQUE INDEX "account_one_owner" ON "access_account" ("isOwner") WHERE "isOwner";
