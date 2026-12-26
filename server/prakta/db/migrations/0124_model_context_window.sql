-- 0124_model_context_window: how many tokens a model takes, as the owner says.

ALTER TABLE prakta.model_marks ADD COLUMN context_window INTEGER;
