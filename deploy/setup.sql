-- Run as the postgres superuser:  sudo -u postgres psql -f deploy/setup.sql
-- This creates the role WITHOUT a password. Set the password afterwards with:
--   sudo -u postgres psql -c "\password campground"
-- (psql prompts for it without echoing, so it never lands in a file or shell history.)
-- Then put the same value in .env as DB_PASSWORD.
CREATE ROLE campground LOGIN;
CREATE DATABASE campground OWNER campground;
