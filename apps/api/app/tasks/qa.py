"""QA runs inside the writing task (``services.messages.write_for_lead``): write → QA →
(rewrite → QA) at most twice, so a lead's versions are stored together. Edits from the review
queue are re-checked synchronously by ``services.review.edit``. No separate task."""
