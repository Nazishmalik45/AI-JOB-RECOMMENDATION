# Workflow (placeholder for the report diagram)

Visitor -> public pages (Home, Find Jobs, Resources, About ...)
  -> Sign up as Job Seeker or Recruiter (admin is seeded only)
  -> role-based dashboard (blueprints/seeker | recruiter | admin)

Job Seeker:
  profile (skills, education, experience, interests)  [required for AI]
  -> skill normalisation (ml/preprocessing.py)
  -> multi-hot vector over skills of all ACTIVE jobs in the database
  -> KNN, cosine distance, top-k candidates (ml/recommender.py)
  -> re-rank: skill coverage + similarity + education + experience + interest
  -> match percentage + skill gap + course lookup (ml/skill_gap.py)
  -> recommendations page -> apply

Recruiter: post job -> stored in DB -> included in the next recommendation run
  -> applicants ranked by skill coverage -> status update

Evaluation: hit-rate@N on simulated users (ml/evaluate.py)
