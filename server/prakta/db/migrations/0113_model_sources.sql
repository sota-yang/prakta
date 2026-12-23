-- 0113_model_sources: models come from source plugins, which keep their own
-- address and key. What stays here is what was said about single models.

DROP TABLE prakta.models;
DROP TABLE prakta.providers;

CREATE TABLE prakta.model_marks (
    model           TEXT PRIMARY KEY,
    usual           BOOLEAN NOT NULL DEFAULT FALSE,
    -- The strength an upstream stopped at, and when; tried again after a week.
    highest_effort  TEXT NOT NULL DEFAULT '',
    refused_at      TIMESTAMPTZ
);
