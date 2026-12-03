-- Выполняется один раз при первой инициализации контейнера db.
-- Создаёт отдельную базу для интеграционных тестов (см. docs/decisions.md).
-- Имя должно совпадать с TEST_DATABASE_URL.

CREATE DATABASE documind_test;

\connect documind_test

CREATE EXTENSION IF NOT EXISTS vector;
