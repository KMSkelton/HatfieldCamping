-- Run as the postgres superuser:  sudo -u postgres psql -f setup.sql
-- Change the password first, and use the same one in .env as DB_PASSWORD.
CREATE ROLE campground LOGIN PASSWORD 'CHANGE-ME';
CREATE DATABASE campground OWNER campground;
